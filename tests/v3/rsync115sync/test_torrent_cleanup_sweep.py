"""
待删种子判定与删除执行测试（无后端：最小宿主桩 + 假适配层）。
"""

import importlib
import importlib.util
import os
import sys
import threading
import types
from pathlib import Path

import pytest

# ---- 最小宿主桩（与 test_torrent_register.py 同一策略） ----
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
_PKG = "rsync115sync_torrent_sweep_test_pkg"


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


def _plugin(tmp_path, **pair_overrides):
    plugin = Rsync115Sync.__new__(Rsync115Sync)
    src = tmp_path / "src"
    strm = tmp_path / "strm"
    src.mkdir(parents=True, exist_ok=True)
    strm.mkdir(parents=True, exist_ok=True)
    pair = {
        "name": "电视剧", "src": str(src), "dest": str(tmp_path / "dest"),
        "strm_dir": str(strm), "all_ext": False,
        "cleanup_source": True, "delete_torrents": True,
    }
    pair.update(pair_overrides)
    plugin._sync_pairs = [pair]
    plugin._exclude_patterns = "@eaDir/\n#recycle/"
    plugin._media_extensions = "mkv,srt,ssa,ass"
    plugin._ignored_rules = []
    plugin._strm_watch = {}
    plugin._strm_suspects = {}
    plugin._pending_queue = {}
    plugin._backfill_queue = []
    plugin._failed_files = {}
    plugin._is_running = False
    plugin._lock = threading.Lock()
    plugin._cleanup_last_run = 0.0
    plugin._notify = True
    plugin._ledger = _store_mod.Store(str(tmp_path / "ledger.sqlite3"))
    plugin.save_data = lambda *a, **kw: None
    plugin.get_data = lambda *a, **kw: None
    plugin.post_message = lambda **kw: None
    plugin.notified = []
    plugin._notify_torrent_delete_failed = (
        lambda pair, name, prefix, error: plugin.notified.append((pair, name, prefix, error)))
    return plugin, src


def _patch_host(monkeypatch, *, delete=None, resolve=None, transfers=None):
    calls = {"delete": [], "resolve": 0, "transfers": 0}

    def fake_delete(downloader, h):
        calls["delete"].append((downloader, h))
        return delete if delete is not None else {"status": "deleted", "error": ""}

    def fake_resolve(downloader, h, trs, exts):
        calls["resolve"] += 1
        return resolve or {"status": "absent", "error": "", "torrent_name": "", "videos": []}

    def fake_transfers(h):
        calls["transfers"] += 1
        return list(transfers or [])

    monkeypatch.setattr(host, "delete_torrent", fake_delete)
    monkeypatch.setattr(host, "resolve_video_entries", fake_resolve)
    monkeypatch.setattr(host, "list_transfers_by_hash", fake_transfers)
    return calls


def _record(plugin, key, *, videos, resolved=True, pair="电视剧", hash_="abc",
            downloader="QB", name="Show", notified=False):
    plugin._ledger.upsert_torrent(
        key, pair=pair, torrent_hash=hash_, downloader=downloader,
        torrent_name=name, videos=videos, resolved=resolved,
        failed_notified=notified)


def _videos(*dests):
    return [{"src": f"/dl/{i}.mkv", "dest": d} for i, d in enumerate(dests)]


def test_single_video_deleted_and_event_written(tmp_path, monkeypatch):
    plugin, src = _plugin(tmp_path)
    missing_dest = str(src / "gone.mkv")
    _record(plugin, "电视剧:abc", videos=_videos(missing_dest))
    calls = _patch_host(monkeypatch)
    res = plugin._process_torrent_cleanup(plugin._sync_pairs)
    assert res == {"deleted": 1, "failed": 0}
    assert calls["delete"] == [("QB", "abc")]
    assert plugin._ledger.get_torrent("电视剧:abc") is None
    events = plugin._ledger.recent_events(10)
    assert [e["action"] for e in events] == ["torrent_deleted"]


def test_multi_video_waits_for_all(tmp_path, monkeypatch):
    plugin, src = _plugin(tmp_path)
    still_there = src / "e2.mkv"
    still_there.write_text("x")
    _record(plugin, "电视剧:abc", videos=_videos(str(src / "e1.mkv"), str(still_there)))
    calls = _patch_host(monkeypatch)
    res = plugin._process_torrent_cleanup(plugin._sync_pairs)
    assert res["deleted"] == 0
    assert calls["delete"] == []
    assert plugin._ledger.get_torrent("电视剧:abc") is not None


