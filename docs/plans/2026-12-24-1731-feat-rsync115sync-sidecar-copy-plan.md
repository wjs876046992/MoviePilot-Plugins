---
title: Rsync115Sync 刮削伴生文件复制到 strm 目录 - Plan
type: feat
date: 2026-12-24
topic: rsync115sync-sidecar-copy
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Rsync115Sync 刮削伴生文件复制到 strm 目录 - Plan

## Goal Capsule

- **Objective:** 9KG 源目录里刮削生成的图片、nfo 与外挂字幕能自动出现在对应 strm 目录中，Emby 直接读取这些元数据、不再重复刮削，且不再依赖 NAS 上独立的每日脚本与计划任务。
- **Means:** 在 Rsync115Sync 中按映射开启「复制刮削伴生文件到 strm 目录」，复用源端扫描同一趟目录遍历做增量复制（KTD1）。
- **Product authority:** 用户已确认：按映射开关（当前仅 9KG 开启）、首次基线取当天 0 点、跟随源端扫描节奏、NAS 脚本与计划任务由用户手动停用；扩展名列表为插件级全局配置、结果只写插件日志。
- **Stop conditions:** 若实现需要在源端扫描之外新增独立目录遍历或定时任务，或复制行为会删除 strm 目录已有文件、写入上传队列或影响现有清理/strm 验证判定，停止并回报。
- **Execution profile:** 单个 PR 交付；实现与文档同批提交，版本号与前端产物在最后一个单元同步。

## Product Contract

### Summary

在 Rsync115Sync 中新增按映射开启的「复制刮削伴生文件到 strm 目录」能力：跟随源端扫描，把源目录中指定扩展名的图片、nfo、字幕按相对路径增量复制到该映射的 `strm_dir`，只增改不删除、原子写入，供 Emby 直接读取，替代 NAS 上每天 00:28 的 `sync_all.sh` 伴生文件任务。

### Problem Frame

9KG 的刮削产物（`thumb.jpg`、`poster.jpg`、`fanart.jpg`、`*.nfo`、外挂字幕）生成在本地源目录，而 Emby 挂载的是由 strm 插件生成的 strm 库目录。两者之间目前靠 NAS 上独立的 `sync_all.sh` 每天 00:28 用 `find -newer` + `rsync --files-from` 做一次增量复制。它多维护一套脚本、状态文件与计划任务，新刮削文件最长要等近 24 小时才出现，且只按 mtime 判断变化。本插件的源端扫描本来每 30 分钟就要遍历并 stat 每个映射源目录，把伴生文件复制搭在同一趟遍历上几乎不增加成本，也能更及时、更可靠地完成同一件事。

### Requirements

**开关与配置**

- R1. 每个映射新增「复制刮削伴生文件到 strm 目录」开关（默认关闭）；仅开启且配置了有效 `src` 与 `strm_dir` 的映射执行复制，当前仅 9KG 映射开启，其余映射关闭。
- R6. 插件新增全局扩展名配置，默认 `jpg,png,nfo,srt,ass,ssa`，解析时忽略大小写与空白、允许前导点、强制剔除 `strm`；该配置与映射开关在配置页首屏映射区可见，保存配置后立即生效。映射卡片必须显示开关的全部状态：关闭、缺 `src`、缺 `strm_dir`、源端扫描关闭、与清理同开提示、路径重叠提示、生效说明。

**复制范围与语义**

- R2. 复制对象为源目录中扩展名命中全局列表的普通文件：沿用 `_exclude_patterns` 的目录剪枝，跳过忽略规则命中的文件、junk 文件（`.DS_Store`、`._*`）、符号链接与非普通文件；按源目录下的相对路径写入 `strm_dir`，只新增或更新，**永不删除** `strm_dir` 中源目录已不存在的文件。
- R4. 目标文件已存在、大小与源文件相同且目标 mtime 不早于源文件 mtime − 1 秒（容忍时间戳精度）时跳过；否则原子复制（写入目标目录内唯一临时文件后替换目标，保留源文件 mtime）。源文件大小变化或同大小但 mtime 比目标晚超过 1 秒的改写都必须被复制。

**增量、基线与时序**

