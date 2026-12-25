import importlib
import os
import threading
import time

import pytest


def _plugin(root, *, cleanup_source=True, strm_dir=None, rules=None):
    module = importlib.import_module("app.plugins.rsync115sync")
    plugin = module.Rsync115Sync.__new__(module.Rsync115Sync)
    src = os.path.join(root, "src")
    dest = os.path.join(root, "dest")
    strm = strm_dir if strm_dir is not None else os.path.join(root, "strm")
    for d in (src, dest):
        os.makedirs(d, exist_ok=True)
    if strm:
        os.makedirs(strm, exist_ok=True)
    plugin._sync_pairs = [{
        "name": "电视剧", "src": src, "dest": dest,
        "strm_dir": strm, "pan_dir": "/HomeTheater/TV",
        "all_ext": False, "cleanup_source": cleanup_source,
    }]
    plugin._exclude_patterns = "@eaDir/\n#recycle/"
    plugin._media_extensions = "mkv,srt,ssa,ass"
    plugin._ignored_rules = rules or []
    plugin._strm_watch = {}
    plugin._strm_suspects = {}
    plugin._pending_queue = {}
    plugin._backfill_queue = []
    plugin._failed_files = {}
    plugin._is_running = False
    plugin._lock = threading.Lock()
    plugin._cleanup_last_run = 0.0
    plugin.save_data = lambda k, v: None
    plugin.get_data = lambda k: None
    plugin.post_message = lambda **kw: None
    return plugin, src, dest, strm


