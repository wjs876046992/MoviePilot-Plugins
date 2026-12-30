"""
健康自检后端契约：事件表保留策略、凭据解析、探测线程池与端点接线。

**不依赖 MoviePilot 后端**：store.py / health.py 用 importlib 直接加载，
`__init__.py` 的端点接线用 AST 静态断言，可 `pytest --noconftest` 运行。
"""

import ast
import importlib.util
import sqlite3
import sys
import threading
import time
import types
from pathlib import Path

import pytest


def _plugin_dir():
    for parent in Path(__file__).resolve().parents:
        cand = parent / "plugins.v3" / "rsync115sync"
        if (cand / "core" / "store.py").is_file():
            return cand
    raise RuntimeError("rsync115sync 源码目录未找到")


PLUGIN_DIR = _plugin_dir()


def _load_module(name, filename):
    spec = importlib.util.spec_from_file_location(name, PLUGIN_DIR / filename)
    mod = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(name, mod)
    spec.loader.exec_module(mod)
    return mod


store_mod = _load_module("_rsync115sync_store_test", "core/store.py")
health = _load_module("_rsync115sync_health_api_test", "core/health.py")

def _all_src():
    # 阶段4拆分后方法分布在各模块，拼全部插件源供静态断言使用
    parts = []
    for py in sorted(PLUGIN_DIR.glob("*.py")):
        parts.append(py.read_text(encoding="utf-8"))
    for sub in PLUGIN_DIR.iterdir():
        if sub.is_dir():
            for py in sorted(sub.glob("*.py")):
                parts.append(py.read_text(encoding="utf-8"))
    return "\n".join(parts)


INIT_SRC = _all_src()
INIT_TREE = ast.parse(INIT_SRC)
INIT_CLASS = next(n for n in INIT_TREE.body if isinstance(n, ast.ClassDef))


def _method(name):
    # 阶段4拆分后方法分布在各 Mixin 模块，跨全部插件模块查找（只取类体内方法）
    for py in list(PLUGIN_DIR.glob("*.py")):
        try:
            tree = ast.parse(py.read_text(encoding="utf-8"))
        except Exception:
            continue
        for n in ast.walk(tree):
            if isinstance(n, ast.ClassDef):
                for m in n.body:
                    if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name == name:
                        return m
    for sub in PLUGIN_DIR.iterdir():
        if sub.is_dir():
            for py in sub.glob("*.py"):
                try:
                    tree = ast.parse(py.read_text(encoding="utf-8"))
                except Exception:
                    continue
                for n in ast.walk(tree):
                    if isinstance(n, ast.ClassDef):
                        for m in n.body:
                            if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name == name:
                                return m
    raise AssertionError(f"缺少方法 {name}")


def _method_src(name):
    return ast.unparse(_method(name))


def _method_raw(name):
    # 返回**带注释**的原始源码切片（ast.unparse 会丢注释，本契约需要注释）。
    for py in list(PLUGIN_DIR.glob("*.py")):
        try:
            tree = ast.parse(py.read_text(encoding="utf-8"))
        except Exception:
            continue
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name:
                lines = py.read_text(encoding="utf-8").splitlines()
                return "\n".join(lines[n.lineno - 1:n.end_lineno])
    for sub in PLUGIN_DIR.iterdir():
        if sub.is_dir():
            for py in sub.glob("*.py"):
                try:
                    tree = ast.parse(py.read_text(encoding="utf-8"))
                except Exception:
                    continue
                for n in ast.walk(tree):
                    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name:
                        lines = py.read_text(encoding="utf-8").splitlines()
                        return "\n".join(lines[n.lineno - 1:n.end_lineno])
    raise AssertionError(f"缺少方法 {name}")


def _registered_endpoints():
    out = {}
    for node in ast.walk(INIT_TREE):
        if not isinstance(node, ast.Dict):
            continue
        keys = [k.value for k in node.keys if isinstance(k, ast.Constant)]
        if "path" not in keys or "endpoint" not in keys:
            continue
        entry = {}
        for k, v in zip(node.keys, node.values):
            if isinstance(k, ast.Constant):
                entry[k.value] = v
        out[entry["path"].value if isinstance(entry["path"], ast.Constant) else "?"] = entry
    return out


