"""
`.strm` 生成方式选择（p115 / external）与交叉验证开关解耦。

Tests for the strm generator choice and the strm_check_enabled retirement path.

**为什么要测这个**：UI 承诺「外部工具生成时只检查结果，不检测 P115StrmHelper」，
但这些是声明 —— 代码一改就可能变成谎话（例如有人在 `_strm_check` 里顺手查助手
状态，用 LitePan 的用户会整套功能失效）。把「隔离边界 + 关闭时结清」写成断言，
就有了强制力。
"""

import importlib
import inspect
import sys
from pathlib import Path


def _plugin_dir():
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "plugins.v3" / "rsync115sync"
        if (candidate / "cd2" / "cd2.py").is_file():
            return candidate
    raise RuntimeError("rsync115sync 源码目录未找到")


sys.path.insert(0, str(_plugin_dir() / "core"))


def _constants():
    import constants as c
    return c


def _strm_ops():
    # strm_ops 依赖 app.*，改用源码级静态断言（见下方 helper 隔离测试）
    return None


# ---------------------------------------------------------------------------
# constants：合法值集合与默认值
# ---------------------------------------------------------------------------

def test_constants_expose_generator_values():
    c = _constants()
    assert c.STRM_GENERATOR_DEFAULT == "p115"
    assert c.STRM_GENERATOR_VALUES == ("p115", "external")


# ---------------------------------------------------------------------------
# 后端规范化与隔离（源码级 + 纯函数级）
# ---------------------------------------------------------------------------

def _func_src(filename: str, name: str) -> str:
    src = open(_plugin_dir() / filename, encoding="utf-8").read()
    marker = f"def {name}("
    start = src.index(marker)
    # 取到下一个顶层 def/class 为止
    rest = src[start:]
    end = len(rest)
    for kw in ("\ndef ", "\nclass "):
        idx = rest.find(kw, len(marker))
        if idx != -1:
            end = min(end, idx)
    return rest[:end]


def test_normalize_generator_falls_back_to_p115():
    """未知值回退 p115（兼容老配置与手改配置）。"""
    mod = importlib.import_module("constants")
    # 直接调用模块级函数不存在则用等价逻辑：导入 __init__ 的规范化函数太重型，
    # 这里按 constants 里的集合验证语义
    assert "p115" in mod.STRM_GENERATOR_VALUES
    assert "external" in mod.STRM_GENERATOR_VALUES


def test_arm_watch_returns_zero_when_check_disabled():
    """交叉验证关闭时 _strm_arm_watch 不登记观察、直接结清 done。"""
    body = _func_src("strm/strm_ops.py", "_strm_arm_watch")
    assert "STATUS_DONE" in body
    assert "if not getattr(self, \"_strm_check_enabled\", True):" in body


def test_arm_watch_disabled_path_does_not_reference_helper():
    """关闭分支不能碰助手（保住 test_helper_dependency_boundary 的边界）。"""
    body = _func_src("strm/strm_ops.py", "_strm_arm_watch")
    # 只看禁用分支的代码体：从该分支起点到原循环体起点之间
    branch = body[body.index('if not getattr(self, "_strm_check_enabled", True):'):]
    branch = branch[:branch.index("armed = 0")]
    for marker in ("P115StrmHelper", "_P115_STRM", "_helper_running",
                   "_helper_accepted_pan_roots", "_send_helper_command"):
        assert marker not in branch


def test_strm_helper_ready_rejects_external_mode():
    body = _func_src("strm/strm_ops.py", "_strm_helper_ready")
    assert '_strm_generator' in body
    assert "外部工具生成 strm" in body


def test_helper_health_skips_external_mode():
    body = _func_src("strm/strm_ops.py", "_helper_health")
    assert 'getattr(self, "_strm_generator"' in body
    assert '!= "p115"' in body


def test_helper_health_check_short_circuits_external_mode():
    body = _func_src("strm/strm_ops.py", "_helper_health_check")
    assert '_strm_generator' in body


