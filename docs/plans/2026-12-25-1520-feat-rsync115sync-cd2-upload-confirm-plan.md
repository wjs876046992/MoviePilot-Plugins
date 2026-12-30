---
title: Rsync115Sync CD2 云端确认（独立上传闭环）- Plan
type: feat
date: 2026-12-25
topic: rsync115sync-cd2-upload-confirm
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Rsync115Sync CD2 云端确认（独立上传闭环）- Plan

## Goal Capsule

- **Objective:** 开启「CD2 云端确认」后，Rsync115Sync + CD2 单独就能完成上传闭环——rsync 写入 CD2 挂载点后，通过 CD2 gRPC API 确认文件真的到了 115 云端（上传队列状态 + 115 云端目录强制刷新核验文件名/大小/小文件 SHA1），确认成功才落 `done` 并放行源文件清理，失败/超时能识别、重试与通知；不再依赖 P115StrmHelper / LitePan 生成 `.strm` 作为上传成功判据。
- **Means:** 复用现有 CD2 gRPC-web 客户端（`cd2.py`）与 `pending_verify` / `failed` 状态机；新增确认巡检（`GetUploadFileList` 分页 + `GetSubFiles(forceRefresh=true)` 按目录批量核验），新增独立定时服务与配置项。
- **Product authority:** 用户已确认：需要 Rsync115Sync + CD2 完全独立、闭环上传文件的方案；CD2 本体闭源不能改，走 CD2 官方 API 外挂式实现；`.strm` 交叉验证保留为另一种可选确认方式，不要求卸载 strm 生成器。
- **Stop conditions:** 若实现需要修改 CD2 本体、直连 115 Open API 绕过 CD2、或引入新的台账状态/表结构，停止并回报。若真机验证发现 CD2 1.1.2 的 `GetUploadFileList` 分页或 `GetSubFiles(forceRefresh=true)` 行为与调研不符，停止并回报。
- **Execution profile:** 按仓库流程先确认 UI 设计与计划再实现；先按 alpha 交付（版本字段不动、不发市场、不部署，除非用户明确要求部署）；实现与文档同批提交，确认正式发版时再升版本并重建 `dist/`。

## UI Design（先定界面）

### 配置页 `Config.vue`（首屏，位于「目录映射」模块之后）

现有「strm 交叉验证」模块升级为「上传确认」模块，包含两张卡片：

```
┌─ 上传确认 ───────────────────────────────────────────────────┐
│ [卡片 A] ☁️ CD2 云端确认（不依赖 strm 插件）        [新]       │
│  同步完成后通过 CD2 API 核对文件是否真的到了 115 云端；       │
│  确认成功后才放行清理源文件，不依赖任何 strm 生成插件。        │
│                                                              │
│  启用 CD2 云端确认                                 [switch]  │
│  ├─ 状态提示（四态，见下）                                     │
│  ├─ CD2 API 地址     [_________________________]             │
│  ├─ API Token        [_________________________]             │
│  │   （与下方「上传中文件不判疑似」共用同一连接；             │
│  │     任一开关开启时显示）                                   │
│  ├─ 确认超时（分钟）  [ 120 ]                                │
│  └─ 当前状态：待确认 N 个 / 最近确认时间                       │
│                                                              │
│ [卡片 B] 📺 strm 交叉验证（原有）                              │
│  （当 CD2 云端确认开启时，卡片顶部显示提示：                  │
│    「已启用 CD2 云端确认：上传成功判定由它接管，              │
│      strm 交叉验证暂停」；开关仍可查看但不再参与判定）         │
│  启用 strm 交叉验证 / 观察宽限期 / 上传中文件不判疑似         │
│  高级区：催办时段、依赖说明、补生成前提                        │
└──────────────────────────────────────────────────────────────┘
```

**字段位置与首屏准入：**

| 字段 | 位置 | 首屏 | 说明 |
|---|---|---|---|
| 启用 CD2 云端确认 `cd2_confirm_enabled` | 卡片 A 第一行 | 是 | 「要不要用这个功能」 |
| CD2 API 地址 / Token | 卡片 A，`cd2_confirm_enabled \|\| cd2_query_enabled` 时显示 | 是 | 从原 strm 卡片移出共用，避免重复填写 |
| 确认超时（分钟）`cd2_confirm_timeout_minutes` | 卡片 A，启用后显示 | 是 | 直接影响误报/失败判定 |
| 当前状态 | 卡片 A 底部 | 是 | 状态提示必须独立存在，不依赖待确认数量 |
| 哈希校验上限（MB）`cd2_confirm_hash_max_mb` | 卡片 A 的高级设置折叠区 | 否 | 调优参数；默认 50，0=不校验哈希 |

**CD2 云端确认的四态文案（必须互不混淆）：**

| 状态 | 文案 | 配色 |
|---|---|---|
| 未启用 | 未启用 CD2 云端确认：上传成功仍以 `.strm` 文件为准 | 中性 |
| 已启用但缺前置条件 | 已开启，但尚未填写 CD2 API 地址或 Token，实际未生效 | 警告 |
| 已启用且生效 | 已启用：同步完成后自动确认 115 云端文件（待确认 N 个） | 成功/中性 |
| 查不到/失败 | 上次 CD2 查询失败（已按待确认处理，稍后重试）：`<原因>` | 警告 |

