---
title: Rsync115Sync 确认后清理中转源文件 - Plan
type: feat
date: 2026-12-20
topic: rsync115sync-cleanup-verified-sources
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Rsync115Sync 确认后清理中转源文件 - Plan

## Goal Capsule

- **Objective:** 经过 MoviePilot 监听目录整理到本地中转库、再由本插件同步到 115 的媒体，在上传失败时仍有可重传的本地副本，并在确认上传成功后自动释放本地中转空间，不再因为 CD2 假成功而丢失源文件。
- **Means:** 每个目录映射新增“strm 确认成功后删除源文件”开关；清理只作用于该映射的本地源目录，并在目录级确认所有视频都已生成 strm 后执行（KTD1, KTD2）。
- **Product authority:** 用户已确认采用“本地中转库 + MoviePilot 移动整理 + 插件确认后清理”；云端 `..` 临时残留清理与自动修改 MoviePilot 配置不在本次范围。
- **Execution profile:** 单个 PR；先实现纯逻辑与测试，再接后端清理扫描与配置，最后更新配置页、文档、版本与前端构建产物。
- **Stop conditions:** 若清理逻辑无法保证只删除已确认且未在同步/冷却中的源文件，或路径归属校验存在歧义，停止并回报，不继续接入自动删除。

## Product Contract

### Summary

为 `Rsync115Sync` 的目录映射增加可选的“确认成功后删除源文件”能力：MoviePilot 监听目录改为整理到本地中转库，本插件同步到 `/CloudNAS/115`；等对应 `.strm` 生成确认上传成功后，自动清理中转库中的源文件与非视频伴生文件，释放本地空间。上传失败时源文件保留，沿用现有缺 strm 提醒与删旧重传。

### Problem Frame

`/downloads/TransferTo115/TV、Movies` 当前由 MoviePilot 直接整理到 `/CloudNAS/115/TV、Movies`，整理方式为移动：MoviePilot 把文件复制到 CD2 挂载点后即认为完成并删除原始下载文件。CD2 挂载写入成功只代表数据到达 CD2，真正上传到 115 仍可能失败并留下 `..` 临时残留。此时原始文件已被删除，插件也不认识这条路径，既无法重传，也不会发出缺 strm 提醒。

把整理目标改到本地中转库后，MoviePilot 的本地复制可靠，原始下载文件仍可按现有移动方式删除；中转库中的副本在本插件确认上传成功前一直保留，成为可重传的源文件。确认成功后若不清理，中转副本会长期占用本地磁盘，因此需要自动清理机制。

### Requirements

#### 配置与启用范围

- R1. 每个同步映射新增布尔配置 `cleanup_source`（界面文案“确认成功后删除源文件”），默认关闭；关闭或未配置时，该映射的清理行为与现有版本完全一致。
- R2. 清理只在映射同时满足 `cleanup_source=true` 且配置了非空 `strm_dir` 时生效；缺少 `strm_dir` 时不得删除任何文件，并在配置页给出明确提示。

#### 确认与清理规则

- R3. `.strm` 文件存在是视频上传成功的唯一确认判据，沿用现有 `strm_dir` 相对路径推导规则；不引入 CD2 挂载大小、残留名或其它云端可见性判据。
- R4. 清理以目录为粒度：目录内存在直接视频文件时，所有直接视频的期望 `.strm` 都存在后，该目录可清理；目录内没有直接视频文件（如剧集根目录的 `poster.jpg`、`tvshow.nfo`）时，其整棵子树内的视频全部确认后才可清理。没有任何视频的目录永不清理。
- R5. 目录可清理时，删除该目录下的所有文件（已确认视频、字幕、nfo、图片等）及因此变空的子目录；不得删除映射的 `src` 根目录本身，也不得触碰 `dest` 或 `strm_dir` 下的任何文件。
- R6. 按 R4 为该目录定义的确认范围检查：只要其中任一视频缺少 `.strm` 或命中忽略规则，或任一文件对应的 key 仍在冷却队列、补传队列、失败清单或疑似异常清单中，或任一文件的稳定性时间戳（取 mtime 与 ctime 较晚者）晚于清理静默期，整个目录本轮跳过清理。
- R7. 清理仅在同步任务未运行、且不在删旧重传删除窗口内时执行；所有删除路径必须经过映射 `src` 根的路径归属校验，不跟随符号链接，拒绝越界路径。
- R8. 清理在后台定时巡检中自动执行并受节流控制，不需要用户手动触发；清理结果写入插件日志，不新增通知或看板操作入口。

#### 配置界面与文档

