"""
宿主接入适配层：整理历史查询、下载器文件清单与删除任务。

所有宿主 SDK 调用集中在这里，并把异常转成结构化结果，供登记与清理流程判断：
查询失败不能被误判为「种子不存在」。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from . import torrent_cleanup as _logic

try:
    from app.sdk.logging import logger
except Exception:  # 无后端单测环境
    import logging as _logging
    logger = _logging.getLogger("rsync115sync.torrent_host")

_MAX_PAGES = 20
_PAGE_SIZE = 200


def _queries():
    """延迟导入宿主查询门面，便于无后端测试替换。"""
    import app.sdk.queries as queries
    return queries


def _downloader_helper():
    """延迟导入下载器帮助类，便于无后端测试替换。"""
    from app.sdk.services import DownloaderHelper
    return DownloaderHelper()


def find_hash_for_dest(abs_path: str) -> Optional[Dict[str, str]]:
    """
    按中转库文件绝对路径查整理历史，返回最新的成功记录的 hash 与下载器名。

    查询本身失败时抛出异常（由调用方决定不建记录且不写完成标记）。
    """
    path = _logic.norm_path(abs_path)
    if not path:
        return None
    queries = _queries()
    page = queries.QueryPageRequest(
        count=1,
        sort=queries.QuerySort(
            field=queries.QuerySortField.ID,
            direction=queries.QuerySortDirection.DESC),
    )
    result = queries.list_transfer_history(
        filters=queries.TransferHistoryFilter(dest=path, status=True),
        page=page,
    )
    items = list(getattr(result, "items", None) or [])
    if not items:
        return None
    item = items[0]
    torrent_hash = str(getattr(item, "download_hash", "") or "").strip().lower()
    if not torrent_hash:
        return None
    downloader = str(getattr(item, "downloader", "") or "").strip()
    return {"hash": torrent_hash, "downloader": downloader}


def list_transfers_by_hash(torrent_hash: str) -> List[Dict[str, str]]:
    """
    拉取某个种子 hash 的全部成功整理记录（src -> dest）。
    """
    key = str(torrent_hash or "").strip().lower()
    if not key:
        return []
    queries = _queries()
    records: List[Dict[str, str]] = []
    page_no = 1
    while page_no <= _MAX_PAGES:
        page = queries.QueryPageRequest(
            page=page_no,
            count=_PAGE_SIZE,
            sort=queries.QuerySort(
                field=queries.QuerySortField.ID,
                direction=queries.QuerySortDirection.ASC),
        )
        result = queries.list_transfer_history(
            filters=queries.TransferHistoryFilter(download_hash=key, status=True),
            page=page,
        )
        items = list(getattr(result, "items", None) or [])
        for item in items:
            src = str(getattr(item, "src", "") or "")
            dest = str(getattr(item, "dest", "") or "")
            if src and dest:
                records.append({"src": src, "dest": dest})
        if not items or not getattr(result, "has_next", False):
            break
        page_no += 1
    return records


def _torrent_name(torrent: Any) -> str:
    """读取种子名称，兼容 qBittorrent 字典与 Transmission 对象。"""
    if isinstance(torrent, dict):
        return str(torrent.get("name") or "")
    return str(getattr(torrent, "name", "") or "")


def _torrent_save_path(torrent: Any) -> str:
    """读取种子的保存目录，兼容两种下载器对象形态。"""
    if isinstance(torrent, dict):
        return str(torrent.get("save_path") or "")
    return str(getattr(torrent, "download_dir", "") or getattr(torrent, "save_path", "") or "")


def _file_name(entry: Any) -> str:
    """读取种子文件条目里的相对路径名。"""
    if isinstance(entry, dict):
        return str(entry.get("name") or "")
    return str(getattr(entry, "name", "") or "")


def _service_instance(downloader_name: str) -> Any:
    """按下载器配置名取运行实例，未配置或未启用时返回 None。"""
    service = _downloader_helper().get_service(name=downloader_name)
    return getattr(service, "instance", None) if service is not None else None


def _path_mapping_of(downloader_name: str) -> Any:
    """读取下载器配置的路径映射；读取失败只记日志并按无映射处理（不会误删）。"""
    try:
        conf = _downloader_helper().get_configs().get(downloader_name)
        return getattr(conf, "path_mapping", None) or []
    except Exception as exc:
        logger.warning(f"[Rsync115Sync] 读取下载器 {downloader_name} 路径映射失败: {exc}")
        return []


def resolve_video_entries(downloader_name: str, torrent_hash: str,
                          transfers: Sequence[Dict[str, str]],
                          video_exts: Sequence[str]) -> Dict[str, Any]:
    """
    从下载器读取种子文件清单并映射到中转库目标路径。

    返回 {"status": ok|absent|unresolved|error, "videos": [...],
    "torrent_name": str, "error": str}。
    """
    key = str(torrent_hash or "").strip().lower()
    if not key:
        return {"status": "error", "error": "种子 hash 为空", "videos": [], "torrent_name": ""}
    try:
        instance = _service_instance(downloader_name)
        if instance is None:
            return {"status": "error", "error": f"下载器 {downloader_name or '(未记录)'} 不存在或未启用",
                    "videos": [], "torrent_name": ""}
        torrents, error = instance.get_torrents(ids=[key])
        if error:
            return {"status": "error", "error": "读取下载器任务失败",
                    "videos": [], "torrent_name": ""}
        if not torrents:
            return {"status": "absent", "error": "", "videos": [], "torrent_name": ""}
        torrent = torrents[0]
        torrent_name = _torrent_name(torrent)
        save_path = _torrent_save_path(torrent)
        files = instance.get_files(key)
        if not files:
            return {"status": "unresolved", "error": "下载器未返回种子文件清单",
                    "videos": [], "torrent_name": torrent_name}
        file_names = [_file_name(f) for f in files if _file_name(f)]
        videos = _logic.build_video_entries(
            file_names, save_path, _path_mapping_of(downloader_name),
            transfers, video_exts)
        return {"status": "ok", "error": "", "videos": videos,
                "torrent_name": torrent_name}
    except Exception as exc:
        logger.warning(f"[Rsync115Sync] 解析种子 {key[:8]} 的视频清单失败: {exc}")
        return {"status": "error", "error": str(exc), "videos": [], "torrent_name": ""}


def delete_torrent(downloader_name: str, torrent_hash: str) -> Dict[str, Any]:
    """
    删除下载器任务并删除数据。

    返回 {"status": deleted|absent|error, "error": str}；查询或删除失败均为 error，
    只有确认任务不在下载器里才是 absent。
    """
    key = str(torrent_hash or "").strip().lower()
    if not key:
        return {"status": "error", "error": "种子 hash 为空"}
    try:
        instance = _service_instance(downloader_name)
        if instance is None:
            return {"status": "error",
                    "error": f"下载器 {downloader_name or '(未记录)'} 不存在或未启用"}
        torrents, error = instance.get_torrents(ids=[key])
        if error:
            return {"status": "error", "error": "读取下载器任务失败"}
        if not torrents:
            return {"status": "absent", "error": ""}
        ok = instance.delete_torrents(delete_file=True, ids=[key])
        if not ok:
            return {"status": "error", "error": "下载器未接受删除请求"}
        return {"status": "deleted", "error": ""}
    except Exception as exc:
        logger.warning(f"[Rsync115Sync] 删除种子 {key[:8]} 失败: {exc}")
        return {"status": "error", "error": str(exc)}