**移动端形态：** 新增输入行一律 `setting-row-stacked` 纵向排布；标签放框外 `.stacked-label`，不用 `label=`；URL 使用 `wrap-anywhere`；状态提示文案不含 Markdown。

### 看板 `Page.vue`

- 顶部「待观察」卡片在 CD2 确认模式下文案改为「CD2 待确认」，数量 = `pending_verify` 条目数。
- 状态横幅：启用 CD2 确认时显示「CD2 云端确认已启用：同步完成后核对 115 云端文件（待确认 N 个）」；若上次查询失败显示原因；若缺 Token 显示警告。横幅独立于待确认数量（不能嵌在 `v-if="watchingCount"` 里）。
- 异常清单：新增 `cd2_upload_failed` → 「CD2 上传失败」、`cd2_upload_timeout` → 「CD2 确认超时」两种原因文案；原有 missing/corrupt 不变。
- 图例中「观察中」在 CD2 模式下改为「待确认」；原有 strm 模式不变。

## Product Contract

### Summary

在 Rsync115Sync 中新增「CD2 云端确认」：同步成功后，通过 CD2 的 gRPC API 跟踪上传任务（`GetUploadFileList`），在任务完成/消失后对 115 云端父目录做 `forceRefresh` 核验（`GetSubFiles`），精确匹配文件名 + 大小 +（小文件）SHA1 后判定上传成功；失败/超时进入既有失败清单并复用自动/手动重试；清理源文件的确认闸门接受 CD2 云端确认结果，不再要求 `.strm` 存在。

### Problem Frame

当前上传成功的唯一见证是 `.strm` 存在，而 `.strm` 必须由外部生成器（P115StrmHelper 生活事件或 LitePan 扫描/联动）产出。结果：
1. 上传闭环依赖外部插件；没有 strm 生成器时，文件即使已完整到达 115，也会在宽限期后判疑似、清理源文件永不执行。
2. 挂载点大小对账在 rsync 写完瞬间就通过（实测 0.7 秒），而 CD2 要等 `upload_delay_secs=10` 才开始上传；CD2 上传失败（日志中 nfo 的 CallbackFailed/404）不会主动暴露。
3. 2026-12-25 真机实测确认 CD2 API 可用且能区分云端真实状态：`GetUploadFileList` 返回任务状态机（0 等待预处理 → 1 预处理 → 7 队列 → 3 传输 → 5 完成，随后从队列消失）；`GetSubFiles(forceRefresh=true)` 实时请求 115 Open 目录，返回 `isCloudFile=1`、`size`、`fileHashes` SHA1；新建目录的普通查询可能命中负缓存，必须强刷。

### Requirements

**配置与开关**

- R1. 新增全局配置：`cd2_confirm_enabled`（默认关闭）、`cd2_confirm_timeout_minutes`（默认 120，范围 10–1440）、`cd2_confirm_hash_max_mb`（默认 50，0 表示不校验哈希，范围 0–1024）。与既有 `cd2_api_url`、`cd2_api_token` 共用 CD2 连接；四项在 `__init__` 默认属性、`init_plugin` 读取、`_api_get_config` 返回、`_api_save_config` 赋值回写四处同步。
- R2. 启用 CD2 云端确认后，同步成功（rsync 成功 + 挂载点大小对账通过）的**所有文件**（视频与伴生文件，忽略清单除外）进入 `pending_verify`（待确认），不再以 `.strm` 是否存在作为上传成功判据；`strm 交叉验证` 暂停，不参与判定，也不产生 strm 疑似清单。关闭该开关后恢复原有 strm 交叉验证行为。
- R3. CD2 API 地址或 Token 缺失时，开关可保存但状态为「已开启，实际未生效」；待确认条目保留、不判失败，直到配置完整。

**确认流程与判据**

- R4. 确认巡检先调用 `GetUploadFileList`（分页拉取全部任务，兼容 CD2 1.2.0 起 `getAll` 不再支持的说明）匹配待确认文件的云端目标路径：
  - 在传状态（0/1/3/4/7）→ 继续等待，展示进度；
  - `Finish(5)` 或任务不在队列中 → 进入云端核验；
  - `Error(9)`/`FatalError(10)`/`Cancelled(2)`/`Ignored(8)` → 先做一次云端核验；云端缺失才判失败（原因取 CD2 `errorMessage`）；`Skipped(6)` → 云端核验，缺失则保留待确认直到超时。
- R5. 云端核验按云端父目录批量调用 `GetSubFiles(云端父目录, forceRefresh=true)`（每次调用 1 个 115 Open API 请求），要求精确文件名、`isCloudFile=1`、大小与源文件一致；当文件大小 ≤ `cd2_confirm_hash_max_mb` MB 且云端返回 SHA1（HashType=2）时，再比对本地流式计算的 SHA1（不区分大小写）。全部匹配才确认成功。**绝不**用 CD2 挂载视图或非强刷缓存查询作为判据。
- R6. 确认成功：台账落 `done`（记 `verified_at`），移出待确认清单，记录日志（含文件名、大小/哈希核对结果）。

