---
title: BrushFlow 自动 Torrent 管理开关 - Plan
type: feat
date: 2026-12-22
topic: brushflow-auto-torrent-management
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# BrushFlow 自动 Torrent 管理开关 - Plan

## Goal Capsule

- **Objective:** 站点刷流任务把种子加入 qBittorrent 时，可以按任务选择是否启用 qBittorrent 的「自动 Torrent 管理」（Auto TMM）：开启后由 qBittorrent 按分类的保存路径管理种子目录，任务「保存目录」对该批种子不再生效；关闭时明确关闭自动管理，不受 MoviePilot 下载器配置的全局「自动种子管理」开关影响。
- **Means:** 任务配置新增 `qb_auto_tmm` 布尔字段（默认关闭），任务编辑器「下载器适配」区提供开关；qBittorrent 添加种子并取得 Hash 后，按开关调用 qBittorrent 的自动管理接口显式设置（KTD1, KTD2）。
- **Product authority:** 用户已确认：按任务生效、开关放在任务编辑器「下载器适配」区、打开后按分类决定保存目录、只对新加入的种子生效、关闭时显式关闭自动管理。
- **Execution profile:** 单个 PR；先实现任务配置与添加种子后的设置，再做任务编辑器开关，最后更新文档、版本与前端构建产物。
- **Stop conditions:** 规划期门槛：若确认宿主 qbittorrentapi 没有 `torrents_set_auto_management`，停止并回报，不继续实现。运行期单个下载器实例缺少客户端句柄不属于停止条件，按 R7（设置失败只告警）处理。

## Product Contract

### Summary

为 BrushFlow 的每个任务增加「自动 Torrent 管理」开关（qBittorrent 的 Auto TMM）。开启后，该任务新加入 qBittorrent 的种子启用自动 Torrent 管理，由 qBittorrent 按分类的保存路径决定保存目录，任务「保存目录」对该批种子不再生效；关闭时明确关闭该任务的自动管理。只影响之后新加入的种子。

### Problem Frame

qBittorrent 的「自动 Torrent 管理」把种子保存目录交给分类的保存路径管理。BrushFlow 目前添加种子只传任务「保存目录」和 qBittorrent 分类；MoviePilot 下载器模块的添加种子接口固定按下载器级配置（自动种子管理）决定是否开启自动 Torrent 管理，插件无法按任务控制。想在刷流任务上使用这个能力，只能去下载器级全局开关或手动修改种子。

### Requirements

#### 任务配置

- R1. 任务配置新增布尔字段 `qb_auto_tmm`（界面文案「自动 Torrent 管理」），默认关闭；通过任务创建/更新接口保存并随任务详情返回，旧任务未配置时按关闭处理。

#### 界面

- R2. 任务编辑器「高级 → 下载器适配」区提供「自动 Torrent 管理」开关，并给出开启/关闭说明与「已开启但未填写 qBittorrent 分类」的提示。
- R3. 开关开启时，首屏「基础」页的「保存目录」字段下方显示提示「自动 Torrent 管理已开启，此目录对本任务新种子不再生效」。
- R4. 任务所选下载器不是 qBittorrent 时，开关置灰并显示「仅 qBittorrent 下载器生效」，不显示已开启说明。

#### 添加种子行为

- R5. 任务向 qBittorrent 添加种子成功后，按 `qb_auto_tmm` 显式设置该种子的自动 Torrent 管理：开启设为启用，关闭设为禁用；不依赖 MoviePilot 下载器配置的全局「自动种子管理」开关。
- R6. 只对之后新加入的种子生效，不回改 qBittorrent 中已有种子；Transmission 下载器路径不变。
- R7. 设置自动 Torrent 管理失败时只记警告日志，不影响种子添加结果（仍返回种子 Hash）。

### Key Decisions

- **开关按任务生效，放在任务编辑器「下载器适配」区** (session-settled: user-approved — chosen over 插件全局开关: 分类和保存目录本来就是按任务配置的。) Governs R1, R2.
- **打开后 qBittorrent 按分类的保存路径决定保存目录，任务「保存目录」对该批种子不再生效** (session-settled: user-approved — chosen over 仍以任务保存目录为准: 自动 Torrent 管理本身的语义即由分类路径决定。) Governs R5, R3.
- **只对之后新加入的种子生效** (session-settled: user-approved — chosen over 同时回改已有种子: 避免改动正在做种或下载中的任务。) Governs R6.
- **关闭开关时显式关闭自动管理** (session-settled: user-approved — chosen over 跟随 MoviePilot 下载器级「自动种子管理」开关: 任务级开关需要给出确定结果。) Governs R5.

### Acceptance Examples