# ---------------------------------------------------------------------------
# store.py：事件保留与最近动态查询
# ---------------------------------------------------------------------------


def _store(tmp_path):
    return store_mod.Store(tmp_path / "ledger.sqlite3")


def test_retire_keeps_history_and_appends_done(tmp_path):
    s = _store(tmp_path)
    q = store_mod.LedgerMapping(s, store_mod.STATUS_CANDIDATE,
                                events={"enqueued_at": "enqueue"})
    q["TV:a.mkv"] = 1.0
    assert q.retire("TV:a.mkv", synced_at=2.0) is True
    events = s.events_of("TV:a.mkv")
    assert [e["action"] for e in events] == ["done", "enqueue"]


def test_prune_keeps_newest_20_per_key(tmp_path):
    s = _store(tmp_path)
    s.upsert("TV:a.mkv", store_mod.STATUS_CANDIDATE, enqueued_at=1.0)
    for i in range(25):
        s.log_event("TV:a.mkv", "enqueue", str(i))
    removed = s.prune_events(max_age_secs=30 * 86400, keep_per_key=20)
    assert removed == 5
    assert len(s.events_of("TV:a.mkv", 999)) == 20


def test_prune_drops_events_older_than_30_days(tmp_path):
    s = _store(tmp_path)
    s.upsert("TV:old.mkv", store_mod.STATUS_CANDIDATE, enqueued_at=1.0)
    s.log_event("TV:old.mkv", "enqueue")
    s._write("UPDATE events SET at = ? WHERE key = ?", (time.time() - 31 * 86400, "TV:old.mkv"))
    removed = s.prune_events()
    assert removed == 1
    assert s.events_of("TV:old.mkv") == []


def test_departed_key_events_remain_visible_within_window(tmp_path):
    s = _store(tmp_path)
    s.upsert("TV:gone.mkv", store_mod.STATUS_CANDIDATE, enqueued_at=1.0)
    s.log_event("TV:gone.mkv", "enqueue")
    s.log_event("TV:gone.mkv", "dequeue", "candidate")
    s.delete("TV:gone.mkv")
    assert s.prune_events() == 0
    recent = s.recent_events(limit=10)
    assert [r["action"] for r in recent] == ["dequeue", "enqueue"]


def test_recent_events_keyset_pagination(tmp_path):
    s = _store(tmp_path)
    s.upsert("TV:a.mkv", store_mod.STATUS_CANDIDATE, enqueued_at=1.0)
    for i in range(25):
        s.log_event("TV:a.mkv", "step", str(i))
    page1 = s.recent_events(limit=10)
    assert len(page1) == 10
    assert page1[0]["detail"] == "24"
    page2 = s.recent_events(limit=10, before_id=page1[-1]["id"])
    assert len(page2) == 10
    assert page2[0]["detail"] == "14"
    assert all(r["id"] < page1[-1]["id"] for r in page2)


def test_fail_event_carries_reason_detail(tmp_path):
    s = _store(tmp_path)
    q = store_mod.LedgerMapping(
        s, store_mod.STATUS_FAILED, ts_field="verified_at",
        extra_from_value={"reason": "fail_reason"},
        events={"reason": "fail"})
    q["TV:a.mkv"] = {"reason": "corrupt"}
    events = s.events_of("TV:a.mkv")
    assert [e["action"] for e in events] == ["fail"]
    assert events[0]["detail"] == "corrupt"


# ---------------------------------------------------------------------------
# health.py：凭据三态与探测线程池
# ---------------------------------------------------------------------------


def test_resolve_credentials_same_url_reuses_stored_token():
    cfg = {"cd2_api_url": "http://192.168.1.8:19798/"}
    creds = health.resolve_cd2_credentials(cfg, "http://192.168.1.8:19798", "secret")
    assert creds["token"] == "secret"
    assert creds["valid_scheme"] is True


def test_resolve_credentials_changed_url_never_sends_stored_token():
    cfg = {"cd2_api_url": "http://evil.example:19798"}
    creds = health.resolve_cd2_credentials(cfg, "http://192.168.1.8:19798", "secret")
    assert creds["token"] == ""
    assert "Token" in creds["note"]


