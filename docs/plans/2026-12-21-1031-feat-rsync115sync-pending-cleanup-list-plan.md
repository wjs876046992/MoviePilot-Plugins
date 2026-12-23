---
title: Rsync115Sync 待清理列表 - Plan
type: feat
date: 2026-12-21
topic: rsync115sync-pending-cleanup-list
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-brainstorm
execution: code
---

# Rsync115Sync 待清理列表 - Plan

## Goal Capsule

- **Objective:** 用户在清理功能运行时能直接看到哪些已确认上传成功、正在等待清理的文件，以及还要等多久或为什么还没被清理，不必翻日志或等中转目录消失。
- **Means:** 在看板新增独立的「待清理」只读分页标签，实时展示清理已开启映射中已生成 `.strm` 但尚未删除的视频文件及其等待状态。
- **Product authority:** 用户已确认：独立标签页、按视频文件列出、只读不提供操作按钮；清理仍由后台定时扫描自动执行。
- **Stop conditions:** 若列表无法在不引入新持久化状态的前提下从现有源目录与 strm 信息推导，或展示条件会与清理实际判定不一致，停止并回报。

## Product Contract

### Summary

在看板新增「待清理」标签页，只读分页列出已开启清理的映射中、视频 `.strm` 已生成但尚未被清理的源文件；每条显示所属映射、相对路径、所在目录、确认/等待状态以及剩余等待时间或跳过原因。清理仍由后台定时扫描自动执行。

### Problem Frame

「确认成功后删除源文件」上线后，文件在 `.strm` 生成后还要经过静默期和下一次清理扫描才会被删除。这段时间里用户只能从插件日志里看清理跳过了哪些目录，无法在看板上知道哪些文件正在等待清理、还要等多久，也难以确认清理功能是否在工作。

### Requirements

- R1. 看板新增独立的「待清理」标签页，与现有「队列 / 异常清单 / 已忽略」并列，使用现有列表分页方式，每页条数与其他列表一致。
- R2. 只列出已开启「确认成功后删除源文件」且配置了 strm 目录的映射；现有未开启清理的映射（电视剧、电影、9KG 等）不产生待清理条目。
- R3. 只列出视频文件：其期望 `.strm` 已存在、源文件仍在源目录中且尚未被清理。同目录的字幕、nfo、图片等伴生文件不单独列为条目。
- R4. 每条展示所属映射、源文件相对路径、所在目录、已确认状态，以及剩余等待时间或当前等待/跳过原因（如静默期未满、等待下轮清理扫描、被冷却队列/忽略规则/同步任务/路径重叠等条件挡住）。
- R5. 列表数据由当前源目录、strm 存在性与清理判定的实时状态推导，不新增持久化清理队列状态；展示条件必须与实际清理扫描使用的判定保持一致，不能出现「列表说可清理但扫描不删」或反之的静默分歧。
- R6. 列表只读：不提供「立即清理」「暂不清理」等操作按钮，不改变现有通知与清理行为；无待清理项时显示空态。
- R7. 标签显示当前待清理数量，数量与列表当前统计一致；分页与翻页沿用现有看板列表交互。

### Key Decisions

- **新增独立「待清理」标签页** (session-settled: user-directed — chosen over 并入异常清单或队列标签: 待清理是正常流程中的等待状态，不属于异常，单独成页便于查看。) Governs R1.
- **按视频文件列出，展示所在目录** (session-settled: user-directed — chosen over 按目录列出整个待清理目录: 用户关心的是哪个视频已确认、还要等多久，目录信息用于说明清理范围。) Governs R3, R4.
- **只读列表，不提供手动操作** (session-settled: user-directed — chosen over 增加立即清理或暂不清理按钮: 清理继续由后台自动执行，避免在看板增加新的破坏性操作入口。) Governs R6.

### Acceptance Examples