- AE1. **Covers R1, R5.** 任务开启 `qb_auto_tmm` 并填写 qBittorrent 分类，向 qBittorrent 添加种子成功并取得 Hash 后，插件以启用方式对该 Hash 设置自动 Torrent 管理；种子目录按分类的保存路径管理。
- AE2. **Covers R5.** 任务关闭 `qb_auto_tmm`（即使 MoviePilot 下载器级「自动种子管理」开启），添加种子后插件仍以禁用方式设置自动 Torrent 管理。
- AE3. **Covers R4.** 任务选择 Transmission 下载器时，开关置灰并显示「仅 qBittorrent 下载器生效」。
- AE4. **Covers R6.** 已存在于 qBittorrent 中的种子不因修改任务开关而被改动。
- AE5. **Covers R7.** 设置自动 Torrent 管理的调用抛错时，日志出现警告，添加种子仍返回 Hash，不视为失败。

### Scope Boundaries

- 不新增插件全局开关；不改 MoviePilot 下载器模块或宿主代码。
- 不回改已存在的种子；不处理 Transmission（qBittorrent 专属功能）。
- 不改现有「保存目录」「qBittorrent 分类」字段的语义。

### Dependencies / Assumptions

- 宿主 `Qbittorrent` 实例暴露 `.qbc` 客户端句柄，与现有强制汇报 Tracker 的做法一致。
- 宿主环境的 qbittorrentapi 提供 `torrents_set_auto_management`。
- qBittorrent 收到「启用自动 Torrent 管理」后会按分类的保存路径调整种子位置（分类无保存路径时用默认保存路径）。

### Sources / Research

- `plugins.v3/brushflow/__init__.py`：`__download` 的 qBittorrent 分支、`__qb_torrents_reannounce`（直接访问 `downloader.qbc` 的先例）、`BrushTaskConfig`、`TASK_CONFIG_FIELDS`。
- `plugins.v3/brushflow/models.py`：`BrushTaskPayload`。
- `plugins.v3/brushflow/src/components/TaskEditorDialog.vue`：高级 → 下载器适配区、`editor-switches`。
- `plugins.v3/brushflow/src/utils.js`：`taskDefaults`、`normalizeTask`。
- MoviePilot 宿主 `app/modules/qbittorrent/qbittorrent.py`：`add_torrent` 固定把 `use_auto_torrent_management` 设为下载器级 `_category` 并显式传给 `qbc.torrents_add`，插件无法通过 kwargs 覆盖。
- qBittorrent WebUI API 5.0 wiki：`autoTMM` 为 true 时忽略 `savepath`；`torrents/setAutoManagement` 参数 `hashes` + `enable`。
- qBittorrent 源码 `torrentimpl.cpp` `setAutoTMMEnabled`：切换启用会按分类保存路径触发存储位置调整。

---

## Planning Contract

### Key Technical Decisions

- KTD1. **添加后在 qBittorrent 侧用 `torrents_set_auto_management` 显式设置**：宿主 `add_torrent` 把 `use_auto_torrent_management` 写死为下载器级 `_category` 并显式传参，插件经 kwargs 传同名参数会冲突、`ignore_category_check` 也覆盖不了。因此在 `__download` 的 qBittorrent 分支拿到 `torrent_hash` 后，直接调用 `downloader.qbc.torrents_set_auto_management(enable=bool(task.qb_auto_tmm), torrent_hashes=[torrent_hash])`，沿用 `__qb_torrents_reannounce` 直接访问 `downloader.qbc` 的先例。 Governs R5, R6, R7.
- KTD2. **`qb_auto_tmm` 走任务配置既有链路**：字段加入 `BrushTaskPayload`、`BrushTaskConfig`、`TASK_CONFIG_FIELDS` 与前端 `taskDefaults`，与 `qb_category` 同层；不新增持久化结构。状态接口的下载器选项补充 `type` 字段（取自下载器配置），供前端判断是否为 qBittorrent。 Governs R1, R2, R4.
- KTD3. **取得种子 Hash 后设置，失败只告警**：在 `get_torrent_id_by_tag(tags=random_tag)` 返回 Hash 后调用；Hash 为空则跳过（已有错误日志）。设置失败 `logger.warning`，不改变 `__download` 的返回值。 Governs R6, R7.

### Assumptions

- 用户下载器配置中 qB 的自动种子管理开关为关闭；本功能以任务开关为准，不依赖该值。
- 任务「保存目录」在开关开启时仍会作为添加参数传入，但 qBittorrent 启用自动 Torrent 管理后会按分类保存路径调整位置。

### System-Wide Impact

