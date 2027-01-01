"""
种子删除失败通知与看板事件标签测试（无后端）。

**不依赖 MoviePilot 后端**：用最小桩加载 ops/notify.py，读 Page.vue 做静态断言。
"""

import importlib
import importlib.util
import os
import re
import sys
import types
from pathlib import Path


def _plugin_dir() -> Path:
    for parent in Path(__file__).resolve().parents:
        p = parent / "plugins.v3" / "rsync115sync"
        if (p / "ops" / "notify.py").is_file():
            return p
    raise RuntimeError("plugin dir not found")


_PLUGIN = _plugin_dir()


def _page_source():
    return (_PLUGIN / "src" / "components" / "Page.vue").read_text(encoding="utf-8")


def _labels_block(src):
    m = re.search(r"const EVENT_ACTION_LABELS = \{(.*?)\n\}", src, re.S)
    assert m, "未找到 EVENT_ACTION_LABELS"
    return m.group(1)


def test_page_event_labels_include_torrent_actions_and_keep_existing():
    block = _labels_block(_page_source())
    assert "torrent_deleted: '种子已删除'" in block
    assert "torrent_delete_failed: '种子删除失败'" in block
    for action in ("enqueue", "arm_watch", "suspect", "fail", "dequeue", "done", "cleaned", "ignore"):
        assert f"{action}:" in block


def _load_notify():
    """构造最小桩环境加载 NotifyMixin。"""
    for name in ("app", "app.sdk", "app.sdk.events", "app.sdk.logging"):
        if name not in sys.modules:
            sys.modules[name] = types.ModuleType(name)
    if not hasattr(sys.modules["app.sdk.events"], "Event"):
        sys.modules["app.sdk.events"].Event = object
    if not hasattr(sys.modules["app.sdk.logging"], "logger"):
        sys.modules["app.sdk.logging"].logger = types.SimpleNamespace(
            info=lambda *a, **kw: None, debug=lambda *a, **kw: None,
            warning=lambda *a, **kw: None, error=lambda *a, **kw: None)

    pkg_name = "_rp_torrent_notify_test"
    if pkg_name not in sys.modules:
        pkg = types.ModuleType(pkg_name)
        pkg.__path__ = [str(_PLUGIN)]
        sys.modules[pkg_name] = pkg
        for sub in ("ops", "core"):
            m = types.ModuleType(f"{pkg_name}.{sub}")
            m.__path__ = [str(_PLUGIN / sub)]
            sys.modules[f"{pkg_name}.{sub}"] = m
        commands = types.ModuleType(f"{pkg_name}.ops.commands")
        commands._message_type_cls = lambda: types.SimpleNamespace(Plugin="plugin")
        sys.modules[f"{pkg_name}.ops.commands"] = commands
        constants = types.ModuleType(f"{pkg_name}.core.constants")
        constants.MAX_LOGGED_PATHS = 10
        sys.modules[f"{pkg_name}.core.constants"] = constants
        spec = importlib.util.spec_from_file_location(
            f"{pkg_name}.ops.notify", _PLUGIN / "ops" / "notify.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[f"{pkg_name}.ops.notify"] = mod
        spec.loader.exec_module(mod)
    return importlib.import_module(f"{pkg_name}.ops.notify").NotifyMixin


def _instance(notify_enabled=True):
    mixin = _load_notify()
    obj = mixin()
    obj._notify = notify_enabled
    sent = []
    obj.post_message = lambda **kw: sent.append(kw)
    return obj, sent


def test_first_failure_sends_plain_text_notification():
    obj, sent = _instance(True)
    obj._notify_torrent_delete_failed("电影", "Movie.2026", "abc12345", "下载器不可达")
    assert len(sent) == 1
    text = sent[0]["text"]
    assert "电影" in text
    assert "Movie.2026" in text
    assert "abc12345" in text
    assert "下载器不可达" in text
    assert "下一轮" in text
    assert "**" not in text and "`" not in text


def test_notify_disabled_sends_nothing():
    obj, sent = _instance(False)
    obj._notify_torrent_delete_failed("电影", "Movie", "abc12345", "boom")
    assert sent == []


def test_missing_message_type_skips_broadcast():
    obj, sent = _instance(True)
    obj._plugin_mtype = lambda: None
    obj._notify_torrent_delete_failed("电影", "Movie", "abc12345", "boom")
    assert sent == []
