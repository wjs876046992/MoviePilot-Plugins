---
title: Rsync115Sync Usability, Health Checks and Run Visibility - Plan
type: feat
date: 2026-12-25
topic: rsync115sync-ux-health
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-brainstorm
execution: code
---

# Rsync115Sync Usability, Health Checks and Run Visibility - Plan

## Goal Capsule

- **Objective**：用户无需通读长篇说明即可按自己的媒体库用途完成配置、一眼看懂文件当前卡在哪个环节、并随时一键确认运行环境与参数是否健康；与此同时插件现有的全部功能、参数和指令一个不少。
- **Means**：把「首屏按映射场景选开关 + 六组折叠详细设置」与「纯只读健康自检（独立 CD2 短超时探测、有预算文件探测、仅数值参数自动建议）」和「看板流转视图 + 最近动态事件流」结合，补写完成/清理/忽略展示事件并以有界保留收敛，顺手修掉已核实的界面存量缺陷（见 Planning Contract 的 KTD1–KTD12）。
- **Product Authority**：用户价值、范围边界与验收标准以本文 `Product Contract` 为准；实现方式与测试接缝以 `Planning Contract` 及 `Implementation Units` 为准；仓库流程约束遵循 `CLAUDE.md` 与 `docs/Plugin_Dev_Workflow.md`（移动端 `setting-row-stacked`、标签外置 `.stacked-label`、长不可断字符串 `wrap-anywhere`、普通文本不写 Markdown）。
- **Open Blockers**：无（进入实施前无产品方向待定项；少量运行时细节在对应单元的「实施期发现」中处理）。
- **Execution Profile**：单一工作流、分批 alpha 提交（不推送市场、不触发 `Plugin Release`；版本号五处字段在 alpha 阶段保持 `1.1.3` 纯数字；Vue 模式改动 `src/` 必须重建 `dist/` 并通过联邦 CSS 门禁）。正式发版另行经用户确认后再统一升版本号（下一位遵循单段 0–9 规则：`1.1.4`–`1.1.9`，再进位 `1.2.0`），推 fork `wjs876046992/MoviePilot-Plugins` 并验证 `Plugin Release` 工作流与 Release 附件。
- **Delivery & Shipping**：由执行代理或用户确认后的执行者完成各 `U` 单元的实现与测试；需要上 NAS 验证时走 `local_plugins` `git pull` + 调用宿主 `/api/v1/plugin/reload/Rsync115Sync`（轮询重试直到返回 `success:true`），部署前明确询问本轮是 alpha 还是正式版。

---

## Product Contract

### Summary

把 Rsync115Sync 的配置页重组为「首屏按映射场景选好就能跑、其余参数分组折叠且每项一句话建议」的形态，配套提供只读的一键健康自检与参数改值建议（覆盖配置页、保存预检和看板状态），并把看板顶部从并列数字和横幅重组为文件流转视图与「最近动态」事件列表，同时修复「补传存量媒体」按钮请求方式错误等存量界面缺陷。

### Problem Frame

插件在功能上已经很完整：支持源端扫描与 Webhook 双通道入库、冷却缓冲、双向对账、CD2 队列在传保护、`.strm` 交叉验证、确认后清理中转源文件、存量分批补传、刮削伴生文件复制以及 7 条聊天指令。但功能密度直接压在了使用者身上。

用户反馈的核心痛点是「配置项太多、描述长，都不知道要怎么下手」「配置时不清楚参数做什么用，配置什么值比较好」。核实代码后可以看到：即便保持「高级设置」关闭，首屏仍展示 4 个全局开关（其中 `listen_transfer` 与 `source_scan_enabled` 名称相近、实际管辖通道不同）、每张映射 5 个输入框与 3 个复选框、全局刮削扩展名输入框、入库冷却、自动重试两项，以及整块的 `strm` 交叉验证卡片（开关、生成方式、宽限期、CD2 队列核对及地址 Token）。其中映射顶部的集中说明块长达 8 段，`strm` 模块说明块接近 200 字，且残留着「不依赖任何插件」的绿色标签和「疑似异常清单在独立标签页」等与现状矛盾的描述。

运行期同样存在「看不清、没法自证」的问题：

- 上传链路跨 CD2 挂载、CD2 后台上传和外部 `.strm` 生成工具多个环节，一旦某处静默失效（例如 CD2 挂载掉线后目标路径变成普通本地目录、CD2 Token 失效、Webhook 路由解析失败），界面缺乏主动体检手段；保存配置目前只检查是否为非空字典并做数值钳制，不校验 `cron` 语法、目录存在性或 CD2 连通性。
- 看板顶部并排展示 7 张统计卡和最多 6~7 条横幅（补传、风控退避、源端已删除、源端扫描滞后、`.strm` 观察中、助手健康、CD2 队列核对、Webhook 计数），用户很难用一条「文件从入库到确认清理」的线索串起来。
- 后端 `/status` 已经返回的 `cd2_backoff_remaining` 与 `webhook.route_failed` 未在页面显示；SQLite 中持续记录的 `events` 表没有 UI 读取入口，文件从清单里消失后用户不知道它经历了什么。
- 已核实的存量缺陷：`Page.vue:1851` 仍以 GET 请求 `/backfill_scan`，而后端自 v0.5.10 起仅注册 POST（`__init__.py:2436-2441`），导致看板「补传存量媒体」按钮调用必返回 405。

### Key Decisions

- **采用「首屏极简 + 按映射场景预设」，而非分步向导或纯文案压缩** — 首屏关闭高级设置后仍有二十多个控件，纯文案压缩解决不了不知从何下手（session-settled: user-directed — chosen over 分步引导流程与布局不动+文案精简: 用户首屏信息过载来自控件与层级本身）；Governs R4, R6, R7, R11, R12
- **预设打包「使用场景」，而非打包限流/冷却等参数档位** — 用户困惑的是保留本地还是清理源文件、刮削文件怎么处理这类用途决策（session-settled: user-directed — chosen over 按参数档位预设: 档位预设不回答本地文件去向问题）；Governs R7, R9
- **场景预设作用在每张映射卡片上，各选各的** — NAS 实际同时存在中转库和普通库，映射用途不同，全局下拉容易与个别映射冲突（session-settled: user-directed — chosen over 全局统一套用预设: 混合用途场景下全局套用会误改其它映射）；Governs R6, R7, R8, R10
- **健康检查做到「一键自检 + 保存预检 + 看板状态」三层贯通** — 既要在配置当下能发现问题，又要在运行后能看到结论（session-settled: user-directed — chosen over 仅手动测试按钮或仅后台自动巡检: 单一入口无法同时覆盖配置与日常运行场景）；Governs R14, R15, R18, R19
- **参数取值引导采用「一句话建议范围 + 体检给改值建议」** — 用户在三个推荐方向中选定此项（session-settled: user-approved — chosen over 仅标推荐值按钮与仅靠展开长例子: 一句话直接回答干什么和配多少，改值建议避免盲目改）；Governs R12, R16, R17
- **将配置减负、健康自检与运行透明度放在同一 Product Contract 内交付** — 呈现完整范围、排除项与取舍后用户明确回复确认（session-settled: user-approved — chosen over 只改配置页或只改看板: 用户确认整体范围共同推进）；Governs R1, R4, R14, R20

---

### Requirements

**功能完整性与兼容红线**

- R1. 现有全部配置参数、7 条聊天指令、定时任务以及同步、对账、重试、`.strm` 交叉验证和源文件清理的安全判定逻辑保持不变，任何功能都不得因界面折叠而消失。
- R2. 老用户已保存的配置在加载与展示时不得被重写，仅在用户主动选择预设、修改输入或确认「一键改为建议值」时才改变对应参数。
- R3. 每个配置字段在首屏或详细设置中都有唯一、可达的编辑位置，不得出现同一字段只在隐藏面板里残留或被重复绑定。

**配置首屏与映射场景预设**

- R4. 配置页首屏只包含「启用同步助手」总开关、目录映射区、全局 `.strm` 生成方式选择与「健康自检」入口，其余参数移入下方分组的「详细设置」区。
- R5. 详细设置顶部的入库控制区把两个开关明确标为「Webhook 推送入库」与「源端扫描入库（主通道）」，各配一句说明指出本开关只控制哪条通道。
- R6. 每张映射卡片默认只展示任务备注名称、本地源目录、CD2 挂载 115 目录和「映射场景」选择，卡片其余字段收进该卡片内的「更多映射设置」折叠区。
- R7. 「映射场景」提供三个预设，套用预设只按下表改写当前映射的 `cleanup_source` 与 `copy_sidecars`，不修改其它映射或全局参数。
  - 「普通库（保留本地）」：`cleanup_source=false`、`copy_sidecars=false`。
  - 「普通库 + 刮削同步」：`cleanup_source=false`、`copy_sidecars=true`。
  - 「中转库（确认后清理本地）」：`cleanup_source=true`、`copy_sidecars=false`。
- R8. 当映射现有开关组合与任一预设不符时，「映射场景」显示「自定义」并保留现状；用户在套用预设后手动修改这两个开关时，场景显示同步切回「自定义」。
- R9. 映射的 `strm_dir` 随所选场景显示对应填写提示与展开行为：选中「中转库（确认后清理本地）」时自动展开更多设置、把 `strm_dir` 标为必填且未填时显示黄色提示，选中「普通库 + 刮削同步」时显示建议填写 `strm_dir` 的提示，选中「普通库（保留本地）」时不作额外提示。
- R10. 映射卡片列表继续使用现有的「任务备注名称」Tab 条与左右滑动切换交互，新增与删除映射后的落点行为保持不变。

**详细设置分组与一句话参数说明**

- R11. 移出首屏的参数按用途分为「入库通道与调度」「限流与风控」「失败重试与超时」「文件过滤与排除」「strm 交叉验证与催办」「刮削伴生文件复制」六组，默认折叠。
- R12. 每个参数标签下只展示一句「干什么用 + 建议范围」的短说明（约 45 字以内），更长的原理说明统一放进该分组内按需展开的折叠说明块。
- R13. 清理与现状矛盾的界面文案：移除 `strm` 交叉验证标题旁的「不依赖任何插件」标签，把指向「独立疑似标签页」的文案改为指向「异常清单」，并同步修正代码中描述已删除功能的残留注释（不改动接口返回字段本身）。

**只读健康自检与保存预检**

- R14. 新增只读健康自检，检查过程中不创建测试文件、不写入源目录或挂载目录、不调用任何 115 写接口，每项结果分级为「严重」「注意」「未核实」或「正常」。
- R15. 环境检查覆盖：`rsync` 命令可用（`shutil.which`）、各映射源目录存在且可读（限时探测，超时标「未核实」）、各映射 CD2 目标目录位于 CD2 已挂载目录下（依据 CD2 挂载表与路径段对齐核对，容器路径与宿主机路径后缀匹配；CD2 API 未配置 Token、连接超时或失败时该项标为「未核实」，接口连通但挂载列表为空或无匹配才判「严重」）、各映射 `strm` 目录冲突检查（仅当与任一 `src`/`dest` 重叠、或与其他同样开启 `copy_sidecars` 的映射 `strm_dir` 重叠才判「严重」；共用 `strm_dir` 但未同时复制伴生文件不算冲突）、`cron` 与 `source_scan_cron` 两个 Cron 表达式均做 APScheduler 解析检查（`source_scan_cron` 非法在源扫描关闭时降为「注意」）、CD2 API 地址与 Token 可连通（连通时展示返回的 CD2 版本号）。
- R16. 参数合理性检查规则如下：`cleanup_source` 开而 `strm` 目录为空判「严重」（清理闸门静默不生效）；互斥或无效开关组合判「注意」且 `fix=None` 只给手动指引——包括 `cleanup_source` 与 `copy_sidecars` 同开、`copy_sidecars` 开但 `strm` 目录为空、`copy_sidecars` 开但源端扫描关闭（后两项在插件 `enabled=true` 时评估）、`strm_check_enabled` 开但无映射填 `strm` 目录；数值偏离宽建议区间判「注意」——包括限流开启且单批上限大于窗口上限（均大于 0）、`delay_hours` 不在 4~24 小时、`strm_grace_minutes` 不在 5~120 分钟、`auto_retry_enabled` 开启且 `auto_retry_limit` 不在 1~5 次（其余限流/超时/窗口参数偏离建议区间只提示不自动改，24 小时冷却等有意设置不提示）。
- R17. 每条「注意」或「严重」结果都给出当前值、建议值与一句原因；「一键改为建议值」仅开放纯数值参数项（`delay_hours`、`upload_batch_size`、`strm_grace_minutes`、`auto_retry_limit`）且复选框默认不勾选，路径（`strm_dir`）与互斥开关（`cleanup_source` 等）只提供手动定位指引，由用户确认后才写入表单，未确认的项绝不改动。
- R18. 用户在配置页点击「保存」时自动执行自检；若存在「严重」项，弹出对话框列出问题及后果，提供「返回修改」与「仍然保存」两个选择，并在对话框内允许勾选建议修复项后再保存；后端保存接口保持非硬拦截兼容。
- R19. 看板展示最近一次自检的汇总结果与检查时间，提供「立即自检」与「去修改配置」入口；仅持久化最近一次自检摘要（存于插件 `save_data` 而非用户配置 `update_config`），只有手动「立即自检」与保存成功后的自检结果才更新该摘要，被用户取消或「返回修改」的保存预检不得覆盖看板摘要；不在后台定时任务里自动执行全量自检。

**看板运行流转与最近动态**

- R20. 看板顶部用一条流转链路展示文件去向：「冷却缓冲中 → 冷却就绪待传 → 上传与对账 → 观察确认中 → 已完成（累计）」，每个环节配一句「正在等什么/接下来会怎样」；前三段及观察确认段点击跳到对应过滤后的列表（冷却与就绪分别过滤，补传剩余在就绪段旁注），「上传与对账」仅在传输进行中展示当前批次进度状态、空闲时显示「空闲」字样而不虚标队列数量，「已完成（累计）」不跳转并注明「累计成功数，不逐条列出」；「待清理」列表仍保留独立入口与 R24 说明。
- R21. 需要用户关注或正在暂停的异常与状态收拢到一条分级汇总区（对账异常、`strm` 疑似异常、115 风控退避倒计时、源端扫描滞后、CD2 队列核对异常或退避、Webhook 被拒或无法解析异常），替代当前多条并列横幅；全部正常时不占首屏高度，异常项点击跳到「异常清单」并按对应类型（`broken` 或 `suspect`/`watching`）过滤。
- R22. 新增「最近动态」只读列表，从事件表（`store.py` 中 `events` 表，字段 `id, key, at, action, detail`）按主键倒序分页读取记录并展示时间、中文动作标签与文件标识；经用户确认允许补写 `done`（完成）、`cleaned`（已清理源文件）、`ignore`（已忽略）纯展示事件、取消 `retire` 时清空该 key 历史的逻辑，并把保留策略改为「每 key 最多 20 条且最多保留最近 30 天」，不改动任何台账状态迁移、同步或清理判断。
- R23. 看板补充显示后端已返回的 `cd2_backoff_remaining` 倒计时，以及 `webhook` 中活跃的真实异常计数（`rejected`、`unrecognized` 等，仅在 `enabled` 与 `listen_transfer` 开启时展示提示）；同时保留对 `route_failed` 字段的安全渲染（仅当它被注入为真且计数均为 0 时也能显示，见 AE7），不在前端伪造后端不会产生的路由失败。
- R24. 「待清理」列表继续保持只读，并逐条显示已确认或剩余等待/阻塞原因，可从 R20「观察确认中」旁的「切到待清理」入口直接定位查看。

**存量缺陷修复**

- R25. 看板「补传存量媒体」按钮改为通过 POST 调用 `/backfill_scan`（传空参数 `{}`），使扫描结果确认框和后续补传流程可用；同步进行中或扫描锁被占用时按钮禁用或给出明确提示，不引入新的筛选输入框。

### UI Layout and States

以下界面布局为需求级区域关系与四态约束，具体组件层级与像素样式由实现计划（ce-plan）落实。

```mermaid
flowchart TB
  subgraph CFG["配置页 Config.vue"]
    C1["顶部标题栏（版本号 + 关闭）"]
    C2["首屏：启用同步助手总开关"]
    C3["首屏：目录映射区（Tab + 左右滑动）<br/>卡片折叠态 = 备注 / 源目录 / 目标目录 / 映射场景<br/>卡片折叠区 = strm目录 / 网盘目录 / all_ext 等"]
    C4["首屏：.strm 生成方式（P115StrmHelper / 外部工具）"]
    C5["首屏：健康自检摘要条 + 立即自检按钮"]
    C6["详细设置（六组折叠，默认收起）"]
    C7["底部固定操作栏：健康自检 / 保存"]
  end
  C1 --> C2 --> C3 --> C4 --> C5 --> C6 --> C7
```

