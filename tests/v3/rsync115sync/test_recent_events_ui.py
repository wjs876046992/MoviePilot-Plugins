"""
看板「最近动态」只读列表的静态与纯逻辑契约。

**不依赖 MoviePilot 后端**：读 Page.vue 源码做静态断言；有 node 时执行抽出的
纯 JS 函数验证标签映射与去重合并，无 node 时跳过执行类断言。
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest


def _page_source():
    for parent in Path(__file__).resolve().parents:
        cand = parent / "plugins.v3" / "rsync115sync" / "src" / "components" / "Page.vue"
        if cand.is_file():
            return cand.read_text(encoding="utf-8")
    pytest.skip("rsync115sync Page.vue 未找到")


PAGE = _page_source()
NODE = shutil.which("node")


def _extract_function(src, name):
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
                return src[m.start():i + 1]
    raise AssertionError(f"函数 {name} 括号不闭合")


def test_page_calls_events_endpoint_with_limit_and_before_id():
    body = _extract_function(PAGE, "fetchRecentEvents")
    assert "plugin/Rsync115Sync/events?limit=20" in body
    assert "before_id=" in body
    assert "props.api.get(" in body


def test_recent_events_does_not_participate_in_status_polling():
    fetch_status = _extract_function(PAGE, "fetchStatus")
    assert "fetchRecentEvents" not in fetch_status
    assert "refreshRecentEvents" not in fetch_status
    mount = PAGE[PAGE.index("onMounted("):PAGE.index("onUnmounted(")]
    assert "fetchRecentEvents()" in mount


def test_action_labels_cover_known_actions_statically():
    block = PAGE[PAGE.index("const EVENT_ACTION_LABELS"):PAGE.index("const DEQUEUE_STATUS_LABELS")]
    for action in ("enqueue", "arm_watch", "suspect", "fail", "dequeue", "done", "cleaned", "ignore"):
        assert f"{action}:" in block, f"缺少动作标签 {action}"
    assert "function eventActionLabel" in PAGE
    assert "mergeRecentEvents" in PAGE


def test_recent_events_markup_is_readonly_and_wraps_long_keys():
    card = PAGE[PAGE.index("最近动态"):PAGE.index("</v-card>", PAGE.index("最近动态"))]
    assert "wrap-anywhere" in card
    # 只读：行内没有操作按钮（收起/刷新/加载更多在卡片级，不含逐条操作）
    row = card[card.index("v-for=\"ev in recentEvents\""):card.index("加载更多")]
    assert "<v-btn" not in row
    assert "v-for=\"ev in recentEvents\"" in card


@pytest.mark.skipif(not NODE, reason="本机无 node，跳过纯 JS 函数执行断言")
def test_action_label_and_merge_functions_execute_in_node():
    labels_src = PAGE[PAGE.index("const EVENT_ACTION_LABELS"):PAGE.index("function eventTimeLabel")]
    merge_src = _extract_function(PAGE, "mergeRecentEvents")
    script = labels_src + "\n" + merge_src + """
const assertFn = (cond, msg) => { if (!cond) throw new Error(msg); };
for (const a of ['enqueue','arm_watch','suspect','fail','done','cleaned','ignore']) {
  assertFn(eventActionLabel(a, '').length > 0, 'empty label for ' + a);
}
assertFn(eventActionLabel('dequeue', 'candidate') === '离开冷却队列', 'dequeue label');
assertFn(eventActionLabel('unknown_action', '').includes('unknown_action'), 'fallback label');
const merged = mergeRecentEvents([{id: 2}, {id: 1}], [{id: 3}, {id: 2}]);
assertFn(JSON.stringify(merged.map(e => e.id)) === '[2,1,3]', 'merge order/dedupe');
console.log('OK');
"""
    proc = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=20)
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert "OK" in proc.stdout