- AE1. **Covers R1, R2, R3, R4.** 中转电视剧映射中某视频 `.strm` 已生成且源文件仍在静默期内，看板「待清理」标签列出该视频，显示映射、路径、所在目录、剩余等待时间，标签计数为 1。
- AE2. **Covers R3, R4, R5.** 视频 `.strm` 已生成但所在目录因命中忽略规则或仍在冷却队列而被清理扫描跳过，列表显示该视频及对应等待/跳过原因。
- AE3. **Covers R2, R6.** 现有「电视剧」映射中的视频即使 `.strm` 已生成，也不会出现在待清理列表；列表没有操作按钮。
- AE4. **Covers R5, R7.** 清理扫描删除源文件后，下一次刷新列表不再显示该文件，标签计数同步减少；没有待清理项时显示空态。

### Scope Boundaries

- **Outside this product's identity:** 不增加手动清理、暂不清理或忽略操作；不改变现有清理扫描、静默期、通知和删旧重传行为；不清理或管理 115 云端残留。
- **Deferred for later:** 待清理列表的批量选择、导出、按映射筛选等增强；清理失败或删除异常的历史记录。
- **Non-goals:** 不为待清理列表新增持久化队列或后台任务；不把非视频伴生文件单独列为待清理条目。

### Dependencies / Assumptions

- 待清理列表复用现有清理判定的源目录、strm 目录与映射配置；只对开启清理的映射生效。
- 列表刷新依赖看板现有数据加载机制，不引入新的定时任务。

### Sources / Research

- `plugins.v3/rsync115sync/cleanup.py`：目录级清理判定、静默期与跳过原因。
- `plugins.v3/rsync115sync/strm_ops.py`：`_cleanup_verified_sources` 清理扫描与 `_strm_expected_path`。
- `plugins.v3/rsync115sync/src/components/Page.vue`：现有看板标签、列表分页与状态展示。
- `plugins.v3/rsync115sync/__init__.py`：`_api_get_items` 与看板数据接口。

---

## Planning Contract

**Product Contract preservation:** Product Contract unchanged.

### Key Technical Decisions

- KTD1. **新增独立只读端点 `/pending_cleanup`**：与 `/items` 分开取数，避免把实时目录遍历塞进现有台账分页接口；只在用户首次进入该标签或手动刷新时请求，不进入 5 秒状态轮询。 Governs R1, R5, R7.
- KTD2. **复用清理判定纯逻辑，不新增持久化状态**：端点实时遍历开启清理的映射源目录，按 `cleanup.py` 的目录确认范围和跳过判定生成条目；不写台账、不落插件数据。 Governs R2, R3, R5.
- KTD3. **按视频文件展开清理目录结果**：`cleanup.py` 的 `plan_cleanup` 返回目录级计划/跳过原因，端点只为其中每个视频文件生成一条展示项；目录级跳过原因适用于该目录确认范围内的每个视频，字幕、nfo、图片不单独列项。 Governs R3, R4, R5.
- KTD4. **展示状态从实时判定派生**：`confirmed` 是每条列表项恒为真的属性（strm 已存在）；`state` 只取 `waiting_quiet`、`waiting_sweep` 或 `blocked:<reason>`。`blocked:<reason>` 对应实际清理扫描的目录级或外层跳过原因，包括忽略、冷却/补传/失败/疑似/观察中、路径不安全、路径重叠、同步中、删旧重传窗口、锁占用、清理节流未到。 Governs R4, R5.
- KTD5. **端点分页在服务端完成**：沿用 `page`/`page_size` 参数与现有列表每页 30 条；返回 `items/total/page/page_size/pages`，避免全量条目进入前端。 Governs R1, R7.

### Assumptions

- 待清理列表只在用户首次进入该标签或手动刷新时请求；目录遍历不进入 5 秒状态轮询，不新增后台任务。
- 列表显示的是当前时刻的实时推导结果，同一文件在清理完成后自然消失。

### System-Wide Impact

- 新增一个只读 API 端点和一个看板标签；不影响 `/items`、清理扫描、通知、删旧重传行为。
- 目录遍历只在首次进入待清理标签或手动刷新时触发，不进入常态轮询或同步路径。

## Implementation Units

### U1. 待清理列表纯逻辑与端点