| 控件 / 区域 | 未启用或初始态 | 启用但未满足前提 | 运行中 / 正常态 | 失败 / 严重异常态 |
|---|---|---|---|---|
| 映射场景选择（R7–R9） | 「普通库（保留本地）」默认匹配，显示 `cleanup_source` 与 `copy_sidecars` 关闭 | 选中「中转库」但未填 `strm_dir`：黄色提示「需填写 strm 目录才能确认后清理」，已自动展开该字段 | 匹配预设且必填项完整：绿色简述「确认后保留本地」或「确认后清理本地」 | 两个开关都不匹配预设：显示「自定义」，下方列出当前生效的开关组合，不判为错误 |
| 配置页健康自检（R14–R18） | 尚未自检：中性「未检查，点『立即自检』检查环境与参数」 | 检查进行中：禁用重复点击并显示进度（超时由服务端预算兜底） | 0 严重且 0 未核实：绿色「环境正常」（含 0 注意）；仅有「注意」时黄色「可正常使用，有 N 项建议优化」 | 有「未核实」且无严重时蓝灰「部分项目未核实」（展开列出原因）；有「严重」用红色列出并附默认不勾选的数值「一键改为建议值」勾选项 |
| 保存预检弹窗（R18） | 自检通过：不弹窗，直接保存成功 toast（沿用悬浮提示） | 仅有「注意」：保存成功 toast 后附一句「有 N 项参数建议可优化，可在自检结果查看」 | 「仍然保存」被点击：关闭弹窗并保存原配置（不改未勾选值） | 有「严重」项：弹窗红/黄列出问题及后果，提供「返回修改」「仍然保存」，弹窗内可勾选建议项后点「应用修复并保存」 |
| 看板自检摘要卡（R19） | 从未跑过自检：灰色「尚未体检」+「立即自检」按钮 | 上次自检为「未核实」（如未填 CD2 Token）：蓝色/灰色列出未核实原因及补配引导 | 最近一次全通过：绿色「健康（检查于 N 分钟前）」+「立即自检」「去改配置」 | 最近一次有注意/严重：对应黄色或红色徽标「N 项注意 / M 项严重」+ 展开查看清单 |
| CD2 队列核对状态（R15, R23） | 开关关闭：不显示 | 开关开启但未填 Token：黄色「已开启但未生效（缺 API Token）」 | 查询正常：蓝色简述「正在上传的文件受保护，不误判疑似」；无在传任务时并入折叠摘要 | 查询失败或退避中：黄色显示 `cd2_last_error` 与 `cd2_backoff_remaining` 剩余分钟 |

```mermaid
flowchart LR
  A["冷却缓冲中<br/>冷却倒计时后自动上传"] --> B["冷却就绪待传<br/>等批次/窗口配额或同步 cron"]
  B --> C["上传与对账<br/>rsync 传输中（有进度条）→ 大小核对"]
  C --> D["观察确认中<br/>等 .strm 确认；另有待清理只读入口"]
  C --> E["已完成（累计）"]
  F["异常分支：对账异常 / strm 疑似 / 风控退避 / 扫描滞后"] -.-> B
  F -.-> C
```

### Key Flows

- F1. 新用户首次配置两个不同用途的映射
  - **Trigger:** 新用户打开配置弹窗（「高级设置」关闭）。
  - **Actors:** 插件使用者。
  - **Steps:** 开启「启用同步助手」→ 添加映射「普通剧」（填源目录与 CD2 目标目录，场景选「普通库（保留本地）」）→ 添加映射「中转」，切到该 Tab 选「中转库（确认后清理本地）」，按提示在自动展开的 `strm_dir` 中填入目录 → 点击保存。
  - **Outcome:** 自动执行保存预检；通过则保存生效，不打扰用户去配置限流、超时或 CD2 Token 参数。
  - **Covers R4, R6–R11, R18**

- F2. 老用户打开新版配置页
  - **Trigger:** 已配置过多个映射及自定义限流的用户升级后打开配置页。
  - **Actors:** 插件使用者。
  - **Steps:** 加载现有配置 → 首屏展示折叠后的映射卡片（匹配预设的显示预设名，混合组合的显示「自定义」）→ 已保存限流参数显示在「限流与风控」折叠组内且数值不变 → 用户未改任何值直接保存。
  - **Outcome:** 保存后的后端配置字典与用户原有配置完全一致（除后端既有的字段规范化）。
  - **Covers R1–R3, R8, R11**

- F3. 用户根据体检建议修正不合理的参数
  - **Trigger:** 用户在配置页点击「健康自检」或在保存预检中看到「注意/严重」结果。
  - **Actors:** 插件使用者。
  - **Steps:** 查看结果列表（例如「冷却时长 0 小时，建议 4 小时以等待字幕与刮削」「映射 X 同时开启了删除源文件和复制刮削伴生文件，建议只开其中一项」）→ 勾选想采纳的「建议值」→ 点击「应用选中建议」。
  - **Outcome:** 表单中仅被选中的参数值变为建议值并标记为待保存，未勾选项与列表外参数原样保留。
  - **Covers R14, R16, R17**

- F4. 用户在手机上看板排查「为什么这部片还没上传」
  - **Trigger:** 用户从手机端打开插件看板，收到疑似异常通知或想确认进度。
  - **Actors:** 插件使用者（手机端浏览器）。
  - **Steps:** 查看看板自检摘要与流转链路 → 点「冷却就绪待传」数字或「观察确认中」旁的「切到待清理」按钮 → 下方列表自动切到对应 Tab/过滤状态 → 打开「最近动态」核对该文件最近的入队、上传、确认或移出记录。
  - **Outcome:** 无需 SSH 翻日志即可判断该文件处于正常等待、外部确认中、还是被风控/异常暂停。
  - **Covers R20–R24**

### Acceptance Examples

- AE1. 混合开关映射的「自定义」回显
  - **Covers R2, R7, R8.**
  - **Given** 某映射已保存 `cleanup_source=true` 且 `copy_sidecars=true`，**When** 配置页加载，**Then** 场景选择器显示「自定义」，两个开关保持原值不变。
- AE2. 预设只改当前映射
  - **Covers R7, R9.**
  - **Given** 映射 A 已是「普通库（保留本地）」，映射 B 为「自定义」，**When** 用户把映射 B 的场景切为「中转库（确认后清理本地）」，**Then** 仅映射 B 的 `cleanup_source` 变为 `true`、`copy_sidecars` 变为 `false` 且 `strm_dir` 被自动展开标必填，映射 A 不受影响。
- AE3. 关闭交叉验证不影响源文件清理的确认依据
  - **Covers R1, R16.**
  - **Given** 某映射开启 `cleanup_source` 且填有 `strm_dir`，用户关闭了 `strm_check_enabled`，**When** 运行清理判断，**Then** 仍以磁盘上对应视频 `.strm` 文件真实存在作为确认依据（清理逻辑本就不读取 `strm_check_enabled`），自检不得把关闭交叉验证误报为「清理会在未确认时删源文件」。
- AE4. CD2 目标目录不在挂载点下且允许仍保存
  - **Covers R14, R15, R18.**
  - **Given** CD2 API 可连通，映射的 `dest` 路径存在但不在 CD2 `GetMountPoints` 返回的任何挂载目录下，**When** 用户点击保存，**Then** 自检将该 `dest` 标为「严重（疑似挂载未生效，文件可能写入本地磁盘）」，弹出确认框；用户点击「仍然保存」后配置照常保存。
- AE5. 未配置 CD2 API Token 时不报假绿
  - **Covers R15, R19.**
  - **Given** CD2 API Token 为空（即使 `cd2_query_enabled` 关闭），**When** 执行健康自检，**Then** CD2 挂载归属项与 Token 连通项标为「未核实」并提示补充 Token 后可核实挂载防呆，整体自检结果不计为「全部通过」（显示蓝灰「部分项目未核实」，不显示绿色「全部通过」，保存预检仅对「严重」项弹确认框）。
- AE6. 未确认的建议项绝不写入
  - **Covers R2, R17.**
  - **Given** 自检产生 3 条可改建议值（`delay_hours`、限流单批上限、`auto_retry_limit`），**When** 用户只勾选第 1 条并点「应用选中建议」，**Then** 只有 `delay_hours` 在表单中改变，另两项保持原值。
- AE7. 无流量的 Webhook 路由失败仍可见
  - **Covers R21, R23.**
  - **Given** Webhook 累计接收/入队计数均为 0，但状态接口返回 `route_failed=true`，**When** 渲染看板，**Then** 异常区显示 Webhook 路由失败提示。
- AE8. 补传存量按钮调用成功
  - **Covers R25.**
  - **Given** 插件已配置映射且当前空闲，**When** 用户在看板点击「补传存量媒体」，**Then** 前端向 `/api/v1/plugin/Rsync115Sync/backfill_scan` 发出 POST 请求并正常展示候选统计确认框，不再返回 405。

### Scope Boundaries

**本轮不做（明确排除）**

- 不实现此前已放弃讨论的「CD2 云端确认上传闸门」（即用 CD2 `Finish` + `GetSubFiles(forceRefresh=true)` 查 115 云端目录取代 `.strm` 作为上传成功判据；参考未实施计划 `docs/plans/2026-12-25-1520-feat-rsync115sync-cd2-upload-confirm-plan.md`）。
- 不新增扫描并删除 115 网盘或 CD2 挂载目录中 `..` 临时残留文件的「幽灵清理」工具（`TODO.md` 第 5 项，遍历加破坏性删除，风控与误删风险高）。
- 不修改 rsync 命令参数、冷却/限流配额算法、`.strm` 观察判定算法、对账规则或清理安全闸门本身。
- 不新增映射预设的持久化字段、不新增「预设锁定」功能，也不把「自检修复建议」做成后台自动改写用户配置的守护进程；**考虑过但不建**：Token 输入框旁「清除已存 Token」快捷按钮（现有界面文案已提供「填入一个空格再删掉后保存」的清除路径，属未请求的便利机制，按机制精简原则不做）。
- 不改 7 条聊天指令的名称与参数格式；`/rsync_status` 可在保持原有字段的同时复用自检摘要，但非本轮硬性要求。
- 不把实现拆成需要单独发正式版的多阶段上线：各子块可分批提交 alpha 验证，但属于同一个产品范围。

### Dependencies / Assumptions

- CD2 挂载表核对依赖 CD2 API 地址与有效 Token；生产环境已验证 `GetMountPoints` 与 `GetRuntimeInfo` 在 CD2 1.2.5 与插件当前 `cd2.py` 客户端上可用（代码位置 `plugins.v3/rsync115sync/cd2.py:826`、`cd2_ops.py:143`）。
- 「最近动态」依赖 SQLite `events` 表已有的写入记录；假设既有事件记录已覆盖入队、同步完成、移出、忽略等主要状态变化——若规划时发现某些关键动作未写入 `events`，在本产品契约内只补充只读查询所需的展示或按既有写入点读取，不改变业务状态机（如需新写事件点，列入实现计划任务并说明零业务侵入）。
- 假设宿主插件接口包装保持 Axios 行为（已在 MoviePilot-Frontend `src/api/pluginInstance.ts` 核实 `createScopedPluginApi` 直接透传 `.get`/`.post` 方法），所以 GET→POST 修正方式与 v0.5.10 其他 POST 端点一致。
- 移动端布局遵循仓库既有约束：输入行纵向（`setting-row-stacked`）、标签放输入框外（`.stacked-label`）、长路径 `wrap-anywhere`；任何 `@media` 规则不得插在 `Config.vue` 基础 `.setting-row` 规则之前（否则破坏 `test_config_layout_no_overflow.py`）。

### Outstanding Questions

无未决产品问题（原需求中的三项 Deferred to Planning 已在下文 `Planning Contract` 中定案：参数建议区间表见「参数建议表」，最近动态首屏展示条数定为 20 条，自动改建议值白名单定为纯数值参数四项）。

---

### Sources / Research

- 现状核查底稿（只读引用摘录，本机路径 `/tmp/compound-engineering-1000/ce-brainstorm/rsync115sync-ux-health/grounding.md`）与独立断言核查结果（8 条断言中 6 条确认、2 条修正——`ledger.events` 为整数计数而非列表、清理确认依据为磁盘 `.strm` 存在而非台账 `done`——均已反映在本契约 R15、R22、AE3 中）。
- `plugins.v3/rsync115sync/src/components/Config.vue:78-200`（首屏基础开关）、`:204-396`（映射卡片与冷却调度）、`:401-575`（自动重试与高级过滤/限流）、`:577-838`（`strm` 交叉验证卡片，含 `:588` 误导标签与 `:763` 过时文案）。
- `plugins.v3/rsync115sync/src/components/Page.vue:64-118`（两行共 7 张统计卡）、`:192-330`（多条并列横幅）、`:498-512`（四个列表 Tab，含 `:504` 合并后的「异常清单」）、`:1851`（`backfill_scan` 错误使用 GET 的调用点）。
- `plugins.v3/rsync115sync/__init__.py:2409-2463`（`get_api` 注册表，`:2441` 仅注册 POST `/backfill_scan`）、`:2639-2740`（`_api_save_config` 仅做非空校验与数值钳制）、`:3496-3502`（`ledger.events` 返回整数行数）。
- `plugins.v3/rsync115sync/store.py:255-261`（`events` 表结构 `id, key, at, action, detail`）、`:564`（现有按 key 查询事件的方法 `events_of`）；`cleanup.py:43-51,146-148`（清理确认闸门 `pair_cleanup_enabled` 与磁盘 `.strm` 检查）。
- `plugins.v3/rsync115sync/cd2.py:755`（分页版 `fetch_upload_queue`）、`:826`（`fetch_mount_map` 读取 CD2 挂载点表）；`strm_ops.py:770-778`（`strm_exists` 磁盘存在性回调）。
- 宿主前端接口代理实现：MoviePilot-Frontend `src/api/pluginInstance.ts`（`createScopedPluginApi` 直接透传 Axios 的 `.get`、`.post` 方法）。
## Planning Contract

**Product Contract preservation**：restructured, no scope change — 保留全部 R1–R25、F1–F4、AE1–AE8 编号与核心含义。仅按研究阶段源码核实结果澄清原文内部互相打架的表述：① R7/R9 分工为「R7 规定预设写入的两个开关值、R9 规定 `strm_dir` 提示与展开」，「普通库 + 刮削同步」与「中转库」都按 R7 覆盖两个开关；② R15 的 `strm_dir` 冲突定义与现有 `_sidecar_copy_skip_reason`（共用 `strm_dir` 但未同时开启伴生复制属合法）及路径段对齐规则对齐，避免把 NAS 上正在运行的共享 `strm_dir` 配置误报为「严重」；自检额外把「与任一映射 `dest` 重叠」纳入防呆（`_sidecar_copy_skip_reason` 只查 `src`）；③ R22 按用户刚确认的「允许补写完成/清理/忽略展示事件并有界保留」消除与旧「不改事件写入逻辑」字样的矛盾；④ R23/AE7 区分真实活跃 Webhook 异常计数与当前后端从不写真的 `route_failed` 字段；⑤ R20/R21 使流转数字与真实计数源一致、点击能到达对应过滤列表；⑥ R19/AE5/自检四态表统一「0 严重且 0 未核实才是绿色全过」「未核实不触发保存弹窗」「取消预检不覆盖看板摘要」。因实现方式落定时无新产品范围分叉，用户已在 Phase 5.1.5 总结中确认上述取舍。

### Key Technical Decisions