def test_unmapped_video_blocks_deletion(tmp_path, monkeypatch):
    plugin, src = _plugin(tmp_path)
    _record(plugin, "电视剧:abc", videos=_videos(str(src / "e1.mkv"), None))
    calls = _patch_host(monkeypatch)
    res = plugin._process_torrent_cleanup(plugin._sync_pairs)
    assert res["deleted"] == 0
    assert calls["delete"] == []
    assert plugin._ledger.get_torrent("电视剧:abc") is not None


def test_dest_outside_src_root_not_deleted(tmp_path, monkeypatch):
    plugin, _src = _plugin(tmp_path)
    _record(plugin, "电视剧:abc", videos=_videos(str(tmp_path / "elsewhere" / "a.mkv")))
    calls = _patch_host(monkeypatch)
    res = plugin._process_torrent_cleanup(plugin._sync_pairs)
    assert res["deleted"] == 0
    assert calls["delete"] == []
    assert plugin._ledger.get_torrent("电视剧:abc") is not None


def test_delete_failure_keeps_record_notifies_once_then_retries(tmp_path, monkeypatch):
    plugin, src = _plugin(tmp_path)
    _record(plugin, "电视剧:abc", videos=_videos(str(src / "gone.mkv")))
    _patch_host(monkeypatch, delete={"status": "error", "error": "下载器不可达"})
    res1 = plugin._process_torrent_cleanup(plugin._sync_pairs)
    assert res1["failed"] == 1
    rec = plugin._ledger.get_torrent("电视剧:abc")
    assert rec is not None and rec["attempts"] == 1
    assert rec["failed_notified"] is True
    assert len(plugin.notified) == 1
    events = plugin._ledger.recent_events(10)
    assert [e["action"] for e in events] == ["torrent_delete_failed"]

    # 第二次仍失败：不重复通知、不重复写动态
    plugin._process_torrent_cleanup(plugin._sync_pairs)
    rec = plugin._ledger.get_torrent("电视剧:abc")
    assert rec["attempts"] == 2
    assert len(plugin.notified) == 1
    assert len(plugin._ledger.recent_events(10)) == 1

    # 下载器恢复后删除成功并移除记录
    _patch_host(monkeypatch, delete={"status": "deleted", "error": ""})
    res3 = plugin._process_torrent_cleanup(plugin._sync_pairs)
    assert res3["deleted"] == 1
    assert plugin._ledger.get_torrent("电视剧:abc") is None


def test_absent_torrent_removed_without_success_event(tmp_path, monkeypatch):
    plugin, src = _plugin(tmp_path)
    _record(plugin, "电视剧:abc", videos=_videos(str(src / "gone.mkv")))
    _patch_host(monkeypatch, delete={"status": "absent", "error": ""})
    res = plugin._process_torrent_cleanup(plugin._sync_pairs)
    assert res == {"deleted": 0, "failed": 0}
    assert plugin._ledger.get_torrent("电视剧:abc") is None
    assert plugin._ledger.recent_events(10) == []


def test_switch_off_skips_processing(tmp_path, monkeypatch):
    plugin, src = _plugin(tmp_path, delete_torrents=False)
    _record(plugin, "电视剧:abc", videos=_videos(str(src / "gone.mkv")))
    calls = _patch_host(monkeypatch)
    res = plugin._process_torrent_cleanup(plugin._sync_pairs)
    assert res == {"deleted": 0, "failed": 0}
    assert calls["delete"] == []
    assert plugin._ledger.get_torrent("电视剧:abc") is not None


def test_unresolved_record_retries_and_deletes_when_resolved(tmp_path, monkeypatch):
    plugin, src = _plugin(tmp_path)
    _record(plugin, "电视剧:abc", videos=[], resolved=False)
    _patch_host(monkeypatch, resolve={"status": "error", "error": "下载器不可达",
                                      "torrent_name": "", "videos": []})
    res1 = plugin._process_torrent_cleanup(plugin._sync_pairs)
    assert res1["failed"] == 1
    rec = plugin._ledger.get_torrent("电视剧:abc")
    assert rec["resolved"] is False
    assert len(plugin.notified) == 1

    _patch_host(monkeypatch,
                resolve={"status": "ok", "error": "", "torrent_name": "Show",
                         "videos": _videos(str(src / "gone.mkv"))},
                delete={"status": "deleted", "error": ""})
    res2 = plugin._process_torrent_cleanup(plugin._sync_pairs)
    assert res2["deleted"] == 1
    assert plugin._ledger.get_torrent("电视剧:abc") is None


