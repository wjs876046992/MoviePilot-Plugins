"""
待删种子登记与存量补登记测试（无后端：最小宿主桩 + 假适配层）。

**不依赖 MoviePilot 后端**：先探测真实后端，缺失时安装最小桩，
再用临时台账与假的整理历史/下载器响应验证登记行为。
"""

import importlib
import importlib.util
import os
import sys
import types
from pathlib import Path

import pytest

# ---- 最小宿主桩（与 test_sidecar_ingest.py 同一策略） ----
try:
    import importlib as _il
    _real_event = _il.import_module("app.core.event")
    _HAVE_REAL_EVENT = hasattr(_real_event, "Event") and _real_event.Event is not object
except Exception:
    _HAVE_REAL_EVENT = False

if not _HAVE_REAL_EVENT:
    for mod in [
        "app", "app.core", "app.core.event", "app.plugins", "app.sdk",
        "app.sdk.events", "app.sdk.logging", "app.sdk.plugin", "app.sdk.scheduler",
        "app.schemas", "app.schemas.types", "app.schemas.mediaserver",
        "app.sdk.plugins", "apscheduler", "apscheduler.triggers",
        "apscheduler.triggers.cron",
    ]:
        if mod not in sys.modules:
            sys.modules[mod] = types.ModuleType(mod)
    sys.modules["app.plugins"]._PluginBase = object
    sys.modules["app.core.event"].Event = object
    _event_type = types.SimpleNamespace(
        CommandExcute=1, PluginReload=2, MessageAction=3, PluginAction=4,
        TransferComplete=5, SubtitleTransferComplete=6, AudioTransferComplete=7,
        WebhookMessage=8, PluginActionCallback=9)
    sys.modules["app.core.event"].EventType = _event_type
    sys.modules["app.core.event"].eventmanager = types.SimpleNamespace(
        send_event=lambda *a, **kw: None,
        register=lambda *a, **kw: (lambda fn: fn))
    sys.modules["app.sdk.events"].Event = object
    sys.modules["app.sdk.events"].eventmanager = sys.modules["app.core.event"].eventmanager
    sys.modules["app.schemas.types"].EventType = _event_type
    sys.modules["app.schemas.types"].MessageType = types.SimpleNamespace(
        Plugin="plugin", Other="other", SiteMessage="site")
    sys.modules["app.sdk.plugin"]._PluginBase = object
    sys.modules["app.sdk.plugin"].PluginManager = None
    sys.modules["app.sdk.scheduler"].update_plugin_job = None
    sys.modules["app.sdk.scheduler"].add_plugin_once_job = None
    sys.modules["app.sdk.logging"].logger = types.SimpleNamespace(
        info=lambda *a, **kw: None, debug=lambda *a, **kw: None,
        warning=lambda *a, **kw: None, error=lambda *a, **kw: None)
    sys.modules["apscheduler.triggers.cron"].CronTrigger = object


def _plugin_dir() -> Path:
    for parent in Path(__file__).resolve().parents:
        p = parent / "plugins.v3" / "rsync115sync"
        if (p / "__init__.py").is_file():
            return p
    raise RuntimeError("plugin dir not found")


_PLUGIN_DIR = _plugin_dir()
_PKG = "rsync115sync_register_test_pkg"


def _load_plugin():
    if _HAVE_REAL_EVENT:
        return importlib.import_module("app.plugins.rsync115sync")
    if _PKG in sys.modules:
        return sys.modules[_PKG]
    pkg = types.ModuleType(_PKG)
    pkg.__path__ = [str(_PLUGIN_DIR)]
    pkg.__file__ = str(_PLUGIN_DIR / "__init__.py")
    sys.modules[_PKG] = pkg
    spec = importlib.util.spec_from_file_location(
        _PKG, pkg.__file__, submodule_search_locations=[str(_PLUGIN_DIR)])
    mod = importlib.util.module_from_spec(spec)
    mod.__package__ = _PKG
    sys.modules[_PKG] = mod
    spec.loader.exec_module(mod)
    # 组合根模块级辅助函数按 app.plugins.rsync115sync 名称查找；
    # 只在无真实后端时注册别名，避免覆盖同一进程里的真实插件模块。
    if "app.plugins.rsync115sync" not in sys.modules:
        sys.modules["app.plugins.rsync115sync"] = mod
    if hasattr(sys.modules.get("app.plugins"), "__dict__") and not hasattr(sys.modules["app.plugins"], "rsync115sync"):
        sys.modules["app.plugins"].rsync115sync = mod
    return mod


_mod = _load_plugin()
Rsync115Sync = _mod.Rsync115Sync
if _HAVE_REAL_EVENT:
    _store_mod = importlib.import_module("app.plugins.rsync115sync.core.store")
    host = importlib.import_module("app.plugins.rsync115sync.strm.torrent_host")