**失败、超时与重试**

- R7. 失败/超时判定：
  - CD2 任务失败且云端核验缺失 → 立即判失败，原因 `cd2_upload_failed`（保留 CD2 错误文本）；
  - 超过 `cd2_confirm_timeout_minutes` 仍未确认（无论仍在队列中或未出现在队列中）→ 判失败，原因 `cd2_upload_timeout`；
  - CD2 API 不可达/Token 无效/返回错误 → **不改判**（fail-open），保持待确认，进入既有静默期并记一条 warning。
- R8. 失败条目进入既有失败清单（`_failed_files`），复用现有失败通知、`auto_retry_enabled`/`auto_retry_limit` 自动重试预算、看板异常清单与手动重试；手动重试与自动重试在重传前，对 `cd2_upload_failed`/`cd2_upload_timeout` 条目先经既有 `_delete_dest_files_for_retry` 删除挂载点目标文件（其护栏不变：源文件必须存在、精确路径对齐），再执行 rsync 重传；重传成功后重新进入待确认。

**清理闸门与可见性**

- R9. `cleanup_source` 的确认闸门：CD2 确认模式下，视频只要在台账中为 `done`（CD2 确认成功）即视为已确认上传，可被清理；不要求映射配置 `strm_dir`，也不读 `.strm` 文件。未确认/待确认/失败/忽略的条目不清理。`strm_dir` 未配置时清理扫描不再跳过该映射。原有路径重叠护栏不变。
- R10. 配置页、看板展示 R2–R7 的四态与失败原因；文案遵守仓库规则（无 Markdown、不写内部术语）；新增测试覆盖静态断言。
- R11. 确认巡检作为独立定时服务注册（仅 `cd2_confirm_enabled` 时；默认 `*/5 * * * *`，内部节流），无待确认条目时直接返回、不调用 CD2；`_scheduled_sync` 入口仍可顺带触发但受同一节流保护。原 strm 巡检节流与行为在 strm 模式下不变。
- R12. 兼容与边界：不删除云端已有文件（重试删除仅在云端核验确认缺失后进行）；不修改 CD2 本体；不新增台账状态或表结构；不依赖 CD2 PushMessage/Webhook（免费版不可用/Pro）；不做历史文件全量回溯确认（只处理启用后同步成功进入待确认的条目）。

### Key Decisions

- **用 CD2 云端核验替代 `.strm` 作为独立上传确认** (user-directed)。Governs R2, R4, R5.
- **观测点必须是 `GetSubFiles(forceRefresh=true)` 的 115 云端实时目录，不是挂载视图** (repo lesson: v0.3.0 删除的「云端可见性」因挂载视图对改名失败无鉴别力；云端精确文件名 + 大小 + SHA1 有鉴别力)。Governs R5.
- **复用 `pending_verify` 状态与 `_strm_watch` 作为待确认清单，不新增台账状态**：模式由全局开关决定，避免数据迁移与大面积状态分支。Governs R2, R3, R9.
- **确认覆盖所有同步文件（视频 + 伴生文件）**：实测 CD2 上传失败发生在 nfo 等小文件上；全部确认才能称「文件正确上传」。Governs R2, R5.
- **复用失败清单与既有重试预算/通知，新增 `fail_reason` 两个取值**：不另造重试机制。Governs R7, R8.
- **CD2 确认与 strm 交叉验证互斥**（开启确认时 strm 验证暂停，避免两套判据冲突）。Governs R2, R10.
- **云端强刷按目录批量、节流并退避**：CD2 与 LitePan 共享 115 Open 账号配额，不能每轮每文件强刷。Governs R5, R11.

### Acceptance Examples

- AE1 (R2, R4, R5, R6): 开启 CD2 确认，同步一个视频 + 同名 nfo。两者进入待确认；队列显示传输中时不判失败；完成后队列消失，强刷云端父目录看到两文件（`isCloudFile=1`、大小一致、小 nfo 的 SHA1 一致）→ 两者落 `done`，待确认清零。
- AE2 (R5): 小文件云端 SHA1 与本地不一致（同大小不同内容）→ 不确认，保留待确认；超时后判 `cd2_upload_timeout`。
- AE3 (R4, R7, R8): CD2 任务 `Error`/`FatalError` 且强刷云端无文件 → 立即进入失败清单（`cd2_upload_failed`，含 CD2 错误文本）；自动重试开启时下一轮重试先删除挂载目标文件再重传，成功后重新进入待确认并最终确认。
- AE4 (R7): 任务一直 `Transfer` 超过确认超时 → 判 `cd2_upload_timeout`。
- AE5 (R3, R7): CD2 地址错误/Token 无效 → 待确认保留、不误判；日志记一条 warning 并进入静默期；修复配置后恢复确认。
- AE6 (R9): `cleanup_source` 开启且未配置 `strm_dir`，CD2 确认成功的视频源文件被清理；待确认/失败/忽略的保留。
- AE7 (R2): 关闭 CD2 确认 → 行为回到原 strm 交叉验证（宽限期、疑似清单、删旧重传均不变）。

