"""
冷却队列存在性检查的展示层缓存。

Cache for queue-entry source existence checks.

**为什么需要它**：`/status` 空闲每 30 秒、同步中每 5 秒轮询一次，每次都会走
`_count_queue` → `_queue_key_exists` 对队列里每个 key 做一次 `os.path.exists`；
`/rsync_status` 更是在同一次回复里经 `_count_queue` 与 `_pending_queue_entries`
把同一批 key 查两遍。队列有几百上千条且源目录在 SMB/NFS 上时，这些 stat 会
变成轮询的主要成本。本文件钉住缓存的三条契约：

1. TTL 内不重复 stat；
2. 过期后重新检查（不能变成永久缓存）；
3. 条目出队后其缓存被剔除（缓存不能随历史 key 无限增长）。

**不依赖 MoviePilot 后端**：只按文件路径加载 `paths.py` + `sync_ops.py`
（`app.sdk.logging` 缺失时装最小桩），可用 `pytest --noconftest` 直接跑。
"""

import importlib.util
import os
import sys
import types

_PLUGIN_DIR = os.path.abspath(os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))),
    "plugins.v3", "rsync115sync"))
_PKG = "rsync115sync_queue_cache_test_pkg"


def _load_sync_ops():
    """加载 sync_ops 子模块（不执行插件包 __init__，避免依赖完整宿主）。"""
    try:
        import app.sdk.logging  # noqa: F401
    except Exception:
        for name in ("app", "app.sdk", "app.sdk.logging"):
            if name not in sys.modules:
                sys.modules[name] = types.ModuleType(name)
        sys.modules["app"].__path__ = []
        sys.modules["app.sdk"].__path__ = []
        sys.modules["app.sdk.logging"].logger = types.SimpleNamespace(
            info=lambda *a, **kw: None, debug=lambda *a, **kw: None,
            warning=lambda *a, **kw: None, error=lambda *a, **kw: None)

    # 2026-12-30 重构后 sync_ops 位于 sync/ 子包且按 `..core` 相对导入，
    # 因此 fake 包必须镜像真实层级（core/ sync/ 两个子包路径），否则相对导入解析失败。
    pkg = types.ModuleType(_PKG)
    pkg.__path__ = [_PLUGIN_DIR]
    sys.modules[_PKG] = pkg
    for sub in ("core", "sync"):
        full = f"{_PKG}.{sub}"
        if full not in sys.modules:
            m = types.ModuleType(full)
            m.__path__ = [os.path.join(_PLUGIN_DIR, sub)]
            sys.modules[full] = m
    for name, sub in (("constants", "core"), ("paths", "core"), ("sync_ops", "sync")):
        full = f"{_PKG}.{sub}.{name}"
        if full in sys.modules:
            continue
        spec = importlib.util.spec_from_file_location(
            full, os.path.join(_PLUGIN_DIR, sub, f"{name}.py"))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[full] = mod
        spec.loader.exec_module(mod)
    return sys.modules[f"{_PKG}.sync.sync_ops"]


sync_ops = _load_sync_ops()


class _Plugin(sync_ops.SyncOpsMixin):
    """最小替身：只带队列计数真正读写的两个属性。"""

    def __init__(self, src, queue):
        self._sync_pairs = [{"name": "TV", "src": src}]
        self._pending_queue = dict(queue)


def _exists_counter(monkeypatch, *, existing=()):
    """把 os.path.exists 换成计数桩；只有 existing 里的路径返回 True。"""
    calls = []
    existing_set = set(existing)

    def fake(path):
        calls.append(path)
        return path in existing_set

    monkeypatch.setattr(sync_ops.os.path, "exists", fake)
    return calls


def test_repeated_checks_within_ttl_hit_cache(tmp_path, monkeypatch):
    """TTL 内重复统计不得重复 stat。"""
    src = str(tmp_path)
    target = os.path.join(src, "a.mkv")
    calls = _exists_counter(monkeypatch, existing={target})
    clock = [1000.0]
    monkeypatch.setattr(sync_ops.time, "time", lambda: clock[0])

    p = _Plugin(src, {"TV:a.mkv": 900.0})
    assert p._count_queue(1000.0, 3600.0) == (0, 1, 0)
    clock[0] += 10.0
    assert p._count_queue(1010.0, 3600.0) == (0, 1, 0)
    assert len(calls) == 1


def test_cache_expires_and_rechecks(tmp_path, monkeypatch):
    """超过 TTL 后必须重新检查，不能变成永久缓存。"""
    src = str(tmp_path)
    target = os.path.join(src, "a.mkv")
    calls = _exists_counter(monkeypatch, existing={target})
    clock = [1000.0]
    monkeypatch.setattr(sync_ops.time, "time", lambda: clock[0])

    p = _Plugin(src, {"TV:a.mkv": 900.0})
    assert p._queue_key_exists("TV:a.mkv") is True
    clock[0] += sync_ops._QUEUE_EXISTS_CACHE_TTL + 1.0
    assert p._queue_key_exists("TV:a.mkv") is True
    assert len(calls) == 2


def test_count_and_entries_share_one_probe(tmp_path, monkeypatch):
    """/rsync_status 的两步（计数 + 冷却明细）共用同一份缓存。"""
    src = str(tmp_path)
    target = os.path.join(src, "a.mkv")
    calls = _exists_counter(monkeypatch, existing={target})
    monkeypatch.setattr(sync_ops.time, "time", lambda: 1000.0)

    p = _Plugin(src, {"TV:a.mkv": 900.0})
    assert p._count_queue(1000.0, 3600.0) == (0, 1, 0)
    entries = p._pending_queue_entries(1000.0, 3600.0)
    assert [e["key"] for e in entries] == ["TV:a.mkv"]
    assert len(calls) == 1


def test_removed_queue_keys_are_pruned_from_cache(tmp_path, monkeypatch):
    """条目出队后其缓存被剔除，缓存大小受当前队列约束。"""
    src = str(tmp_path)
    _exists_counter(monkeypatch, existing=())
    monkeypatch.setattr(sync_ops.time, "time", lambda: 1000.0)

    queue = {f"TV:{i}.mkv": 900.0 for i in range(40)}
    p = _Plugin(src, queue)
    for key in queue:
        p._queue_key_exists(key)
    cache = p.__dict__["_queue_exists_cache"]
    assert len(cache) == 40

    p._pending_queue = {"TV:0.mkv": 900.0}
    p._queue_key_exists("TV:0.mkv")
    assert set(cache) == {"TV:0.mkv"}