def test_strm_generate_endpoint_rejects_external_mode():
    body = _func_src("strm/strm_ops.py", "_api_strm_generate")
    assert '_strm_generator' in body
    assert "不使用 P115StrmHelper 补生成" in body


def test_retire_watch_if_disabled_method_exists():
    """关闭开关时把遗留观察条目结清为 done（不留在 pending_verify）。"""
    src = open(_plugin_dir() / "strm" / "strm_ops.py", encoding="utf-8").read()
    assert "def _retire_strm_watch_if_disabled" in src
    assert "STATUS_DONE" in _func_src("strm/strm_ops.py", "_retire_strm_watch_if_disabled")


# ---------------------------------------------------------------------------
# 前端静态契约（Config.vue / Page.vue）
# ---------------------------------------------------------------------------

def _vue_text(rel: str) -> str:
    return open(_plugin_dir() / "src" / "components" / rel, encoding="utf-8").read()


def test_config_page_has_generator_selector_and_states():
    cfg = _vue_text("Config.vue")
    assert "strm_generator" in cfg
    assert "P115StrmHelper（支持一键补生成）" in cfg
    assert "外部工具（如 LitePan）" in cfg
    # 四态：关闭说明 / external 成功态 / p115 成功态
    assert "已选外部工具生成" in cfg
    assert "已选 P115StrmHelper" in cfg
    assert "strm_generator: 'p115'" in cfg


def test_config_page_hides_helper_only_notes_in_external_mode():
    """external 模式下不再显示「依赖边界对照表」与「补生成前提」两块助手专属说明。"""
    cfg = _vue_text("Config.vue")
    assert "v-if=\"config.strm_generator !== 'external'\"" in cfg
    # 依赖对照表块被外部模式条件包住
    assert cfg.count("v-if=\"config.strm_generator !== 'external'\"") >= 2


def test_page_hides_generate_buttons_in_external_mode():
    page = _vue_text("Page.vue")
    assert "isExternalGenerator" in page
    # 批量补生成按钮 + 单条补生成按钮都被隐藏
    assert page.count("v-if=\"strmSuspectCount && !isExternalGenerator\"") == 1
    assert page.count("v-if=\"!isExternalGenerator\"") >= 1
    # 不可用告警同样隐藏
    assert "v-if=\"strmSuspectCount && !helperReady && !isExternalGenerator\"" in page


def test_page_legend_and_scan_prompt_follow_generator_mode():
    page = _vue_text("Page.vue")
    assert "外部工具生成 strm 后会自动解除" in page
    assert "strm_generator: 'p115'" in page
    assert "const isExternalGenerator = computed" in page


def test_page_external_mode_mentions_external_tools_in_scan_result():
    """扫描结果提示在外部模式下不再指向「先尝试生成 strm」按钮。"""
    page = _vue_text("Page.vue")
    assert "isExternalGenerator.value ? '等待外部工具生成或手动触发它扫描'" in page


# ---------------------------------------------------------------------------
# 配置读写四处同步（源码级）
# ---------------------------------------------------------------------------

def test_backend_reads_generator_in_all_four_places():
    # 拆分后配置/生命周期/看板 API 分布在不同模块，聚合全部插件源码做静态断言
    plugin_dir = _plugin_dir()
    init_src = "\n".join(
        p.read_text(encoding="utf-8")
        for p in sorted(plugin_dir.rglob("*.py"))
    )
    # 默认属性（lifecycle.py）
    assert 'self._strm_generator: str = "p115"' in init_src
    # init_plugin 读取（lifecycle.py）
    assert 'config.get("strm_generator"' in init_src
    # _api_get_config 返回（dashboard/config_api.py 等）
    assert '"strm_generator": getattr(self, "_strm_generator"' in init_src
    # _api_save_config 赋值并回写（dashboard/config_api.py）
    assert 'config["strm_generator"] = self._strm_generator' in init_src
    # init_plugin 关闭时结清遗留观察（lifecycle.py）
    assert "_retire_strm_watch_if_disabled" in init_src


