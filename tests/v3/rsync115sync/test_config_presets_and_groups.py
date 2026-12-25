"""
配置页映射场景预设、首屏分层与六组详细设置的契约测试。

不依赖 MoviePilot 后端：静态断言 + 用 Node 执行抽出的纯函数验证逻辑。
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


def _fn(name):
    m = re.search(rf"function\s+{re.escape(name)}\s*\([^)]*\)\s*\{{", SCRIPT)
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


def _run_node(extra_js):
    if not NODE:
        pytest.skip("无 node")
    base = SCRIPT[SCRIPT.index("const SCENE_PRESETS"):SCRIPT.index("function presetComboText")]
    script = base + "\nconst pairExpanded = { value: {} };\n" + _fn("applyPreset") + "\n" + extra_js
    proc = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=20)
    assert proc.returncode == 0, proc.stderr or proc.stdout
    return proc.stdout


def test_presets_map_only_two_switches_in_node():
    out = _run_node(r"""
function assertEq(a, b, m) { if (a !== b) throw new Error(m + ': ' + a + ' != ' + b); }
assertEq(presetOf({cleanup_source:false, copy_sidecars:false}), 'keep', 'keep');
assertEq(presetOf({cleanup_source:false, copy_sidecars:true}), 'sidecar', 'sidecar');
assertEq(presetOf({cleanup_source:true, copy_sidecars:false}), 'staging', 'staging');
assertEq(presetOf({cleanup_source:true, copy_sidecars:true}), 'custom', 'custom');

const customPair = { __uid: 'u1', strm_dir: '/s', pan_dir: '/p', all_ext: true, cleanup_source: true, copy_sidecars: true };
applyPreset(customPair, 'staging');
assertEq(customPair.cleanup_source, true, 'staging cleanup');
assertEq(customPair.copy_sidecars, false, 'staging sidecar false');
assertEq(customPair.strm_dir, '/s', 'strm_dir unchanged');
assertEq(customPair.pan_dir, '/p', 'pan_dir unchanged');
assertEq(customPair.all_ext, true, 'all_ext unchanged');
assertEq(Object.prototype.hasOwnProperty.call(customPair, 'scene'), false, 'no scene key');
applyPreset(customPair, 'custom');
assertEq(customPair.cleanup_source, true, 'custom ignored');
assertEq(customPair.copy_sidecars, false, 'custom ignored 2');
console.log('PRESETS_OK');
""")
    assert "PRESETS_OK" in out


def test_six_groups_default_false_and_vshow():
    m = re.search(r"const openGroups = ref\(\{(.*?)\}\)", SCRIPT, re.S)
    assert m
    for k in ("ingest", "rate", "retry", "filter", "strm", "sidecar"):
        assert re.search(rf"{k}:\s*false", m.group(1))
        assert f'v-show="openGroups.{k}"' in BODY
    assert "showAdvanced" not in BODY


def test_every_top_level_config_field_has_exactly_one_input_binding():
    # 从 _api_get_config 返回的字典键里核对顶层参数，确保没丢、没重复输入
    expected_fields = [
        "enabled", "listen_transfer", "source_scan_enabled", "source_scan_cron",
        "notify", "delay_hours", "cron", "media_extensions", "exclude_patterns",
        "sidecar_copy_extensions", "rsync_timeout", "task_timeout",
        "rate_limit_enabled", "upload_batch_size", "upload_max_per_window",
        "upload_window_secs", "backoff_secs", "rate_limit_keywords",
        "force_cooldown_days", "auto_retry_enabled", "auto_retry_limit",
        "strm_check_enabled", "strm_generator", "strm_grace_minutes",
        "strm_suspect_remind_hours", "strm_suspect_remind_start_hour",
        "strm_suspect_remind_end_hour", "cd2_query_enabled", "cd2_api_url",
        "cd2_api_token",
    ]
    # 模板中 `v-model[.number]="config.<key>"` 或 readonly/单向绑定除外
    for f in expected_fields:
        occurrences = len(re.findall(rf'v-model(?:\.number)?="config\.{re.escape(f)}"', BODY))
        assert occurrences == 1, f"config.{f} 在模板中应有且仅有一个输入绑定，实际 {occurrences}"


def test_cd2_api_fields_not_gated_by_cd2_query_enabled():
    for field in ("config.cd2_api_url", "config.cd2_api_token"):
        pos = BODY.index(field)
        window = BODY[max(0, pos - 600):pos]
        assert 'v-if="config.cd2_query_enabled"' not in window


def test_stale_text_removed():
    assert ">不依赖任何插件<" not in BODY
    assert "独立的「strm 疑似异常」标签页" not in BODY
    assert "异常清单」标签页" in BODY


def test_uid_lifecycle_in_addpair_loadconfig_and_payload():
    add_fn = _fn("addPair")
    assert "__uid:" in add_fn
    load_fn = SCRIPT[SCRIPT.index("async function loadConfig()"):]
    load_fn = load_fn[:load_fn.index("\n}\n") + 2]
    assert "__uid" in load_fn
    assert "p.__uid = uids[i]" in load_fn
    payload_fn = _fn("_payloadForBackend") if "function _payloadForBackend" in SCRIPT else ""
    if not payload_fn:
        m = re.search(r"function _payloadForBackend\(\)\s*\{", SCRIPT)
        start = m.end() - 1
        depth = 0
        for i in range(start, len(SCRIPT)):
            if SCRIPT[i] == "{": depth += 1
            elif SCRIPT[i] == "}":
                depth -= 1
                if depth == 0:
                    payload_fn = SCRIPT[m.start():i + 1]
                    break
    assert "delete p.__uid" in payload_fn


def test_usage_doc_group_names_match_config_vue():
    """USAGE 中出现的六个详细设置组名必须与 Config.vue 的 groupDefs 标题逐字一致。"""
    usage_path = None
    for parent in Path(__file__).resolve().parents:
        cand = parent / "plugins.v3" / "rsync115sync" / "USAGE.md"
        if cand.is_file():
            usage_path = cand
            break
    assert usage_path is not None, "USAGE.md 未找到"
    usage = usage_path.read_text(encoding="utf-8")
    labels = re.findall(r"label:\s*'([^']+)'", SCRIPT)
    assert len(labels) >= 6, f"未解析到六个分组标题：{labels}"
    for label in labels:
        assert label in usage, f"USAGE.md 缺少详细设置组名：{label}"
    assert "清理确认依据" in usage, "USAGE 需说明清理确认依据是磁盘 .strm 存在"
