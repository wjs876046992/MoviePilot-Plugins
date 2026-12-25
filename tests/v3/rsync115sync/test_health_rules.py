"""
健康自检纯规则引擎（health.py）的单元测试。

**不依赖 MoviePilot 后端**：health.py 只用标准库，按文件路径直接加载，
可用 `pytest --noconftest` 运行。
"""

import importlib.util
import re
from pathlib import Path

import pytest


def _load_health():
    for parent in Path(__file__).resolve().parents:
        p = parent / "plugins.v3" / "rsync115sync" / "health.py"
        if p.is_file():
            spec = importlib.util.spec_from_file_location("_rsync115sync_health_test", p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    raise RuntimeError("health.py not found")


health = _load_health()


def _base_config(**over):
    cfg = {
        "enabled": True,
        "listen_transfer": True,
        "source_scan_enabled": True,
        "source_scan_cron": "*/30 * * * *",
        "notify": True,
        "delay_hours": 4.0,
        "cron": "0 */2 * * *",
        "sync_pairs": [],
        "rate_limit_enabled": True,
        "upload_batch_size": 200,
        "upload_max_per_window": 500,
        "upload_window_secs": 1800,
        "backoff_secs": 3600,
        "force_cooldown_days": 7,
        "auto_retry_enabled": False,
        "auto_retry_limit": 3,
        "strm_check_enabled": True,
        "strm_grace_minutes": 5,
        "rsync_timeout": 600,
        "task_timeout": 3600,
    }
    cfg.update(over)
    return cfg


def _pair(**over):
    p = {
        "name": "TV",
        "src": "/vol/tv",
        "dest": "/CloudNAS/115/TV",
        "strm_dir": "/vol/strm/TV",
        "pan_dir": "/HomeTheater/TV",
        "all_ext": False,
        "cleanup_source": False,
        "copy_sidecars": False,
    }
    p.update(over)
    return p


def _ids(items):
    return [it["id"] for it in items]


def _find(items, item_id):
    for it in items:
        if it["id"] == item_id:
            return it
    return None


# ---------------------------------------------------------------------------
# 预设
# ---------------------------------------------------------------------------


def test_preset_of_four_combinations():
    assert health.preset_of({"cleanup_source": False, "copy_sidecars": False}) == "keep"
    assert health.preset_of({"cleanup_source": False, "copy_sidecars": True}) == "sidecar"
    assert health.preset_of({"cleanup_source": True, "copy_sidecars": False}) == "staging"
    assert health.preset_of({"cleanup_source": True, "copy_sidecars": True}) == "custom"


def test_preset_changes_only_two_switches():
    for key in ("keep", "sidecar", "staging"):
        changes = health.preset_changes(key)
        assert set(changes) == {"cleanup_source", "copy_sidecars"}
    assert health.preset_changes("keep") == {"cleanup_source": False, "copy_sidecars": False}
    assert health.preset_changes("sidecar") == {"cleanup_source": False, "copy_sidecars": True}
    assert health.preset_changes("staging") == {"cleanup_source": True, "copy_sidecars": False}
    assert health.preset_changes("custom") is None
    assert health.preset_changes("bogus") is None


def test_ae1_mixed_pair_is_custom():
    pair = {"cleanup_source": True, "copy_sidecars": True}
    assert health.preset_of(pair) == "custom"


# ---------------------------------------------------------------------------
# 映射级规则
# ---------------------------------------------------------------------------


def test_cleanup_without_strm_dir_is_severe_no_fix():
    items = health.evaluate_params(_base_config(), [_pair(cleanup_source=True, strm_dir="")])
    it = _find(items, "pair:0:cleanup_missing_strm_dir")
    assert it is not None
    assert it["level"] == health.LEVEL_SEVERE
    assert it["fix"] is None
    assert it["pair_index"] == 0


def test_cleanup_and_sidecar_both_on_is_notice_no_fix():
    items = health.evaluate_params(_base_config(), [_pair(cleanup_source=True, copy_sidecars=True)])
    it = _find(items, "pair:0:cleanup_and_sidecar")
    assert it is not None
    assert it["level"] == health.LEVEL_NOTICE
    assert it["fix"] is None


def test_sidecar_without_strm_dir_and_scan_disabled_are_notice_no_fix():
    items = health.evaluate_params(
        _base_config(source_scan_enabled=False),
        [_pair(copy_sidecars=True, strm_dir="")],
    )
    it1 = _find(items, "pair:0:sidecar_missing_strm_dir")
    it2 = _find(items, "pair:0:sidecar_scan_disabled")
    assert it1 is not None and it1["level"] == health.LEVEL_NOTICE and it1["fix"] is None
    assert it2 is not None and it2["level"] == health.LEVEL_NOTICE and it2["fix"] is None
    # 绝不自动打开 source_scan_enabled，也不自动改任何开关
    for it in items:
        if it["fix"]:
            assert it["fix"]["key"] not in ("source_scan_enabled", "copy_sidecars")


def test_sidecar_warnings_not_repeated_when_disabled():
    items = health.evaluate_params(
        _base_config(enabled=False, source_scan_enabled=False),
        [_pair(copy_sidecars=True, strm_dir="")],
    )
    assert "pair:0:sidecar_missing_strm_dir" not in _ids(items)
    assert "pair:0:sidecar_scan_disabled" not in _ids(items)


def test_strm_check_enabled_without_any_strm_dir_is_notice():
    items = health.evaluate_params(_base_config(strm_check_enabled=True), [_pair(strm_dir="")])
    it = _find(items, "global:strm_check_no_dir")
    assert it is not None
    assert it["level"] == health.LEVEL_NOTICE
    assert it["fix"] is None


# ---------------------------------------------------------------------------
# 数值规则
# ---------------------------------------------------------------------------


def test_delay_hours_ranges():
    assert _find(health.evaluate_params(_base_config(delay_hours=24)), "global:delay_hours_range") is None
    assert _find(health.evaluate_params(_base_config(delay_hours=12)), "global:delay_hours_range") is None
    items = health.evaluate_params(_base_config(delay_hours=0))
    it = _find(items, "global:delay_hours_range")
    assert it is not None and it["level"] == health.LEVEL_NOTICE
    assert it["fix"] == {"scope": "global", "key": "delay_hours", "value": 4}


def test_strm_grace_ranges():
    assert _find(health.evaluate_params(_base_config(strm_grace_minutes=45)), "global:strm_grace_range") is None
    items = health.evaluate_params(_base_config(strm_grace_minutes=1))
    it = _find(items, "global:strm_grace_range")
    assert it is not None and it["fix"] == {"scope": "global", "key": "strm_grace_minutes", "value": 30}


def test_auto_retry_limit_only_checked_when_enabled():
    assert _find(
        health.evaluate_params(_base_config(auto_retry_enabled=False, auto_retry_limit=9)),
        "global:auto_retry_limit_range",
    ) is None
    items = health.evaluate_params(_base_config(auto_retry_enabled=True, auto_retry_limit=9))
    it = _find(items, "global:auto_retry_limit_range")
    assert it is not None and it["fix"] == {"scope": "global", "key": "auto_retry_limit", "value": 3}


def test_upload_batch_gt_window_only_when_rate_limit_enabled():
    off = health.evaluate_params(
        _base_config(rate_limit_enabled=False, upload_batch_size=500, upload_max_per_window=100)
    )
    assert _find(off, "global:upload_batch_gt_window") is None
    assert _find(off, "global:upload_batch_range") is None

    on = health.evaluate_params(
        _base_config(rate_limit_enabled=True, upload_batch_size=500, upload_max_per_window=100)
    )
    it = _find(on, "global:upload_batch_gt_window")
    assert it is not None and it["level"] == health.LEVEL_NOTICE
    assert it["fix"] == {"scope": "global", "key": "upload_batch_size", "value": 100}


def test_upload_batch_out_of_range_but_under_window_is_notice_no_fix():
    items = health.evaluate_params(
        _base_config(rate_limit_enabled=True, upload_batch_size=300, upload_max_per_window=1000)
    )
    it = _find(items, "global:upload_batch_range")
    assert it is not None and it["level"] == health.LEVEL_NOTICE
    assert it["fix"] is None


def test_defaults_produce_no_param_items():
    items = health.evaluate_params(_base_config(), [_pair()])
    assert [it["id"] for it in items] == []


# ---------------------------------------------------------------------------
# Cron
# ---------------------------------------------------------------------------


def _cron_factory(expr):
    # 仅用于单测：拒绝明显非法写法
    if "BAD" in expr or len(expr.split()) != 5:
        raise ValueError("bad cron")
    return object()


def test_cron_valid_and_invalid():
    assert health.is_valid_cron("0 */2 * * *", _cron_factory) is True
    assert health.is_valid_cron("", _cron_factory) is False
    assert health.is_valid_cron("not a cron", _cron_factory) is False

    items = health.evaluate_params(_base_config(cron="BAD"), cron_factory=_cron_factory)
    it = _find(items, "cron_invalid")
    assert it is not None and it["level"] == health.LEVEL_SEVERE and it["fix"] is None


def test_source_scan_cron_severity_depends_on_scan_enabled():
    on = health.evaluate_params(
        _base_config(source_scan_enabled=True, source_scan_cron="BAD"), cron_factory=_cron_factory
    )
    it_on = _find(on, "source_scan_cron_invalid")
    assert it_on is not None and it_on["level"] == health.LEVEL_SEVERE

    off = health.evaluate_params(
        _base_config(source_scan_enabled=False, source_scan_cron="BAD"), cron_factory=_cron_factory
    )
    it_off = _find(off, "source_scan_cron_invalid")
    assert it_off is not None and it_off["level"] == health.LEVEL_NOTICE


# ---------------------------------------------------------------------------
# strm_dir 冲突
# ---------------------------------------------------------------------------


def test_shared_strm_dir_with_only_one_copying_is_not_conflict():
    pairs = [
        _pair(name="A", src="/vol/a", dest="/CloudNAS/115/a", strm_dir="/vol/strm/shared", copy_sidecars=True),
        _pair(name="B", src="/vol/b", dest="/CloudNAS/115/b", strm_dir="/vol/strm/shared", copy_sidecars=False),
    ]
    items = health.evaluate_params(_base_config(), pairs)
    assert not any("strm_dir" in i for i in _ids(items))


def test_shared_strm_dir_with_both_copying_is_severe():
    pairs = [
        _pair(name="A", src="/vol/a", dest="/CloudNAS/115/a", strm_dir="/vol/strm/shared", copy_sidecars=True),
        _pair(name="B", src="/vol/b", dest="/CloudNAS/115/b", strm_dir="/vol/strm/shared", copy_sidecars=True),
    ]
    items = health.evaluate_params(_base_config(), pairs)
    assert "pair:0:strm_dir_shared_copy" in _ids(items) or "pair:1:strm_dir_shared_copy" in _ids(items)
    assert all(
        it["level"] == health.LEVEL_SEVERE and it["fix"] is None
        for it in items if "strm_dir_shared_copy" in it["id"]
    )


def test_strm_dir_overlap_with_src_is_severe():
    pairs = [_pair(strm_dir="/vol/tv/strm")]
    items = health.evaluate_params(_base_config(), pairs)
    it = _find(items, "pair:0:strm_dir_overlap")
    assert it is not None and it["level"] == health.LEVEL_SEVERE and it["fix"] is None


def test_strm_dir_overlap_with_another_mapping_dest_is_severe():
    pairs = [
        _pair(name="A", src="/vol/a", dest="/CloudNAS/115/a", strm_dir="/vol/strm/A"),
        _pair(name="B", src="/vol/b", dest="/vol/strm/A/sub", strm_dir="/vol/strm/B"),
    ]
    items = health.evaluate_params(_base_config(), pairs)
    assert "pair:0:strm_dir_overlap" in _ids(items)


# ---------------------------------------------------------------------------
# 汇总与提示文案
# ---------------------------------------------------------------------------


def test_overall_level_rules():
    assert health.overall_level({}) == health.LEVEL_OK
    assert health.overall_level({"ok": 3}) == health.LEVEL_OK
    assert health.overall_level({"notice": 1}) == health.LEVEL_NOTICE
    assert health.overall_level({"unverified": 1}) == health.LEVEL_UNVERIFIED
    assert health.overall_level({"notice": 1, "unverified": 1}) == health.LEVEL_UNVERIFIED
    assert health.overall_level({"severe": 1, "unverified": 2}) == health.LEVEL_SEVERE


def test_param_hints_length_and_plain_text():
    assert health.PARAM_HINTS
    for key, text in health.PARAM_HINTS.items():
        compact = re.sub(r"\s+", "", text)
        assert len(compact) <= 45, f"{key} hint too long ({len(compact)}): {text}"
        assert "**" not in text and "`" not in text, f"{key} hint has markdown: {text}"


def test_health_module_has_no_host_imports():
    import ast

    tree = ast.parse(Path(health.__file__).read_text(encoding="utf-8"))
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module.split(".")[0])
    assert "app" not in names
    assert "fastapi" not in names
    assert "apscheduler" not in names