else:
    _store_mod = importlib.import_module(f"{_PKG}.core.store")
    host = importlib.import_module(f"{_PKG}.strm.torrent_host")


def _pair(src, **kw):
    pair = {
        "name": "电视剧", "src": str(src), "dest": "/dest/TV",
        "strm_dir": "/strm/TV", "all_ext": False,
        "cleanup_source": True, "delete_torrents": True,
    }
    pair.update(kw)
    return pair


def _plugin(tmp_path, pairs):
    plugin = Rsync115Sync.__new__(Rsync115Sync)
    plugin.plugin_version = "test"
    plugin._enabled = True
    plugin._listen_transfer = True
    plugin._sync_pairs = pairs
    plugin._media_extensions = Rsync115Sync.DEFAULT_MEDIA_EXTENSIONS
    plugin._delay_hours = 2.0
    plugin._pending_queue = {}
    plugin._ignored_rules = []
    plugin._source_cursor = {}
    plugin._ledger = _store_mod.Store(str(tmp_path / "ledger.sqlite3"))
    plugin.save_data = lambda *a, **kw: None
    return plugin


def _write(root, rel, text="x"):
    path = os.path.join(str(root), rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def _patch_host(monkeypatch, *, found=None, transfers=None, resolve=None):
    calls = {"find": 0, "resolve": 0, "transfers": 0}

    def fake_find(path):
        calls["find"] += 1
        if isinstance(found, Exception):
            raise found
        return found

    def fake_transfers(h):
        calls["transfers"] += 1
        if isinstance(transfers, Exception):
            raise transfers
        return list(transfers or [])

    def fake_resolve(downloader, h, trs, exts):
        calls["resolve"] += 1
        return resolve

    monkeypatch.setattr(host, "find_hash_for_dest", fake_find)
    monkeypatch.setattr(host, "list_transfers_by_hash", fake_transfers)
    monkeypatch.setattr(host, "resolve_video_entries", fake_resolve)
    return calls


def test_register_creates_resolved_record(tmp_path, monkeypatch):
    src = tmp_path / "src"
    path = _write(src, "Show/e1.mkv")
    plugin = _plugin(tmp_path, [_pair(src)])
    _patch_host(
        monkeypatch, found={"hash": "ABC", "downloader": "QB"},
        transfers=[{"src": "/media/TV/Show/e1.mkv", "dest": "/media/emby/TV/Show/e1.mkv"}],
        resolve={"status": "ok", "error": "", "torrent_name": "Show",
                 "videos": [{"src": "/media/TV/Show/e1.mkv",
                             "dest": "/media/emby/TV/Show/e1.mkv"}]})
    assert plugin._register_torrent_for_file(plugin._sync_pairs[0], path) is True
    rec = plugin._ledger.get_torrent("电视剧:abc")
    assert rec is not None
    assert rec["resolved"] is True
    assert rec["downloader"] == "QB"
    assert rec["torrent_name"] == "Show"
    assert rec["videos"][0]["dest"] == "/media/emby/TV/Show/e1.mkv"


def test_register_existing_record_merges_late_dest(tmp_path, monkeypatch):
    src = tmp_path / "src"
    path = _write(src, "Show/e2.mkv")
    plugin = _plugin(tmp_path, [_pair(src)])
    key = "电视剧:abc"
    plugin._ledger.upsert_torrent(
        key, pair="电视剧", torrent_hash="abc", downloader="QB",
        videos=[{"src": "/media/TV/Show/e1.mkv", "dest": "/media/emby/TV/Show/e1.mkv"},
                {"src": "/media/TV/Show/e2.mkv", "dest": None}],
        resolved=True)
    calls = _patch_host(
        monkeypatch, found={"hash": "abc", "downloader": "QB"},
        transfers=[{"src": "/media/TV/Show/e2.mkv", "dest": "/media/emby/TV/Show/e2.mkv"}],
        resolve={"status": "ok", "error": "", "torrent_name": "Show", "videos": []})
    assert plugin._register_torrent_for_file(plugin._sync_pairs[0], path) is True
    rec = plugin._ledger.get_torrent(key)
    assert rec["videos"][1]["dest"] == "/media/emby/TV/Show/e2.mkv"
    assert calls["resolve"] == 0


def test_register_skips_when_switch_off_or_no_hash(tmp_path, monkeypatch):
    src = tmp_path / "src"
    path = _write(src, "Show/e1.mkv")
    plugin = _plugin(tmp_path, [_pair(src, delete_torrents=False)])
    _patch_host(monkeypatch, found={"hash": "abc", "downloader": "QB"}, resolve=None)
    assert plugin._register_torrent_for_file(plugin._sync_pairs[0], path) is False
    assert plugin._ledger.list_torrents() == []

    plugin2 = _plugin(tmp_path, [_pair(src)])
    _patch_host(monkeypatch, found=None, resolve=None)
    assert plugin2._register_torrent_for_file(plugin2._sync_pairs[0], path) is False
    assert plugin2._ledger.list_torrents() == []


def test_register_absent_torrent_creates_no_record(tmp_path, monkeypatch):
    src = tmp_path / "src"
    path = _write(src, "Show/e1.mkv")
    plugin = _plugin(tmp_path, [_pair(src)])
    _patch_host(monkeypatch, found={"hash": "abc", "downloader": "QB"},
                resolve={"status": "absent", "error": "", "torrent_name": "", "videos": []})
    assert plugin._register_torrent_for_file(plugin._sync_pairs[0], path) is False
    assert plugin._ledger.list_torrents() == []


def test_register_unresolved_creates_pending_record(tmp_path, monkeypatch):
    src = tmp_path / "src"
    path = _write(src, "Show/e1.mkv")
    plugin = _plugin(tmp_path, [_pair(src)])
    _patch_host(monkeypatch, found={"hash": "abc", "downloader": "QB"},
                resolve={"status": "error", "error": "下载器不可达",
                         "torrent_name": "", "videos": []})
    assert plugin._register_torrent_for_file(plugin._sync_pairs[0], path) is True
    rec = plugin._ledger.get_torrent("电视剧:abc")
    assert rec["resolved"] is False
    assert rec["last_error"] == "下载器不可达"


def test_ingest_hook_registers_new_file(tmp_path, monkeypatch):
    src = tmp_path / "src"
    path = _write(src, "Show/e1.mkv")
    plugin = _plugin(tmp_path, [_pair(src)])
    _patch_host(
        monkeypatch, found={"hash": "abc", "downloader": "QB"},
        transfers=[{"src": "/media/TV/Show/e1.mkv", "dest": "/media/emby/TV/Show/e1.mkv"}],
        resolve={"status": "ok", "error": "", "torrent_name": "Show",
                 "videos": [{"src": "/media/TV/Show/e1.mkv",
                             "dest": "/media/emby/TV/Show/e1.mkv"}]})
    counts = plugin._enqueue_ingest_paths([path], "Webhook", "测试")
    assert counts["added"] == 1
    assert plugin._ledger.get_torrent("电视剧:abc") is not None


def test_backfill_registers_stock_files_once(tmp_path, monkeypatch):
    src = tmp_path / "src"
    _write(src, "Show/e1.mkv")
    _write(src, "Show/e1.srt")
    plugin = _plugin(tmp_path, [_pair(src)])
    calls = _patch_host(
        monkeypatch, found={"hash": "abc", "downloader": "QB"},
        transfers=[],
        resolve={"status": "ok", "error": "", "torrent_name": "Show",
                 "videos": [{"src": "/media/TV/Show/e1.mkv",
                             "dest": "/media/emby/TV/Show/e1.mkv"}]})
    plugin._backfill_torrents_for_pairs(plugin._sync_pairs)
    assert plugin._ledger.get_torrent("电视剧:abc") is not None
    assert plugin._ledger.get_meta("torrent_backfill:电视剧") == "1"
    assert calls["find"] == 1  # 字幕不查询

    plugin._backfill_torrents_for_pairs(plugin._sync_pairs)
    assert calls["find"] == 1  # 已写标记，不再补登记


def test_backfill_marker_not_set_on_query_failure(tmp_path, monkeypatch):
    src = tmp_path / "src"
    _write(src, "Show/e1.mkv")
    plugin = _plugin(tmp_path, [_pair(src)])
    _patch_host(monkeypatch, found=RuntimeError("db down"), resolve=None)
    plugin._backfill_torrents_for_pairs(plugin._sync_pairs)
    assert plugin._ledger.list_torrents() == []
    assert plugin._ledger.get_meta("torrent_backfill:电视剧") in (None, "")
    # 查询恢复后下一轮能补上并写标记
    _patch_host(monkeypatch, found={"hash": "abc", "downloader": "QB"},
                transfers=[],
                resolve={"status": "ok", "error": "", "torrent_name": "Show",
                         "videos": [{"src": "/media/TV/Show/e1.mkv",
                                     "dest": "/media/emby/TV/Show/e1.mkv"}]})
    plugin._backfill_torrents_for_pairs(plugin._sync_pairs)
    assert plugin._ledger.get_torrent("电视剧:abc") is not None
    assert plugin._ledger.get_meta("torrent_backfill:电视剧") == "1"


def test_clear_stale_backfill_marker_when_switch_disabled(tmp_path):
    src = tmp_path / "src"
    plugin = _plugin(tmp_path, [_pair(src, delete_torrents=False)])
    plugin._ledger.set_meta("torrent_backfill:电视剧", "1")
    plugin._clear_stale_torrent_backfill_markers()
    assert plugin._ledger.get_meta("torrent_backfill:电视剧") == ""
