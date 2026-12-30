"""
待清理列表：纯逻辑展开与只读端点契约。

Pending-cleanup listing: pure item derivation and the read-only endpoint.

## 这份文件守什么

看板新增的「待清理」标签回答一个问题：**哪些视频已经确认上传成功（.strm 已生成），
但源文件还在等待清理？** 列表由当前源目录 + strm 存在性 + 清理判定**实时推导**，
不新增持久化状态，且必须与真正清理扫描使用同一套判定（否则会出现「列表说可清理、
扫描却不删」或反之的静默分歧）。

- 纯函数用例直接加载 `cleanup.py`，不需要 MoviePilot 后端；
- 端点用例通过 `.testhost` stub 导入生产命名空间 `app.plugins.rsync115sync`。
"""

import importlib
import importlib.util
import os
import threading
import time
from pathlib import Path

import pytest


def _load_cleanup():
    for parent in Path(__file__).resolve().parents:
        p = parent / "plugins.v3" / "rsync115sync" / "strm" / "cleanup.py"
        if p.is_file():
            spec = importlib.util.spec_from_file_location(
                "_rsync115sync_cleanup_pending_test", p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    raise RuntimeError("cleanup.py not found")


cleanup = _load_cleanup()


def _pending(dirs, *, strm=None, blocked=(), ignored=(), stable=None,
             unsafe=(), now=10000.0, quiet=3600.0, outer="",
             pair_block="", video_exts=("mkv", "mp4")):
    strm_set = set(strm or ())
    blocked_set = set(blocked or ())
    ignored_set = set(ignored or ())
    stable_map = dict(stable or {})
    return cleanup.pending_cleanup_items(
        dirs,
        video_exts=video_exts,
        strm_exists=lambda rel: rel in strm_set,
        key_blocked=lambda rel: rel in blocked_set,
        is_ignored=lambda rel: rel in ignored_set,
        stable_ts=lambda rel: stable_map.get(rel, now - quiet - 1),
        now_ts=now,
        quiet_secs=quiet,
        unsafe_paths=set(unsafe or ()),
        outer_block=outer,
        pair_block=pair_block,
    )


# --------------------------------------------------------------------------
# 纯逻辑：状态推导
# --------------------------------------------------------------------------

def test_confirmed_video_in_quiet_period_is_waiting_quiet_with_remaining_seconds():
    """R3/R4, AE1：strm 已生成、静默期未满 → waiting_quiet 且剩余等待时间正确。"""
    dirs = {"TV": ["TV/E01.mkv", "TV/E01.srt"]}
    items = _pending(
        dirs,
        strm={"TV/E01.mkv"},
        stable={"TV/E01.mkv": 9000.0, "TV/E01.srt": 8000.0},
        now=10000.0,
        quiet=3600.0,
    )
    assert len(items) == 1
    item = items[0]
    assert item["rel_path"] == "TV/E01.mkv"
    assert item["dir"] == "TV"
    assert item["confirmed"] is True
    assert item["state"] == "waiting_quiet"
    # 目录内最晚稳定时刻是视频的 9000，9000 + 3600 - 10000 = 2600
    assert item["wait_seconds"] == 2600
    assert item["reason"]


def test_unconfirmed_video_is_not_listed_and_does_not_hide_confirmed_one_in_other_dir():
    """R3：只列 strm 已存在的视频；未确认视频不占条目。"""
    dirs = {
        "TV/A": ["TV/A/E01.mkv"],
        "TV/B": ["TV/B/E01.mkv"],
    }
    items = _pending(
        dirs,
        strm={"TV/A/E01.mkv"},
        stable={"TV/A/E01.mkv": 9000.0, "TV/B/E01.mkv": 9000.0},
    )
    assert [it["rel_path"] for it in items] == ["TV/A/E01.mkv"]
    assert items[0]["state"] == "waiting_quiet"


def test_confirmed_stable_video_is_waiting_sweep():
    """R5：strm 已生成、静默期已满且无任何阻挡 → waiting_sweep。"""
    dirs = {"TV": ["TV/E01.mkv", "TV/E01.srt"]}
    items = _pending(dirs, strm={"TV/E01.mkv"})
    assert len(items) == 1
    assert items[0]["state"] == "waiting_sweep"
    assert items[0]["wait_seconds"] == 0
    assert items[0]["confirmed"] is True
    # state 不再复用 confirmed 这个词
    assert items[0]["state"] != "confirmed"


def test_directory_skip_reason_applies_to_every_confirmed_video_in_that_directory():
    """KTD3：目录级跳过原因继承给同目录的其它确认视频，不显示 waiting_sweep。"""
    dirs = {"TV": ["TV/E01.mkv", "TV/E02.mkv"]}
    items = _pending(
        dirs,
        strm={"TV/E01.mkv", "TV/E02.mkv"},
        blocked={"TV/E02.mkv"},
    )
    assert [it["rel_path"] for it in items] == ["TV/E01.mkv", "TV/E02.mkv"]
    assert {it["state"] for it in items} == {"blocked:blocked_key"}
    assert {it["wait_seconds"] for it in items} == {0}


def test_missing_strm_sibling_blocks_confirmed_video_in_same_directory():
    """R5：同目录有视频缺 strm → 整目录跳过，确认视频显示 blocked:missing_strm。"""
    dirs = {"TV": ["TV/E01.mkv", "TV/E02.mkv"]}
    items = _pending(dirs, strm={"TV/E01.mkv"})
    assert len(items) == 1
    assert items[0]["rel_path"] == "TV/E01.mkv"
    assert items[0]["state"] == "blocked:missing_strm"


def test_ignored_video_and_unsafe_path_become_blocked_states():
    """R4/R5, AE2：忽略规则、不安全路径 → 对应 blocked:<reason>。"""
    dirs = {"TV": ["TV/E01.mkv", "TV/link.srt"]}
    items = _pending(
        dirs,
        strm={"TV/E01.mkv"},
        ignored={"TV/E01.mkv"},
        unsafe={"TV/link.srt"},
    )
    assert len(items) == 1
    # 判定顺序与 plan_cleanup 一致：unsafe 先于 ignored
    assert items[0]["state"] == "blocked:unsafe_path"

    dirs2 = {"TV": ["TV/E01.mkv"]}
    items2 = _pending(dirs2, strm={"TV/E01.mkv"}, ignored={"TV/E01.mkv"})
    assert [it["state"] for it in items2] == ["blocked:ignored_video"]


def test_outer_block_applies_to_all_confirmed_videos():
    """外层临时闸门只覆盖原本可清理的确认视频。"""
    dirs = {"TV": ["TV/E01.mkv"], "Movie": ["Movie/M1.mkv"]}
    items = _pending(
        dirs,
        strm={"TV/E01.mkv", "Movie/M1.mkv"},
        outer="sync_running",
    )
    assert len(items) == 2
    assert {it["state"] for it in items} == {"blocked:sync_running"}
    assert {it["wait_seconds"] for it in items} == {0}


def test_outer_block_does_not_mask_directory_or_pair_blockers():
    """临时外层闸门不能掩盖目录级永久原因；pair_block 优先于 outer_block。"""
    dirs = {"TV": ["TV/E01.mkv", "TV/E02.mkv"]}
    items = _pending(
        dirs,
        strm={"TV/E01.mkv"},
        outer="cleanup_throttled",
    )
    assert [it["state"] for it in items] == ["blocked:missing_strm"]

    items2 = _pending(
        {"TV": ["TV/E01.mkv"]},
        strm={"TV/E01.mkv"},
        outer="cleanup_throttled",
        pair_block="path_overlap",
    )
    assert [it["state"] for it in items2] == ["blocked:path_overlap"]


def test_non_video_files_are_never_listed_as_items():
    """R3：字幕、nfo、图片不单独列为条目。"""
    dirs = {"TV": ["TV/cover.jpg", "TV/tvshow.nfo", "TV/E01.srt"]}
    items = _pending(dirs, strm={"TV/E01.srt"})
    assert items == []


# --------------------------------------------------------------------------
# 端点
# --------------------------------------------------------------------------

def _plugin(root, *, cleanup_source=True, strm_dir=None, rules=None,
            pairs_extra=None):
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
    if pairs_extra:
        plugin._sync_pairs.extend(pairs_extra(root))
    plugin._exclude_patterns = "@eaDir/\n#recycle/"
    plugin._media_extensions = "mkv,srt,ssa,ass"
    plugin._ignored_rules = rules or []
    plugin._strm_watch = {}
    plugin._strm_suspects = {}
    plugin._pending_queue = {}
    plugin._backfill_queue = []
    plugin._failed_files = {}
    plugin._is_running = False
    plugin._retry_handoff_active = False
    plugin._lock = threading.Lock()
    plugin._cleanup_last_run = 0.0
    return plugin, module, src, dest, strm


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


def _data(res):
    assert res["success"] is True
    return res["data"]


def test_endpoint_lists_confirmed_videos_with_fields_and_pagination(tmp_path, monkeypatch):
    """R1/R3/R4/R7：字段完整、服务端分页、越界页码纠偏。"""
    plugin, module, src, _dest, strm = _plugin(str(tmp_path))
    old = time.time() - 7200
    monkeypatch.setattr(module, "_ingest_stamp", lambda p: old)
    for i in range(1, 4):
        _write(src, f"TV/E0{i}.mkv")
        _strm(strm, f"TV/E0{i}.mkv")

    page1 = _data(plugin._api_get_pending_cleanup(page=1, page_size=2))
    assert page1["total"] == 3
    assert page1["pages"] == 2
    assert page1["page"] == 1
    assert page1["page_size"] == 2
    assert len(page1["items"]) == 2
    item = page1["items"][0]
    for field in ("key", "pair", "rel_path", "dir", "confirmed",
                  "state", "wait_seconds", "reason"):
        assert field in item
    assert item["pair"] == "电视剧"
    assert item["key"] == f"电视剧:{item['rel_path']}"
    assert item["dir"] == "TV"
    assert item["confirmed"] is True
    assert item["state"] == "waiting_sweep"

    page2 = _data(plugin._api_get_pending_cleanup(page=2, page_size=2))
    assert len(page2["items"]) == 1
    assert page2["page"] == 2

    clamped = _data(plugin._api_get_pending_cleanup(page=99, page_size=2))
    assert clamped["page"] == 2
    assert len(clamped["items"]) == 1


def test_endpoint_returns_waiting_quiet_with_remaining_seconds(tmp_path):
    """AE1：刚写入的文件处于静默期 → waiting_quiet 且 wait_seconds > 0。"""
    plugin, _module, src, _dest, strm = _plugin(str(tmp_path))
    _write(src, "TV/E01.mkv")
    _strm(strm, "TV/E01.mkv")

    data = _data(plugin._api_get_pending_cleanup(page=1, page_size=30))
    assert data["total"] == 1
    item = data["items"][0]
    assert item["state"] == "waiting_quiet"
    assert item["wait_seconds"] > 0


def test_endpoint_skips_mappings_without_cleanup_or_strm_dir(tmp_path):
    """R2, AE3：未开启清理或未配置 strm 目录的映射不产生待清理条目。"""
    for kwargs in ({"cleanup_source": False}, {"cleanup_source": True, "strm_dir": ""}):
        root = str(tmp_path / str(len(kwargs)) / str(kwargs.get("cleanup_source")))
        os.makedirs(root, exist_ok=True)
        plugin, _module, src, _dest, strm = _plugin(root, **kwargs)
        _write(src, "TV/E01.mkv")
        if strm:
            _strm(strm, "TV/E01.mkv")
        data = _data(plugin._api_get_pending_cleanup(page=1, page_size=30))
        assert data["total"] == 0
        assert data["items"] == []


@pytest.mark.parametrize("gate", [
    "sync_running", "retry_handoff", "lock_busy", "cleanup_throttled",
    "path_overlap", "pair_overlap",
])
def test_endpoint_reports_outer_cleanup_gates_as_blocked(tmp_path, monkeypatch, gate):
    """U1：外层闸门以 blocked:<reason> 应用到该映射的全部确认视频，且不抢占执行锁。"""
    root = str(tmp_path / gate)
    os.makedirs(root, exist_ok=True)
    old = time.time() - 7200
    extra = None
    if gate == "pair_overlap":
        nested = os.path.join(root, "src", "nested")

        def extra(_root):
            os.makedirs(nested, exist_ok=True)
            return [{
                "name": "嵌套", "src": nested, "dest": os.path.join(_root, "dest2"),
                "strm_dir": os.path.join(_root, "strm"), "pan_dir": "",
                "all_ext": False, "cleanup_source": True,
            }]
    plugin, module, src, _dest, strm = _plugin(root, pairs_extra=extra)
    monkeypatch.setattr(module, "_ingest_stamp", lambda p: old)
    _write(src, "TV/E01.mkv")
    _strm(strm, "TV/E01.mkv")

    held = False
    if gate == "sync_running":
        plugin._is_running = True
    elif gate == "retry_handoff":
        plugin._retry_handoff_active = True
    elif gate == "lock_busy":
        held = plugin._lock.acquire(blocking=False)
        assert held
    elif gate == "cleanup_throttled":
        plugin._cleanup_last_run = time.time()
    elif gate == "path_overlap":
        plugin._sync_pairs[0]["dest"] = src
    try:
        data = _data(plugin._api_get_pending_cleanup(page=1, page_size=30))
    finally:
        if held:
            plugin._lock.release()

    assert data["total"] >= 1
    assert {it["state"] for it in data["items"]} == {f"blocked:{gate}"}


@pytest.mark.parametrize("kind", ["pending", "backfill", "failed", "suspect", "watch"])
def test_endpoint_reports_blocked_keys_from_queues(tmp_path, monkeypatch, kind):
    """R4/R5：key 在冷却/补传/失败/疑似/观察名单中 → blocked:blocked_key。"""
    root = str(tmp_path / kind)
    os.makedirs(root, exist_ok=True)
    plugin, module, src, _dest, strm = _plugin(root)
    old = time.time() - 7200
    monkeypatch.setattr(module, "_ingest_stamp", lambda p: old)
    _write(src, "TV/E01.mkv")
    _strm(strm, "TV/E01.mkv")
    key = "电视剧:TV/E01.mkv"
    if kind == "pending":
        plugin._pending_queue[key] = time.time()
    elif kind == "backfill":
        plugin._backfill_queue.append(key)
    elif kind == "failed":
        plugin._failed_files[key] = {"ts": time.time(), "reason": "missing"}
    elif kind == "suspect":
        plugin._strm_suspects[key] = {"ts": time.time(), "origin": "watch"}
    else:
        plugin._strm_watch[key] = time.time()

    data = _data(plugin._api_get_pending_cleanup(page=1, page_size=30))
    assert len(data["items"]) == 1
    assert data["items"][0]["state"] == "blocked:blocked_key"


def test_endpoint_reports_ignored_video_and_missing_strm(tmp_path, monkeypatch):
    """AE2：命中忽略规则 → blocked:ignored_video；同目录缺 strm → blocked:missing_strm。"""
    root = str(tmp_path)
    plugin, module, src, _dest, strm = _plugin(
        root, rules=[{"rule": "E02", "match": "contains"}])
    old = time.time() - 7200
    monkeypatch.setattr(module, "_ingest_stamp", lambda p: old)

    _write(src, "TV/E01.mkv")
    _write(src, "TV/E02.mkv")
    _strm(strm, "TV/E01.mkv")
    _strm(strm, "TV/E02.mkv")
    data = _data(plugin._api_get_pending_cleanup(page=1, page_size=30))
    assert {it["rel_path"] for it in data["items"]} == {"TV/E01.mkv", "TV/E02.mkv"}
    assert {it["state"] for it in data["items"]} == {"blocked:ignored_video"}

    plugin._ignored_rules = []
    _write(src, "TV/E03.mkv")
    data2 = _data(plugin._api_get_pending_cleanup(page=1, page_size=30))
    # E03 没有 strm，不列出；同目录的 E01/E02 因缺 strm 整目录跳过
    assert {it["rel_path"] for it in data2["items"]} == {"TV/E01.mkv", "TV/E02.mkv"}
    assert {it["state"] for it in data2["items"]} == {"blocked:missing_strm"}


def test_endpoint_is_read_only_and_does_not_touch_ledger_or_saved_data(tmp_path, monkeypatch):
    """R5/R6：端点是只读推导，不写台账、不保存插件数据、不修改清理节流时间戳。"""
    plugin, module, src, _dest, strm = _plugin(str(tmp_path))
    old = time.time() - 7200
    monkeypatch.setattr(module, "_ingest_stamp", lambda p: old)
    _write(src, "TV/E01.mkv")
    _strm(strm, "TV/E01.mkv")

    class _Boom:
        def __getattr__(self, name):
            raise AssertionError(f"待清理端点不应访问/写入 {name}")

    plugin._ledger = _Boom()
    plugin.save_data = lambda *a, **kw: (_ for _ in ()).throw(AssertionError("不应保存数据"))
    before = plugin._cleanup_last_run
    data = _data(plugin._api_get_pending_cleanup(page=1, page_size=30))
    assert data["total"] == 1
    assert plugin._cleanup_last_run == before
    assert os.path.exists(os.path.join(src, "TV/E01.mkv"))


def test_pending_cleanup_endpoint_is_registered_with_plain_signature():
    """U1：端点注册在 get_api() 中，且参数只有普通类型。"""
    module = importlib.import_module("app.plugins.rsync115sync")
    plugin = module.Rsync115Sync.__new__(module.Rsync115Sync)
    apis = module.Rsync115Sync.get_api(plugin)
    entries = [a for a in apis if a.get("path") == "/pending_cleanup"]
    assert len(entries) == 1
    assert entries[0]["methods"] == ["GET"]
    assert entries[0]["endpoint"].__name__ == "_api_get_pending_cleanup"

    import inspect
    sig = inspect.signature(plugin._api_get_pending_cleanup)
    assert list(sig.parameters) == ["page", "page_size"]
    for p in sig.parameters.values():
        assert p.annotation in (int, "int")
        assert p.default is not inspect.Parameter.empty


def test_ignored_endpoint_returns_bare_list_on_malformed_page(tmp_path):
    """#10：/ignored 的 page 解析失败时保持旧契约（data 为裸列表）。"""
    module = importlib.import_module("app.plugins.rsync115sync")
    plugin = module.Rsync115Sync.__new__(module.Rsync115Sync)
    plugin._ignored_rules = [{"rule": "x.mkv", "match": "exact"}]

    res = plugin._api_get_ignored(page="abc", page_size=30)
    assert res["success"] is True
    assert isinstance(res["data"], list)
    assert res["data"] == [{"rule": "x.mkv", "match": "exact"}]

    res2 = plugin._api_get_ignored(page=1, page_size=30)
    assert isinstance(res2["data"], dict)
    assert res2["data"]["total"] == 1
    assert res2["data"]["page"] == 1

    res3 = plugin._api_get_ignored(page=1, page_size=0)
    assert isinstance(res3["data"], list)


def test_pending_cleanup_endpoint_reports_failure_instead_of_empty(tmp_path, monkeypatch):
    """#2：推导失败时返回失败信封而不是 success + 空列表。"""
    module = importlib.import_module("app.plugins.rsync115sync")
    plugin = module.Rsync115Sync.__new__(module.Rsync115Sync)
    plugin._sync_pairs = [{
        "name": "电视剧", "src": str(tmp_path / "src"),
        "dest": str(tmp_path / "dest"), "strm_dir": str(tmp_path / "strm"),
        "pan_dir": "", "all_ext": False, "cleanup_source": True,
    }]
    plugin._exclude_patterns = []
    plugin._media_extensions = "mkv"
    plugin._ignored_rules = []
    plugin._strm_watch = {}
    plugin._strm_suspects = {}
    plugin._pending_queue = {}
    plugin._backfill_queue = []
    plugin._failed_files = {}
    plugin._is_running = False
    plugin._retry_handoff_active = False
    plugin._lock = threading.Lock()

    def boom():
        raise RuntimeError("boom")

    plugin._collect_pending_cleanup_items = boom
    res = plugin._api_get_pending_cleanup(page=1, page_size=30)
    assert res["success"] is False
    assert "boom" not in res.get("message", "")
    assert res.get("data") is None

    def walk_boom(*a, **kw):
        raise OSError("denied")

    plugin._collect_pending_cleanup_items = None
    monkeypatch.setattr(module.os, "walk", walk_boom)
    res2 = plugin._api_get_pending_cleanup(page=1, page_size=30)
    assert res2["success"] is False