- 只影响 BrushFlow 的 qBittorrent 添加种子路径与任务配置；Transmission、删种、统计、调度不变。
- 任务详情接口响应多一个布尔字段 `qb_auto_tmm`（向后兼容，缺省 false）。

### UI Design（任务编辑器 · 下载器适配）

- 位置：任务编辑器「高级」标签页 → 「下载器适配」区，`editor-switches` 行内，新开关排在「自动跳过下载提示」前。
- 页面结构：

  ```text
  下载器适配
    [qBittorrent 分类] [自动归档天数]
    [下载器标签（可选）]
    (开关) 自动 Torrent 管理   (开关) 自动跳过下载提示
    状态说明 / 警告文案（开启时显示）
  ```

- 状态文案：
  - 未启用（默认）：开关关闭，不显示附加文案。
  - 所选下载器不是 qBittorrent：开关置灰，显示 `仅 qBittorrent 下载器生效`。
  - 已启用且已填分类：`已开启：qBittorrent 按分类「{分类}」的保存路径管理新种子，任务「保存目录」不再生效。`
  - 已启用但未填分类（警告）：`已开启但未填写 qBittorrent 分类：将使用 qBittorrent 默认保存路径。`
  - 失败：设置自动 Torrent 管理失败只写 `logger.warning`，不影响种子添加。
- 首屏提示：「基础」页「保存目录」字段下方，开关开启时显示 `自动 Torrent 管理已开启，此目录对本任务新种子不再生效`，样式为 `text-body-2 text-medium-emphasis`。
- 移动端：开关位于 `editor-switches` 的 flex-wrap 行内自动换行；说明文案为块级 `text-body-2`，随容器换行，不新增输入行。

---

## Implementation Units

### U1. 任务配置字段与添加种子后的自动管理设置

- **Goal:** 任务配置能保存并读取 `qb_auto_tmm`，qBittorrent 添加种子后按开关显式设置自动 Torrent 管理，状态接口返回下载器类型。
- **Requirements:** R1, R4, R5, R6, R7
- **Dependencies:** 无
- **Files:** `plugins.v3/brushflow/models.py`，`plugins.v3/brushflow/__init__.py`，`tests/v3/brushflow/test_auto_tmm.py`（新建）
- **Approach:**
  - `BrushTaskPayload` 增加 `qb_auto_tmm: bool = False`。
  - `BrushTaskConfig` 读取 `qb_auto_tmm`（缺省 False）；`TASK_CONFIG_FIELDS` 加入 `qb_auto_tmm`。
  - `__download` 的 qBittorrent 分支在 `torrent_hash` 取得后调用新的 `__qb_set_auto_tmm(downloader, torrent_hash, task.qb_auto_tmm)`：检查 `getattr(downloader, "qbc", None)` 与 Hash，`try/except` 内调用 `qbc.torrents_set_auto_management(enable=bool(enabled), torrent_hashes=[torrent_hash])`，异常记 `logger.warning`。
  - `_build_status_data` 的下载器选项增加 `type`（下载器配置的类型），现有 `title`/`value` 不变。
  - Transmission 分支不改。
- **Patterns to follow:** `__qb_torrents_reannounce` 的 `getattr(downloader, "qbc", None)` + try/except 写法；`BrushTaskConfig.qb_category` 字段写法。
- **Test scenarios:**
  - `BrushTaskPayload` 默认 `qb_auto_tmm` 为 False，显式传 True 能保留；`BrushTaskConfig` 缺省 False、显式 True 为 True；`to_dict()` 含 `qb_auto_tmm`。
  - qBittorrent 下载且 `qb_auto_tmm=True`：`__download` 后 `downloader.qbc.torrents_set_auto_management` 被以 `enable=True`、`torrent_hashes=["hash123"]` 调用。
  - qBittorrent 下载且 `qb_auto_tmm=False`：被以 `enable=False` 调用。
  - `get_torrent_id_by_tag` 返回 None：不调用 `torrents_set_auto_management`，`__download` 返回 None。
  - `downloader.qbc` 为 None 或缺失：不抛异常，正常返回 Hash。
  - `torrents_set_auto_management` 抛异常：仍返回 Hash，`logger.warning` 被调用。
  - Transmission 下载：不调用 `torrents_set_auto_management`。
  - 状态接口的每个下载器选项含 `type`，值取自下载器配置。
- **Verification:** 新增测试通过（真实后端或 stub 基线对比）；`compileall` 通过。

### U2. 任务编辑器开关与前端默认值