- R3. 复制跟随源端扫描（默认 30 分钟一轮）的同一趟目录遍历执行，不新增独立扫描或定时任务；每映射维护独立持久化侧车游标，首次启用或该映射 `strm_dir` 变更时基线取当天 0 点；游标仅在该映射本轮复制无失败时推进到本轮扫描开始时刻。
- R5. `src` 与 `strm_dir` 重叠，或 `strm_dir` 与其它映射的 `src`/`strm_dir` 重叠时，跳过该映射的复制并记录告警；单个文件复制失败只记日志、不推进该映射侧车游标，且不得影响视频入库扫描、媒体游标持久化或其它映射。

**可见性与替代关系**

- R7. 复制结果只写插件日志：每个映射每轮汇总复制数、跳过数、失败数；有复制或失败时记 info/warning，无变化时记 debug；配置类持续问题避免每轮刷屏。不新增通知、看板入口或 API。
- R8. 功能覆盖 NAS `sync_all.sh` 的 9KG 伴生文件任务语义（默认 6 类扩展名、增量、不删除、相同文件跳过）；NAS 计划任务与脚本由用户手动停用，插件不改动它们。

### Key Decisions

- **按映射开关、按需开启，当前仅 9KG 开启** (session-settled: user-directed — chosen over 全局开关: 只有 9KG 有刮削产物，其他映射不需要复制). Governs R1.
- **首次基线取当天 0 点** (session-settled: user-directed — chosen over 首次全量补齐历史文件: 与 NAS 脚本首次运行行为一致，避免一次性大范围复制). Governs R3.
- **跟随源端扫描节奏（默认 30 分钟）** (session-settled: user-directed — chosen over 保留每天 00:28 的独立定时: 复用已有目录遍历，复制更及时且无需新调度). Governs R3.
- **NAS 脚本与计划任务由用户手动停用** (session-settled: user-directed — chosen over 由插件改动或自动停用: 脚本在 NAS 宿主侧，插件不应越界操作). Governs R8.
- **扩展名列表为插件级全局配置** (session-settled: user-approved — chosen over 按映射分别配置: 当前只有一类刮削产物，全局一处修改即可). Governs R6.
- **复制结果只写插件日志** (session-settled: user-approved — chosen over 新增看板状态或通知: 失败会自动重试，无需额外打扰面). Governs R7.

### Acceptance Examples

- AE1. **Covers R1, R2, R3, R6.** 9KG 映射开启开关并配置 `strm_dir`；今天 0 点后源目录新增 `森泽佳奈/MIAB-201/poster.jpg` 与 `MIAB-201-破解-C.nfo`，下一轮源端扫描把它们按相同相对路径复制到 `strm_dir`，保留源 mtime。
- AE2. **Covers R4.** `strm_dir` 中目标文件与源文件大小相同且目标 mtime 不早于源文件 mtime − 1 秒时跳过不写；源文件被重新刮削且 mtime 比目标晚超过 1 秒（即使大小不变）时复制覆盖目标。
- AE3. **Covers R3, R5.** 某映射本轮有 1 个侧车文件复制失败（目标目录不可写）：记 warning、该映射侧车游标不推进、下一轮重试；同轮其它映射的侧车复制与视频入库扫描照常完成。
- AE4. **Covers R5.** 某映射的 `strm_dir` 与另一映射的 `src` 或 `strm_dir` 重叠：该映射跳过复制并记告警，不向重叠目录写入任何文件。
- AE5. **Covers R1, R6.** 映射开关关闭、未填 `strm_dir` 或全局源端扫描关闭时，不执行复制；配置页在对应映射卡片下显示对应状态说明。
- AE6. **Covers R7, R8.** 启用并验证后，NAS 计划任务与 `sync_all.sh` 由用户停用；此后新刮削文件在源端扫描周期内自动出现在 strm 目录，不再依赖每日脚本。

### Scope Boundaries

