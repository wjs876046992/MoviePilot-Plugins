"""
台账替身（LedgerMapping）契约测试：dict 语义必须与改造前逐项一致。

The ledger-backed mapping must behave like a plain dict for every idiom the
codebase already uses — including the four that are easy to get subtly wrong
(`pop(k, None)`, `in`, `items()` inside a loop, `sorted(items, key=x[1])`).

**为什么需要这组测试**：本批改造把约 175 处读写点指向了替身，而**一处都没改**。
这意味着替身的行为差异会以"某个分支的静默错误"形式暴露 —— 例如
`pop(k, None)` 若抛 KeyError，用户看到的是"点删除时后台报错"，
而不是任何与存储有关的提示。
"""

import importlib
import importlib.util
from pathlib import Path

import pytest


def _load_store_module():
    """有宿主走 app.plugins 命名空间；无宿主（--noconftest）按文件路径加载纯模块。"""
    try:
        return importlib.import_module("app.plugins.rsync115sync.core.store")
    except Exception:
        for parent in Path(__file__).resolve().parents:
            cand = parent / "plugins.v3" / "rsync115sync" / "store.py"
            if cand.is_file():
                spec = importlib.util.spec_from_file_location("_rsync115sync_store_mapping_test", cand)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                return mod
        raise


_store_mod = _load_store_module()
STATUS_CANDIDATE = _store_mod.STATUS_CANDIDATE
STATUS_PENDING_VERIFY = _store_mod.STATUS_PENDING_VERIFY
STATUS_SUSPECT = _store_mod.STATUS_SUSPECT
LedgerFieldMap = _store_mod.LedgerFieldMap
LedgerMapping = _store_mod.LedgerMapping
Store = _store_mod.Store


def _mk(tmp_path, status=STATUS_CANDIDATE, **kw):
    ledger = Store(tmp_path / "ledger.sqlite3")
    return ledger, LedgerMapping(ledger, status, **kw)


# --------------------------------------------------------------------------
# 逐项对齐 dict 语义
# --------------------------------------------------------------------------

def test_scalar_set_and_get(tmp_path):
    """`q[key] = ts` / `q[key]` —— 冷却队列的用法（值是裸时间戳）。"""
    _, q = _mk(tmp_path)
    q["TV:a.mkv"] = 1000.0
    assert q["TV:a.mkv"] == 1000.0


def test_dict_value_roundtrip(tmp_path):
    """`s[key] = {..}` / `s[key]["ts"]` —— 疑似清单的用法（值是字典）。"""
    _, s = _mk(tmp_path, STATUS_SUSPECT, ts_field="verified_at")
    s["TV:a.mkv"] = {"ts": 5.0}
    assert isinstance(s["TV:a.mkv"], dict)
    assert s["TV:a.mkv"]["ts"] == 5.0


def test_missing_key_raises_keyerror(tmp_path):
    _, q = _mk(tmp_path)
    with pytest.raises(KeyError):
        _ = q["不存在"]


def test_pop_with_default_never_raises(tmp_path):
    """
    `pop(k, None)` 必须永不抛 —— 全仓大量使用（清理路径）。

    默认的 MutableMapping.pop 实现会走 `__getitem__`（对缺失键抛 KeyError），
    所以这里必须自己实现。第一版没写，`pop` 一调用就炸。
    """
    _, q = _mk(tmp_path)
    assert q.pop("不存在", None) is None
    q["k"] = 1.0
    assert q.pop("k", None) == 1.0


def test_pop_without_default_raises(tmp_path):
    """`pop(k)` 对缺失键应抛 KeyError（与 dict 一致）。"""
    _, q = _mk(tmp_path)
    with pytest.raises(KeyError):
        q.pop("不存在")


def test_contains_len_iter_items_keys_values(tmp_path):
    _, q = _mk(tmp_path)
    q["a"] = 1.0
    q["b"] = 2.0
    assert "a" in q and "z" not in q
    assert len(q) == 2
    assert set(iter(q)) == {"a", "b"}
    assert sorted(q.keys()) == ["a", "b"]
    assert sorted(q.values()) == [1.0, 2.0]
    assert sorted(q.items()) == [("a", 1.0), ("b", 2.0)]


