import math
import posixpath
from typing import Any, Callable, Dict, Iterable, List, Optional


# 待清理列表里展示的等待/跳过原因文案。键与 state 的后缀、plan_cleanup 的
# skipped 原因共用同一套词，避免界面与判定各说各话。
_PENDING_REASON_TEXT = {
    "quiet": "静默期未满",
    "sweep": "等待下轮清理扫描",
    "missing_strm": "同目录有视频缺少 .strm",
    "ignored_video": "同目录视频命中忽略规则",
    "blocked_key": "同目录文件仍在冷却/待同步/观察清单中",
    "unsafe_path": "同目录存在不安全路径或符号链接",
    "no_videos": "目录内没有视频",
    "no_files": "目录内没有文件",
    "sync_running": "同步任务运行中",
    "retry_handoff": "删旧重传删除窗口进行中",
    "lock_busy": "清理执行锁被占用",
    "cleanup_throttled": "清理扫描节流中，等待下轮清理扫描",
    "path_overlap": "源目录与 dest/strm_dir 路径重叠",
    "pair_overlap": "源目录与其它映射的源目录重叠",
}


def pair_cleanup_enabled(pair: Dict[str, Any]) -> bool:
    """
    该映射是否启用「确认成功后删除源文件」。

    Enabled only when the per-pair switch is on and a strm directory is configured.
    """
    if not pair or not bool(pair.get("cleanup_source", False)):
        return False
    return bool((pair.get("strm_dir") or "").strip())


def _is_video(rel_path: str, ext_set: set) -> bool:
    """按已归一化的扩展名集合判断相对路径是否为视频。"""
    ext = posixpath.splitext(str(rel_path or ""))[1].lstrip(".").lower()
    return bool(ext) and ext in ext_set


def _build_subtree_maps(directories: Dict[str, List[str]],
                        ext_set: set) -> tuple:
    """一次遍历构建每个目录的子树视频与全部文件列表，避免嵌套目录重复扫描。"""
    direct_videos = {
        d: [f for f in files if _is_video(f, ext_set)]
        for d, files in directories.items()
    }
    subtree_videos = {d: list(v) for d, v in direct_videos.items()}
    subtree_files = {d: list(files) for d, files in directories.items()}
    for d, files in directories.items():
        if not d:
            continue
        videos = direct_videos.get(d, [])
        cur = d
        while True:
            parent = posixpath.dirname(cur)
            if parent in subtree_videos:
                subtree_videos[parent].extend(videos)
            if parent in subtree_files:
                subtree_files[parent].extend(files)
            if not parent:
                break
            cur = parent
    return subtree_videos, subtree_files