- **Outside this product's identity:** 不复制或上传视频本体、`.strm` 指针文件；不删除 `strm_dir` 中任何已有文件；不改变上传冷却、限流、对账、清理源文件、strm 交叉验证与通知行为；不自动停用 NAS 脚本与计划任务。
- **Deferred to later:** 手动立即触发侧车复制；按映射单独配置扩展名；复制失败历史或看板展示；清理源文件前强制等待侧车复制完成；符号链接侧车文件复制。
- **Non-goals:** 不为侧车文件增加额外静默期（扫描间隔与原子替换足够，失败不推进游标可自愈）；不做文件内容哈希校验（大小 + mtime 足够，哈希成本高）；不增加并发复制锁（唯一临时名 + 原子替换已避免损坏，重复扫描幂等）。

### Dependencies / Assumptions

- 9KG 映射的 `strm_dir` 指向 `/volume3/HomeTheater/strms/9KG` 且对 MoviePilot 容器可写；实现验证时需在真机确认写权限，不可写时按失败路径记日志并保留游标。
- 外部 strm 生成器只写 `.strm`；若其也写同名 nfo/图片，开启后以源目录中较新的侧车为准。
- 9KG 映射的 `cleanup_source` 保持关闭；若同时开启，配置页给出警告提示，不改变现有清理逻辑。

### Sources / Research

- NAS 脚本：`/volume2/docker/115sync/sync_all.sh` 与 `sync_to_115.sh`（仅存于 NAS，未入库）——当前唯一活跃任务是把 9KG 源目录的 `jpg,png,nfo,srt,ass,ssa` 增量复制到 strms 目录。
- `plugins.v3/rsync115sync/__init__.py`：`_scan_source_cursor`（源端扫描与游标）、`_ingest_stamp`、`_today_start_ts`、`init_plugin` / `_api_get_config` / `_api_save_config`。
- `plugins.v3/rsync115sync/paths.py`、`constants.py`、`strm_ops.py`（`_paths_overlap`、`_cleanup_pair_overlap_reason`）、`tree_walk.py`（清理扫描的目录遍历语义参照）。
- `plugins.v3/rsync115sync/src/components/Config.vue`：映射卡片与 `cleanup_source` 四态提示；`tests/v3/rsync115sync/` 中静态契约与配置 UI 测试。

---

## Planning Contract

**Product Contract preservation:** Product Contract unchanged.

### Key Technical Decisions