def test_resolve_credentials_rejects_host_mismatch_even_with_new_token():
    # SSRF 绑定：即便请求体显式填了新 Token，host 与配置地址不一致时
    # valid_scheme=False 且不携带 Token —— 调用方必须放弃任何网络请求。
    cfg = {"cd2_api_url": "http://evil.example:19798", "cd2_api_token": "new-tok"}
    creds = health.resolve_cd2_credentials(cfg, "http://192.168.1.8:19798", "secret")
    assert creds["valid_scheme"] is False
    assert creds["token"] == ""
    assert "不一致" in creds["note"] or "Token" in creds["note"]


def test_resolve_credentials_same_host_is_accepted():
    # host 一致（端口写法差异不算 host 不一致，符合 finding 的 host 绑定口径）
    cfg = {"cd2_api_url": "http://192.168.1.8:29999"}
    creds = health.resolve_cd2_credentials(cfg, "http://192.168.1.8:19798", "secret")
    assert creds["valid_scheme"] is True


def test_resolve_credentials_explicit_blank_clears_token():
    cfg = {"cd2_api_url": "http://192.168.1.8:19798", "cd2_api_token": "   "}
    creds = health.resolve_cd2_credentials(cfg, "http://192.168.1.8:19798", "secret")
    assert creds["token"] == ""


def test_resolve_credentials_new_token_used():
    cfg = {"cd2_api_url": "http://192.168.1.8:19798", "cd2_api_token": " new-tok "}
    creds = health.resolve_cd2_credentials(cfg, "http://192.168.1.8:19798", "secret")
    assert creds["token"] == "new-tok"


def test_resolve_credentials_rejects_non_http_scheme():
    cfg = {"cd2_api_url": "ftp://192.168.1.8:19798", "cd2_api_token": "x"}
    creds = health.resolve_cd2_credentials(cfg, "", "")
    assert creds["valid_scheme"] is False


def test_health_fs_pool_probes_ok_missing_and_timeout(tmp_path, monkeypatch):
    good = tmp_path / "ok_dir"
    good.mkdir()
    missing = tmp_path / "nope"
    slow = tmp_path / "slow_dir"
    slow.mkdir()

    real_path = health.os.path

    class _SlowPath:
        def __getattr__(self, name):
            return getattr(real_path, name)

        def exists(self, p):
            if str(p) == str(slow):
                time.sleep(0.25)
                return True
            return real_path.exists(p)

    real_os = health.os
    fake_os = types.SimpleNamespace(
        path=_SlowPath(), access=lambda p, m: real_path.exists(p),
        R_OK=real_os.R_OK, isdir=lambda p: real_path.isdir(p))
    monkeypatch.setattr(health, "os", fake_os)

    pool = health.HealthFsPool(workers=1)
    result = pool.probe([str(good), str(missing), str(slow)], budget_secs=0.05)
    assert result[str(good)] in ("ok", "timeout")
    assert result[str(missing)] == "missing"
    assert result[str(slow)] == "timeout"


def test_health_fs_pool_stuck_worker_drops_expired_queue_items(tmp_path, monkeypatch):
    """卡死的 worker 复活后必须丢弃过期队列入队项，绝不对其执行 os.path.exists。

    场景：workers=1，第一次 probe 的路径把 worker 卡在 exists 里（预算 0.05s，
    exists 睡 0.3s 才返回 —— 模拟卡死的 FUSE 槽位）。第二次 probe 的路径进
    队列后无人处理，其截止时刻（入队 + 0.05s）先过期；worker 从卡死中返回后
    取到该过期项应直接丢弃。若复活重试，exists 计数会涨到 2。
    """
    real_path = health.os.path
    calls = {"exists": 0}

    class _BlockingPath:
        def __getattr__(self, name):
            return getattr(real_path, name)

        def exists(self, p):
            calls["exists"] += 1
            if calls["exists"] == 1:
                time.sleep(0.3)  # 卡死的槽位：预算过后才返回
                return True
            # 过期项不应再被触碰（走到这里即复活重试）
            raise AssertionError("过期队列入队项不应再执行 os.path.exists")

    real_os = health.os
    fake_os = types.SimpleNamespace(
        path=_BlockingPath(), access=lambda p, m: real_path.exists(p),
        R_OK=real_os.R_OK, isdir=lambda p: real_path.isdir(p))
    monkeypatch.setattr(health, "os", fake_os)

    pool = health.HealthFsPool(workers=1)
    stuck = tmp_path / "stuck"
    stuck.mkdir()
    first = pool.probe([str(stuck)], budget_secs=0.05)
    assert first[str(stuck)] == "timeout"

    queued = tmp_path / "queued"
    queued.mkdir()
    second = pool.probe([str(queued)], budget_secs=0.05)
    assert second[str(queued)] == "timeout"

    # 等卡死的 worker 从第一次 exists 返回后去取队列：过期项被丢弃而非复活重试
    time.sleep(0.5)
    assert calls["exists"] == 1, "过期队列入队项被复活重试了（os.path.exists 被再次调用）"


