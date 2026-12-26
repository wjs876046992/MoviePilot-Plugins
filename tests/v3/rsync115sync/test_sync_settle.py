"""settle 纯判定的参数化单测（无后端）。"""
import importlib.util
import sys
from pathlib import Path

SETTLE_PATH = Path(__file__).resolve().parents[3] / "plugins.v3" / "rsync115sync" / "sync" / "settle.py"


def _load():
    spec = importlib.util.spec_from_file_location("_rsync_settle_test", SETTLE_PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_merge_round_failed_excludes_unsettled_cd2_ignored():
    m = _load()
    out = m.merge_round_failed(
        ["p:a", "p:b", "p:c"], ["p:d"],
        unsettled_keys={"p:b"}, cd2_blocked_keys={"p:c"},
        is_ignored=lambda k: k == "p:d")
    assert out == {"p:a": m.FAIL_MISSING}


def test_next_retry_count_only_retry_existing_enabled():
    m = _load()
    assert m.next_retry_count(mode="retry", is_new=False, prev_count=2, auto_retry_enabled=True) == 3
    assert m.next_retry_count(mode="retry", is_new=True, prev_count=2, auto_retry_enabled=True) == 2
    assert m.next_retry_count(mode="ready", is_new=False, prev_count=2, auto_retry_enabled=True) == 2
    assert m.next_retry_count(mode="retry", is_new=False, prev_count=2, auto_retry_enabled=False) == 2


def test_should_mark_exhausted_only_on_crossing_limit():
    m = _load()
    assert m.should_mark_exhausted(mode="retry", auto_retry_enabled=True,
                                   new_count=3, limit=3, prev_exhausted_at=None)
    assert not m.should_mark_exhausted(mode="retry", auto_retry_enabled=True,
                                       new_count=3, limit=3, prev_exhausted_at=123.0)
    assert not m.should_mark_exhausted(mode="ready", auto_retry_enabled=True,
                                       new_count=9, limit=3, prev_exhausted_at=None)


def test_compute_backfill_done_skips_done_and_cd2():
    m = _load()
    out = m.compute_backfill_done(pair_name="P", pair_files=["a", "b", "c"],
                                  done_keys={"P:a"}, cd2_blocked_keys={"P:b"})
    assert out == {"P:c"}


def test_was_audited_keys_and_force_pairs():
    m = _load()
    assert m.was_audited("P:a", audited_keys={"P:a"}, audited_pairs=set(), mode="ready")
    assert not m.was_audited("P:a", audited_keys=set(), audited_pairs=set(), mode="ready")
    assert m.was_audited("P:a", audited_keys=set(), audited_pairs={"P"}, mode="force")
    assert not m.was_audited("Q:a", audited_keys=set(), audited_pairs={"P"}, mode="force")
