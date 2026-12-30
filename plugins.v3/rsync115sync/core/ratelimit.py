"""上传限流与退避（RatelimitMixin）：配额、窗口、风控检测与退避。

从 SyncOpsMixin 与主类搬出；限流计数等状态仍留组合实例。
"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Tuple

from app.sdk.logging import logger


class RatelimitMixin:
    """限流/配额/退避方法。"""

    def _window_reset_minutes(self, now_ts: float) -> int:
        """
        距当前上传窗口重置还剩多少分钟（向上取整）；窗口未启动时返回 0。

        窗口起点 `_upload_window_start` 在第一批上传时才开始计时（sync_ops
        的 `_consume_upload_quota`），所以"窗口从未用过"时没有"重置"概念，
        返回 0 让前端不显示 —— 显示「重置还需 30 分钟」反而会让用户以为
        现在不能传。
        """
        start = float(getattr(self, "_upload_window_start", 0.0) or 0.0)
        if start <= 0:
            return 0
        secs = int(getattr(self, "_upload_window_secs", 1800) or 1800)
        remaining = secs - (now_ts - start)
        if remaining <= 0:
            return 0
        return max(1, -(-int(remaining) // 60))   # ceil

    def _load_rate_limit_state(self):
        """
        从插件数据目录恢复限流窗口与退避状态。

        Restore window counter and back-off deadline from the plugin data
        directory. Must run before any upload decision is made.
        """
        self._upload_window_start = float(self.get_data("upload_window_start") or 0.0)
        self._upload_window_count = int(self.get_data("upload_window_count") or 0)
        self._upload_blocked_until = float(self.get_data("upload_blocked_until") or 0.0)
        # 历史退避次数（v0.8.5）：旧数据没有这个键，缺省 0 即可
        self._backoff_count = int(self.get_data("backoff_count") or 0)

    def _persist_rate_limit_state(self):
        """
        持久化限流状态。

        Persist throttling state. Written before the first count is charged so
        that a restart cannot open a race window that bypasses the limiter.
        """
        self.save_data("upload_window_start", self._upload_window_start)
        self.save_data("upload_window_count", self._upload_window_count)
        self.save_data("upload_blocked_until", self._upload_blocked_until)
        self.save_data("backoff_count", int(getattr(self, "_backoff_count", 0) or 0))

    def _rate_limit_allows(self) -> Tuple[bool, str]:
        """
        上传闸门：判断当前是否可以发起本批上传。

        Upload gate: decide whether this batch may start uploading now.

        返回 (是否放行, 原因说明)，原因用于回显给用户。
        Returns (allowed, human_readable_reason); the reason is surfaced to the user.

        三层判定 / three sequential checks:
          1) 退避期未过 → 拒绝 / still inside back-off → deny
          2) 窗口已过期 → 计数归零并前移窗口 / window expired → reset and roll forward
          3) 窗口内计数达上限 → 拒绝 / quota exhausted → deny
        """
        if not self._rate_limit_enabled:
            return True, ""

        now_ts = time.time()

        # 1) 风控退避期 / back-off window
        if now_ts < self._upload_blocked_until:
            remain = int(self._upload_blocked_until - now_ts)
            return False, f"风控退避中，还需等待 {max(1, remain // 60)} 分钟"

        # 2) 窗口滚动 / roll the counting window when it has elapsed
        if self._upload_window_start <= 0 or (now_ts - self._upload_window_start) >= self._upload_window_secs:
            self._upload_window_start = now_ts
            self._upload_window_count = 0

        # 3) 窗口配额 / per-window quota
        if self._upload_window_count >= self._upload_max_per_window:
            elapsed = int(now_ts - self._upload_window_start)
            remain = max(1, self._upload_window_secs - elapsed)
            return False, (f"本窗口配额已用尽（{self._upload_window_count}/{self._upload_max_per_window}），"
                           f"约 {max(1, remain // 60)} 分钟后继续")

        return True, ""

    def _consume_upload_quota(self, batch_info: str = "") -> int:
        """
        扣减配额：把本批实际上传的文件数并入窗口计数并落盘。

        Charge the quota: add this batch's file count to the window counter and
        persist it immediately.

        调用时机是在 rsync 启动**之前**预留：若在传输过程中插件被重载，
        已提交的文件数不会因内存状态丢失而让下一批绕过限流。
        Called BEFORE rsync starts (pre-charged). If the plugin is reloaded while
        a transfer is in flight, the already-committed count is not lost with the
        in-memory state, so the next batch cannot bypass the limiter.

        返回扣减后的窗口计数 / returns the updated window count.
        """
        if not self._rate_limit_enabled:
            return self._upload_window_count
        count = self._current_batch_size
        if count <= 0:
            return self._upload_window_count
        self._upload_window_count += count
        self._persist_rate_limit_state()
        logger.info(f"[Rsync115Sync] 🚦 上传配额扣减 {count} 个{batch_info}，"
                    f"本窗口累计 {self._upload_window_count}/{self._upload_max_per_window}")
        return self._upload_window_count

    def _detect_rate_limit_hit(self, stderr: str) -> bool:
        """
        从 rsync 错误输出中识别 115 / CD2 的风控特征串。

        Detect 115 / CD2 rate-limiting signatures in rsync stderr. Matching is
        case-insensitive and substring-based, so `429`, `too many requests`,
        `rate limit` and similar messages all trigger a back-off.
        """
        if not stderr:
            return False
        lowered = stderr.lower()
        for kw in self._rate_limit_keywords.splitlines():
            kw = kw.strip().lower()
            if kw and kw in lowered:
                return True
        return False

    def _trigger_backoff(self, reason: str):
        """
        命中风控：进入退避期，后续批次在退避结束前一律不放行。

        Enter back-off after a rate-limit hit. No batch is permitted until the
        back-off deadline passes, giving 115's side time to settle.

        历史退避次数（v0.8.5，TODO 9）持久化：看板用它回答「这个阈值合不合理」——
        若一个月只退避一两次，说明阈值保守得刚好；频繁退避就该调大批次/窗口。
        """
        self._upload_blocked_until = time.time() + self._backoff_secs
        # 退避期间窗口计数一并归零，避免退避结束后立刻撞上配额上限
        self._upload_window_start = 0.0
        self._upload_window_count = 0
        # 累计计数：只在触发时 +1（重载后从 save_data 恢复，见 _load_rate_limit_state）
        self._backoff_count = int(getattr(self, "_backoff_count", 0) or 0) + 1
        self._persist_rate_limit_state()
        logger.warning(f"[Rsync115Sync] 🚫 触发风控退避：{reason}，"
                       f"暂停上传 {self._backoff_secs // 60} 分钟"
                       f"（历史累计 {self._backoff_count} 次）")

    def _force_cooldown_allows(self) -> Tuple[bool, str]:
        """
        force 全量校验的冷却判定。

        该模式会遍历 115 挂载点全目录，是本插件最重的 API 操作，
        因此按天限频。只有成功执行才推进时间戳——失败不占用冷却额度，
        便于排障（重复尝试仍受窗口配额约束，不会无限冲击 115）。
        """
        days = max(0, int(self._force_cooldown_days))
        if days <= 0 or self._last_force_ts <= 0:
            return True, ""
        elapsed = time.time() - self._last_force_ts
        remain = days * 86400 - elapsed
        if remain <= 0:
            return True, ""
        hours = int(remain // 3600)
        next_ts = datetime.fromtimestamp(self._last_force_ts + days * 86400)
        return False, (f"全量校验冷却中（每 {days} 天一次），"
                       f"约 {hours} 小时后可用，最早 {next_ts.strftime('%Y-%m-%d %H:%M')}")

    def _mark_force_done(self):
        """
        记录一次成功的全量校验，开始计算冷却。

        Record a successful full verification and start the cool-down clock.
        Called only on success, so a failed run does not consume the allowance.
        """
        self._last_force_ts = time.time()
        self.save_data("last_force_ts", self._last_force_ts)