- **Goal:** 提供从源目录、strm 与现有清理状态实时推导待清理视频条目的后端能力，并支持服务端分页。
- **Requirements:** R2, R3, R4, R5
- **Dependencies:** 无
- **Files:** `plugins.v3/rsync115sync/cleanup.py`，`plugins.v3/rsync115sync/__init__.py`，`tests/v3/rsync115sync/test_pending_cleanup_api.py`（新建）
- **Approach:**
  - 在 `cleanup.py` 增加可注入的纯函数，把目录计划/跳过原因展开为视频条目，并计算 `confirmed` / `waiting_quiet` / `waiting_sweep` / `blocked:<reason>` 状态；复用 `plan_cleanup` 对确认范围、忽略、队列占用、静默期、路径安全的判定。
  - 在插件中新增 `_api_get_pending_cleanup(page, page_size)`：遍历开启清理的映射源目录，构造与清理扫描相同的 `directories/unsafe/key_blocked/is_ignored/stable_ts` 回调，调用展开函数，排序后分页返回。
  - 端点在展开条目前读取外层清理闸门：同步中、删旧重传窗口、清理节流未到、映射源与 dest/strm_dir 重叠、与其它映射源重叠；这些闸门以 `blocked:<reason>` 应用到该映射或该目录的全部视频，不尝试抢占执行锁。
  - 新端点以普通类型声明参数并注册到 `get_api()`；只读，不写台账、不保存插件数据。
  - 条目字段包含 `key`、`pair`、`rel_path`、`dir`、`confirmed`（恒为 true）、`state`、`wait_seconds`、`reason`。
- **Patterns to follow:** `strm_ops._cleanup_verified_sources_locked` 的回调构造；`_api_get_items` 的分页返回结构和普通类型签名。
- **Test scenarios:**
  - 开启清理的映射中有 2 个视频，一个 strm 已存在但静默期未满、一个 strm 未生成 → 只返回前者，状态 `waiting_quiet` 且 `wait_seconds` 正确。
  - 视频 strm 已存在、静默期已满且所有外层闸门通过 → 状态 `waiting_sweep`。
  - 视频 strm 已存在但 key 在冷却/补传/失败/疑似/观察中清单或命中忽略规则 → 状态 `blocked:<reason>`；同一目录的其它确认视频继承同一目录级原因，不显示 `waiting_sweep`。
  - 同步中、删旧重传窗口、清理节流未到、锁占用或映射路径重叠时，该映射/目录的全部确认视频显示对应 `blocked:<reason>`。
  - 未开启清理或无 strm 目录的映射不产生条目。
  - 非视频伴生文件不单独返回；每条 `confirmed` 为 true，`state` 不是 `confirmed`；返回字段与分页边界正确。
  - 端点签名只有普通类型，能通过 FastAPI 注册约束。
- **Verification:** 新增后端测试覆盖状态推导、分页与只读契约；`compileall` 通过。

### U2. 看板「待清理」标签与分页

- **Goal:** 在看板新增独立只读标签页，加载并展示待清理条目，沿用现有分页交互。
- **Requirements:** R1, R4, R6, R7
- **Dependencies:** U1
- **Files:** `plugins.v3/rsync115sync/src/components/Page.vue`，`tests/v3/rsync115sync/test_dashboard_pending_cleanup.py`（新建）
- **Approach:**
  - 在 `v-tabs` 增加 `pending_cleanup` 标签，显示待清理数量；增加对应 `v-if="currentTab === 'pending_cleanup'"` 的列表区块。
  - 增加 `pagePendingCleanup`、`pendingCleanupPageData`、`pendingCleanupPaged` 与 `fetchPendingCleanupPage()`；在 `fetchTabItems()` 中按当前标签请求新端点，但状态轮询触发的刷新跳过待清理端点；切换标签时保持独立分页状态。
  - 每条仅展示映射、相对路径、所在目录、状态文案与等待信息；不放任何操作按钮，空列表显示空态。
  - 现有全局批量选择栏在 `pending_cleanup` 标签下隐藏，避免从只读标签触发「同步选中」或删除类操作。
  - 在 `goToPage()` 增加 `pending_cleanup` 分支，翻页与跳转时调用 `fetchPendingCleanupPage()`。
  - 模板文本与 chip 遵循现有移动端断行和布局约束。