- KTD1. **复用源端扫描同一趟 `os.walk`**：在 `_scan_source_cursor` 现有遍历里对每个文件只调一次 `_ingest_stamp`，同时按媒体游标与侧车游标筛选候选；侧车处理放在「无媒体候选提前 `continue`」之前，且不调用 `tree_walk.walk_source_tree` 或任何第二个遍历。保持 `_scan_source_cursor` 方法体的静态约束（保留 `_ingest_stamp(`、精确的 `since = cursor - self._SOURCE_CURSOR_OVERLAP_SECS`、不出现 `getmtime`、不嵌套 4 空格缩进的 `def`）。 Governs R3, R5.
- KTD2. **纯逻辑拆到新模块 `sidecar_copy.py`**：扩展名解析、跳过判定、原子复制与结果汇总做成无宿主依赖的纯函数，便于无后端测试；路径重叠判断抽到 `paths.py` 的 `paths_overlap`，`strm_ops.py` 改为导入别名复用。插件层只做候选收集、状态编排与日志。 Governs R2, R4, R5.
- KTD3. **独立侧车游标与失败隔离**：新增 `save_data("sidecar_copy_cursor")`，按映射存 `{"cursor": float, "strm_dir": str}`；缺失或 `strm_dir` 变化时基线取 `_today_start_ts()`，复制无失败才推进到本轮扫描开始时刻 `now_ts`。源文件 `FileNotFoundError` 视为已消失跳过、不计失败；其它 `OSError` 计失败且游标不动。每个映射的侧车处理用独立 `try/except Exception` 包住，异常只记日志，不中断媒体入库、不阻止 `source_cursor` 持久化。所有读取用 `getattr(..., default)` 与 `pair.get("copy_sidecars", False)` 兼容 `__new__` 实例。 Governs R3, R5.
- KTD4. **跳过判定含 mtime，原子写入**：目标存在且大小相同且 `dst_mtime >= src_mtime - 1s` 才跳过；复制用目标目录内唯一临时文件（后缀不是侧车扩展名）写入后 `copystat` 保留源 mtime，再 `os.replace` 替换目标，失败清理临时文件。**Conflict call-out:** 调研指出纯 size-only 跳过会让同大小改写（如 nfo 改字、同长度字幕修订）在游标推进后永久漏同步；本方案在用户确认的「大小相同跳过」基础上增加 mtime 条件，未变化的文件仍不重写。 Governs R2, R4.
- KTD5. **重叠与危险项护栏**：跳过该映射复制的条件包括本映射 `src` 与 `strm_dir` 重叠，以及本映射 `strm_dir` 与其它映射的 `src` 或 `strm_dir` 重叠（防止把复制出的侧车注入其它映射的上传队列或互相覆盖）。扩展名解析强制剔除 `strm` 并记告警；跳过 junk 文件、符号链接与非普通文件；命中 `_ignored_rules` 的侧车不复制。 Governs R2, R5.
- KTD6. **配置读写四处同步**：`__init__` 默认属性、`init_plugin` 读取、`_api_get_config` 返回、`_api_save_config` 赋值并把规范化后的值回写进 `config` 字典再 `update_config`（`_api_save_config` 不会重跑 `init_plugin`）。全局字段名 `sidecar_copy_extensions`，默认来自 `constants.DEFAULT_SIDECAR_COPY_EXTENSIONS`，空值回退默认（与 `media_extensions` 一致）；映射字段名 `copy_sidecars`，缺省 `False`。 Governs R1, R6.
- KTD7. **配置页首屏与全部状态文案**：映射卡片在 `cleanup_source` 下方追加「复制刮削伴生文件到 strm 目录」复选框与全部状态说明（按 R6 的 7 项）；全局扩展名输入框放在映射区块内、无需展开高级设置，使用 `.stacked-label` 标签在框外。文案不用 Markdown；`Config.vue` 默认值与 `constants.py` 保持同步；改前端后必须 `pnpm build` 并跑联邦 CSS 门禁。 Governs R6.

### High-Level Technical Design

```mermaid
flowchart TB
  S[源端扫描 cron 触发] --> W[遍历映射源目录 os.walk]
  W --> ST[每文件一次 _ingest_stamp]
  ST --> M{命中媒体游标?}
  M -->|是| Q[媒体候选入队]
  M -->|否| N[不加入媒体候选]
  ST --> C{映射开启侧车复制\n且扩展名命中?}
  C -->|是| R[收集侧车候选]
  C -->|否| NC[跳过侧车复制]
  R --> G{配置有效且路径不重叠?}
  G -->|否| SKIP[跳过该映射并记录告警]
  G -->|是| CP[逐文件: 大小+mtime 判定 → 原子复制]
  CP --> OK{本轮有失败?}
  OK -->|否| ADV[侧车游标推进到扫描开始时刻]
  OK -->|是| KEEP[游标保持不动, 下轮重试]
  Q --> NEXT[处理下一个映射 / 保存游标]
  N --> NEXT
  NC --> NEXT
  ADV --> NEXT
  KEEP --> NEXT
  SKIP --> NEXT
```

### Assumptions

- 侧车复制在同一源端扫描线程内同步完成；侧车文件均为本地小文件，单轮增量复制耗时远小于扫描间隔。
- 每轮扫描期间若刮削器仍在写某文件，本轮可能复制到中间状态；因为游标推进到扫描开始时刻，该文件后续 mtime 更新会在下一轮被重新复制覆盖。

### System-Wide Impact

- 影响源端扫描耗时（增量侧车复制，通常为零到数个小文件）、配置页映射区与新增持久化键 `sidecar_copy_cursor`；不触碰上传队列、台账、清理扫描与 strm 交叉验证。
- `strm_dir` 会新增与源目录对应的图片/nfo/字幕文件；源端删除不会传播到 `strm_dir`（孤儿侧车保留）。

## Implementation Units

### U1. 侧车复制纯逻辑模块与路径重叠助手

