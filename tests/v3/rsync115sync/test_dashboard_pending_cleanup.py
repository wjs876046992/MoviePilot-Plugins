"""
看板「待清理」标签的静态契约。

Static contract for the dashboard's read-only pending-cleanup tab.

## 守的是什么

- 独立标签页 + 独立分页状态 + 独立取数函数，不与其它标签共用页码；
- 列表只读：条目卡片内没有操作按钮（无「立即清理」「暂不清理」等）；
- 进入标签 / 手动刷新才请求 `/pending_cleanup`；轮询不请求（实时目录遍历
  不能每 5 秒跑一次）；
- 批量选择栏在待清理标签下隐藏，即使其它标签正处在选择模式。
"""

import os
import re


def _root() -> str:
    return os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))))


def _source() -> str:
    path = os.path.join(_root(), "plugins.v3", "rsync115sync",
                        "src", "components", "Page.vue")
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _template(src: str) -> str:
    return src[src.find("<template>"):src.rfind("</template>")]


def _tab_body(src: str, name: str) -> str:
    """取出某个标签区域（到下一个 `currentTab ===` 标记或模板末尾）。"""
    template = _template(src)
    marks = [(m.group(1), m.start()) for m in
             re.finditer(r"currentTab === '(\w+)'", template)]
    chunks = []
    for i, (tab, pos) in enumerate(marks):
        if tab != name:
            continue
        end = marks[i + 1][1] if i + 1 < len(marks) else len(template)
        chunks.append(template[pos:end])
    if not chunks:
        raise AssertionError(f"没找到 tab {name}")
    return "\n".join(chunks)


def test_pending_cleanup_tab_exists_with_count_and_icon():
    template = _template(_source())
    assert '<v-tab value="pending_cleanup">' in template
    assert "待清理 ({{ pendingCleanupTabCount }})" in template
    assert "pendingCleanupTabCount" in _source()


def test_pending_cleanup_tab_has_list_empty_state_and_pager():
    body = _tab_body(_source(), "pending_cleanup")
    assert "pendingCleanupPaged.slice" in body
    assert "pendingCleanupPaged.pages > 1" in body
    assert "当前没有待清理的文件" in body
    assert "pendingCleanupError" in body
    assert "pendingCleanupItems.length" in body
    for label in ("首页", "末页", "上一页", "下一页", "跳至"):
        assert label in body
    assert "goToPage('pending_cleanup'" in body
    assert "jumpInputs.pending_cleanup" in body


def test_pending_cleanup_list_is_read_only():
    """R6：条目卡片只展示，没有操作按钮；空态与说明不含手动清理入口。"""
    body = _tab_body(_source(), "pending_cleanup")
    assert "立即清理" not in body
    assert "暂不清理" not in body
    # 条目卡片（v-for 所在的那一块）内不得出现任何按钮/点击动作
    card_start = body.find("pendingCleanupPaged.slice")
    assert card_start > 0
    card_end = body.find("</div>", body.find("v-chip", card_start))
    row = body[card_start:card_end]
    assert "<v-btn" not in row, "待清理条目不应有操作按钮"
    assert "@click" not in row, "待清理条目不应有点击动作"


def test_pending_cleanup_rows_show_required_fields():
    """R4：展示映射、相对路径、所在目录、确认状态、原因与剩余时间。"""
    body = _tab_body(_source(), "pending_cleanup")
    assert "item.rel_path" in body
    assert "item.pair" in body
    assert "item.dir" in body
    assert "item.wait_seconds > 0" in body
    assert "已确认" in body
    assert "pendingCleanupStateLabel(item)" in body
    assert "pendingCleanupWaitText(item)" in body
    assert "pendingCleanupReasonText(item)" in body
    src = _source()
    assert "String(item?.reason || '')" in src
    assert "item?.wait_seconds" in src


def test_pending_cleanup_has_independent_page_state_and_pager():
    src = _source()
    assert "const pagePendingCleanup = ref(1)" in src
    assert "pending_cleanup: '1'" in src
    assert "const pendingCleanupPageData = ref({ items: [], total: 0, page: 1, pages: 1 })" in src
    assert ("const pendingCleanupPaged = computed(() => "
            "makePaged(pendingCleanupPageData, pagePendingCleanup))") in src
    # 不与其它标签共用 paged 字典分支
    paged_fn = src[src.find("const paged = computed"):src.find("const selectableItems")]
    assert "pending_cleanup" not in paged_fn


def test_pending_cleanup_fetch_only_on_tab_enter_and_manual_refresh():
    src = _source()
    assert "function fetchPendingCleanupPage()" in src
    assert "plugin/Rsync115Sync/pending_cleanup" in src
    assert "pendingCleanupError.value" in src
    assert ("else if (currentTab.value === 'pending_cleanup') {\n"
            "    if (!skipPendingCleanup) await fetchPendingCleanupPage()") in src
    assert "async function fetchTabItems(skipPendingCleanup = false)" in src
    # 状态轮询必须带 fromPoll，且只有显式 true 才跳过待清理取数
    assert "async function fetchStatus(fromPoll = false)" in src
    assert "await fetchTabItems(fromPoll === true)" in src
    assert src.count("setInterval(() => fetchStatus(true), pollMs)") == 2
    calls = re.findall(r"setInterval\(([^,]*),", src)
    assert calls and all(c.strip() == "() => fetchStatus(true)" for c in calls)
    assert "setInterval(fetchStatus," not in src


def test_pending_cleanup_go_to_page_branch():
    src = _source()
    assert "} else if (listKey === 'pending_cleanup') {\n    await fetchPendingCleanupPage()" in src


def test_batch_selection_ui_is_hidden_on_pending_cleanup_tab():
    src = _source()
    assert ("const batchTabsAllowed = computed(() => "
            "currentTab.value !== 'ignored' && currentTab.value !== 'pending_cleanup')") in src
    template = _template(src)
    assert 'v-if="batchTabsAllowed"' in template, "批量选择开关应受 batchTabsAllowed 约束"
    assert template.count("batchTabsAllowed") >= 4, (
        "批量选择开关、同步/删旧重传、忽略选中与批量辅助条在 pending_cleanup 下都必须隐藏")