### Scope Boundaries

- **Outside this product's identity:** 不生成 `.strm`、不改 strm 生成器；不修改 CD2 本体；不直连 115 API；不做跨云复制/下载回读校验。
- **Deferred to later:** 大文件 SHA1 校验（默认只对小文件）、CD2 PushMessage 实时流（Pro 限制）、按映射单独配置确认策略、确认历史统计面板。
- **Non-goals:** 不新增台账状态/表；不替换现有 strm 交叉验证代码（仅模式切换）；不做全库历史文件确认。

### Dependencies / Assumptions

- CD2 1.1.2 真机实测（2026-12-25）：`GetUploadFileList`、`GetSubFiles(forceRefresh=true)`、`GetMountPoints`、`FindFileByPath` 经 gRPC-web 可用；`GetAllTasksCount.uploadFileStatusChanges` 实测始终为空，不采用；`FindFileByPath` 无强刷参数且会缓存负结果，不采用；`GetSubFiles` 返回 `isCloudFile=1`、`size`、`fileHashes[SHA1]`。
- CD2 1.2.0 文档标注 `GetUploadFileList.getAll` 当前不支持，必须用 `itemsPerPage`/`pageNumber` 分页（1.1.2 上分页参数已验证空队列可调用，非空分页需实现阶段真机验证）。
- 115 Open 配额：CD2 与 LitePan 使用同一 115 Open 账号，云端强刷要按目录合并、节流（建议同目录最小 60 秒，未命中退避至 5/15 分钟）。
- 本地源文件大小以 `os.stat` 为准；小文件本地 SHA1 流式计算，大文件不计算。

### Sources / Research

- `plugins.v3/rsync115sync/cd2.py`（gRPC-web 客户端、`parse_upload_list`、`IN_FLIGHT_STATUSES`、`dest_paths_for_key`、`call_grpc_web` 只取首帧）、`cd2_ops.py`（三态 `_cd2_uploads`、`_cd2_in_flight_for`、`_cd2_hold_failed_settlement`、`_cd2_failed_for`）、`strm_ops.py`（`_strm_check`、`_strm_arm_watch`、`_settle_candidate_batch`、`_scan_cleanup_pair`、`_delete_dest_files_for_retry`）、`__init__.py`（`_mark_failed`、失败结算、`_scheduled_sync`、`get_service`、`_cleanup_verified_sources`）、`cleanup.py`（`_confirmed_videos`）。
- 2026-12-25 实测记录：1KB/32KB/64KB 测试文件经 CD2 挂载写入后的状态轨迹、`GetSubFiles(forceRefresh=true)` 与缓存查询差异、SHA1 一致；日志 `JUR-958-破解-C.nfo` 上传失败后最终上云。
- 现有计划格式参照 `docs/plans/2026-12-24-1731-feat-rsync115sync-sidecar-copy-plan.md`；工作流约束见 `docs/Plugin_Dev_Workflow.md`。

---

## Planning Contract

### Key Technical Decisions

