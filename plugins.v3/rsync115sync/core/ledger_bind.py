"""台账绑定与失败清单/重试预算/忽略规则（LedgerBindMixin）。

从主类搬出；台账对象与队列映射仍挂在组合实例上。
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from app.sdk.logging import logger

from ..cd2 import cd2 as _cd2
from . import store as _store_mod
from .ignore import (
    add_rule as _ignore_add_rule,
    is_ignored as _ignore_is_ignored,
    remove_rule as _ignore_remove_rule,
)
from .store import Store as _Store


class LedgerBindMixin:
    """台账装配/失败清单/忽略规则方法。"""

    def _open_store(self) -> None:
        """
        打开台账并（首次）执行一次性迁移。任何异常都不阻断插件加载。

        Open the ledger and run the one-shot migration. Never blocks plugin load:
        a broken ledger is a degraded feature, not a failed startup.
        """
        try:
            data_path = self.get_data_path()
        except Exception as e:
            logger.warning(f"[Rsync115Sync] 无法获取插件数据目录，文件台账不可用（相关功能降级）: {e}")
            return
        try:
            self._ledger = _Store(data_path / "ledger.sqlite3")
        except Exception as e:
            logger.error(f"[Rsync115Sync] 文件台账打开失败（相关功能降级）: {e}")
            self._ledger = None
            return
        # ⚠️ 必须在迁移**之前**捕获这个判断。迁移函数自己会把
        # `legacy_migrated` 置为 "1"，而 seeding 发生在迁移之后 ——
        # 若那时才去读标记，首启（标记刚被写上的那一次）会被判成"已迁移过"
        # 而**完全跳过 seeding**，升级时 `pending_queue` / `strm_watch` /
        # `strm_gen_requested` 三份数据直接丢失（我第一版就写错了这个顺序）。
        # 捕获一次、存到实例上，seeding 只认这一个值。
        self._allow_legacy_seed = (self._ledger.get_meta("legacy_migrated") != "1")
        try:
            self._migrate_legacy_state_once()
        except Exception as e:
            logger.warning(f"[Rsync115Sync] 旧数据迁移失败（不影响运行，下次启动会重试）: {e}")
        # 事件流水按「每 key 最近 20 条 + 30 天时间窗口」有界保留（看板「最近动态」
        # 会读取它，离场文件的历史也要留到窗口自然过期）。
        try:
            trimmed = self._ledger.prune_events()
            if trimmed:
                logger.info(f"[Rsync115Sync] 📒 事件流水已裁剪 {trimmed} 条"
                            f"（每 key 保留最近 20 条、最长 30 天）")
        except Exception as e:
            logger.warning(f"[Rsync115Sync] 事件流水裁剪失败（已忽略）: {e}")
        self._bind_ledger_maps()

    def _bind_ledger_maps(self) -> None:
        """
        把四类「与文件有关的状态」换成台账替身（dict 接口不变，真相源变为 SQLite）。

        Replace the four file-related state dicts with ledger-backed mappings. The
        dict interface is preserved, so the ~175 existing read/write sites are
        untouched — the only switch point is here.

        ## 为什么这样切换（而不是逐个改读写点）

        四类状态合计约 175 处读写，散在 6 个文件里。逐个改写有两个问题：
          1. 任何一处漏改都是**静默的行为差异**（例如某个分支仍在读旧字典，
             表现为"看板上有时对有时不对"）；
          2. 改到一半时两套状态并存且不一致，不可回滚。
        替身类把差异限制在一个类里，可单独测试、可单独回退。

        ## 四类状态与各自的时间戳字段

        | 状态 | 旧字典 | 时间戳字段 | 值的形态 |
        |---|---|---|---|
        | candidate | `_pending_queue` | `enqueued_at` | 裸 float（入队时刻）|
        | pending_verify | `_strm_watch` | `enqueued_at` | 裸 float（同步成功时刻）|
        | suspect | `_strm_suspects` | `verified_at`（= 首次疑似时刻）| dict `{ts, origin, dest}` |
        | failed | `_failed_files` | `verified_at`（= 判失败时刻）| dict `{ts, reason}` |
        | ignored | `_ignored_rules` | —— | **不替换**，见下 |

        ⚠️ 忽略清单**不换成替身**：它存的是**规则**（支持 `contains` 关键字匹配），
        不是"某个文件的状态" —— 台账的 key 是具体文件路径，装不下"某剧名"这种
        模式规则。它继续走 `save_data`，台账里那份只是迁移时留的快照。

        ⚠️ `failed` 视图（v0.7.0）取代了 `_last_status["missing_files"]` /
        `["corrupt_files"]` 两份并行清单：同一件事（对账失败）此前有两个真相源
        —— 内存字典与 `save_data` 各一份，retry 候选、通知判据、看板 broken
        各读各的。收敛后 ready 与 backfill 的失败**共用**这一份清单（此前
        ready 失败项留在冷却队列里无限重试、backfill 失败项进清单后由 retry
        人工接手，两条路径的重试语义相反 —— 现在统一为「失败进清单，
        retry 自动取清单候选」）。`reason` 列区分缺失/残缺。
        """
        if self._ledger is None:
            # 台账不可用：保持原有字典（功能不受影响，只是没有持久化台账）。
            # 这是刻意的降级 —— 台账故障不该让插件失去跟踪能力。
            return
        # ⚠️ `events={"...": "..."}` 是**事件流水的唯一写入口** —— 见
        # `LedgerMapping._note` 的说明：`events` 表建了却没人写就是一张空表，
        # 而逐个业务点去加 `log_event` 会让"什么算一次状态变更"漂移成写一半。
        # 记在替身里则不可能漂移：所有状态变更都必须经过它的 `__setitem__`。
        self._pending_queue = self._adopt_into_ledger(
            getattr(self, "_pending_queue", None),
            _store_mod.LedgerMapping(self._ledger, _store_mod.STATUS_CANDIDATE,
                                     ts_field="enqueued_at",
                                     events={"enqueued_at": "enqueue"}))
        self._strm_watch = self._adopt_into_ledger(
            getattr(self, "_strm_watch", None),
            _store_mod.LedgerMapping(self._ledger, _store_mod.STATUS_PENDING_VERIFY,
                                     ts_field="enqueued_at",
                                     events={"enqueued_at": "arm_watch"}))
        self._strm_suspects = self._adopt_into_ledger(
            getattr(self, "_strm_suspects", None),
            _store_mod.LedgerMapping(self._ledger, _store_mod.STATUS_SUSPECT,
                                     ts_field="verified_at",
                                     extra_from_value={"origin": "origin"},
                                     events={"origin": "suspect"}))
        self._failed_files = self._adopt_into_ledger(
            getattr(self, "_failed_files", None),
            _store_mod.LedgerMapping(self._ledger, _store_mod.STATUS_FAILED,
                                     ts_field="verified_at",
                                     extra_from_value={"reason": "fail_reason",
                                                       "count": "retry_count",
                                                       "exhausted_at": "exhausted_at"},
                                     events={"reason": "fail"}))
        # 「已请助手补生成过」这一列**与 status 正交**（一个文件可以既在冷却队列
        # 又被补生成过），因此它走**列视图**而不是某个 status 替身 —— 见
        # store.LedgerFieldMap 的说明。调用点仍是普通的 dict 用法，一行不用改。
        self._strm_gen_requested = self._adopt_into_ledger(
            getattr(self, "_strm_gen_requested", None),
            _store_mod.LedgerFieldMap(self._ledger, "gen_requested_at"))

    def _seed_ledger_from_saved(self, mapping, saved: Dict[str, Any],
                                ts_field: str) -> None:
        """
        把 `save_data` 里的旧数据**喂进**台账替身（只在台账尚无该键时）。

        Seed the ledger-backed mapping from legacy `save_data` content.

        ## 为什么不是"台账可用就跳过恢复"

        我第一版写的是 `if isinstance(saved, dict) and self._ledger is None:` ——
        意图是"台账已就位，别再让旧字典覆盖替身"。但那把两种不同情况混成了一件事：

          · 台账里**已经有**这个 key → 以台账为准，忽略旧值 ✅（原意图正确）
          · 台账里**还没有**这个 key → 旧值是唯一来源，跳过它就**丢数据** ❌

        第二种正是"升级后第一次启动"的场景（台账刚建、还是空的），
        以及 `__new__` 构造后直接走 `init_plugin` 的单测路径。
        实测：`test_strm_ignore_filter` 的两条载入路径用例因此整条清单变空。

        正确做法是**逐键判断**：台账有的以台账为准，台账没有的用旧值补上。
        """
        # ⚠️ **只在一次性迁移时回填**，之后绝不再碰旧键。
        #
        # 这里曾经是一个自我延续的死循环（实测：每 2 小时把 102 个早已同步完成
        # 的文件整批重新入队，并反复推送「全部完整上传到位」通知，累计 69 次）：
        #
        #   1. 台账接管后，`save_data("pending_queue", self._pending_queue)` 的
        #      值是**替身**，被 `save_data` 覆盖点静默跳过（见那里的说明）；
        #   2. 于是 `save_data` 里那份快照**永远停在首次迁移时的样子**，再也不会更新；
        #   3. 而本函数每次 `init_plugin` 都把那份快照"按缺失键回填" ——
        #      同步成功后已经从台账里删掉的条目，在**下一次重载时被原样复活**；
        #   4. 复活 ⇒ 重新冷却 ⇒ 再跑一轮 ⇒ 全部命中秒传跳过 ⇒ 对账通过 ⇒ 出队
        #      ⇒ 下一次重载又复活 …… 无限循环，且每轮都推一条成功通知。
        #
        # 判据是 `_allow_legacy_seed`（在 `_open_store` 里**迁移之前**捕获的
        # 一次性开关）：只有首启那一次为真，之后这份旧快照没有任何权威性
        # （台账才是真相源），必须彻底停止使用它。
        # The snapshot in save_data stops updating once the ledger takes over
        # (the mapping is skipped by the save_data guard), so re-seeding from it on
        # every load resurrects entries that were already settled — forever.
        if not getattr(self, "_allow_legacy_seed", False):
            return
        if not isinstance(saved, dict) or not saved:
            return
        existing_keys = set(mapping.keys())
        seeded = 0
        for key, value in saved.items():
            if key in existing_keys:
                continue          # 台账已有 → 以台账为准（它更新）
            mapping[key] = value
            seeded += 1
        if seeded:
            logger.debug(f"[Rsync115Sync] 已从旧 save_data 补入台账 {seeded} 条"
                         f"（这些键在台账中尚不存在）")

    @staticmethod
    def _adopt_into_ledger(existing, mapping):
        """
        把**内存里已有的**字典内容并入台账替身，再返回替身。

        Fold any pre-existing in-memory dict into the ledger-backed mapping.

        ## 为什么需要这一步（实测踩到的数据丢失）

        `init_plugin` 之前若已有值（`__new__` 构造的测试实例、或将来某处在
        构造阶段就填了队列），绑定替身时那些值会被**整体丢弃** —— 替身从台账
        载入，而台账里还没有它们。表现是"条目莫名消失"，且完全不报错。
        实测：`test_strm_ignore_filter` 的两条载入路径用例就是这么变红的。

        生产路径上目前不会触发（那些字典只在 `init_plugin` 里被赋值），
        但**不能依赖这个巧合** —— 一处静默的数据丢弃，代价远大于这里几行判断。
        """
        if isinstance(existing, dict) and existing:
            for k, v in existing.items():
                mapping[k] = v
        return mapping

    def _ledger_row_to_item(self, row: Any, now_ts: float,
                            threshold: float,
                            cd2_failed: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        把台账一行折成看板条目（status → state，并按冷却时间细分 ready）。

        ⚠️ `candidate` 按冷却时间细分 `cooling`/`ready`：存储层**不存**这个区分
        （它是时间的函数），因此每次读取时算。判据与 `_count_queue` /
        `_execute_sync` **逐字相同**（`now - 基准 >= 冷却时长`）—— 三处一旦分叉，
        看板就会出现「显示可传、点同步却什么都不传」这类无从解释的状态。
        """
        status = str(row["status"])
        # 台账行是 sqlite3.Row，get 不存在；统一转 dict 后再取，避免两套写法
        r = dict(row)
        state = status
        extra: Dict[str, Any] = {}
        if status == _store_mod.STATUS_CANDIDATE:
            basis = r.get("enqueued_at") or 0.0
            elapsed = now_ts - float(basis)
            state = "ready" if elapsed >= threshold else "cooling"
            extra["remaining_seconds"] = int(max(0, threshold - elapsed))
            # 不再输出 `is_ready`（v0.8.0 删除）：它与 `state` 是同一事实的两个
            # 名字。看板已改用 `state === 'ready'`，留着只会让下一个读者
            # 猜"这两个字段会不会不一致"。
        elif status == _store_mod.STATUS_PENDING_VERIFY:
            # 台账 status 是 `pending_verify`，但那是**实现语言**（"待验证"）；
            # 用户看到的是"刚传完，在等 strm 出来"，因此对外统一叫 `watching`。
            # 状态名不统一正是"五个清单"那套留下的毛病，这里不再重复。
            state = "watching"
            extra["since"] = r.get("enqueued_at")
            # 计时基准：'sync'（宽限期，从同步成功起算）或 'gen'（补生成窗口，
            # 从请求时刻起算）。看板必须用**同一把尺子**算剩余时间，否则会出现
            # 「看板说还剩 5 小时、巡检已判到期转疑似」的双钟问题。
            extra["clock"] = ("gen" if r.get("gen_requested_at") else "sync")
        elif status == _store_mod.STATUS_SUSPECT:
            extra["origin"] = r.get("origin") or ""
            # 补生成标记与 status 正交（列视图），但界面上要显示"已经请过助手"
            extra["gen_requested"] = bool(r.get("gen_requested_at"))
            # CD2 侧状态（v0.8.6）：疑似条目的成因有两种，看板必须能区分——
            # 「还在传」（已有逻辑会移出清单）与「传失败了」（留在清单，需人工处理）。
            # 空串表示未查/查不到，前端据此不显示额外徽章（行为与改造前一致）。
            extra["cd2_state"] = (cd2_failed.get(r.get("key", "")) or {}).get("status") \
                if isinstance(cd2_failed, dict) else None
            extra["cd2_state_text"] = (_cd2.progress_text(cd2_failed[r.get("key", "")])
                                       if isinstance(cd2_failed, dict)
                                       and r.get("key") in cd2_failed else "")
        elif status == _store_mod.STATUS_FAILED:
            # 对账失败（v0.7.0 起是台账状态，不再是正交清单）。
            # 对外仍叫 `broken`：这是看板失败标签一直在用的 state 名，
            # 改名只会让前端与既有测试同时失效，而用户看到的东西没有区别。
            state = "broken"
            reason = r.get("fail_reason") or ""
            extra["detail"] = {"missing": "缺失", "corrupt": "残缺"}.get(reason, reason)
            extra["fail_reason"] = reason
            # v0.8.1：重试预算。`retry_count` = 已自动重试失败的次数；
            # `exhausted` = 已达上限、停止自动重试（看板据此标「已停止」）。
            extra["retry_count"] = int(r.get("retry_count") or 0)
            extra["exhausted"] = bool(r.get("exhausted_at"))
        return {
            "key": r.get("key", ""),
            "state": state,
            "status": status,          # 原始 status 一并给出，便于排查与前端细化
            "pair": r.get("pair") or "",
            "rel_path": r.get("rel_path") or "",
            "source": r.get("ingest_source") or "",
            "last_error": r.get("last_error") or "",
            "synced_at": r.get("synced_at"),
            "notes": [],
            **extra,
        }

    def _mark_failed(self, key: str, reason: str, ts: Optional[float] = None,
                     count: Optional[int] = None) -> None:
        """
        写 failed 状态，并把同一个 key 从其它活跃视图的缓存里摘掉。

        ⚠️ 一个 key 只有一行、status 是单值的。把一行改成 failed 时，若它还留在
        `_pending_queue` / `_strm_watch` / `_strm_suspects` 的**缓存**里，
        台账与缓存就分叉了：`/status` 按缓存说"在观察"，`/items` 按台账说
        "失败"；重载后观察状态直接消失（strm 不再复核）。所以统一在这里做
        「写目标 + 摘源缓存」—— 只摘缓存，不删行。

        ⚠️ v0.8.1：必须**保留** prev 的 `count` / `exhausted_at`（内存缓存会被
        整体替换，丢这两个键会让重试预算在内存层面归零、与台账分叉）。
        `count` 显式传值才覆盖，否则沿用 prev。
        """
        prev = self._failed_files.get(key)
        prev = prev if isinstance(prev, dict) else {}
        entry = {
            "ts": ts if ts else time.time(),
            "reason": reason,
            "count": int(count) if count is not None else int(prev.get("count", 0)),
        }
        if prev.get("exhausted_at"):
            entry["exhausted_at"] = prev["exhausted_at"]
        self._failed_files[key] = entry
        for view_name in ("_pending_queue", "_strm_watch", "_strm_suspects"):
            view = getattr(self, view_name, None)
            if view is not None:
                _store_mod.forget_key(view, key)

    def _mark_exhausted(self, key: str) -> None:
        """
        把 failed 行标记为「重试预算耗尽」：写 exhausted_at，仍保持 status=failed。

        达上限后移出**自动**重试候选，但仍留在失败清单里（看板可见、可手动
        重试、force 全量对账可清退）。达上限告警由结算时检测「本轮新 exhausted」
        的那批 key 统一发，不在这里逐条发。
        """
        entry = dict(self._failed_files.get(key) or {})
        entry["exhausted_at"] = time.time()
        self._failed_files[key] = entry

    def _reset_retry_budget(self, key: str) -> bool:
        """
        手动重试发起：清零计数与达上限标志，让该文件重新进入自动预算。

        返回值：该 key 是否真的在失败清单里（不在则无事可做）。
        """
        entry = self._failed_files.get(key)
        if not isinstance(entry, dict):
            return False
        entry = dict(entry)
        entry["count"] = 0
        entry.pop("exhausted_at", None)
        self._failed_files[key] = entry
        # `exhausted_at` 置 NULL 必须走 clear_field —— upsert 的 COALESCE
        # 无法把列写回 NULL（见 store.clear_field 的说明）。
        ledger = getattr(self, "_ledger", None)
        if ledger is not None:
            try:
                ledger.clear_field(key, "exhausted_at")
            except Exception:
                pass
        return True

    def _reset_all_retry_budgets(self) -> int:
        """
        手动重试（整清单入口）发起：清零整个失败清单的预算，返回清零条数。

        ⚠️ 台账模式下走**一条**批量 SQL（review R5）：逐 key 循环是每条两次
        SQLite 往返，失败清单有几百条时看板按钮会明显卡住。降级模式（无台账）
        才退回逐 key 的 dict 操作。两条路径都必须**同时**更新内存缓存与台账。
        """
        ledger = getattr(self, "_ledger", None)
        if ledger is not None and getattr(ledger, "usable", False):
            n = ledger._write_count(
                "UPDATE files SET retry_count = 0, exhausted_at = NULL "
                "WHERE status = ? AND (retry_count != 0 OR exhausted_at IS NOT NULL)",
                (_store_mod.STATUS_FAILED,))
            # 内存缓存同步重置（避免缓存领先台账的分叉窗口）
            for k, v in list(self._failed_files.items()):
                if isinstance(v, dict) and (v.get("count") or v.get("exhausted_at")):
                    entry = dict(v)
                    entry["count"] = 0
                    entry.pop("exhausted_at", None)
                    self._failed_files[k] = entry
            return n
        # 降级模式：dict 就是真相源
        return sum(1 for k in list(self._failed_files.keys())
                   if self._reset_retry_budget(k))

    def _retryable_failed_keys(self) -> List[str]:
        """
        自动重试的候选 = failed 且**未耗尽预算**（`exhausted_at` 为空）。

        ⚠️ 手动入口（`/rsync_retry` 无参、看板 `/retry`）会先 `_reset_all_retry_budgets`
        把 exhausted 清零，因此这个候选集在手动触发时自然包含全部 failed ——
        自动调度与手动重试共用这一个取数口径，不另设分支。
        """
        return [k for k, v in self._failed_files.items()
                if isinstance(v, dict) and not v.get("exhausted_at")]

    def _prune_ignored_failed(self) -> None:
        """
        把命中忽略规则的条目从 failed 视图里**删掉**（不是只摘缓存）。

        ⚠️ 为什么必须是 `pop`：`/items` 直接按台账 status 取数，只摘缓存的话
        行仍然是 `failed`，看板立刻又会显示成 `broken`，重载后还会被重新载入 ——
        表现正是用户报过的「忽略了没用」。「忽略」的语义是**不再跟踪这个文件**；
        以后取消忽略时，补传/全量对账会把它重新发现。
        """
        failed = getattr(self, "_failed_files", None)
        if not failed:
            return
        removed = 0
        for key in list(failed.keys()):
            if _ignore_is_ignored(key, self._ignored_rules):
                failed.pop(key, None)
                removed += 1
        if removed:
            self._sync_failed_projection()
            self.save_data("failed_files", failed)
            logger.info(f"[Rsync115Sync] 🚫 已从失败清单移除 {removed} 个命中忽略规则的文件")

    def _sync_failed_projection(self) -> None:
        """
        把 failed 视图重建成 `_last_status` 的两个数组投影（v0.7.0）。

        `missing_files` / `corrupt_files` 是**对外形状**（/status、通知、若干
        测试都在读），但不再是独立状态 —— 真相源是台账 status=failed +
        fail_reason。任何写入都改 `_failed_files`，然后调用本函数同步投影。
        Rebuild the legacy arrays as a projection of the failed view; they are
        an output shape, not a second source of truth.
        """
        # ⚠️ getattr 兜底：`__new__` 构造的最小实例（单测与若干内部路径）没有
        # `_failed_files`，直接取会 AttributeError。
        now_failed = getattr(self, "_failed_files", None) or {}
        self._last_status["missing_files"] = [
            k for k, v in now_failed.items()
            if isinstance(v, dict) and v.get("reason") == _store_mod.FAIL_MISSING]
        self._last_status["corrupt_files"] = [
            k for k, v in now_failed.items()
            if isinstance(v, dict) and v.get("reason") == _store_mod.FAIL_CORRUPT]

    def _maybe_prune_events(self) -> None:
        """每 24 小时节流裁剪一次事件流水（长运行实例也按 30 天窗口收敛）。

        ⚠️ 节流戳只在裁剪**成功执行**后写入（v1.1.x 修正）：此前先写戳再裁剪，
        裁剪失败/被吞时戳已经落库，下一次调用要等满 24 小时 —— 台账故障期间
        事件流水完全无界的风险被"看起来在维护"的戳掩盖了。失败时记 warning 并
        不落戳，下一轮（下一个 cron tick）即重试。
        """
        ledger = getattr(self, "_ledger", None)
        if ledger is None:
            return
        now = time.time()
        try:
            last = float(self.get_data("last_event_prune") or 0.0)
        except Exception:
            last = 0.0
        if now - last < 86400:
            return
        removed = 0
        ok = False
        try:
            removed = ledger.prune_events(max_age_secs=30 * 86400, keep_per_key=20)
            ok = True
        except Exception as exc:
            logger.warning(
                f"[Rsync115Sync] 事件流水周期裁剪失败（已忽略，下轮重试）: {exc}")
        if ok:
            # 节流戳只在裁剪成功执行后写入（v1.1.x 修正）：此前先写戳再裁剪，
            # 裁剪失败/被吞时戳已经落库，下一次调用要等满 24 小时。失败时不落戳。
            if removed > 0:
                logger.info(f"[Rsync115Sync] 📒 事件流水周期裁剪 {removed} 条（30 天窗口）")
            try:
                self.save_data("last_event_prune", now)
            except Exception:
                pass

    def _is_ignored(self, key: str) -> bool:
        """检查某个文件 key 是否命中了忽略规则（大小写不敏感）。"""
        return _ignore_is_ignored(key, self._ignored_rules)

    def _add_ignore_rule(self, rule: str, match: str = "contains", created_by: str = "", source: str = "chat") -> bool:
        """添加一条忽略规则，并同步剔除已存在于失败/疑似/观察清单里的项。"""
        if not _ignore_add_rule(self._ignored_rules, rule, match, created_by, source):
            return False
        self.save_data("ignored_files", self._ignored_rules)
        ledger = getattr(self, "_ledger", None)
        if ledger is not None:
            try:
                text = str(rule or "")[:200]
                ledger.log_event("规则:" + text[:60], "ignore", text)
            except Exception:
                pass

        # 立即联动剔除已判失败的条目：否则被忽略的文件仍会显示在失败清单里
        # 直到下一轮同步，用户会以为「忽略了没用」。
        # ⚠️ 这里用 `pop`（删行）：`/items` 按台账 status 取数，只摘缓存的话
        # 行仍会出现在看板上，重载后还会被重新载入。见 `_prune_ignored_failed`。
        self._prune_ignored_failed()

        # strm 疑似清单与待观察清单同样要清理 —— 否则用户忽略之后，
        # 清单里那些条目还挂着（看板照旧显示、还可被「全部删旧重传」波及），
        # 同样会让人觉得「忽略了没用」。此处是用户实测反馈的补漏。
        # Purge strm lists too, else ignored entries linger on the dashboard.
        for key in list(self._strm_suspects.keys()):
            if _ignore_is_ignored(key, self._ignored_rules):
                self._strm_suspects.pop(key, None)
        for key in list(self._strm_watch.keys()):
            if _ignore_is_ignored(key, self._ignored_rules):
                self._strm_watch.pop(key, None)
        self.save_data("strm_suspects", self._strm_suspects)
        self.save_data("strm_watch", self._strm_watch)

        # ⚠️ 补生成标记必须一起清：它是**第三个**要跟着忽略走的字典。
        # 用户实测数据里出现过「strm_suspects 为空、但 strm_gen_requested 里
        # 还留着一条已被忽略的文件」—— 只因当初先请求了补生成、后加的忽略规则。
        # 那条残留没有任何东西会去清理它（它既不显示、也不参与判定），
        # 会一直躺在数据文件里；而一旦该文件再次进入观察，看板就会凭它显示
        # 「补生成后仍无」，把一个已被用户明确忽略的文件报成一次生成失败。
        # 三个字典一起清才是完整语义 —— 漏掉任何一个都会留下一份幽灵状态。
        # Invalidate the regenerate markers too: it is the third dict that must follow
        # an ignore, and a leftover marker makes a brand-new observation render as
        # "asked the helper and it still failed".
        for key in list(self._strm_gen_requested.keys()):
            if _ignore_is_ignored(key, self._ignored_rules):
                self._strm_gen_requested.pop(key, None)
        # 清单可能因此清空，重置通知闩锁（与 _strm_arm_watch 同一收尾逻辑）
        self._reset_strm_notified_if_clear()
        return True

    def _remove_ignore_rule(self, index_or_rule: Any) -> bool:
        """
        移除指定忽略规则（按序号或规则文本）。

        Remove an ignore rule.

        ⚠️ v0.7.0 起忽略只有**一份**真相源（`_ignored_rules` 规则），台账里
        不再有 `status='ignored'` 的文件行。此前那份额外的行带来过一个真实的
        不一致：新增忽略只写规则不写行，`/items` 仍会把文件显示成"已忽略"，
        而取消忽略又只删规则 —— 两边永远对不上。遗留行由
        `_migrate_ignored_rows_to_rules` 一次性转成 exact 规则并删除。
        """
        if not _ignore_remove_rule(self._ignored_rules, index_or_rule):
            return False
        self.save_data("ignored_files", self._ignored_rules)
        return True