- R9. 配置页每个映射卡片提供“确认成功后删除源文件”复选框和简短说明，并区分未启用、已启用且配置 strm 目录、已启用但缺少 strm 目录、配置无效四种状态；移动端遵循仓库的纵向排布与标签规则。
- R10. 使用文档说明本地中转库前置配置：MoviePilot 两个监听目录保持移动整理、整理目标改为本地中转库，再在插件新增映射并开启清理；文档同时说明清理时机、安全护栏与云端残留仍需手动处理的边界。

### Key Decisions

- **采用本地中转库，不保留 `/downloads/TransferTo115` 作为长期暂存** (session-settled: user-directed — chosen over 保留原始下载目录并靠整理历史映射源文件: 本地复制完成后即可释放下载盘空间，插件只需清理中转源目录，不依赖宿主整理历史。)
- **清理是映射级开关，默认关闭** (session-settled: user-directed — chosen over 全局开关或默认开启: 只影响明确配置为本地中转用途的映射，现有本地库映射行为不变。) Governs R1, R2.
- **非视频伴生文件随目录级确认一起清理** (session-settled: user-directed — chosen over 只清理视频文件: 避免字幕、nfo、海报长期残留占用中转空间。) Governs R4, R5.
- **`.strm` 存在是唯一成功判据** (session-settled: user-approved — chosen over 读取 CD2 挂载视图或云端大小: `.strm` 由 P115StrmHelper 在视频正确上传后生成，是现有交叉验证已验证的独立见证。) Governs R3.

### Acceptance Examples

- AE1. **Covers R1, R2, R3, R4, R5.** 映射开启清理并配置 `strm_dir`；目录内有一个视频及其 `.strm` 已存在，另有同名字幕。清理后源目录中的视频和字幕被删除，`dest` 与 `strm_dir` 文件保持不变，空目录被移除。
- AE2. **Covers R4, R6.** 同一目录有两个视频，其中一个缺少 `.strm`。即使另一个已有 `.strm`，该目录本轮不删除任何文件。
- AE3. **Covers R1, R2.** 映射未开启清理，或开启了清理但 `strm_dir` 为空。即使所有视频的 `.strm` 都存在，也不删除源目录文件。
- AE4. **Covers R6.** 目录内视频对应的 key 仍在冷却队列或同步任务正在运行。本轮跳过该目录，待队列清空、任务结束且文件稳定后再判断。
- AE5. **Covers R4, R5.** 剧集根目录只有 `poster.jpg` 与 `tvshow.nfo`，子目录 `Season 01` 的视频全部确认、`Season 02` 仍有未确认视频。`Season 01` 可清理；根目录因子树未全部确认而保留其非视频文件。
- AE6. **Covers R6.** 目录内有视频命中忽略规则，因此没有 `.strm`。该目录不清理，避免删除用户明确忽略的文件。
- AE7. **Covers R7.** 映射 `src` 内出现指向外部的符号链接或路径越界条目。清理跳过该条目，不删除映射根目录之外的文件。
- AE8. **Covers R8.** 清理执行成功或跳过时，插件日志给出本次删除文件数、跳过目录及原因；不发送额外聊天通知。
- AE9. **Covers R6.** 目录内视频的 `.strm` 是上次失败留下的旧文件，而对应 key 仍在失败清单或疑似异常清单中。即使 `.strm` 存在，该目录本轮也不清理。

### Scope Boundaries

- **Outside this product's identity:** 不清理 115 云端已有的 `..` 临时残留；不自动修改 MoviePilot 的目录监听或整理配置；不删除 `dest` 或 `strm_dir` 下的文件。
- **Deferred for follow-up:** 看板增加清理统计或手动清理按钮；按文件粒度配置保留/删除；云端残留扫描与删除。
- **Non-goals:** 不改变现有同步、冷却、对账、strm 观察与删旧重传行为；不为未开启清理的映射引入任何源文件删除路径。

### Dependencies / Assumptions

- MoviePilot 的两个监听目录整理方式保持“移动”，整理目标由用户改为本地中转库；原始下载文件在本地复制完成后由 MoviePilot 删除。
- 目标映射配置了对应的 `strm_dir`，并由 P115StrmHelper 在视频正确上传后生成 `.strm`。
- 插件配置通过既有 `sync_pairs` 持久化，`cleanup_source` 为新增字段；旧配置缺少该字段时按 `false` 处理。

### Sources / Research