- KTD1. **纯协议/匹配逻辑放 `cd2.py`**：新增 `call_grpc_web_stream`（收集多帧消息）、`encode_sub_files_request`、`parse_sub_files`、`match_cloud_file`、`find_upload_task`（匹配任意状态任务）、`local_sha1`；`fetch_upload_queue` 改为分页拉取（`itemsPerPage=200`、`pageNumber` 递增直到收齐 `totalCount` 或空页），保留原有解析与状态常量。新增 `fetch_sub_files(base_url, token, path, force_refresh=True)`。全部无 `app.*` 依赖，可 `--noconftest` 测试。
- KTD2. **确认状态机放 `cd2_ops.py`**：新增 `_cd2_confirm_check()`，复用 `_cd2_uploads` 三态缓存与静默期；按 `dest_paths_for_key` 匹配云端路径；按父目录合并强刷请求并做每目录节流/退避（内存字典，重启后重置）；成功走 `_store_mod.retire_key(self._strm_watch, k, ...)` 落 `done`（记 `verified_at`）；失败走 `self._mark_failed(k, reason, ...)` 并记错误文本；超时统一按 `synced_at`（`_strm_watch[key]` 时间戳）计算。所有新逻辑用 `getattr` 兼容 `__new__` 最小实例。
- KTD3. **模式切换点集中在三处**：`_settle_candidate_batch`（CD2 模式下所有成功且未忽略的 key 都返回为待确认，不再把非视频直接落 `done`）、`_strm_arm_watch`/新 `_cd2_confirm_arm`（CD2 模式不要求 `strm_dir` 和视频扩展名）、`_strm_check`（CD2 模式改走 `_cd2_confirm_check` 或跳过 strm 巡检；原 strm 逻辑保持不动）。`_cd2_enabled()` 改为 `(_cd2_query_enabled or _cd2_confirm_enabled) and url`。
- KTD4. **重试复用失败清单**：`_mark_failed` 写入新原因 `cd2_upload_failed`/`cd2_upload_timeout`；在 `_execute_sync` 的 retry 模式中，对上述原因的目标 key 先调用既有 `_delete_dest_files_for_retry`（保留其前置护栏）再 rsync；重传成功后经 `_settle_candidate_batch` + 待确认登记重新进入确认流程。`_last_status` 投影与看板失败原因映射同步新增两种取值（`store.py` 新增 `FAIL_CD2_FAILED`/`FAIL_CD2_TIMEOUT` 常量；不改表结构）。
- KTD5. **清理闸门适配**：`_scan_cleanup_pair` 的确认回调在 CD2 模式下改为 `_is_cd2_confirmed(rel)`（台账 `status == done` 且有 `verified_at`）；CD2 模式下允许 `strm_dir` 为空时执行清理（仍要求 `cleanup_source` 开启、源目录有效、路径重叠护栏）；`_cleanup_verified_sources` 与 `_collect_pending_cleanup_items` 共用同一回调。原 strm 模式回调不变。
- KTD6. **独立定时服务**：`get_service()` 在 `cd2_confirm_enabled` 时追加 `Rsync115Sync_Cd2Confirm`（cron `*/5 * * * *`），入口做异常兜底与节流；无待确认条目直接返回。`_scheduled_sync` 开头在 CD2 模式下调用 `_cd2_confirm_check()`（有节流，避免重复）；原 `_strm_check` 仅在非 CD2 模式运行。
- KTD7. **配置读写四处同步 + UI 四态**：`__init__`、`init_plugin`、`_api_get_config`、`_api_save_config` 增加新字段；`_api_get_config`/`_api_get_status` 增加只读状态字段（`cd2_confirm_pending`、`cd2_confirm_last_error` 等）。`Config.vue` 新增卡片 A 与共享 CD2 连接字段（两开关任一开启时显示），卡片 B 在确认启用时显示暂停提示；`Page.vue` 更新卡片文案/横幅/失败原因。改完 `pnpm build` 并跑联邦 CSS 门禁。
- KTD8. **强刷成本控制**：仅当队列任务为 `Finish`/消失/失败/超时复核时才调用 `GetSubFiles(forceRefresh=true)`；同目录合并一次请求；同目录最小刷新间隔 60 秒，未命中时退避（60s → 5min → 15min 上限）；队列查询失败/静默期不改判。记录 `cd2_confirm_last_error` 供 UI 显示。

### High-Level Technical Design

```mermaid
flowchart TB
  S[rsync 写入 CD2 挂载点 + 挂载大小对账通过] --> M{cd2_confirm_enabled?}
  M -->|否| W[原 strm 交叉验证: 登记 .strm 观察]
  M -->|是| P[登记待确认 pending_verify\n(所有同步文件, 忽略清单除外)]
  P --> Q[定时服务 */5 + 节流: GetUploadFileList 分页]
  Q --> T{匹配到上传任务?}
  T -->|在传 0/1/3/4/7| WAIT[继续待确认\n显示进度]
  T -->|Finish 5 / 任务消失 / 失败状态| V[按云端父目录合并\nGetSubFiles forceRefresh=true]
  V --> MATCH{精确文件名+isCloudFile+大小\n小文件 SHA1 匹配?}
  MATCH -->|是| DONE[retire → done, verified_at\n移出待确认, 清理闸门放行]
  MATCH -->|否, 未超时| WAIT
  MATCH -->|否, 超时| FAIL[标记 failed\ncd2_upload_failed / cd2_upload_timeout]
  FAIL --> R[既有失败通知 + 自动/手动重试\n重试前删挂载文件再 rsync]
  R --> P
```

### Assumptions

- CD2 上传队列在挂载写入后约 10 秒（`upload_delay_secs`）才出现任务，待确认初期的"队列中无任务"属正常，不能立刻判失败；只有云端核验缺失且超过确认超时才判失败。
- `GetSubFiles(forceRefresh=true)` 会真实请求 115 Open API；按目录合并与节流后，单批同步通常只需少量请求。
- 本地源文件在待确认期间仍存在（清理只对已确认文件执行）；源文件消失时按既有 `SOURCE_GONE` 逻辑移出待确认（不计失败）。

### System-Wide Impact

- 影响同步成功结算（非视频不再立即 done）、`_strm_check` 行为（CD2 模式改走确认巡检）、失败清单（新增两种原因）、清理闸门（CD2 模式无需 `strm_dir`）、新增定时服务与配置项、看板/配置页文案。
- 不影响原 strm 模式下的任何行为；不改变上传队列、冷却、限流、对账、伴生文件复制逻辑。

## Implementation Units

### U1. `cd2.py` 协议扩展与纯函数