- KTD1. **纯规则放进新建无宿主依赖的 `health.py`，由 `__init__.py` 中的薄方法适配** — `plugins.v3/rsync115sync/health.py` 顶层只导入标准库（`shutil`、`os`、`concurrent.futures`、`time`）与插件内纯模块（`.constants` 或内置默认常量）；`CronTrigger` 校验器、CD2 探针、文件探测函数全部通过参数依赖注入，因此 `uv run --with pytest pytest --noconftest` 能在无后端的本机直接单测，并能用桩替换 FUSE 卡死与 CD2 断连场景。`__init__.py` 中不写顶层 `ClassDef`（`tests/v3/rsync115sync/test_config_applies_runtime.py` 取第一个顶层类作插件类），端点方法参数只标 `Optional[Dict[str, Any]]` 或普通标量（`test_endpoint_signatures.py` 约束）。
- KTD2. **自检直接调用 `cd2.py` 底层只读方法并显式给短超时，绝不走 `_cd2_uploads`/`_cd2_mount_map` 缓存包装** — `cd2_ops._cd2_mount_map`/`_cd2_note_failure` 会在查询失败时写入 300 秒运行退避并污染运行时缓存，让预检测试错误 Token 反噬线上「上传中保护」5 分钟。自检适配层直接调 `cd2.fetch_mount_map(url, token, timeout=4.0)` 与新增的 `cd2.fetch_product_version(url, token, timeout=4.0)`（用 `call_grpc_web` 调 `clouddrive.CloudDriveFileSrv/GetRuntimeInfo`、解析 `RuntimeInfo` 字段 2 字符串 `productVersion`，参考 `plugins.v3/rsync115sync/cd2.py:670,826`），**不写** `_cd2_cache`、`_cd2_mount_cache`、`_cd2_backoff_until`、`_cd2_last_error`，即使 `cd2_query_enabled=false` 或正处于退避期，只要用户填写了地址与 Token 就允许探测连通性（CD2 探测失败标「未核实」，与 `cd2_query_enabled` 运行期开关无关）。
- KTD3. **预检/自检 Token 三态严格复用 `_payloadForBackend()` 语义，绝不回显、不落盘** — 前端送自检接口用 `_payloadForBackend()`（已含空串 + `cd2_api_token_set` 时删 `cd2_api_token` 键的逻辑），后端解析：键存在 → `str(body["cd2_api_token"]).strip()`（空串即用户明确无 Token），键不存在 → **仅当解析后的地址与 `self._cd2_api_url`（各自 `.strip()` 并去掉末尾 `/` 归一后）一致时才沿用 `self._cd2_api_token`**；若表单换成了新地址且未填 Token，CD2 两项直接判「未核实」并提示「已更换地址，请为新地址显式填写 Token」，绝不把已存 Token 发往新地址；地址必须以 `http://` 或 `https://` 开头，否则不发起请求直接判「未核实」。错误摘要生成前先把非空 Token 从异常文本替换为 `***` 再截断 120 字。返回 JSON、日志和持久化的 `health_summary` 都不包含 Token。清空 Token 沿用现有界面文案「填入一个空格再删掉后保存」路径，本轮不新增清除按钮。
- KTD4. **CD2 挂载归属判定区分 `{}`（连通但零挂载）与查询失败（None/异常），容器/宿主机路径按段对齐并做 `/proc/self/mountinfo` 只读佐证** — 先规范化为纯字符串路径段（去掉末尾 `/`、折叠重复 `/`，不调用 `os.path.realpath`）：① `dest` 规范化后与某 `mountPoint` 完全相等或为其严格子路径 → 命中；② 否则用 `mountPoint` 的各后缀去对齐 `dest` 的前缀，要求匹配段数 ≥2（例如 `CloudNAS/115` 两段可匹配宿主 `/volume2/CloudNAS/115` 与容器 `/CloudNAS/115`；单段短尾如仅 `115` 在多个挂载点候选间不唯一时不硬认，标记歧义），取最长匹配并拒绝多挂载同长并列歧义；③ API 连通且挂载表为 `{}`（已无任何挂载）或无匹配（非歧义）→ 判「严重：CD2 目标目录未落在已挂载的网盘目录下」；`/proc/self/mountinfo` 含非本地文件系统类型（`fuse.clouddrive`/`fuse` 等）且覆盖 `dest` 可作为正向佐证。判「严重」仍需附加说明「若容器与宿主机挂载写法特殊，请确认 CD2 映射无误」，不拦截最终保存。对齐内核与既有 `cd2.py` 的 `map_local_to_cloud` 同源（优先复用其段对齐逻辑并在其上叠加 ambiguity 标记与 mountinfo 佐证，或两处各配一条防漂移测试），避免健康自检与上传队列保护的挂载判定漂移。
- KTD5. **文件系统探测在独立小线程池执行并受全局墙钟预算约束，重叠判定只用字符串路径** — `src` 存在/可读与 `strm_dir` 存在性探测复用插件实例级持久化的固定 2 槽 daemon 工作线程池（只创建一次，绝不每次请求新建 `ThreadPoolExecutor`——否则 FUSE 卡死时每调一次就泄漏 2 个非 daemon 线程并拖死宿主退出；对每批任务用 `concurrent.futures.wait(futures, timeout=10.0)` 限时收结果、不 `wait=True` 死等 D-state 内核调用）；全局预算 10 秒，到期未返回的项标「未核实（文件系统响应超时）」；`dest` 不做 `os.listdir` 遍历（只读 `/proc/self/mountinfo` 与按段对齐）；路径重叠用 `os.path.normpath` 后的 `commonpath` 纯字符串计算，绝不用 `paths.py` 内会触发 `realpath` 的方法。
- KTD6. **六组详细设置用 `v-show` + 默认 false 的分组布尔值承载，保留现有 `showAdvanced` 兼容键但重新解释其含义** — 6 个分组用 `v-show="openGroups[key]"`（不用 `v-if` 或 `<v-expansion-panels>`，保证输入 DOM 始终挂载、满足既有 `test_config_layout_no_overflow.py` 对 Ctrl+F/输入保留模式的期待，同时避开 `<v-expansion-panels>` 禁用断言）；打开页面时所有 6 组默认收起（不再读取 `localStorage` 的 `rsync115sync.showAdvanced === '1'` 展开全部，旧 key 在 `onMounted` 移除以防误触）。映射卡片「更多映射设置」按 `pair.__uid` 存展开布尔（放非序列化的 `pairExpanded` 映射，切换 Tab 不丢失、删除映射不误位移）；**`addPair()` 必须为新建映射生成 `__uid`（自增计数器即可），`loadConfig()` 在 `Object.assign(config.value, res.data)` 后按位置为缺少 `__uid` 的映射复用/补发 `__uid`（保存后重载仍保持同一组 `__uid`，使展开状态与 `applyPreset` 的自动展开不丢）**，`_payloadForBackend()` 负责剥离 `__uid`（现有循环已删，保持）；`:model-value="presetOf(pair)"` + `@update:model-value="applyPreset(pair, $event)"` 绑定场景下拉，绝不写 `pair.scene` 持久化字段；`:items` 中「自定义」设 `disabled: true` 仅作回显，下方常驻小字列出当前实际开关组合。
- KTD7. **新增三个只读/动作接口（参数仅普通类型），看板取数与补传调用各自独立** — 在 `get_api()` 注册：`POST /health_check`（`body: Optional[Dict[str, Any]] = None` 承载未保存表单；手动在配置页/看板跑自检；返回 `{success: True, summary: {...}, items: [...]}`；仅当调用方传 `persist: true`（即看板手动自检或保存成功后自动跑）时才 `save_data("health_summary", summary)`）、`GET /health_summary`（`limit` 等无复杂参数；返回持久化的最近一次摘要，供配置页与看板读取而不改动 `/status` 既有结构测试）以及 `GET /events`（参数 `limit: int = 20, before_id: Optional[int] = None`；只读查 `events` 表）。`get_api` 源码字符串中不得新增 `"P115StrmHelper"`（保持恰好 1 次命中，`test_helper_dependency_boundary.py:118`）；`_api_health_check` 等方法体内部若调用外部逻辑用模块别名或薄封装，避免触发 helper 边界测试的敏感词扫描（边界测试允许的标识以 `tests/v3/rsync115sync/test_helper_dependency_boundary.py` 现有 `allowed` 集合为准，必要时同步精确白名单）。
- KTD8. **补写展示事件并改保留策略为「每 key 20 条 + 30 天窗口」，按主键倒序键集分页读取** (session-settled: user-approved — chosen over 严格不改事件写入逻辑并缩小展示承诺: 不改写入逻辑会导致已完成文件被 retire 抹掉历史、重启后清空离场事件，最近动态失去最大价值) — 在 `store.py` 的 `Store` 上新增 `recent_events(limit=20, before_id=None)`（SQL：`SELECT id, key, at, action, detail FROM events WHERE (? IS NULL OR id < ?) ORDER BY id DESC LIMIT ?`，走自增主键倒序，避免全表排序与 offset 漂移）和 `prune_events(max_age_secs=30*86400, keep_per_key=20)`；新增索引 `CREATE INDEX IF NOT EXISTS idx_events_at ON events(at)` 并在建表 SQL 与 schema 初始化两处保证幂等。`trim_events()` 方法保留签名但内部改为调用新保留策略（每 key 保留最近 20 条 + 删除 `at < now-30d` 的记录，**不再按「key 不在 files 表中」删除离场记录**）；另外在插件已有的周期性巡检维护入口（现有定时任务收尾处）加节流裁剪：用 `save_data('last_event_prune')` 记录时间戳，距上次超过 24 小时才调用一次 `prune_events(30*86400, 20)`（异常吞掉只记日志，不新增定时任务），保证长运行不重载实例也按 30 天窗口收敛；删除 `LedgerMapping.retire()` 中的 `DELETE FROM events WHERE key = ?`，改为在 `upsert` 落 `STATUS_DONE` 成功后写一条 `action="done"` 事件；在源文件清理成功点写 `action="cleaned"`（key 用对应视频文件 key，`detail` 写映射名），在 `_api_add_ignore` 与 `_api_strm_ignore` 成功添加时写 `action="ignore"`（若 key 较长仅截断到 256 字符落 `detail` 或 key 原样存、由前端 `wrap-anywhere` 显示）；`LedgerMapping._note` 在写 `fail` 时把记录中的 `reason`/`fail_reason` 放进 `detail`（非空才传），`dequeue` 已写来源队列名，前端标签表映射为「离开 {来源队列}」。以上补写全部用现有 `self._ledger.log_event`（自带失败返回 `False` 不抛异常），任何台账降级（`_ledger is None` 或 `not usable`）均静默跳过或返回 `{"success": True, "items": [], "degraded": True}`。
- KTD9. **保存预检前端状态机单飞串行，快照隔离，按已存/将存值落摘要** — 用一个 `preflighting` 布尔锁住整个「预检 + 保存」流程（顶栏自检按钮与保存按钮在 `saving || preflighting` 时禁用）；开始时复制 `snapshot = _payloadForBackend()` 并发 `POST /health_check`（`{config: snapshot, persist: false}`）：无「严重」→ 直接执行 `POST /config`（带 `snapshot`），若仅有「注意/未核实」在悬浮成功提示后附一句纯文本「有 N 项可优化建议或未核实项，可在健康自检中查看」；有「严重」→ 打开 `<v-dialog persistent>`，预检结果默认不勾选数值建议项。弹窗内三个动作：「返回修改」（含 Esc/关闭按钮）→ 关闭弹窗、清空 `selectedFixIds`、复位 `preflighting=false`，丢弃弹窗内已勾选建议（不写表单也不保存），自动展开并定位第一个严重项所在分组与映射；「仍然保存」→ 保存**原 `snapshot`**（忽略弹窗里刚勾的任何建议复选框）；「应用选中建议并保存」（仅当选中 ≥1 项时可点）→ 把选中建议 patch 到当前 `config.value` 后取最新 `_payloadForBackend()` 保存并关闭弹窗，**不递归再进预检**（若用户选「返回修改」再手动点保存则重走新预检）。保存成功后后台再调一次 `POST /health_check`（传 `{config: _payloadForBackend(), persist: true}`）更新持久化摘要并重新拉取配置（沿用 `loadConfig` 刷新 `_snapshot`），保存成功提示使用后端返回的 `res.message`（保留「定时任务重建失败」后缀）。
- KTD10. **预设匹配与建议应用不依赖持久化字段，映射场景与手动复选框实时双向一致** — 纯函数 `presetOf(pair)`：按 `Boolean(pair.cleanup_source)` 与 `Boolean(pair.copy_sidecars)` 组合返回 `keep`（false/false）、`sidecar`（false/true）、`staging`（true/false）或 `custom`（true/true）；`applyPreset(pair, presetKey)` 只改这两个布尔并展开对应卡片「更多映射设置」（选 `staging` 时自动展开并给 `strm_dir` 黄色提示，`sidecar` 显示建议填 `strm_dir` 提示），绝不改 `strm_dir`、`pan_dir`、`all_ext` 或其它映射。建议应用统一走 U6 的 `applySelectedFixes(items)`：只对选中项按 `item.fix.key` / `item.fix.value` 写全局 `config.value[key]`（当前可自动改项全为全局数值参数，不涉及 pair 级写入），不碰非勾选字段。
- KTD11. **看板流转与异常点击用显式过滤参数落到已有四个 Tab，不新造伪清单** — `Page.vue` 维持 `currentTab`（`'queue'|'failed'|'pending_cleanup'|'ignored'`），新增非持久化 `queueStateFilter`（默认 `''` 代表合并 `'cooling,ready'`，取值 `'cooling'`/`'ready'`）与 `failedStateFilter`（默认 `''` 代表原有合并拉取，取值 `'watching'`/`'broken'`/`'strm'`）；`goFlow` 映射为：`cooling`→`queue`+`state='cooling'`、`ready`→`queue`+`state='ready'`、观察确认→`failed`+`state='watching'`、对账异常→`failed`+`state='broken'`、疑似异常→`failed`+`state='suspect'`；`fetchTabItems` 与 `goToPage` 必须共用同一个按当前过滤值计算要拉 `state` 集合的纯函数（`goToPage` 不再硬编码 `'cooling,ready'`/`'broken'`）；过滤生效时 `fetchTabItems` 在请求前把未包含在本次请求集合里的分页数据桶（`queuePageData`/`failedPageData`/`watchingPageData`/`strmPageData` 中对应 ref）的 `items` 置 `[]`、`total` 置 `0`；模板里 `failed` Tab 下对账异常块、疑似异常块、观察中块的外层 `v-if` 除原有全局计数条件外必须叠加过滤条件（例如 `failedStateFilter === '' || failedStateFilter === 'broken'`），不能只靠全局计数与清空分桶；用户手动点击顶部 Tab（非 `goFlow` 触发）时清空两个过滤值并重新拉全量；「最近动态」独立 `fetchRecentEvents(beforeId)`，页面挂载即拉首 20 条并默认展开显示这 20 条（可手动「收起/展开」与「刷新动态」），底部「加载更多」用 `nextBeforeId` 追加更早记录，不参与 5 秒轮询覆盖避免滚动跳回顶部。

### High-Level Technical Design

下面三张示意只表达模块职责边界与关键决策分支（实现签名以单元内 Approach 为方向指导，不写框架代码）。

**1. 自检后端分层与只读边界**

```mermaid
flowchart LR
  subgraph FE["Vue 前端"]
    UI_CFG["Config.vue 立即自检 / 保存预检"]
    UI_PG["Page.vue 立即自检"]
  end
  API["__init__.py 薄适配方法<br/>_api_health_check"]
  PURE["health.py（纯规则，零 app.*）"]
  EXT["注入的外部探测函数"]
  CD2["cd2.py fetch_mount_map / fetch_product_version<br/>独立短超时，不写缓存与退避"]
  FS["有界小线程池 + 10s 全局预算<br/>src/strm_dir 存在性 + 纯字符串重叠比对"]
  ST["save_data('health_summary')<br/>仅存计数/时间/截断摘要，无 Token"]

  UI_CFG --> API
  UI_PG --> API
  API --> PURE
  API --> EXT
  EXT --> CD2
  EXT --> FS
  API -->|persist=true| ST
```

**2. 保存预检状态机**

```mermaid
stateDiagram-v2
  [*] --> Idle
  Idle --> Preflighting: 点保存（preflighting=true，冻结 snapshot）
  Preflighting --> Saving: 0 严重（仅注意/未核实则保存后直接成功提示并附注）
  Preflighting --> DialogOpen: ≥1 严重
  Preflighting --> Idle: 请求失败（显示错误提示，不保存）
  DialogOpen --> Saving: 应用选中建议并保存（patch 后新 payload，不进二次预检）
  DialogOpen --> SavingRaw: 仍然保存（提交原 snapshot，忽略弹窗勾选）
  DialogOpen --> ReturnModify: 返回修改 / Esc / 关闭（展开问题所在分组与字段，丢弃未应用勾选）
  Saving --> PersistSummary: POST /config 成功（更新表单与 _snapshot）
  SavingRaw --> PersistSummary: POST /config 成功
  PersistSummary --> Idle: 再跑一次 persist=true 自检刷新看板摘要并显示 toast
  ReturnModify --> Idle
  Saving --> Idle: POST /config 失败（toast 展示 res.message 或异常）
```

**3. 事件流水的有界生命周期**

```mermaid
flowchart LR
  Q["入队 / 观察 / 疑似 / 失败"] --> EV["events 表<br/>（补写 fail 原因 detail）"]
  D["retire / 落 done"] -->|不再 DELETE 历史<br/>改为写 done 事件| EV
  CL["清理成功"] -->|写 cleaned 事件| EV
  IG["忽略添加"] -->|写 ignore 事件| EV
  TRIM["插件加载时 + 每 24h 节流 prune_events<br/>每 key ≤20 条 且 at ≥ now-30d"] --> EV
  EV -->|按 id DESC 键集分页| PAGE["GET /events<br/>Page.vue 最近动态"]
```

### 全部配置字段落位表（对应 R1–R4、R6、R11 的唯一可达要求）

| 字段 | 落位 | 折叠与提示规则 |
|---|---|---|
| `enabled` | 配置页首屏第一张卡片 | 首屏常驻；一句说明「总开关：同时关闭 Webhook 入库与源端扫描的实际运行」 |
| `strm_generator` | 配置页首屏「.strm 生成方式」卡 | 首屏常驻，不受 `strm_check_enabled` 折叠隐藏（当 `strm_check_enabled=false` 时下方附灰字「交叉验证总开关当前在详细设置中关闭」）；选 `p115` 时下方一句灰字提示「补生成需在对应映射的「更多映射设置」中填网盘目录」，保留选项文字 `P115StrmHelper（支持一键补生成）` 与 `外部工具（如 LitePan）` 以及成功提示 `已选外部工具生成` / `已选 P115StrmHelper`（满足 `test_strm_generator_choice.py`） |
| `sync_pairs[].name`、`src`、`dest` | 每张映射卡默认可见 | 每字段 `.stacked-label` + `placeholder`；`src`/`dest` 无长 hint |
| `pair` 场景下拉（非存储字段，`:model-value` 计算） | 每张映射卡默认可见 | 三预设 + 禁用的「自定义」项；下方常驻一句当前生效组合小字 |
| `sync_pairs[].strm_dir` | 该映射卡「更多映射设置」折叠区 | 选 `staging` 自动展开并标必填；选 `sidecar` 显示黄色建议提示 |
| `sync_pairs[].pan_dir`、`all_ext`、`cleanup_source`、`copy_sidecars` 及现有内联警告 | 该映射卡「更多映射设置」折叠区（`v-show`） | 保留现有 `pair.cleanup_source`、`pair.copy_sidecars`、`pair.all_ext` 的 `v-model` 绑定和内联 `v-if` 警告文案原样（`test_cleanup_config_ui.py`、`test_sidecar_copy_config_ui.py` 校验字符串不变），只把容器放进 `v-show` 折叠区（不再依赖 `showAdvanced`，满足 sidecar 测试「不含 `showAdvanced`」的要求）；`sidecar_copy_extensions` 全局输入框移入第 6 组（`test_sidecar_copy_config_ui.py` 要求位于 `sync_pairs` 循环之前的断言在实现时同步更新为位于第 6 组） |
| 详细设置组 1「入库通道与调度」（组键 `ingest`） | `source_scan_enabled`、`listen_transfer`、`source_scan_cron`、`notify`、`delay_hours`、`cron` | 默认 `v-show=false`；组顶附 Webhook 接入 `CollapsibleNote`（原内容完整保留）；`listen_transfer` 标签改为「Webhook 推送入库（原启用入库监听）」、`source_scan_enabled` 保留「源端扫描入库（主通道）」，两者说明写明需总开关开启；`cron` 在源码注释/文本保持 `定时检查 Cron 规则` |
| 详细设置组 2「限流与风控」（组键 `rate`） | `rate_limit_enabled`、`upload_batch_size`、`upload_max_per_window`、`upload_window_secs`、`backoff_secs`、`rate_limit_keywords`、`force_cooldown_days` | 默认 `v-show=false`；保留现有速率换算 chip 与 `rateConfigWarnings` 提示以及「为什么需要限流？」`CollapsibleNote`（说明收进组内折叠） |
| 详细设置组 3「失败重试与超时」（组键 `retry`） | `auto_retry_enabled`、`auto_retry_limit`、`rsync_timeout`、`task_timeout` | 默认 `v-show=false`；`auto_retry_limit` 在 `auto_retry_enabled` 时显示 |
| 详细设置组 4「文件过滤与排除」（组键 `filter`） | `media_extensions`、`exclude_patterns` | 默认 `v-show=false`；保留 `exclude_patterns` 只作用于源端的说明 |
| 详细设置组 5「strm 交叉验证与催办」（组键 `strm`） | `strm_check_enabled`、`strm_grace_minutes`、`cd2_query_enabled`、常驻可见的 `cd2_api_url` 与 `cd2_api_token`（不再被 `v-if="config.cd2_query_enabled"` 包掉，改放在开关下方独立行并用小字注明「供队列核对与健康自检挂载核对共用」）、`strm_suspect_remind_hours`、`strm_suspect_remind_start_hour`、`strm_suspect_remind_end_hour` | 默认 `v-show=false`；移除标题上的「不依赖任何插件」绿 chip；原 8 段/长原理 `CollapsibleNote` 保留在组内按需展开（`v-if="config.strm_generator !== 'external'"` 的说明块在该组内仍保留 ≥2 处，满足既有测试计数）；把「独立『strm 疑似异常』标签页」改为「异常清单标签页」 |
| 详细设置组 6「刮削伴生文件复制」（组键 `sidecar`） | `sidecar_copy_extensions` 及原全局说明 | 默认 `v-show=false`；保留扩展名默认值与提示说明 |