- `plugins.v3/rsync115sync/strm.py`：`expected_path` 与 `classify_watch` 定义 `.strm` 期望路径与确认语义。
- `plugins.v3/rsync115sync/strm_ops.py`：`_strm_check`、`_strm_arm_watch`、`_prune_resolved_suspects` 是现有 strm 观察与结算入口。
- `plugins.v3/rsync115sync/__init__.py`：`_sync_pairs` 配置解析、源端扫描、同步任务入口、`_ingest_stamp` 稳定性时间戳与队列/失败状态；`_scheduled_sync` 调用 `_strm_check`。
- `plugins.v3/rsync115sync/src/components/Config.vue`：同步映射卡片与 `addPair` 默认字段。
- `plugins.v3/rsync115sync/USAGE.md`、`DEVELOPMENT.md`：现有 strm 交叉验证、临时残留与删旧重传说明。
- NAS 实机 `Directories` 配置确认 `upload网盘电视` / `upload网盘电影` 当前整理方式为 `move`，整理目标为 `/CloudNAS/115/TV、Movies`。

## Planning Contract

### Key Technical Decisions

- KTD1. **清理纯逻辑独立成无 I/O 模块**：新增 `cleanup.py` 承载目录可清理判定、文件选择与路径归属校验所需的纯函数；`strm_ops.py` 只负责文件系统遍历、调用与日志。纯逻辑用注入的目录列表/存在性回调测试，避免真实删除路径混入状态机。
- KTD2. **清理扫描挂在现有定时巡检，不新增服务**：在 `_scheduled_sync` 调用 `_strm_check` 之后执行带节流的清理扫描；清理扫描独立于观察/疑似清单是否为空，确保已确认目录的伴生文件能被后续轮次清理。扫描跳过 `_is_running` 为真的同步任务，并在执行期间以非阻塞方式占用执行锁，避免与同步/重传窗口交错。
- KTD3. **目录判定与稳定性护栏**：复用现有排除目录与视频扩展名口径；按 R4 范围检查目录内视频与文件状态；任一文件对应 key 在 `_pending_queue`、`_backfill_queue`、`_failed_files` 或 `_strm_suspects` 中则跳过；稳定性时间戳复用 `_ingest_stamp` 语义（`max(mtime, ctime)`），晚于静默期（默认 1 小时常量）则跳过。删除前对每个路径做 `realpath` 归属校验，不跟随符号链接。
- KTD4. **清理只删 `src` 下文件与空目录**：按目录自底向上删除文件，随后清理空子目录，但不删除映射 `src` 根目录；`strm_dir` 仅用于读取 `.strm` 存在性，`dest` 与 `strm_dir` 均不写入、不删除。
- KTD5. **配置字段透传**：`sync_pairs` 条目新增 `cleanup_source` 布尔值，后端读取时用 `pair.get("cleanup_source", False)` 兼容旧配置；配置页 `addPair` 默认 `false`，保存时原样随 `sync_pairs` 提交；`Config.vue` 在映射卡片内增加复选框与说明，并在校验提示中检查开启但缺少 `strm_dir`。
- KTD6. **前端必须重建 dist**：本次修改 `src/components/Config.vue`，按仓库规则运行 `pnpm build` 更新 `dist/assets/`，并执行联邦 CSS 门禁与版本门禁；版本号按单段单数字规则从 `0.8.8` 升至 `0.9.0`，同步更新五处版本字段。

### Assumptions

- 本地中转库目录可被插件容器读写；MoviePilot 容器内路径与插件配置路径一致。
- `.strm` 生成延迟由现有观察宽限期覆盖；清理不会早于 `.strm` 出现。
- 目录内文件在 MoviePilot 复制期间不会被插件同时删除，静默期与 `_is_running` 护栏用于覆盖残留竞态。

### System-Wide Impact

- 插件配置结构新增可选字段，旧配置向后兼容。
- 新增源文件删除路径，影响本地中转目录生命周期；不影响云端同步与 strm 生成。
- 插件版本升至 `0.9.0`，需同步 `package.v3.json` 历史记录与前端构建产物。

## Implementation Units

### U1. 清理判定纯逻辑与单元测试

- **Goal:** 提供可单测的目录清理判定：给定映射、目录树、视频扩展名、`.strm` 存在性与文件稳定性信息，返回可清理目录与待删除文件列表。
- **Requirements:** R1, R2, R3, R4, R5, R6, R7
- **Dependencies:** 无
- **Files:** `plugins.v3/rsync115sync/cleanup.py`（新建），`tests/v3/rsync115sync/test_cleanup_plan.py`（新建）
- **Approach:**
  - 纯函数接收映射信息（`src`、`strm_dir`、`cleanup_source`、视频扩展名集合）和注入的目录/文件状态回调，不直接执行删除或持久化。
  - 按目录计算直接视频与子树视频的 `.strm` 确认状态；实现 R4 的两种目录资格；对没有视频的目录返回不可清理。
  - 输出待删除文件时跳过符号链接与越界路径；对不稳定文件、忽略规则、冷却/补传/失败/疑似清单命中的目录返回跳过原因。