- **Goal:** 提供分页上传队列、`GetSubFiles` 流式解析、云端文件匹配与本地 SHA1 计算的纯函数，供确认巡检与测试调用。
- **Requirements:** R4, R5
- **Dependencies:** 无
- **Files:** `plugins.v3/rsync115sync/cd2.py`，`tests/v3/rsync115sync/test_cd2_confirm.py`（新建）
- **Approach:**
  - 新增 `call_grpc_web_stream(base_url, method, payload, token, timeout)` 返回全部消息帧（保持 `call_grpc_web` 行为不变）；`GetSubFiles` 用流式调用。
  - 新增 `encode_sub_files_request(path, force_refresh)`（字段 1 字符串、字段 2 bool）、`parse_sub_files(messages)`（解析 `SubFilesReply` 内 `CloudDriveFile`：id/name/size/is_directory/is_cloud_file/sha1，字段 1/2/4/30/34/70；`fileHashes` map 取 key=2 的 SHA1）。
  - 新增 `match_cloud_file(files, name, size, sha1=None)`：精确名称 + `is_cloud_file` + 大小一致；给了本地 sha1 且云端有 sha1 时比对（忽略大小写）；云端无 sha1 时按大小匹配并返回匹配信息供日志说明。
  - 新增 `find_upload_task(candidates, uploads)`：与 `find_in_flight` 同样的归一化精确匹配，但不限状态，返回首个匹配任务或 None。
  - 新增 `local_sha1(path, chunk_size=1MB)` 流式计算；`fetch_upload_queue` 改为分页拉取（`itemsPerPage=200`、逐页 `pageNumber` 递增，收齐 `totalCount` 或空页停止；请求字段使用 `getAll=False`）。
  - 捕获/使用 2026-12-25 真机 `GetSubFiles` 响应帧作为真实报文测试夹具（如无法保存原始字节，用逐字段构造的 protobuf 并注明来源）。
- **Test scenarios:**
  - 分页请求编码：第 0/1 页字段正确；`parse_upload_list` 对多页合并结果解析正确；原有 `test_cd2_query.py` 的真实报文用例仍通过。
  - `parse_sub_files`：解析含 `isCloudFile=1`、`size`、`fileHashes{SHA1}` 的真实/构造响应；缺省布尔字段按 proto3 处理。
  - `match_cloud_file`：名称/大小匹配成功；大小不符/非云文件/名称不同失败；SHA1 大小写不敏感；云端无 SHA1 时仅大小匹配。
  - `find_upload_task`：任意状态任务可匹配；路径归一化与既有 `dest_paths_for_key` 输出一致。
  - `local_sha1`：与 `hashlib.sha1` 结果一致（小文件分块）。
- **Verification:** `test_cd2_confirm.py` 与 `test_cd2_query.py` 在 `--noconftest` 下通过；真机验证分页在非空队列下的行为（实现阶段用 NAS 小文件测试，遵循用户授权）。

### U2. `cd2_ops.py` 确认巡检状态机

- **Goal:** 在 CD2 模式下把待确认文件推进到「确认成功」或「失败」，并控制强刷节流与 fail-open。
- **Requirements:** R4, R5, R6, R7, R8, R11
- **Dependencies:** U1
- **Files:** `plugins.v3/rsync115sync/cd2_ops.py`，`plugins.v3/rsync115sync/constants.py`，`tests/v3/rsync115sync/test_cd2_confirm.py`
- **Approach:**
  - 新增 `_cd2_confirm_enabled` 判断与 `_cd2_confirm_check(force=False)`：节流（如 60 秒）、无待确认直接返回；取 `_cd2_uploads(force=True)` 与 `_cd2_mount_map()`；按 key 计算 `dest_paths_for_key`；`find_upload_task` 匹配。
  - 在传状态（`IN_FLIGHT_STATUSES`）→ 记录进度（供状态展示）并继续；`Finish`/无任务/失败状态 → 收集待云端核验 key。
  - 云端核验：按云端父目录分组，每目录调用 `fetch_sub_files(dir, force_refresh=True)`（每目录节流 + 退避）；对每个 key：源文件 `os.stat` 大小、必要时 `local_sha1`，`match_cloud_file` 判定；成功则 `_store_mod.retire_key(self._strm_watch, key, verified_at=now)`（并清 `_strm_gen_requested`），记 info 日志。
  - 失败判定：任务 `Error/FatalError/Cancelled/Ignored` 且云端核验缺失 → `_mark_failed(key, FAIL_CD2_FAILED, ...)` 并记录 `last_error`（可存于 `_failed_files` 的 reason/附加字段或日志；保持 ledger 列兼容）；`Skipped` 缺失保留待确认；超时（`now - synced_at >= timeout`）→ `_mark_failed(key, FAIL_CD2_TIMEOUT)`；通知复用既有失败通知路径（实现时确认在 `_strm_check` 之外由何处触发失败通知，必要时提供调用）。
  - CD2 API 失败/静默期 → 记 `_cd2_last_error`，不改判；提供只读状态访问（待确认数、最近错误）给 API。