### 参数一句话说明与建议范围对照表（对应 R12、R16）

说明要求：输入行/字段下 `.text-caption` 只显示 45 字以内短句（`hint` 不全部改 `persistent-hint` 也可，但若保留 `persistent-hint` 字数必须 ≤45），完整原理解释进组内 `CollapsibleNote`。宽区间只在 `enabled=true` 或对应子功能启用时有意义评估，避免用户开着但关掉了总开关时被追着报警（详见 R16 与单元 U2 规则条件）。

| 参数 | 一句话短说明（≤45 字，实现时照此基线微调不得超字数） | 宽建议范围（超出给「注意」，不误伤有意设置） |
|---|---|---|
| `delay_hours` | 入库后等多久上传：建议 4~24 小时等字幕刮削，0 表示不等 | `4`–`24`（0 另提示「不冷却」，自动建议值 `4`） |
| `strm_grace_minutes` | 传完等多久判缺 strm：建议 5~120 分钟，大文件调大 | `5`–`120`（自动建议值 `30`） |
| `auto_retry_limit` | 开启自动重试后最多重试几次：建议 1~5 次 | `1`–`5` 且仅 `auto_retry_enabled=true`（自动建议值 `3`） |
| `upload_batch_size` | 单次提交文件数上限：建议 50~200，超出下轮再传 | `1`–`200` 且仅 `rate_limit_enabled=true`（仅当同时 `upload_batch_size > upload_max_per_window > 0` 时给自动建议值 `max(1, min(200, upload_max_per_window))`；不在 `[1,200]` 但 ≤ 窗口上限时只提示、`fix=None`） |
| `upload_max_per_window` | 一个窗口最多传几个文件：建议 200~500 防风控 | `100`–`1000`（只提示，不自动改） |
| `upload_window_secs` | 限流计时窗口秒数：建议 1800（30 分钟），不低于 300 | `300`–`7200`（只提示，不自动改） |
| `backoff_secs` | 命中风控后暂停秒数：建议 3600（1 小时） | `1800`–`14400`（只提示，不自动改） |
| `rsync_timeout` | rsync 无输出超时秒数：建议 600 | `120`–`3600`（只提示，不自动改） |
| `task_timeout` | 单次任务最长秒数：建议 3600 防进程僵死 | `1800`–`14400`（只提示，不自动改） |
| `force_cooldown_days` | 全量校验最小间隔天数：建议 7 天，勿频繁跑 | `1`–`30`（只提示，不自动改） |
| `strm_suspect_remind_hours` | 疑似异常催办间隔小时：0 为关闭催办 | 不判偏离（0 合法） |

### 既有测试契约盘点与改写边界

实现时**不允许**为了让测试绿而偷偷删掉断言，必须按新契约改写对应的测试用例并保留原有回归目的：

- **需按新契约改写的既有断言**：
  - `tests/v3/rsync115sync/test_config_layout_no_overflow.py`：
    - `test_advanced_zone_is_collapsed_by_default`（约 `:642-734`）原断言 `showAdvanced` localStorage 与 3 个 strm 项在首屏 —— 改为断言「首屏只含 R4 控件，6 个详细设置分组容器均用 `v-show` 且对应分组布尔初值为 `false`（不含 `showAdvanced`），strm 开关/宽限期/CD2 开关位于组 5 内」；原有移动端无横向溢出、`<v-expansion-panels>` 禁用、无 `label=`、`.stacked-label` 紧邻 `<v-text`、第一个 `@media` 在所有基础 `.setting-row` 规则之后等布局护栏**全部保留不变**。
    - `test_pair_fields_fully_expanded_and_layout`（约 `:735-771`）原禁止 `pair` 折叠 —— 改写为「`strm_dir`、`pan_dir`、`all_ext`、`cleanup_source`、`copy_sidecars` 均存在且位于按 `pair.__uid` 控制的 `v-show` 更多设置容器内，`strm_dir` 与 `pan_dir` 相邻且 `all_ext` 在其后，`presetOf`/`applyPreset` 不写持久化键」。
  - `tests/v3/rsync115sync/test_sidecar_copy_config_ui.py`（约 `:45-76`）原要求 `sidecar_copy_extensions` 在 `sync_pairs` 循环之前且无 `showAdvanced` —— 改为断言 `sidecar_copy_extensions` 位于组 6（`sidecar`）容器内、不在 `pair` 循环内且不绑定 `showAdvanced`；`:74-76` 的 `copy_sidecars` label 与 warning 文案原样保留不删。
  - `tests/v3/rsync115sync/test_cleanup_config_ui.py`（约 `:39-49`）检查 `cleanup_source` 开关与无 `strm_dir` 警告顺序及无 `showAdvanced` —— 两者保留在 `.pair-card` 第一个 `</v-row>` 内且在 `v-show`（非 `showAdvanced`）容器内即可原样通过，若因 DOM 节点切分失败只更新切片锚点、不放宽文案断言。
- **必须原样保住的守护断言（不修改）**：
  - `test_helper_dependency_boundary.py`：`get_api` 源码含恰好 1 个 `"P115StrmHelper"`；`_strm_check`/`_strm_arm_watch`/`_strm_scan`/`_retransfer_keys` 与 helper 零耦合；`_api_health_check` 等新方法若源码不含 helper 字符串则不会撞 `allowed`。
  - `test_endpoint_signatures.py` / `test_backfill_filter.py`：端点方法签名参数类型只用 `Dict[str, Any]` / `Optional[Dict[str, Any]]` / `int` / `Optional[int]`。
  - `test_webhook_ingest.py`（约 `:1043-1072`）：保留 `webhookVisible`、`v-if="webhookVisible"` 字符串以及模板中 `webhookStat.received`、`webhookStat.ingested`、`webhookStat.claimed` 的显示（可在异常汇总区或展开的 Webhook 详情行保留 `v-if="webhookVisible"` 小块）；同时在 `webhookVisible` 计算里把 `rejected`、`unrecognized` 或 `route_failed` 纳入条件（不删旧条件即可满足 AE7）。
  - `test_dashboard_stat_row_border.py`：若保留 `strm-stat-row` class 与对应 CSS 则原样通过；若流转条替换原统计行导致无 `strm-stat-row`，把该测试同步指向新流转条的边框 class 并保留「无默认边框叠线」校验目的。
  - `test_dashboard_pagination.py`、`test_dashboard_template_refs.py`：所有 `v-for="..." in \w+Paged.slice"` 的循环保持元组解构格式（`<50` 限制），所有模板调用函数在 `<script>` 中有定义。
  - `test_strm_generator_choice.py`：保留 `v-tabs`、`v-window-item :value="idx"`、`pairTabLabel`、`show-arrows="always"`、移动箭头 CSS 隐藏以及 P115/external 两个选项文字和两条 `已选...` 提示文本。

---

## Implementation Units

各单元按依赖顺序执行；每单元落地后跑一次该单元测试 + 基线失败集合比对（规则见 Verification Contract）。所有 `U` 单元共同构成一次功能发布（交付一个工作流，不拆多个 PR），但允许分多次 alpha 提交。

### U1. 纯规则自检模块 health.py 与参数建议规则

- **Goal**：新建一个不依赖 MoviePilot 后端的 `health.py` 模块，提供预设判定、参数合理性规则、Cron 格式检查注入、路径段对齐与 `strm_dir` 冲突纯计算，供后端适配层和前端镜像校验共用同一套规则语义。
- **Requirements**：R7, R8, R12, R14, R15（纯判定部分）, R16, R17；AE1, AE3, AE5, AE6。
- **Dependencies**：无（最先执行，后续 U2/U5 依赖它）。
- **Files**：
  - 创建 `plugins.v3/rsync115sync/health.py`
  - 创建 `tests/v3/rsync115sync/test_health_rules.py`（纯 pytest 测试，用 `importlib` 按包方式加载不触发 `app` 导入，可直接 `--noconftest` 运行；捕捉纯规则错判，不能替代 U2 的真实适配层联调测试）
- **Approach**（方向性接口设计，非最终字面代码）：
  1. 预设纯函数：`preset_of(pair)` 输入 dict 返回 `'keep' | 'sidecar' | 'staging' | 'custom'`；`preset_changes(preset_key)` 返回对应的 `{cleanup_source: bool, copy_sidecars: bool}`。`keep={false,false}`，`sidecar={false,true}`，`staging={true,false}`。
  2. 分级常量：`LEVEL_OK = "ok"`、`LEVEL_INFO = "notice"`（对应文案「注意」）、`LEVEL_SEVERE = "severe"`、`LEVEL_UNVERIFIED = "unverified"`；汇总状态规则：`severe>0 → severe`，否则 `unverified>0 → unverified`，否则 `notice>0 → notice`，否则 `ok`。
  3. 参数规则函数 `evaluate_params(config, pairs, defaults)`：返回 item 列表，每项结构为 `{id, group, level, title, detail, current_value, suggested_value, pair_index: Optional[int], fix}`，其中 `pair_index` 为映射级规则在输入 `pairs` 中的下标（所有映射级规则无论 `fix` 是否为空都必须填，非映射级为 `None`），`fix` 为 `None`（不可自动改）或 `{scope: 'global', key: str, value: Any}`（四项可自动改参数全为全局数值项，不设 `pair` scope；`fix` 目标值在规则判断时已算好，前端不二次猜测）。规则严格按「R16 + 参数对照表」写，注意全部前置条件：
     - `cleanup_source` 开但 `strm_dir` 为空 → `severe`，`fix=None`（文案指出「清理不会生效」，指引去对应映射「更多映射设置」补 `strm_dir`）。
     - `cleanup_source` 与 `copy_sidecars` 同开 → `notice`，`fix=None`（文案列出两个手动选项「要腾空间就关刮削复制、要保留元数据就关清理」，不代改）。
     - `copy_sidecars` 开而 `strm_dir` 空 → `notice` 文案指引；`copy_sidecars` 开而 `strm_dir` 空或 `source_scan_enabled` 关（且插件 `enabled=true`）→ `notice`，一律 `fix=None`（手动指引，绝不自动改任何开关，也绝不自动开启 `source_scan_enabled`）。
     - `strm_check_enabled=true` 且没有任何非空 `strm_dir` → `notice`，`fix` 可把 `strm_check_enabled` 改 `false`？不——开关不自动改，`fix=None`。
     - `delay_hours` 不在 `[4, 24]` → `notice` + `fix` 值 `4`；`strm_grace_minutes` 不在 `[5, 120]` → `notice` + `fix` 值 `30`；`auto_retry_enabled=true` 且 `auto_retry_limit` 不在 `[1,5]` → `notice` + `fix` 值 `3`（所有数值 `fix` 目标值统一写死为表中推荐默认值，默认不勾选，用户明确勾选才生效）。
     - `rate_limit_enabled=true` 且 `upload_batch_size > upload_max_per_window > 0` → `notice` + `fix` 值 `max(1, min(200, upload_max_per_window))`（按窗口与推荐上限双收敛，应用后必落在建议区间内）；`upload_batch_size` 不在 `[1,200]` 但 ≤ 窗口上限时仅 `notice`、`fix=None`（落实 R16「其余限流参数只提示不自动改」）；`upload_max_per_window` 超限另算独立条目不冲突。
     - `auto_retry_enabled=true` 且 `auto_retry_limit` 不在 `[1,5]` → `notice` + `fix` 值 `3`。
     - 其余参数表只提示项给 `fix=None`。
  4. Cron 纯校验包装：`is_valid_cron(expr, cron_factory)`：先拒绝空/非字符串或段数不等于 5（`str(expr).split()` 长度 != 5），再调注入的 `cron_factory(expr)`（真实运行时传 `CronTrigger.from_crontab`），捕获一切异常返回 False；分别检查 `cron` 与 `source_scan_cron`：`cron` 非法一律 `severe`；`source_scan_cron` 始终做校验，非法时按 `source_scan_enabled` 分级——开启时 `severe`、关闭时 `notice`（结果可见但不触发保存预检弹窗）。两项都 `fix=None`（表达式不能瞎猜，手动改）。
  5. `src` / `strm_dir` 路径冲突纯字符串计算：`norm_segs(path)` 用 `posixpath.normpath` 处理正反斜杠统一为 `/`；`is_same_or_child(a, b)` 按 `a == b` 或 `a.startswith(b.rstrip('/') + '/')` 判断。`strm_dir` 冲突条件按 R15：与**任一映射（含本映射）的 `src` 或 `dest`** 重叠（同一路径或互为父子目录）→ `severe`，`fix=None`；与其它映射 `strm_dir` 相同/重叠**且两者都开了 `copy_sidecars`** → `severe`（与 `_sidecar_copy_skip_reason` 一致，共用但不都复制属合法）。其中「与任一 `dest` 重叠」是健康自检比 `_sidecar_copy_skip_reason` 多出的防呆项（清理/复制可能触及挂载目标目录）。`src`/`dest` 两两重叠检查：`src` 与其它映射 `src` 重叠给 `notice`（现有映射按顺序处理，首个匹配优先，但会干扰清理，提示用户确认）。
  6. 导出一张纯数据 `PARAM_HINTS` 映射（字段名 → ≤45 字短提示文案字符串），供前端与后端测试断言「所有 `config.*` 输入框提示 ≤45 字且来自同一文案」。
- **Patterns to follow**：`plugins.v3/rsync115sync/cleanup.py`（纯逻辑无 `app` 依赖，规则函数注入外部条件）；`tests/v3/rsync115sync/test_tree_walk.py`（`--noconftest` 可跑的纯模块测试写法）。
- **Test scenarios**：
  1. `preset_of` 对四个布尔组合分别返回 `keep`/`sidecar`/`staging`/`custom`，`preset_changes` 只返回两个开关键。
  2. Covers AE1. `cleanup_source=true` 且 `copy_sidecars=true` 的映射在任何预设映射计算下都返回 `custom`。
  3. 三个预设的 `preset_changes` 与 R7 表格完全一致（`keep` false/false，`sidecar` false/true，`staging` true/false）。
  4. 开启 `cleanup_source` 但 `strm_dir` 为 `""` 或纯空格 → 产生 `level == 'severe'` 且 `fix is None` 的条目。
  5. 同时开 `cleanup_source` 与 `copy_sidecars` → `level == 'notice'` 且 `fix is None`（不自动改开关）。
  6. `copy_sidecars=true`、`source_scan_enabled=false`、`enabled=true` → 产生 `notice` 条目且 `fix is None`（绝不自动改任何开关）；当 `enabled=false` 时该条降为不重复报警或注明总开关未开。
  7. `rate_limit_enabled=false` 时 `upload_batch_size=500`、`upload_max_per_window=100` → 不报批次超窗口问题；改为 `rate_limit_enabled=true` 时报 `notice` 且 `fix` 将 `upload_batch_size` 设为 `100`（非 0）；`upload_batch_size=300`、`upload_max_per_window=1000`、`rate_limit_enabled=true` → `notice` 且 `fix is None`（不自动改）。
  8. `delay_hours=24` → 不报区间偏离；`delay_hours=0` → 报 `notice` 且 `fix` 将 `delay_hours` 改为 `4`；`delay_hours=12` 不报；`strm_grace_minutes=45`（对应页面大文件建议 30~60）→ 不报偏离。
  9. 两个 Cron 表达式测试：合法 5 段表达式通过；`cron` 非法在 `cron_factory` 抛异常时判 `severe`；`source_scan_cron` 非法且 `source_scan_enabled=true` 时判 `severe`，`source_scan_enabled=false` 时判 `notice`（不报 `severe`）。
  10. `strm_dir` 冲突：两个映射共用同一 `strm_dir` 但只有一个开 `copy_sidecars` → **不报冲突**；两个都开 `copy_sidecars` → 报 `severe`；`strm_dir` 与任一 `src` 父子重叠 → 报 `severe`；`strm_dir` 与另一映射 `dest` 重叠 → 报 `severe`。
  11. 汇总状态函数测试：`unverified=1, severe=0, notice=0` 汇总为 `unverified`（不是 `ok`），`notice=1, unverified=1, severe=0` 汇总为 `unverified`。
  12. `PARAM_HINTS` 所有条目去除 HTML/空白后字符数 ≤45 且无 Markdown `**` 或反引号。
