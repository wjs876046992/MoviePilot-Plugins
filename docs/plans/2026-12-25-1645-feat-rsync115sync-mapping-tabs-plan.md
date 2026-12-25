---
title: Rsync115Sync 配置页目录映射改 Tab + 左右滑动 - Plan
type: feat
date: 2026-12-25
topic: rsync115sync-mapping-tabs
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Rsync115Sync 配置页目录映射改 Tab + 左右滑动 - Plan

## Goal Capsule

- **Objective:** 配置页「同步目录映射对」从所有映射卡片纵向平铺改为顶部 Tab 条 + 左右滑动切换，一次只显示一个映射卡片（内容占满全宽），移动端不再长滚动、桌面端鼠标点击即可切换。
- **Means:** `Config.vue` 的 `sync_pairs` 列表渲染替换为 `v-tabs` + `v-window`（Vuetify 自带 `touchless` 手势）结构；状态、保存/删除/添加行为全部不变。
- **Product authority:** 用户已确认交互形式为 Tab + 左右滑动结合（推荐）。
- **Stop conditions:** 若实现需要后端改动、改变映射配置的保存语义，或破坏 `test_cleanup_config_ui.py` / `test_sidecar_copy_config_ui.py` / `test_config_layout_no_overflow.py` 的既有静态断言（未同步更新），停止并回报。
- **Execution profile:** 纯前端改动，走 alpha（版本保持 `1.1.2`、不发市场、不部署除非用户要求）；`dist/` 照常重建。

## UI Design

```
┌─ 同步目录映射对 (N) ─────────────────────────────┐
│ [映射任务 #1] [映射任务 #2] [映射任务 #3] …  [+添加] │  ← Tab 条（当前项高亮）
├─────────────────────────────────────────────────┤
│                                                 │
│   ┌───────────────────────────────────────┐    │
│   │ 映射任务 #1                     [🗑]    │    │  ← 一次只显示一个映射卡片
│   │ 名称 / 本地源目录 / CD2 目录            │    │     （内容占满全宽）
│   │ strm 目录 / 网盘目录                    │    │
│   │ ☑ 同步所有类型  ☑ 清理源文件  ☑ 复制侧车 │    │
│   └───────────────────────────────────────┘    │
│              ← 左右滑动切换 →                    │
└─────────────────────────────────────────────────┘
```

- Tab 条在映射区标题行下方，Tab 显示「映射任务 #N」；当前 Tab 高亮；右侧「添加目录映射」按钮保留在标题行。
- 一次只渲染一个映射卡片（当前 active index），其余映射不占垂直空间。
- 左右滑动（`v-window` 手势）与点击 Tab 等价；无映射时保留现有空态提示框。
- 新增第一个映射时自动选中第 1 个 Tab；删除当前 Tab 时自动落到相邻 Tab（最后一个则落到前一个）；全部删空回到空态提示。
- 移动端：Tab 条可横向滚动（`v-tabs` 自带 overflow），字段仍用现有 `sm="4"/sm="6"` 响应式布局。

## Product Contract

### Summary

把配置页「同步目录映射对」的纵向平铺列表改为 Tab + 左右滑动切换：顶部 Tab 条显示每个映射，点击或左右滑动切换，一次只显示当前映射的完整卡片；所有字段、状态提示、保存/删除/添加行为完全不变。

### Requirements

- R1. 映射列表渲染改为 Tab + Window 结构：Tab 文案「映射任务 #N」，点击切换或左右滑动切换；一次只显示当前映射卡片。
- R2. Tab 条显示映射总数；「添加目录映射」按钮保留在映射区标题行，点击后新增映射并自动切到新映射；「删除」按钮保留在卡片右上角。
- R3. 删除当前映射时自动切换到相邻映射（索引回退；最后一个映射删除后切到前一个）；全部删除后显示现有空态提示。
- R4. 所有字段（名称/src/dest/strm_dir/pan_dir/all_ext/cleanup_source/copy_sidecars）、状态提示文案（缺 src、缺 strm_dir、重叠警告等）与保存逻辑完全不变；仅渲染结构改变。
- R5. 移动端 Tab 条可横向滚动溢出；字段布局沿用现有响应式栅格；无多余折叠层级。
- R6. 不新增持久化状态：active Tab 只存内存（组件 ref）；刷新配置页回到第 1 个映射。保存/取消/未保存提示逻辑不变。
- R7. 更新受影响的静态测试断言（`test_cleanup_config_ui.py` 的 `pair-card` 定位、`test_sidecar_copy_config_ui.py` 的 `v-for` 定位、`test_config_layout_no_overflow.py` 的映射板块断言），使其匹配新结构且仍覆盖各自语义（不删除覆盖）。

