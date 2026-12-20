import posixpath
from typing import Any, Callable, Dict, Iterable, List, Optional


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
