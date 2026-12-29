"""批次结算的纯判定（无宿主依赖，可独立单测）。

从 `_execute_sync` 提炼：这些判定只依赖入参，不读写插件状态，
便于用参数化用例覆盖每个分支（P0-1 这类出队/失败清单缺陷正是
靠这种纯函数 + 参数化测试拦住的）。
"""
from __future__ import annotations

from typing import Any, Callable, Dict, Iterable, Set

# 与 store.FAIL_MISSING / FAIL_CORRUPT 取值一致（fail_reason 列）
FAIL_MISSING = "missing"
FAIL_CORRUPT = "corrupt"


def merge_round_failed(total_missing: Iterable[str], total_corrupt: Iterable[str],
                       *, unsettled_keys: Iterable[str],
                       cd2_blocked_keys: Iterable[str],
                       is_ignored: Callable[[str], bool]) -> Dict[str, str]:
    """合并本轮失败清单：排除未结算（挂载不可用）、仍在 CD2 上传、被忽略的 key。"""
    missing_set = set(total_missing)
    out: Dict[str, str] = {}
    for k in dict.fromkeys(list(total_missing) + list(total_corrupt)):
        if k in unsettled_keys or k in cd2_blocked_keys:
            continue
        if is_ignored(k):
            continue
        out[k] = FAIL_MISSING if k in missing_set else FAIL_CORRUPT
    return out


def next_retry_count(*, mode: str, is_new: bool, prev_count: int,
                     auto_retry_enabled: bool) -> int:
    """只有「重试轮 + 上一轮就在失败清单 + 开关开启」才 +1，其余保持原计数。"""
    if mode == "retry" and not is_new and auto_retry_enabled:
        return prev_count + 1
    return prev_count


def should_mark_exhausted(*, mode: str, auto_retry_enabled: bool,
                          new_count: int, limit: int,
                          prev_exhausted_at: Any) -> bool:
    """仅当开关开启、从「未达上限」跨到「达上限」时标记（不追溯既往）。"""
    return bool(
        mode == "retry" and auto_retry_enabled
        and new_count >= limit and not prev_exhausted_at
    )


def compute_backfill_done(*, pair_name: str, pair_files: Iterable[str],
                          done_keys: Iterable[str],
                          cd2_blocked_keys: Iterable[str]) -> Set[str]:
    """补传完成集合：已在 done 或被 CD2 hold 的不再计入。"""
    out: Set[str] = set()
    for rel_p in pair_files:
        k = f"{pair_name}:{rel_p}"
        if k in done_keys or k in cd2_blocked_keys:
            continue
        out.add(k)
    return out


def was_audited(k: str, *, audited_keys: Iterable[str],
                audited_pairs: Iterable[str], mode: str) -> bool:
    """该 key 本轮的对账结果是否权威（而不是「没看到」）。"""
    if k in audited_keys:
        return True
    if mode == "force":
        # force 预对账覆盖整棵树，attempted_keys 只含问题文件，按映射判定
        return str(k).partition(":")[0] in audited_pairs
    return False
