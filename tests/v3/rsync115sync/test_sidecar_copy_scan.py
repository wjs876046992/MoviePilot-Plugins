"""
源端扫描接入刮削伴生文件复制的集成测试。

Integration tests for piggybacking sidecar copy on `_scan_source_cursor`.

自带完整桩宿主并以包形式加载插件 `__init__.py`，可在无后端环境用
`pytest --noconftest` 单独运行；真实后端可用时直接走生产命名空间。
"""

import importlib
import importlib.util
import os
import sys
import time
import types
from pathlib import Path

import pytest


def _plugin_dir() -> Path:
    for parent in Path(__file__).resolve().parents:
        p = parent / "plugins.v3" / "rsync115sync" / "__init__.py"
        if p.is_file():
            return p.parent
    raise RuntimeError("rsync115sync plugin dir not found")


_PLUGIN_DIR = _plugin_dir()


def _load_plugin_module():
    try:
        real_event = importlib.import_module("app.core.event")
        if hasattr(real_event, "Event") and real_event.Event is not object:
            return importlib.import_module("app.plugins.rsync115sync")
    except Exception:
        pass

    names = [
        "app", "app.core", "app.core.event", "app.plugins", "app.sdk",
        "app.sdk.events", "app.sdk.logging", "app.sdk.plugin", "app.sdk.plugins",
        "app.sdk.config", "app.sdk.services", "app.sdk.network", "app.sdk.media",
        "app.sdk.utilities", "app.sdk.scheduler", "app.schemas", "app.schemas.types",
        "app.schemas.mediaserver", "apscheduler", "apscheduler.triggers",
        "apscheduler.triggers.cron",
    ]
    for name in names:
        if name not in sys.modules:
            sys.modules[name] = types.ModuleType(name)
    for pkg in ("app", "app.core", "app.plugins", "app.sdk", "app.schemas",
                "apscheduler", "apscheduler.triggers", "app.sdk.plugins"):
        sys.modules[pkg].__path__ = []
    sys.modules["app.sdk.plugin"]._PluginBase = object
    sys.modules["app.plugins"]._PluginBase = object
    event_type = types.SimpleNamespace(
        CommandExcute=1, PluginReload=2, MessageAction=3, PluginAction=4,
        TransferComplete=5, SubtitleTransferComplete=6, AudioTransferComplete=7,
        WebhookMessage=8)
    event_manager = types.SimpleNamespace(
        send_event=lambda *a, **kw: None,
        register=lambda *a, **kw: (lambda fn: fn))
    sys.modules["app.core.event"].Event = object
    sys.modules["app.core.event"].EventType = event_type
    sys.modules["app.core.event"].eventmanager = event_manager
    sys.modules["app.sdk.events"].Event = object
    sys.modules["app.sdk.events"].eventmanager = event_manager
    sys.modules["app.schemas.types"].EventType = event_type
    sys.modules["app.schemas.types"].MessageType = types.SimpleNamespace(Text=1)
    sys.modules["app.sdk.logging"].logger = types.SimpleNamespace(
        info=lambda *a, **kw: None, debug=lambda *a, **kw: None,
        warning=lambda *a, **kw: None, error=lambda *a, **kw: None)
    sys.modules["apscheduler.triggers.cron"].CronTrigger = object

    pkg_name = "rsync115sync_sidecar_scan_test_pkg"
    pkg = types.ModuleType(pkg_name)
    pkg.__path__ = [str(_PLUGIN_DIR)]
    sys.modules[pkg_name] = pkg
    spec = importlib.util.spec_from_file_location(
        pkg_name, str(_PLUGIN_DIR / "__init__.py"),
        submodule_search_locations=[str(_PLUGIN_DIR)])
    module = importlib.util.module_from_spec(spec)
    module.__package__ = pkg_name
    sys.modules[pkg_name] = module
    spec.loader.exec_module(module)
    return module


module = _load_plugin_module()
Rsync115Sync = module.Rsync115Sync