def plan_cleanup(
    directories: Dict[str, List[str]],
    *,
    video_exts: Iterable[str],
    strm_exists: Callable[[str], bool],
    key_blocked: Callable[[str], bool],
    is_ignored: Callable[[str], bool],
    stable_ts: Optional[Callable[[str], float]] = None,
    now_ts: float = 0.0,
    quiet_secs: float = 0.0,
    unsafe_paths: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    """
    计算本次可清理的目录与文件。

    目录粒度规则：
      · 目录内存在直接视频时，只检查直接视频与直接文件；
      · 目录内没有直接视频时，检查整棵子树的视频，但只删除该目录自己的直接
        非视频文件（例如剧集根目录的 poster.jpg / tvshow.nfo）；
      · 没有任何视频的目录永不清理。

    任一检查失败则整目录跳过：缺 strm、视频被忽略、任一文件 key 被队列/失败/
    疑似状态占用、文件稳定性时间戳晚于静默期、路径不安全。

    :param directories: `{相对目录: [相对文件路径, ...]}`；根目录用空串。
    :return: `{"plans": [{"dir": ..., "files": [...]}], "skipped": {dir: reason}}`
    """
    ext_set = {e.strip().lower() for e in (video_exts or ()) if str(e).strip()}
    unsafe = set(unsafe_paths or ())
    subtree_videos, subtree_files = _build_subtree_maps(directories, ext_set)
    plans: List[Dict[str, Any]] = []
    skipped: Dict[str, str] = {}

    for dir_key in sorted(directories):
        direct_files = list(directories.get(dir_key) or [])
        direct_videos = [f for f in direct_files if _is_video(f, ext_set)]
        if direct_videos:
            scope_videos = direct_videos
            check_files = direct_files
        else:
            scope_videos = subtree_videos.get(dir_key, [])
            if not scope_videos:
                skipped[dir_key] = "no_videos"
                continue
            check_files = sorted(set(subtree_files.get(dir_key, [])))
        scope_files = direct_files
        if not scope_files:
            skipped[dir_key] = "no_files"
            continue

        reason = ""
        for f in check_files:
            if f in unsafe:
                reason = "unsafe_path"
                break
        if not reason:
            for v in scope_videos:
                if is_ignored(v):
                    reason = "ignored_video"
                    break
                if not strm_exists(v):
                    reason = "missing_strm"
                    break
        if not reason:
            for f in check_files:
                if key_blocked(f):
                    reason = "blocked_key"
                    break
        if not reason and stable_ts is not None and quiet_secs > 0:
            cutoff = now_ts - quiet_secs
            for f in check_files:
                try:
                    ts = float(stable_ts(f))
                except Exception:
                    ts = now_ts
                if ts > cutoff:
                    reason = "unstable"
                    break
        if reason:
            skipped[dir_key] = reason
            continue

        plans.append({"dir": dir_key, "files": sorted(scope_files)})

    return {"plans": plans, "skipped": skipped}


def _quiet_remaining(check_files: Iterable[str],
                     stable_ts: Optional[Callable[[str], float]],
                     now_ts: float, quiet_secs: float) -> int:
    """目录内所有检查文件都稳定下来还需要的秒数（向上取整）。"""
    if stable_ts is None or quiet_secs <= 0:
        return 0
    latest: Optional[float] = None
    for f in check_files:
        try:
            ts = float(stable_ts(f))
        except Exception:
            ts = now_ts
        if latest is None or ts > latest:
            latest = ts
    if latest is None:
        return 0
    return max(0, int(math.ceil(latest + quiet_secs - now_ts)))


def pending_cleanup_items(
    directories: Dict[str, List[str]],
    *,
    video_exts: Iterable[str],
    strm_exists: Callable[[str], bool],
    key_blocked: Callable[[str], bool],
    is_ignored: Callable[[str], bool],
    stable_ts: Optional[Callable[[str], float]] = None,
    now_ts: float = 0.0,
    quiet_secs: float = 0.0,
    unsafe_paths: Optional[Iterable[str]] = None,
    outer_block: str = "",
) -> List[Dict[str, Any]]:
    """
    把清理判定结果展开为「待清理」视频条目（只读、纯逻辑）。

    Expand cleanup judgment into per-video pending items for the dashboard tab.

    - 只列出视频文件，且其期望 `.strm` 已存在（即已确认上传成功）；
    - 目录级判定（不可清理原因 / 静默期 / 可清理）适用于该目录的直接视频，
      同目录的其它确认视频继承同一原因，不会出现「列表说可清理、扫描却不删」；
    - `outer_block` 是外层清理闸门（同步中、节流、锁、路径重叠等），命中时
      该映射的全部确认视频都显示 `blocked:<outer_block>`；
    - 不产生任何持久化状态，调用方每次实时调用即可。
    """
    ext_set = {e.strip().lower() for e in (video_exts or ()) if str(e).strip()}
    unsafe = set(unsafe_paths or ())
    plan = plan_cleanup(
        directories,
        video_exts=video_exts,
        strm_exists=strm_exists,
        key_blocked=key_blocked,
        is_ignored=is_ignored,
        stable_ts=stable_ts,
        now_ts=now_ts,
        quiet_secs=quiet_secs,
        unsafe_paths=unsafe,
    )
    planned_dirs = {entry.get("dir") for entry in (plan.get("plans") or [])}
    skipped = plan.get("skipped") or {}

    items: List[Dict[str, Any]] = []
    for dir_key in sorted(directories):
        direct_files = list(directories.get(dir_key) or [])
        direct_videos = [f for f in direct_files if _is_video(f, ext_set)]
        if not direct_videos:
            continue
        try:
            confirmed = [v for v in direct_videos if strm_exists(v)]
        except Exception:
            confirmed = []
        if not confirmed:
            continue

        if outer_block:
            state = f"blocked:{outer_block}"
            reason = _PENDING_REASON_TEXT.get(outer_block, outer_block)
            wait_seconds = 0
        elif dir_key in skipped:
            code = skipped[dir_key]
            if code == "unstable":
                state = "waiting_quiet"
                reason = _PENDING_REASON_TEXT["quiet"]
                wait_seconds = _quiet_remaining(
                    direct_files, stable_ts, now_ts, quiet_secs)
            else:
                state = f"blocked:{code}"
                reason = _PENDING_REASON_TEXT.get(code, code)
                wait_seconds = 0
        elif dir_key in planned_dirs:
            state = "waiting_sweep"
            reason = _PENDING_REASON_TEXT["sweep"]
            wait_seconds = 0
        else:
            continue

        for rel in confirmed:
            items.append({
                "rel_path": rel,
                "dir": dir_key,
                "confirmed": True,
                "state": state,
                "wait_seconds": wait_seconds,
                "reason": reason,
            })
    return items