def test_iteration_while_mutating_is_safe_when_snapshotted(tmp_path):
    """
    代码里到处写 `for k in list(q.keys()): q.pop(k)`。
    `list()` 快照后修改必须安全（dict 也如此）。
    """
    _, q = _mk(tmp_path)
    for i in range(3):
        q[f"k{i}"] = float(i)
    for k in list(q.keys()):
        q.pop(k, None)
    assert len(q) == 0


def test_update_and_setdefault(tmp_path):
    _, q = _mk(tmp_path)
    q.update({"a": 1.0, "b": 2.0})
    assert len(q) == 2
    assert q.setdefault("a", 9.0) == 1.0        # 已存在 → 不改
    assert q.setdefault("c", 3.0) == 3.0        # 不存在 → 写入
    assert q["c"] == 3.0


def test_clear_only_affects_own_status(tmp_path):
    """
    `clear()` 只清本状态的行 —— 台账是共享表，清错会把别的状态一起删掉。
    """
    ledger, cand = _mk(tmp_path, STATUS_CANDIDATE)
    watch = LedgerMapping(ledger, STATUS_PENDING_VERIFY, ts_field="enqueued_at")
    cand["c1"] = 1.0
    watch["w1"] = 1.0
    cand.clear()
    assert len(cand) == 0
    assert list(watch.keys()) == ["w1"], "clear 误删了其它状态的条目"
    assert len(ledger.by_status(STATUS_PENDING_VERIFY)) == 1


# --------------------------------------------------------------------------
# 持久化与跨实例
# --------------------------------------------------------------------------

def test_writes_reach_sqlite_immediately(tmp_path):
    """写穿：赋值后台账里就该有（不是等退出时才落盘）。"""
    ledger, q = _mk(tmp_path)
    q["TV:a.mkv"] = 123.0
    rows = ledger.by_status(STATUS_CANDIDATE)
    assert len(rows) == 1 and rows[0]["key"] == "TV:a.mkv"


def test_new_instance_reloads_from_ledger(tmp_path):
    """重启（新实例）后从台账恢复 —— 这是本批改造的目的。"""
    ledger, q = _mk(tmp_path)
    q["TV:a.mkv"] = 777.0
    q2 = LedgerMapping(ledger, STATUS_CANDIDATE, ts_field="enqueued_at")
    assert q2["TV:a.mkv"] == 777.0


def test_delete_removes_from_both_cache_and_ledger(tmp_path):
    ledger, q = _mk(tmp_path)
    q["TV:a.mkv"] = 1.0
    del q["TV:a.mkv"]
    assert "TV:a.mkv" not in q
    assert ledger.get("TV:a.mkv") is None


def test_extra_fields_roundtrip_for_suspects(tmp_path):
    """疑似条目的 `origin` 必须能带过一轮存取（台账里它是一列，不是 JSON blob）。"""
    ledger, s = _mk(tmp_path, STATUS_SUSPECT, ts_field="verified_at",
                    extra_from_value={"origin": "origin"})
    s["TV:a.mkv"] = {"ts": 1.0, "origin": "watch"}
    s2 = LedgerMapping(ledger, STATUS_SUSPECT, ts_field="verified_at",
                       extra_from_value={"origin": "origin"})
    assert s2["TV:a.mkv"]["origin"] == "watch"


def test_unknown_fields_in_value_are_ignored(tmp_path):
    """
    台账是强 schema：调用方塞进来的未知键**忽略**而不是报错。
    旧代码向疑似条目写过 `force` / `clock` 之类，不能因此崩。
    """
    _, s = _mk(tmp_path, STATUS_SUSPECT, ts_field="verified_at",
               extra_from_value={"origin": "origin"})
    s["TV:a.mkv"] = {"ts": 1.0, "origin": "scan", "某个未来的键": "x"}
    assert s["TV:a.mkv"]["origin"] == "scan"