def test_late_dest_refresh_before_completion_check(tmp_path, monkeypatch):
    plugin, src = _plugin(tmp_path)
    _record(plugin, "电视剧:abc", videos=_videos(str(src / "gone.mkv"), None))
    _patch_host(
        monkeypatch,
        transfers=[{"src": "/dl/1.mkv", "dest": str(src / "gone2.mkv")}],
        delete={"status": "deleted", "error": ""})
    res = plugin._process_torrent_cleanup(plugin._sync_pairs)
    assert res["deleted"] == 1


def test_one_record_error_does_not_block_others(tmp_path, monkeypatch):
    plugin, src = _plugin(tmp_path)
    _record(plugin, "电视剧:aaa", videos=_videos(str(src / "gone1.mkv")), hash_="aaa")
    _record(plugin, "电视剧:bbb", videos=_videos(str(src / "gone2.mkv")), hash_="bbb")

    def flaky_delete(downloader, h):
        if h == "aaa":
            raise RuntimeError("boom")
        return {"status": "deleted", "error": ""}

    monkeypatch.setattr(host, "delete_torrent", flaky_delete)
    monkeypatch.setattr(host, "resolve_video_entries",
                        lambda *a, **kw: {"status": "absent", "error": "", "videos": [], "torrent_name": ""})
    monkeypatch.setattr(host, "list_transfers_by_hash", lambda h: [])
    res = plugin._process_torrent_cleanup(plugin._sync_pairs)
    assert res["deleted"] == 1
    assert res["failed"] == 1
    assert plugin._ledger.get_torrent("电视剧:aaa") is not None
    assert plugin._ledger.get_torrent("电视剧:bbb") is None


def test_sweep_retries_even_when_source_dir_is_empty(tmp_path, monkeypatch):
    """映射源目录已无文件（最后一轮清理后）时，删除失败记录仍会重试。"""
    plugin, src = _plugin(tmp_path)
    _record(plugin, "电视剧:abc", videos=_videos(str(src / "gone.mkv")))
    calls = _patch_host(monkeypatch, delete={"status": "deleted", "error": ""})
    res = plugin._cleanup_verified_sources(now_ts=1e9)
    assert res["deleted"] == 0  # 源文件已无
    assert calls["delete"] == [("QB", "abc")]
    assert plugin._ledger.get_torrent("电视剧:abc") is None


def test_missing_src_dir_does_not_delete_torrents(tmp_path, monkeypatch):
    """源目录不可用（未挂载/缺失）时不能把文件都不存在当成已清理。"""
    plugin, _src = _plugin(tmp_path, src=str(tmp_path / "unmounted"))
    _record(plugin, "电视剧:abc", videos=_videos(str(tmp_path / "unmounted" / "a.mkv")))
    calls = _patch_host(monkeypatch)
    res = plugin._process_torrent_cleanup(plugin._sync_pairs)
    assert res == {"deleted": 0, "failed": 0}
    assert calls["delete"] == []
    assert plugin._ledger.get_torrent("电视剧:abc") is not None


def test_renamed_dest_in_transfer_history_prevents_early_delete(tmp_path, monkeypatch):
    """整理库内改名/重新整理后，旧 dest 不存在但新 dest 仍在时不能删种子。"""
    plugin, src = _plugin(tmp_path)
    new_dest = src / "renamed.mkv"
    new_dest.write_text("x")
    _record(plugin, "电视剧:abc", videos=_videos(str(src / "old.mkv")))
    calls = _patch_host(
        monkeypatch,
        transfers=[{"src": "/dl/0.mkv", "dest": str(new_dest)}],
        delete={"status": "deleted", "error": ""})
    res = plugin._process_torrent_cleanup(plugin._sync_pairs)
    assert res["deleted"] == 0
    assert calls["delete"] == []
    rec = plugin._ledger.get_torrent("电视剧:abc")
    assert rec is not None
    assert rec["videos"][0]["dest"] == str(new_dest)