- **Verification**：本机直接跑 `test_health_rules.py --noconftest` 全绿；模块 AST 顶层 import 不含 `app.*`、`fastapi`、`apscheduler`。

### U2. CD2 只读版本探测、事件表读取/保留策略与后端自检适配接口

- **Goal**：在后端补齐自检所需的 CD2 直接探测、文件系统限时探测与三个 API 端点，以及事件表的补写、保留与分页读取；保证自检绝不污染运行期 CD2 退避/缓存、绝不把 Token 外泄或落盘，并把自检摘要通过 `save_data` 持久化。
- **Requirements**：R14, R15, R18（后端兼容）, R19, R22（后端读写与保留）, R23（`/status` 已有字段复用）。
- **Dependencies**：U1。
- **Files**：
  - 修改 `plugins.v3/rsync115sync/cd2.py`（新增 `fetch_product_version` 与挂载路径匹配辅助）
  - 修改 `plugins.v3/rsync115sync/store.py`（`recent_events`、`prune_events`、保留索引、改 `trim_events` 内部行为、`retire` 写 `done` 不删历史、`_note` 给 `fail` 带 `detail`、注释更新）
  - 修改 `plugins.v3/rsync115sync/strm_ops.py`（清理成功写 `cleaned` 事件）
  - 修改 `plugins.v3/rsync115sync/__init__.py`（`get_api` 注册三个新端点 + 适配方法 + `init_plugin` 调保留策略的日志更新 + 忽略添加写 `ignore` 事件 + 修 `:2444-2447` 过期注释与 `:2860` 过期注释）
  - 修改 `tests/v3/rsync115sync/test_ledger_store.py`（改写 `test_trim_events_drops_events_of_departed_files` 等与新保留契约冲突的 3 条用例，保留每 key 上限与返回值类型的校验）
  - 修改 `tests/v3/rsync115sync/test_ledger_mapping.py`（改写 `retire` 删事件的断言为 `retire` 保留历史并新增 `done` 事件）
  - 创建 `tests/v3/rsync115sync/test_health_api_and_events.py`（用 `object.__new__(Rsync115Sync)` 或 AST/桩宿主夹具加载适配方法，测试 Token 三态、不污染 `_cd2_*`、序列化预算、键集分页）
- **Approach**：
  1. `cd2.py`：新增 `fetch_product_version(base_url, token, timeout=HTTP_TIMEOUT) -> str`：调 `call_grpc_web(base_url, "clouddrive.CloudDriveFileSrv/GetRuntimeInfo", b"", token, timeout)`，`status`（grpc-status，int）非 0 时抛 `CloudDrive2Error`；遍历 `_iter_fields(body)` 找字段号 2、wire type 2 的 `bytes` 解 UTF-8 字符串并 `.strip()` 返回（为空返回 `"unknown"`）。**实施本单元时先对运行中的 CD2 发一次只读 `GetRuntimeInfo` 核实 `productVersion` 字段号（当前 2 来自 CD2 1.2.5 文档/前期探测，仓库内无实测记录）；实测字段号不同以实测为准并更新注释，解析不到时返回 `"unknown"` 不猜。**新增纯函数 `match_mount_for_dest(dest, mount_map) -> dict`：先全路径相等/子路径匹配，再做「挂载点路径后缀段 vs dest 前缀段」最长对齐（要求对齐段数 ≥2；收集所有达到最大对齐段数的候选挂载点，若候选 >1 且映射到的云端路径不同则返回 `{"matched": False, "ambiguous": True}`），返回 `{matched, ambiguous, mount_point, cloud_root}`。单测把该函数也纳入 `--noconftest`（`cd2.py` 顶层不 import `app.*`，可直接加载）。
  2. 自检 CD2 探测在 `__init__.py` 的适配方法里直接调 `_cd2` 模块的 `fetch_mount_map(url, token, timeout=4.0)` 与 `fetch_product_version(url, token, timeout=4.0)`；把响应包进 `try/except Exception`（`CloudDrive2Error`、超时、其它异常都映射为「连接失败原因类型摘要」：先 `str(exc).replace(token, '***')`（token 非空时）脱敏、再截断 120 字，绝不拼 Token）；**绝不**调 `self._cd2_uploads`、`_cd2_mount_map`、`_cd2_note_failure`。若 Token 解析后为空：CD2 连通与挂载归属两项都返回 `unverified`（即使 `cd2_api_url` 非空），提示「未配置 Token（或已清空）：无法核对 CD2 连通与挂载归属」。
  3. Token 三态：前端传 `config` 子字典（由 `_payloadForBackend()` 生成）到 `POST /health_check` 的 `body["config"]`；后端：若 `config` 缺省或不是 dict（例如看板只想对已生效配置跑自检）则使用 `self._api_get_config()["data"]` 补齐并用已存 `self._cd2_api_token`（注意 `_api_get_config` 不含明文 token，在适配层单独从 `self._cd2_api_token` 取，绝不能把取出的 token 塞进对外返回的 dict）；若 `config` 传入则按「键 `'cd2_api_token'` 在 config 内 → `str(config['cd2_api_token']).strip()`；不在 → 用 `getattr(self, '_cd2_api_token', '')`」解析。`url` 取 `str(config.get('cd2_api_url') or self._cd2_api_url or '').strip()`。
  4. 文件系统探测：在 `health.py` 之外由 `__init__.py` 注入一个 `fs_probe(paths) -> {path: 'ok'|'missing'|'unreadable'|'timeout'}`，向插件实例级持久化的固定 2 槽 daemon 线程池提交只做 `os.path.isdir` 与 `os.access(path, os.R_OK)` 的任务（线程池懒创建一次、复用；被 FUSE 卡死的线程最多占满这 2 个槽，不随调用次数增长），用 `concurrent.futures.wait(futures, timeout=10.0)` 限时收结果，未在 10 秒内完成的直接标 `'timeout'`（返回结果给 `unverified`），绝不在主请求线程内 `future.result()` 无超时阻塞，也不调 `os.listdir(dest)`。`_api_health_check` 入口加后端非阻塞单飞锁（实例级 `threading.Lock().acquire(blocking=False)`，抢不到立即返回 `{success: False, message: '已有健康自检正在执行，请稍后再试'}`）。
  5. 三个 API 端点注册进 `get_api()`（`auth` 统一 `"bear"`）：
     - `POST /health_check` → `_api_health_check(self, body: Optional[Dict[str, Any]] = None)`。`body` 支持 `{config: {...}, persist: bool}`（默认 `persist=False`）；手动自检 UI 传 `persist: true`，保存前预检传 `persist: false`。返回 `{success: True, summary: summary_dict, items: items_list}`。`summary_dict` 只含 `checked_at`（epoch float）、`overall`（ok/notice/unverified/severe）、`counts`（各级数量）、`highlights`（最多 5 条简短标题字符串，总长截断 < 600 字），不含完整路径列表中的敏感 Token（路径本身可留前 2 条用于展示）。`persist=True` 时 `self.save_data("health_summary", summary_dict)`（纯 dict/list/str/int/float，通过 JSON 序列化检查）。
     - `GET /health_summary` → `_api_health_summary(self)`：返回 `{success: True, summary: self.get_data("health_summary") or None}`。
     - `GET /events` → `_api_recent_events(self, limit: int = 20, before_id: Optional[int] = None)`：`limit` 夹到 `1..50`；若台账不可用返回 `{success: True, items: [], degraded: True}`；否则调 `self._ledger.recent_events(limit=limit, before_id=before_id)` 并格式化（或原样返回 `{id, key, at, action, detail}`，由前端做标签映射），返回 `{success: True, items: [...], degraded: False}`。
     - `get_api()` 代码及其注释中绝不新写 `"P115StrmHelper"` 字符串（注释里也不写，保证 `get_api` 源码计数严格保持 1）。
  6. `store.py` 事件改造（配合用户确认的 KTD8）：
     - 建表/初始化 SQL 里加 `CREATE INDEX IF NOT EXISTS idx_events_at ON events(at);`。
     - 新增 `recent_events(self, limit: int = 20, before_id: Optional[int] = None) -> List[Dict[str, Any]]`：用 `self._query("SELECT id, key, at, action, detail FROM events WHERE (? IS NULL OR id < ?) ORDER BY id DESC LIMIT ?", (before_id, before_id, int(limit)))`（若 SQLite 对 `? IS NULL` 优化不佳，直接拼两条不带参数的 SQL 分支：`before_id is None` 走纯 `ORDER BY id DESC LIMIT ?`），返回 `[dict(r) for r in rows]`。
     - `prune_events(self, max_age_secs: float = 30*86400, keep_per_key: int = 20) -> int`：执行两条 `_write_count`（① 删除 `at < time.time() - max_age_secs` 的行；② 删除 `id NOT IN (SELECT id FROM (SELECT id, ROW_NUMBER() OVER (PARTITION BY key ORDER BY id DESC) rn FROM events) WHERE rn <= ?)` 的行），返回删除总行数（int，不是 bool）；`trim_events(keep_per_key=20)` 改为内部直接调用 `self.prune_events(30*86400, keep_per_key)`（保留方法名兼容旧调用点，更新 `__init__.py:2860-2867` 日志文案为「已按 30 天窗口与每文件 20 条上限裁剪 N 条事件」）。
     - `LedgerMapping.retire()`：去掉 `DELETE FROM events WHERE key = ?` 语句，改为在 `self._ledger.upsert(key, STATUS_DONE, **fields)` 后调用 `self._ledger.log_event(key, "done")`；更新 docstring 说明「完成不再抹掉历史，由 30 天 + 每 key 20 条窗口收敛」。
     - `LedgerMapping._note()`：**这是行为扩展——现实现调用 `self._ledger.log_event(key, action)` 不传 detail，改为传第三参 detail**：在 `self._events` 映射的 `action` 非空时，若 `action == "fail"` 且 `value` 是 dict，提取 `str(value.get("reason") or value.get("fail_reason") or "")[:200]` 作为 detail 传给 `log_event(key, action, detail)`，其余动作 detail 保持默认空串；同步更新受影响的既有测试断言。`retire_key` 未命中缓存（`__init__.py` 里直接 `ledger.upsert(k, STATUS_DONE, ...)` 兜底的两个分支 `strm_ops.py:419,545`）在 upsert 成功后补 `self._ledger.log_event(k, "done")`（用 `getattr(self, "_ledger", None)` 判空并 try 包一层）。注意避免与 `retire` 重复写同一次 `done`（核实 `strm_ops.py:386,538` 走 `retire_key`、`:419,545` 只在 `retire_key` 返回 False 时走 fallback upsert —— 读代码确认互斥后再加，测试断言一次完成只产生一条 `done`）。
     - 忽略事件：在 `__init__.py` 的 `_add_ignore_rule` 成功添加规则后写一次 `log_event("规则:" + 简短规则前60字, "ignore", detail=简短规则)`（用 `规则:` 前缀区分非文件 key，前端照常显示）。**只在这一处写**：`_api_add_ignore` 与 `_api_strm_ignore` 都走 `_add_ignore_rule`，在两个端点各写一次会导致同一次忽略产生两条 `ignore` 事件。清理事件：在 `strm_ops.py` 的 `_cleanup_verified_sources_locked` 中每个视频源文件删除成功的循环点写 `log_event(key, "cleaned", detail=pair_name)`（`key` 必须取该视频对应的台账/相对 key 格式以便识别，若循环内只有本地路径则直接以 `rel` 拼接映射名或路径前 200 字作 key）。
  7. `__init__.py` 中 `init_plugin` 的状态恢复字段初始化加上 `self._health_summary_cache` 非必需（直接读 `get_data("health_summary")`）；所有 `get_data` 调用包 `try/except` 保证 `__new__` 裸实例测试不炸。
- **Patterns to follow**：`plugins.v3/rsync115sync/cd2.py:755`（`fetch_upload_queue` 调 `call_grpc_web` 与解析 `_iter_fields`）；`plugins.v3/rsync115sync/store.py:564`（`_query` 返回 `dict(r)` 列表）；`tests/v3/rsync115sync/test_ledger_store.py`（`tmp_path` 建临时 SQLite 直接测 `Store`）。
- **Test scenarios**：
  1. `cd2.fetch_product_version` 用假的 `call_grpc_web`（monkeypatch）返回包含字段 2 字符串 `'1.2.5 Build ...'` 的编码 bytes 与 grpc-status `0` → 正确解出字符串；grpc-status `16` 或抛 `CloudDrive2Error` → 抛 `CloudDrive2Error`。
  2. `match_mount_for_dest`：`mount_map={'/volume2/CloudNAS/115': '/115open'}`，`dest='/CloudNAS/115/TV'` → `matched=True` 且云端路径 `' /115open/TV'`（去空格为 `/115open/TV`）；`dest='/volume2/CloudNAS/115'` 完全等于挂载点 → `matched=True`；`mount_map={}` → `matched=False, ambiguous=False`；两个挂载点仅单段尾相同（如 `/vol1/data` 与 `/vol2/data`）而 `dest` 以 `data/x` 开头 → 多候选时不得硬认。
  3. Covers AE5. Token 未配置（`cd2_api_token` 键缺失且实例 `_cd2_api_token` 为空）时调 `_api_health_check` → CD2 两项为 `unverified`，`summary.overall != 'ok'`，且不发起任何网络调用（monkeypatch 拦截计数为 0）。
  4. Token 三态：`body['config']` 不含 `'cd2_api_token'` 且地址与已存 `_cd2_api_url` 相同 → 自检使用实例已存 token；显式传 `cd2_api_token: '   '` → 视为空 token 报 `unverified` 而不沿用旧 token；传新 token → 探测函数收到新 token；返回值 JSON 字符串中不包含探测用到的 token 明文；地址换成新 URL 且未填 token → 两个 CD2 项 `unverified` 且出站探测计数为 0（已存 token 绝不发出）；非 `http(s)://` 地址 → 不发起请求直接 `unverified`；注入的异常消息含 token 时返回 `detail` 中 token 被替换为 `***`。
  5. 不污染线上 CD2 状态：实例预置 `_cd2_backoff_until = time.time()+200`、`_cd2_cache={'ts':123}`、`_cd2_last_error='old'` 且 `cd2_query_enabled=False`，让注入的 `fetch_mount_map` 抛错 → 自检 CD2 项标 `unverified`，且实例的 `_cd2_backoff_until`、`_cd2_cache`、`_cd2_last_error` 完全未被改写（仍允许因为填了 token 尝试一次只读探测，不受 `cd2_query_enabled=False` 影响）。
  6. FUSE 卡死隔离：注入一个 `fs_probe` 中永远 sleep 30 秒的路径（测试里用可控 event 或缩短预算参数注入 `_health_budget_secs=0.2`）→ 自检在 < 2 秒内返回，对应路径项为 `unverified`（timeout），不抛异常。
  7. `strm_dir` 与 `src` 冲突经 `_api_health_check` 返回 `severe`，`persist=True` 时写入 `get_data` 的内容只含摘要字段；`persist=False` 时不写入 `save_data`（monkeypatch 计数验证）。
  8. Covers AE6 的后端部分：自检返回的所有非空 `fix` 的 `key` 严格落在纯数值集合 `{delay_hours, upload_batch_size, strm_grace_minutes, auto_retry_limit}` 内（开关与路径项一律 `fix=None`）。
  9. `GET /events` 行为：台账不可用时返回 `items=[]` 与 `degraded=True`；正常时 `limit=100` 被夹到 50，`before_id` 传入第 20 条的 `id` 时返回紧接着的更早记录（无重复）。
  10. `Store` 集成（`tmp_path` 真实 SQLite，沿用 `test_ledger_store.py` 夹具）：`retire` 后 `events_of(key)` 保留原有入队/观察历史并多出最后一条 `done`；插入 25 条同 key 事件后 `prune_events` 只留最新 20 条；插入 `at` 在 31 天前的老事件被清除；离场 key（`delete` 后）的事件在 30 天内仍然能被 `recent_events` 查到。
  11. `fail` 事件带 `reason: "corrupt"` 时写入 `events.detail == "corrupt"`；通过 `_api_add_ignore` 或 `_api_strm_ignore` 添加一条规则后 `recent_events` 首条为 `action="ignore"` 且同一次忽略只产生一条 `ignore` 事件。
  12. 同步 `store.py` 与 `strm_ops.py` 补写点保证「一次非观察文件的同步完成只产生一条 `done` 事件，不产生重复 done」。
  13. 并发与线程池：两次并发 `_api_health_check` 第二次被后端非阻塞单飞锁拒绝；连续多次超时探测后 fs 探测线程池仍只有固定 2 个 daemon 线程（不随调用次数增长）。
  14. 节流裁剪：`last_event_prune` 在 24 小时内时周期维护点不调用 `prune_events`；超过 24 小时后调用一次并写回时间戳。
- **Verification**：后端纯单测文件（用临时 SQLite + 假 CD2）可在本机运行；AST 检查 `get_api` 源码中 `P115StrmHelper` 仅出现 1 次；`python3 -m compileall -q plugins.v3/rsync115sync` 通过。

### U3. 看板「补传存量媒体」POST 修复与 Webhook/CD2 异常可见性

