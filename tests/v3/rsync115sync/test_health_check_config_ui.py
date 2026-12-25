"""
健康自检前端结果面板、建议应用与保存预检状态机的契约测试。

不依赖 MoviePilot 后端：静态断言 + Node 实跑预检纯逻辑/桩流程。
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest


def _config_text():
    for parent in Path(__file__).resolve().parents:
        cand = parent / "plugins.v3" / "rsync115sync" / "src" / "components" / "Config.vue"
        if cand.is_file():
            return cand.read_text(encoding="utf-8")
    pytest.skip("Config.vue 未找到")


SRC = _config_text()
SCRIPT = SRC[SRC.find("<script setup>"):SRC.find("</script>")]
BODY = SRC[SRC.find("<template>"):SRC.rfind("</template>")]
NODE = shutil.which("node")


def _extract_fn(src, name, is_async=False):
    pat = rf"(?:async\s+)?function\s+{re.escape(name)}\s*\([^)]*\)\s*\{{"
    m = re.search(pat, src)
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
    raise AssertionError(name)


def test_save_preflight_guard_and_snapshot():
    body = _extract_fn(SCRIPT, "saveConfig", True)
    assert "saving.value || preflighting.value" in body
    assert "persist: false" in body
    assert "config: snapshot" in body
    # 预检失败不保存：错误提示 + preflighting=false + return，且无 _commitSave
    assert "preflighting.value = false" in body and "return" in body
    assert "_commitSave(snapshot, suffix)" in body


def test_save_anyway_uses_snapshot_and_apply_fixes_does_not_loop():
    anyway = _extract_fn(SCRIPT, "saveAnyway", True)
    assert "preflightSnapshot.value" in anyway
    assert "_commitSave(snapshot" in anyway

    apply_save = _extract_fn(SCRIPT, "applyFixesAndSave", True)
    assert "selectedFixIds" in apply_save
    assert "_payloadForBackend()" in apply_save
    assert "saveConfig" not in apply_save  # 不循环预检
    assert "preflightDialog.value = false" in apply_save

    btn = re.search(r"<v-btn[^>]*@click=\"applyFixesAndSave\"[^>]*>", BODY)
    assert btn and "selectedFixIds.size === 0" in btn.group(0)


def test_preflight_dialog_persistent_and_close_means_cancel():
    assert 'v-dialog :model-value="preflightDialog" persistent' in BODY
    assert '@update:model-value="onPreflightDialogChange"' in BODY
    change = _extract_fn(SCRIPT, "onPreflightDialogChange")
    assert "returnToEdit" in change
    cancel = _extract_fn(SCRIPT, "returnToEdit")
    assert "selectedFixIds.value = new Set()" in cancel
    assert "preflighting.value = false" in cancel
    assert "_commitSave" not in cancel and "/config" not in cancel
    # 返回修改不写表单建议：不含 applyCheckedSuggestions
    assert "applyCheckedSuggestions" not in cancel


def test_focus_target_uses_next_tick_and_config_body():
    fn = SCRIPT[SCRIPT.index("function _scrollTargetIntoView"):]
    fn = fn[:fn.index("function focusConfigTarget")]
    assert "nextTick" in fn
    assert "querySelector('.config-body')" in fn
    assert "scrollIntoView" in fn
    focus = SCRIPT[SCRIPT.index("function focusConfigTarget"):]
    focus = focus[:focus.index("function returnToPreflightTarget")]
    assert "openGroups.value[it.group] = true" in focus
    assert "activePairIndex.value = idx" in focus
    assert "pairExpanded" in focus


def test_health_summary_loaded_via_get_and_not_auto_probed_on_mount():
    mount = SCRIPT[SCRIPT.index("onMounted("):]
    assert "loadHealthSummary()" in mount
    assert "runHealthCheck" not in mount
    assert "loadHealthSummary" in SCRIPT and "health_summary" in SCRIPT


@pytest.mark.skipif(not NODE, reason="无 node，跳过纯逻辑执行验证")
def test_apply_suggestions_and_preflight_flow_in_node():
    apply_fn = _extract_fn(SCRIPT, "applyCheckedSuggestions")
    save_fn = _extract_fn(SCRIPT, "saveConfig", True)
    anyway_fn = _extract_fn(SCRIPT, "saveAnyway", True)
    js = r"""