- **Test scenarios:**
  - 在传状态不判失败、不移出待确认；Finish 后强刷匹配成功 → 落 done 并移出待确认。
  - 任务消失 + 云端核验匹配成功 → 确认；云端缺失 → 保持待确认，超时后进入 failed（原因正确）。
  - `Error` 状态 + 云端缺失 → 立即 failed；`Error` 但云端存在 → 确认成功。
  - `Skipped` + 云端存在 → 确认；缺失 → 保持待确认直到超时。
  - CD2 查询异常（`CloudDrive2Error`）→ 无状态变化、记录错误与静默期。
  - 同目录多个 key 合并为一次 `fetch_sub_files` 调用；节流/退避生效。
  - 大文件（> `cd2_confirm_hash_max_mb`）不调用 `local_sha1`，仅名称+大小匹配。
- **Verification:** 单元测试通过；与 `test_cd2_settlement.py` 等既有测试一起跑；`compileall`。

### U3. 同步结算、重试与清理闸门接入

- **Goal:** 让 CD2 模式在同步成功、重试、清理三处形成完整闭环，且不影响原 strm 模式。
- **Requirements:** R2, R8, R9, R12
- **Dependencies:** U2
- **Files:** `plugins.v3/rsync115sync/__init__.py`，`plugins.v3/rsync115sync/strm_ops.py`，`plugins.v3/rsync115sync/store.py`，`plugins.v3/rsync115sync/cleanup.py`，`tests/v3/rsync115sync/test_cd2_confirm.py`，既有相关测试
- **Approach:**
  - `store.py` 新增 `FAIL_CD2_FAILED = "cd2_upload_failed"`、`FAIL_CD2_TIMEOUT = "cd2_upload_timeout"`；`_sync_failed_projection` 不需要把它们塞进 missing/corrupt 旧数组（保持投影语义，确认看板读取路径）。
  - `_settle_candidate_batch`：CD2 模式下所有成功且未忽略的 key 返回给待确认登记（视频与伴生文件都确认），不把非视频直接落 `done`；`_strm_arm_watch` 或新 `_cd2_confirm_arm_watch` 在 CD2 模式下不要求 `strm_dir`/视频扩展名，只排除忽略项，写 `_strm_watch` 与台账 pending_verify。
  - `_strm_check`：入口按模式分流（CD2 → `_cd2_confirm_check()`；否则原逻辑），确保 strm 疑似与催办在 CD2 模式下不运行；`_strm_check_enabled` 在 CD2 模式下不再门控确认巡检。
  - 重试：`_execute_sync` retry 模式在构建 rsync 前，对失败原因属于 `FAIL_CD2_FAILED`/`FAIL_CD2_TIMEOUT` 的目标 key 调 `_delete_dest_files_for_retry`（保持源存在/路径对齐护栏；失败则跳过并保留失败清单），随后 rsync 重传并重新登记待确认。
  - 清理：`_scan_cleanup_pair` 在 CD2 模式下用 `_is_cd2_confirmed(rel)` 替代 `strm_exists`（台账 status == done 且 `verified_at` 非空；可用 `ledger.get(key)` 或批量查询），且允许 `strm_dir` 为空；`_cleanup_verified_sources`、`_collect_pending_cleanup_items` 共用；`cleanup.py` 的 `strm_exists` 参数改为通用确认回调（或保留参数名并传新回调，注释说明）。
  - `get_service()` 增加 `Rsync115Sync_Cd2Confirm`（`CronTrigger.from_crontab("*/5 * * * *")`，仅启用时注册），入口异常兜底；`_scheduled_sync` 开头 CD2 模式下顺带调用确认巡检（有节流）。
- **Test scenarios:**
  - CD2 模式：视频与非视频同步成功后均进入 `_strm_watch`/pending_verify，未确认前清理闸门不放行。
  - 清理闸门：CD2 确认的 `done` 视频被列入待清理/可清理（即使无 `strm_dir`）；待确认/失败/忽略视频不清理；strm 模式行为不变。
  - 重试：`cd2_upload_failed` 失败条目进入 retry 模式时先删挂载目标再重传；源文件缺失时删除护栏阻止；重传成功重新进入待确认。
  - 原 strm 模式：`_strm_check`、`_strm_arm_watch`、清理闸门行为与现有测试完全一致。
  - `get_service` 在开关关闭时不注册新服务、开启时注册。
- **Verification:** 新测试通过；既有 `tests/v3/rsync115sync` 无后端测试失败集合与基线逐条一致（通过数增加）。

### U4. 配置字段、API 状态与前端 UI

- **Goal:** 配置页首屏可完成 CD2 云端确认的全部配置并看到四态；看板正确展示待确认与失败原因。
- **Requirements:** R1, R3, R10, R11
- **Dependencies:** U2, U3
- **Files:** `plugins.v3/rsync115sync/__init__.py`，`plugins.v3/rsync115sync/constants.py`，`plugins.v3/rsync115sync/src/components/Config.vue`，`plugins.v3/rsync115sync/src/components/Page.vue`，`plugins.v3/rsync115sync/dist/assets/*`，`tests/v3/rsync115sync/test_cd2_confirm_ui.py`（新建）
- **Approach:**
  - 后端配置：四处同步新字段，`_api_get_config` 返回 `cd2_confirm_enabled`、`cd2_confirm_timeout_minutes`、`cd2_confirm_hash_max_mb`；`_api_get_status` 返回 `cd2_confirm_enabled`、`cd2_confirm_pending`、`cd2_confirm_last_error`、`cd2_confirm_ready`（配置完整）等只读字段（不破坏现有字段）。
  - `Config.vue`：按 UI Design 实现卡片 A（开关、四态提示、共享 CD2 URL/Token、确认超时、高级哈希阈值）与卡片 B 暂停提示；默认值与 `constants.py` 一致；`addPair`/payload 清理逻辑不受影响；改后 `pnpm build`。
  - `Page.vue`：待观察卡片文案随模式切换；新增 CD2 确认横幅（独立于 watchingCount）；失败原因映射新增 `cd2_upload_failed`/`cd2_upload_timeout`；图例与提示同步。
  - 静态测试：断言新控件、四态文案、无 Markdown、移动端 stacking、共享字段显示条件、失败原因映射。
