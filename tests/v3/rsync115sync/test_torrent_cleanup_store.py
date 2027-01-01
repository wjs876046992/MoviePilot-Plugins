"""
待删种子记录（torrent_cleanup 表）存储契约测试。

**不依赖 MoviePilot 后端**：按文件路径加载 core/store.py。
"""

import importlib.util
import sqlite3
from pathlib import Path


def _load_store_module():
    for parent in Path(__file__).resolve().parents:
        cand = parent / "plugins.v3" / "rsync115sync" / "core" / "store.py"
        if cand.is_file():
            spec = importlib.util.spec_from_file_location("_rsync115sync_store_torrent_test", cand)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    raise RuntimeError("core/store.py not found")


_store_mod = _load_store_module()
Store = _store_mod.Store


def _store(tmp_path):
    return Store(tmp_path / "ledger.sqlite3")


def test_torrent_roundtrip_keeps_videos(tmp_path):
    store = _store(tmp_path)
    videos = [{"src": "/media/TV/a.mkv", "dest": "/media/emby/TV/a.mkv"}]
    assert store.upsert_torrent(
        "电影:abc", pair="电影", torrent_hash="ABC", downloader="QB",
        torrent_name="Movie", videos=videos, resolved=True)
    row = store.get_torrent("电影:abc")
    assert row is not None
    assert row["hash"] == "abc"
    assert row["downloader"] == "QB"
    assert row["torrent_name"] == "Movie"
    assert row["videos"] == videos
    assert row["resolved"] is True


def test_upsert_only_overwrites_passed_fields(tmp_path):
    store = _store(tmp_path)
    key = Store.torrent_key("电视", "HASH1")
    store.upsert_torrent(
        key, pair="电视", torrent_hash="HASH1", downloader="TR",
        torrent_name="Show", resolved=True,
        videos=[{"src": "a", "dest": "b"}])
    store.mark_torrent_failure(key, "下载器不可达", notified=True)
    row = store.get_torrent(key)
    assert row["downloader"] == "TR"
    assert row["torrent_name"] == "Show"
    assert row["videos"] == [{"src": "a", "dest": "b"}]
    assert row["resolved"] is True
    assert row["attempts"] == 1
    assert row["last_error"] == "下载器不可达"
    assert row["failed_notified"] is True


def test_existing_ledger_without_table_gets_it_on_open(tmp_path):
    path = tmp_path / "ledger.sqlite3"
    Store(path)
    with sqlite3.connect(path) as conn:
        conn.execute("DROP TABLE torrent_cleanup")
    store = Store(path)
    assert store.usable is True
    assert store.upsert_torrent(
        "电影:h", pair="电影", torrent_hash="h", resolved=False)
    with sqlite3.connect(path) as conn:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
    assert "torrent_cleanup" in tables
    assert store.get_torrent("电影:h") is not None


def test_list_and_delete_filter_by_pair(tmp_path):
    store = _store(tmp_path)
    store.upsert_torrent("电影:a", pair="电影", torrent_hash="a")
    store.upsert_torrent("电视:b", pair="电视", torrent_hash="b")
    assert len(store.list_torrents()) == 2
    assert [r["key"] for r in store.list_torrents(pair="电影")] == ["电影:a"]
    assert store.delete_torrent("电影:a")
    assert store.get_torrent("电影:a") is None
    assert [r["key"] for r in store.list_torrents()] == ["电视:b"]


def test_mark_resolved_writes_videos(tmp_path):
    store = _store(tmp_path)
    key = "电影:x"
    store.upsert_torrent(key, pair="电影", torrent_hash="x")
    assert store.mark_torrent_resolved(
        key, [{"src": "s", "dest": "d"}], downloader="QB", torrent_name="T")
    row = store.get_torrent(key)
    assert row["resolved"] is True
    assert row["videos"] == [{"src": "s", "dest": "d"}]
    assert row["downloader"] == "QB"


def test_write_failure_returns_false_without_raising(tmp_path):
    path = tmp_path / "ledger.sqlite3"
    store = Store(path)
    store.usable = False
    # 用目录路径让连接必然失败
    store.path = tmp_path
    assert store.upsert_torrent("电影:z", pair="电影", torrent_hash="z") is False
    assert store.mark_torrent_failure("电影:z", "boom") is False
    assert store.delete_torrent("电影:z") is False
    assert store.get_torrent("电影:z") is None
    assert store.list_torrents() == []