def _write(root, rel, data=b"x"):
    full = os.path.join(root, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as fh:
        fh.write(data)
    return full


def _make_plugin(tmp_path, *, pairs=None, copy_sidecars=True,
                 strm_dir=None, exts="jpg,png,nfo,srt,ass,ssa",
                 ignored=None, cursor=None):
    src = str(tmp_path / "src")
    strm = str(tmp_path / "strm") if strm_dir is None else strm_dir
    os.makedirs(src, exist_ok=True)
    if strm:
        os.makedirs(strm, exist_ok=True)
    plugin = Rsync115Sync.__new__(Rsync115Sync)
    if pairs is None:
        pairs = [{
            "name": "9KG", "src": src, "dest": str(tmp_path / "dest"),
            "strm_dir": strm, "pan_dir": "", "all_ext": False,
            "cleanup_source": False, "copy_sidecars": copy_sidecars,
        }]
    plugin._sync_pairs = pairs
    plugin._exclude_patterns = "@eaDir/\n#recycle/\n@__thumb/"
    plugin._media_extensions = "mkv,srt"
    plugin._ignored_rules = list(ignored or [])
    plugin._pending_queue = {}
    plugin._backfill_queue = []
    plugin._failed_files = {}
    plugin._strm_suspects = {}
    plugin._strm_watch = {}
    plugin._source_cursor = {}
    plugin._source_scan_last = 0.0
    plugin._sidecar_copy_cursor = dict(cursor or {})
    plugin._sidecar_copy_extensions = exts
    plugin._sidecar_skip_warned = {}
    plugin._delay_hours = 4.0
    plugin._last_status = {}
    saved = {}
    plugin.save_data = lambda k, v, *a, **kw: saved.__setitem__(k, v)
    plugin.get_data = lambda k, *a, **kw: saved.get(k)
    plugin._saved = saved
    plugin._enqueued = []

    def _fake_enqueue(candidates, **kw):
        plugin._enqueued.extend(candidates)
        return {"added": 0}

    plugin._enqueue_ingest_paths = _fake_enqueue
    return plugin, src, strm


def _patch_stamps(monkeypatch, stamps):
    def fake_stamp(path):
        return float(stamps.get(path, 0.0))

    monkeypatch.setattr(module, "_ingest_stamp", fake_stamp)


def test_first_scan_copies_sidecars_after_today_and_skips_older(tmp_path, monkeypatch):
    plugin, src, strm = _make_plugin(tmp_path)
    p_poster = _write(src, "森泽佳奈/MIAB-201/poster.jpg", b"poster")
    p_nfo = _write(src, "森泽佳奈/MIAB-201/MIAB-201.nfo", b"nfo")
    p_srt = _write(src, "森泽佳奈/MIAB-201/MIAB-201.srt", b"srt")
    p_old = _write(src, "森泽佳奈/MIAB-201/old.jpg", b"old")
    _patch_stamps(monkeypatch, {p_poster: 2000.0, p_nfo: 2001.0,
                                p_srt: 2002.0, p_old: 500.0})
    monkeypatch.setattr(module, "_today_start_ts", lambda *a, **kw: 1000.0)
    monkeypatch.setattr(module.time, "time", lambda: 10000.0)

    plugin._scan_source_cursor()

    for rel in ("森泽佳奈/MIAB-201/poster.jpg",
                "森泽佳奈/MIAB-201/MIAB-201.nfo",
                "森泽佳奈/MIAB-201/MIAB-201.srt"):
        assert os.path.isfile(os.path.join(strm, rel)), rel
    assert not os.path.exists(os.path.join(strm, "森泽佳奈/MIAB-201/old.jpg"))
    entry = plugin._saved["sidecar_copy_cursor"]["9KG"]
    assert entry == {"cursor": 10000.0, "strm_dir": strm}


def test_sidecars_are_copied_even_when_no_media_candidates(tmp_path, monkeypatch):
    plugin, src, strm = _make_plugin(tmp_path)
    # nfo 在刮削扩展名里、不在同步 media_extensions（mkv,srt）里，故无媒体候选
    p_nfo = _write(src, "TV/MIAB-201.nfo", b"nfo")
    _patch_stamps(monkeypatch, {p_nfo: 2000.0})
    monkeypatch.setattr(module, "_today_start_ts", lambda *a, **kw: 1000.0)
    monkeypatch.setattr(module.time, "time", lambda: 10000.0)

    plugin._scan_source_cursor()

    assert os.path.isfile(os.path.join(strm, "TV/MIAB-201.nfo"))


def test_successful_scan_advances_cursor_and_next_scan_skips(tmp_path, monkeypatch):
    plugin, src, strm = _make_plugin(tmp_path)
    p_poster = _write(src, "TV/poster.jpg", b"poster")
    _patch_stamps(monkeypatch, {p_poster: 2000.0})
    monkeypatch.setattr(module, "_today_start_ts", lambda *a, **kw: 1000.0)
    monkeypatch.setattr(module.time, "time", lambda: 10000.0)
    plugin._scan_source_cursor()
    dst = os.path.join(strm, "TV/poster.jpg")
    with open(dst, "wb") as fh:
        fh.write(b"sentinel")
    plugin._saved.clear()

    plugin._scan_source_cursor()
    assert open(dst, "rb").read() == b"sentinel"
    assert plugin._saved["sidecar_copy_cursor"]["9KG"]["cursor"] == 10000.0


def test_copy_failure_keeps_cursor_and_media_scan_still_works(tmp_path, monkeypatch):
    plugin, src, strm = _make_plugin(tmp_path)
    p_poster = _write(src, "TV/poster.jpg", b"poster")
    p_video = _write(src, "TV/E01.mkv", b"video")
    _patch_stamps(monkeypatch, {p_poster: 2000.0, p_video: 2001.0})
    monkeypatch.setattr(module, "_today_start_ts", lambda *a, **kw: 1000.0)
    monkeypatch.setattr(module.time, "time", lambda: 10000.0)

    def boom(_src, _dst):
        raise OSError("disk full")

    monkeypatch.setattr(module._sidecar_copy.os, "replace", boom)
    plugin._scan_source_cursor()

    assert plugin._saved["sidecar_copy_cursor"]["9KG"] == {
        "cursor": 1000.0, "strm_dir": strm}
    assert p_video in plugin._enqueued
    assert plugin._saved["source_cursor"]["9KG"] == 10000.0
    assert not os.path.exists(os.path.join(strm, "TV/poster.jpg"))

    monkeypatch.undo()
    _patch_stamps(monkeypatch, {p_poster: 2000.0, p_video: 2001.0})
    monkeypatch.setattr(module, "_today_start_ts", lambda *a, **kw: 1000.0)
    monkeypatch.setattr(module.time, "time", lambda: 10000.0)
    plugin._scan_source_cursor()
    assert os.path.isfile(os.path.join(strm, "TV/poster.jpg"))


def test_switch_off_or_missing_strm_dir_does_not_copy_or_create_cursor(tmp_path, monkeypatch):
    plugin, src, strm = _make_plugin(tmp_path, copy_sidecars=False)
    p_poster = _write(src, "TV/poster.jpg", b"poster")
    _patch_stamps(monkeypatch, {p_poster: 2000.0})
    monkeypatch.setattr(module, "_today_start_ts", lambda *a, **kw: 1000.0)
    plugin._scan_source_cursor()
    assert not os.path.exists(os.path.join(strm, "TV/poster.jpg"))
    assert "9KG" not in plugin._saved["sidecar_copy_cursor"]

    plugin2, src2, _strm2 = _make_plugin(
        tmp_path / "second", strm_dir="")
    p2 = _write(src2, "TV/poster.jpg", b"poster")
    _patch_stamps(monkeypatch, {p2: 2000.0})
    plugin2._scan_source_cursor()
    assert "9KG" not in plugin2._saved["sidecar_copy_cursor"]


def test_strm_dir_change_resets_baseline_to_today(tmp_path, monkeypatch):
    new_strm = str(tmp_path / "new_strm")
    plugin, src, _old_strm = _make_plugin(
        tmp_path, strm_dir=new_strm,
        cursor={"9KG": {"cursor": 9000.0, "strm_dir": str(tmp_path / "old_strm")}})
    p_poster = _write(src, "TV/poster.jpg", b"poster")
    _patch_stamps(monkeypatch, {p_poster: 2000.0})
    monkeypatch.setattr(module, "_today_start_ts", lambda *a, **kw: 1000.0)
    monkeypatch.setattr(module.time, "time", lambda: 10000.0)

    plugin._scan_source_cursor()

    assert os.path.isfile(os.path.join(new_strm, "TV/poster.jpg"))


def test_overlapping_paths_skip_copy(tmp_path, monkeypatch):
    src = tmp_path / "src"
    strm = src / "nested"
    strm.mkdir(parents=True, exist_ok=True)
    plugin, _src, _strm = _make_plugin(
        tmp_path, pairs=[{
            "name": "9KG", "src": str(src), "dest": str(tmp_path / "dest"),
            "strm_dir": str(strm), "all_ext": False, "copy_sidecars": True,
        }])
    p_poster = _write(str(src), "poster.jpg", b"poster")
    _patch_stamps(monkeypatch, {p_poster: 2000.0})
    monkeypatch.setattr(module, "_today_start_ts", lambda *a, **kw: 1000.0)
    plugin._scan_source_cursor()
    assert not os.path.exists(str(strm / "poster.jpg"))

    other_src = tmp_path / "other_src"
    other_src.mkdir()
    case2_dir = tmp_path / "case2"
    src2 = str(case2_dir / "src")
    os.makedirs(src2, exist_ok=True)
    plugin2, _src2_out, _strm2 = _make_plugin(
        case2_dir,
        pairs=[
            {"name": "9KG", "src": src2, "dest": str(case2_dir / "dest"),
             "strm_dir": str(other_src), "all_ext": False, "copy_sidecars": True},
            {"name": "OTHER", "src": str(other_src), "dest": str(case2_dir / "dest2"),
             "strm_dir": "", "all_ext": False, "copy_sidecars": False},
        ])
    p2 = _write(src2, "poster.jpg", b"poster")
    _patch_stamps(monkeypatch, {p2: 2000.0})
    plugin2._scan_source_cursor()
    assert not os.path.exists(str(other_src / "poster.jpg"))


def test_strm_extension_is_rejected_and_pointer_not_overwritten(tmp_path, monkeypatch):
    plugin, src, strm = _make_plugin(tmp_path, exts="jpg,strm")
    p_strm = _write(src, "TV/E01.strm", b"new")
    p_jpg = _write(src, "TV/poster.jpg", b"poster")
    existing = _write(strm, "TV/E01.strm", b"pointer")
    _patch_stamps(monkeypatch, {p_strm: 2000.0, p_jpg: 2001.0})
    monkeypatch.setattr(module, "_today_start_ts", lambda *a, **kw: 1000.0)
    plugin._scan_source_cursor()
    assert open(existing, "rb").read() == b"pointer"
    assert os.path.isfile(os.path.join(strm, "TV/poster.jpg"))


def test_junk_symlink_and_ignored_sidecars_are_not_copied(tmp_path, monkeypatch):
    plugin, src, strm = _make_plugin(
        tmp_path, ignored=[{"rule": "ignored.nfo", "match": "contains"}])
    p_junk = _write(src, "TV/._poster.jpg", b"junk")
    p_ignored = _write(src, "TV/ignored.nfo", b"nfo")
    external = _write(tmp_path / "outside", "secret.jpg", b"secret")
    link = os.path.join(src, "TV", "link.jpg")
    os.symlink(external, link)
    _patch_stamps(monkeypatch, {p_junk: 2000.0, p_ignored: 2001.0, link: 2002.0})
    monkeypatch.setattr(module, "_today_start_ts", lambda *a, **kw: 1000.0)

    plugin._scan_source_cursor()

    for name in ("TV/._poster.jpg", "TV/ignored.nfo", "TV/link.jpg"):
        assert not os.path.exists(os.path.join(strm, name)), name


def test_minimal_new_instance_without_new_attributes_still_scans(tmp_path, monkeypatch):
    src = str(tmp_path / "src")
    strm = str(tmp_path / "strm")
    os.makedirs(src, exist_ok=True)
    os.makedirs(strm, exist_ok=True)
    plugin = Rsync115Sync.__new__(Rsync115Sync)
    plugin._sync_pairs = [{
        "name": "9KG", "src": src, "dest": str(tmp_path / "dest"),
        "strm_dir": strm, "all_ext": False,
    }]
    plugin._exclude_patterns = ""
    plugin._ignored_rules = []
    plugin._source_cursor = {}
    plugin._delay_hours = 4.0
    plugin._last_status = {}
    plugin._enqueue_ingest_paths = lambda candidates, **kw: {"added": 0}
    saved = {}
    plugin.save_data = lambda k, v, *a, **kw: saved.__setitem__(k, v)
    p_poster = _write(src, "TV/poster.jpg", b"poster")
    _patch_stamps(monkeypatch, {p_poster: 2000.0})
    monkeypatch.setattr(module, "_today_start_ts", lambda *a, **kw: 1000.0)

    plugin._scan_source_cursor()
    assert "sidecar_copy_cursor" in saved


def test_api_config_save_and_get_roundtrip_and_normalize(tmp_path):
    plugin = Rsync115Sync.__new__(Rsync115Sync)
    plugin._sidecar_copy_extensions = "jpg,png,nfo,srt,ass,ssa"
    plugin._source_scan_cron = "*/30 * * * *"
    plugin._media_extensions = "mkv"
    plugin._exclude_patterns = ""
    plugin._rsync_timeout = 600
    plugin._task_timeout = 3600
    plugin._rate_limit_enabled = True
    plugin._upload_batch_size = 200
    plugin._upload_max_per_window = 500
    plugin._upload_window_secs = 1800
    plugin._backoff_secs = 3600
    plugin._rate_limit_keywords = ""
    plugin._force_cooldown_days = 7
    plugin._auto_retry_enabled = False
    plugin._auto_retry_limit = 3
    plugin._strm_check_enabled = True
    plugin._strm_grace_minutes = 5
    plugin._strm_suspect_remind_hours = 2
    plugin._strm_suspect_remind_start_hour = 9
    plugin._strm_suspect_remind_end_hour = 21
    plugin._cd2_query_enabled = False
    plugin._cd2_api_url = "http://x"
    plugin._cd2_api_token = ""
    plugin._cd2_last_error = ""
    plugin._strm_video_exts = lambda: {"mkv"}
    plugin._cd2_cache = {}
    plugin._cd2_mount_cache = {}
    plugin._cd2_backoff_until = 0.0
    plugin._cron = "0 */2 * * *"
    plugin._notify = True
    plugin._delay_hours = 4.0
    plugin._sync_pairs = []
    plugin._enabled = False
    plugin._listen_transfer = True
    plugin.update_config = lambda cfg: None
    plugin._refresh_scheduled_job = lambda: True
    plugin._warn_on_legacy_grace_unit = lambda cfg: None

    res = plugin._api_save_config({
        "sidecar_copy_extensions": "  JPG, .png ,nfo  ",
    })
    assert res["success"] is True
    assert plugin._sidecar_copy_extensions == "  JPG, .png ,nfo  "
    got = plugin._api_get_config()
    assert got["data"]["sidecar_copy_extensions"] == "  JPG, .png ,nfo  "

    plugin._api_save_config({"sidecar_copy_extensions": "   "})
    got_default = plugin._api_get_config()["data"]["sidecar_copy_extensions"]
    assert got_default == plugin.DEFAULT_SIDECAR_COPY_EXTENSIONS


def test_init_plugin_restores_sidecar_cursor_and_skips_older_files(tmp_path, monkeypatch):
    """重启恢复游标（含坏值回退）：不能每次重启都退回当天 0 点重扫。"""
    src = str(tmp_path / "src")
    strm = str(tmp_path / "strm")
    os.makedirs(src, exist_ok=True)
    os.makedirs(strm, exist_ok=True)
    plugin = Rsync115Sync.__new__(Rsync115Sync)
    saved_store = {
        "sidecar_copy_cursor": {
            "9KG": {"cursor": 5000.0, "strm_dir": strm},
            "BROKEN": {"cursor": "bad", "strm_dir": "/bad"},
        },
    }
    plugin.get_data = lambda k, *a, **kw: saved_store.get(k)
    plugin.save_data = lambda k, v, *a, **kw: saved_store.__setitem__(k, v)
    plugin._restore_sidecar_cursor()
    assert plugin._sidecar_copy_cursor["9KG"] == {"cursor": 5000.0, "strm_dir": strm}
    assert plugin._sidecar_copy_cursor["BROKEN"] == {"cursor": 0.0, "strm_dir": "/bad"}

    p_new = _write(src, "TV/new.jpg", b"new")
    p_old = _write(src, "TV/old.jpg", b"old")
    _patch_stamps(monkeypatch, {p_new: 5100.0, p_old: 4500.0})
    monkeypatch.setattr(module.time, "time", lambda: 10000.0)
    plugin._sync_pairs = [{"name": "9KG", "src": src, "dest": str(tmp_path / "dest"),
                           "strm_dir": strm, "all_ext": False, "copy_sidecars": True}]
    plugin._exclude_patterns = ""
    plugin._ignored_rules = []
    plugin._source_cursor = {"9KG": 9000.0}
    plugin._delay_hours = 4.0
    plugin._last_status = {}
    plugin._enqueue_ingest_paths = lambda candidates, **kw: {"added": 0}
    plugin._scan_source_cursor()

    assert os.path.isfile(os.path.join(strm, "TV/new.jpg"))
    assert not os.path.exists(os.path.join(strm, "TV/old.jpg"))


def test_other_strm_dir_overlap_skips_copy(tmp_path, monkeypatch):
    shared_strm = str(tmp_path / "shared_strm")
    os.makedirs(shared_strm, exist_ok=True)
    plugin, src, _strm = _make_plugin(
        tmp_path,
        pairs=[
            {"name": "A", "src": str(tmp_path / "srcA"), "dest": str(tmp_path / "dA"),
             "strm_dir": shared_strm, "all_ext": False, "copy_sidecars": True},
            {"name": "B", "src": str(tmp_path / "srcB"), "dest": str(tmp_path / "dB"),
             "strm_dir": shared_strm, "all_ext": False, "copy_sidecars": True},
        ])
    os.makedirs(plugin._sync_pairs[0]["src"], exist_ok=True)
    os.makedirs(plugin._sync_pairs[1]["src"], exist_ok=True)
    p = _write(plugin._sync_pairs[0]["src"], "poster.jpg", b"poster")
    _patch_stamps(monkeypatch, {p: 2000.0})
    monkeypatch.setattr(module, "_today_start_ts", lambda *a, **kw: 1000.0)
    plugin._scan_source_cursor()
    assert not os.path.exists(os.path.join(shared_strm, "poster.jpg"))
    assert plugin._saved.get("sidecar_copy_cursor", {}) == {}


def test_sidecar_overlap_window_and_already_saved_cursor_kept_on_failure(tmp_path, monkeypatch):
    strm = str(tmp_path / "strm")
    plugin, src, _strm = _make_plugin(
        tmp_path, strm_dir=strm,
        cursor={"9KG": {"cursor": 5000.0, "strm_dir": strm}})
    plugin._sidecar_skip_warned = {}
    p_win = _write(src, "TV/within-window.jpg", b"win")
    p_before = _write(src, "TV/before-window.jpg", b"before")
    # 4900 在 5000-120=4880 窗口内但早于游标 5000，应被重扫并由大小+mtime 幂等跳过；
    # 4800 在窗口外不入选
    _patch_stamps(monkeypatch, {p_win: 4900.0, p_before: 4800.0})
    monkeypatch.setattr(module.time, "time", lambda: 10000.0)
    plugin._scan_source_cursor()
    assert os.path.isfile(os.path.join(strm, "TV/within-window.jpg"))
    assert not os.path.exists(os.path.join(strm, "TV/before-window.jpg"))
    assert plugin._saved["sidecar_copy_cursor"]["9KG"]["cursor"] == 10000.0

    # 已推进的游标遇到复制失败：游标保持原值 10000，不退回当日 0 点
    _patch_stamps(monkeypatch, {p_win: 10100.0})
    monkeypatch.setattr(module.time, "time", lambda: 11000.0)
    os.unlink(os.path.join(strm, "TV/within-window.jpg"))
    monkeypatch.setattr(module._sidecar_copy.os, "replace", lambda a, b: (_ for _ in ()).throw(OSError("io")))
    plugin._scan_source_cursor()
    assert plugin._saved["sidecar_copy_cursor"]["9KG"]["cursor"] == 10000.0


def test_shared_strm_dir_allowed_when_other_mapping_does_not_copy(tmp_path, monkeypatch):
    """主映射与中转映射共用 strm 目录、仅主映射开启复制时，不应被重叠护栏拦截。"""
    shared_strm = str(tmp_path / "shared_strm")
    os.makedirs(shared_strm, exist_ok=True)
    src_main = str(tmp_path / "src_main")
    src_stage = str(tmp_path / "src_stage")
    os.makedirs(src_main, exist_ok=True)
    os.makedirs(src_stage, exist_ok=True)
    plugin, _src, _strm = _make_plugin(
        tmp_path,
        pairs=[
            {"name": "电视剧", "src": src_main, "dest": str(tmp_path / "d1"),
             "strm_dir": shared_strm, "all_ext": False, "copy_sidecars": True},
            {"name": "中转电视剧", "src": src_stage, "dest": str(tmp_path / "d2"),
             "strm_dir": shared_strm, "all_ext": False, "copy_sidecars": False},
        ])
    p = _write(src_main, "TV/S01E01.nfo", b"nfo")
    _patch_stamps(monkeypatch, {p: 2000.0})
    monkeypatch.setattr(module, "_today_start_ts", lambda *a, **kw: 1000.0)
    plugin._scan_source_cursor()
    assert os.path.isfile(os.path.join(shared_strm, "TV/S01E01.nfo"))