def _write(root, rel, data=b"x"):
    full = os.path.join(root, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as fh:
        fh.write(data)
    return full


def _strm(strm_dir, rel):
    full = os.path.join(strm_dir, os.path.splitext(rel)[0] + ".strm")
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as fh:
        fh.write(b"http://x")
    return full


def test_cleanup_deletes_confirmed_source_and_sidecar_keeps_dest_strm(tmp_path):
    root = str(tmp_path)
    plugin, src, dest, strm = _plugin(root)
    _write(src, "剧集/Season 01/E01.mkv")
    _write(src, "剧集/Season 01/E01.srt")
    _write(dest, "剧集/Season 01/E01.mkv")
    strm_file = _strm(strm, "剧集/Season 01/E01.mkv")
    now = time.time() + 7200

    res = plugin._cleanup_verified_sources(now_ts=now)

    assert res["deleted"] == 2
    assert not os.path.exists(os.path.join(src, "剧集/Season 01/E01.mkv"))
    assert not os.path.exists(os.path.join(src, "剧集/Season 01/E01.srt"))
    assert not os.path.exists(os.path.join(src, "剧集/Season 01"))
    assert os.path.exists(os.path.join(dest, "剧集/Season 01/E01.mkv"))
    assert os.path.exists(strm_file)
    assert os.path.isdir(src)


@pytest.mark.parametrize("kwargs", [
    {"cleanup_source": False},
    {"cleanup_source": True, "strm_dir": ""},
])
def test_cleanup_disabled_or_missing_strm_dir_does_not_delete(tmp_path, kwargs):
    root = str(tmp_path)
    plugin, src, _dest, strm = _plugin(root, **kwargs)
    _write(src, "TV/E01.mkv")
    if strm:
        _strm(strm, "TV/E01.mkv")
    res = plugin._cleanup_verified_sources(now_ts=time.time() + 7200)
    assert res["deleted"] == 0
    assert os.path.exists(os.path.join(src, "TV/E01.mkv"))


def test_cleanup_skips_directory_when_any_video_lacks_strm(tmp_path):
    root = str(tmp_path)
    plugin, src, _dest, strm = _plugin(root)
    _write(src, "TV/E01.mkv")
    _write(src, "TV/E02.mkv")
    _strm(strm, "TV/E01.mkv")
    res = plugin._cleanup_verified_sources(now_ts=time.time() + 7200)
    assert res["deleted"] == 0
    assert os.path.exists(os.path.join(src, "TV/E01.mkv"))
    assert os.path.exists(os.path.join(src, "TV/E02.mkv"))


@pytest.mark.parametrize("state", ["pending", "backfill", "failed", "suspect"])
def test_cleanup_skips_directory_for_blocked_keys(tmp_path, state):
    root = str(tmp_path)
    plugin, src, _dest, strm = _plugin(root)
    _write(src, "TV/E01.mkv")
    _write(src, "TV/E01.srt")
    _strm(strm, "TV/E01.mkv")
    key = "电视剧:TV/E01.mkv"
    if state == "pending":
        plugin._pending_queue[key] = time.time()
    elif state == "backfill":
        plugin._backfill_queue.append(key)
    elif state == "failed":
        plugin._failed_files[key] = {"ts": time.time(), "reason": "missing"}
    else:
        plugin._strm_suspects[key] = {"ts": time.time(), "origin": "watch"}
    res = plugin._cleanup_verified_sources(now_ts=time.time() + 7200)
    assert res["deleted"] == 0
    assert os.path.exists(os.path.join(src, "TV/E01.mkv"))


def test_cleanup_skips_ignored_video(tmp_path):
    root = str(tmp_path)
    plugin, src, _dest, strm = _plugin(root, rules=[{"rule": "E01", "match": "contains"}])
    _write(src, "TV/E01.mkv")
    _strm(strm, "TV/E01.mkv")
    res = plugin._cleanup_verified_sources(now_ts=time.time() + 7200)
    assert res["deleted"] == 0
    assert os.path.exists(os.path.join(src, "TV/E01.mkv"))


def test_cleanup_skips_fresh_file_and_cleans_after_quiet_period(tmp_path):
    root = str(tmp_path)
    plugin, src, _dest, strm = _plugin(root)
    _write(src, "TV/E01.mkv")
    _strm(strm, "TV/E01.mkv")

    res = plugin._cleanup_verified_sources(now_ts=time.time())
    assert res["deleted"] == 0
    assert os.path.exists(os.path.join(src, "TV/E01.mkv"))

    plugin._cleanup_last_run = 0.0
    res2 = plugin._cleanup_verified_sources(now_ts=time.time() + 7200)
    assert res2["deleted"] == 1
    assert not os.path.exists(os.path.join(src, "TV/E01.mkv"))


def test_cleanup_skips_old_mtime_new_ctime_file(tmp_path):
    root = str(tmp_path)
    plugin, src, _dest, strm = _plugin(root)
    full = _write(src, "TV/E01.mkv")
    old = time.time() - 86400
    os.utime(full, (old, old))
    _strm(strm, "TV/E01.mkv")
    res = plugin._cleanup_verified_sources(now_ts=time.time())
    assert res["deleted"] == 0
    assert os.path.exists(full)


def test_cleanup_skips_symlink_and_keeps_external_file(tmp_path):
    root = str(tmp_path)
    plugin, src, _dest, strm = _plugin(root)
    _write(src, "TV/E01.mkv")
    external = _write(root, "external.txt")
    os.symlink(external, os.path.join(src, "TV", "link.srt"))
    _strm(strm, "TV/E01.mkv")
    res = plugin._cleanup_verified_sources(now_ts=time.time() + 7200)
    assert res["deleted"] == 0
    assert os.path.exists(os.path.join(src, "TV/E01.mkv"))
    assert os.path.exists(external)


def test_cleanup_skips_when_sync_running_or_lock_busy(tmp_path):
    root = str(tmp_path)
    plugin, src, _dest, strm = _plugin(root)
    _write(src, "TV/E01.mkv")
    _strm(strm, "TV/E01.mkv")

    plugin._is_running = True
    assert plugin._cleanup_verified_sources(now_ts=time.time() + 7200)["deleted"] == 0
    plugin._is_running = False

    plugin._cleanup_last_run = 0.0
    assert plugin._lock.acquire(blocking=False)
    try:
        assert plugin._cleanup_verified_sources(now_ts=time.time() + 7200)["deleted"] == 0
    finally:
        plugin._lock.release()
    assert os.path.exists(os.path.join(src, "TV/E01.mkv"))


def test_scheduled_sync_runs_cleanup_even_when_strm_lists_empty(tmp_path):
    root = str(tmp_path)
    plugin, _src, _dest, _strm_dir = _plugin(root)
    calls = []
    plugin._strm_check = lambda: calls.append("strm")
    plugin._cleanup_verified_sources = lambda: calls.append("cleanup")
    plugin._cd2_recover_failed_in_flight = lambda: calls.append("recover")
    plugin._helper_health_check = lambda: calls.append("health")
    plugin._has_ready_files = lambda: False
    plugin._retryable_failed_keys = lambda: []
    plugin._resume_backfill_if_pending = lambda: False
    plugin._start_sync_thread = lambda **kw: calls.append("sync")
    plugin._cd2_recover_last = time.time()

    plugin._scheduled_sync()

    assert "cleanup" in calls
    assert calls.index("cleanup") < calls.index("sync")

def test_cleanup_skips_when_watch_key_present(tmp_path):
    root = str(tmp_path)
    plugin, src, _dest, strm = _plugin(root)
    _write(src, "TV/E01.mkv")
    _strm(strm, "TV/E01.mkv")
    plugin._strm_watch = {"电视剧:TV/E01.mkv": time.time()}
    res = plugin._cleanup_verified_sources(now_ts=time.time() + 7200)
    assert res["deleted"] == 0
    assert os.path.exists(os.path.join(src, "TV/E01.mkv"))


def test_cleanup_skips_when_retry_handoff_active(tmp_path):
    root = str(tmp_path)
    plugin, src, _dest, strm = _plugin(root)
    _write(src, "TV/E01.mkv")
    _strm(strm, "TV/E01.mkv")
    plugin._retry_handoff_active = True
    res = plugin._cleanup_verified_sources(now_ts=time.time() + 7200)
    assert res["deleted"] == 0
    assert os.path.exists(os.path.join(src, "TV/E01.mkv"))


def test_cleanup_skips_overlapping_dest_or_strm_roots(tmp_path):
    for field in ("dest", "strm_dir"):
        root = os.path.join(str(tmp_path), field)
        plugin, src, dest, strm = _plugin(root)
        _write(src, "TV/E01.mkv")
        _strm(strm, "TV/E01.mkv")
        plugin._sync_pairs[0][field] = os.path.join(src, field)
        if field == "strm_dir":
            plugin._sync_pairs[0]["strm_dir"] = src
        res = plugin._cleanup_verified_sources(now_ts=time.time() + 7200)
        assert res["deleted"] == 0
        assert os.path.exists(os.path.join(src, "TV/E01.mkv"))


def test_cleanup_skips_pair_with_overlapping_other_src(tmp_path):
    root = str(tmp_path)
    plugin, src, _dest, strm = _plugin(root)
    nested = os.path.join(src, "nested")
    plugin._sync_pairs.append({
        "name": "嵌套", "src": nested, "dest": os.path.join(root, "dest2"),
        "strm_dir": strm, "pan_dir": "", "all_ext": False,
        "cleanup_source": True,
    })
    _write(src, "nested/TV/E01.mkv")
    _strm(strm, "nested/TV/E01.mkv")
    res = plugin._cleanup_verified_sources(now_ts=time.time() + 7200)
    assert res["deleted"] == 0
    assert os.path.exists(os.path.join(src, "nested/TV/E01.mkv"))


def test_cleanup_throttle_blocks_second_call(tmp_path):
    root = str(tmp_path)
    plugin, src, _dest, strm = _plugin(root)
    _write(src, "TV/E01.mkv")
    _strm(strm, "TV/E01.mkv")
    now = time.time() + 7200
    first = plugin._cleanup_verified_sources(now_ts=now)
    assert first["deleted"] == 1
    _write(src, "TV/E02.mkv")
    _strm(strm, "TV/E02.mkv")
    second = plugin._cleanup_verified_sources(now_ts=now + 60)
    assert second["deleted"] == 0
    assert os.path.exists(os.path.join(src, "TV/E02.mkv"))
    third = plugin._cleanup_verified_sources(now_ts=now + 1900)
    assert third["deleted"] == 1


def test_scheduled_sync_continues_when_cleanup_raises(tmp_path):
    root = str(tmp_path)
    plugin, _src, _dest, _strm_dir = _plugin(root)
    calls = []
    plugin._strm_check = lambda: calls.append("strm")
    def boom():
        calls.append("cleanup")
        raise RuntimeError("boom")
    plugin._cleanup_verified_sources = boom
    plugin._cd2_recover_failed_in_flight = lambda: calls.append("recover")
    plugin._helper_health_check = lambda: calls.append("health")
    plugin._has_ready_files = lambda: False
    plugin._retryable_failed_keys = lambda: []
    plugin._resume_backfill_if_pending = lambda: False
    plugin._start_sync_thread = lambda **kw: calls.append("sync")
    plugin._cd2_recover_last = time.time()

    plugin._scheduled_sync()

    assert "cleanup" in calls
    assert "sync" in calls


def test_cleanup_logs_cleaned_events_in_one_batch(tmp_path):
    """清理成功后的事件流水必须**批量**落库：一次 `log_events` 调用带全部行，
    而不是每删一个文件开一次 SQLite 连接（N+1 connect + PRAGMA WAL 往返）。"""
    root = str(tmp_path)
    plugin, src, _dest, strm = _plugin(root)
    _write(src, "TV/E01.mkv")
    _write(src, "TV/E02.mkv")
    _strm(strm, "TV/E01.mkv")
    _strm(strm, "TV/E02.mkv")

    batches = []

    class _BatchLedger:
        usable = True

        def log_events(self, rows):
            batches.append(list(rows))
            return True

        def log_event(self, key, action, detail=""):
            batches.append([(key, action, detail)])
            return True

    plugin._ledger = _BatchLedger()

    res = plugin._cleanup_verified_sources(now_ts=time.time() + 7200)
    assert res["deleted"] == 2
    assert len(batches) == 1, f"应恰好一次批量写入，实际 {len(batches)} 次"
    assert len(batches[0]) == 2
    assert {r[0] for r in batches[0]} == {"电视剧:TV/E01.mkv", "电视剧:TV/E02.mkv"}
    assert all(r[1] == "cleaned" and r[2] == "电视剧" for r in batches[0])