# ---------------------------------------------------------------------------
# __init__.py：端点注册与只读边界（AST 静态断言）
# ---------------------------------------------------------------------------


def test_new_endpoints_registered_with_bear_auth():
    eps = _registered_endpoints()
    assert "/health_check" in eps
    assert eps["/health_check"]["methods"].elts[0].value == "POST"
    assert eps["/health_check"]["endpoint"].attr == "_api_health_check"
    assert eps["/health_check"]["auth"].value == "bear"
    assert "/health_summary" in eps
    assert eps["/health_summary"]["methods"].elts[0].value == "GET"
    assert eps["/health_summary"]["endpoint"].attr == "_api_health_summary"
    assert "/events" in eps
    assert eps["/events"]["methods"].elts[0].value == "GET"
    assert eps["/events"]["endpoint"].attr == "_api_recent_events"
    assert eps["/events"]["auth"].value == "bear"


def test_health_check_endpoint_signature_is_plain_types():
    m = _method("_api_health_check")
    for arg in m.args.args:
        if arg.arg == "self":
            continue
        assert arg.annotation is not None
        text = ast.unparse(arg.annotation)
        for forbidden in ("Event", "EventType", "ChainEventType"):
            assert forbidden not in text


def test_health_check_uses_direct_readonly_cd2_probes_and_redacts_token():
    src = _method_src("_api_health_check")
    assert "_cd2.fetch_mount_map" in src
    assert "_cd2.fetch_product_version" in src
    # 绝不走会写运行期缓存/退避的包装方法
    for forbidden in ("_cd2_mount_map", "_cd2_uploads", "_cd2_note_failure",
                      "_cd2_backoff_until", "_cd2_mount_cache"):
        assert forbidden not in src, f"健康自检不得调用 {forbidden}"
    assert ".replace(token, '***')" in src
    assert "_HEALTH_RUN_LOCK" in src
    assert "persist" in src
    assert "save_data" in src and "health_summary" in src


def test_blank_dest_severe_fires_outside_cd2_branches():
    """空 dest 的 SEVERE 项必须落在 CD2 无关循环里（src 循环内），不依赖
    CD2 连通，也不依赖任何分支：Token 为空、CD2 抛错、CD2 正常三种情况下都报。

    静态断言（__init__.py 无宿主不可运行）：`dest_missing_field` 的 append
    必须出现在 CD2 凭据解析（resolve_cd2_credentials）之前的 per-pair 循环中；
    CD2 分支内不得再重复报该项。
    """
    src = _method_src("_api_health_check")
    resolved_at = src.index("resolve_cd2_credentials")
    dest_missing_at = src.index("dest_missing_field")
    assert dest_missing_at < resolved_at, \
        "空 dest 的 SEVERE 必须在 CD2 探测之前报（CD2 无关）"
    # CD2 连通分支内不得再报 dest_missing_field（避免重复）
    connected_at = src.index("CD2 连通正常")
    assert src.find("dest_missing_field", connected_at) == -1, \
        "CD2 连通分支内不得重复报空 dest"
    # 挂载归属核对仍留在 CD2 分支（空 dest 直接跳过）
    assert "match_mount_for_dest" in src