### Key Decisions

- **Tab + 左右滑动结合（用户确认）**。
- **一次只显示一个映射**：垂直空间从 N×卡片 降为 1×卡片 + Tab 条；字段内容不变，仅渲染容器改变。
- **active Tab 只存内存**：配置保存的是 `sync_pairs` 本身，与 active index 无关；刷新后回到第 1 个是合理默认，不引入新的配置字段。
- **复用 Vuetify `v-tabs`/`v-window`**：自带手势与 a11y，不自研滑动逻辑；`v-tabs` overflow 自动处理移动端溢出。

### Acceptance Examples

- AE1 (R1, R2): 3 个映射时顶部显示 3 个 Tab；点击 #2 或左右滑动到第 2 页，只显示映射 #2 的卡片，其余两个不占垂直空间。
- AE2 (R3): 当前在 #3，点删除后自动切到 #2；删到只剩 1 个时删除后回到空态提示。
- AE3 (R4): 每个映射的字段与状态提示（缺 src 警告、重叠警告、复制生效说明等）与平铺版逐字一致。
- AE4 (R5): 手机端 6 个映射时 Tab 条横向可滚动；当前映射卡片内容占满全宽。
- AE5 (R6): 切换 active Tab 后点保存，配置保存成功且内容与切换前一致；刷新后回到第 1 个映射。

### Scope Boundaries

- **Outside this product's identity:** 不改后端、不改保存语义、不改映射数据结构；不改看板 Page.vue；不新增持久化 active index。
- **Deferred to later:** 拖拽排序映射；映射卡片内部折叠（字段太多时）；桌面端鼠标滚轮切换。

### Dependencies / Assumptions

- Vuetify 3 提供 `v-tabs`/`v-window` 组件（Page.vue 已用 `v-tabs`，版本可用）。
- 静态测试对 `pair-card` / `v-for="(pair, idx) in config.sync_pairs"` 的定位需同步更新（见 R7），否则构建后测试失败。
- 现有 `pair-card` CSS（`radius-lg pa-4` 等）保留，仅容器改为 Window。

### Sources / Research

- `plugins.v3/rsync115sync/src/components/Config.vue`（模块 2 映射列表 203–356 行、`addPair`/`removePair` 1019–1064 行、`pair-card` 样式块）。
- `plugins.v3/rsync115sync/src/components/Page.vue`（`v-tabs` 用法参考，497–514 行）。
- `tests/v3/rsync115sync/test_cleanup_config_ui.py`（`pair-card` 定位）、`test_sidecar_copy_config_ui.py`（`v-for` 定位）、`test_config_layout_no_overflow.py`（映射板块展开断言）。

---

## Planning Contract

### Key Technical Decisions

- KTD1. **结构**：映射区 `v-if="config.sync_pairs.length"` 块改为：
  ```
  <v-tabs v-model="activePairIndex" color="primary" density="compact" grow show-arrows>
    <v-tab v-for="(pair, idx) in config.sync_pairs" :key="idx" :value="idx">映射任务 #{{ idx + 1 }}</v-tab>
  </v-tabs>
  <v-window v-model="activePairIndex" class="mt-3">
    <v-window-item v-for="(pair, idx) in config.sync_pairs" :key="idx">
      <div class="pair-card radius-lg pa-4">…原卡片内容原样搬入…</div>
    </v-window-item>
  </v-window>
  ```
  `activePairIndex = ref(0)`；`v-tabs`/`v-window` 双向同步同一值（点击与滑动等价）。
- KTD2. **删除落点**：`removePair(idx)` 中 `splice` 后 `activePairIndex.value = Math.min(idx, config.sync_pairs.length - 1)`（删最后一个则落到前一个；删中间的保留当前 idx 指向下一项；删第一个则 idx=0 指向新第一项）；列表为空时 `activePairIndex.value = 0`。
- KTD3. **新增落点**：`addPair()` push 后 `activePairIndex.value = config.sync_pairs.length - 1`（自动切到新映射）。
- KTD4. **测试同步**：`test_cleanup_config_ui.py` 将 `body.find('class="pair-card')` 改为先定位 `v-window-item` 再取其后的 `pair-card`（或直接用 `v-for="(pair, idx) in config.sync_pairs"` 定位，语义等价）；`test_sidecar_copy_config_ui.py` 的 `pos_loop` 定位改为新 `v-for` 位置；`test_config_layout_no_overflow.py` 的「映射任务板块默认全部展开」断言改为「Tab 条 + 单卡片展开、无多余折叠层级」的等价表述（不放松覆盖）。
- KTD5. **空态保留**：`v-else` 空态提示框原样保留。

### High-Level Technical Design