- **Goal**：修复看板「补传存量媒体」按钮 GET 调 POST 端点必 405 的存量 bug，并把 `cd2_backoff_remaining` 和 Webhook 真实异常状态纳入看板异常显示逻辑（含计数为 0 的路由失败字段注入场景），为 U7 的异常汇总区打好数据与逻辑底座。
- **Requirements**：R23, R25；AE7, AE8。
- **Dependencies**：无（与 U1 独立，可并行或紧随其后）。
- **Files**：
  - 修改 `plugins.v3/rsync115sync/src/components/Page.vue`（`scanBackfill`、Webhook 可见性与异常计算属性、CD2 退避字段 computed）
  - 创建 `tests/v3/rsync115sync/test_backfill_scan_post_and_alerts.py`（静态源码断言 + 用正则提取/Node 函数级验证简单谓词）
- **Approach**：
  1. `Page.vue:1851` 改为 `await props.api.post('plugin/Rsync115Sync/backfill_scan', {})`（第二参数空对象 `{}` 必传，避免 Axios 把第二个参数当 config 的歧义）；`scanBackfill` 开头若 `statusData.value.is_running` 为 true，不静默 `return`，改为设 `actionMsg.value = '当前正在同步中，请稍后再试补传扫描'` 并返回；模板里「补传存量媒体」按钮加 `:disabled="statusData.is_running || backfillScanning"`（保留原 `@click="scanBackfill"`）。`/backfill_start` 调用保持 `props.api.post('plugin/Rsync115Sync/backfill_start', {})`（它是 POST，本来就正常）。`window.confirm` 内文字保持无 Markdown。
  2. Webhook 显示：`webhookVisible`（`Page.vue:1452` 附近）在原有计数判断基础上扩展为：`received > 0 || claimed > 0 || rejected > 0 || unrecognized > 0 || webhookStat.route_failed === true`；保留模板中 `v-if="webhookVisible"` 的元素，并在该块内同时显示 `rejected`、`unrecognized`（模板里继续保留 `webhookStat.received`、`webhookStat.ingested`、`webhookStat.claimed` 字段引用以满足 `test_webhook_ingest.py` 静态断言）。新增计算属性 `webhookIssueActive`：当 `statusData.value.enabled !== false`（注意 `/status` 目前**没有返回 `enabled`** —— 核实后若 `/status` 无 `enabled`，就在后端 `_api_get_status` 里用 `"enabled": bool(getattr(self, "_enabled", True))` 补一个字段，或前端用 `statusData.value.source_scan_enabled` 之外的通用字段判断；最稳妥是在 `/status` 里加 `"enabled"` 与 `"listen_transfer"` 两个 bool 字段并用 `getattr(self, ..., True/False)` 兜底）且 `statusData.value.listen_transfer !== false` 且（`rejected > 0` 或 `unrecognized > 0` 或 `route_failed === true`）时为真。
  3. CD2 退避展示：在异常/告警判断里把 `cd2_backoff_remaining > 0` 或 `cd2_last_error`（且 `cd2_query_enabled` 为真）纳入异常汇总数据源（U7 渲染成汇总条目，本单元先把 computed `cd2WarningItems` 写好并在现有 CD2 提示块中补出退避剩余分钟文案 `cd2_backoff_remaining`）。
- **Patterns to follow**：`Page.vue` 既有 `fetchStrm` 等 POST 调用写法（`props.api.post('plugin/Rsync115Sync/...', { ... })`）；`test_webhook_ingest.py:1043-1072` 的模板契约格式。
- **Test scenarios**：
  1. Covers AE8. `Page.vue` 源码包含 `props.api.post('plugin/Rsync115Sync/backfill_scan', {})` 且不再包含 `props.api.get('plugin/Rsync115Sync/backfill_scan')`。
  2. `scanBackfill` 函数体内仍调 `backfill_start` 为 `.post` 且 `window.confirm` 文本不含 `**` 或反引号。
  3. 补传按钮含 `:disabled` 绑定 `is_running` 或 `backfillScanning`；`scanBackfill` 在 `is_running` 时设置非空提示再返回。
  4. 后端 `/status` 新增的 `enabled`、`listen_transfer` 在 `object.__new__` 未显式赋值的实例上用 `getattr` 默认值返回布尔值（后端单测放进 `tests/v3/rsync115sync/test_items_unified.py` 或本单元新建测试用 AST/桩验证）。
  5. 覆盖 AE7 的可见性谓词：模拟 `webhookStat` 为 `{received:0, ingested:0, claimed:0, rejected:0, unrecognized:0, route_failed:true}`，判断可见性的表达式求值为真（可在 Node 或 Python 提取表达式断言，或直接静态断言 `webhookVisible` 条件包含 `route_failed` 与 `unrecognized`）。
  6. `webhookVisible` 在全部计数为 0 且 `route_failed` 为 false 时求值为假（不误弹空 Webhook 块），`test_webhook_ingest.py` 原测试通过。
  7. `Page.vue` 中出现 `cd2_backoff_remaining` 字段绑定且保留既有 `backoff_count`。
- **Verification**：`test_webhook_ingest.py`、`test_backfill_filter.py` 以及新建测试通过；本单元纯前端 JS，实现后执行一次 `cd plugins.v3/rsync115sync && pnpm build`（或在最后统一构建，但注意提交 alpha 前必须构建并跑 CSS 门禁）。

### U4. 看板最近动态读取与「最近动态」只读列表组件段

- **Goal**：在 `Page.vue` 中新增独立加载、只读展示「最近动态」的折叠区块，把时间、中文动作标签、文件标识与原因展示出来，长文件名手机端完整换行，支持「加载更多」而不与现有轮询互相覆盖。
- **Requirements**：R22, R24（只读无操作原则一致）；F4。
- **Dependencies**：U2（`/events` 接口与 `action` 字符串集合）。
- **Files**：
  - 修改 `plugins.v3/rsync115sync/src/components/Page.vue`
  - 修改 `tests/v3/rsync115sync/test_mobile_list_wrap.py`（给最近动态长 key 加 `wrap-anywhere` 断言）或新建 `tests/v3/rsync115sync/test_recent_events_ui.py`
- **Approach**：
  1. 放在异常汇总区与列表 Tab 之间（或列表卡片底部独立一张卡片，不与 4 个 Tab 合并），使用 `<v-card class="...">` + 标题行「最近动态」+ 副标题一句「记录入库、确认完成与异常离开轨迹（只读）」+「收起/展开」按钮。页面挂载 `onMounted` 时即调 `fetchRecentEvents()` 拉首 20 条并**默认展开显示这 20 条**（兑现 Outstanding Questions 定案「首屏展示条数定为 20 条」与 F4 直接看到轨迹的要求），用户可手动「收起/展开」；标题旁另提供「刷新动态」；**不设「查看全部 N 条」按钮**（`GET /events` 不返回总条数，避免显示伪造数字），底部在本次返回条数 == 20 时显示「加载更多」。
  2. 动作中文映射表（纯函数 `eventActionLabel(action, detail)`）：`enqueue` → `加入冷却队列`；`arm_watch` → `同步后进入 .strm 观察`；`suspect` → `疑似上传异常`；`fail` → `对账异常（缺失/残缺）`；`dequeue` → `离开队列（原状态：...）`（`detail` 是 `candidate`/`pending_verify`/`done` 等时映射为「冷却队列/观察期/已完成」中文，未知原样截断 30 字）；`done` → `已确认同步完成`；`cleaned` → `源文件已清理`；`ignore` → `已加入忽略`；未知 action → 原样展示（截断 40 字）。
  3. 时间格式化：`new Date(Number(item.at) * 1000)` 用本地 `HH:mm:ss` 或 `MM-DD HH:mm`（今天的记录显示时分秒，非今天的带月日）。
  4. 数据与分页状态：`recentEvents = ref([])`、`recentEventsLoading = ref(false)`、`recentEventsDegraded = ref(false)`；`fetchRecentEvents(beforeId)`：调 `props.api.get('plugin/Rsync115Sync/events', { params: beforeId ? { limit: 20, before_id: beforeId } : { limit: 20 } })`（注意：检查宿主 `props.api.get` 第二个参数是否传 axios config —— 研究确认 `props.api` 是标准 Axios 实例封装，`props.api.get(url, { params })` 是 Axios 标准签名；为稳妥也可直接拼 URL query `props.api.get('plugin/Rsync115Sync/events?limit=20' + (beforeId ? '&before_id=' + encodeURIComponent(beforeId) : ''))`，推荐拼 query 字符串，完全避开封装差异），追加时按 `id` 去重后 concat；「加载更多」按钮在返回条数 == 20 时显示，传 `recentEvents[recentEvents.length-1].id` 作 `before_id`。
  5. 绝不把 `fetchRecentEvents` 放进 5 秒运行态轮询的强制覆盖里（否则「加载更多」展开的内容会被重置）；仅在「刷新」按钮点击或用户手动点「刷新动态」时重置回前 20 条。空列表显示「暂无事件记录」，`degraded=true` 显示「台账暂不可用，事件记录无法读取（不影响文件同步）」。
  6. 模板文件标识用 `<span class="wrap-anywhere">{{ item.key }}</span>`，所有用户可见普通字符串（`title` 等）不用 Markdown。
- **Patterns to follow**：`Page.vue` 已有的 `fetchTabItems` 错误处理与 `fetching` 加载态模式；`test_mobile_list_wrap.py` 对 `wrap-anywhere` 的检查。
- **Test scenarios**：
  1. `Page.vue` 包含调用 `plugin/Rsync115Sync/events` 的 GET 请求函数且请求参数带 `limit` 和可选 `before_id`。
  2. 动作映射函数对 8 个已知 action 都返回非空中文标签（在 Python 中用正则提取映射对象字面量或 Node 执行简单纯函数验证，`node -e` 跑断言），对未知 action 回退安全字符串。
  3. `fetchRecentEvents` 追加模式按 `id` 去重（读源码结构断言或提取纯合并函数测重复 id 被跳过）。
  4. `Page.vue` 的 5 秒定时刷新函数（`setInterval` 回调或 `refreshAll`）不直接调用会重置 `recentEvents` 的 `fetchRecentEvents(false)`（防滚动跳回）。
  5. 最近动态 key 元素带 `wrap-anywhere` class，无 `label=` 输入框或操作按钮（只读列表）。
  6. `test_dashboard_template_refs.py` 通过（模板中调用的 `eventActionLabel`、`fetchRecentEvents` 等函数全部在 `<script setup>` 定义）。
- **Verification**：新增/更新的 `--noconftest` 静态与纯函数测试通过；`vite build` 成功且 `check_federation_css.py` 通过。

### U5. 配置页首屏重构、映射场景预设与六组详细设置

- **Goal**：把 `Config.vue` 从「首屏二十多个控件 + 散落高级开关」重组为「首屏 = 总开关 + 场景预设映射卡 + `.strm` 生成方式 + 健康自检摘要条，其余全部参数进入六组 `v-show` 折叠的详细设置」，实现 R1–R13 且不改变任何保存参数结构。
- **Requirements**：R1–R13；F1, F2；AE1, AE2。
- **Dependencies**：U1（可复用 `PARAM_HINTS` 文案基线）。
- **Files**：
  - 修改 `plugins.v3/rsync115sync/src/components/Config.vue`（模板主体重排、script 增 `openGroups`/`pairExpanded`/`presetOf`/`applyPreset`、清理废弃的 `showAdvanced` 逻辑、文案修正）
  - 修改 `tests/v3/rsync115sync/test_config_layout_no_overflow.py`（按「既有测试契约盘点」改写两条与新层级冲突的测试，保留其余移动端与样式门禁）
  - 修改 `tests/v3/rsync115sync/test_sidecar_copy_config_ui.py`（同步 `sidecar_copy_extensions` 移入组 6 后的位置断言）
  - 修改 `tests/v3/rsync115sync/test_strm_generator_choice.py`（若 `strm_generator` 容器外层条件因首屏常驻调整，更新 `v-if="config.strm_generator !== 'external'"` 所在切片范围，保留其文案与 helper 隐藏断言）
  - 创建 `tests/v3/rsync115sync/test_config_presets_and_groups.py`（静态模板结构断言 + 用 Node 直接运行抽出的 `presetOf`/`pairTabLabel` 逻辑片段）
- **Approach**：
  1. 按 Planning Contract「全部配置字段落位表」逐字段搬迁 DOM 节点（搬迁而非删改输入控件属性）：保留所有原有 `v-model`、`v-if="config.auto_retry_enabled"`、警告 `<div v-else-if=...>` 文案与 `sidecarPathOverlapReason(pair)` 等表达式。模板里的长段落从输入框 `hint` 中精简（`hint` ≤45 字 + `persistent-hint` 或改非 persistent），原长说明整体挪进各组的 `CollapsibleNote`（保留 `<b>` 在 HTML 模板里允许，但 `hint` 与 JS 字符串不要 Markdown）。
  2. 移除顶部 `#append` 的「高级设置」开关及 `ADV_KEY`/`showAdvanced` localStorage 读写（`onMounted` 里 `localStorage.removeItem(ADV_KEY)` 做一次清理），替换为常量 `groupDefs`（6 组 `{key, label, icon, open: false}`）与 `openGroups = ref({ ingest: false, rate: false, retry: false, filter: false, strm: false, sidecar: false })`；每组标题条是一个可点击行（带 chevron 图标与「6 组默认收起」说明），内容容器统一用 `v-show="openGroups.ingest"` 等，不使用 `v-if` 也不用 `<v-expansion-panels>`，保证样式测试对 `<v-text` 紧邻 `.stacked-label` 的检查仍成立。
  3. 映射卡片内新增「映射场景」选择器（放在 3 个基础字段之后或第一行，保证 `备注`、`src`、`dest` 都在首屏清晰可见）：`<v-select :model-value="presetOf(pair)" :items="sceneItems" @update:model-value="applyPreset(pair, $event)" ...>`，label 通过框外 `.stacked-label` 写「映射场景」（与既有 `text-field` 紧邻规则不冲突：场景用 `.stacked-label` 后紧跟 `<v-select>`，确认 `test_config_layout_no_overflow.py` 的 `.stacked-label` 紧邻 `<v-text` 规则是否只针对它捕获的 text 输入行 —— 若测试断言所有 `.stacked-label` 后紧跟 `<v-text`，场景标签改用 `<div class="font-weight-bold text-body-2 mb-1">映射场景</div>` 避开该选择器，既有 strm 生成方式标签就是普通 div）。`sceneItems` 中 `custom` 项设 `props: { disabled: true }`（Vuetify 3 项支持 `{ title, value, props: { disabled: true } }`，实现时核对项目内 `vuetify` 版本写法）。
  4. 场景下方式与折叠状态：`pairExpanded = ref({})` 以 `pair.__uid` 为键；现有 `addPair()` 并不生成 `__uid`（只在 `_payloadForBackend` 里被 `delete p.__uid`），必须先在 `addPair()` 为新建映射写入自增 `__uid`，并在 `loadConfig()` 的 `Object.assign` 之后按位置为缺失 `__uid` 的映射补发（重载/保存后同一位置沿用旧 `__uid` 或按顺序稳定分配，映射数变化无法对应时安全回退为全部收起）；「更多映射设置」切换按钮 `@click="pairExpanded[pairUid] = !isPairExpanded(pairUid)"`，内部 `v-show="isPairExpanded(pairUid)"`。`applyPreset(pair, key)`：若 `key === 'custom'` 直接返回（不修改任何开关）；否则从常量表读两个布尔赋给 `pair.cleanup_source` / `pair.copy_sidecars`，并在 `key === 'staging'` 时设 `pairExpanded` 对应 `__uid` 为 `true`。下方常驻一行小字显示当前组合说明（如「当前：保留源文件、复制刮削伴生文件」或「当前：自定义组合（在更多映射设置中调整）」），`cleanup_source=true && !strm_dir` 与 `copy_sidecars=true && !strm_dir` 的警告文案既保留在更多设置内，在场景卡未展开时也在场景卡下方显示一条精简黄色提示（复用现有字符串核心句，确保不误导）。
  5. `pairTabLabel` 与 `activePairIndex`、`addPair`、`removePair` 保持 `Config.vue` 现有结构不变（`addPair` 末尾右花括号仍在列 0 满足 `test_strm_generator_choice.py` 正则）。`pair-card` 内首个 `<v-row>` 内仍包含 `cleanup_source` 相关内联块（`test_cleanup_config_ui.py` 切片断言），若把 `cleanup_source` 放更多设置容器内导致跨 `<v-row>`，则同步微调 `test_cleanup_config_ui.py` 的切片锚点为「卡片根 `.pair-card` 起 1800 字符内」而不断言跨行位置。
  6. 移动端约束：所有新增输入/下拉行使用 `setting-row setting-row-stacked row-pad-x`（或 `<v-col cols="12">` 纵向排列）、标签 `.stacked-label` 放框外、长路径 `wrap-anywhere`；CSS 里新增任何 `@media` 一律放进现有 `<style scoped>` 最底部的 `@media (max-width: 599.98px)` 块内（严禁在 `.setting-row` 规则前新增 `@media`）；不使用 `px-4`/`px-5` class。
  7. 本单元先在模板放「健康自检摘要条 + 立即自检按钮」的静态容器占位（绑定 `healthLoading`、`healthSummary`、`runHealthCheck` 的空壳/调接口实现，与 U6 对齐同一函数名和返回字段 `summary`/`items`），U6 再补齐结果列表、建议应用与保存预检弹窗。