def test_missing_enqueued_at_gets_current_time(tmp_path):
    """
    `q[k] = ts` 之外的写路径（例如 dict 值里没有时间戳）必须补齐当前时刻 ——
    否则该行没有计时基准，"到期没到期"永远算不出来。
    """
    ledger, q = _mk(tmp_path)
    q["TV:a.mkv"] = {}          # 空字典，没有时间字段
    row = ledger.get("TV:a.mkv")
    assert row["enqueued_at"] is not None


# --------------------------------------------------------------------------
# 降级：台账不可用时不得崩
# --------------------------------------------------------------------------

def test_mapping_degrades_without_ledger(tmp_path):
    """
    台账打不开时，替身仍要有 dict 行为（内存态）—— 不然整个插件都用不了。
    """
    bad = tmp_path / "dir"
    bad.mkdir()
    ledger = Store(bad)
    assert ledger.usable is False
    q = LedgerMapping(ledger, STATUS_CANDIDATE, ts_field="enqueued_at")
    q["a"] = 1.0                # 不得抛
    assert q["a"] == 1.0
    assert q.pop("a", None) == 1.0


# --------------------------------------------------------------------------
# LedgerFieldMap：与 status 正交的「列视图」
# --------------------------------------------------------------------------

def test_field_map_reads_and_writes_a_single_column(tmp_path):
    """
    列视图只碰它对应的那一列，**不动 status，也不动同行其它字段**。

    这是它存在的全部理由：`gen_requested_at`（补生成标记）与 status 是正交的
    —— 一个文件可以既在冷却队列、又被补生成过。用整行 upsert 去写它就必须
    连 status 一起写，而调用方（`_strm_gen_requested.pop(key)` 这种）压根不知道
    当前 status 是什么。
    """
    ledger = Store(tmp_path / "ledger.sqlite3")
    ledger.upsert("TV:a.mkv", STATUS_SUSPECT, enqueued_at=1.0)

    fm = LedgerFieldMap(ledger, "gen_requested_at")
    fm["TV:a.mkv"] = 123.0

    row = ledger.get("TV:a.mkv")
    assert row["gen_requested_at"] == 123.0
    assert row["status"] == STATUS_SUSPECT, "写标记不得改动 status"
    assert row["enqueued_at"] == 1.0, "写标记不得改动同行其它字段"


def test_field_map_pop_clears_the_column(tmp_path):
    """
    `pop` 必须把列置回 **NULL**，而不是留着一个旧值。

    ⚠️ 这条是 `Store.clear_field` 存在的理由：`upsert` 用
    `COALESCE(excluded.x, files.x)` 表达「没传的字段就别动」，
    于是**没有任何办法**通过它写入 NULL —— 清空一个正交字段必须走
    `clear_field`。少了它，"撤销补生成标记"会变成一个静默的空操作。
    """
    ledger = Store(tmp_path / "ledger.sqlite3")
    ledger.upsert("TV:a.mkv", STATUS_SUSPECT, gen_requested_at=5.0)
    fm = LedgerFieldMap(ledger, "gen_requested_at")

    assert fm.pop("TV:a.mkv", None) == 5.0
    assert fm.pop("TV:a.mkv", None) is None, "pop 缺失键必须返回默认值而不是抛异常"
    assert ledger.get("TV:a.mkv")["gen_requested_at"] is None
    assert "TV:a.mkv" not in fm


def test_field_map_never_inserts_a_row(tmp_path):
    """
    给台账里不存在的 key 打标记是**空操作**，不得凭空 INSERT 一行。

    凭空插入的那一行没有 status —— 它既不在任何清单里、也不会被任何清理逻辑
    摘掉，是纯粹的幽灵记录。语义上"给一个已经不受跟踪的文件打补生成标记"
    也没有意义。
    """
    ledger = Store(tmp_path / "ledger.sqlite3")
    fm = LedgerFieldMap(ledger, "gen_requested_at")

    fm["从未跟踪过的文件"] = 9.0

    assert ledger.get("从未跟踪过的文件") is None
    assert len(ledger.by_status(STATUS_SUSPECT)) == 0


def test_field_map_reloads_from_ledger(tmp_path):
    """列视图与字典替身一样：真相源是台账，新实例能读回同一份内容。"""
    ledger = Store(tmp_path / "ledger.sqlite3")
    ledger.upsert("TV:a.mkv", STATUS_SUSPECT, gen_requested_at=7.0)

    assert LedgerFieldMap(ledger, "gen_requested_at")["TV:a.mkv"] == 7.0


