"""
代码扫描报告安全小项的回归测试（无后端环境可运行）：
1. P0-1：挂载目录不可用时，backfill 的 key 不得被标记进 _backfill_done_keys，
   否则会被从补传队列移除，同时因 unsettled_keys 又不进失败清单 —— 两边同时丢失。
2. P1-2：临时 files-from 清单用 tempfile.mkstemp 原子创建（0600 唯一名），
   不再拼可预测的 /tmp/rsync_files_<秒>_<idx>.txt；写文件异常时清理临时文件。
3. P2-2：store.py 只在 _init_schema 设置 journal_mode=WAL（持久属性），
   每次连接不再重设；写失败有节流 warning 而非完全静默。
"""

import importlib.util
import logging
import sqlite3
import types
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parents[3] / "plugins.v3" / "rsync115sync"
INIT_SRC = (PLUGIN_DIR / "__init__.py").read_text(encoding="utf-8")
RUNNER_SRC = (PLUGIN_DIR / "sync" / "runner.py").read_text(encoding="utf-8")
# 阶段4后 `_execute_sync` 位于 sync/executor.py
EXECUTOR_SRC = (PLUGIN_DIR / "sync" / "executor.py").read_text(encoding="utf-8")


def _load_store_module():
    spec = importlib.util.spec_from_file_location("_rsync_store_audit_test", PLUGIN_DIR / "core" / "store.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _extract_not_audit_block() -> str:
    i = EXECUTOR_SRC.index("if not audit_valid:")
    j = EXECUTOR_SRC.index("\n                    continue", i)
    return EXECUTOR_SRC[i:j]


def test_backfill_unsettled_does_not_mark_backfill_done():
    import ast
    tree = ast.parse(EXECUTOR_SRC)
    found = False
    for node in ast.walk(tree):
        if not isinstance(node, ast.If):
            continue
        cond_src = ast.unparse(node.test)
        if cond_src != "not audit_valid":
            continue
        found = True
        body_src = "\n".join(ast.unparse(stmt) for stmt in node.body)
        assert "_backfill_done_keys" not in body_src, (
            "not audit_valid 分支不得往 _backfill_done_keys 里加 key，"
            "否则末尾推进逻辑会把未传输的补传文件从队列永久删掉"
        )
        assert "unsettled_keys.update" in body_src
    assert found, "未找到 if not audit_valid 分支"


def test_temp_list_file_uses_mkstemp_not_predictable_path():
    # 阶段1重构后，清单生命周期收进 sync/runner.py 的 RsyncRunner
    assert "tempfile.mkstemp(" in RUNNER_SRC
    assert '"/tmp/rsync_files_' not in RUNNER_SRC, "仍存在可预测的 /tmp 固定清单路径"
    i = RUNNER_SRC.index("fd, list_file = tempfile.mkstemp(")
    seg = RUNNER_SRC[i:i + 700]
    assert "os.fdopen(fd" in seg and "os.remove(list_file)" in seg


def test_store_sets_wal_only_at_init_and_synchronous_normal_per_conn(tmp_path):
    mod = _load_store_module()
    src = (PLUGIN_DIR / "core" / "store.py").read_text(encoding="utf-8")
    # _connect 中不再有 journal_mode 语句
    c_start = src.index("def _connect(self)")
    c_end = src.index("def _write(", c_start)
    import ast
    c_tree = ast.parse(src[c_start:c_end].split("\n", 1)[1].replace("\n    ", "\n") if False else "pass")
    # 用 AST 提取 _connect 内字符串常量，避免注释里的关键字误报
    full_tree = ast.parse(src)
    for node in ast.walk(full_tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_connect":
            strs = [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
            assert not any("journal_mode" in t for t in strs), "每次连接不应重设 journal_mode"
            assert any("synchronous=NORMAL" in t for t in strs)
    # 确认 _init_schema 里设置了 journal_mode=WAL
    init_strs = [
        n.value
        for node in full_tree.body
        for cls in [node]
        if isinstance(cls, ast.ClassDef)
        for m in cls.body
        if isinstance(m, ast.FunctionDef) and m.name == "_init_schema"
        for n in ast.walk(m)
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]
    assert any("journal_mode=WAL" in t for t in init_strs)

    # 行为验证：新建库 journal_mode 已是 wal，重连保持 wal 且 synchronous=NORMAL(1)
    db = tmp_path / "ledger.db"
    s = mod.Store(db)
    assert s.usable is True
    conn = s._connect()
    try:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        # synchronous=1 即 NORMAL
        assert conn.execute("PRAGMA synchronous").fetchone()[0] == 1
    finally:
        conn.close()
    conn2 = s._connect()
    try:
        assert conn2.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
    finally:
        conn2.close()


def test_store_write_failure_emits_throttled_warning(tmp_path, caplog, monkeypatch):
    mod = _load_store_module()
    # P2-2 后告警优先走宿主 logger（app.runtime.log.LoggerManager，不走标准库
    # logging 传播，caplog 抓不到）；有宿主时替换成可记录的桩验证宿主通道，
    # 无后端环境下退回标准库 logger，由 caplog 捕获。
    host_msgs = []
    host_patched = False
    try:
        import app.sdk.logging as host_logging
        monkeypatch.setattr(
            host_logging, "logger",
            types.SimpleNamespace(
                warning=lambda msg, *a, **kw: host_msgs.append(msg)),
            raising=False)
        host_patched = True
    except Exception:
        pass
    db = tmp_path / "ledger.db"
    s = mod.Store(db)
    s._last_write_warn_ts = 0.0  # 强制允许第一次告警
    # 关闭数据库文件所在目录写权限不可靠（root 下仍可读）；直接关掉底层连接工厂抛错
    orig_connect = s._connect

    def _boom():
        raise sqlite3.OperationalError("database is locked (simulated)")

    s._connect = _boom
    try:
        with caplog.at_level(logging.WARNING):
            assert s._write("UPDATE meta SET v='1' WHERE k='x'") is False
            assert s._write("UPDATE meta SET v='2' WHERE k='x'") is False  # 5 分钟窗口内第二次不重复告警
        if host_patched:
            warns = [m for m in host_msgs if "台账" in m]
        else:
            warns = [r.getMessage() for r in caplog.records
                     if r.levelno == logging.WARNING and "台账" in r.getMessage()]
        assert len(warns) == 1
        assert "database is locked" in warns[0]
    finally:
        s._connect = orig_connect


def test_temp_list_cleanup_has_finally_safety_net():
    """阶段1：清单清理由 RsyncRunner.run_with_files 的 finally 兜底（含异常路径）。"""
    import ast
    tree = ast.parse(RUNNER_SRC)
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "run_with_files")
    found = False
    for node in ast.walk(fn):
        if isinstance(node, ast.Try) and node.finalbody:
            fin_src = "\n".join(ast.unparse(s) for s in node.finalbody)
            if "os.remove(list_file)" in fin_src:
                found = True
    assert found, "RsyncRunner.run_with_files 的 finally 必须清理 list_file（异常路径不留残留）"
    # 主流程不再各自管理临时清单，避免出现第二份清理逻辑
    assert "tempfile.mkstemp(" not in INIT_SRC


def test_store_warn_prefers_host_logger_with_fallback():
    """P2-2：写失败告警懒解析宿主 logger，缺失时退回标准库（保持无后端可测）。"""
    import ast
    src = (PLUGIN_DIR / "core" / "store.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "_warn_write_failed")
    body = ast.unparse(fn)
    assert "from app.sdk.logging import logger" in body, "应优先尝试宿主 logger"
    assert "logging.getLogger('rsync115sync.store')" in body, "宿主缺失时须退回标准库 logger"
    # 模块导入期不得依赖宿主（否则无后端独立加载会失败）
    top_imports = [ast.unparse(n) for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    assert not any("app." in t for t in top_imports), "store.py 导入期不应依赖宿主 app.*"
