"""
看板补传按钮请求方式修复与 Webhook / CD2 异常可见性（静态契约）。

**不依赖 MoviePilot 后端**：读源码做断言，可 `pytest --noconftest` 运行。
"""

import ast
import re
from pathlib import Path

import pytest


def _plugin_dir():
    for parent in Path(__file__).resolve().parents:
        cand = parent / "plugins.v3" / "rsync115sync"
        if (cand / "src" / "components" / "Page.vue").is_file():
            return cand
    pytest.skip("rsync115sync 源码目录未找到")


PLUGIN_DIR = _plugin_dir()
PAGE = (PLUGIN_DIR / "src" / "components" / "Page.vue").read_text(encoding="utf-8")
# 阶段 3 拆分后 /status 实现在 dashboard/status_api.py
STATUS_SRC = (PLUGIN_DIR / "dashboard" / "status_api.py").read_text(encoding="utf-8")


def _extract_function(src, name):
    """粗略取出 `async function name(...) { ... }` 或 `function name(...) { ... }` 体。"""
    m = re.search(rf"(?:async\s+)?function\s+{re.escape(name)}\s*\([^)]*\)\s*\{{", src)
    assert m, f"未找到函数 {name}"
    start = m.end() - 1
    depth = 0
    for i in range(start, len(src)):
        if src[i] == "{":
            depth += 1
        elif src[i] == "}":
            depth -= 1
            if depth == 0:
                return src[start:i + 1]
    raise AssertionError(f"函数 {name} 括号不闭合")


def _extract_computed(src, name):
    m = re.search(rf"const\s+{re.escape(name)}\s*=\s*computed\(", src)
    assert m, f"未找到 computed {name}"
    start = m.end() - 1  # 指向 computed( 的左括号
    depth = 0
    for i in range(start, len(src)):
        ch = src[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return src[start:i + 1]
    raise AssertionError(f"computed {name} 括号不闭合")


# ---------------------------------------------------------------------------
# 补传按钮 POST 修复（AE8）
# ---------------------------------------------------------------------------


def test_backfill_scan_uses_post_and_not_get():
    assert "props.api.post('plugin/Rsync115Sync/backfill_scan', {})" in PAGE
    assert "props.api.get('plugin/Rsync115Sync/backfill_scan')" not in PAGE


def test_scan_backfill_body_keeps_post_start_and_plain_confirm():
    body = _extract_function(PAGE, "scanBackfill")
    assert "backfill_start" in body and ".post(" in body
    assert "window.confirm" in body
    # 确认文案纯文本：不含 Markdown 语法
    m = re.search(r"window\.confirm\(\s*`(.*?)`", body, re.S)
    assert m, "未找到 window.confirm 模板字符串"
    text = m.group(1)
    assert "**" not in text and "`" not in text


def test_backfill_button_disabled_while_running_or_scanning():
    m = re.search(r"<v-btn[^>]*@click=\"scanBackfill\"[^>]*>", PAGE)
    assert m, "未找到补传存量媒体按钮"
    tag = m.group(0)
    assert ":disabled=" in tag
    assert "is_running" in tag or "backfillScanning" in tag


def test_scan_backfill_not_silent_when_running():
    body = _extract_function(PAGE, "scanBackfill")
    assert "statusData.value.is_running" in body
    assert "actionMsg.value" in body
    # 不再是一句静默 return
    assert not re.search(r"if\s*\(\s*statusData\.value\.is_running\s*\)\s*return\s*\n", body)


# ---------------------------------------------------------------------------
# Webhook / CD2 可见性（AE7）
# ---------------------------------------------------------------------------


def test_webhook_visible_covers_route_failed_and_unrecognized():
    cond = _extract_computed(PAGE, "webhookVisible")
    for token in ("received", "claimed", "rejected", "unrecognized", "route_failed"):
        assert token in cond, f"webhookVisible 缺少 {token} 条件"


def test_webhook_issue_active_gated_by_enabled_and_listen_transfer():
    cond = _extract_computed(PAGE, "webhookIssueActive")
    assert "enabled" in cond and "listen_transfer" in cond
    assert "rejected" in cond and "unrecognized" in cond and "route_failed" in cond


def test_webhook_panel_contract_still_present():
    # 既有 test_webhook_ingest 的模板契约
    assert 'v-if="webhookVisible"' in PAGE
    for field in ("webhookStat.received", "webhookStat.ingested", "webhookStat.claimed"):
        assert field in PAGE


def test_cd2_backoff_remaining_rendered_and_warning_items_exist():
    assert "cd2_backoff_remaining" in PAGE
    assert "backoff_count" in PAGE  # 既有累计退避展示保留
    cond = _extract_computed(PAGE, "cd2WarningItems")
    for token in ("cd2_query_enabled", "cd2_token_set", "cd2_last_error", "cd2_backoff_remaining"):
        assert token in cond


def test_status_endpoint_exposes_enabled_and_listen_transfer_with_getattr():
    tree = ast.parse(STATUS_SRC)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef))
    fn = next(m for m in cls.body if isinstance(m, ast.FunctionDef) and m.name == "_api_get_status")
    src = ast.unparse(fn)
    assert "'enabled'" in src and "'listen_transfer'" in src
    assert "getattr(self, '_enabled'" in src
    assert "getattr(self, '_listen_transfer'" in src
