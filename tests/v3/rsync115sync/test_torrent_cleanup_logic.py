"""
待删种子纯逻辑判定测试（无后端，按文件路径加载插件模块）。
"""

import importlib.util
from pathlib import Path

import pytest


def _plugin_dir():
    for parent in Path(__file__).resolve().parents:
        cand = parent / "plugins.v3" / "rsync115sync"
        if (cand / "strm" / "torrent_cleanup.py").is_file():
            return cand
    raise RuntimeError("plugin dir not found")


PLUGIN = _plugin_dir()


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, PLUGIN / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


tc = _load("_rsync_torrent_cleanup_logic", "strm/torrent_cleanup.py")
cleanup = _load("_rsync_cleanup_logic", "strm/cleanup.py")

VIDEO_EXTS = {"mkv", "mp4", "avi"}


def _record(videos, resolved=True):
    return {"resolved": resolved, "videos": videos}


def test_single_video_dest_gone_is_complete():
    rec = _record([{"src": "/media/TV/a.mkv", "dest": "/media/emby/TV/a.mkv"}])
    assert tc.is_seed_complete(rec, "/media/emby/TV", lambda p: False) is True


def test_multi_video_waits_for_all():
    rec = _record([
        {"src": "e1", "dest": "/media/emby/TV/e1.mkv"},
        {"src": "e2", "dest": "/media/emby/TV/e2.mkv"},
        {"src": "e3", "dest": "/media/emby/TV/e3.mkv"},
    ])
    existing = {"/media/emby/TV/e2.mkv", "/media/emby/TV/e3.mkv"}
    assert tc.is_seed_complete(rec, "/media/emby/TV", lambda p: p in existing) is False
    assert tc.is_seed_complete(rec, "/media/emby/TV", lambda p: False) is True


def test_unmapped_video_blocks_forever():
    rec = _record([
        {"src": "/media/TV/e1.mkv", "dest": "/media/emby/TV/e1.mkv"},
        {"src": "/media/TV/sample.mkv", "dest": None},
    ])
    assert tc.is_seed_complete(rec, "/media/emby/TV", lambda p: False) is False
    assert tc.unmapped_videos(rec) == ["/media/TV/sample.mkv"]


def test_unresolved_or_empty_videos_not_complete():
    assert tc.is_seed_complete(_record([], resolved=False), "/media/emby/TV", lambda p: False) is False
    assert tc.is_seed_complete(_record([], resolved=True), "/media/emby/TV", lambda p: False) is False
    assert tc.is_seed_complete(_record([{"src": "a", "dest": "/media/emby/TV/a.mkv"}], resolved=False),
                               "/media/emby/TV", lambda p: False) is False


def test_dest_outside_src_root_not_complete():
    rec = _record([{"src": "a", "dest": "/media/other/a.mkv"}])
    assert tc.is_seed_complete(rec, "/media/emby/TV", lambda p: False) is False
    assert tc.is_seed_complete(
        _record([{"src": "a", "dest": "/media/emby/TV2/a.mkv"}]),
        "/media/emby/TV", lambda p: False) is False


def test_path_mapping_reverse_and_match():
    transfers = [{"src": "/media/TV/Show/e1.mkv", "dest": "/media/emby/TV/Show/e1.mkv"}]
    # 下载器路径经 path_mapping 还原后与整理记录 src 一致
    mapping = [("/media/TV", "/downloads/TV")]
    entries = tc.build_video_entries(
        ["Show/e1.mkv", "Show/e1.srt", "Show/sample.mkv"],
        "/downloads/TV", mapping, transfers, VIDEO_EXTS)
    assert entries == [
        {"src": "/media/TV/Show/e1.mkv", "dest": "/media/emby/TV/Show/e1.mkv"},
        {"src": "/media/TV/Show/sample.mkv", "dest": None},
    ]
    assert tc.map_downloader_path(
        "/downloads/TV/Show/e1.mkv", [("/media/emby/TV", "/downloads/TV")]
    ) == "/media/emby/TV/Show/e1.mkv"


def test_no_mapping_matches_raw_and_normalizes_separators():
    transfers = [{"src": "/media/TV/Show/e1.mkv", "dest": "/media/emby/TV/Show/e1.mkv"}]
    entries = tc.build_video_entries(
        ["Show\\e1.mkv"], "/media/TV", [], transfers, VIDEO_EXTS)
    assert entries[0]["dest"] == "/media/emby/TV/Show/e1.mkv"


def test_refresh_video_dests_fills_late_transfer_records():
    videos = [
        {"src": "/media/TV/Show/e1.mkv", "dest": "/media/emby/TV/Show/e1.mkv"},
        {"src": "/media/TV/Show/e2.mkv", "dest": None},
    ]
    transfers = [
        {"src": "/media/TV/Show/e1.mkv", "dest": "/media/emby/TV/Show/e1.mkv"},
        {"src": "/media/TV/Show/e2.mkv", "dest": "/media/emby/TV/Show/e2.mkv"},
    ]
    refreshed = tc.refresh_video_dests(videos, transfers)
    assert refreshed[1]["dest"] == "/media/emby/TV/Show/e2.mkv"
    # 没有整理记录的视频保持 None
    assert tc.refresh_video_dests(videos, transfers[:1])[1]["dest"] is None


def test_pair_torrent_delete_enabled_states():
    assert cleanup.pair_torrent_delete_enabled({}) is False
    assert cleanup.pair_torrent_delete_enabled(
        {"cleanup_source": False, "strm_dir": "/strm", "delete_torrents": True}) is False
    assert cleanup.pair_torrent_delete_enabled(
        {"cleanup_source": True, "strm_dir": "", "delete_torrents": True}) is False
    assert cleanup.pair_torrent_delete_enabled(
        {"cleanup_source": True, "strm_dir": "/strm", "delete_torrents": False}) is False
    assert cleanup.pair_torrent_delete_enabled(
        {"cleanup_source": True, "strm_dir": "/strm", "delete_torrents": True}) is True
