"""
看板流转链路、分级异常汇总、过滤跳转与健康自检摘要卡的契约测试。

不依赖 MoviePilot 后端：静态断言 + Node 执行纯函数。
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
    pytest.skip("Page.vue 未找到")


PAGE = _page_source()
TEMPLATE = PAGE[PAGE.find("<template>"):PAGE.rfind("</template>")]
SCRIPT = PAGE[PAGE.find("<script setup>"):PAGE.find("</script>")]
NODE = shutil.which("node")


def _fn(name):
    m = re.search(rf"(?:async\s+)?function\s+{re.escape(name)}\s*\([^)]*\)\s*\{{", SCRIPT)
    assert m, f"未找到函数 {name}"
    start = m.end() - 1
    depth = 0
    for i in range(start, len(SCRIPT)):
        if SCRIPT[i] == "{":
            depth += 1
        elif SCRIPT[i] == "}":
            depth -= 1
            if depth == 0:
                return SCRIPT[m.start():i + 1]
    raise AssertionError(name)


def test_five_flow_stages_present_and_done_not_clickable():
    for label in ("冷却缓冲中", "冷却就绪待传", "上传与对账", "观察确认中", "已完成（累计）"):
        assert label in TEMPLATE, f"流转链路缺少 {label}"
    # 已完成卡片不带 @click
    m = re.search(r'<div class="flow-stage[^"]*flow-stage-done[^"]*"[^>]*>', TEMPLATE)
    assert m, "未找到已完成阶段卡"
    assert "@click" not in m.group(0)
    assert "不逐条列出" in TEMPLATE
    # 上传与对账空闲时显示空闲而非编造数字
    assert "当前无正在执行的同步批次" in TEMPLATE
    assert "'空闲'" in TEMPLATE or '"空闲"' in TEMPLATE


def test_flow_strip_is_mobile_safe():
    style = PAGE[PAGE.find("<style"):]
    m = re.search(r"\.flow-strip\s*\{([^}]*)\}", style, re.S)
    assert m, "缺少 .flow-strip 样式"
    assert "overflow-x: auto" in m.group(1) or "grid-template-columns" in m.group(1)


def test_tab_state_query_and_filter_helpers_in_node():
    if not NODE:
        pytest.skip("无 node")
    fn = _fn("tabStateQuery")
    js = fn + r"""