# --------------------------------------------------------------------------
# 事件流水：替身是它唯一的写入口
# --------------------------------------------------------------------------

def test_mutation_logs_one_event(tmp_path):
    """
    状态变更必须在 `events` 表里留一条 —— 这是「这个文件经历过什么」可查的前提。

    ⚠️ 之所以测在**替身**这一层：`events` 表最初建好了却**没有任何生产者**
    （实机确认：一整轮入队 102 个文件 + 登记 91 个观察后，表里仍是 0 行）。
    一张建好却永远空的表比没有这张表更糟 —— 它占着"可以查"的承诺。
    写在这一层则不可能漏：所有状态变更都必须经过 `__setitem__`。
    """
    ledger = Store(tmp_path / "ledger.sqlite3")
    q = LedgerMapping(ledger, STATUS_CANDIDATE, events={"enqueued_at": "enqueue"})
    q["TV:a.mkv"] = 123.0

    events = ledger.events_of("TV:a.mkv")
    assert len(events) == 1
    assert events[0]["action"] == "enqueue"


def test_value_shape_selects_which_event(tmp_path):
    """
    写字典还是写标量，决定记哪条事件 —— 同一张表要能装下不同性质的状态变更。

    `_strm_suspects[k] = {..., "origin": "watch"}` 换算成 `suspect`，
    而 `_pending_queue[k] = ts` 换算成 `enqueue`。
    """
    ledger = Store(tmp_path / "ledger.sqlite3")
    q = LedgerMapping(ledger, STATUS_SUSPECT, ts_field="verified_at",
                      extra_from_value={"origin": "origin"},
                      events={"origin": "suspect", "verified_at": "enqueue"})
    q["TV:a.mkv"] = {"ts": 1.0, "origin": "watch"}

    assert [e["action"] for e in ledger.events_of("TV:a.mkv")] == ["suspect"]


def test_no_events_configured_logs_nothing(tmp_path):
    """没配 `events` 的替身不记流水（未绑台账的降级路径同理）。"""
    ledger = Store(tmp_path / "ledger.sqlite3")
    q = LedgerMapping(ledger, STATUS_CANDIDATE)
    q["TV:a.mkv"] = 123.0

    assert ledger.events_of("TV:a.mkv") == []
    assert q._ledger is ledger, "（确认它确实连着台账，只是没配事件映射）"


def test_departure_logs_a_dequeue_event(tmp_path):
    """
    离场也要留一条 —— 否则流水里只有"进"没有"出"，看起来像丢过数据。

    ⚠️ 它**答不出"为什么走"**（同步成功 / 被忽略 / 源端已删走的是同一个出口），
    那是调用方的语义，替身无从知道。但"什么时候走的"配上前后两条日志里的原因，
    就能把这个文件的一生串起来 —— 留个空洞反而更糟。
    """
    ledger = Store(tmp_path / "ledger.sqlite3")
    q = LedgerMapping(ledger, STATUS_CANDIDATE, events={"enqueued_at": "enqueue"})
    q["TV:a.mkv"] = 1.0
    q.pop("TV:a.mkv", None)

    events = ledger.events_of("TV:a.mkv")          # 新的在前
    assert [e["action"] for e in events] == ["dequeue", "enqueue"]
    assert events[0]["detail"] == STATUS_CANDIDATE, "detail 记的是从哪个队列走的"


def test_departure_of_unknown_key_logs_nothing(tmp_path):
    """
    `pop(缺失键, None)` 不得记流水 —— 它什么都没离开。

    ⚠️ 这条不是吹毛求疵：本插件到处在用 `q.pop(k, None)` 做"有就清掉"，
    若把"缺失"也记一条，流水会被噪声淹没（而那正是它要解决的问题）。
    """
    ledger = Store(tmp_path / "ledger.sqlite3")
    q = LedgerMapping(ledger, STATUS_CANDIDATE, events={"enqueued_at": "enqueue"})
    q.pop("从未存在过", None)

    assert ledger.events_of("从未存在过") == []