- **Patterns to follow**：现有 `CollapsibleNote.vue` 组件（折叠说明块标准样式）；既有 `mapping-tabs` 与 `pair-tab-label` 样式写法；`Config.vue` 内注释「文案红线：普通字符串不用 Markdown」。
- **Test scenarios**：
  1. Covers AE2 及 F2. 用 Node 执行从 `Config.vue` `<script setup>` 抽出的 `presetOf` 与 `applyPreset` 纯逻辑（去除 import/类型标注或用简单字符串截取函数体 eval）：`{cleanup_source:true, copy_sidecars:true}` 返回 `'custom'`；对 `custom` 映射调用 `applyPreset(pair, 'staging')` 后该 pair 为 `{cleanup_source:true, copy_sidecars:false}` 且 `strm_dir`/`pan_dir`/`all_ext` 未被改动。
  2. `applyPreset` 对其它映射对象无副作用（两个 pair 数组中只改传入的那个）。
  3. 模板中不存在 `v-model="pair.scene"` 或 `v-model="pair.preset"`（不新增持久化字段）；`_payloadForBackend()` 仍循环删除 `__uid` 且 `JSON.stringify` 不含 `scene`/`preset`。
  4. 模板中 6 个详细设置分组容器均带 `v-show="openGroups.xxx"` 且 `openGroups` 初始字面量 6 个键全为 `false`，不含 `showAdvanced`，不含 `<v-expansion-panels`。
  5. 首屏区域（`详细设置` 标题节点之前）包含 `config.enabled`、`pair.name`、`pair.src`、`pair.dest`、`presetOf(pair)`、`config.strm_generator` 与「健康自检」，且不包含 `config.delay_hours`、`config.cron`、`config.upload_batch_size`、`config.strm_grace_minutes`、`config.cd2_api_url`。
  6. `config.cd2_api_url` 和 `config.cd2_api_token` 不再处于 `v-if="config.cd2_query_enabled"` 分支内（断言它们所在的 `v-col` 没有该 `v-if`，从配置页加载即可找到输入框）。
  7. `Config.vue` 模板不再出现 `>不依赖任何插件<` chip 与「独立的「strm 疑似异常」标签页」字样；保留 `pair.cleanup_source`、`pair.copy_sidecars`、`pair.all_ext` 的 `v-model`。
  8. `__init__.py` 所有顶层 `ClassDef` 只有 `Rsync115Sync`（执行 `ast.parse` 断言），所有 `sync_pairs` 原有字段都仍能映射到模板中的一个输入（正则提取 33 个顶层 `config.xxx` 绑定，核对清单中每个预期参数恰好 1 个输入 `v-model` —— 注意 `config.enabled` 等 radio/switch 唯一绑定，无遗漏）。
  9. `test_config_layout_no_overflow.py` 其余移动端护栏用例、`test_sidecar_copy_config_ui.py`、`test_strm_generator_choice.py`、`test_helper_dependency_boundary.py` 全部通过（改写后的两条测试验证新契约而非简单删除）。
  10. `__uid` 生成与存续：`addPair` 生成的映射带非空 `__uid`；`loadConfig` 后后端返回的无 `__uid` 映射被按位置补齐 `__uid`，保存/重载往返后 `pairExpanded` 仍能按 `__uid` 命中对应映射；`_payloadForBackend()` 输出不含 `__uid`。
- **Verification**：本组静态测试 + Node 预设纯函数测试全绿；`python3 -m compileall -q plugins.v3/rsync115sync` 通过；跑一次 `pnpm build` + `python3 .github/scripts/check_federation_css.py` 确认联邦 CSS 不污染全局（提交 alpha 前）。

### U6. 健康自检结果面板、建议值应用与保存预检弹窗

- **Goal**：把 U2 的后端自检接口接到 `Config.vue`（并暴露可复用的参数应用到表单逻辑）：展示分级结果与一句话原因/建议，支持勾选数值建议后「应用选中建议」，并在保存时执行非硬拦截预检弹窗。
- **Requirements**：R14（前端超时保护）, R16, R17, R18, R19；F3；AE3, AE4, AE5, AE6。
- **Dependencies**：U1, U2, U5。
- **Files**：
  - 修改 `plugins.v3/rsync115sync/src/components/Config.vue`
  - 创建 `tests/v3/rsync115sync/test_health_check_config_ui.py`
- **Approach**：
  1. 状态：`healthItems = ref([])`、`healthSummary = ref(null)`、`healthLoading = ref(false)`、`healthCheckedAt = ref(0)`、`preflighting = ref(false)`、`preflightDialog = ref(false)`、`preflightItems = ref([])`、`preflightSnapshot = ref(null)`、`selectedFixIds = ref(new Set())`（并发防护由入口单飞锁 `saving || preflighting` 承担，不引入无消费方的序号 ref）。进入页面时（`loadConfig` 完成后）调一次 `GET /health_summary` 填 `healthSummary`（若无则为 null 显示「尚未体检」，不要自动触发真实环境自检以防打开页面就发起 CD2 请求或 FUSE 探测）。
  2. `runHealthCheck({ persist = false } = {})`：单飞守卫 `if (healthLoading.value || preflighting.value) return`；`healthLoading = true`；取快照 `_payloadForBackend()`；`await props.api.post('plugin/Rsync115Sync/health_check', { config: snapshot, persist })`；返回后 `healthItems = res.items || []`、`healthSummary = res.summary || null`、`healthCheckedAt = Date.now()`；若 `persist` 为 true 或来自看板刷新，更新本地 `healthSummary`；`catch` 显示友好纯文本「自检请求超时或失败，请稍后重试（不影响保存与同步）」，`finally` 复位。
  3. 结果列表渲染（在自检按钮下方卡片，按严重红/注意黄/未核实蓝灰/正常绿分组排序，默认收起「正常」项只显示计数）：每项显示标题、一句 `detail`（含当前值与建议值）、「去修改」按钮（点击调 `focusConfigTarget(item)`：先 `openGroups[item.group] = true`；若 `item.pair_index != null`，设 `activePairIndex.value = item.pair_index` 并把该 pair 的 `pairExpanded[pair.__uid] = true`；**必须 `await nextTick()` 等 `v-show` 切换生效（隐藏元素零高度，切换前 `scrollIntoView` 会滚不动）**，再在弹窗内滚动容器 `.config-body` 上按目标控件 `offsetTop` 滚动到可视区并 `focus()`，不要滚 `document`/`window`）。
  4. 建议复选框与「应用选中建议」：只为 `item.fix != null` 的条目渲染复选框（`selectedFixIds` 默认空集合，绝不默认勾选），行内写明「改为：{建议值}」。`applySelectedFixes(items)`：遍历传入列表，若该 `item.id` 在选中集合中且 `item.fix` 非空，则 `config.value[item.fix.key] = item.fix.value`（可自动改项全为全局数值参数，`scope` 恒为 `'global'`）；只改选中项，绝不 `Object.assign` 整批覆盖表单。应用后清空已应用的 `selectedFixIds` 并提示「已应用到表单（尚未保存，确认后点保存生效）」。
  5. `saveConfig()` 改造（严格按 KTD9 状态机）：
     - 入口守卫 `if (saving.value || preflighting.value) return`；置 `preflighting = true`，冻结 `snapshot = _payloadForBackend()`。
     - 调 `props.api.post('plugin/Rsync115Sync/health_check', { config: snapshot, persist: false })`。若请求失败（网络异常或 `!res?.success`）：置 `preflighting = false`，显示纯文本错误提示「健康自检暂不可用，请稍后重试（配置尚未保存）」并 `return`，**不调用 `doSave`**（与 KTD9 状态图「请求失败 → 回 Idle 不保存」一致；用户可再次点保存重试）。
     - 若预检 `items` 中有 `level === 'severe'`：把 `preflightSnapshot = snapshot`、`preflightItems = items`、清空 `selectedFixIds` 勾选，置 `preflightDialog = true`，`preflighting` 保持 true 直到用户做选择（防重复提交）；用户选「返回修改」或关闭弹窗（Esc/点 X）→ 关闭弹窗、清空 `selectedFixIds`、`preflighting = false`，**不应用弹窗内勾选的数值建议**（数值建议仅在「应用选中建议并保存」或结果面板「应用选中建议」时写入表单），并自动展开定位第一个严重项对应分组/映射后 return。
     - 「仍然保存」按钮 → 直接用 `preflightSnapshot.value` 调 `doSave(payload)`（不应用弹窗勾选）。
     - 「应用选中建议并保存」按钮 → `:disabled="selectedFixIds.size === 0"`（未勾选任何项时禁用），点击后先 `applySelectedFixes(preflightItems.value)`（应用到当前表单）再取新的 `const finalPayload = _payloadForBackend()` 调 `doSave(finalPayload)`，不二次预检。
  6. `doSave(payload)` 抽取原保存逻辑：`saving = true`，`const res = await props.api.post('plugin/Rsync115Sync/config', payload)`；成功时：`successMessage.value = (res.message || '配置保存成功') + warnSuffix`（`warnSuffix`：若本次预检只有 notice/unverified 且 `res` 来自非弹窗直存，附「（有 N 项优化建议或未核实项，可点自检查看）」纯文本；`res.message` 为空时回退「配置保存成功」）；清空 `config.value.cd2_api_token = ''`，`await loadConfig()` 同步 `_snapshot`；然后用已保存的 `_payloadForBackend()` 调 `POST /health_check { config: latest, persist: true }` 更新看板摘要与页面自检条（不阻塞保存弹窗关闭）；失败显示 `error = res?.message || '保存配置失败'`；`finally` 复位 `saving = false`、`preflighting = false`、`preflightDialog = false`。
  7. 弹窗模板：`<v-dialog :model-value="preflightDialog" persistent max-width="640" scrollable @update:model-value="onPreflightDialogChange">`（`onPreflightDialogChange(v)` 当 `v===false` 时走与「返回修改」相同的 `cancelPreflight()`，保证点外部也绝不误保存）；内部文案全部用纯文本或 `<b>` 标签（`confirm`/JS 字符串不用 Markdown）；移动端用 `setting-row-stacked` 排列。