- **Goal:** 提供无宿主依赖的扩展名解析、跳过判定、原子复制与路径重叠判断，供源端扫描与测试直接调用。
- **Requirements:** R2, R4, R5
- **Dependencies:** 无
- **Files:** `plugins.v3/rsync115sync/sidecar_copy.py`（新建），`plugins.v3/rsync115sync/paths.py`，`plugins.v3/rsync115sync/constants.py`，`plugins.v3/rsync115sync/strm_ops.py`，`tests/v3/rsync115sync/test_sidecar_copy.py`（新建）
- **Approach:**
  - `constants.py` 新增 `DEFAULT_SIDECAR_COPY_EXTENSIONS = "jpg,png,nfo,srt,ass,ssa"` 与强制剔除项 `strm`，注释说明它与上传用 `SIDECAR_EXTS`、`STRM_VIDEO_EXTENSIONS` 的职责不同。
  - `paths.py` 新增 `paths_overlap(path_a, path_b)`（realpath + commonpath）；`strm_ops.py` 通过 `from .paths import paths_overlap as _paths_overlap` 复用，保持 `_cleanup_pair_overlap_reason` 行为不变。
  - `sidecar_copy.py` 提供：扩展名解析（大小写/空白/前导点归一、剔除 `strm` 并返回被剔除项）、跳过判定（目标存在 && 大小相同 && 目标 mtime 不早于源 mtime − 1s）、相对路径安全校验（拒绝绝对路径与 `..`）、单文件原子复制（创建父目录、目标目录内唯一临时文件、保留源 mtime、`os.replace`、失败清理临时文件）、批量复制入口（输入源根、目标根、相对路径列表，返回 `{copied, skipped, failed, failed_paths}`；源文件 `FileNotFoundError` 记入跳过/已消失而非失败，其它 `OSError` 记失败）。
  - 批量入口只写目标文件，不删除目标端任何文件；不导入 `app.*` 或插件包内其他模块，模块自身不内置默认扩展名，由调用方传入 `constants.DEFAULT_SIDECAR_COPY_EXTENSIONS`（唯一来源），因此可按路径独立加载。
- **Patterns to follow:** `cleanup.py` / `tree_walk.py` 的无宿主依赖纯模块风格；`paths.py` 的路径工具命名。
- **Test scenarios:**
  - 扩展名解析：`"JPG, .png ,nfo"` → `{jpg,png,nfo}`；包含 `strm` 时被剔除并返回；空字符串回退默认 6 项。
  - 目标不存在 → 复制成功，目标目录按相对路径自动创建，内容与源一致，目标 mtime 与源一致，目标目录无残留临时文件。
  - 目标已存在且大小相同、目标 mtime 不早于源 mtime − 1 秒 → 跳过且目标内容不被改写。
  - 目标已存在且大小相同、源 mtime 比目标晚不超过 1 秒 → 按容差跳过。
  - 目标已存在且大小相同、源 mtime 比目标晚超过 1 秒 → 复制覆盖目标。
  - 目标已存在且大小不同 → 复制覆盖目标。
  - 源文件复制前已消失（`FileNotFoundError`）→ 不计失败、不写目标、结果中体现为已消失跳过。
  - 目标不可写或替换失败（注入 `OSError`）→ 记失败、不留下临时文件、原有目标文件保持不变。
  - 相对路径含 `..` 或为绝对路径 → 拒绝，不写到目标根之外。
  - `paths_overlap`：相同路径、父子路径为真；兄弟目录为假。
- **Verification:** `test_sidecar_copy.py` 可在无后端环境用 `--noconftest` 全部通过；`strm_ops` 既有清理测试行为不变。

### U2. 源端扫描接入、侧车游标与失败隔离