function ref(v) { return { value: v }; }
const config = ref({ delay_hours: 0, upload_batch_size: 500, auto_retry_limit: 9 });
const selectedFixIds = ref(new Set());
const saving = ref(false);
const preflighting = ref(false);
const healthLoading = ref(false);
const error = ref(null);
const successMessage = ref(null);
const preflightDialog = ref(false);
const preflightItems = ref([]);
const preflightSnapshot = ref(null);
const preflightMeta = ref({});
const savedPayloads = [];
let apiMode = 'ok';

function _payloadForBackend() { return JSON.parse(JSON.stringify(config.value)); }
async function loadConfig() {}
async function _persistSavedHealthSummary() {}
async function _commitSave(payload, noteSuffix = '') {
  saving.value = true;
  const res = await props.api.post('plugin/Rsync115Sync/config', payload);
  if (res && res.success) { successMessage.value = (res.message || '配置保存成功') + noteSuffix; preflightDialog.value = false; }
  saving.value = false; preflighting.value = false;
}
const props = { api: {
  post: async (url, body) => {
    if (url.includes('/health_check')) {
      if (apiMode === 'fail') return { success: false, message: 'busy' };
      return { success: true, items: apiMode === 'severe'
        ? [{ id: 'a', level: 'severe', title: 'A', fix: { scope: 'global', key: 'delay_hours', value: 4 } },
           { id: 'b', level: 'severe', title: 'B', fix: { scope: 'global', key: 'upload_batch_size', value: 100 } }]
        : [] };
    }
    if (url.includes('/config')) { savedPayloads.push(body); return { success: true, message: '配置保存成功' }; }
    return {};
  }
} };
""" + apply_fn + "\n" + save_fn + "\n" + anyway_fn + r"""
(async () => {
  const assertOk = (c, m) => { if (!c) throw new Error(m); };
  // 1) 应用建议只改选中项
  const items = [
    { id: 'f1', fix: { scope: 'global', key: 'delay_hours', value: 4 } },
    { id: 'f2', fix: { scope: 'global', key: 'upload_batch_size', value: 100 } },
    { id: 'f3', fix: { scope: 'global', key: 'auto_retry_limit', value: 3 } },
  ];
  selectedFixIds.value = new Set(['f1']);
  applyCheckedSuggestions(items);
  assertOk(config.value.delay_hours === 4, 'delay changed');
  assertOk(config.value.upload_batch_size === 500, 'batch NOT changed');
  assertOk(config.value.auto_retry_limit === 9, 'retry NOT changed');

  // 2) 预检请求失败 → 不保存
  config.value.delay_hours = 0;
  apiMode = 'fail';
  await saveConfig();
  assertOk(savedPayloads.length === 0, 'no save when preflight fails');
  assertOk(preflighting.value === false, 'preflighting reset');

  // 3) 严重项弹窗，「仍然保存」提交原快照（忽略勾选）
  apiMode = 'severe';
  await saveConfig();
  assertOk(preflightDialog.value === true, 'dialog opened');
  assertOk(savedPayloads.length === 0, 'not saved while dialog open');
  selectedFixIds.value = new Set(['a']);
  config.value.delay_hours = 99;
  await saveAnyway();
  assertOk(savedPayloads.length === 1, 'saveAnyway saved');
  assertOk(savedPayloads[0].delay_hours === 0, 'saveAnyway uses original snapshot delay=0');
  assertOk(savedPayloads[0].upload_batch_size === 500, 'saveAnyway ignores checked fix');
  console.log('PREFLIGHT_NODE_OK');
})().catch((e) => { console.error(e); process.exit(1); });
"""
    proc = subprocess.run([NODE, "-e", js], capture_output=True, text=True, timeout=20)
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert "PREFLIGHT_NODE_OK" in proc.stdout