- **Test scenarios:**
  - 配置页源码含卡片 A 全部字段、四态文案与 CD2 地址/Token 共用逻辑；默认值一致；`cd2_confirm_enabled` 时 strm 卡片显示暂停提示。
  - 看板文案随模式切换、横幅不依赖 watchingCount、失败原因映射存在。
  - 既有 `test_config_layout_no_overflow.py`、`test_cleanup_config_ui.py` 等相关断言通过。
- **Verification:** 新静态测试通过；`pnpm build` 成功；`check_federation_css.py` 通过。

### U5. 文档、开发日志与 alpha 交付

- **Goal:** 记录功能边界、用法与验证结论，并按 alpha 约定提交。
- **Requirements:** R10, R12
- **Dependencies:** U1–U4
- **Files:** `plugins.v3/rsync115sync/USAGE.md`，`plugins.v3/rsync115sync/README.md`，`plugins.v3/rsync115sync/DEVELOPMENT.md`，`docs/Development_Log.md`
- **Approach:**
  - 文档说明：如何开启、四态含义、确认判据（队列 + 强刷云端目录 + 大小/SHA1）、超时与失败重试、与 strm 交叉验证互斥、清理闸门变化、配额注意（与 LitePan 共享 115 Open）。
  - 开发文档记录实测数据与设计边界（包括为何不用挂载视图/FindFileByPath/uploadFileStatusChanges）。
  - alpha 交付：版本字段保持 `1.1.1` 不动、不触发 `Plugin Release`、不部署 NAS（除非用户要求）；Vue 插件 `dist/` 照常构建提交。
- **Test scenarios:**
  - 文档包含上述全部要点；版本门禁通过；`git diff --check`。
- **Verification:** 版本门禁（严格模式）、联邦 CSS 门禁、`compileall`、无后端测试基线对比；如用户要求部署则按 alpha 流程部署并确认日志加载版本。

## Verification Contract

- **后端语法与编译:** `python3 -m compileall plugins.v3/rsync115sync`
- **新增无后端测试:** `uv run --with pytest pytest tests/v3/rsync115sync/test_cd2_confirm.py tests/v3/rsync115sync/test_cd2_query.py tests/v3/rsync115sync/test_cd2_settlement.py tests/v3/rsync115sync/test_cd2_confirm_ui.py --noconftest -q`
- **全量无后端基线对比:** `uv run --with pytest pytest tests/v3/rsync115sync --noconftest --continue-on-collection-errors -q`，与修改前 `FAILED` 集合逐条 diff 为空。
- **前端构建:** 在 `plugins.v3/rsync115sync` 执行 `pnpm build`，确认 `dist/assets` 更新。
- **联邦 CSS 门禁:** `python3 .github/scripts/check_federation_css.py`
- **版本门禁:** `CHECK_STRICT_PLUGINS=rsync115sync python3 .github/scripts/check_plugin_versions.py package.json package.v2.json package.v3.json`
- **空白检查:** `git diff --check`
- **真机验证（需用户授权）：** 在 NAS CD2 挂载临时目录写入小文件验证分页 `GetUploadFileList` 与 `GetSubFiles(forceRefresh=true)` 确认流程，测试后清理。

## Definition of Done

- 配置页首屏新增「CD2 云端确认」卡片与四态提示，共享 CD2 连接字段；看板待确认/横幅/失败原因按模式正确展示；`dist/` 已重建。
- 开启 CD2 云端确认后，同步成功的视频与伴生文件进入待确认，经队列跟踪 + 云端强刷核验（精确文件名 + `isCloudFile` + 大小 + 小文件 SHA1）确认后落 `done`；失败/超时进入失败清单并可自动/手动重试（重试前删挂载目标再重传）；清理源文件闸门接受 CD2 确认结果且不要求 `strm_dir`。
- CD2 API 不可达时 fail-open，不误判；强刷按目录合并并节流退避；CD2 确认与 strm 交叉验证互斥，关闭后原行为不变。
- 新增纯函数、状态机、清理闸门与 UI 静态测试通过；既有测试失败集合与基线一致；`compileall`、CSS 门禁、版本门禁通过。
- 文档与开发日志已更新；按 alpha 约定提交（版本保持 `1.1.1`、不发市场、不部署，除非用户另行要求）。