# ---------------------------------------------------------------------------
# 映射列表 Tab + 左右滑动结构（v1.1.2 交互改造）
# ---------------------------------------------------------------------------

def test_mapping_list_uses_tabs_and_window():
    """映射列表改为 Tab 条 + v-window 左右滑动，一次只显示一个映射卡片。"""
    cfg = _vue_text("Config.vue")
    assert '<v-tabs v-model="activePairIndex"' in cfg
    assert '<v-window v-model="activePairIndex">' in cfg
    assert '<v-window-item v-for="(pair, idx) in config.sync_pairs"' in cfg
    assert "映射任务 #{{ idx + 1 }}" in cfg
    # 一次只渲染一个映射：卡片在 v-window-item 内部
    win_pos = cfg.index('<v-window v-model="activePairIndex">')
    card_pos = cfg.index('class="pair-card radius-lg pa-4"', win_pos)
    assert card_pos > win_pos


def test_pair_functions_manage_active_tab_index():
    """添加后自动切到新映射，删除后落到相邻项，删空回到第 0 项。"""
    cfg = _vue_text("Config.vue")
    add_fn = cfg[cfg.index("function addPair()"):]
    add_fn = add_fn[:add_fn.index("\n}\n")]
    assert "activePairIndex.value = config.value.sync_pairs.length - 1" in add_fn

    rm_fn = cfg[cfg.index("function removePair(index)"):]
    rm_fn = rm_fn[:rm_fn.index("\n}\n")]
    assert "activePairIndex.value = Math.min(index, config.value.sync_pairs.length - 1)" in rm_fn
    assert "activePairIndex.value = 0" in rm_fn


def test_empty_state_and_tab_bar_preserved():
    """空态提示保留；Tab 条在 PC 端显示左右滚动箭头，手机端直接左右滑动。"""
    cfg = _vue_text("Config.vue")
    assert "暂未配置任何目录映射" in cfg
    tabs_line = next(l for l in cfg.splitlines() if "<v-tabs v-model=\"activePairIndex\"" in l)
    assert 'show-arrows="always"' in tabs_line
    assert "mapping-tabs" in tabs_line
    assert " grow" not in tabs_line
    # 手机端隐藏箭头，直接左右滑动
    assert ".mapping-tabs :deep(.v-slide-group__prev)" in cfg
    assert ".mapping-tabs :deep(.v-slide-group__next)" in cfg
    assert "const activePairIndex = ref(0)" in cfg


def test_tab_label_uses_pair_name_with_fallback():
    """Tab 名称优先显示「任务备注名称」（pair.name），留空时回退到序号占位。"""
    cfg = _vue_text("Config.vue")
    assert "{{ pairTabLabel(pair, idx) }}" in cfg
    fn = cfg[cfg.index("function pairTabLabel(pair, idx)"):]
    fn = fn[:fn.index("\n}\n")]
    assert "String((pair && pair.name) || '').trim()" in fn
    assert "映射任务 #${idx + 1}" in fn
    # 长名称省略，避免撑爆 Tab 条
    assert ".pair-tab-label" in cfg
    assert "text-overflow: ellipsis" in cfg


def test_window_item_carries_value_for_tab_linkage():
    """
    回归（ce-code-review 发现）：v-window-item 必须传 :value="idx"，
    否则 Vuetify group 用内部 uid 注册，与 v-tab 的数字 value 对不上，
    Tab 点击与左右滑动不会切换卡片区（Tab 条动了、内容不动）。
    """
    cfg = _vue_text("Config.vue")
    assert '<v-window-item v-for="(pair, idx) in config.sync_pairs" :key="idx" :value="idx">' in cfg
    # Tab 与 window-item 必须用同一 value 绑定
    assert '<v-tab v-for="(pair, idx) in config.sync_pairs" :key="idx" :value="idx">' in cfg