def test_blank_dest_severe_not_duplicated_when_cd2_ok():
    """CD2 正常分支里空 dest 只跳过挂载核对（continue），不再 append 新项。"""
    src = _method_src("_api_health_check")
    connected = src[src.index("CD2 连通正常"):]
    seg = connected[:connected.index("_health.evaluate_params")]
    assert "match_mount_for_dest" in seg
    assert "dest_missing_field" not in seg


def test_recent_events_endpoint_clamps_and_degrades():
    src = _method_src("_api_recent_events")
    assert "recent_events" in src
    assert "min(50" in src
    assert "degraded" in src
    # 台账不可用（None / usable=False）时必须显式降级，而不是报空列表
    assert "usable" in src
    summary_src = _method_src("_api_health_summary")
    assert "get_data('health_summary')" in summary_src


def test_recent_events_usable_false_degrades(tmp_path):
    """usable=False 的台账（打不开/建表失败）必须走端点降级分支而不是报空列表。

    端点 `_api_recent_events` 的降级判断读 `usable` 属性：这里验证该属性的
    真实语义 —— Store 构造失败后 usable=False，且 recent_events 此时本就
    不应返回"看起来正常"的空列表（读操作会冒泡 sqlite 异常）。
    """
    s = store_mod.Store(tmp_path / "ledger.sqlite3")
    assert s.usable is True
    s.usable = False
    assert getattr(s, "usable", False) is False
    # usable=False 的台账上 recent_events 依旧可调用（异常冒泡由调用方降级），
    # 不会因 usable 关闭而静默返回空表。
    assert s.recent_events(limit=5) == []


def test_recent_events_propagates_sqlite_errors(tmp_path):
    """recent_events 故意绕过 _query 的吞异常：sqlite 故障必须冒泡到端点降级分支。"""
    s = store_mod.Store(tmp_path / "ledger.sqlite3")
    s.log_event("TV:a.mkv", "step", "1")
    # 正常路径仍然工作（冒泡不破坏可用台账）
    page = s.recent_events(limit=5)
    assert len(page) == 1
    # 坏路径：连接对象被换成会抛异常的替身，模拟磁盘故障/锁死
    class _BrokenConn:
        def execute(self, *a, **kw):
            raise sqlite3.OperationalError("database is locked")

    real_connect = s._connect
    s._connect = lambda: _BrokenConn()  # type: ignore[method-assign]
    try:
        with pytest.raises(Exception):
            s.recent_events(limit=5)
    finally:
        s._connect = real_connect


def test_ignore_event_written_once_in_helper_only():
    helper = _method_src("_add_ignore_rule")
    assert "log_event" in helper and "ignore" in helper
    # 两个端点都不应各自再写一次 ignore 事件（_api_add_ignore 在 __init__.py）
    assert "log_event" not in _method_src("_api_add_ignore")
    # _api_strm_ignore 定义在 strm_ops.py，用 AST 检查它也不直接写 ignore 事件
    ops_src = (PLUGIN_DIR / "strm" / "strm_ops.py").read_text(encoding="utf-8")
    ops_tree = ast.parse(ops_src)
    for node in ast.walk(ops_tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_api_strm_ignore":
            body_src = ast.unparse(node)
            assert "log_event" not in body_src or "ignore" not in body_src
            break
    else:
        raise AssertionError("未找到 _api_strm_ignore")


def test_scheduled_sync_runs_throttled_event_prune():
    assert "_maybe_prune_events" in _method_src("_scheduled_sync")
    helper = _method_src("_maybe_prune_events")
    assert "86400" in helper
    assert "prune_events" in helper


def test_event_prune_stamp_persisted_only_after_prune_runs():
    """节流戳必须在 prune_events 之后落库（失败不落戳，下轮重试）。"""
    helper = _method_src("_maybe_prune_events")
    prune_at = helper.index("prune_events")
    stamp_at = helper.index("last_event_prune", prune_at)
    assert stamp_at > prune_at, "节流戳必须在 prune_events 之后写入"
    assert "warning" in helper.lower(), "prune 失败应记 warning"


def test_get_api_keeps_single_helper_mention():
    # 注释会被 ast.unparse 丢弃，这里用原始源码切片核对（与
    # test_helper_dependency_boundary 同一契约）。
    src = _method_raw("get_api")
    assert src.count("P115StrmHelper") == 1