- **Goal:** 在源端扫描的同一趟遍历中识别侧车候选并增量复制到 `strm_dir`，维护独立游标且不影响媒体入库。
- **Requirements:** R1, R2, R3, R4, R5, R7
- **Dependencies:** U1
- **Files:** `plugins.v3/rsync115sync/__init__.py`，`tests/v3/rsync115sync/test_sidecar_copy_scan.py`（新建）
- **Approach:**
  - `__init__` 新增默认属性 `_sidecar_copy_cursor` 与 `_sidecar_copy_extensions`（默认取 `constants.DEFAULT_SIDECAR_COPY_EXTENSIONS`）；`init_plugin` 从 `get_data("sidecar_copy_cursor")` 恢复游标字典，并从配置读取全局扩展名。
  - `_scan_source_cursor` 对每个映射先解析侧车配置：映射开关、`strm_dir`、扩展名集合、重叠护栏（本映射 `src` 与 `strm_dir`、本映射 `strm_dir` 与其它映射 `src`/`strm_dir`）；不满足则跳过该映射的侧车阶段。
  - 在现有 `os.walk` 内对每个文件只调一次 `_ingest_stamp`；先判断是否侧车候选（扩展名命中、非 junk、非符号链接、非目录、忽略规则未命中、`stamp > 侧车游标 - 重叠窗口`），再按原逻辑判断媒体候选。侧车候选以相对路径收集。
  - 遍历结束后、媒体候选的早退 `continue` 之前，调用独立方法 `_copy_sidecars_for_pair(pair, rels, ...)`（定义在 `_scan_source_cursor` 之外，避免破坏静态测试的方法体匹配），整段包在独立 `try/except Exception` 中；复制成功且无失败时把该映射侧车游标推进到本轮扫描开始时刻 `now_ts`，有失败则保持旧值。
  - 扫描结束时与 `source_cursor` 一起 `save_data("sidecar_copy_cursor", ...)`；配置类跳过（重叠、缺 `strm_dir`）首次告警、后续轮次 debug，避免刷屏；每映射每轮有复制/失败记 info/warning 汇总，无变化记 debug。
  - 侧车复制不读写 `_pending_queue`、`_backfill_queue`、失败/疑似/观察清单与台账；不修改 `source_cursor` 逻辑。
  - 新增 `test_sidecar_copy_scan.py` 自带完整桩宿主（至少含 `app.sdk.events`、`app.sdk.plugin._PluginBase`、`app.schemas.types`、`apscheduler.triggers.cron` 等），以包形式加载插件 `__init__.py`，保证 `--noconftest` 单独运行可收集；并覆盖配置保存/读取的 `__new__` 场景。
- **Patterns to follow:** `_scan_source_cursor` 的游标基线与重叠窗口写法；`_scan_source_cursor_safe` 的异常兜底；`_cleanup_pair_overlap_reason` 的重叠检查。
- **Test scenarios:**
  - 开启复制的映射在首次扫描（无游标）时：当天 0 点后生成的 `poster.jpg`、`.nfo`、`.srt` 被复制到 `strm_dir` 对应相对路径；早于当天 0 点的文件不复制。
  - 扫描时源目录没有任何媒体候选（仅有侧车文件）→ 侧车仍被复制（验证早退 `continue` 之前执行）。
  - 侧车复制成功 → 该映射游标推进到本轮扫描开始时刻并持久化；再次扫描无变化时不再重复复制。
  - 某侧车复制失败（目标目录不可写）→ 记 warning，该映射侧车游标不推进，下一轮重试；同轮其它映射与媒体入库候选照常处理，`source_cursor` 仍被持久化。
  - 映射开关关闭或 `strm_dir` 为空 → 不复制、不创建游标。
  - `strm_dir` 变更后（与游标中记录不一致）→ 以当天 0 点重新扫描基线补齐到新目录。
  - 本映射 `src` 与 `strm_dir` 重叠，或 `strm_dir` 与另一映射 `src`/`strm_dir` 重叠 → 跳过并告警，不写入任何文件。
  - 扩展名列表包含 `strm` → 该扩展名被忽略，`.strm` 指针文件不被覆盖。
  - 源目录中 junk 文件（`._poster.jpg`）、符号链接侧车、命中忽略规则的侧车 → 不复制。
  - 用 `__new__` 构造的最小实例（无新属性、映射无 `copy_sidecars` 字段）调用源端扫描不抛异常。
  - 用 `__new__` 最小实例保存/读取配置：`sidecar_copy_extensions` 经规范化后回写并能在 `_api_get_config` 读回；留空回退默认值。
  - 现有 `test_source_scan_mtime.py` 与 `test_registration_contract.py` 的静态断言仍通过。
