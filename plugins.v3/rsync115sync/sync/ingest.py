"""入库域（IngestMixin）：源端游标扫描、webhook 入库与伴生文件。

从主类 `Rsync115Sync` 搬出，**只搬代码不搬状态**——`self._pending_queue`、
`_source_cursor`、`_webhook_stat`、`_sync_pairs` 等可变状态仍留在组合后的
插件实例上（DEVELOPMENT 8.1 的宿主约束）。

依赖说明：
- 模块级辅助 `_ingest_stamp` / `_today_start_ts` / `_is_video_file` /
  `_webhook_event_info_class` 仍定义在组合根 `__init__.py`；本模块在调用时
  从包根动态取（组合根是唯一真相，测试与宿主也 patch 包根），不在导入期绑定
  值拷贝 —— 否则 monkeypatch 包根常量不会作用到本模块执行点。
- `paths` / `webhook` / `sidecar_copy` / `ignore` 为包内纯函数模块，直接相对导入。
"""
import os
import sys
import time
import traceback
from typing import Any, Dict, List, Optional

from app.sdk.events import Event, eventmanager
from app.schemas.types import EventType
from app.sdk.logging import logger

from . import webhook as _wh
from . import sidecar_copy as _sidecar_copy
from ..core.paths import (
    brief_paths as _brief_paths,
    excluded_dir_names as _excluded_dir_names,
    is_junk_file_name as _is_junk_file_name,
    pair_for_path as _pair_for_path,
    pair_name as _pair_name,
    paths_overlap as _paths_overlap,
    src_root as _src_root,
    strm_root as _strm_root,
    valid_exts_of as _valid_exts_of,
)
from ..core.ignore import is_ignored as _ignore_is_ignored
from ..core.paths import ext_of as _ext_of, valid_extension as _wh_valid_extension


def _root_helper(name: str):
    """从组合根动态解析模块级辅助函数（包根是唯一真相，测试也 patch 那里）。"""
    return getattr(sys.modules["app.plugins.rsync115sync"], name)