- **Patterns to follow:** `strm.py` 的纯逻辑与注入回调风格（`scan_candidates` / `expected_path`）；`tests/v3/rsync115sync/test_strm_state.py` 的边界穷举写法。
- **Test scenarios:**
  - 单视频 + 字幕且 strm 存在 → 返回该目录及全部文件。
  - 同目录两视频缺一个 strm → 整个目录不可清理。
  - 无视频目录 → 不可清理；根目录仅非视频文件、子树视频全确认 → 根目录可清理。
  - 视频被忽略、key 在冷却/补传/失败/疑似清单中、文件稳定性时间戳（`max(mtime, ctime)`）在静默期内 → 返回跳过及原因。
  - 文件 mtime 很旧但 ctime 很近（保留时间戳的复制）→ 仍按不稳定跳过。
  - 符号链接或越界路径 → 不进入待删除列表。
  - 未开启 `cleanup_source` 或无 `strm_dir` → 返回空清理计划。
- **Verification:** 新增纯逻辑测试覆盖上述场景并通过；模块不导入宿主运行时或执行 I/O。

### U2. 后端清理扫描、配置读取与安全护栏

- **Goal:** 在插件定时巡检中自动执行清理扫描，读取映射级开关，删除已确认目录的源文件与空目录，并输出日志。
- **Requirements:** R1, R2, R3, R4, R5, R6, R7, R8
- **Dependencies:** U1
- **Files:** `plugins.v3/rsync115sync/strm_ops.py`，`plugins.v3/rsync115sync/__init__.py`，`plugins.v3/rsync115sync/constants.py`，`tests/v3/rsync115sync/test_cleanup_sweep.py`（新建）
- **Approach:**
  - 在 `strm_ops.py` 增加清理扫描方法：节流、同步运行中跳过、遍历启用清理的映射源目录，调用 `cleanup.py` 纯逻辑，执行删除并移除空子目录，最后记录删除数/跳过目录/原因。
  - 在 `_scheduled_sync` 的 `_strm_check` 调用之后接入清理扫描；即使观察/疑似清单为空也允许执行（KTD2）。
  - 用现有 `expected_path` / 视频扩展名 / 忽略规则判断确认条件；按 key 检查 `_pending_queue`、`_backfill_queue`、`_failed_files`、`_strm_suspects` 全部状态并跳过命中目录；稳定性时间戳复用 `_ingest_stamp` 的 `max(mtime, ctime)` 语义；新增静默期与扫描间隔常量到 `constants.py`。
  - 清理扫描执行期间以非阻塞方式持有 `_lock`，与同步及删旧重传删除窗口互斥；删除前校验目标路径位于映射 `src` 根内，拒绝符号链接与越界路径；`strm_dir` 只读，绝不写入或删除 `dest`、`strm_dir` 与 `src` 根目录本身。
  - 读取映射配置时兼容旧条目缺少 `cleanup_source` 的情况。
- **Patterns to follow:** `strm_ops.py` 的 `_strm_check` 节流与异常兜底；`_scheduled_sync` 中已有巡检调用的 try/except 包装；`paths.py` 的路径归属辅助。
- **Test scenarios:**
  - 开启清理的映射：已确认目录的源文件、字幕与空子目录被删除，`dest`/`strm_dir` 文件保持不变。
  - 未开启清理或无 `strm_dir`：不删除任何文件。
  - 目录内有未确认视频、忽略视频、冷却/补传/失败/疑似清单条目或同步运行中：跳过且不删除。
  - 文件稳定性时间戳（含 ctime 兜底）未过静默期：跳过；超过静默期后下一轮可清理。
  - 旧 `.strm` 对应失败重传/疑似条目：目录跳过，不被误判为已确认。
  - 符号链接与路径越界：拒绝删除；映射 `src` 根目录本身保留。
  - 巡检调用链：`_scheduled_sync` 在观察/疑似清单为空时仍触发清理扫描，异常不阻断同步任务。
- **Verification:** 新增后端测试通过；临时目录场景验证真实删除结果；现有 `tests/v3/rsync115sync` 套件无回归。

### U3. 配置页开关、文档、版本与构建产物