- **Verification:** `test_sidecar_copy_scan.py` 在自带完整桩宿主下 `--noconftest` 独立通过；`test_source_scan_mtime.py` 静态用例通过；`test_registration_contract.py`、`test_split_contract.py` 需真实后端运行（无后端时以 stash 基线对比失败集合：既有 2 个 `ModuleNotFoundError: app` 失败与 6 项 skip 不算回归）；`compileall` 通过。

### U3. 配置字段、保存/读取与配置页 UI

- **Goal:** 让用户在配置页首屏完成按映射开关与全局扩展名配置，保存后立即生效，并显示所有状态提示。
- **Requirements:** R1, R6, R7
- **Dependencies:** U1, U2
- **Files:** `plugins.v3/rsync115sync/__init__.py`，`plugins.v3/rsync115sync/src/components/Config.vue`，`plugins.v3/rsync115sync/dist/assets/*`（构建产物），`tests/v3/rsync115sync/test_sidecar_copy_config_ui.py`（新建）
- **Approach:**
  - 后端：`_api_get_config` 返回 `sidecar_copy_extensions`；`_api_save_config` 读取该字段、规范化后赋值内存属性并回写 `config` 字典再 `update_config`；`sync_pairs` 字段随配置原样保存，`copy_sidecars` 缺省按 `False` 处理。
  - 配置页映射卡片：在 `cleanup_source` 下方新增复选框「复制刮削伴生文件到 strm 目录」，默认 `false`；其下用 `v-if` 链显示状态：关闭说明、缺 `src` 警告、缺 `strm_dir` 警告、全局源端扫描关闭警告、与 `cleanup_source` 同开提示（文案说明清理会在上传确认后删除源目录中的 nfo/图片/字幕，可能早于侧车复制执行导致未复制到 strm 目录，建议二选一）、路径重叠提示（前端按路径分隔符边界比较：规范化尾部斜杠后相等，或一方以另一方加 `/` 开头；覆盖本映射 `src` 与 `strm_dir` 以及其它映射 `src`/`strm_dir`，与后端判定一致）、生效说明。
  - 映射区块内新增「刮削文件扩展名」输入框（`stacked-label` 标签在框外，不使用 `label=`，不加 `showAdvanced` 条件），默认 `jpg,png,nfo,srt,ass,ssa`，说明留空回退默认、`strm` 会被忽略；同步更新 `strm_dir` 输入框标签与映射模块顶部说明，注明它既是 strm 交叉验证目录也是侧车复制目标目录。
  - `addPair()` 与配置默认值加入新字段，默认值与 `constants.py` 保持一致；模板文案不含 Markdown；改完执行 `pnpm build` 并检查联邦 CSS 门禁。
- **Patterns to follow:** `cleanup_source` 的四态提示块（`Config.vue` 映射卡片）；`media_extensions` 的 `.stacked-label` 写法；`test_cleanup_config_ui.py` 的静态契约测试。
- **Test scenarios:**
  - 配置页源码包含新复选框、状态文案各分支与全局扩展名输入框；默认值与 `constants.DEFAULT_SIDECAR_COPY_EXTENSIONS` 一致；`addPair()` 含 `copy_sidecars: false`（本文件只做源码静态断言，不导入插件包）。
  - 新模板文本不含 Markdown 标记；标签使用 `.stacked-label` 而非 `label=`；全局扩展名输入不在 `showAdvanced` 条件下；`strm_dir` 标签与模块说明提及侧车复制用途。
  - 既有 `test_config_layout_no_overflow.py`、`test_cleanup_config_ui.py`、`test_config_applies_runtime.py` 相关断言通过。
- **Verification:** 新静态/配置测试通过；`pnpm build` 成功并更新 `dist/assets`；`check_federation_css.py` 通过。

### U4. 文档、版本与市场发布