- **Patterns to follow:** `watchingPaged` / `strmPaged` 的独立分页状态；现有 `goToPage` 与 pager-bar 结构。
- **Test scenarios:**
  - 页面源码包含 `pending_cleanup` 标签、对应列表区块、空态和分页控件。
  - 列表区块不含 `立即清理`、`暂不清理`、`忽略` 等操作按钮。
  - `fetchTabItems()` 在切换到待清理标签时请求 `/pending_cleanup` 且不请求不存在的新持久化状态端点。
  - 分页状态与 `watchingPaged` / `strmPaged` 独立，不共用一个 pager；`goToPage('pending_cleanup', ...)` 会触发对应取数。
  - 即使其它标签处于选择模式，切换到待清理标签后全局批量选择栏与「同步选中/删旧重传」按钮不可见。
- **Verification:** 静态前端测试通过；`pnpm build` 后 `dist/assets` 更新；联邦 CSS 门禁通过。

### U3. 文档与版本

- **Goal:** 记录新标签的用途与边界，并完成版本与前端构建产物同步。
- **Requirements:** R1, R6, R7
- **Dependencies:** U1, U2
- **Files:** `plugins.v3/rsync115sync/USAGE.md`，`plugins.v3/rsync115sync/README.md`，`plugins.v3/rsync115sync/DEVELOPMENT.md`，`docs/Development_Log.md`，`plugins.v3/rsync115sync/__init__.py`，`plugins.v3/rsync115sync/package.json`，`package.v3.json`，`plugins.v3/rsync115sync/src/components/Config.vue`，`plugins.v3/rsync115sync/dist/assets/*`
- **Approach:**
  - 在使用文档说明待清理标签的用途、展示字段、状态含义、只读边界和与后台清理的关系。
  - 按仓库单段单数字规则将版本从 `0.9.1` 升至 `1.0.0`，同步五处版本字段、索引 history、开发日志与 Vue 构建产物；这是代码与前端产物的版本同步，不代表立即部署或发版，部署前仍按仓库规则单独确认 alpha/稳定版本。
- **Patterns to follow:** 既有版本升级与 Vue 构建流程；开发日志条目格式。
- **Test scenarios:**
  - 版本门禁对 `rsync115sync` 严格通过；`Config.vue` chip、package.json、plugin_version、package.v3.json 版本与 history 一致。
  - 文档包含待清理标签说明与只读边界。
- **Verification:** 版本门禁、联邦 CSS 门禁、`git diff --check` 通过；前端 `pnpm build` 成功。

## Verification Contract

- **后端语法与编译:** `python3 -m compileall plugins.v3/rsync115sync`
- **插件测试（真实后端或 stub）:** `PYTHONPATH=.testhost uv run --with pytest pytest tests/v3/rsync115sync --noconftest -q`；本地 stub 下以新增测试和失败集合为准，不宣称完整后端测试通过。
- **前端构建:** 在 `plugins.v3/rsync115sync` 执行 `pnpm build`，确认 `dist/assets` 已更新。
- **版本门禁:** `CHECK_STRICT_PLUGINS=rsync115sync python3 .github/scripts/check_plugin_versions.py package.json package.v2.json package.v3.json`
- **联邦 CSS 门禁:** `python3 .github/scripts/check_federation_css.py`
- **空白检查:** `git diff --check`

## Definition of Done

- 看板新增独立「待清理」标签，数量、分页、空态与只读展示均可用。
- 待清理条目只来自开启清理的映射中的视频文件，展示确认状态与等待/跳过原因。
- 列表由实时状态推导，不新增持久化清理队列；不改变后台清理、通知和删旧重传行为。
- 相关后端与前端测试通过，版本升至 `1.0.0`，五处版本字段与索引 history 一致，`dist/assets` 已重建。
- 所有门禁通过或以环境限制明确说明；无废弃实验代码残留。