- **Goal:** 让用户在映射卡片中开启清理并理解前置条件，更新使用文档，完成版本升级与 Vue 前端构建。
- **Requirements:** R1, R2, R9, R10
- **Dependencies:** U2
- **Files:** `plugins.v3/rsync115sync/src/components/Config.vue`，`plugins.v3/rsync115sync/README.md`，`plugins.v3/rsync115sync/USAGE.md`，`plugins.v3/rsync115sync/DEVELOPMENT.md`，`plugins.v3/rsync115sync/package.json`，`plugins.v3/rsync115sync/dist/assets/*`（构建产物），`package.v3.json`，`plugins.v3/rsync115sync/__init__.py`，`tests/v3/rsync115sync/test_cleanup_config_ui.py`（新建）
- **Approach:**
  - `Config.vue` 在每个映射卡片的 `all_ext` 下增加“确认成功后删除源文件”复选框；模块顶部说明区保留前置配置介绍，卡片内复选框旁给出该映射的简短状态说明；`addPair` 默认 `cleanup_source: false`。
  - 每个映射卡片自行渲染清理状态文案：未启用时说明不删除任何文件；已启用且配置了 `strm_dir` 时说明确认后删除该目录下全部文件且跳过原因查日志；已启用但缺少 `strm_dir` 时在复选框下方显示内联 `⚠️` 警告；配置无法校验时显示警告。警告复用 `rateConfigWarnings` 的内联警告样式，不放到页面顶部或折叠说明区。
  - 使用文档补充 MoviePilot 监听目录改为本地中转库、整理方式保持移动、新增同步映射并开启清理的操作步骤，以及安全护栏与云端残留边界说明。
  - 按仓库版本规则将五处版本字段统一升至 `0.9.0`，更新 `package.v3.json` 最新历史条目；运行 `pnpm build` 生成 `dist/assets`。
- **Patterns to follow:** `Config.vue` 现有 `all_ext` 复选框与 `CollapsibleNote` 说明结构；`Config.vue` 现有 `rateConfigWarnings` 内联警告模式；仓库版本升级与 Vue 构建流程（`docs/Plugin_Dev_Workflow.md`）。
- **Test scenarios:**
  - 配置页源码包含清理复选框、默认 `cleanup_source: false`、保存载荷保留该字段；开启但缺少 `strm_dir` 时在该映射卡片内产生警告；四种状态文案均有对应渲染条件。
  - 模板无超长不可断字符串，映射卡片布局符合现有配置页测试约束。
  - 版本门禁严格检查 `rsync115sync` 五处版本一致且 `package.v3.json` 最新历史为 `v0.9.0`。
  - 构建后 `check_federation_css.py` 通过，`dist/assets` 引用与新配置页一致。
- **Verification:** 配置页静态测试通过；版本门禁与联邦 CSS 门禁通过；`pnpm build` 成功且 `git diff --check` 无空白错误。

## Verification Contract

- **后端语法与编译:** `python3 -m compileall plugins.v3/rsync115sync`
- **插件测试（真实后端）:** `../MoviePilot/.venv/bin/python -m pytest tests/v3/rsync115sync`；无本地后端时在 NAS `mp3` 容器按仓库既有配方运行同一测试目录，并在报告中说明实际执行环境。
- **版本门禁:** `CHECK_STRICT_PLUGINS=rsync115sync python3 .github/scripts/check_plugin_versions.py package.json package.v2.json package.v3.json`
- **联邦 CSS 门禁:** `python3 .github/scripts/check_federation_css.py`
- **V3 导入门禁:** `python3 scripts/check_v3_imports.py`（需要宿主后端路径）
- **前端构建:** 在 `plugins.v3/rsync115sync` 目录执行 `pnpm build`，确认 `dist/assets` 已更新。
- **空白检查:** `git diff --check`

## Definition of Done

- 所有映射默认不开启清理；只有 `cleanup_source=true` 且配置 `strm_dir` 的映射才会清理源目录文件。
- 视频 `.strm` 未生成、目录内有未确认/忽略/冷却中/待同步文件、文件未过静默期或同步任务运行中时，不删除任何文件。
- 已确认目录清理后，`dest` 与 `strm_dir` 内容保持不变，映射 `src` 根目录保留，空子目录被清理。
- 配置页、使用文档、版本字段、`package.v3.json` 历史与 `dist/assets` 构建产物全部同步更新。
- 新增测试覆盖清理纯逻辑、后端扫描护栏与配置页契约；相关测试与门禁通过，或明确记录环境限制。
- 清理实现中没有遗留废弃实验代码、调试输出或未使用配置。