# 注意：on_webhook_message 是宿主按声明类类名解析的事件处理器，必须留在 Rsync115Sync
# 类体内，本 Mixin 不承载该入口（webhook_parser 是 module 方法，可在此）。
class IngestMixin:
    """入库域方法集合（源端扫描 / webhook / 伴生复制）。"""


    def _enqueue_ingest_paths(self, raw_paths: List[str], source: str,
                              event_desc: str, from_scan: bool = False) -> Dict[str, int]:
        """
        把一组**候选入库路径**校验后放入冷却队列 —— 全部入库来源的合流点。

        Validate candidate ingest paths and put the survivors into the cool-down
        queue. Every ingest source (source-root cursor scan, webhook) goes through
        this single funnel, so they can never drift apart.

        为什么必须合流：各来源的**归一化与安全判据完全不同**（路径来源可信度、
        是否可能收到伪造数据），但**入队语义必须只有一个** —— 重复投递保留原时间戳、
        扩展名与映射归属先于存在性判断。若各写一份，「扫描入队的文件」与
        「webhook 入队的文件」迟早出现行为差异。

        ⚠️ 判据顺序：**先判映射归属，再判文件是否存在**。反过来的话，
        「不在任何映射内」这个计数永远为 0，日志就分不清「路径与你配置的源目录
        不一致」（改配置）与「路径对但容器里读不到」（挂载问题）。

        :param source: 日志里的来源标签（如 `Webhook`、`源端扫描`）。
        :param from_scan: 本批候选是否来自**源端扫描**。只影响「取不到 mtime 时」
            的兜底方向（详见 `_cooldown_basis`），默认 False（webhook 路径）。
        :return: 各原因计数（added/duplicate/skipped/unmatched/missing/expanded）；
            `skipped_ext` 单独记录**被扩展名白名单挡下**的扩展名分布，
            用于看板定位「哪个类型正在被静默丢弃」。
        """
        # 来源标签可能在左侧（"Webhook 监听到 N 个"）或完全没有（整理事件）。
        # 统一在这里拼一次，避免每个分支都要判断有没有来源。
        who = f"{source} " if source else ""
        counts = {"added": 0, "duplicate": 0, "skipped": 0, "unmatched": 0,
                  "missing": 0, "expanded": 0}
        added_paths: List[str] = []
        # 本次成功入队的 (映射, 相对路径)，入队结束后按整理历史登记待删种子
        added_entries: List[Any] = []
        unmatched_paths: List[str] = []
        missing_paths: List[str] = []
        # 被扩展名闸门挡下的扩展名 → 次数。**必须按扩展名分桶**，不能只给一个
        # 总数：一个总数回答不了「丢的是什么」，而排查时唯一有用的信息就是扩展名。
        # 2026-09-25 那次「音频全丢」正是这样潜伏了多个版本 —— 判定只记 debug，
        # 看板上零痕迹，直到逐行读代码才发现。
        skipped_ext: Dict[str, int] = {}
        now_ts = time.time()
        dir_cache: Dict[str, Optional[List[str]]] = {}

        for file_path in raw_paths or []:
            if not file_path:
                counts["skipped"] += 1
                continue

            own_pair = _pair_for_path(file_path, self._sync_pairs)
            if own_pair is None:
                counts["unmatched"] += 1
                unmatched_paths.append(file_path)
                continue

            src_root = (own_pair.get("src") or "").strip().rstrip("/")
            pair_name = _pair_name(own_pair)

            if not os.path.exists(file_path):
                counts["missing"] += 1
                missing_paths.append(file_path)
                continue

            # 目录展开（webhook 专属前置步骤，见 _expand_ingest_path）。
            # ⚠️ 必须在扩展名过滤**之前**：目录名没有扩展名，直接进白名单会被判
            # skipped —— 而发送端最自然的「通知入库」就是推一个目录（下完一部电影
            # 或一季的文件夹）。那曾表现为 success=True、0 入队、队列为空，
            # 发送端与用户都以为成功了。展开成文件后走下面同一套判据，不额外放行
            # 任何东西（非媒体文件照样被扩展名过滤掉）。
            expanded = self._expand_ingest_path(file_path)
            if expanded is None:
                # 普通文件：先看是否为 all_ext 映射的「同目录兜底」。
                # `is None` 表示不属于 all_ext，退回单文件判据 —— 与下面目录
                # 分支同一条理由：空列表/None 都是合法结果，不能靠真值判断。
                siblings = self._collect_sibling_files(file_path, own_pair)
                if siblings is None:
                    sub = self._enqueue_one_path(
                        file_path, own_pair, src_root, pair_name, now_ts, counts,
                        skipped_ext, from_scan)
                    if sub:
                        added_paths.append(sub)
                        added_entries.append((own_pair, sub))

                    # 伴生外挂字幕联动补偿（解决纯扫描模式下外挂字幕因 mtime 较旧被遗漏）：
                    # 若当前文件是主媒体视频，无论从扫描还是单文件 Webhook 进来，
                    # 均检索同目录下同主名的伴生字幕（.srt, .ass 等），并继承主视频的冷却基准，
                    # 确保视频与外挂字幕成套入队、同一时刻到期并在同一批 rsync 中上传。
                    if _root_helper("_is_video_file")(file_path):
                        rel_path = os.path.relpath(file_path, src_root)
                        sidecars = self._find_sidecar_files(src_root, rel_path, dir_cache)
                        if sidecars:
                            queue_key = f"{pair_name}:{rel_path}"
                            main_basis = self._pending_queue.get(queue_key)
                            if main_basis is None:
                                main_basis = self._cooldown_basis(file_path, now_ts, from_scan)
                            for sc_rel in sidecars:
                                sc_full = os.path.join(src_root, sc_rel)
                                sc_sub = self._enqueue_one_path(
                                    sc_full, own_pair, src_root, pair_name, now_ts, counts,
                                    skipped_ext, from_scan, override_basis=main_basis)
                                if sc_sub:
                                    added_paths.append(sc_sub)
                                    added_entries.append((own_pair, sc_sub))
                    continue

                # all_ext 映射：把同一目录下的所有同级附属文件一并入队，
                # 并共享当前主文件的冷却基准时间，避免附属文件因旧 mtime 提前上传。
                counts["expanded"] += 1
                main_basis = self._cooldown_basis(file_path, now_ts, from_scan)
                for mate in siblings:
                    sub = self._enqueue_one_path(
                        mate, own_pair, src_root, pair_name, now_ts, counts,
                        skipped_ext, from_scan, override_basis=main_basis)
                    if sub:
                        added_paths.append(sub)
                        added_entries.append((own_pair, sub))
                continue

            # 目录：把展开出的文件按同一套判据逐个入队。
            # ⚠️ 判据是 `is None`，**不是**真值判断 —— 空列表是「目录存在但无可用
            # 文件」这一合法结果，用 `if expanded:` 会让它掉进下面的单文件分支，
            # 于是目录被当成文件去做扩展名校验，最终表现为「目录被静默吞掉」
            # 这个函数本来要修的那个 bug（自己踩过一次，故留此注释）。
            counts["expanded"] += 1
            for child in expanded:
                sub = self._enqueue_one_path(
                    child, own_pair, src_root, pair_name, now_ts, counts,
                    skipped_ext, from_scan)
                if sub:
                    added_paths.append(sub)
                    added_entries.append((own_pair, sub))

        counts["skipped_by_ext"] = skipped_ext

        # 入队成功后按整理历史登记待删种子（仅对开启删种子开关的映射生效）。
        # 登记失败只记日志，绝不影响入队结果。
        for own_pair, rel in added_entries:
            try:
                src_root = (own_pair.get("src") or "").strip().rstrip("/")
                self._register_torrent_for_file(
                    own_pair, os.path.join(src_root, rel))
            except Exception as e:
                logger.warning(f"[Rsync115Sync] [{_pair_name(own_pair)}] 登记待删种子失败"
                               f"（{rel}）: {e}")
                # 登记失败（宿主查询异常等）时清掉该映射的补登记标记，
                # 让下一轮清理扫描的补登记路径重新扫到它。
                ledger = getattr(self, "_ledger", None)
                if ledger is not None:
                    ledger.set_meta(
                        self._torrent_backfill_marker(_pair_name(own_pair)), "")

        # 看板/日志用：本批是否有目录被展开（不改变入队总数，故单独计数）
        if counts["added"] > 0:
            self.save_data("pending_queue", self._pending_queue)
            dup_note = f"，其中 {counts['duplicate']} 个已在队列中" if counts["duplicate"] else ""
            exp_note = (f"，含 {counts['expanded']} 个目录已展开为 {counts['added']} 个文件"
                        if counts["expanded"] else "")
            logger.info(f"[Rsync115Sync] v{self.plugin_version} {who}监听到 "
                        f"{counts['added']} 个新入库文件（{event_desc}{dup_note}{exp_note}）"
                        f"，已加入 {self._delay_hours}h 延迟冷却队列: "
                        f"{_brief_paths(added_paths)}")
        elif counts["duplicate"]:
            # 重复投递不是问题（幂等已处理），但值得留痕，否则会误判成「没监听」
            logger.info(f"[Rsync115Sync] v{self.plugin_version} {who}"
                        f"{counts['duplicate']} 个文件已在冷却队列中，未刷新其冷却计时"
                        f"（{event_desc}，队列共 {len(self._pending_queue)} 条）")
        elif counts["expanded"]:
            # 展开过目录却一个文件都没进来：目录存在但没有可同步的媒体文件，
            # 或全在忽略清单里。**必须留 info** —— 否则「推了个目录、什么也没发生」
            # 与「推了个不存在的路径」在日志上没有区别。
            logger.info(f"[Rsync115Sync] v{self.plugin_version} {who}目录已展开但无文件入队"
                        f"（{event_desc}，目录 {counts['expanded']} 个；"
                        f"可能目录内无媒体文件、扩展名未包含，或全在忽略清单中）")
        elif missing_paths and not unmatched_paths:
            # 归属映射明确、但容器内读不到 —— 最值得警惕的一类（挂载不一致）
            logger.info(f"[Rsync115Sync] v{self.plugin_version} {who}路径在本容器内不可见"
                        f"（{event_desc}，共 {len(missing_paths)} 个；"
                        f"路径前缀与映射一致但读不到，请检查宿主机目录是否已映射进容器）: "
                        f"{_brief_paths(missing_paths)}")
        elif unmatched_paths:
            mapping_desc = ", ".join((p.get("src") or "?") for p in self._sync_pairs) or "（尚未配置任何映射）"
            logger.info(f"[Rsync115Sync] v{self.plugin_version} {who}路径不在任何映射内"
                        f"（{event_desc}，共 {len(unmatched_paths)} 个）: "
                        f"{_brief_paths(unmatched_paths)}；当前映射的源目录: {mapping_desc}")
        else:
            logger.debug(f"[Rsync115Sync] v{self.plugin_version} {who}未入队"
                         f"（{event_desc}，空路径/扩展名被过滤 {counts['skipped']} 个）")
        return counts


    def _expand_ingest_path(self, file_path: str) -> Optional[List[str]]:
        """
        把候选路径按「目录 / 普通文件」分流。

        :return: `None`  = 这是**普通文件**，调用方按单文件判据处理；
                 `[...]` = 这是**目录**，元素是展开出的文件（空列表表示目录里没有
                 可同步的文件）。

        ⚠️ 返回值用 `is None` 区分，**不要**用真值判断调用：空列表是「目录存在但
        无可用文件」这一合法结果，把它当成「普通文件」会让调用方拿目录去做扩展名
        校验，最终回到「目录被静默吞掉」这个函数本来要修的问题上。

        为什么要按扩展名白名单**就地剪枝**而不是展开后再过滤：
        `os.walk` 一个 9KG 根目录会遍历其中每个目录项，而绝大多数是无关文件。
        用同一份扩展名表剪枝后，遍历量与真正要同步的文件数同阶，
        且语义与后面的过滤完全一致（不会出现「展开时放行、入队时又被拒」的分歧）。

        **目录必须展开**：目录名没有扩展名，直接进扩展名白名单必然被判 skipped ——
        而发送端最自然的「通知入库」就是推一个目录。那曾表现为
        `success=True`、入队 0 个、队列为空，发送端和用户都以为成功了。
        """
        try:
            if not os.path.isdir(file_path):
                return None
        except Exception:
            return None

        # 目录本身不需要扩展名校验；展开出的文件逐个交给调用方走同一套判据。
        # 复用 paths.valid_exts_of —— 与同步/搜索/补齐扫描**同一份口径**，
        # all_ext 映射返回 None 表示不过滤。自己再解析一次字段迟早会漂移。
        pair = _pair_for_path(file_path, self._sync_pairs) or {}
        wanted = _valid_exts_of(self._media_extensions, pair.get("all_ext", False))
        # 同样复用排除目录口径（@eaDir / #recycle 等），避免走进用户明确排除的目录 ——
        # 那既是性能问题，也会把排除目录里的文件错误入队。
        # getattr 兜底：本方法在 webhook 链路上被调用，而 `__new__` 构造的实例
        # （单测）或跨版本的旧数据文件可能没有该属性 —— 缺属性时不该让整条入库链路崩掉。
        excluded_dirs = _excluded_dir_names(
            getattr(self, "_exclude_patterns", self.DEFAULT_EXCLUDE_PATTERNS))

        found: List[str] = []
        truncated = False
        try:
            for root, dirnames, filenames in os.walk(file_path):
                dirnames[:] = [d for d in dirnames if d not in excluded_dirs]
                for name in sorted(filenames):
                    if wanted is not None:
                        ext = os.path.splitext(name)[-1].lstrip(".").lower()
                        if ext not in wanted:
                            continue
                    found.append(os.path.join(root, name))
                    if len(found) >= self.DIR_EXPAND_LIMIT:
                        truncated = True
                        break
                if truncated:
                    break
        except Exception as err:
            logger.debug(f"[Rsync115Sync] 展开目录失败（按空目录处理）: {file_path} — {err}")
            return []

        if truncated:
            logger.warning(f"[Rsync115Sync] 目录 {file_path} 内可同步文件超过 "
                           f"{self.DIR_EXPAND_LIMIT} 个上限，本次只处理前 "
                           f"{self.DIR_EXPAND_LIMIT} 个；建议改为推送具体子目录，"
                           f"否则一轮同步会同时上传过多文件。")
        # 排序保证同一目录多次推送的入队顺序稳定（便于对照日志与队列）
        return sorted(found)


    def _collect_sibling_files(self, file_path: str, pair: Dict[str, Any]) -> Optional[List[str]]:
        """
        `all_ext` 映射的兜底：把**同一目录**下的其它文件一并纳入本次入队。

        Sibling expansion for `all_ext` pairs: when a single file is announced,
        every other file in the **same directory** is enqueued with it.

        为什么必须有这一步（2026-09-22 真机反馈）：
        「9KG 下配置的是所有文件都上传，在 webhook 入库后，进行上传时，
        没有把媒体文件所在目录下其他文件一并上传」。原因是整条链路
        （扩展名白名单 → 冷却队列 → `--files-from`）**以文件为粒度**，
        发送端推来一个文件路径时，同目录的其它文件永远拿不到冷却资格 ——
        于是永远不上传。而 `all_ext` 配置项的字面含义正是「这个目录下的
        文件全都要上传」，用户不会预期「只有被点到名的那一个」。

        为什么只在 `all_ext` 下生效：默认映射的上传范围是**扩展名白名单**，
        顺手扩大范围等于绕过用户「只同步视频+字幕」的配置意图，每次入库都
        静默多传文件、多耗 115 风控配额。

        为什么只取一层（不递归子目录）：本方法兜的是「一部电影被放在一个
        目录里」这个真实入库形态。递归会把 `Season 01/` 之类的层级一次性拉进来，
        而那是「推目录」这条路的语义（见 `_expand_ingest_path`）—— 两条路的
        边界必须清晰，否则一次通知能膨胀成整季甚至整库。
        `sibling_files` 里每一项都是**绝对路径**，且**不保证**在映射内或存在：
        children 仍逐个走 `_enqueue_one_path` 的同一套判据（扩展名 / 忽略清单 /
        幂等 / 待补扫升级），本方法不额外放行任何东西。

        :return: `None` = 不属于 `all_ext` 映射（或不是普通文件），调用方只处理
                 被点到名的那个文件；`[...]` = 该目录下参与本轮判定的文件
                 （**含** `file_path` 自身，便于调用方原样遍历）。
        """
        if not (pair or {}).get("all_ext", False):
            return None
        try:
            if not os.path.isfile(file_path):
                return None
        except OSError:
            return None

        parent = os.path.dirname(file_path)
        try:
            names = sorted(os.listdir(parent))
        except OSError as err:
            # 列不了目录（权限/竞态）不该让整条入库链路崩掉：退化成单文件入队，
            # 被点到名的那个文件仍然会入队。
            logger.debug(f"[Rsync115Sync] all_ext 同目录展开失败（按单文件处理）: "
                         f"{parent} — {err}")
            return None

        # 排除目录口径与遍历层一致（补传前置扫描用同一份 patterns），
        # 否则同一个目录在两条路上结果不同，用户无法解释。
        excluded_dirs = _excluded_dir_names(
            getattr(self, "_exclude_patterns", self.DEFAULT_EXCLUDE_PATTERNS))
        # 上限**含被点到名的文件本身**：先给它留一个位置，再枚举同级文件。
        # 若反过来（先枚举到满、最后硬塞进去），总量会变成 LIMIT+1 ——
        # 上限就成了「大约」，而这类上限一旦是「大约」就等于没有。
        room = max(0, self.SIBLING_EXPAND_LIMIT - 1)
        siblings: List[str] = []
        truncated = 0
        for name in names:
            full = os.path.join(parent, name)
            if full == file_path:
                continue
            try:
                if not os.path.isfile(full):
                    continue
            except OSError:
                continue
            if _is_junk_file_name(name):
                # 垃圾文件在白名单层也会被 `..*` 排除规则挡掉（rsync 的 --exclude
                # 在本插件是**无条件**追加的），此处提前剪掉既省一次判定，
                # 也让计数不虚高。
                continue
            if name in excluded_dirs:
                continue
            if len(siblings) >= room:
                truncated += 1
                continue
            siblings.append(full)

        if truncated:
            # 截断必须留痕：静默少入队会让用户以为文件已在排队，实际永远轮不到
            logger.warning(f"[Rsync115Sync] all_ext 目录 {parent} 内文件超过 "
                           f"{self.SIBLING_EXPAND_LIMIT} 个上限，"
                           f"{truncated} 个未纳入本批；建议把该类目录拆分为子目录，"
                           f"或改用「推送目录」方式通知（两种方式语义相同）")
        # 被点到名的文件**一定**在结果里：它是发送端唯一的明确意图，
        # 无论它叫 `._x` 还是恰好排在上限之外，都不能被兜底逻辑挤掉。
        siblings.insert(0, file_path)
        return siblings


    def _handle_webhook_event(self, event: Event):
        """
        处理宿主广播的 WebhookMessage：只认「入库类」事件 + 已启用的来源渠道。

        Handle a host-broadcast WebhookMessage. Only ingest-type events from an
        enabled channel are accepted; everything else returns immediately.

        两个必查项，缺一个都会产生静默的错误行为：

        1. **按 channel 过滤** —— 多个插件会同时订阅 WebhookMessage（仓库内
           watchsync / mediaservermsg 都订阅了），各插件必须只处理自己的来源。
           不滤的话，本插件会去处理别的媒体服务器推送的播放事件。
        2. **按事件名过滤（白名单）** —— 播放类事件同样携带 Item.Path。
           不过滤的后果是：**用户每看一集，那集就被重新入队并再上传一次**。
        """
        if not self._enabled:
            return
        # 开关语义：webhook 与整理事件都是「入库来源」，共用同一个 listen_transfer
        # 总闸。分成两个开关会让用户遇到「关了一个、另一个还在悄悄入队」。
        if not self._listen_transfer:
            return

        event_data = getattr(event, "event_data", None)
        if not event_data:
            return

        channel = _wh.channel_of(event_data)
        # 只处理**我们自己认领的**报文：认领时构造的 `WebhookEventInfo.channel`
        # 恒为 `WEBHOOK_TARGET`，所以这条判据等价于「本事件由本插件的
        # webhook_parser 认领而来」。
        #
        # 为什么不再按「来源渠道白名单」过滤（原先默认放行 `emby`）：
        # 本插件的入口只认显式发给自己的报文（`source=rsync115sync`），
        # 别的媒体服务器推来的入库事件由**平台自己的解析器**处理 ——
        # 用户的价值也不需要我们来兜（平台原生支持 `source=<实例名>`）。
        # 两边都不该管对方的事，一份渠道白名单只会带来两个副作用：
        #   · 默认只有 `emby`，用 Jellyfin 的用户的 B 路悄悄失效；
        #   · 别人推来的播放类事件要走到这里才被事件名白名单挡住，
        #     白白多一层误判面。
        # 改成「只认自己的认领结果」后，语义与入口判据完全一致，配置项也随之删除。
        # Only our own claims are handled: `channel` is set to WEBHOOK_TARGET when we
        # claim. Other senders belong to the platform's own parsers, so the old
        # channel allow-list was both redundant and a footgun (default `emby` only).
        if channel != self.WEBHOOK_TARGET:
            # 明确留痕（debug 级）：排查「事件到了没有」时，
            # 第一件要确认的就是 channel 到底是什么。
            logger.debug(f"[Rsync115Sync] webhook 事件不是本插件认领的，忽略"
                         f"（channel={channel or '空'}，只处理={self.WEBHOOK_TARGET}）")
            return

        event_name = str(_wh.read_field(event_data, "event", "") or "")
        server_name = str(_wh.read_field(event_data, "server_name", "") or "")
        shape = _wh.describe_payload(event_data)
        # 计数点放在**渠道过滤之后**：别的媒体服务器推的播放事件也会走到这里，
        # 把它们计进 received 会让看板上的数字虚高，用户以为 webhook 配得很成功。
        if not _wh.is_ingest_event(event_name):
            self._note_webhook(channel=channel, event=event_name, source=server_name,
                               shape=shape)
            logger.debug(f"[Rsync115Sync] webhook 非入库类事件，忽略（event={event_name or '空'}）")
            return

        raw_paths, path_source = _wh.extract_paths(event_data)
        if not raw_paths:
            # 拿不到路径 = 报文结构还没对齐。只记 debug，不刷 info：
            # 播放类噪声已经挡在前面了，这里能剩下的通常只是刮削更新之类。
            # 留结构摘要（`last_payload_shape`）：这是「字段名对不对得上」的最小线索，
            # 而完整报文的值形态属于开发期对齐字段用的信息，不进运行态。
            self._note_webhook(channel=channel, event=event_name, source=server_name,
                               shape=shape, unrecognized=True, action="未识别")
            logger.debug(f"[Rsync115Sync] webhook 未取到入库路径"
                         f"（event={event_name}，channel={channel}，报文结构={shape}）")
            return

        counts = self._enqueue_ingest_paths(
            raw_paths, source="Webhook(宿主)",
            event_desc=f"event={event_name}，channel={channel}，"
                       f"server={server_name or '未知'}，路径来源={path_source}")
        self._note_webhook(channel=channel, event=event_name, source=server_name,
                           shape=shape, ingested=counts.get("added", 0),
                           action="入队" if counts.get("added", 0) else "未入队")


    def _scan_source_cursor(self) -> int:
        """
        源端游标扫描：入库发现的**主通道**，也是完整性的唯一承担者。

        Source-root cursor scan — the primary ingest channel.

        判据与 `sync_to_115.sh` 同构：

            游标文件里记着每个映射「上次成功同步的时刻」
            → `os.walk` 源端，挑出 mtime 晚于（游标 - 重叠窗口）的文件
            → 交给 `_enqueue_ingest_paths` 走**与 webhook 完全相同**的入队判据
            → 只有真的入队成功才推进游标

        为什么它能做到「不漏」：它不依赖任何外部通知。整理入库、手动放进媒体库、
        外部工具搬入、MoviePilot 之外的下载完成，乃至插件重载/重启期间发生的一切，
        只要文件在映射的源目录里，mtime 就会被下次扫描看见。
        它取代了宿主的整理完成事件订阅 —— 后者有四个静默失效点（见文件头注释），
        且 durable outbox 不重放。

        为什么它能做到「不多传」：
          1. 已入队的 key 不重复入队（`_pending_queue` 幂等）；
          2. 已就绪的文件由 rsync `--size-only` 判为无需传输，是空操作；
          3. 老文件被 touch（刮削写 nfo、下载器续传、套件刷时间戳）只会让它
             重新落入重叠窗口，但冷却基准取 `min(发现时刻, mtime)`，不会因此变新;
          4. 游标只在**成功入队之后**推进 —— 失败的那一批下轮还会被看见。

        ⚠️ 与旧 `_scan_missed_ingest` 的三处关键差异（**不要退回旧写法**）：

        | | 旧实现 | 本实现 |
        |---|---|---|
        | 判据 | 「mtime 晚于**上次扫描时间**」 | 「mtime 晚于**游标 - 重叠窗口**」 |
        | 入队去向 | `_missed_queue`（**无条件跳过冷却**） | `_pending_queue`（正常冷却） |
        | 游标推进 | **无条件**推进（入队失败也推） | 仅在成功入队后推进 |
        | 由谁驱动 | 挂在同步 cron 内部（会被补传饿死） | 独立 service，cron `*/30` |

        旧实现那三条的合成效果是：「扫描刚发现一个 10 秒前刚落地的文件 →
        判为『错过的』→ 不吃冷却 → 本轮上传」。而源端扫描**没有"文件写完了"
        这个信号**，正在写入的文件 mtime 恰恰是最新的 —— 那个组合会稳定地
        制造「传到一半源文件还在变」的中断，也就是 DEVELOPMENT §3.10 记录的
        云端残留。新实现把冷却入口还给扫描发现的文件，正是为了堵住它。

        成本：每轮**每映射一次** `os.walk`，纯本地目录遍历，不触碰 115 挂载点，
        因此零 115 API 请求、不触发风控。与补传前置扫描（`_api_backfill_scan`）
        的成本性质相同，只是节奏独立（默认 cron `*/30`）。

        :return: 本次新入队的文件数 / number of files newly enqueued
        """
        now_ts = time.time()
        # 从包根动态取：测试/宿主 patch 的是 `app.plugins.rsync115sync._ingest_stamp`
        # 与 `_today_start_ts`，导入期绑定值会绕过这些注入点。
        _ingest_stamp = _root_helper("_ingest_stamp")
        _today_start_ts = _root_helper("_today_start_ts")
        total_added = 0
        sidecar_cursor_map = getattr(self, "_sidecar_copy_cursor", None)
        if not isinstance(sidecar_cursor_map, dict):
            sidecar_cursor_map = {}
        sidecar_exts: set = set()
        raw_sidecar_exts = getattr(
            self, "_sidecar_copy_extensions", self.DEFAULT_SIDECAR_COPY_EXTENSIONS)
        if any(bool(p.get("copy_sidecars", False)) for p in self._sync_pairs):
            sidecar_exts, sidecar_rejected = _sidecar_copy.parse_extensions(
                raw_sidecar_exts, self.DEFAULT_SIDECAR_COPY_EXTENSIONS)
            if (sidecar_rejected
                    and getattr(self, "_sidecar_exts_warned_for", None) != raw_sidecar_exts):
                self._sidecar_exts_warned_for = raw_sidecar_exts
                logger.warning(
                    f"[Rsync115Sync] 刮削文件扩展名忽略危险项: "
                    f"{', '.join(sidecar_rejected)}（.strm 指针文件不可被覆盖）")
        for pair in self._sync_pairs:
            src_root = (pair.get("src") or "").strip().rstrip("/")
            pair_name = _pair_name(pair)
            if not src_root or not os.path.isdir(src_root):
                continue

            sidecar_active = False
            sidecar_rels: List[str] = []
            sidecar_strm = ""
            sidecar_baseline = 0.0
            sidecar_since = 0.0
            if bool(pair.get("copy_sidecars", False)):
                skip_reason = self._sidecar_copy_skip_reason(pair, self._sync_pairs)
                if skip_reason:
                    self._sidecar_warn_once(pair_name, skip_reason)
                else:
                    self._sidecar_clear_skip_warning(pair_name)
                    sidecar_strm = _strm_root(pair)
                    saved_cursor, saved_strm = _sidecar_copy.parse_cursor_entry(
                        sidecar_cursor_map.get(pair_name))
                    if saved_cursor <= 0.0 or saved_strm != sidecar_strm:
                        sidecar_baseline = _today_start_ts()
                        logger.info(
                            f"[Rsync115Sync] [{pair_name}] 刮削文件复制基线取当日 0 点"
                            f"（strm 目录={sidecar_strm}）")
                    else:
                        sidecar_baseline = saved_cursor
                    sidecar_since = sidecar_baseline - self._SOURCE_CURSOR_OVERLAP_SECS
                    sidecar_active = True

            # 游标缺失 = 该映射第一次扫描：用「当日 0 点」作基线。
            # 与 shell 的 `--since` 缺省一致，好处是**今天已入库的存量天然被覆盖**
            # —— 不需要单独的「只记不入队」引导阶段（那会让今天入库的文件成为
            # 永久漏：既不在游标的历史里，也永远不会再"变新"）。
            # ⚠️ 不要改成"建立基线时只记不入队"：那正是上面说的永久漏。
            cursor = float(self._source_cursor.get(pair_name) or 0.0)
            if cursor <= 0.0:
                cursor = _today_start_ts()
                self._source_cursor[pair_name] = cursor
                logger.info(f"[Rsync115Sync] [{pair_name}] 首次源端扫描：基线取当日 0 点"
                            f"（{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(cursor))}）")

            # 重叠窗口：判据的比较是严格大于，而多个文件在同一秒落盘很常见
            #（整季批量拷贝、SMB 一次写入）。若某文件的时间戳恰好等于游标，
            # 严格比较会让它**每次都落在窗口外、永久跳过**。
            # 往后退一个窗口后，最坏情况只是重复扫到已入队的文件 —— 那由队列
            # 幂等吸收，代价为零；而漏掉是永久损失。代价不对称，故取重叠。
            #
            # ⚠️ 这个窗口只防"同一秒"，**防不住**"时间戳被保留但落地更晚"——
            # 后者相差可达几十分钟，必须靠 `_ingest_stamp` 的 ctime 兜底。
            # 两者是互补的，不要因为加了 ctime 就删掉它（同秒批量仍会重复扫到，
            # 那正是窗口负责吸收的）。
            since = cursor - self._SOURCE_CURSOR_OVERLAP_SECS
            # getattr 兜底：本方法会被 service 直接调用，而 `__new__` 构造的实例
            # （单测）或跨版本的旧数据文件可能没有该属性 —— 缺属性时不该让
            # **整条发现通道**崩掉（那正是最难自查的一类失效）。与
            # `_expand_ingest_path` 同款处理。
            excluded_dirs = _excluded_dir_names(
                getattr(self, "_exclude_patterns", self.DEFAULT_EXCLUDE_PATTERNS))

            candidates: List[str] = []
            for dirpath, dirnames, filenames in os.walk(src_root):
                dirnames[:] = [d for d in dirnames if d not in excluded_dirs]
                for fn in filenames:
                    full = os.path.join(dirpath, fn)
                    try:
                        # ⚠️ 判据是 `_ingest_stamp`（max(mtime, ctime)），**不是** mtime。
                        # 只看 mtime 会让「保留旧时间戳的硬链接/cp -p」永久漏扫 ——
                        # 文件落地时刻晚于游标、mtime 却早于游标，每轮都被判"不新"。
                        # 实测漏掉过整季 14 集（v0.5.10）。详见 `_ingest_stamp` 的说明。
                        stamp = _ingest_stamp(full)
                    except OSError:
                        continue
                    if sidecar_active and stamp > sidecar_since:
                        rel = os.path.relpath(full, src_root).replace(os.sep, "/")
                        if self._is_sidecar_copy_candidate(pair_name, rel, sidecar_exts):
                            sidecar_rels.append(rel)
                    if stamp <= since:
                        continue
                    candidates.append(full)

            if sidecar_active:
                next_cursor = sidecar_baseline
                try:
                    copy_result = self._copy_sidecars_for_pair(
                        pair_name, src_root, sidecar_strm, sidecar_rels)
                    if int(copy_result.get("failed", 0)) == 0:
                        next_cursor = now_ts
                except Exception as err:
                    logger.warning(
                        f"[Rsync115Sync] [{pair_name}] 刮削文件复制异常（已忽略，"
                        f"下轮重试）: {err}")
                new_entry = {"cursor": next_cursor, "strm_dir": sidecar_strm}
                if sidecar_cursor_map.get(pair_name) != new_entry:
                    sidecar_cursor_map[pair_name] = new_entry

            if not candidates:
                # 没有任何候选也要推进游标：否则一个安静期很长的映射会让游标
                # 永远停在原地，下次一旦有新文件，窗口会往回退到很久以前，
                # 把期间所有落在窗口内的文件一次性全捞进来。
                self._source_cursor[pair_name] = now_ts
                continue

            # 与 webhook 走**同一个入口**：扩展名闸门、忽略清单、幂等、
            # 目录展开、all_ext 同目录兜底全部共用，判据不可能漂移。
            counts = self._enqueue_ingest_paths(
                candidates, source="源端扫描", from_scan=True,
                event_desc=f"映射={pair_name}，游标={time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(cursor))}"
                           f"，候选={len(candidates)}")
            added = int(counts.get("added", 0))
            total_added += added

            # ⚠️ 只在**成功入队之后**推进游标。若这里无条件推进（旧实现的写法），
            # 一次落盘失败或异常就会让整批候选永久丢失 —— 游标越过了它们，
            # 而它们从未进过队列，任何一轮同步都不会再取。
            # ⚠️ 推进到 now_ts 而不是"最大 mtime"：now_ts 是保守值，只会重复扫，
            # 不会跳过任何在扫描期间落地的文件。
            self._source_cursor[pair_name] = now_ts

        self._source_scan_last = now_ts
        self.save_data("source_cursor", self._source_cursor)
        self._sidecar_copy_cursor = sidecar_cursor_map
        self.save_data("sidecar_copy_cursor", sidecar_cursor_map)
        self.save_data("source_scan_last", self._source_scan_last)
        if total_added:
            logger.info(f"[Rsync115Sync] 🔍 源端扫描：{total_added} 个新文件已入冷却队列"
                        f"（{self._delay_hours}h 后上传；映射 {len(self._sync_pairs)} 组）")
        else:
            logger.debug(f"[Rsync115Sync] 源端扫描完成：无新文件（映射 {len(self._sync_pairs)} 组）")
        return total_added


    def _restore_sidecar_cursor(self) -> None:
        """从持久化恢复刮削伴生文件复制游标；损坏项回退到 0 以走当日 0 点基线。"""
        saved_sidecar_cursor = self.get_data("sidecar_copy_cursor") or {}
        restored: Dict[str, Dict[str, Any]] = {}
        if isinstance(saved_sidecar_cursor, dict):
            for key, value in saved_sidecar_cursor.items():
                if isinstance(value, dict):
                    cursor_ts, strm_value = _sidecar_copy.parse_cursor_entry(value)
                    restored[str(key)] = {"cursor": cursor_ts, "strm_dir": strm_value}
        self._sidecar_copy_cursor = restored


    def _sidecar_copy_skip_reason(self, pair: Dict[str, Any],
                                  all_pairs: List[Dict[str, Any]]) -> str:
        """
        刮削伴生文件复制的前置护栏；返回跳过原因，空串表示可执行。

        Returns a skip reason when the pair cannot copy safely: missing src or
        strm_dir, src overlapping strm_dir, or strm_dir overlapping another
        mapping's src or strm_dir (which would feed copied files back into that
        mapping's upload queue or let two mappings overwrite each other).
        """
        src_root = _src_root(pair)
        strm_dir = _strm_root(pair)
        if not src_root:
            return "未填写本地源目录"
        if not strm_dir:
            return "未配置 strm 目录"
        if _paths_overlap(src_root, strm_dir):
            return "源目录与 strm 目录重叠"
        for other in all_pairs or []:
            if other is pair:
                continue
            if _paths_overlap(strm_dir, _src_root(other)):
                return "strm 目录与其它映射的源目录重叠"
            other_strm = _strm_root(other)
            # 共用 strm 目录只在双方都开启复制时才冲突；中转映射与主映射
            # 共用 strm 目录但中转侧不复制，此时应允许主映射复制。
            if (other_strm and bool(other.get("copy_sidecars", False))
                    and _paths_overlap(strm_dir, other_strm)):
                return "strm 目录与其它映射的 strm 目录重叠"
        return ""


    def _sidecar_warn_once(self, pair_name: str, reason: str) -> None:
        """同一原因只告警一次，原因不变时后续轮次降级 debug，避免刷屏。"""
        warned = getattr(self, "_sidecar_skip_warned", None)
        if not isinstance(warned, dict):
            warned = {}
            self._sidecar_skip_warned = warned
        if warned.get(pair_name) != reason:
            warned[pair_name] = reason
            logger.warning(f"[Rsync115Sync] [{pair_name}] 刮削文件复制已跳过：{reason}")
        else:
            logger.debug(f"[Rsync115Sync] [{pair_name}] 刮削文件复制已跳过：{reason}")


    def _sidecar_clear_skip_warning(self, pair_name: str) -> None:
        """配置恢复正常后清除该映射的告警去重标记。"""
        warned = getattr(self, "_sidecar_skip_warned", None)
        if isinstance(warned, dict):
            warned.pop(pair_name, None)


    def _is_sidecar_copy_candidate(self, pair_name: str, rel: str,
                                   sidecar_exts: set) -> bool:
        """判断相对路径是否应作为刮削伴生文件复制候选（扩展名、垃圾文件与忽略规则）。"""
        fn = rel.rsplit("/", 1)[-1]
        if not _sidecar_copy.is_sidecar_name(fn, sidecar_exts):
            return False
        if _is_junk_file_name(fn):
            return False
        rules = getattr(self, "_ignored_rules", None) or []
        if _ignore_is_ignored(f"{pair_name}:{rel}", rules):
            return False
        return True


    def _copy_sidecars_for_pair(self, pair_name: str, src_root: str,
                                strm_dir: str, rels: List[str]) -> Dict[str, Any]:
        """对单个映射执行侧车批量复制并按结果写日志。"""
        result = _sidecar_copy.copy_sidecar_files(src_root, strm_dir, rels)
        copied = int(result.get("copied", 0))
        skipped = int(result.get("skipped", 0))
        gone = int(result.get("gone", 0))
        failed = int(result.get("failed", 0))
        if failed:
            failed_paths = list(result.get("failed_paths") or [])
            first_rel = failed_paths[0] if failed_paths else ""
            first_err = (result.get("errors") or {}).get(first_rel, "")
            logger.warning(
                f"[Rsync115Sync] [{pair_name}] 刮削文件复制失败 {failed} 个"
                f"（复制 {copied}，跳过 {skipped}）: {_brief_paths(failed_paths)}"
                + (f"；首个错误: {first_rel}: {first_err}" if first_err else ""))
        elif copied:
            logger.info(
                f"[Rsync115Sync] [{pair_name}] 刮削文件已复制到 strm 目录: "
                f"复制 {copied}，跳过 {skipped}"
                + (f"，源已消失 {gone}" if gone else ""))
        elif rels:
            logger.debug(
                f"[Rsync115Sync] [{pair_name}] 刮削文件无需复制: 跳过 {skipped}"
                + (f"，源已消失 {gone}" if gone else ""))
        else:
            logger.debug(f"[Rsync115Sync] [{pair_name}] 刮削文件复制：本轮无候选")
        return result


    def _scan_source_cursor_safe(self) -> int:
        """
        源端扫描的 service 入口：异常兜底 + 运行态落盘。

        为什么要有这一层：扫描是**定时 service**，宿主把它丢到调度线程里跑；
        未捕获的异常会被记成「插件错误」，而这只是发现层的一次失败 ——
        下一轮（默认 30 分钟后）会重新扫到同一批文件（游标没推进），自愈。
        所以这里最该做的是**记日志并让本轮安静结束**，而不是抛出。
        """
        if not self._enabled or not self._source_scan_enabled:
            return 0
        try:
            return self._scan_source_cursor()
        except Exception as err:
            logger.error(f"[Rsync115Sync] 源端扫描异常（已兜底，下一轮会重扫同一批）: {err}")
            logger.debug(f"[Rsync115Sync] 源端扫描异常堆栈:\n{traceback.format_exc()}")
            return 0


    def webhook_parser(self, body: Any, form: Any, args: Any) -> Any:
        """
        认领**显式发给本插件**的 webhook 报文，其余一律 `None`（= 我不认领）。

        Claim webhook payloads explicitly addressed to this plugin. Returns None
        for everything else, so the host's own Emby/Jellyfin/Plex parsers keep
        working — returning a non-empty result here would short-circuit them.

        认领成功时返回宿主契约要求的 `WebhookEventInfo`（不是本插件自造的类型）：
        宿主会把它直接交给 eventmanager，类型不符或返回 `None` 都会让整条链静默结束。
        """
        try:
            if not getattr(self, "_enabled", False) or not getattr(self, "_listen_transfer", True):
                return None
            query = self._query_of(args)
            if not self._claims_for_us(form, body, query):
                # 没写着发给本插件 → 正常情况（宿主每条 Emby 报文都会走到这里）。
                # 只记 debug：这是**高频**路径，打 info 会刷屏。
                logger.debug("[Rsync115Sync] webhook 报文未声明发往本插件，不认领")
                return None
            # 从这里往下：报文**明确写着是给我们的**。到了这一步就不允许再「静默」了 ——
            # 用户已经按文档在发送端填了 source=rsync115sync，若最终什么都没发生，
            # 他手里必须有可自查的线索（这正是「看不到任何日志」那次的教训）。
            self._note_webhook_claim_attempt(body, form, query)
            raw_paths = self._paths_from_webhook_request(body, form, query)
            if not raw_paths:
                logger.info(f"[Rsync115Sync] webhook 报文声明发往本插件，但**取不到任何路径** ——"
                            f"请照下一条日志的报文样本核对字段名（发送端字段需出现在"
                            f" webhook.PATH_FIELD_CANDIDATES 或嵌套容器表内）。"
                            f"报文结构={_wh.describe_payload(self._webhook_body_of(body, form, query))}")
                return None
            # 判据 3：必须真能归属到本插件的某个映射。不满足说明这条报文不是给我们的
            # （或路径形态对不上），此时**认领了反而更糟** —— 既吞掉报文，又什么都做不成。
            own = [_pair_for_path(p, self._sync_pairs or []) for p in raw_paths]
            if not any(own):
                mapping_desc = ", ".join((p.get("src") or "?") for p in (self._sync_pairs or [])) \
                    or "（尚未配置任何映射）"
                logger.info(f"[Rsync115Sync] webhook 报文声明发往本插件，但取到的路径"
                            f"**不属于任何映射**，不认领（避免短路宿主解析器）: "
                            f"{_brief_paths(raw_paths)}；当前映射的源目录: {mapping_desc}")
                return None
            return _root_helper("_webhook_event_info_class")()(
                event="library.new",
                channel=self.WEBHOOK_TARGET,
                server_name=self.WEBHOOK_TARGET,
                item_path=raw_paths[0],
                json_object={"paths": raw_paths},
            )
        except Exception as err:  # 认领判定异常绝不能影响宿主其它 provider
            logger.debug(f"[Rsync115Sync] webhook_parser 认领判定异常（已忽略）: {err}")
            return None


    def _webhook_body_of(self, body: Any, form: Any, query: Any) -> Any:
        """
        把三种载体合成一份「可摘要/可采样」的报文，供日志与看板展示。

        与 `_paths_from_webhook_request` 的区别：那个按优先级**取路径**，找到就返回；
        这个只为**展示**而合并全部载体 —— 发送端把 JSON 塞在 form 的 `data` 字段里时，
        只用 body 做摘要会得到空报文，用户照着看不出任何东西。
        """
        merged: Dict[str, Any] = {}
        if isinstance(query, dict):
            merged.update(query)
        for source in (form, body):
            if not source:
                continue
            if isinstance(source, (bytes, bytearray)):
                try:
                    source = bytes(source).decode("utf-8", "replace")
                except Exception:
                    continue
            if isinstance(source, str):
                text = source.strip()
                if not text:
                    continue
                try:
                    import json
                    parsed = json.loads(text)
                except Exception:
                    parsed = None
                if isinstance(parsed, dict):
                    merged.update(parsed)
                elif parsed is not None:
                    merged["_body"] = parsed
                else:
                    merged["_body"] = text
                continue
            try:
                merged.update(dict(source))
            except Exception:
                continue
        return merged


    def _note_webhook_claim_attempt(self, body: Any, form: Any, query: Any) -> None:
        """
        记下「一个声明发给本插件的报文到了」。

        与 `_handle_webhook_event` 里的计数分工：那里统计的是**宿主广播回来的事件**
        （只覆盖成功认领的那条路），这里统计的是**宿主解析入口收到的东西**。
        只有后者能区分「报文没到插件」与「到了但认领失败」—— 那次排查里两者
        观察到的现象完全一样（都没有日志），而修法完全不同。
        """
        stat = self._webhook_stat_now()
        stat["claimed"] = int(stat.get("claimed", 0)) + 1
        payload = self._webhook_body_of(body, form, query)
        stat["last_claimed_ts"] = time.time()
        stat["last_claimed_shape"] = _wh.describe_payload(payload)
        try:
            self.save_data("webhook_stat", stat)
        except Exception:
            pass
        # 记一条「平台解析入口到达」（不带报文值）。它是「请求到底有没有到插件」
        # 的唯一凭据 —— 与「收到事件」之差就是「到了却没认领」，那次排查缺的正是它。
        try:
            self._note_webhook(source="宿主解析入口", shape=stat["last_claimed_shape"],
                               action="已到达·待认领")
        except Exception:
            pass
        logger.debug(f"[Rsync115Sync] webhook 报文声明发往本插件，开始认领判定："
                     f"{stat['last_claimed_shape']}")


    @staticmethod
    def _iter_flat_items(source: Any):
        """把 dict / QueryParams / 原始 bytes / 字符串归一成 (key, value) 迭代。"""
        if not source:
            return
        if isinstance(source, (bytes, bytearray)):
            try:
                source = source.decode("utf-8", "ignore")
            except Exception:
                return
        if isinstance(source, str):
            text = source.strip()
            if not text:
                return
            if text.startswith("{"):
                try:
                    import json
                    source = json.loads(text)
                except Exception:
                    return
            else:
                try:
                    from urllib.parse import parse_qsl
                    yield from ((k.lower(), v) for k, v in parse_qsl(text))
                except Exception:
                    return
                return
        if isinstance(source, dict):
            yield from ((str(k).lower(), v) for k, v in source.items())
            return
        # QueryParams / Multidict / form 等：都支持 items()
        items = getattr(source, "items", None)
        if callable(items):
            try:
                yield from ((str(k).lower(), v) for k, v in items())
            except Exception:
                return


    @classmethod
    def _paths_from_webhook_request(cls, body: Any, form: Any, args: Any) -> List[str]:
        """按 form → body → args 的顺序取出候选入库路径（各家发送端载体不一）。"""
        import json

        for source in (form, body):
            candidate: Any = None
            if isinstance(source, (bytes, bytearray)):
                try:
                    source = bytes(source).decode("utf-8", "ignore")
                except Exception:
                    continue
            if isinstance(source, str):
                text = source.strip()
                if not text:
                    continue
                try:
                    candidate = json.loads(text)
                except Exception:
                    from urllib.parse import parse_qsl
                    candidate = dict(parse_qsl(text)) or None
            elif source:
                candidate = dict(source) if not isinstance(source, dict) else source
            if isinstance(candidate, dict) and candidate.get("data"):
                # Emby 把 JSON 塞在 form 的 `data` 字段里（见 emby.py 的解析实现）
                inner = candidate.get("data")
                if isinstance(inner, str):
                    try:
                        candidate = json.loads(inner)
                    except Exception:
                        pass
                elif isinstance(inner, dict):
                    candidate = inner
            if candidate:
                paths, _ = _wh.extract_paths(candidate)
                if paths:
                    return paths
        if args:
            paths, _ = _wh.extract_paths(dict(args))
            if paths:
                return paths
        return []


    def _webhook_stat_now(self) -> Dict[str, Any]:
        """
        取运行态（缺失时按模板补全）—— 每个读写点都必须走它。

        为什么不能直接 `self._webhook_stat`：本插件的单测与部分宿主路径用
        `__new__` 构造实例（不跑 `__init__`），此时该属性不存在。为看板/统计这类
        旁路功能抛 AttributeError，会把「入库本身完全正常」的情况表现成异常，
        是本项目已记录过的一类缺陷（DEVELOPMENT.md 8.5：只有实例化才能暴露）。
        """
        stat = getattr(self, "_webhook_stat", None)
        if not isinstance(stat, dict):
            stat = self._wh_stat()
            self._webhook_stat = stat
        else:
            for key, default in self._wh_stat().items():
                stat.setdefault(key, default)
        return stat


    def _note_webhook(self, *, channel: str = "", event: str = "", source: str = "",
                      shape: str = "", ingested: int = 0, rejected: bool = False,
                      unrecognized: bool = False,
                      action: str = "") -> None:
        """
        记录一次 webhook 到达/入队/被拒，供看板与日志回答「这条路到底通不通」。

        为什么值得专门做一份运行态：webhook 是全插件唯一**由外部发起**的入口，
        出问题时用户手里没有任何可自查的证据 —— 发送端显示 200、插件日志一片
        安静、看板队列不增长。把「收到几条 / 入队几条 / 拒了几条 / 最后一次报文的
        字段结构」记下来，才能把问题定位到具体是哪一环。
        """
        stat = self._webhook_stat_now()
        stat["received"] = int(stat.get("received", 0)) + 1
        stat["ingested"] = int(stat.get("ingested", 0)) + max(0, int(ingested))
        if rejected:
            stat["rejected"] = int(stat.get("rejected", 0)) + 1
        if unrecognized:
            stat["unrecognized"] = int(stat.get("unrecognized", 0)) + 1
        stat["last_ts"] = time.time()
        if channel:
            stat["last_channel"] = channel
        if event:
            stat["last_event"] = event
        if source:
            stat["last_source"] = source
        if shape:
            stat["last_payload_shape"] = shape
        # 注：这里曾有「最近报文样本」的采集（含值、截断脱敏）。随看板样本区
        # 一并移除 —— 它的唯一消费者就是那块区域。保留采集等于让插件持续抓取
        # 并落盘完整报文体（再脱敏也仍是用户数据）而无人读取。
        try:
            self.save_data("webhook_stat", stat)
        except Exception:
            pass  # 运行态落盘失败绝不能影响入库本身


    def _find_sidecar_files(self, src_dir: str, rel_media: str,
                            cache: Optional[Dict[str, Optional[List[str]]]] = None) -> List[str]:
        """
        查找与某个媒体文件同主名的伴生字幕文件（本地扫描，不访问 115）。

        Find sidecar subtitle files sharing the stem of a media file.
        Pure local scan — never touches the 115 mount.

        例 / example: `剧名/剧名 S01E01.mkv` → `剧名/剧名 S01E01.zh.srt`、`…S01E01.ass`

        真实场景中入库的往往是整集（媒体 + 外挂字幕），若只同步媒体，
        字幕会被遗漏且永不触发同步。
        A real ingest unit is a whole episode (video + external subtitles). If
        only the media file is queued, the subtitles are missed and never get a
        chance to sync.

        :param cache: 可选的目录列举缓存，批量扫描时由调用方传入以消除重复 listdir
        """
        src_f = os.path.join(src_dir, rel_media)
        parent_rel = os.path.dirname(rel_media)
        parent_abs = os.path.dirname(src_f)
        stem = os.path.splitext(os.path.basename(rel_media))[0]

        names = self._list_dir_cached(cache, parent_abs) if cache is not None \
            else self._list_dir_cached({}, parent_abs)
        if names is None:
            return []

        sidecars: List[str] = []
        prefix = f"{stem}."
        base_name = os.path.basename(rel_media)
        for name in names:
            if name == base_name:
                continue
            # 仅认“主名 + 附加标记 + 字幕扩展名”，避免误纳同剧其它剧集
            if not name.startswith(prefix):
                continue
            if os.path.splitext(name)[-1].lstrip(".").lower() not in self._SIDECAR_EXTS:
                continue
            # 保留 isfile 校验：listdir 返回的可能是子目录，若其名字恰好以字幕
            # 扩展名结尾（如名为 "S01E01.srt" 的目录）会被误当字幕加入候选，
            # rsync 随后会因「文件不存在」报错。
            # 该 stat 只在「名字已匹配主名 + 扩展名」时才执行，是极小的子集，
            # 与缓存带来的收益相比可以忽略。
            if not os.path.isfile(os.path.join(parent_abs, name)):
                continue
            sidecars.append(f"{parent_rel}/{name}" if parent_rel else name)
        return sidecars

    @classmethod
    def _claims_for_us(cls, *sources: Any) -> bool:
        """判断任一载体里是否显式声明了「发给本插件」。"""
        for source in sources:
            for key, value in cls._iter_flat_items(source):
                if key in cls._WEBHOOK_TARGET_KEYS and str(value).strip().lower() == cls.WEBHOOK_TARGET:
                    return True
        return False

    @staticmethod
    def _query_of(args: Any) -> Dict[str, Any]:
        """把宿主传来的 args（QueryParams 或 dict）归一成 dict。"""
        if not args:
            return {}
        try:
            return {str(k): v for k, v in dict(args).items()}
        except Exception:
            return {}

    @staticmethod
    def _wh_stat() -> Dict[str, Any]:
        """
        新建一份 webhook 运行态模板。

        计数键清单只在这里出现一次：`init_plugin` 用它初始化、`_note_webhook` 用它
        兜底（`__new__` 构造的测试实例、或跨版本的旧数据文件都可能缺字段）。
        两处各写一份的话，新增一个计数键必然漏掉其中一处，表现为看板取键 KeyError。
        """
        return {
            "received": 0,          # 收到的 webhook 事件数（含被过滤的非入库类）
            "ingested": 0,          # 真正入队的文件数
            "rejected": 0,          # 被防护链或白名单拒绝的请求数
            "unrecognized": 0,      # 收到了但没解析出路径的次数
            "last_ts": 0.0,
            "last_channel": "",
            "last_event": "",
            "last_source": "",
            "last_payload_shape": "",
            # 注：曾有一份「最近报文样本（含值）」的环形缓冲。它随看板样本区一并
            # 移除 —— 样本的唯一消费者就是那块看板区域，留着只会让插件持续
            # 抓取并落盘完整报文体（截断脱敏后仍是用户数据），而没有任何人读它。
            # 排查仍靠 last_payload_shape（字段结构）与四个计数。
            # 平台 webhook 端点**正在返回非 200**：多为发送端 Content-Type 与
            # body 形态不匹配（如 multipart 却没有 boundary），请求在进入
            # webhook_parser 之前就被拒。详见 _log_webhook_route_failure。
            "route_failed": False,
            "route_status": 0,
            "route_warned_ts": 0.0,
            "route_last_ts": 0.0,
            # 宿主解析入口收到的「声明发往本插件」的报文数（认领成功与否都计）。
            # 与 received 的分工：received 记的是宿主**广播回来**的事件，
            # 只覆盖认领成功那条路；claimed 记的是入口到达量 ——
            # 只有它能区分「报文没到插件」与「到了但认领失败」。
            "claimed": 0,
            "last_claimed_ts": 0.0,
            "last_claimed_shape": "",
        }

    @staticmethod
    def _list_dir_cached(cache: Dict[str, Optional[List[str]]], abs_dir: str) -> Optional[List[str]]:
        """
        带缓存的目录列举：同一次补传扫描内，每个目录只真正 listdir 一次。

        Cached directory listing: each directory is listed at most once per scan.

        为什么需要：`_find_sidecar_files` 会对**每个媒体文件**调用一次，
        若同一季目录下有 24 集，就会对同一个目录重复 listdir 24 次。
        一个 50 季的库会产生上万次重复系统调用（纯本地 IO，不碰 115，
        但足以让扫描明显变慢）。缓存后每个目录只列一次。
        Without this, a season directory with 24 episodes gets listed 24 times;
        a 50-season library wastes thousands of redundant syscalls.
        """
        if abs_dir in cache:
            return cache[abs_dir]
        try:
            entries = os.listdir(abs_dir)
        except OSError:
            entries = None          # 目录不存在或无权限：缓存失败结果，避免反复重试
        cache[abs_dir] = entries
        return entries

    def _enqueue_one_path(self, file_path: str, own_pair: Dict[str, Any], src_root: str,
                          pair_name: str, now_ts: float, counts: Dict[str, int],
                          skipped_ext: Optional[Dict[str, int]] = None,
                          from_scan: bool = False,
                          override_basis: Optional[float] = None) -> str:
        """
        对**单个文件**做完整入队判定，返回入队的相对路径（未入队返回空串）。

        从 `_enqueue_ingest_paths` 的循环体里抽出来，使「直接推文件」与
        「推目录、展开成文件」走**完全同一套**判据（扩展名 / 忽略清单 / 幂等）。
        分开写迟早出现两条路径的行为漂移。

        :param skipped_ext: 被扩展名闸门挡下时的分桶累加器（扩展名 → 次数）。
            传 None 表示调用方不需要这个维度（单测直调常见）。
        :param from_scan: 候选是否来自源端扫描。它只影响「取不到 mtime 时」的兜底
            方向（见 `_cooldown_basis`），默认 False = 信任发现时刻（webhook 路径）。
        :param override_basis: 指定冷却基准时间戳。主要用于「同主名伴生字幕」或
            「all_ext 兄弟文件」强制继承主媒体视频的基准时间，确保同批冷却并同一轮上传。
        """
        if not _wh_valid_extension(own_pair, file_path, self._media_extensions):
            counts["skipped"] += 1
            if skipped_ext is not None:
                # 按扩展名分桶 + 留一条 **info** 级日志。
                # 这里原先只 `counts["skipped"] += 1`，而汇总日志把 skipped
                # 写在 debug 级 —— 于是「某一类文件全都被丢弃」在日志与看板上
                # 都不留任何痕迹（2026-09-25 之前音频就是这样全丢的）。
                # 只对**未知扩展名**打 info 且每条扩展名只打一次（由桶判定），
                # 避免大批量入库时刷屏。
                raw_ext = _ext_of(file_path)
                bucket = raw_ext or "(无扩展名)"
                first_time = skipped_ext.get(bucket, 0) == 0
                skipped_ext[bucket] = skipped_ext.get(bucket, 0) + 1
                if first_time:
                    shown = f".{raw_ext}" if raw_ext else "无扩展名"
                    logger.info(f"[Rsync115Sync] ⏭ 扩展名未纳入同步白名单，跳过（{shown}）："
                                f"{file_path}；如需同步请在配置页「同步的扩展名」中加入该扩展名")
            return ""

        # 0 字节文件不是媒体：整理工具可能在下载未完成时就把同名文件落到源目录。
        # 放进队列后，冷却到期时 rsync 会以 --size-only 判定「大小不同」，
        # 把云端已有的正常文件覆盖成 0 字节。跳过而不是忽略 —— 文件补齐内容后
        # ctime 刷新，会被下一次扫描重新发现并正常入队。
        # A zero-byte file is not media: syncing it would overwrite the good
        # cloud copy with an empty one. Skip (not ignore) so it can be re-ingested.
        try:
            if os.path.getsize(file_path) == 0:
                counts["skipped"] += 1
                logger.info(f"[Rsync115Sync] ⏭ 源文件为 0 字节（尚未写入完成），暂不入队: {file_path}")
                return ""
        except OSError:
            pass

        rel_path = os.path.relpath(file_path, src_root)
        queue_key = f"{pair_name}:{rel_path}"
        if self._is_ignored(queue_key):
            # 忽略清单优先级最高：否则被忽略的文件会从 webhook 这条新路
            # 重新进队，表现为「明明忽略了却还在同步」。
            counts["skipped"] += 1
            return ""
        # 幂等：已在队列中的条目保留原冷却基准，不刷新计时。
        # durable outbox 是 at-least-once，webhook 发送端也常带重试，源端扫描更是
        # 每轮都会重新看到同一批文件；无条件覆盖会让「1 小时前入库的文件」永远
        # 走不完冷却 —— 表现为「队列一直有东西、却永远没有就绪的」。
        # Idempotent: an entry already queued keeps its original cool-down basis.
        if queue_key in self._pending_queue:
            counts["duplicate"] += 1
            return ""

        basis = override_basis if override_basis is not None else self._cooldown_basis(file_path, now_ts, from_scan)
        self._pending_queue[queue_key] = basis
        counts["added"] += 1
        return rel_path

    def _cooldown_basis(self, file_path: str, discovered_ts: float,
                        from_scan: bool) -> float:
        """
        计算一个队列条目的**冷却基准时刻** —— 本插件冷却判据的唯一入口。

        Compute the cool-down basis timestamp for a queue entry. This is the single
        entry point of the cool-down predicate.

        规则 / rule:

            基准 = min(发现时刻, mtime)        到期 = 基准 + delay_hours

        它同时解决**两件方向相反**的事，这是取 min 而不是二选一的原因：

        | 场景 | mtime 相对发现时刻 | 基准取谁 | 效果 |
        |---|---|---|---|
        | 插件重载期间错过的文件 | 更旧 | **mtime** | 立即到期 → 下一轮就补传 |
        | 刚落地 / 正在写入的文件 | 更新或相等 | **发现时刻** | 等满冷却 → 不传半截文件 |
        | 未来时间戳（工具写错） | 更新 | **发现时刻** | 夹紧，不会"立刻到期" |

        第二行覆盖了源端扫描最危险的那个场景：**扫描没有"文件写完了"这个信号**
        （事件方案有，宿主只在整理完成后才广播），它唯一看得见的是 mtime，而
        正在写入的文件 mtime 恰好是最新的。用 min + 足够长的冷却期，等价于
        「等这个文件写完」，同时保留「等外挂字幕到齐」这个原始职责。

        ## 关于 `cp -p` / `rsync -a` 保留旧时间戳（**实测结论，别照抄想当然的说法**）

        本方法**不**为这类文件提供保护，而且**不需要** —— 实测（2026-09-25，
        `cp -p` 一个 200MB 文件，50ms 采样目标端 mtime）：

            写入阶段   mtime ≈ 当前时间      ← 此时 min 取"发现时刻" → 照常冷却
            写完那一刻 mtime = 源端老时间戳  ← 此时 min 取"老 mtime" → 立即上传

        `cp -p` / `rsync -a` 都在**内容写完之后**才设置 mtime，所以「看见老 mtime」
        本身就意味着「这个文件已经拷完了」；而正在写的那些文件带的是当前时间，
        由 min 正常纳入冷却。这正是上面第二行。
        （`rsync` 更进一步：目标端是"临时名写完后 rename"，文件以最终 mtime
        原子出现，连"看到半截"的窗口都没有。）

        仍未覆盖的：某工具**原地写入**且从第一刻起就带着源端老时间戳（既不 rename、
        也不先写 now）。这类写入在实测里没有出现，真要根除需要"到期时比对 mtime
        是否仍等于发现时的快照"，代价是队列值与持久化结构都要改 —— 见 TODO。

        Measured: cp -p sets mtime only after the copy finishes, so an old mtime
        means the file is complete. The in-progress case carries "now" and is
        handled by min. Do not claim this function guards against cp -p.

        ## 与「扫描用什么判据」的分工（v0.5.10，别把两者混为一谈）

        这里刻意**继续用 mtime**，尽管源端扫描的入选判据已改为
        `_ingest_stamp`（max(mtime, ctime)）。两者回答的是不同问题：

          · **扫描判据**问「这个文件是不是新出现的」→ 用 ctime 兜底，
            因为保留旧 mtime 的硬链接会让它永远落在游标之前（那正是
            v0.5.10 修掉的整季 14 集漏扫）。
          · **冷却基准**问「它的内容是不是写完了」→ 只能看 mtime。
            ctime 在这里是**错的**：它反映"元数据何时被改"，一个 09:25
            写完的文件在 09:56 被建立硬链接时 ctime 会刷新成 09:56，
            用它算冷却会让已经完整的文件白等几小时，且与"等文件写完"
            这个原始职责无关。

        一句话：**ctime 回答"何时出现"，mtime 回答"何时写完"。**
        用错哪一个都会产生一类静默错误。

        :param from_scan: 候选是否由**源端扫描**发现。它只影响下面这一个分支 ——
            `getmtime` 抛错（NFS/CD2 抖动、权限）时的兜底方向：

              · **源端扫描**（from_scan=True）：候选是"`_ingest_stamp` 落在窗口内"
                筛出来的，正常不会 stat 失败。真失败说明这个文件此刻读不到元数据
                —— 当作"很久以前"立即就绪，让它在下一轮被重试，而不是白等一个
                冷却期。
              · **Webhook**（from_scan=False）：发送端主动点名了它，与 mtime 无关。
                取"发现时刻"按普通冷却排队 —— 这是保守方向（晚传不丢数据）。
        """
        try:
            mtime = os.path.getmtime(file_path)
        except OSError:
            return (discovered_ts - 10 ** 7) if from_scan else discovered_ts
        return min(discovered_ts, mtime)