- **Goal:** 任务编辑器「下载器适配」区提供「自动 Torrent 管理」开关与说明，首屏「保存目录」旁提示开关已开启，非 qBittorrent 任务置灰开关；任务默认值含 `qb_auto_tmm: false`。
- **Requirements:** R2, R3, R4
- **Dependencies:** U1
- **Files:** `plugins.v3/brushflow/src/components/TaskEditorDialog.vue`，`plugins.v3/brushflow/src/utils.js`，`tests/v3/brushflow/test_auto_tmm.py`
- **Approach:**
  - `taskDefaults` 加入 `qb_auto_tmm: false`；`normalizeTask` 的布尔字段无需额外处理（`cloneTask` 合并默认值）。
  - `TaskEditorDialog.vue` 的 advanced 窗口「下载器适配」区 `editor-switches` 里加入 `<VSwitch v-model="localTask.qb_auto_tmm" label="自动 Torrent 管理" ...>`；开启时在下方显示说明文案（已填分类为常规说明，未填分类为警告文案，见 Planning Contract 的 UI Design）。
  - 说明文字用 `text-body-2 text-medium-emphasis` / `text-warning`，不引入新组件。
  - 新增 computed：所选下载器是否为 qBittorrent（读下载器选项的 `type`）。不是时开关 `disabled` 并显示 `仅 qBittorrent 下载器生效`，此时不显示已开启说明。
  - 「基础」页「保存目录」字段所在 `VCol` 改为占满整行，字段下方在 `qb_auto_tmm` 为真时显示首屏提示。
- **Patterns to follow:** `scopeUnavailable` / `scopeUnavailableHint` 的 computed 文案写法；`editor-switches` 既有开关。
- **Test scenarios:**
  - 源码断言：`TaskEditorDialog.vue` 含 `localTask.qb_auto_tmm`、标签「自动 Torrent 管理」、未填分类时的警告文案。
  - `utils.js` 的 `taskDefaults` 含 `qb_auto_tmm: false`。
  - `normalizeTask` 后 `qb_auto_tmm` 保持布尔值。
  - 源码断言：首屏提示文案位于「保存目录」字段的同一区块内，且以 `qb_auto_tmm` 为显示条件。
  - 源码断言：开关带 `disabled` 绑定，且含「仅 qBittorrent 下载器生效」文案。
- **Verification:** 在 `plugins.v3/brushflow` 执行 `pnpm build` 更新 `dist/assets`；联邦 CSS 门禁通过。

### U3. 文档与版本

- **Goal:** 记录新开关并同步版本与构建产物。
- **Requirements:** R1, R2
- **Dependencies:** U1, U2
- **Files:** `plugins.v3/brushflow/README.md`，`plugins.v3/brushflow/__init__.py`，`plugins.v3/brushflow/package.json`，`package.v3.json`
- **Approach:**
  - 版本 6.4.18 → 6.5.0（单段单数字规则）；同步 `plugin_version`、`package.json`、`package.v3.json` 的 `version` 与 `history` 首项、README 当前版本行与升级说明条目。
  - 说明开启后由 qBittorrent 按分类保存路径管理、任务「保存目录」不再生效、只对新加入种子生效、关闭时显式关闭自动管理。
- **Test expectation:** none -- 文档与版本元数据变更，由版本门禁覆盖。
- **Verification:** `CHECK_STRICT_PLUGINS=brushflow python3 .github/scripts/check_plugin_versions.py package.json package.v2.json package.v3.json` 通过；README 含新开关说明。

## Verification Contract

- **后端语法:** `python3 -m compileall plugins.v3/brushflow`
- **插件测试:** 真实后端（NAS `mp3` 容器）运行 `tests/v3/brushflow`；本地无后端时用 stub 基线对比新增测试，不宣称全量通过。
- **前端构建:** 在 `plugins.v3/brushflow` 执行 `pnpm build`（存在 `pnpm-lock.yaml`），确认 `dist/assets` 更新。
- **版本门禁:** `CHECK_STRICT_PLUGINS=brushflow python3 .github/scripts/check_plugin_versions.py package.json package.v2.json package.v3.json`
- **联邦 CSS 门禁:** `python3 .github/scripts/check_federation_css.py`
- **空白检查:** `git diff --check`

## Definition of Done

- 任务配置有 `qb_auto_tmm`，API 可读写，默认 false。
- 任务编辑器「下载器适配」区有「自动 Torrent 管理」开关与说明，未填分类有警告；开关开启时首屏「保存目录」旁有提示；非 qBittorrent 任务开关置灰。
- qBittorrent 添加种子后按开关显式设置自动 Torrent 管理，失败只告警不影响返回。
- Transmission 与已有种子不受影响。
- 新增测试覆盖上述场景并通过；`dist/assets` 已重建；版本 6.5.0 与索引 history、README 一致，门禁通过。