```mermaid
flowchart TB
  T[映射区标题 + 添加按钮] --> TABS[v-tabs: 映射任务 #N…]
  TABS --> WIN[v-window: 一次一个映射卡片]
  WIN --> CARD[pair-card: 字段/状态提示原样]
  ADD[添加目录映射] -->|push + active=last| TABS
  DEL[删除当前映射] -->|splice + active=min| TABS
```

### Assumptions

- 移动端浏览器对 `v-window` 左右滑动手势支持良好（Vuetify 3 默认）。
- 映射数量通常 ≤ 6，Tab 条横向溢出靠 `v-tabs` 的 overflow/show-arrows。

### System-Wide Impact

- 仅 `Config.vue` 渲染结构 + 3 个静态测试的定位断言；后端、保存语义、看板均不变。

## Implementation Units

### U1. Config.vue 映射区改 Tab + Window

- **Goal:** 平铺列表改为 Tab + 左右滑动切换。
- **Requirements:** R1–R6
- **Dependencies:** 无
- **Files:** `plugins.v3/rsync115sync/src/components/Config.vue`
- **Approach:**
  - 新增 `const activePairIndex = ref(0)`（与 `config` 同作用域）。
  - 映射列表 `v-if` 块替换为 `v-tabs` + `v-window` + `v-window-item`（KTD1）；卡片内容逐字搬入 `v-window-item`。
  - `addPair` / `removePair` 按 KTD2/KTD3 调整 active index。
  - `v-tabs` 加 `show-arrows`（溢出时显示箭头）。
- **Test scenarios:**
  - 3 个映射：Tab 条 3 项；点击/滑动切换只显示对应卡片。
  - 删除当前映射自动落相邻；删空回空态。
  - 添加后自动切到新映射。
  - 字段与状态提示与平铺版一致（源码静态断言）。
- **Verification:** 构建后浏览器真机验证（移动端 Tab 溢出与滑动手势）。

### U2. 静态测试定位同步

- **Goal:** 三个受影响的静态测试匹配新结构且覆盖不放松。
- **Requirements:** R7
- **Dependencies:** U1
- **Files:** `tests/v3/rsync115sync/test_cleanup_config_ui.py`，`tests/v3/rsync115sync/test_sidecar_copy_config_ui.py`，`tests/v3/rsync115sync/test_config_layout_no_overflow.py`
- **Approach:** 按 KTD4 更新定位断言；断言文案同步为「Tab 条 + 单卡片」语义。
- **Test scenarios:**
  - 新定位能取到映射卡片内容；`addPair` 含 `activePairIndex` 调整；映射板块无多余折叠层级。
- **Verification:** `--noconftest` 通过；与基线失败集合 diff 为空。

### U3. 构建、门禁与 alpha 交付

- **Goal:** 重建 dist、过门禁、按 alpha 提交。
- **Requirements:** R1–R7
- **Dependencies:** U1, U2
- **Files:** `plugins.v3/rsync115sync/dist/assets/*`，`docs/Development_Log.md`
- **Approach:** `pnpm build`；CSS 门禁、版本门禁（严格）、`compileall`、`git diff --check`；alpha 提交（版本保持 `1.1.2`、不推送不发市场不部署，除非用户要求）。
- **Test scenarios:**
  - dist 更新；门禁全过；开发日志记录。
- **Verification:** 门禁输出 + 真机（用户授权后）确认 Tab/滑动可用。

## Verification Contract

- **静态测试:** `uv run --with pytest pytest tests/v3/rsync115sync/test_cleanup_config_ui.py tests/v3/rsync115sync/test_sidecar_copy_config_ui.py tests/v3/rsync115sync/test_config_layout_no_overflow.py tests/v3/rsync115sync/test_strm_generator_choice.py --noconftest -q`
- **全量基线对比:** `uv run --with pytest pytest tests/v3/rsync115sync --noconftest --continue-on-collection-errors -q`，FAILED 集合与基线 diff 为空。
- **前端构建:** `cd plugins.v3/rsync115sync && pnpm build`
- **联邦 CSS 门禁:** `python3 .github/scripts/check_federation_css.py`
- **版本门禁:** `CHECK_STRICT_PLUGINS=rsync115sync python3 .github/scripts/check_plugin_versions.py package.json package.v2.json package.v3.json`
- **空白检查:** `git diff --check`

## Definition of Done

- 配置页映射区为 Tab 条 + 左右滑动切换，一次只显示一个映射卡片；添加/删除/切换行为符合 R1–R6。
- 字段、状态提示、保存逻辑与平铺版完全一致。
- 三个静态测试定位更新且覆盖不放松；全量无后端失败集合与基线一致。
- dist 重建、CSS/版本门禁通过；alpha 提交完成（版本 `1.1.2` 不动）。