- **Patterns to follow**：`Config.vue:60-69` 已存在的 `<Teleport to="body">` 悬浮 toast（保存结果提示仍走它，不挤表单）；现有 `loadConfig` 与 `_snapshot` 脏检查逻辑（应用建议后未点保存关闭弹窗时，宿主原有关闭确认逻辑会自然感知 `_snapshot` 差异）。
- **Test scenarios**：
  1. Covers AE6. 用 Node 执行抽出的 `applySelectedFixes` 纯函数（或抽成无 DOM 依赖的内部辅助函数）针对 3 条带 `fix` 的模拟项（`delay_hours`→4、`upload_batch_size`→100、`auto_retry_limit`→3），只把第 1 个 id 放进 `selectedFixIds` → 结果表单只有 `delay_hours` 变为 4，另外两个字段保持原值；路径类 `fix:null` 项即使 id 在集合里也被忽略。
  2. `selectedFixIds` 初始化与每次打开预检弹窗时重置为空数组/集合（源码断言预检打开代码处显式清空，不预勾选）。
  3. `saveConfig` 入口守卫包含 `saving.value || preflighting.value`；预检请求参数含 `persist: false`（不覆盖看板摘要）。
  4. Covers AE4. 当预检含 `severe` 且用户触发「仍然保存」的处理函数 `saveAnyway()` 源码中，提交给 `doSave` 的是 `preflightSnapshot.value`（原快照）而非重新计算的当前表单值（忽略弹窗勾选）。
  5. 「应用选中建议并保存」按钮带 `:disabled` 条件检查 `selectedFixIds` 长度（0 时不可点）；其处理函数内调用 `doSave` 后不再次调用 `runPreflight`（防循环预检）。
  6. 预检弹窗 `<v-dialog>` 带 `persistent`，且 `@update:model-value` 处理函数在 `false` 时走取消分支而非 `doSave`；源码中 `cancelPreflight` 不含 `props.api.post('plugin/Rsync115Sync/config'`。
  7. 「返回修改」/手动「去修改」处理函数会把对应 `openGroups[item.group]` 设为 `true` 且映射场景为问题所在映射（`activePairIndex` 设为 `item.pair_index`）；调用滚动前有 `await nextTick()`（`v-show` 已生效），滚动目标是 `.config-body` 容器而非 `document`。
  7b. 预检接口 reject 或返回 `success:false` 时不发起 `/config` POST、不关闭提示，并提示「配置尚未保存」；点「返回修改」不把弹窗勾选的建议写入表单（`selectedFixIds` 清空）。
  8. 保存成功赋值 `successMessage` 使用 `res.message`（保留后端「定时任务重建失败」后缀）且整个 `.vue` 中保存/弹窗/按钮的纯 JS 字符串没有 `` ` `` 模板反引号内嵌 Markdown `**`。
  9. `POST /health_summary` 不拼错（应为 GET `plugin/Rsync115Sync/health_summary`），初始化不自动 POST `health_check`（防止一打开配置弹窗就打 CD2/挂载）。
  10. `test_endpoint_signatures.py`、CSS 门禁与 `test_config_height_chain.py` 通过（弹窗 `scrollable` 与表单 `overflow-y-auto` 链未破坏）。
- **Verification**：新增 `test_health_check_config_ui.py`（含 Node 纯函数执行）通过；本机跑相关 `--noconftest` 测试基线差集为空；`vite build` 与联邦 CSS 门禁通过。

### U7. 看板流转视图、分级异常汇总与自检摘要卡

- **Goal**：把 `Page.vue` 顶部 7 张并列统计卡和散落横幅收敛成「自检摘要卡 + 分级异常汇总区（正常时收起）+ 五段流转链路」，点环节或异常直接跳到对应过滤后的列表，并整合 U3/U4 的 Webhook、CD2 和最近动态逻辑，完整支持手机端。
- **Requirements**：R19, R20, R21, R23, R24；F4。
- **Dependencies**：U3（`webhookVisible`/CD2 变量/POST 修复）、U4（最近动态数据）、U2（`GET /health_summary` 与 `POST /health_check`）。
- **Files**：
  - 修改 `plugins.v3/rsync115sync/src/components/Page.vue`（顶部模板重排、过滤跳转函数、`fetchTabItems` 状态过滤参数、看板自检逻辑）
  - 修改 `tests/v3/rsync115sync/test_dashboard_stat_row_border.py`（若流转条替换旧 class 则改钉新流转条边框）
  - 修改 `tests/v3/rsync115sync/test_dashboard_pagination.py` 或保持其过滤循环格式兼容
  - 创建 `tests/v3/rsync115sync/test_dashboard_flow_and_health.py`
- **Approach**：
  1. **自检摘要卡**放最顶（页头卡下方或页头内紧凑条）：四态展示同 U6（未体检灰 / 未核实蓝灰 / 全通过绿 / 注意黄或严重红），显示「检查于 N 分钟前」（用 `summary.checked_at` 计算，每分钟自动刷新显示文案即可）、「立即自检」与「去修改配置」（`emit('switch')` 沿用 `Page.vue:39` 的 `notifySwitch` 实现）两个按钮；看板手动点「立即自检」调 `POST /health_check`（`body` 传 `{ persist: true }`，后端用已生效配置跑并落库摘要），同时刷新列表计数。全部正常时不自动展开具体检查项，异常时可点「查看详情」就地展开 `highlights`（列表不在 `/status` 轮询里做 FUSE 探测）。
  2. **异常汇总区**放在自检摘要卡下方：用单个可折叠容器汇总下列非空项（全为空则不渲染，不占首屏）：对账异常 `brokenCount`、`.strm` 疑似 `strmSuspectCount`、115 风控退避（`isThrottled` 时 `blockedMinutes` 与 `backoff_count`）、源端扫描滞后（原 `sourceScanProblem` 逻辑）、CD2 队列核对缺 Token/查询失败/退避（`cd2_query_enabled` 但无 `cd2_token_set`、`cd2_last_error`、`cd2_backoff_remaining > 0`）、补传剩余（非异常，以 info 蓝提示行并入或放在就绪段旁注「另有存量补传剩余 X 个」，保留原有 `backfill_remaining` 与窗口配额文字）、源端已删待清理 `stale_count`（保留现有提示含义，改为汇总内一行 info）。保留 `webhookVisible` 的独立或汇总内提示块（`test_webhook_ingest.py` 要 `v-if="webhookVisible"` 字面存在，放在异常汇总区内部即可）。把原页面的 `.strm` 助手未运行 `helperHealthWarning` 长黄条并入 `strm_generator === 'p115'` 时的异常行（`strm_generator === 'external'` 时仍然不显示 helper 警告，遵守 `test_strm_generator_choice.py`）。
  3. **五段流转链路**：横向 5 格（手机端用 `display:grid; grid-template-columns: repeat(5, minmax(0, 1fr))` 或横向可滑 flex `overflow-x:auto` + 每格 `min-width` 不溢出页面 —— 测试 `test_config_layout_no_overflow.py`/`test_dashboard_height_chain.py` 要求卡片不撑破容器，选 `display: grid; grid-template-columns: repeat(5, minmax(0, 1fr));` 桌面一行五格、手机端媒体查询改为 `repeat(2, minmax(0,1fr))` 或横向 `overflow-x:auto` 内部滚动；推荐外层卡片内 `overflow-x:auto`、内部 grid `min-width: 520px` 在手机上卡片内部左右滑，绝不撑破外层卡片），每格保留卡片圆角/边框体系（沿用 `strm-stat-row` class 或更新其测试）：
     - 段 1「冷却缓冲中」：数字 `cooling_count`（或 `states.cooling`），副文 `设定 {{ delay_hours }}h 后自动上传`，点击 `goFlow('cooling')`。
     - 段 2「冷却就绪待传」：数字 `ready_count`，副文 `按限流与批次排队中` + 下方小字 `存量补传剩余 {{ backfill_remaining || 0 }}`，点击 `goFlow('ready')`。
     - 段 3「上传与对账」：`progress` 非空时显示 `progress.phase` + `progress.percent`% 与进度条（原 `progress` 进度卡 `:132-182` 保留在本段下方作为展开详情或直接紧邻其下展示，不删除它的 `stale_seconds` 警告），数字/大字位显示「进行中」；`progress` 为 null 时大字位显示「空闲」、副文「当前无正在执行的同步批次」，点击 `goFlow('queue_all')`（跳到冷却+就绪列表看排队项）或不跳转只展开进度详情。
     - 段 4「观察确认中」：数字用全局 `states.watching`（与 `/items` 状态计数同源），副文 `已传完，等 .strm 生成确认`，点击 `goFlow('watching')`；旁注一句「已确认待删源文件见『待清理』标签」并放小按钮 `切到待清理` 点 `currentTab='pending_cleanup'; fetchTabItems()`（满足 R24 的 `待清理` 可达性且不混用两种统计单位）。在页面上保留一个小字说明「待清理列表为按视频统计的目录条目，与观察中的文件数口径不同，所以分开显示」。
     - 段 5「已完成（累计）」：数字 `doneTotal`，副文 `累计已同步成功，不逐条列出`，不设点击跳转（或点击仅弹出提示条说明，不跳列表）。
  4. 跳转过滤实现：新增 `queueStateFilter = ref('')`（空串代表默认 `'cooling,ready'`）与 `failedStateFilter = ref('')`（空串代表默认合并拉取）。`goFlow(kind)`：`kind==='cooling'` → `queueStateFilter='cooling'`、`currentTab='queue'`；`kind==='ready'` → `queueStateFilter='ready'`、`currentTab='queue'`；观察确认 → `failedStateFilter='watching'`、`currentTab='failed'`；对账异常 → `failedStateFilter='broken'`、`currentTab='failed'`；疑似异常 → `failedStateFilter='strm'`、`currentTab='failed'`。随后调用 `fetchTabItems()` 并把各分页 `pageRef` 重置为 1。抽一个纯函数 `tabStateQuery(tab, queueFilter, failedFilter)` 统一决定要拉哪些 `state`：`queue` → `queueFilter || 'cooling,ready'`；`failed` → `failedFilter==='strm' ? ['suspect'] : failedFilter ? [failedFilter] : ['broken','watching','suspect']`；`fetchTabItems` 与 `goToPage` 都调它（`goToPage` 原来硬编码 `'cooling,ready'`/`'broken'`/`'watching'`/`'suspect'` 必须改为走同一函数，否则过滤后一翻页就跳回未过滤数据）。`fetchTabItems` 在请求前把本次未请求的分页数据桶（`queuePageData`/`failedPageData`/`watchingPageData`/`strmPageData`）`items` 置 `[]`、`total` 置 `0`（否则从全量切到 `broken` 后旧 `watching`/`strm` 数据还残留显示）。过滤生效时列表上方显示一行小 chip「当前仅显示：xxx [清除筛选]」，点「清除筛选」恢复空串重新拉取。模板里 `<v-tab value="failed">异常清单 ({{ failedCount + strmSuspectCount }})</v-tab>` 保持原文案不动（全局计数仍在）；用户手动点顶部 Tab 时把 `queueStateFilter`/`failedStateFilter` 清空为 `''`（通过 `@click` 或 watch `currentTab` 判断非 `goFlow` 触发重置）。
  5. 列表渲染兼容：目前 `failed` Tab 模板分块显示 `broken` 列表和 `watching`/`suspect` 列表，三个子块的外层 `v-if` 由全局计数（`failedCount`/`strmConfigured`/`watchingCount`）门控——只清空分桶仍会渲染空标题块。必须在三个子块外层 `v-if` 叠加过滤条件：对账异常块要求 `failedStateFilter === '' || failedStateFilter === 'broken'`，疑似异常块要求 `failedStateFilter === '' || failedStateFilter === 'strm'`，观察中块要求 `failedStateFilter === '' || failedStateFilter === 'watching'`。这是极易踩的缓存残留与空块坑，必须写测试。
  6. 完成数 `doneTotal` 更新保持原有 `fetchItemsPage` 里读取全局 `states` 的机制，确保进入页面首屏即显示准确累计数。
- **Patterns to follow**：`Page.vue` 现有 `currentTab` 切换与 `fetchTabItems` 分页缓存清空模式；`test_mobile_list_wrap.py` 对窄屏换行的约束。
- **Test scenarios**：
  1. 静态断言 `Page.vue` 含五段标题 `冷却缓冲中`、`冷却就绪待传`、`上传与对账`、`观察确认中`、`已完成（累计）`，且 `已完成（累计）` 所在卡片无跳转点击（或不调 `goFlow`），副文含「不逐条列出」。
  2. 流转条外层容器 CSS 或 class 含 `overflow-x`（或 `grid-template-columns` `minmax(0,`）保证手机窄屏不撑破卡片宽度；`test_dashboard_height_chain.py`、`test_dashboard_stat_row_border.py`（改写后）通过。
  3. 过滤清桶与翻页：对四个真实分页桶（`queuePageData`/`failedPageData`/`watchingPageData`/`strmPageData`）验证——`fetchTabItems` 在 `failedStateFilter='broken'` 时只请求 `state='broken'` 且把 `watchingPageData.items`/`strmPageData.items` 清空为 `[]`、`total` 为 0；静态断言 `goToPage` 不再硬编码 `'cooling,ready'`/`'broken'`，而是调用 `tabStateQuery`；静态断言三个子块 `v-if` 都叠加了 `failedStateFilter` 条件。
  4. 手动点击 Tab（非 `goFlow`）会清除 `queueStateFilter` 与 `failedStateFilter`，保证用户点「异常清单」看到完整异常而非残留过滤后的子集。
  5. `webhookVisible` 满足 `test_webhook_ingest.py:1043-1072` 的字符串契约，且模板内仍有 `webhookStat.received`、`webhookStat.ingested`、`webhookStat.claimed`。
  6. `strm_generator === 'external'` 时 `helperHealthWarning` 汇总行不显示（保留 `test_strm_generator_choice.py` 中针对外部模式隐藏助手告警的断言）。
  7. 看板自检「去修改配置」调用 `emit('switch')`（沿用 `notifySwitch`），「立即自检」调用 `props.api.post('plugin/Rsync115Sync/health_check'` 且 `persist: true`。
  8. 异常汇总容器 `v-if` 条件在 `brokenCount`、`strmSuspectCount`、退避、扫描滞后、CD2 异常、`stale_count` 全为 0 且 `webhook` 无异常时整体为 false（计算属性表达式纯逻辑测试：全零输入 → 空数组不渲染）。
  9. 所有模板引用函数在 `<script setup>` 定义（`test_dashboard_template_refs.py`），分页循环满足 `test_dashboard_pagination.py` 格式约束。
  10. 移动端最近动态和异常长路径均含 `wrap-anywhere`。
- **Verification**：本组静态与 Node 纯函数测试通过，`test_webhook_ingest.py`、`test_dashboard_pagination.py`、`test_dashboard_template_refs.py`、`test_strm_generator_choice.py` 全绿；`pnpm build` + `check_federation_css.py` 通过。

### U8. 文档同步、版本发布准备与整体回归基线验证

- **Goal**：同步使用者与维护者文档（USAGE、README、DEVELOPMENT、TODO、仓库 Development_Log），核对全插件参数落位和测试基线，为 alpha 部署或正式发版提供干净的交付状态。
- **Requirements**：R1–R25 的文档一致性收尾；仓库 `CLAUDE.md` 文档与版本纪律。
- **Dependencies**：U1–U7 全部完成。
- **Files**：
  - 修改 `plugins.v3/rsync115sync/USAGE.md`（第 3 节快速上手改为「场景预设三步走」，第 7 节看板说明更新为流转链路/自检/最近动态，第 8 节修正独立标签页旧文案与共享 `strm_dir` 自检规则说明，第 9 节 FAQ 增加「自检提示未核实/挂载不在挂载点下怎么办」）
  - 修改 `plugins.v3/rsync115sync/README.md`（核心特性与指令部分补一句自检与场景预设，不改功能边界）
  - 修改 `plugins.v3/rsync115sync/DEVELOPMENT.md` 与 `docs/Development_Log.md`（记录本轮 UI 重构、自检只读红线、事件保留策略变化及原因——特别是原有 `retire` 删历史被改为 30 天窗口保留的设计取舍）
  - 修改 `plugins.v3/rsync115sync/TODO.md`（将已完成的相关项更新，保持未做的幽灵清理 #5 等仍在未办中）
- **Approach**：
  1. 文档中所有参数名、分组名、预设名（普通库（保留本地）/普通库 + 刮削同步/中转库（确认后清理本地））与 U5 实现保持字面一致。
  2. 明确写出清理确认依据仍是磁盘 `.strm` 文件存在（而非交叉验证开关、也非台账 `done`），避免用户在文档里看到交叉验证关闭后误解清理安全性。
  3. 版本号：alpha 交付阶段五处版本字段保持 `1.1.3`（普通 `x.y.z`），只在提交信息与 `docs/Development_Log.md` 记录 alpha；正式发版（须先问用户确认）时统一升到 `1.1.4`（遵循单位数字规则），写 `package.v3.json` `history` 说明（包含场景预设、一键自检、流转视图/最近动态与补传按钮修复），推 fork 后验证 `Plugin Release` 与 Release zip。
- **Patterns to follow**：`docs/Development_Log.md` 既有日期+插件标题条目格式；`USAGE.md` 既有表格与 FAQ 结构。
- **Test scenarios**：`Test expectation: none -- 纯文档同步单元；通过跑全插件后端测试失败集合基线差集、编译检查、CSS 门禁与严格版本门禁保证无代码回归。`（另加一条文档一致性脚本断言：USAGE 中出现的六个详细设置组名与 `Config.vue` 中标题字符串完全一致。）
- **Verification**：全量 `--noconftest` 测试的 `new - base` 失败差集为空（`comm -13 base new` 无输出）；严格版本门禁、联邦 CSS 门禁、`compileall` 与 `git diff --check` 全部通过。

---

## Verification Contract

### 本机可执行验证（无 MoviePilot 后端环境）

本机没有 `../MoviePilot` 后端，`tests/conftest.py` 会在导入期抛错，因此所有本机测试统一加 `--noconftest`，并用 stash 基线比对失败集合而非绝对通过数：

- **测试运行基线方法**：
  1. 改动前先在未改工作区执行 `git stash -u`（仅当存在未跟踪计划文档时也一并 stash 或先记录路径），跑：
     `uv run --with pytest pytest tests/v3/rsync115sync --noconftest --continue-on-collection-errors -q > /tmp/rsync_base.log 2>&1`
     提取 `^(FAILED|ERROR) ` 行排序写入 `/tmp/rsync_base_failures.txt`，随后 `git stash pop` 恢复代码。
  2. 改动后用完全相同命令输出 `/tmp/rsync_new.log` 并提取排序到 `/tmp/rsync_new_failures.txt`，执行 `comm -13 /tmp/rsync_base_failures.txt /tmp/rsync_new_failures.txt`（即 `new - base`，输出必须为空：新失败集合必须是基线失败集合的子集，允许基线中原失败项因测试改写转为通过；新写测试失败会出现在该差集中，必须修到为空）。
- **新增纯测试文件直接指定运行（应 100% 通过）**：
  - `uv run --with pytest pytest tests/v3/rsync115sync/test_health_rules.py tests/v3/rsync115sync/test_backfill_scan_post_and_alerts.py tests/v3/rsync115sync/test_config_presets_and_groups.py tests/v3/rsync115sync/test_health_check_config_ui.py tests/v3/rsync115sync/test_dashboard_flow_and_health.py --noconftest -q`
  - 若后端事件/适配测试在纯 `uv` 环境下因缺第三方包受限，则在 `test_health_api_and_events.py` 内用 `importlib` 直接加载 `store.py`（纯 `sqlite3` 实现）、`cd2.py`（纯 `http.client`/`urllib` 实现）并对 `__init__.py` 适配方法做 AST + 抽离纯函数测试，保证它们也能 `--noconftest` 直接全绿，不依赖缺失后端。
- **语法与质量门禁**（仓库根目录执行）：
  - `python3 -m compileall -q plugins.v3/rsync115sync`
  - `git diff --check`
- **前端构建与门禁**（每次 `src/` 改动提交 alpha 前必须做，Vue 模式例外规则）：
  - `cd plugins.v3/rsync115sync && pnpm build`（目录含 `pnpm-lock.yaml`）
  - 仓库根目录：`python3 .github/scripts/check_federation_css.py`
- **版本与依赖边界门禁**（仓库根目录执行）：
  - `CHECK_STRICT_PLUGINS=rsync115sync python3 .github/scripts/check_plugin_versions.py package.json package.v2.json package.v3.json`
  - `python3 scripts/check_new_plugin_tests.py --base-ref origin/main`（新增测试目录已存在，无新插件）
  - 提醒：仓库 `scripts/check_v3_imports.py` 需要后端 manifest 才能跑，本机不可跑时不要声称它通过；新增 `health.py` 不 import `app.*` 或 `app.plugins.*`、不改 `sys.path`，满足零基线。

### 后端可用环境 / NAS 真机验证（用户授权后执行）

- NAS 容器 `mp3` 内有真实后端依赖：部署 alpha 后可在容器内用宿主 python 跑后端相关测试或对运行中的插件接口发只读验证请求（容器内读操作须用户明确授权后执行）。
- 真机冒烟验收点（按 F1–F4 与 AE）：
  1. 打开配置页首屏只看到极简控件与映射 Tab（沿用 `任务备注名称` Tab 名），6 个详细设置分组默认收起，点开任一组能看到原参数且短说明 ≤45 字；点保存无改动时若只有注意/未核实直接保存成功，不弹阻断框。
  2. 手动点「立即自检」：在已配有效 Token 的环境下能看到 CD2 版本（如 `1.2.5...`）与「挂载目录已核实」；在详情设置里临时填错一个测试 Token 跑自检后**退出不保存**，到看板确认线上 CD2 队列核对没有进入退避（验证 KTD2 不污染 `_cd2_backoff_until`）。
  3. 在 NAS 上跑一轮正常入库/同步，看板「最近动态」里能看到该文件从入队 → 观察 → 完成（或清理）的连续中文轨迹；切换手机窄屏（<600px）确认五段流转卡不撑破弹窗、长文件名换行。
  4. 点「补传存量媒体」能弹出候选统计确认框（不再报 405），确认框出现后点取消不产生实际上传。

---

## Definition of Done

### 全局完成标准

- **需求覆盖**：R1–R25、F1–F4 与 AE1–AE8 均有对应实现与测试场景/验收步骤支撑；功能、参数、7 条聊天指令零删减。
- **兼容与安全**：老用户已存配置不打开预设或确认建议时不会被重写；自检不在磁盘写测试文件、不调 115 写接口、不修改运行期 CD2 缓存/退避/错误状态、不把 Token 写入响应或持久化；清理安全闸门（磁盘 `.strm` 存在、重叠保护、队列锁）零改动。
- **回归证明**：`tests/v3/rsync115sync` 的 `--noconftest` 失败集合为基线失败集合的子集（`comm -13 base new` 无输出，新写测试全部通过），本机无后端的情况在最终回复中如实说明，不虚报「全套后端测试通过」。
- **产物与门禁**：`dist/` 已用最新 `src/` 重建，`check_federation_css.py`、严格版本门禁、`compileall`、`git diff --check` 全绿；alpha 阶段版本字段保持纯数字 `1.1.3`。
- **测试守护未削弱**：对改写过的既有测试文件逐条复核，确认它们是改测新契约而非放宽原安全/移动端检查；保留 `__uid` 剥离、单一 `P115StrmHelper` 字符串、参数类型与分页渲染断言。
- **清理要求**：实现过程中尝试失败留下的临时代码、多余 `console.log`、死组件、未使用 ref/import 和临时调试脚本全部清理出 diff；不把本计划文件或任何计划文档拷进插件发布目录。

### 各单元完成标准

| 单元 | 本单元特有完成判据 |
|---|---|
| U1 | `health.py` 无宿主依赖，`test_health_rules.py` 全绿；互斥开关无自动改、路径无自动填、数值建议目标值确定且 ID 稳定（同一字段的规则 id 固定，如 `param:delay_hours`，使勾选与应用幂等） |
| U2 | `fetch_product_version` 与挂载段对齐测试通过；自检后 `_cd2_backoff_until`/`_cd2_cache` 不变有专门断言；`events` 完成保留历史与 30 天/20 条有界裁剪通过临时 SQLite 测试；`get_api` 中 `P115StrmHelper` 计数仍为 1 |
| U3 | `scanBackfill` 发 POST `{}` 且 `is_running` 时有非静默提示；`webhookVisible` 原测试字符串保留且注入 `route_failed=true` 可见；`cd2_backoff_remaining` 出现在界面绑定中 |
| U4 | 「最近动态」只读展示、动作中文映射、长 key `wrap-anywhere`、`before_id` 加载更多不重复且不随 5 秒轮询重置；台账降级显示中性提示 |
| U5 | 6 组 `v-show` 容器默认收起、字段在落位表中有且仅有一个 `v-model` 输入位置；预设下拉不写存储字段，`_payloadForBackend` 输出与原配置键集合兼容；被改写的 2~3 个布局测试改写为钉住新层级且其余护栏不动 |
| U6 | 保存预检单飞锁覆盖全流程、快照隔离、取消/Esc 不保存也不写看板摘要、「仍然保存」用原快照、「应用选中建议并保存」在未勾选时禁用且不循环预检；AE6 实测通过 |
| U7 | 流转五段计数源真实、`已完成` 不跳空列表；过滤切换清空未请求桶无残留数据；`webhookVisible` 契约不破；看板自检手动触发带 `persist: true` |
| U8 | USAGE 分组名/预设名与界面一致；说明清理确认依据是磁盘 `.strm`；文档与开发日志记录完毕，全门禁与失败集合基线检查通过 |