const assertOk = (c, m) => { if (!c) throw new Error(m); };
assertOk(tabStateQuery('queue', '', '') === 'cooling,ready', 'queue default');
assertOk(tabStateQuery('queue', 'cooling', '') === 'cooling', 'queue cooling');
assertOk(tabStateQuery('queue', 'ready', '') === 'ready', 'queue ready');
assertOk(tabStateQuery('failed', '', '') === '', 'failed default');
assertOk(tabStateQuery('failed', '', 'broken') === 'broken', 'failed broken');
assertOk(tabStateQuery('failed', '', 'watching') === 'watching', 'failed watching');
assertOk(tabStateQuery('failed', '', 'strm') === 'suspect', 'failed strm -> suspect');
console.log('TAB_STATE_OK');
"""
    proc = subprocess.run([NODE, "-e", js], capture_output=True, text=True, timeout=20)
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert "TAB_STATE_OK" in proc.stdout


def test_fetch_tab_items_clears_unrequested_buckets():
    body = _fn("fetchTabItems")
    for bucket in ("failedPageData.value = { items: [], total: 0",
                   "watchingPageData.value = { items: [], total: 0",
                   "strmPageData.value = { items: [], total: 0"):
        assert bucket in body, f"fetchTabItems 缺少清空分桶：{bucket}"
    assert "tabStateQuery('queue'" in body
    assert "tabStateQuery('failed'" in body
    assert "FLOW_FILTERS[filtered]?.sections" in body, "sections 门控应取 FLOW_FILTERS"


def test_go_to_page_honors_active_filter():
    body = _fn("goToPage")
    assert "tabStateQuery('queue'" in body
    assert "failedStateFilter.value" in body
    assert "fetchItemsPage('cooling,ready'" not in body


def test_failed_sub_blocks_gated_by_filter():
    # 门控从 FLOW_FILTERS.sections 取，不再在模板里各自写字符串对。
    for gate in ("failedBrokenVisible", "failedStrmVisible", "failedWatchingVisible"):
        assert gate in SCRIPT, f"缺少区块门控 computed：{gate}"
        assert gate in TEMPLATE, f"模板未使用门控 computed：{gate}"
    assert "FLOW_FILTERS[failedStateFilter.value]?.sections" in SCRIPT
    assert "failedStateFilter === '' || failedStateFilter === 'broken'" not in TEMPLATE


def test_flow_filters_map_is_the_single_mapping():
    """goFlow / 取数 / 门控全部从 FLOW_FILTERS 读，映射只在一处。"""
    assert "const FLOW_FILTERS = {" in SCRIPT
    for key in ("cooling", "ready", "broken", "strm", "watching"):
        assert f"{key}: {{" in SCRIPT, f"FLOW_FILTERS 缺少条目 {key}"
    assert "cooling: { tab: 'queue', label: '冷却缓冲中', query: 'cooling'" in SCRIPT
    assert "ready: { tab: 'queue', label: '冷却就绪待传', query: 'ready'" in SCRIPT
    assert "broken: { tab: 'failed', label: '对账异常', query: 'broken', sections: ['broken']" in SCRIPT
    assert "strm: { tab: 'failed', label: 'strm 疑似异常', query: 'suspect', sections: ['strm']" in SCRIPT
    assert "watching: { tab: 'failed', label: '观察确认中', query: 'watching', sections: ['watching']" in SCRIPT
    go_flow = _fn("goFlow")
    assert "const spec = FLOW_FILTERS[kind]" in go_flow
    assert "spec.tab" in go_flow and "spec.query" in go_flow
    assert "spec.tab === 'queue' ? spec.query : ''" in go_flow
    assert "spec.tab === 'failed' ? spec.query : ''" in go_flow


def test_manual_tab_click_clears_filters():
    body = _fn("onManualTabClick")
    assert "queueStateFilter.value = ''" in body
    assert "failedStateFilter.value = ''" in body
    assert "@click=\"onManualTabClick\"" in TEMPLATE
    clear = _fn("clearFlowFilter")
    assert "queueStateFilter.value = ''" in clear and "failedStateFilter.value = ''" in clear
    assert "flowFilterLabel" in TEMPLATE


def test_pending_cleanup_entry_clears_flow_filters():
    """切到待清理标签前清掉流转过滤，避免过滤芯片指向一个不生效的过滤。"""
    body = _fn("goPendingCleanup")
    assert "queueStateFilter.value = ''" in body
    assert "failedStateFilter.value = ''" in body
    assert "currentTab.value = 'pending_cleanup'" in body
    assert body.index("failedStateFilter.value = ''") < body.index("currentTab.value = 'pending_cleanup'")


def test_health_display_helpers_imported_from_shared_module():
    """整体色/标签/检查时间来自共享模块，Page.vue 不再保留本地副本。"""
    assert ("import { overallChipColor, overallChipLabel, formatCheckedTime } "
            "from '../healthDisplay.js'") in SCRIPT
    for fn in ("overallChipColor", "overallChipLabel", "formatCheckedTime"):
        assert f"function {fn}(" not in SCRIPT, f"Page.vue 仍保留 {fn} 的本地副本"
        assert fn in TEMPLATE, f"模板仍应使用 {fn}"
    shared = next((p / "plugins.v3" / "rsync115sync" / "src" / "healthDisplay.js"
                   for p in Path(__file__).resolve().parents
                   if (p / "plugins.v3" / "rsync115sync" / "src" / "healthDisplay.js").is_file()),
                  None)
    assert shared is not None, "缺少共享模块 src/healthDisplay.js"


def test_health_summary_card_and_buttons():
    assert "健康自检" in TEMPLATE
    assert "healthSummary" in TEMPLATE
    assert "runHealthCheckFromDashboard" in TEMPLATE
    assert "function loadHealthSummary" in SCRIPT
    fn = _fn("runHealthCheckFromDashboard")
    assert "persist: true" in fn
    assert "health_check" in fn
    assert "notifySwitch" in TEMPLATE
    mount = PAGE[PAGE.index("onMounted("):]
    assert "loadHealthSummary()" in mount


def test_exception_summary_and_cd2_independent_line():
    assert "exceptionSummaryItems" in TEMPLATE
    assert "exceptionSummaryHasWarning" in TEMPLATE
    # CD2 状态提示不再嵌在 watchingCount 块内（既有测试也会检查）
    idx = TEMPLATE.find("cd2_query_enabled")
    assert idx > 0
    assert "statusData.cd2_query_enabled && statusData.cd2_token_set" in TEMPLATE
    # Webhook 契约保留
    assert 'v-if="webhookVisible"' in TEMPLATE
    # 异常汇总包含可点击跳转（对账异常 / strm 疑似）
    cond = SCRIPT[SCRIPT.index("const exceptionSummaryItems"):SCRIPT.index("const exceptionSummaryHasWarning")]
    assert "goFlow('broken')" in cond and "goFlow('strm')" in cond


def test_external_generator_hides_helper_warning_in_summary():
    # 汇总区通过 helperHealthWarning 展示助手告警；该 computed 的告警源由后端按生成方式决定
    cond = SCRIPT[SCRIPT.index("const exceptionSummaryItems"):SCRIPT.index("const exceptionSummaryHasWarning")]
    assert "helperHealthWarning" in cond
    assert "helperHealthReason" in cond
