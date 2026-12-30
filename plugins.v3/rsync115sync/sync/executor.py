"""同步执行编排（SyncExecutorMixin）：调度、执行、对账与进度片段处理。

从主类搬出；执行仍走 sync/runner.RsyncRunner 与 sync/settle 纯函数。
"""
from __future__ import annotations

import os
import shlex
import shutil
import threading
import time
import traceback
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from app.sdk.events import Event
from app.sdk.logging import logger

from . import settle as _settle
from .runner import RsyncRunner
from . import progress as _progress
from ..core import store as _store_mod
from ..core.paths import (
    force_problem_rel_paths as _force_problem_rel_paths,
    is_junk_file_name as _is_junk_file_name,
    merge_force_anomalies as _merge_force_anomalies,
    pair_name as _pair_name,
    success_keys_after_audit as _success_keys_after_audit,
    valid_extension as _wh_valid_extension,
)


class SyncExecutorMixin:
    """同步调度/执行/对账方法。"""

    def _scheduled_sync(self):
        """
        定时巡检入口：常规就绪同步优先，补传队列用**剩余**配额续跑。

        Cron entry point. Ready-sync first; the back-fill queue drains with what is
        left of the window quota.

        ⚠️ 这里的顺序在 2026-09-25 被**反转过**，原因是旧顺序会让主任务饿死：

            旧：if self._resume_backfill_if_pending(): return   # 补传非空 → 直接返回
                self._start_sync_thread(mode="ready", manual_trigger=False)

        补传队列是"存量"（可能是几千条），而每个 cron tick 都会启动一批补传就
        return。批次上限 200、窗口配额 500/30min 的情况下，一个几千条的队列会
        连续占用十几轮 cron，期间**所有冷却到期的追加文件一动不动** —— 而界面上
        没有任何地方说明「现在是补传在跑，ready 在排队」。

        为什么不能改成"两个都启动"：两种模式共用同一把执行锁与同一份窗口配额，
        同时启动只会让后者拿不到锁而静默什么都不做（原注释已经指出这点）。
        正确做法是**顺序互换**：ready 先跑（它是新鲜入库，时效敏感），
        补传后跑（它是存量，晚一轮无所谓）——`_execute_sync` 内部还有配额判定，
        配额被 ready 用掉时补传会自然地留到下一轮。

        Order matters: ready is freshness-sensitive, back-fill is stock inventory.
        """
        logger.info("[Rsync115Sync] 触发定时检查同步就绪媒体...")
        # strm 交叉验证巡检：纯本地文件系统操作（零 115 API），
        # 在任何同步启动前顺带执行；内部自带节流（30 分钟）与异常兜底
        try:
            self._strm_check()
        except Exception as e:
            logger.warning(f"[Rsync115Sync] strm 交叉验证巡检异常（已忽略，不影响本轮同步）: {e}")

        try:
            self._cleanup_verified_sources()
        except Exception as e:
            logger.warning(f"[Rsync115Sync] 确认后清理巡检异常（已忽略，不影响本轮同步）: {e}")
        # 事件流水有界保留：长运行不重载的实例也按 30 天窗口收敛（每 24 小时节流一次）
        try:
            self._maybe_prune_events()
        except Exception as e:
            logger.warning(f"[Rsync115Sync] 事件流水周期裁剪异常（已忽略）: {e}")

        # CD2 在传回退（v0.8.2，TODO 10.5）：上一轮判失败、但此刻 CD2 显示仍在
        # 上传的条目，移回冷却队列稍后自动重传（rsync 刚写完时 CD2 可能还没扫到
        # 挂载点，单次检查会漏）。CD2 未启用/查询失败时什么都不改变。
        # ⚠️ 两道护栏（review F5）：`_strm_check` 是节流 + 自兜底的，这条同样要
        #   · 同步正在跑时**跳过**：它改的是 `_failed_files` / `_pending_queue`，
        #     与 `_execute_sync` 写的是同一批映射，并发就是丢更新；
        #   · 30 分钟节流：与 `_strm_check` 同频，避免每个 cron tick 都打 CD2。
        if not self._is_running:
            _now = time.time()
            if _now - float(getattr(self, "_cd2_recover_last", 0.0) or 0.0) >= 1800:
                try:
                    self._cd2_recover_last = _now
                    self._cd2_recover_failed_in_flight()
                except Exception as e:
                    logger.warning(f"[Rsync115Sync] CD2 在传回退检查异常（已忽略，不影响本轮同步）: {e}")

        # strm 助手健康复查：同样纯本地、自带 30 分钟节流，且**仅在状态变化时**留痕。
        # 挂在巡检这里是刻意的 —— 它问的是「巡检的判定还可信吗」，与巡检同频最自然；
        # 单独注册一个 service 只会多一份需要维护的调度注册，收益为零。
        try:
            self._helper_health_check()
        except Exception as e:
            logger.warning(f"[Rsync115Sync] 助手健康检查异常（已忽略，不影响本轮同步）: {e}")

        # ready 优先：新鲜入库的时效性远高于存量补传。
        # 若 ready 本轮确实有活干，补传推迟到下一个 tick（`_resume_backfill_if_pending`
        # 每轮都会再试，且队列有限、自终止，不会因此永远排不上）。
        if self._has_ready_files():
            self._start_sync_thread(mode="ready", manual_trigger=False)
            return
        # 失败清单重试（v0.7.0）：ready 与 backfill 的失败现在共用这一份清单，
        # 节奏沿用同一个 cron 与风控闸（批次上限、窗口配额、退避）。
        # 放在 ready 之后、补传之前：失败项是"本该传上去却没传成"的文件，
        # 时效上比存量补传更接近 ready；配额不足时下一轮再来。
        # ⚠️ 但不能**永远**独占：上一轮 retry 毫无进展时会让出 30 分钟，
        # 否则一个修不好的条目会把补传队列永久卡住（见 `_failed_retry_stalled_until`）。
        # ⚠️ v0.8.1：候选只用「未耗尽预算」的 failed —— 达上限的文件不再自动
        # 重试，交给人工。
        if self._retryable_failed_keys() and time.time() >= getattr(
                self, "_failed_retry_stalled_until", 0.0):
            self._start_sync_thread(mode="retry", manual_trigger=False)
            return
        if self._resume_backfill_if_pending():
            return
        # 两者都没活干：仍然跑一次 ready，让它完成队列清理（源端已消失的条目出队）
        # 并如实回报「本轮无需同步」。
        self._start_sync_thread(mode="ready", manual_trigger=False)

    def _has_ready_files(self) -> bool:
        """
        队列里是否存在**已经冷却到期**的条目。

        Whether any queued entry has passed its cool-down. Uses the same basis as
        `_execute_sync` (min(discovered, mtime) + delay) so the scheduling decision
        can never disagree with what the run would actually pick up.
        """
        now_ts = time.time()
        threshold = self._delay_hours * 3600
        for basis_ts in list((self._pending_queue or {}).values()):
            try:
                if now_ts - float(basis_ts) >= threshold:
                    return True
            except (TypeError, ValueError):
                continue
        return False

    def _start_sync_thread(self, mode: str = "ready", custom_files: Optional[List[str]] = None, channel_event: Optional[Event] = None, manual_trigger: bool = True):
        """
        在后台线程启动一次同步，避免阻塞宿主事件循环。

        Run one sync in a background daemon thread so the host event loop is not
        blocked. Execution is serialised by self._lock inside _execute_sync.

        ⚠️ `manual_trigger`（review R3）：达上限告警只发**定时轮**。人工入口
        （看板按钮、聊天命令、HTTP API）都在场，结果已通过回执/看板可见；
        看板重试按钮走 HTTP、没有 channel_event，**不能**按 channel_event 判定
        人工与否 —— 因此这是显式参数。默认 True（人工入口占多数）；
        `_scheduled_sync` 的三处定时调用显式传 False。
        """
        threading.Thread(
            target=self._execute_sync,
            args=(mode, custom_files, channel_event),
            kwargs={"manual_trigger": manual_trigger},
            daemon=True).start()

    def _consume_rsync_segment(self, text: str) -> Optional[str]:
        """
        处理 rsync 输出里的一个**片段**，返回"若不是进度行，它是什么"。

        Handle one rsync output segment. Returns the segment when it is *not*
        progress output (so the caller can keep it for the change log), else None.

        ⚠️ 为什么按"片段"而不是"行"：progress2 用 `\r` 分隔（实测），
        所以「一行」这个概念在这股流里不成立 —— 必须把 `\r` 与 `\n` 都当分隔符。
        Progress frames are separated by \r, not \n, so the unit here is a segment.
        """
        parsed = _progress.parse_progress_line(text)
        if parsed is not None:
            self._progress_update(**parsed)
            # ⚠️ `xfr#N` 是 rsync 自己给的「本次真正传输了几个文件」，**只有
            # 最后一帧的值是总数**（中间态没有括号，值为 None）。
            # 它与"交给 rsync 的候选数"是两回事：候选 102 个而全部命中秒传时
            # `xfr#0` —— 一个字节都没传。用候选数去写通知就会出现
            # 「本次处理 102 个文件，全部完整上传到位」这种与实际不符的说法
            # （实测：同一批 102 个文件每 2 小时报一次，累计 69 次）。
            if parsed.get("xfr") is not None:
                try:
                    self._transferred_now = max(
                        int(getattr(self, "_transferred_now", 0)), int(parsed["xfr"]))
                except (TypeError, ValueError):
                    pass
            return None
        # 不是进度行：再看看是不是"某个文件开始传了"的 `-v` 文件名行
        name = _progress.current_file_of(text)
        if name:
            self._progress_update(file=name)
        return text

    def _execute_sync(self, mode: str = "ready", custom_files: Optional[List[str]] = None, channel_event: Optional[Event] = None, manual_trigger: bool = False):
        """
        同步主流程：本插件唯一真正与 115 交互的地方。

        Core sync routine — the single place that actually talks to the 115 mount.

        :param manual_trigger: 是否人工发起（看板按钮 / 聊天命令）。达上限告警
            只在**定时轮**发（人工在场，结果已通过回执/看板可见，再推一条聊天
            消息是噪音）。

        三种模式 / three modes:
          ready    — 处理冷却到期的入库文件，走 --files-from 定向传输
                     sync files whose cool-down has elapsed (targeted via --files-from)
          retry    — 处理异常清单或用户指定文件，同样走 --files-from
                     retry the anomaly list or user-specified files, also --files-from
          backfill — 处理存量补传队列，同样走 --files-from
                     drain the back-fill queue, also --files-from
          force    — 先全量只读对账，再只对问题文件走 --files-from + 配额预扣
                     （P0-2：不再整树盲传；全量遍历仍受 7 天冷却约束）
                     full read-only audit first, then transfer only problem files
                     via --files-from with quota pre-charge (no more blind full-tree
                     rsync; the full walk stays gated by the 7-day cool-down)

        防风控设计（贯穿全流程）/ anti-abuse design applied throughout:
          1) 入口闸门：退避期或配额用尽时整轮直接返回，一次 API 都不发；
             entry gate — return early on back-off or exhausted quota, zero API calls
          2) 批次上限：单次 rsync 提交量有界，超出部分留待下轮（force 同样适用）；
             per-run batch cap, remainder deferred (force included)
          3) 配额预扣：启动 rsync 前先扣减并落盘，防止重载绕过（force 同样适用）；
             quota pre-charged and persisted before rsync starts (force included)
          4) stderr 风控检测：命中关键词立即退避并终止本轮；
             stderr rate-limit detection aborts the whole run immediately
          5) 配额中途耗尽：非 force 停止后续映射；force 只关传输、继续只读对账。
             ready/retry/backfill stop further pairs; force keeps auditing only.
        """
        if not shutil.which("rsync"):
            self._retry_handoff_active = False
            self._post_reply(channel_event, "❌ 系统未安装 rsync 命令，请在终端执行: apt update && apt install -y rsync")
            return

        if not self._sync_pairs:
            self._retry_handoff_active = False
            self._post_reply(channel_event, "❌ 未配置任何同步目录对，请先前往插件配置页面添加目录映射！")
            return

        if not self._lock.acquire(blocking=False):
            self._retry_handoff_active = False
            self._post_reply(channel_event, "⚠️ 当前已有正在执行的同步任务，请勿重复发起。")
            return

        try:
            self._retry_handoff_active = False
            self._is_running = True
            runner = RsyncRunner(
                rsync_timeout=self._rsync_timeout,
                task_timeout=self._task_timeout,
                on_segment=self._consume_rsync_segment,
                on_process=lambda p: setattr(self, "_current_process", p),
            )
            # v0.8.1（review R4）：「人工发起的 retry = 人工介入 = 清零预算」
            # 收口在**这一处**，而不是散在各入口。判定用 `mode == "retry"` +
            # `manual_trigger`：定时调度开的 retry 线程 manual_trigger=False，
            # 不清零（否则达上限等于没达）。custom_files 与整清单两种形态
            # 都被覆盖 —— 未来新增的看板按钮/工作流操作只要走
            # `_start_sync_thread(mode="retry", manual_trigger=True)` 就自动正确。
            if mode == "retry" and manual_trigger:
                if custom_files:
                    for _k in custom_files:
                        self._reset_retry_budget(_k)
                else:
                    self._reset_all_retry_budgets()
            start_time = datetime.now()
            self._last_status["state"] = "running"
            self._last_status["start_time"] = start_time.strftime("%Y-%m-%d %H:%M:%S")
            self._last_status["end_time"] = None
            self._last_status["error"] = ""

            total_pairs = len(self._sync_pairs)
            self._progress_reset(mode, total_pairs)
            self._progress_update(phase="准备", phase_note="正在整理待传输清单")
            logger.info("=" * 60)
            logger.info(f"[Rsync115Sync] ▶ 开始执行同步任务 (模式: {mode}，共 {total_pairs} 个映射)")
            logger.info(f"[Rsync115Sync] 触发来源: {'聊天指令' if channel_event else ('看板/API 手动' if custom_files else '定时巡检')}")
            logger.info(f"[Rsync115Sync] 冷却队列: {len(self._pending_queue)} 条 | "
                        f"历史异常: 缺失 {len(self._last_status.get('missing_files', []) or [])} / "
                        f"残缺 {len(self._last_status.get('corrupt_files', []) or [])} | "
                        f"忽略规则: {len(self._ignored_rules)} 条")
            if custom_files:
                logger.info(f"[Rsync115Sync] 本次指定文件 {len(custom_files)} 个: {custom_files}")
            logger.info("=" * 60)

            # ---- 上传闸门：退避期或配额用尽时整轮直接跳过，绝不触碰 115 ----
            # Upload gate. On back-off or exhausted quota, skip the entire run
            # without touching the 115 mount at all — not even one stat.
            # 返回而非 break：本轮不产生任何 API 调用，等下一次 cron 再来。
            allowed, reason = self._rate_limit_allows()
            if not allowed:
                logger.warning(f"[Rsync115Sync] ⏸ 本轮跳过（{reason}）")
                self._last_status["state"] = "throttled"
                self._post_reply(channel_event, f"⏸ 已暂停本轮同步：{reason}")
                return

            self._post_reply(channel_event, f"🚀 开始执行115同步任务 (模式: {mode}，共 {total_pairs} 个映射)...")

            has_error = False
            # 记录致命退出码，便于在通知里给出可定位的失败原因
            fatal_exit_codes = []
            # 本轮补传已处理的文件（用于推进补传队列进度）
            self._backfill_done_keys: set = set()
            total_missing = []
            total_corrupt = []
            synced_count = 0
            # 本轮**真正发生传输**的文件数（由 rsync 的 xfr# 累加，见
            # `_consume_rsync_segment`）。它与 synced_count 的区别是本轮通知
            # 措辞的关键：候选 102 个而全部秒传跳过时，这个数是 0。
            transferred_total = 0
            # 本轮实际核对过的文件 key 集合（增量模式下用于与历史结果合并，避免误清空）
            audited_keys = set()
            # 本轮**对账有效**的映射名（force 的移除判据按映射走：force 的
            # 预对账覆盖整棵树，attempted_keys 只包含问题文件，单靠 key 判据
            # 会把「预对账证明已恢复」的条目留在失败清单里）。
            audited_pairs = set()
            # 源/目标目录不可用、本轮**未真正结算**的 key。它们仍留在原状态
            # （冷却队列/补传队列），只是无法判定 —— 绝不能写进失败清单，
            # 否则台账行会被改成 failed，而队列缓存里还留着它，两处分叉。
            unsettled_keys = set()
            # 本轮被 CD2 判为「仍在上传」、因而**不判失败**的 key（TODO 10.5）。
            # 与 `unsettled_keys` 同族：都不进失败清单，但语义不同 ——
            # unsettled 是「无法判定」，这里是「判定为暂不一致、但传输仍在进行」。
            # ⚠️ 结算末尾的「恢复」扫描必须**同时排除**它（review F2）：否则一个
            # 上一轮已判失败、本轮被 hold 掉的条目，会因为「不在 round_failed 里」
            # 被当成已恢复 → retire 成 done，文件凭空消失（云端其实还没有）。
            round_cd2_blocked: set = set()
            mount_errors: List[str] = []
            # 本轮开始前的异常集合快照，用于判断是否发生变化、抑制重复告警
            prev_anomaly_set = set(self._last_status.get("missing_files", []) or []) | \
                set(self._last_status.get("corrupt_files", []) or [])

            # 源端补齐扫描：只走本地目录遍历（不触碰 115 挂载点，零 API 开销），
            # 用于兜住「插件重载期间错过的入库事件」。仅 ready 模式需要——
            # retry/backfill 处理的是更早的存量，与新鲜入库无关。
            # Source-root reconciliation for missed ingest events. Local-only walk,
            # no 115 mount access. Only needed in ready mode.
            # ⚠️ 这里**不再**调用源端扫描。扫描已从同步 cron 里移出去，
            # 改由独立 service 驱动（见 get_service）。原因：原先挂在
            # `_execute_sync(mode="ready")` 内部，而 `_scheduled_sync` 是
            # 「补传队列非空就 return」—— 补传一忙，扫描整轮不跑，
            # 主通道被次要通道饿死。发现层的节奏不该由传输层决定。

            # force 在配额耗尽后仍应完成**剩余映射的只读全量对账**（不传输）：
            # 对账是 force 的语义核心，且不再产生上传；若直接 break，剩余映射要等
            # 下一个 7 天冷却才能被核对。传输侧由 force_transfer_allowed 关掉。
            force_transfer_allowed = True

            for idx, pair in enumerate(self._sync_pairs):
                src = (pair.get("src") or "").strip().rstrip("/")
                dest = (pair.get("dest") or "").strip().rstrip("/")
                pair_name = _pair_name(pair)
                all_ext = pair.get("all_ext", False)

                if not os.path.exists(src) or not os.path.exists(dest):
                    logger.warning(f"[Rsync115Sync] [{pair_name}] 目录无效或 CD2 挂载未就绪，跳过本组映射: {src} -> {dest}")
                    continue

                # 配额已尽且非 force：维持原「停止后续映射」语义
                if (mode != "force"
                        and self._rate_limit_enabled
                        and self._upload_window_count >= self._upload_max_per_window):
                    logger.warning(f"[Rsync115Sync] 🚦 本窗口配额已用尽"
                                   f"（{self._upload_window_count}/{self._upload_max_per_window}），"
                                   f"剩余映射留待下一轮")
                    break

                pair_files = []
                # force 预对账结果：批次上限未覆盖的问题必须原样保留在最终清单
                force_pre_missing: List[str] = []
                force_pre_corrupt: List[str] = []
                now_ts = time.time()
                threshold = self._delay_hours * 3600

                if mode == "force":
                    # ---- P0-2：先全盘对账（只读遍历），再只传问题文件 ----
                    # 旧路径对整棵源树做无 --files-from 的 rsync，pair_files 恒为空，
                    # 配额预扣与批次上限全部旁路。现改为：
                    #   全量对账 → 问题相对路径 → 与 ready/retry 共用 files-from + 预扣。
                    # 全量遍历仍受命令入口的 7 天冷却约束；传输受窗口配额约束。
                    force_pre_missing, force_pre_corrupt = self._audit_files_integrity(
                        src, dest, pair_name, all_ext, rel_paths=None)
                    # ⚠️ 预对账已经覆盖整棵树 —— 必须先登记为"本轮核对过"。
                    # 下面两处 `continue`（全盘通过 / 配额耗尽）都会跳过传输段的
                    # `audited_pairs.add`，若不在这里登记，一组"其实已经恢复"的
                    # 历史失败项永远不会被移出 failed 清单，force 也永远不报成功。
                    audited_pairs.add(pair_name)
                    pair_files = _force_problem_rel_paths(
                        pair_name, force_pre_missing, force_pre_corrupt)
                    if not pair_files:
                        logger.info(f"[Rsync115Sync] [{pair_name}] 🔍 force 全量对账通过，"
                                    f"无需传输（缺失 0 / 残缺 0）")
                        continue
                    if not force_transfer_allowed or (
                            self._rate_limit_enabled
                            and self._upload_window_count >= self._upload_max_per_window):
                        # 只读对账已完成；本映射的问题原样进最终清单，不发起上传
                        total_missing.extend(force_pre_missing)
                        total_corrupt.extend(force_pre_corrupt)
                        logger.warning(f"[Rsync115Sync] [{pair_name}] 🚦 配额已尽，force 仅完成对账："
                                       f"{len(pair_files)} 个问题文件留待 /rsync_retry 或下轮 force")
                        continue
                    logger.info(f"[Rsync115Sync] [{pair_name}] 🔍 force 预对账发现 "
                                f"{len(pair_files)} 个问题文件，转入定向传输（受批次上限与配额约束）")

                elif mode == "ready":
                    # 冷却判据的**唯一出口**：条目在队列里存的是「冷却基准时刻」
                    # （min(发现时刻, mtime)，见 _cooldown_basis），到期 = 基准 + 冷却时长。
                    # ⚠️ 两个队列已合并：这里曾另有一条 `_missed_queue` 通道，
                    # 它对"插件重载期间错过的文件"**无条件跳过冷却**。删除它的原因见
                    # _cooldown_basis 的 docstring —— 同一件事现在由基准取 mtime 表达，
                    # 而且顺带避免了「扫到刚落地的文件也立刻传」。
                    for key, basis_ts in list(self._pending_queue.items()):
                        if not key.startswith(f"{pair_name}:"):
                            continue
                        if now_ts - basis_ts < threshold:
                            continue
                        rel_p = key.split(f"{pair_name}:", 1)[1]
                        if os.path.exists(os.path.join(src, rel_p)):
                            pair_files.append(rel_p)
                        else:
                            # 源端已不存在（被删除/移动）：出队，避免长期挂账
                            self._pending_queue.pop(key, None)

                elif mode in ("retry", "backfill"):
                    # 重试/补传模式：若指定了 custom_files 优先按其处理，
                    # 否则 retry 回退到历史异常清单（backfill 不自动回退，
                    # 其候选由 _api_backfill_start 显式传入）
                    if custom_files:
                        raw_target_keys = custom_files
                    elif mode == "backfill":
                        raw_target_keys = []
                    else:
                        # 候选 = failed 清单（v0.7.0 唯一真相源）。此前读的是
                        # `_last_status` 的两个数组，而 ready 失败项从不进那两个
                        # 数组（它们留在冷却队列里），于是「重试」只覆盖 backfill
                        # 与 force 的失败项，ready 的失败项永远走不到这里。
                        raw_target_keys = self._retryable_failed_keys()
                    origin = ("（来自用户指定）" if custom_files
                              else ("（补传模式，无候选）" if mode == "backfill" else "（来自历史异常清单）"))
                    logger.info(f"[Rsync115Sync] [{pair_name}] 候选 {len(raw_target_keys)} 个{origin}")

                    ignored_cnt = 0
                    target_keys = []
                    for k in raw_target_keys:
                        if self._is_ignored(k):
                            ignored_cnt += 1
                            logger.info(f"[Rsync115Sync] [{pair_name}] ⏭ 命中忽略规则，跳过: {k}")
                        else:
                            target_keys.append(k)
                    if ignored_cnt:
                        logger.info(f"[Rsync115Sync] [{pair_name}] 共 {ignored_cnt} 个候选因忽略规则被过滤")

                    for key in target_keys:
                        # 兼容处理前缀匹配：
                        # 格式 A: "任务备注名:相对路径"
                        # 格式 B: "相对路径"（当无任务名前缀时）
                        rel_p = None
                        if key.startswith(f"{pair_name}:"):
                            rel_p = key.split(f"{pair_name}:", 1)[1]
                        elif not any(key.startswith(f"{(p.get('name') or p.get('src') or '').strip().rstrip('/')}:") for p in self._sync_pairs):
                            # key 没有任何已知映射前缀，检查文件是否落在当前 src 下
                            if os.path.exists(os.path.join(src, key)):
                                rel_p = key
                            else:
                                logger.debug(f"[Rsync115Sync] [{pair_name}] 前缀不匹配且源端不存在，跳过: {key}")
                        else:
                            # 属于其它映射任务，交由那一组处理
                            logger.debug(f"[Rsync115Sync] [{pair_name}] 该 key 归属其它映射，跳过: {key}")

                        if rel_p is None:
                            continue

                        rel_p = rel_p.lstrip("/")
                        # 确保源端文件确实存在才加入传输列表
                        if not os.path.exists(os.path.join(src, rel_p)):
                            logger.warning(f"[Rsync115Sync] [{pair_name}] ⚠ 源文件已不存在，"
                                           f"移出失败清单: {rel_p}")
                            # ⚠️ 必须真正移除（pop = 删行），否则它会永远留在
                            # failed 里、每轮 cron 都让 retry 独占一轮 —— 补传
                            # 队列会被一个"源文件都删了"的条目永久卡住。
                            self._failed_files.pop(key, None)
                            continue

                        pair_files.append(rel_p)
                        # 重传前若目标端有大小不一致的残缺文件，先清理确保全新上传秒传
                        dest_f = os.path.join(dest, rel_p)
                        src_f = os.path.join(src, rel_p)
                        if os.path.exists(dest_f) and os.path.exists(src_f):
                            try:
                                if os.path.getsize(dest_f) != os.path.getsize(src_f):
                                    logger.info(f"[Rsync115Sync] [{pair_name}] 🧹 清理目标端残缺文件以便重新秒传: {rel_p}")
                                    os.remove(dest_f)
                            except Exception as e:
                                logger.warning(f"[Rsync115Sync] [{pair_name}] 清理残缺文件失败 {rel_p}: {e}")
                        else:
                            logger.info(f"[Rsync115Sync] [{pair_name}] 🆕 目标端不存在，执行首次上传: {rel_p}")

                # ---- 所有模式（含 force）统一：files-from + 批次上限 + 配额预扣 ----
                if not pair_files:
                    # 本次没有需要处理的文件，跳过该目录（不做全盘对账，避免历史存量文件误报）
                    logger.info(f"[Rsync115Sync] [{pair_name}] 本组无待传输文件，跳过（不做全量对账，避免历史存量误报）")
                    continue

                # ---- 批次上限：单次 rsync 处理量有界，避免命令行过长与瞬时峰值 ----
                # force 截断的问题文件不会进 pending_queue：由预对账清单 +
                # merge_force_anomalies 留在异常清单，供 /rsync_retry 继续。
                deferred = 0
                if len(pair_files) > self._upload_batch_size > 0:
                    deferred = len(pair_files) - self._upload_batch_size
                    pair_files = pair_files[:self._upload_batch_size]
                    logger.info(f"[Rsync115Sync] [{pair_name}] ✂ 本批受批次上限限制，"
                                f"本次处理 {len(pair_files)} 个，剩余 {deferred} 个留待下轮")

                # 进入新一组：更新阶段与组序号，并把上一组的文件/百分比清掉
                # （否则新一组刚起步时，看板会显示上一组停在 100% 的残留数字）
                self._progress_update(pair_index=idx + 1, pair_name=pair_name,
                                      phase="传输", phase_note="", file="",
                                      percent=0, bytes=0, rate="", eta="",
                                      files_total=len(pair_files),
                                      files_left=len(pair_files))
                logger.info(f"[Rsync115Sync] [{pair_name}] 待传输 {len(pair_files)} 个文件:")
                for _p in pair_files:
                    logger.info(f"[Rsync115Sync] [{pair_name}]   - {_p}")
                # rsync 执行已抽为 RsyncRunner（sync/runner.py）：命令构建、临时清单
                # 生命周期、双读线程与停滞看门狗都归它，这里只做配额预扣与结果分类。
                self._current_batch_size = len(pair_files)
                if self._current_batch_size:
                    self._consume_upload_quota(f"（{pair_name} 预留）")
                self._transferred_now = 0
                logger.info(f"[Rsync115Sync] [{pair_name}] ▶ 启动 rsync (模式 {mode}，{len(pair_files)} 个文件)")
                excludes = [ex.strip() for ex in self._exclude_patterns.splitlines() if ex.strip()]
                result = runner.run_with_files(src=src, dest=dest, rel_files=pair_files, excludes=excludes)
                logger.debug(f"[Rsync115Sync] [{pair_name}] 完整命令: {' '.join(shlex.quote(c) for c in result.cmd)}")
                stdout = "\n".join(result.stdout_lines)
                stderr = result.stderr
                if result.timed_out_hard:
                    logger.error(f"[Rsync115Sync] [{pair_name}] ❌ 传输超时（超过 {self._task_timeout} 秒）强制 Kill！")
                if result.timed_out_stall:
                    logger.error(f"[Rsync115Sync] [{pair_name}] ❌ 传输停滞（超过 {runner.stall_limit} 秒无任何输出）强制 Kill！")
                exit_code = result.exit_code
                rsync_cost = result.cost_secs
                if result.timed_out:
                    has_error = True
                # 记录 rsync 关键输出，便于排查传输失败原因
                if exit_code == 0:
                    # ⚠️ 进度帧**不在** stdout 里（读取线程已把它们全部消化掉了）：
                    # `_read_stdout` 只把"非进度"片段攒进 stdout_lines。
                    # 若哪天有人把进度解析挪走，这里会立刻把几百条进度碎片当成
                    # "变更记录"打出来（实测每秒一条），注意这一条与 progress.py 的
                    # 耦合方向：**是进度模块决定这行算不算进度**。
                    up_files = [ln for ln in (stdout or "").splitlines() if ln and not ln.endswith("/") and ln != "./"]
                    logger.info(f"[Rsync115Sync] [{pair_name}] ✅ rsync 完成，退出码 0，耗时 {rsync_cost} 秒，"
                                f"输出 {len(up_files)} 行变更记录")
                    for ln in up_files[:20]:
                        logger.info(f"[Rsync115Sync] [{pair_name}]   ⇪ {ln}")
                    if len(up_files) > 20:
                        logger.info(f"[Rsync115Sync] [{pair_name}]   ... 其余 {len(up_files) - 20} 条已省略")
                elif exit_code in self._TOLERATED_EXIT_CODES:
                    # 23=部分未传输、24=源文件消失，属可容忍告警：记录但不判定整轮失败。
                    # 只影响「整轮是否算失败」，**不**阻止本批对账通过的文件出队与
                    # 登记 strm（P0-1，见 paths.success_keys_after_audit）。
                    logger.warning(f"[Rsync115Sync] [{pair_name}] ⚠ rsync 退出码 {exit_code}"
                                   f"（{'源文件传输中消失' if exit_code == 24 else '部分文件未传输'}），"
                                   f"耗时 {rsync_cost} 秒，按可容忍处理")
                    warn_tail = (stderr or "").strip().splitlines()[-5:]
                    for ln in warn_tail:
                        logger.warning(f"[Rsync115Sync] [{pair_name}]   ⚠ {ln}")
                else:
                    # 致命退出码：必须置位 has_error，否则增量对账恰好无缺失时
                    # 会被误判为成功并推送“全部完整上传到位”的错误通知
                    has_error = True
                    fatal_exit_codes.append(f"{pair_name}={exit_code}")
                    logger.error(f"[Rsync115Sync] [{pair_name}] ❌ rsync 失败，退出码 {exit_code}，"
                                 f"耗时 {rsync_cost} 秒（判定为致命错误）")
                    warn_tail = (stderr or "").strip().splitlines()[-5:]
                    for ln in warn_tail:
                        logger.error(f"[Rsync115Sync] [{pair_name}]   ✗ {ln}")


                # 注：这里原有一段「补齐清单出账」（把本批确实交给 rsync 的条目从
                # `_missed_queue` 移出）。该队列已随冷却判据统一而删除 —— 现在冷却
                # 到期的条目统一存在 `_pending_queue` 里，其出队由下方的对账结果驱动
                # （见「P0-1：出队与 strm 登记只看对账，不看退出码」一段），
                # 时机与粒度都与本段原本的意图一致，且只维护一处状态。
                # The missed-event queue was removed; cool-down entries now live in
                # `_pending_queue` and are settled by the audit result below.

                # ---- 风控特征检测：stderr 命中限流关键词立刻进入退避并终止本轮 ----
                # Rate-limit detection: a keyword hit in stderr triggers back-off
                # and aborts the whole run immediately, instead of hammering 115
                # with the remaining pairs.
                if self._rate_limit_enabled and self._detect_rate_limit_hit(stderr):
                    self._trigger_backoff(f"[{pair_name}] rsync 输出命中限流特征")
                    self._post_reply(channel_event, "🚫 检测到 115/CD2 限流特征，已暂停上传并进入退避期。")
                    break

                # ---- 配额中途耗尽：已完成本组，但不再继续下一组映射 ----
                # Quota exhausted mid-run: this pair is done, stop before touching
                # the next pair. Fixes the previous behaviour where a single run
                # could scan every mapping pair back-to-back with no ceiling.
                if (self._rate_limit_enabled
                        and self._upload_window_count >= self._upload_max_per_window):
                    if mode == "force":
                        force_transfer_allowed = False
                        logger.warning(f"[Rsync115Sync] 🚦 本窗口配额已用尽"
                                       f"（{self._upload_window_count}/{self._upload_max_per_window}），"
                                       f"force 后续映射只做对账、不再上传")
                    else:
                        logger.warning(f"[Rsync115Sync] 🚦 本窗口配额已用尽"
                                       f"（{self._upload_window_count}/{self._upload_max_per_window}），"
                                       f"剩余映射留待下一轮")
                        break

                # 双向对账：ready/retry/backfill 核对本批；force 核对本批传输结果，
                # 再与预对账未尝试部分合并（不重跑整树，避免二次全量遍历）。
                #
                # ⚠️ audit 在 src/dest 任一不存在时返回**空清单**（不是「全部通过」）。
                # 若不拦截，会把本批全部当成成功：错误出队、arm strm，并因
                # audited_keys 清掉历史异常 —— 挂载掉线时的静默数据丢失。
                attempted_keys = [f"{pair_name}:{p}" for p in pair_files]
                audit_valid = os.path.exists(src) and os.path.exists(dest)
                if not audit_valid:
                    logger.warning(
                        f"[Rsync115Sync] [{pair_name}] ⚠ 源/目标目录不可用，跳过对账结算"
                        f"（不出队、不 arm strm、不改历史异常）: {src} -> {dest}")
                    mount_errors.append(pair_name)
                    unsettled_keys.update(attempted_keys)
                    if mode == "force":
                        total_missing.extend(force_pre_missing)
                        total_corrupt.extend(force_pre_corrupt)
                    elif mode in ("ready", "retry", "backfill"):
                        # 保守：本批记为仍缺失，仅用于本轮报告；**不写失败清单**
                        # （它们仍留在原队列，下一轮继续判）
                        total_missing.extend(attempted_keys)
                    # 注意：不可用时绝不能把 backfill 的 key 加进 _backfill_done_keys，
                    # 否则会被末尾「移除已处理 key」逻辑从补传队列永久删掉，
                    # 而 unsettled_keys 又让它不进失败清单 —— 两边同时丢失跟踪。
                    continue

                # ⚠️ 对账是**整轮里最耗时的一段**，而它不是 rsync 干的 ——
                # 实机：102 个文件 rsync 只跑 2 秒（全秒传），随后对账用了
                # 3 分半。不在这里切阶段的话，进度卡会一直停在 100%、
                # 并显示「已 N 秒没有收到 rsync 输出」，用户会以为卡死了。
                # 切了阶段至少说明"现在在做别的事"，且进度条不会再假装在传输。
                self._progress_update(phase="对账核对", percent=100,
                                      rate="", eta="", file="",
                                      phase_note="正在逐文件比对源端与 CD2 挂载点的大小"
                                      )
                m_list, c_list = self._audit_files_integrity(
                    src, dest, pair_name, all_ext, rel_paths=pair_files)
                audited_pairs.add(pair_name)
                audited_keys.update(attempted_keys)
                if mode == "force":
                    final_m, final_c = _merge_force_anomalies(
                        force_pre_missing, force_pre_corrupt,
                        attempted_keys, m_list, c_list)
                    total_missing.extend(final_m)
                    total_corrupt.extend(final_c)
                    succeeded = _success_keys_after_audit(pair_name, pair_files, m_list, c_list)
                    synced_count += len(succeeded)
                else:
                    synced_count += len(pair_files)
                    total_missing.extend(m_list)
                    total_corrupt.extend(c_list)

                # 把本组真正传输的个数累加进本轮总数
                transferred_total += int(getattr(self, "_transferred_now", 0) or 0)

                logger.info(f"[Rsync115Sync] [{pair_name}] 🔍 对账结果: 本次核对 {len(pair_files)} 个，"
                            f"缺失 {len(m_list)} 个，残缺 {len(c_list)} 个")
                for k in m_list:
                    logger.warning(f"[Rsync115Sync] [{pair_name}]   ✗ 缺失未同步: {k}")
                for k in c_list:
                    logger.warning(f"[Rsync115Sync] [{pair_name}]   ✗ 大小残缺: {k}")

                # ---- CD2 在传核对（v0.8.2，TODO 10.5）----
                # ⚠️ **必须在对账之后、出队/结算之前**：下面的 ready 出队分支要用它，
                # 而它在 v0.8.2 第一版里被写在结算段（更靠后）→ ready 分支引用到
                # 尚未绑定的局部变量，抛 `UnboundLocalError`，整轮同步中断
                # （review 抓到的致命缺陷，v0.8.3 修）。批次粒度：本组文件一次查询。
                # 在传/排队的条目本轮不判失败（大文件传输中目标端暂时不一致属正常）；
                # CD2 未启用/查不到时返回空集合，**什么都不改变**（三态语义）。
                cd2_blocked_keys: set = set()
                pair_attempted = [f"{pair_name}:{p}" for p in pair_files]
                if pair_attempted:
                    cd2_blocked_keys = set(
                        self._cd2_hold_failed_settlement(pair_attempted).keys())
                    # 累加到本轮集合：结算段与「恢复」扫描都要看它
                    round_cd2_blocked |= cd2_blocked_keys

                # ---- P0-1：出队与 strm 登记只看对账，不看退出码 ----
                # exit 23/24 是整批告警；批内已就绪文件若被 `exit_code == 0`
                # 拦住，会永不出队、也永不进入 strm 观察。
                # ⚠️ ready 与 retry 的结算共用 `_settle_candidate_batch`
                # （v0.8.7，修 2026-11-14 实测缺陷）：此前结算写在 ready 分支里，
                # retry（看板批量直传 `/sync_item` 的模式）只调 arm_watch ——
                # 而它对非视频文件直接跳过，于是那批行的台账 status 永远停在
                # candidate：行不在缓存 → ready 巡检取不到件 → 看板「冷却队列」
                # 挂死直到插件重载。抽成共享方法后两处不可能再分叉。
                if mode in ("ready", "retry"):
                    watchable_keys = self._settle_candidate_batch(
                        pair_name, pair_files, m_list, c_list, cd2_blocked_keys)
                    # strm 交叉验证：登记待观察（有 strm_dir 的映射才实际生效）
                    if watchable_keys:
                        armed = self._strm_arm_watch(sorted(watchable_keys))
                        if armed:
                            logger.info(f"[Rsync115Sync] [{pair_name}] 📺 已登记 {armed} 个文件进入 "
                                        f"strm 观察期（{self._strm_grace_minutes} 分钟内未生成 strm 将标记疑似异常）")

                # 补传模式：无论本批成功与否都从补传队列移除
                # （失败的会进入 missing/corrupt 清单，由 /rsync_retry 接手，
                #   若留在补传队列会与异常清单重复处理）
                # ⚠️ 但**被 CD2 hold 的**除外（review F4）：它没被重传、也没进
                # 失败清单，出队后就只剩 failed 行这一条跟踪，补传队列的计数
                # 会比实际少一条 —— 看板进度与真实工作量脱节。
                # Back-fill: drain entries once attempted, except CD2-held ones.
                if mode == "backfill":
                    self._backfill_done_keys |= _settle.compute_backfill_done(
                        pair_name=pair_name, pair_files=pair_files,
                        done_keys=self._backfill_done_keys, cd2_blocked_keys=cd2_blocked_keys)

            self.save_data("pending_queue", self._pending_queue)

            # 推进补传队列：移除本轮已处理的文件并落盘，保证跨重载可续跑
            # Advance the back-fill queue: drop processed keys and persist, so the
            # run resumes exactly where it stopped after a reload or host restart.
            if mode == "backfill" and self._backfill_done_keys:
                before = len(self._backfill_queue)
                self._backfill_queue = [
                    k for k in self._backfill_queue if k not in self._backfill_done_keys
                ]
                self.save_data("backfill_queue", self._backfill_queue)
                logger.info(f"[Rsync115Sync] 📦 补传队列推进：{before} → {len(self._backfill_queue)}"
                            f"（本轮处理 {len(self._backfill_done_keys)} 个）")

            # 结果合并（v0.7.0）：真相源是 `_failed_files`（台账 status=failed）。
            # - force 全量模式：以本轮全盘扫描结果为准，直接替换。
            # - ready/retry/backfill 增量模式：本轮"已核对且恢复正常"的移出；
            #   本轮未涉及的历史失败项保留，避免因为增量对账而误清空。
            # 忽略清单内的条目一律不进入失败清单。
            round_failed: Dict[str, str] = {}
            # v0.8.2（TODO 10.5）：被判为「仍在 CD2 上传」而**本轮不判失败**的 key。
            # 已在本组内（出队/结算前）逐组累加进 `round_cd2_blocked`；
            # 这里再兜一次是为了覆盖 force 的预对账条目（它不在 pair_files 里）。
            # CD2 未启用或查询失败时集合为空，**什么都不改变**（三态语义）。
            round_failed = _settle.merge_round_failed(
                total_missing, total_corrupt,
                unsettled_keys=unsettled_keys, cd2_blocked_keys=round_cd2_blocked,
                is_ignored=self._is_ignored)

            now_fail_ts = time.time()

            def _was_audited(k: str) -> bool:
                """这个 key 本轮的对账结果是否权威（而不是「没看到」）。"""
                return _settle.was_audited(
                    k, audited_keys=audited_keys, audited_pairs=audited_pairs, mode=mode)

            # 本轮核对过、且已不在失败集合里的 → 移出 failed。
            # ⚠️ 不能只 `forget_key`：force / backfill 的成功路径**不会**再写一次
            # status（force 没有成功状态写入；backfill 不登记观察；非视频文件在
            # arm_watch 里被跳过）。只摘缓存的话行仍是 failed，重载后原样复活、
            # 无限重试。正确处置分两种：
            #   · 已在观察期（retry 成功 → arm_watch 已改成 pending_verify）→ 摘缓存
            #   · 其余成功项 → 落终态 done（并记 synced_at），永不复活
            # 未核对的历史失败项保留：force 在挂载不可用/配额耗尽时会跳过某些
            # 映射，不能因为"这轮没看到它"就当作已恢复。
            recovered = 0
            for k in list(self._failed_files.keys()):
                # ⚠️ 被 CD2 hold 的条目**不是**「已不在失败集合」，而是「本轮不判」——
                # 必须跳过（review F2），否则会被 retire 成 done，云端还没有却从
                # 跟踪中消失。它们下一轮继续接受对账或由回退入口处理。
                if k in round_failed or k in round_cd2_blocked or not _was_audited(k):
                    continue
                if k in (getattr(self, "_strm_watch", None) or {}):
                    _store_mod.forget_key(self._failed_files, k)
                else:
                    _store_mod.retire_key(self._failed_files, k,
                                          synced_at=time.time())
                recovered += 1
                ledger = getattr(self, "_ledger", None)
                if ledger is not None:
                    try:
                        ledger.clear_fail_reason(k)
                        # ⚠️ 必须同清 exhausted_at / retry_count（review R1）：
                        # 只清 fail_reason 的话，列上残留的 exhausted_at 会在
                        # 该文件**下一次**失败时经 `_mark_failed` 的 prev 保留
                        # 逻辑与 upsert COALESCE 复活 —— 表现为"从未达上限
                        # 却显示已停止自动重试、且永远不自动重试"，重载后才
                        # 与内存分叉暴露。
                        ledger.clear_field(k, "exhausted_at")
                        ledger.set_field(k, "retry_count", 0)
                    except Exception:
                        pass
            newly_exhausted: List[str] = []
            for k, reason in round_failed.items():
                prev = self._failed_files.get(k)
                is_new = not isinstance(prev, dict)
                # 保留首次判失败的时刻：它回答"这个问题存在多久了"
                ts = (prev or {}).get("ts", now_fail_ts) if isinstance(prev, dict) else now_fail_ts
                # 计数：只有「重试轮且该文件上一轮就在失败清单里」才 +1。
                # 首次失败（ready/backfill）count 保持 0；force 全量对账的重写
                # 不消耗预算（它没有"再试一次"的语义）。
                # ⚠️ 开关关闭时**不计数**（review R2）：否则长期失败的文件会
                # 静默攒出几十次计数，用户一开开关立刻"达上限"—— 宣称
                # "连续失败 3 次"而实际是 11 次，通知本身就是假的。
                prev_count = int(prev.get("count", 0)) if isinstance(prev, dict) else 0
                new_count = _settle.next_retry_count(
                    mode=mode, is_new=is_new, prev_count=prev_count,
                    auto_retry_enabled=self._auto_retry_enabled)
                self._mark_failed(k, reason, ts, count=new_count)
                # 达上限判定：仅当开关开启、且是从「未达上限」跨到「达上限」。
                # 用 exhausted_at 承载「已停止」这个事实（NULL=未达），
                # 判定条件是「新计数达到上限」而非「计数 >= 上限」——
                # 用户之后把上限改大，已判定的文件不会被追溯推翻。
                if _settle.should_mark_exhausted(
                        mode=mode, auto_retry_enabled=self._auto_retry_enabled,
                        new_count=new_count, limit=self._auto_retry_limit,
                        prev_exhausted_at=(prev or {}).get("exhausted_at") if isinstance(prev, dict) else None):
                    # 只收集，不在此处落盘 —— exhausted_at 的写入延迟到本轮
                    # 结尾与告警一起做（review R6：标记与通知之间隔了太多
                    # 可抛异常的步骤，写早了会把 NULL→非NULL 的转变「烧掉」，
                    # 异常后永远不再发告警）。判定本身仍以 prev 为准，
                    # 不受延迟影响（prev 只在本循环读）。
                    newly_exhausted.append(k)
            # 失败清单的落盘：台账模式下值是 LedgerMapping，save_data 会被
            # 护栏静默跳过（它已自行落库）；降级模式下是普通 dict，这里就是
            # 唯一的持久化手段 —— 同一个调用在两种模式下都正确。
            self.save_data("failed_files", self._failed_files)
            self._sync_failed_projection()
            if mode == "retry":
                # 既没恢复任何条目、也没有实际传输 → 这一轮毫无进展。
                # 让出 30 分钟给补传队列，避免一个修不好的条目永久独占 cron。
                if recovered == 0 and transferred_total == 0:
                    self._failed_retry_stalled_until = time.time() + 1800
                else:
                    self._failed_retry_stalled_until = 0.0
            final_missing = self._last_status["missing_files"]
            final_corrupt = self._last_status["corrupt_files"]
            total_missing, total_corrupt = final_missing, final_corrupt

            logger.info(f"[Rsync115Sync] 📋 失败清单已更新: 缺失 {len(final_missing)} 个 / 残缺 {len(final_corrupt)} 个 "
                        f"(本轮核对 {len(audited_keys)} 个，模式 {mode})")

            end_time = datetime.now()
            duration = int((end_time - start_time).total_seconds())
            self._last_status["end_time"] = end_time.strftime("%Y-%m-%d %H:%M:%S")

            # 目录不可用不算「本轮无事发生」：必须让用户知道这批没结算，
            # 否则会显示成一次干净的成功巡检。
            if mount_errors:
                has_error = True
            is_success = (not has_error and not total_missing and not total_corrupt)
            self._last_status["success"] = is_success

            # 全量校验冷却只在成功时开始计时：失败不占用额度，便于立即排障重试
            if mode == "force" and not has_error:
                self._mark_force_done()

            # 判断异常集合是否发生变化（用于抑制重复告警）
            anomaly_now = set(total_missing) | set(total_corrupt)
            anomaly_changed = (anomaly_now != prev_anomaly_set)

            if is_success:
                self._last_status["state"] = "completed"
                if mode == "force":
                    msg = f"🎉 115网盘全量同步与对账完成！\n耗时: {duration} 秒\n未发现任何缺失或残缺文件。"
                    should_notify = True
                elif synced_count == 0:
                    # 定时巡检空转：没有任何文件需要处理，无需打扰用户
                    msg = f"✅ 本轮无需同步（暂无冷却就绪或待重试文件）\n耗时: {duration} 秒\n冷却队列与异常清单均为空。"
                    should_notify = False
                else:
                    # ⚠️ 措辞必须区分「真的传了」与「全都已在云端（秒传/已存在）」。
                    #
                    # 这里曾经一律写「本次处理 {synced_count} 个文件，全部完整上传到位」，
                    # 而 `synced_count` 是**交给 rsync 的候选数**：实测同一批 102 个
                    # 文件早已同步完成、每轮全被 `--size-only` 跳过（日志里
                    # `sent 4,656 bytes ... speedup is 18,048,967`），却每 2 小时
                    # 报一次「全部完整上传到位」，累计 69 次 —— 用户会以为插件
                    # 一直在做无用功，而我们确实在说一件没发生的事。
                    # Now the wording distinguishes "actually transferred" from
                    # "everything was already there", because synced_count counts
                    # candidates, not transfers.
                    if transferred_total:
                        msg = (f"🎉 115网盘同步与对账完成！\n耗时: {duration} 秒\n"
                               f"📤 实际传输 {transferred_total} 个 · 核对 {synced_count} 个，云端均已完整。")
                    else:
                        msg = (f"✅ 115网盘同步与对账完成（无需上传）\n耗时: {duration} 秒\n"
                               f"🔍 核对 {synced_count} 个，云端文件均已存在且大小一致，本次没有需要上传的内容。")
                    should_notify = True
            else:
                self._last_status["state"] = "failed"
                # rsync 致命退出码优先说明：此时退出码才是根因，
                # 缺失/残缺计数可能只是它的次生结果
                code_hint = ""
                if fatal_exit_codes:
                    code_hint = f"❌ rsync 失败: {', '.join(fatal_exit_codes)}\n"
                # 失败路径**保留全部数字**（这是用户排查的唯一依据），
                # 但把两条重复的 💡 提示合并成一行 —— 它们在两个分支里
                # 各出现一次，且说的是同一件事。
                tips = "👉 /rsync_retry 重试 · /rsync_ignore <剧名> 忽略存量"
                if mount_errors:
                    code_hint += f"⚠ 目录不可用、本批未结算: {', '.join(mount_errors)}\n"
                # 通知判据（v0.7.0 统一）：只看**失败清单是否变化**，外加
                # 致命退出码与目录不可用。此前是两条互相打架的规则：
                # `synced_count > 0` 就必发（ready 失败项留在队列里每轮重传，
                # 于是每 2 小时刷一次「存在未完成项」）；而 `synced_count == 0`
                # 且清单未变就静默（backfill 失败项报一次后永久沉默）。
                # 收敛后失败项只有一份清单，判据也就只剩一条。
                if anomaly_changed or fatal_exit_codes or mount_errors:
                    if not total_missing and not total_corrupt:
                        head = "✅ 115同步失败清单已清空"
                    else:
                        head = "⚠️ 115同步失败清单有更新"
                    msg = (
                        f"{head}\n"
                        f"耗时: {duration} 秒\n"
                        f"{code_hint}"
                        # 候选数与实际传输数是两回事，分开写
                        f"📤 实际传输 {transferred_total} 个（核对 {synced_count} 个）\n"
                        f"🔍 缺失未同步 {len(total_missing)} 个 · "
                        f"大小残缺 {len(total_corrupt)} 个\n"
                        f"{tips}"
                    )
                    should_notify = True
                else:
                    # 定时巡检：失败清单与上次完全一致 → 静默，不打扰用户
                    msg = (
                        f"ℹ️ 115定时巡检完成，失败清单无变化\n"
                        f"耗时: {duration} 秒\n"
                        f"🔍 仍待处理: 缺失 {len(total_missing)} 个 / 残缺 {len(total_corrupt)} 个"
                    )
                    should_notify = False

            logger.info(f"[Rsync115Sync] ⏹ 任务结束 (模式 {mode}，耗时 {duration} 秒，传输 {synced_count} 个，"
                        f"状态 {'成功' if is_success else '存在异常'}，通知 {'发送' if (channel_event or (self._notify and should_notify)) else '静默'})")

            # 用户主动发起的命令：无论结果都必须回复给发起人
            if channel_event:
                self._post_reply(channel_event, msg)
            elif self._notify and should_notify:
                # 定时任务没有发起人，必须带上 mtype 才能交由宿主按「通知场景开关」
                # 路由受众。不带 mtype 时 check_message 会跳过范围校验，消息将
                # 广播给所有渠道的所有用户；带 mtype 后默认按「插件」场景 = 仅管理员。
                mtype = self._plugin_mtype()
                if mtype is None:
                    # 无法确定消息类型时宁可不发，也不重演“广播给全部用户”的问题
                    logger.warning(f"[Rsync115Sync] 宿主 MessageType 不可用，已跳过本次通知以免广播："
                                   f"{msg.replace(chr(10), ' | ')}")
                else:
                    self.post_message(mtype=mtype, title="115网盘同步报告", text=msg)
            else:
                logger.info(f"[Rsync115Sync] {msg.replace(chr(10), ' | ')}")

            # 达上限告警（v0.8.1）：与上面的「清单变化报告」是**两条独立消息**。
            # 自动重试轮里新一批文件耗尽预算，单独发一条，正文明确「已停止自动
            # 重试、需要人工处理」。只在**定时轮**发（manual_trigger=False）；
            # 人工触发在场，结果已通过回执/看板可见（review R3：看板按钮走
            # HTTP、没有 channel_event，不能按 channel_event 判定）。
            if newly_exhausted:
                # v0.8.1（review R6）：**先标记、后通知**的顺序反了会让一次
                # 异常永久吞掉告警（exhausted_at 已落盘 → NULL→非NULL 的转变
                # 不会再被观察到）。现在在此处（本轮已无其它可抛异常的步骤）
                # 统一落盘 + 发送；发送失败（post_message 内部已兜底）不会
                # 影响标记本身，两条独立消息的语义也不变。
                for _k in newly_exhausted:
                    self._mark_exhausted(_k)
                if not manual_trigger:
                    self._notify_retry_exhausted(newly_exhausted)

        except Exception as e:
            logger.error(f"[Rsync115Sync] ❌ 同步过程发生异常: {e}\n{traceback.format_exc()}")
            self._post_reply(channel_event, f"❌ 同步过程发生严重异常: {str(e)}")
        finally:
            self._is_running = False
            self._current_process = None
            # 进度是"正在跑"的观测：任务结束就该消失。留着它会让看板在空闲时
            # 显示上一轮的百分比，而那是个已经结束的进程的数字。
            self._progress_snapshot_clear()
            self._lock.release()

    def _audit_files_integrity(self, source_dir: str, target_dir: str, pair_name: str,
                               all_ext: bool, rel_paths: Optional[List[str]] = None) -> Tuple[List[str], List[str]]:
        """
        对账审计（增量模式）。

        rel_paths 不为 None 时：仅核对本次实际参与同步的文件（冷却就绪 / 定向重试），
        不再全盘 os.walk 整个媒体库，避免历史存量文件被反复误报为缺失。
        rel_paths 为 None 时：执行全量扫描（仅供 force 强制全量模式使用）。
        """
        missing, corrupt = [], []
        if not os.path.exists(source_dir) or not os.path.exists(target_dir):
            return missing, corrupt

        # 全量对账的扩展名判据与入库闸门同一实现（all_ext 分支由它内部处理）。
        # 这里原先自己解析了一份 valid_exts 并只判 `not all_ext`，
        # 与入库闸门是两份独立实现 —— 两份一旦分叉，对账就会去核对一批
        # 根本不会被同步的文件，把异常清单刷出永远消不掉的条目。
        audit_pair = {"all_ext": all_ext}

        if rel_paths is not None:
            # ---- 增量对账：只检查指定文件 ----
            for rel_f in rel_paths:
                rel_f = (rel_f or "").lstrip("/")
                if not rel_f:
                    continue
                src_f = os.path.join(source_dir, rel_f)
                dest_f = os.path.join(target_dir, rel_f)
                key = f"{pair_name}:{rel_f}"

                if self._is_ignored(key) or not os.path.exists(src_f):
                    continue

                if not os.path.exists(dest_f):
                    missing.append(key)
                    continue

                try:
                    if os.path.getsize(src_f) != os.path.getsize(dest_f):
                        corrupt.append(key)
                except Exception:
                    corrupt.append(key)

            return missing, corrupt

        # ---- 全量对账：force 模式专用 ----
        now_ts = time.time()
        cooling_seconds = self._delay_hours * 3600   # 条目存的是冷却基准，见 _cooldown_basis

        for root, _, files in os.walk(source_dir):
            for f in files:
                if _is_junk_file_name(f):
                    continue
                if not _wh_valid_extension(audit_pair, f, self._media_extensions):
                    continue

                src_f = os.path.join(root, f)
                rel_f = os.path.relpath(src_f, source_dir)
                dest_f = os.path.join(target_dir, rel_f)
                key = f"{pair_name}:{rel_f}"

                # 忽略清单中的文件不参与对账
                if self._is_ignored(key):
                    continue

                # 冷却期内的文件属于正常等待调度，不计入缺失/待重试。
                # 队列值 = 冷却基准（min(发现时刻, mtime)），判据与 _execute_sync 一致。
                if key in self._pending_queue:
                    basis_ts = self._pending_queue[key]
                    if (now_ts - basis_ts) < cooling_seconds:
                        continue

                if not os.path.exists(dest_f):
                    missing.append(key)
                    continue

                try:
                    if os.path.getsize(src_f) != os.path.getsize(dest_f):
                        corrupt.append(key)
                except Exception:
                    corrupt.append(key)

        return missing, corrupt

