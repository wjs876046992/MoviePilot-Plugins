"""
待删种子判定：把下载器文件清单映射到中转库目标路径并判定是否可删。

纯逻辑模块：不导入宿主模块、不读写文件系统，所有副作用（文件是否存在）
由调用方注入，便于在无后端环境单测。

判定规则：记录已解析且视频清单非空时，每个视频都必须有映射到该映射源目录
内的目标文件，并且这些目标文件都已不在源目录下，才算全部清理完成；样本或
从未整理进中转库的视频没有目标路径，按未完成处理（不会自动删除种子）。
"""
from __future__ import annotations

import posixpath
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple


def norm_path(path: Any) -> str:
    """统一分隔符并归一化路径；空值返回空串。"""
    text = str(path or "").strip()
    if not text:
        return ""
    text = text.replace("\\", "/")
    return posixpath.normpath(text)


def is_under_root(path: Any, root: Any) -> bool:
    """判断 path 是否位于 root 之下（含 root 本身）。"""
    p = norm_path(path)
    r = norm_path(root)
    if not p or not r:
        return False
    return p == r or p.startswith(r.rstrip("/") + "/")


def map_downloader_path(path: Any, path_mapping: Any) -> str:
    """
    把下载器侧路径反向还原为本地存储路径。

    `path_mapping` 与宿主下载器配置一致：每项是 (存储前缀, 下载器前缀)，
    按顺序取第一个匹配项替换前缀；没有映射时原样归一化返回。
    """
    normalized = norm_path(path)
    if not normalized or not path_mapping:
        return normalized
    for item in path_mapping:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            continue
        storage_prefix = norm_path(item[0])
        download_prefix = norm_path(item[1])
        if not storage_prefix or not download_prefix:
            continue
        if is_under_root(normalized, download_prefix):
            suffix = normalized[len(download_prefix):].lstrip("/")
            return norm_path(posixpath.join(storage_prefix, suffix))
    return normalized


def _is_video(path: str, ext_set: set) -> bool:
    ext = posixpath.splitext(str(path or ""))[1].lstrip(".").lower()
    return bool(ext) and ext in ext_set


def _transfer_map(transfer_records: Iterable[Any]) -> Dict[str, str]:
    """把整理记录转成 规范化 src -> 规范化 dest 映射。"""
    mapping: Dict[str, str] = {}
    for record in transfer_records or ():
        if isinstance(record, dict):
            src = record.get("src")
            dest = record.get("dest")
        else:
            src = getattr(record, "src", None)
            dest = getattr(record, "dest", None)
        src_key = norm_path(src)
        dest_key = norm_path(dest)
        if src_key and dest_key:
            mapping[src_key] = dest_key
    return mapping


def build_video_entries(file_names: Sequence[str], save_path: Any,
                        path_mapping: Any,
                        transfer_records: Iterable[Any],
                        video_exts: Iterable[str]) -> List[Dict[str, Optional[str]]]:
    """
    从下载器文件清单与整理记录构造视频条目。

    每条为 {"src": 本地存储路径, "dest": 中转库目标路径或 None}；
    非视频文件不进入清单。下载器路径先按 `path_mapping` 还原为本地存储路径，
    再与整理记录的 src 匹配；匹配不到时 dest 为 None。
    """
    ext_set = {str(e).strip().lower().lstrip(".") for e in (video_exts or ()) if str(e).strip()}
    src_to_dest = _transfer_map(transfer_records)
    base = norm_path(save_path)
    entries: List[Dict[str, Optional[str]]] = []
    for name in file_names or ():
        rel = str(name or "").replace("\\", "/").lstrip("/")
        if not rel:
            continue
        if not _is_video(rel, ext_set):
            continue
        raw_path = norm_path(posixpath.join(base, rel)) if base else norm_path(rel)
        local_path = map_downloader_path(raw_path, path_mapping)
        dest = src_to_dest.get(local_path) or src_to_dest.get(raw_path)
        entries.append({"src": local_path or raw_path, "dest": dest})
    return entries


def refresh_video_dests(videos: Iterable[Dict[str, Any]],
                        transfer_records: Iterable[Any]) -> List[Dict[str, Optional[str]]]:
    """
    用最新整理记录补全/刷新视频条目的目标路径，保留无法匹配的视频为 None。
    """
    src_to_dest = _transfer_map(transfer_records)
    refreshed: List[Dict[str, Optional[str]]] = []
    for video in videos or ():
        src = norm_path(video.get("src"))
        dest = src_to_dest.get(src) or norm_path(video.get("dest")) or None
        refreshed.append({"src": src, "dest": dest})
    return refreshed


def is_seed_complete(record: Dict[str, Any], src_root: Any,
                     exists: Callable[[str], bool]) -> bool:
    """
    判断待删种子的全部视频是否都已从中转目录清理。

    - 记录未解析或没有视频条目：不判定完成；
    - 任一视频缺少目标路径，或目标路径不在该映射源目录下：不判定完成；
    - 任一目标文件仍存在：不判定完成；
    - 全部目标文件都不存在：完成。
    """
    if not record or not record.get("resolved"):
        return False
    videos = record.get("videos") or []
    if not videos:
        return False
    root = norm_path(src_root)
    if not root:
        return False
    for video in videos:
        dest = norm_path(video.get("dest") if isinstance(video, dict) else None)
        if not dest or not is_under_root(dest, root):
            return False
        if exists(dest):
            return False
    return True


def unmapped_videos(record: Dict[str, Any]) -> List[str]:
    """返回记录中尚未映射到中转库目标路径的视频源路径（用于日志说明）。"""
    out: List[str] = []
    for video in (record.get("videos") or []) if record else ():
        if isinstance(video, dict) and not video.get("dest"):
            out.append(str(video.get("src") or ""))
    return out
