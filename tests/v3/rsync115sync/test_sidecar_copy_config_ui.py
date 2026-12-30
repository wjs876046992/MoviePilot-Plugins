"""
刮削伴生文件复制的配置页静态契约测试。

Static contract tests for the sidecar-copy controls in `Config.vue`.

只读源码做断言，不导入插件包、不需要 MoviePilot 后端，可用
`pytest --noconftest` 直接跑。后端配置读写的 `__new__` 集成场景放在
`test_sidecar_copy_scan.py`（自带完整桩宿主）。
"""

import re
from pathlib import Path


def _plugin_dir() -> Path:
    for parent in Path(__file__).resolve().parents:
        p = parent / "plugins.v3" / "rsync115sync"
        if (p / "src" / "components" / "Config.vue").is_file():
            return p
    raise RuntimeError("Config.vue not found")


_PLUGIN_DIR = _plugin_dir()
_CONFIG_VUE = (_PLUGIN_DIR / "src" / "components" / "Config.vue").read_text(encoding="utf-8")
_CONSTANTS = (_PLUGIN_DIR / "core" / "constants.py").read_text(encoding="utf-8")


def test_checkbox_and_states_exist():
    assert 'v-model="pair.copy_sidecars"' in _CONFIG_VUE
    assert 'label="复制刮削伴生文件到 strm 目录"' in _CONFIG_VUE
    assert "关闭时不会复制刮削产生的图片、nfo 与字幕到 strm 目录。" in _CONFIG_VUE
    assert "已开启，但未填写本地源目录" in _CONFIG_VUE
    assert "已开启，但未配置 strm 目录" in _CONFIG_VUE
    assert "「源端扫描入库」已关闭" in _CONFIG_VUE
    assert 'v-else-if="sidecarPathOverlapReason(pair)"' in _CONFIG_VUE
    assert "{{ sidecarPathOverlapReason(pair) }}" in _CONFIG_VUE
    assert "复制失败会在下一轮重试" in _CONFIG_VUE or "失败会在下一轮重试" in _CONFIG_VUE


def test_cleanup_source_co_enable_warning_explains_risk():
    assert "同时开启了「确认成功后删除源文件」" in _CONFIG_VUE
    assert "删除源目录中的 nfo、图片和字幕" in _CONFIG_VUE


def test_global_extension_input_is_stacked_and_not_behind_advanced():
    m = re.search(
        r"stacked-label[^\n]*刮削文件扩展名.*?"
        r"<v-text-field\s+v-model=\"config\.sidecar_copy_extensions\".*?>",
        _CONFIG_VUE, re.DOTALL)
    assert m, "找不到位于 .stacked-label 之后、未隐藏于高级区的全局扩展名输入框"
    field = m.group(0)
    assert "showAdvanced" not in field
    assert 'label=' not in field

    pos_field = _CONFIG_VUE.index('v-model="config.sidecar_copy_extensions"')
    # 位于「详细设置 → 刮削伴生文件复制」分组的 v-show 容器内（不依赖 showAdvanced）
    sidecar_container_pos = _CONFIG_VUE.index('v-show="openGroups.sidecar"')
    assert sidecar_container_pos < pos_field, "全局扩展名输入框应放在组 6（刮削伴生文件复制）内"
    # 不包在 per-pair 的映射循环体内（不在 pair 循环内重复渲染）
    pos_loop_end = _CONFIG_VUE.index("</v-window-item>")
    assert pos_field > pos_loop_end, "全局扩展名不应重复出现在每张映射卡片内"
    card_open = _CONFIG_VUE.rfind('<div class="settings-group-card', 0, pos_field)
    assert card_open > 0 and "showAdvanced" not in _CONFIG_VUE[card_open:pos_field]


def test_default_matches_constants_and_addpair_sets_false():
    m = re.search(r'^DEFAULT_SIDECAR_COPY_EXTENSIONS\s*=\s*"([^"]+)"',
                  _CONSTANTS, re.MULTILINE)
    assert m
    default_exts = m.group(1)
    assert f"sidecar_copy_extensions: '{default_exts}'" in _CONFIG_VUE
    add_pair_fn = _CONFIG_VUE[_CONFIG_VUE.index("function addPair()"):]
    add_pair_fn = add_pair_fn[:add_pair_fn.index("\n}\n")]
    assert "copy_sidecars: false" in add_pair_fn


def test_strm_dir_label_mentions_sidecar_copy():
    assert "strm 目录（可选，用于上传结果交叉验证 / 刮削文件复制目标）" in _CONFIG_VUE
    assert "开启下方「复制刮削伴生文件到 strm 目录」时，它也是伴生文件的复制目标目录" in _CONFIG_VUE