- **Goal:** 记录新功能的使用方法与边界，同步版本号与前端产物，并按仓库约定完成正式发布。
- **Requirements:** R6, R7, R8
- **Dependencies:** U1, U2, U3
- **Files:** `plugins.v3/rsync115sync/USAGE.md`，`plugins.v3/rsync115sync/README.md`，`plugins.v3/rsync115sync/DEVELOPMENT.md`，`docs/Development_Log.md`，`plugins.v3/rsync115sync/__init__.py`，`plugins.v3/rsync115sync/package.json`，`package.v3.json`，`plugins.v3/rsync115sync/src/components/Config.vue`，`plugins.v3/rsync115sync/dist/assets/*`
- **Approach:**
  - 在使用文档说明复制方向（`src` → `strm_dir`）、默认扩展名与可配置性、首次当天 0 点基线、跟随源端扫描、大小+mtime 跳过、只增改不删除、失败重试、`source_scan_enabled` 是总闸门、与 `cleanup_source` 的关系、结果查看日志；在开发文档记录设计与测试。
  - 按仓库单段单数字规则将版本从 `1.0.1` 升至 `1.1.0`（功能新增），同步五处版本字段与索引 `history` 条目，写入结构化发版说明（更新内容 + 兼容性），重建 `dist/assets`。
  - 按仓库规则在部署/发布前确认版本类型；正式版本推送后核对 `Plugin Release` 工作流成功且 fork 仓库存在对应 Release（`-R wjs876046992/MoviePilot-Plugins`）。NAS 计划任务与 `sync_all.sh` 由用户手动停用。
- **Patterns to follow:** v1.0.0 / v1.0.1 的版本同步与发版说明格式；`docs/Development_Log.md` 条目格式。
- **Test scenarios:**
  - 版本门禁对 `rsync115sync` 严格通过；五处版本字段与 `package.v3.json` 的 `version`/`history` 一致。
  - 文档包含新功能的复制方向、跳过规则、不删除边界、总闸门与日志说明。
  - 正式发布后 fork 仓库存在 `Rsync115Sync_v1.1.0` Release 且说明非空。
- **Verification:** 版本门禁、联邦 CSS 门禁、`git diff --check` 通过；`pnpm build` 成功；正式发布时 `Plugin Release` 运行成功并核对 Release。

## Verification Contract

- **后端语法与编译:** `python3 -m compileall plugins.v3/rsync115sync`
- **新增无后端测试（纯逻辑与源码静态断言）:** `uv run --with pytest pytest tests/v3/rsync115sync/test_sidecar_copy.py tests/v3/rsync115sync/test_sidecar_copy_config_ui.py --noconftest -q`
- **桩宿主测试（自带完整桩，独立可跑）:** `uv run --with pytest pytest tests/v3/rsync115sync/test_sidecar_copy_scan.py tests/v3/rsync115sync/test_source_scan_mtime.py --noconftest -q`
- **需真实后端的契约测试:** `test_registration_contract.py`、`test_split_contract.py`（无后端时以 stash 基线对比失败集合：`test_split_contract.py` 既有 2 个 `ModuleNotFoundError: app` 失败、`test_registration_contract.py` 跳过 6 项，不算回归）
- **前端构建:** 在 `plugins.v3/rsync115sync` 执行 `pnpm build`，确认 `dist/assets` 已更新
- **版本门禁:** `CHECK_STRICT_PLUGINS=rsync115sync python3 .github/scripts/check_plugin_versions.py package.json package.v2.json package.v3.json`
- **联邦 CSS 门禁:** `python3 .github/scripts/check_federation_css.py`
- **空白检查:** `git diff --check`

## Definition of Done

- 按映射开关与全局扩展名配置在配置页首屏可见、保存后生效，全部状态提示完整（按 R6 的 7 项），9KG 映射可独立开启。
- 源端扫描的同一趟遍历内完成侧车增量复制，首次当天 0 点基线、独立游标、失败不推进并重试、原子写入、大小+mtime 跳过、不删除目标端文件、重叠与危险项护栏均生效。
- 侧车复制异常不影响媒体入库扫描、`source_cursor` 持久化、上传队列、清理与 strm 验证。
- 新增纯逻辑、扫描集成与配置 UI 测试通过；既有相关静态契约测试通过；`dist/assets` 已重建且联邦 CSS 门禁通过。
- 文档与发版说明已更新，版本升至 `1.1.0` 且五处版本字段一致；正式版本已按仓库规则发布到市场并核对 fork Release；无废弃实验代码残留。
