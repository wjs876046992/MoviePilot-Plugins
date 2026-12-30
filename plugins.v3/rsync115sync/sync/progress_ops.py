"""进度快照（ProgressMixin）：进度状态更新与快照读取。

从主类搬出；进度状态仍挂组合实例。
"""
from __future__ import annotations

import threading
import time
from typing import Any, Dict, Optional, Tuple


class ProgressMixin:
    """进度更新/快照方法。"""

    def _progress_state(self) -> Tuple[Dict[str, Any], Any]:
        """
        取 (进度字典, 锁)，**缺失时惰性补建**。

        Lazily create the progress dict/lock when absent.

        ⚠️ 为什么不是简单地在 `init_plugin` 里建好就算：本仓有大量
        `__new__` 构造的最小实例（单测、`/status` 的若干调用路径），它们从不跑
        `init_plugin`，因此这些属性**不存在**。本仓为同一件事已经栽过四次
        （`_rate_limit_enabled` / `_upload_window_secs` / `_ledger` / 这里），
        每次表现都是"某个接口突然 AttributeError"。
        加上这个访问器之后，进度相关的读写**不可能**再因此抛异常 ——
        它比在每个调用点写 `getattr` 更难犯错。
        Minimal `__new__`-built instances never run init_plugin, so these attributes
        may not exist. Self-healing access removes a whole class of failures.
        """
        lock = self.__dict__.get("_progress_lock")
        if lock is None:
            lock = threading.Lock()
            self.__dict__["_progress_lock"] = lock
        state = self.__dict__.get("_progress")
        if state is None:
            state = {}
            self.__dict__["_progress"] = state
        return state, lock

    def _progress_reset(self, mode: str, total_pairs: int) -> None:
        """
        一轮同步开始时重置进度（上一轮的残留必须清掉，否则看板会显示过期数字）。

        Reset progress at the start of a run. A stale snapshot from the previous run
        is worse than none: the dashboard would show a plausible-looking percentage
        for a process that is no longer running.
        """
        state, lock = self._progress_state()
        with lock:
            state.update({
                "mode": mode,
                "started_at": time.time(),
                "updated_at": None,
                "pair_index": 0,
                "pair_total": total_pairs,
                "pair_name": "",
                "file": "",
                "files_total": None,
                "files_left": None,
                "percent": 0,
                "bytes": 0,
                "rate": "",
                "eta": "",
                "phase": "准备",
                # 阶段说明：用于"这一阶段在做什么、为什么进度条不动"这类解释。
                # 实机证明它有必要 —— 对账 3.5 分钟、rsync 只 2 秒，
                # 没有它的话那 3.5 分钟就是一个停住的 100% 进度条。
                "phase_note": "",
            })

    def _progress_update(self, **fields: Any) -> None:
        """
        合并式更新进度字段（读取线程每收到一条 progress2 就调一次）。

        Merge-update the progress snapshot. `updated_at` 由这里统一打戳 ——
        前端靠它算"最近更新 x 秒前"，因为 rsync 在扫描/收尾阶段会**长时间静默**，
        光看百分比不变会让人以为卡死了（实测：一批传完会重复打印若干条 100%）。
        """
        state, lock = self._progress_state()
        with lock:
            if not state:
                return
            state.update(fields)
            state["updated_at"] = time.time()

    def _progress_snapshot(self) -> Optional[Dict[str, Any]]:
        """
        给 /status 的进度快照（**只读副本**，防止调用方拿到内部字典）。

        A read-only copy for /status. 未运行时返回 None —— 前端据此整块隐藏，
        不必判断字段是否齐全。
        """
        state, lock = self._progress_state()
        with lock:
            if not state:
                return None
            snap = dict(state)
        # 由快照算派生字段，不存进状态里（避免两份时间互相漂移）
        start = snap.get("started_at")
        upd = snap.get("updated_at")
        now = time.time()
        snap["elapsed_seconds"] = int(now - start) if start else 0
        snap["stale_seconds"] = int(now - upd) if upd else None
        return snap

    def _progress_snapshot_clear(self) -> None:
        """任务收尾时清空进度快照（看板据此整块隐藏进度区）。"""
        state, lock = self._progress_state()
        with lock:
            state.clear()

