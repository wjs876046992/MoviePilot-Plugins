# 开发日志

本文档记录插件开发与维护过程中的关键变更，供后续参考。

---

## 目录（按日期倒序）

- 2027-01-01（Rsync115Sync 中转清理后删除 qb/tr 对应种子 v1.2.0）
- 2026-12-31（P115StrmHelper v3.5.1：升级 p115client 到 0.0.9.8.8.4，移除临时钉版）
- 2026-12-29（上游同步合并、brushflow v6.5.1 发版与 NAS 部署流程定稿）
- 2026-12-26（Rsync115Sync v1.1.4 正式发布）

  - 把 1.1.3 之后的全部 alpha 改动（映射场景预设减负、六组折叠详细设置与一句话参数说明、只读健康自检与保存预检、看板五段流转/异常汇总/最近动态、补传按钮 POST 修复、事件表有界保留）连同代码评审修复（health_check 的 CD2 地址主机白名单防 SSRF、空 dest 严重判定不再依赖 CD2 连通、/events 降级标记、探测池卡死防护、保存复用预检结果、事件批量写入）合并发布为 **v1.1.4**。
  - 五处版本字段与索引 `history` 统一为 `1.1.4`，顺手修正 USAGE 页头版本行停留在 v1.1.1 的旧值。

- 2026-12-25（Rsync115Sync 配置减负、健康自检与看板流转 · alpha）
- 2026-12-25（Rsync115Sync 目录映射 Tab 与 CD2 1.2.x 适配 v1.1.3）
- 2026-12-25（Rsync115Sync 目录映射改 Tab + 左右滑动 · alpha）
- 2026-12-25（Rsync115Sync .strm 生成方式选择与体验优化 v1.1.2）
- 2026-12-24（Rsync115Sync 共用 strm 目录复制修复 v1.1.1）
- 2026-12-24（Rsync115Sync 复制刮削伴生文件到 strm 目录 v1.1.0）
- 2026-12-24（Rsync115Sync 性能优化 v1.0.1）
- 2026-12-21（Rsync115Sync 看板待清理列表 v1.0.0）
- 2026-12-21（Rsync115Sync 0 字节源文件不入队 v0.9.1）
- 2026-12-20（Rsync115Sync 本地中转库确认后清理源文件 v0.9.0）
- 2026-11-18（Rsync115Sync 看板真实后端分页与首页/末页/跳转改造 v0.8.8）
- 2026-11-14（DynamicWeChat 收敛：审查修复与状态谱系）
- 2026-11-12（DynamicWeChat DDNS 分支状态漏写）
- 2026-11-11（Rsync115Sync 疑似条目标注 CD2 失败）
- 2026-11-11（DynamicWeChat 详情页 chip 化）
- 2026-11-11（DynamicWeChat 修复 CookieCloud 覆盖写入）
- 2026-11-11（DynamicWeChat 详情页卡片化）
- 2026-11-11（DynamicWeChat 多DDNS域名与布局调整）
- 2026-11-11（DynamicWeChat 卡片式配置页）
- 2026-11-11（DynamicWeChat 评审修复）
- 2026-11-10（DynamicWeChat 页面重设计）
- 2026-11-10（DynamicWeChat V3 迁移）
- 2026-11-09
- 2026-11-08
- 2026-11-05
- 2026-09-14

---

## 2027-01-01（Rsync115Sync 中转清理后删除 qb/tr 对应种子 v1.2.0）

**涉及插件：** Rsync115Sync（v1.2.0，正式版，一个 PR）

- **功能**：中转库映射新增「同时删除 qb/tr 对应种子」开关（默认关闭，需同时开启源文件清理并配置 strm 目录）。发现中转目录新文件时按宿主整理历史登记待删种子；清理扫描在源文件删除后判定该种子全部视频都已离开中转目录，才在 qBittorrent / Transmission 删除任务并删除数据。失败保留记录下轮重试，首次失败写看板动态并按通知开关推送一次；开启开关时自动补登记存量文件。
- **实现**：台账新增 `torrent_cleanup` 表与读写方法；新增纯逻辑模块 `strm/torrent_cleanup.py`、宿主适配层 `strm/torrent_host.py`；`strm/strm_ops.py` 增加登记、补登记与清理判定执行；`sync/ingest.py` 入队后登记；`ops/notify.py` 增加失败通知；`Page.vue` 增加两个事件标签；`Config.vue` 增加开关与四态说明并重建 `dist/assets/`。
- **验证**：新增 6 个无后端测试文件（台账、纯逻辑、适配层、登记/补登记、清理执行、通知与配置 UI）通过；`check_federation_css.py` 与版本门通过。

---

## 2026-12-31（P115StrmHelper v3.5.1：升级 p115client 到 0.0.9.8.8.4，移除临时钉版）

**涉及插件：** P115StrmHelper（v3.5.1，正式版发市场并部署 NAS）

- **根因收尾**：`p115client==0.0.9.7.8.3` 仍调用 `concurrenttools.run_as_thread`，而 `python-concurrenttools` 0.2.3 起已移除该函数；2026-12-30 的临时钉版（`python-concurrenttools==0.1.9` + `python-download==0.0.4.1`）只是 alpha，容器更新从旧插件备份恢复后再次丢失并复现加载失败。
- **升级**：`plugins.v3/p115strmhelper/pyproject.toml` 升级 `p115client==0.0.9.8.8.4`（0.0.9.8.x 起改用 `run_in_thread`），删除两行临时钉版与注释；`wheels/` 同步替换 `p115client` 与相关依赖 wheel（新增 `magnet2torrent`、`p115ecdhcipher`、`p115rsacipher`、`torrent_tool`，更新 `python_concurrenttools 0.2.3.1`、`python_download 0.0.4.2` 等）；`tests/v3/p115strmhelper/test_dependency_manifest.py` 钉版断言改为「不再声明两项钉版 + `p115client >= 0.0.9.8`」。
- **兼容性**：插件用到的 `p115client` 符号在新版均存在，未使用新版移除的接口；Python 3.14 环境实测安装导入通过。
- **版本**：正式版 `3.5.1`（`plugin_version`、`version.py`、`package.json`、索引 `version` + `history.v3.5.1`），发市场并部署 NAS 验证。

---

## 2026-12-29（上游同步合并、brushflow v6.5.1 发版与 NAS 部署流程定稿）

**涉及插件：** BrushFlow（v6.5.1）、UpdateWeChatIp（v2.0.4）、EpisodeFill（v1.5.0）

### 上游合并与 brushflow 单独发版

- 上游 `upstream/main` 27 个提交合入 `main`（合并提交 `09d1f7d9`），brushflow 冲突按语义解决：fork 独有功能（Auto TMM、复活区定制来源、按下载器限额等）与上游新特性（严格准入、考核保护、容量预演）双方保留，`package.v3.json` 按结构合并（取高版本 6.5.0）。
- 合并带入了上游 v6.1.9-12 四个新特性但版本仍是 6.5.0；因市场更新检查是 `installed_version < index_version`，不 bump 市场永远不提示更新，故单独发 **v6.5.1**（五处版本字段：类 `plugin_version`、插件 `package.json`、索引 `version` + `history` 头部条目；brushflow 前端无版本 chip，无需重建 dist）。

### NAS 部署与插件更新规范（宿主 v3 实测定稿）

宿主运行时目录是 `/app/app/plugins`（容器镜像层）；`/config/local_plugins` 是 git clone，充当本地插件来源。是否走「git pull」取决于插件 installed 记录的来源绑定：

- **绑定 local:// 来源的插件**（如 BrushFlow、AutoSignIn 等从本地 clone 安装的）：`git pull` 后 `touch plugins.v3/<id>/__init__.py` 触发监听器 → `LocalPluginSyncService` 把 clone 同步进 `/app/app/plugins` → 热重载生效。验证：日志出现「已同步本地插件 X」与「加载插件：X 版本：y」。touch 后若热重载未生效再 `docker restart mp3`。
- **绑定市场仓库的插件**（installed 记录 repo_url 为 GitHub 地址）：git pull 与 touch 都无效（日志「本地插件 X 尚未安装，跳过自动同步和热重载」），只能走市场 UI 更新。启动同步只补缺失插件，版本差异由用户点击更新触发。
- **禁止手动替换 `/app/app/plugins` 副本**：实测会破坏模块加载（「加载器未返回匹配的插件类」），且容器重建即丢失。2026-12-29 曾误用手动替换 UpdateWeChatIp/EpisodeFill，已回滚。
- git pull 需代理（`-c http.proxy=...`），docker 命令需 sudo，SSH 用别名直连会因密钥指定失败。

### P115StrmHelper 与 python-concurrenttools 0.2.3+ 不兼容（2026-12-30 记录）

- **现象**：`mp3` 容器更新到最新 `jxxghp/moviepilot-v3:latest` 镜像并重启后，`P115StrmHelper` 加载失败：
  `cannot import name 'run_as_thread' from 'concurrenttools'`（加载器未返回匹配的插件类）。
- **不兼容起点**：`python-concurrenttools` **0.2.3 起移除了 `run_as_thread`**（0.2.2 及以前仍有，0.2.3 / 0.2.3.1 只剩 `run_in_thread`）。
  `P115StrmHelper 3.5.0` 锁定的 `p115client==0.0.9.7.8.3` 在 `p115client/tool/iterdir.py` 里仍是 `from concurrenttools import run_as_thread, conmap`；
  插件自带离线 wheels 配套的正是 `python_concurrenttools-0.1.9` + `python_download-0.0.4.1`。
  新镜像 venv 预装的是 `python-concurrenttools 0.2.3.1` + `python_download 0.0.4.2`；新镜像首次启动时 13 个缺失依赖批量安装因网络/代理超时失败，之后重启宿主判定「等待依赖=0」不再重试，版本错配留存。
- **修复**：
  1. **插件清单显式钉版（已实施）**：`plugins.v3/p115strmhelper/pyproject.toml` 的 `dependencies` 增加 `python-concurrenttools==0.1.9`、`python-download==0.0.4.1`（必须成对：`python-download 0.0.4.2` 要求 `python-concurrenttools>=0.2.3`）。宿主启动时 `find_missing()` 会发现已装版本不满足清单约束并自动安装，安装自动带插件 `wheels/` 目录 `--find-links`；启动安装发生在插件导入前，无需额外重启。注意宿主安装策略无离线兜底，网络/代理不可用时仍会安装失败。
  2. **容器内临时修复（已验证）**：用插件自带 wheel 离线装回匹配版本：
     `uv pip install --python /opt/venv/bin/python3 --offline --no-index --find-links /app/app/plugins/p115strmhelper/wheels python-concurrenttools==0.1.9 python-download==0.0.4.1`
     先 `touch /app/app/plugins/p115strmhelper/__init__.py` 热重载——**无效**：后端进程 `sys.modules` 已缓存旧 `concurrenttools`（0.2.3.1），插件重载不会重载第三方库；`docker restart mp3` 后生效：`加载插件：P115StrmHelper 版本：3.5.0` 正常。
  - 注意：容器内修复位于容器可写层，`docker restart` 保留；`docker compose up` 重建容器（换新镜像）会回到镜像自带 0.2.3.1，需依赖插件清单钉版自动安装（或重做上述步骤）。
- **作者侧兼容现状**：`p115client` 新版本（0.0.9.8.7.3 起）已改用 `run_in_thread`；待上游 `P115StrmHelper` 升级 `p115client` 依赖（或更新自带 wheels 为 concurrenttools 0.2.3+ 配套版本）后，**必须检查是否还需要强制指定版本**，不再需要时移除清单钉版两行、对应测试用例、`DEVELOPMENT.md` 说明及本条记录。

### 遗留

- NAS 上 UpdateWeChatIp（2.0.3）与 EpisodeFill（1.2.0）为市场安装副本，release 已发布（v2.0.4 / v1.5.0），需市场 UI 各点一次更新。
- ~~P115StrmHelper 与 `python-concurrenttools >= 0.2.3` 不兼容~~（2026-12-31 已解决：升级 `p115client` 到 `0.0.9.8.8.4` 并移除临时钉版，见 2026-12-31 条目）。

---

## 2026-12-25（Rsync115Sync 配置减负、健康自检与看板流转 · alpha）

**涉及插件：** Rsync115Sync（alpha，版本字段保持 1.1.3，未发市场）

- **配置页重构**：首屏收敛为「启用同步助手 + 映射卡片（备注/源/目标/场景预设三选一）+ .strm 生成方式 + 健康自检」；其余参数按六组 `v-show` 折叠详细设置（默认收起，保留 DOM 可搜索），每项配一句建议范围。映射场景仅映射 `cleanup_source`/`copy_sidecars` 两个开关、不落库存储字段，非标准组合显示禁用态「自定义」；`__uid` 在 addPair/loadConfig 生命周期维护并在提交前剥离。CD2 API 地址/Token 输入框不再受 `cd2_query_enabled` 折叠隐藏；移除「不依赖任何插件」误导标签与过期标签页文案。
- **只读健康自检**：新增 `health.py` 纯规则模块（预设/参数区间/互斥/Cron/路径重叠，零 `app.*` 依赖）；`cd2.py` 新增 `fetch_product_version`（GetRuntimeInfo 字段 2，失败回退 unknown）与 `match_mount_for_dest`（≥2 段后缀对齐、歧义不硬认）。后端 `POST /health_check`、`GET /health_summary`、`GET /events`；自检直调 cd2 底层只读方法，不写运行期缓存/退避；Token 三态且**换地址时不沿用已存 Token**、错误文本脱敏；固定 2 槽 daemon 文件探测池 + 10s 总预算 + 后端非阻塞单飞锁。保存预检仅严重项弹 persistent 对话框（返回修改/仍然保存走原快照/应用选中建议并保存不循环预检）；预检失败不保存。
- **事件流有界保留**：`events` 表新增 `idx_events_at`；`retire` 不再删除该 key 历史而补写 `done`；清理成功写 `cleaned`；`_add_ignore_rule` 单点写 `ignore`；`_note` 给 fail 事件带 reason detail。保留策略改为「每 key 最近 20 条 + 最长 30 天」（`prune_events`），并在 `_scheduled_sync` 每 24 小时节流裁剪，长运行实例也收敛。
- **看板**：顶部 7 张统计卡与多条并列横幅改为五段流转链路 + 自检摘要卡 + 分级异常汇总区；流转/异常点击按 `tabStateQuery` 过滤跳转（`fetchTabItems` 与 `goToPage` 共用 state 计算并清空未请求分页桶，failed 三子块 v-if 叠加过滤条件）；新增只读「最近动态」列表（首屏 20 条、加载更多、动作中文标签）。
- **存量缺陷修复**：`Page.vue` 补传存量媒体改用 POST `/backfill_scan`（原 GET 对 POST-only 端点必 405）；`/status` 增 `enabled`/`listen_transfer`；`webhookVisible` 增 rejected/unrecognized/route_failed；展示 `cd2_backoff_remaining`。
- **测试**：新增 `test_health_rules.py`、`test_health_api_and_events.py`、`test_backfill_scan_post_and_alerts.py`、`test_recent_events_ui.py`、`test_config_presets_and_groups.py`、`test_health_check_config_ui.py`、`test_dashboard_flow_and_health.py`；改写 `test_config_layout_no_overflow.py` 两条与 `test_sidecar_copy_config_ui.py` 一条；`test_ledger_store.py`/`test_ledger_mapping.py` 改可无宿主加载并更新保留契约。全量 `--noconftest` 失败集合为基线子集（`comm -13 base new` 为空）。

---

## 2026-12-25（Rsync115Sync 目录映射 Tab 与 CD2 1.2.x 适配 v1.1.3）

**涉及插件：** Rsync115Sync

- **版本与发布**：五处版本字段统一升至 `1.1.3`（`plugin_version`、`package.json`、`Config.vue` 徽标、索引 `version` 与新增 `history.v1.1.3`），`history` 由低版本保留并新键置顶，发布到市场并生成 `Rsync115Sync_v1.1.3` Release。
- **汇总内容**：把 1.1.2 之后的四项 alpha 改动正式发版：① 配置页「同步目录映射对」改为 `v-tabs` + `v-window`（Tab + 左右滑动），Tab 名取「任务备注名称」（空则回退「映射任务 #N」），PC 端常显左右箭头、手机端隐藏箭头直接滑动，修复 `v-window-item` 缺 `:value` 导致的卡片不联动；② 适配 CloudDrive2 1.2.x 分页查询 `GetUploadFileList`（1.2.0 起不支持 `getAll`），兼容旧版回退。
- **NAS 前置验证**：NAS 的 CD2 已由 1.1.2 手动升级至 1.2.5（`clouddrive v1.2.5 build 26-12-23 02:35:30`），插件分页逻辑在 1.2.5 上实测通过：真实 16.5 GB 批次中正确识别仍在 CD2 队列的 5 个文件为「排队中」并豁免误判。

---

## 2026-12-25（Rsync115Sync 适配 CD2 1.2.x 分页查询 · alpha）

**涉及插件：** Rsync115Sync

- **问题**：CloudDrive2 1.2.0 起 `GetUploadFileListRequest.getAll` 官方标注「当前不支持此选项，请使用分页方式」。插件仍发 `getAll=true`，升级到 1.2.x 后拿不到完整上传队列（可能为空），导致「CD2 上传中」保护静默失效：正在传的文件可能被误判疑似或被「删旧重传」删掉。
- **方案**：`cd2.py` 改为固定分页拉取（`itemsPerPage=500` + `pageNumber` 从 0 递增），按 `totalCount` 判断收齐、空页/短页兜底、重复页防死循环、上限 `MAX_UPLOAD_ITEMS` 与 `MAX_UPLOAD_PAGES`；第 0 页直接为空时回退一次旧 `getAll=true` 兼容 1.1.x，回退失败静默忽略保持空队列语义。`GetMountPoints` 与 `UploadFileInfo` 字段号经 1.2.x proto 核对无变化。
- **alpha 约定**：版本保持 `1.1.2` 不动，不发市场；本次仅后端改动，前端 `dist/` 无需重建。
- **测试**：`test_cd2_query.py` 新增 6 条分页/兼容/防死循环测试（36 条通过）；无后端全量失败集合与基线一致。

---

## 2026-12-25（Rsync115Sync 目录映射改 Tab + 左右滑动 · alpha）

**涉及插件：** Rsync115Sync

- **问题**：配置页「同步目录映射对」所有映射卡片纵向平铺，映射多时页面很长、手机上要长滚动才能看到后面的映射。
- **方案**：映射列表改为 `v-tabs` 顶部 Tab 条（映射任务 #N）+ `v-window` 左右滑动切换，一次只显示一个映射卡片、内容占满全宽；添加后自动切到新映射，删除后落到相邻项，删空回空态提示；字段与状态提示、保存语义完全不变。active Tab 仅内存态，刷新回到第 1 个映射。
- **alpha 约定**：版本保持 `1.1.2` 不动，不发市场、不部署 NAS；Vue 产物 `dist/` 照常重建。
- **测试**：`test_strm_generator_choice.py` 新增 3 条 Tab 结构静态断言（共 18 条通过）；既有 29 条映射区静态断言全部通过；无后端全量失败集合与基线一致、通过数 320→323；`pnpm build`、CSS 门禁、版本门禁通过。

---

## 2026-12-25（Rsync115Sync .strm 生成方式选择与体验优化 v1.1.2）

**涉及插件：** Rsync115Sync

- 将 alpha 测试的两批改动合并为正式版 v1.1.2：
  - 新增 `.strm` 生成方式选择（`strm_generator`：p115 / external）：选 external（如 LitePan）时 `_helper_health` / `_helper_health_check` / `_strm_helper_ready` / `_api_strm_generate` 短路，不检测助手、不弹助手告警、隐藏补生成按钮；关闭 `strm_check_enabled` 时成功文件直接落 `done`，遗留观察条目由 `_retire_strm_watch_if_disabled` 结清（清理闸门仍要求 `.strm` 存在）；自包含方法零助手引用，`test_helper_dependency_boundary.py` 契约保持；
  - 修复 `cd2.parse_upload_list` 将缺失 `statusEnum`（proto3 默认 0 省略编码，`WaitingforPreprocessing` 阶段）解析为 -1、脱离 `IN_FLIGHT_STATUSES` 的问题，缺省改为 `STATUS_WAITFOR_PREPROCESSING`；
  - 保存提示 Teleport 到 body 固定悬浮在视口顶部居中；移动端列表文件名换行完整显示。
- **版本更新**：`1.1.1` → `1.1.2`，五处版本字段与索引 `history` 对齐，重建前端 `dist/`。
- **测试**：新增 `test_strm_generator_choice.py`（15 条）、CD2 状态解析 3 条及前端静态断言；无后端测试失败集合与基线一致；`compileall`、联邦 CSS 门禁、严格版本门禁通过。

---

## 2026-12-25（Rsync115Sync 保存提示悬浮与移动端列表换行 · alpha）

**涉及插件：** Rsync115Sync

- **问题**：保存成功提示在表单顶部，滚到下方保存后看不到；手机端列表文件名被单行截断，剧集无法辨认。
- **方案**：保存/失败提示 Teleport 到 body 并用 fixed 定位在视口顶部居中；列表标题改用 `.list-row-title`，桌面端保留省略、窄屏任意字符换行完整显示。
- **alpha 约定**：版本字段保持 `1.1.1` 不动，不占版本号、不触发 `Plugin Release`；Vue 模式 `dist/` 照常重建。
- **测试**：新增/更新前端静态断言，39 条无后端测试通过；CSS 门禁通过。

---

## 2026-12-24（Rsync115Sync 共用 strm 目录复制修复 v1.1.1）

**涉及插件：** Rsync115Sync

- **问题**：电视剧/电影与中转映射共用 strm 目录，勾选「复制刮削伴生文件到 strm 目录」后被重叠护栏拦截，不会复制。
- **方案**：后端与配置页的 strm 目录重叠判断仅在对方映射也开启复制时视为冲突；其它重叠护栏保持不变。
- **测试**：新增共用 strm 目录且对方未开启复制的通过用例，37 条无后端测试通过。
- **版本更新**：`1.1.0` → `1.1.1`，五处版本字段与索引 history 对齐，重建前端产物。

---

## 2026-12-24（Rsync115Sync 复制刮削伴生文件到 strm 目录 v1.1.0）

**分支：** `feat/rsync115sync-sidecar-copy`
**涉及插件：** Rsync115Sync

- **问题**：9KG 刮削产生的图片、nfo、字幕靠 NAS 每天 00:28 的 `sync_all.sh` 复制到 strm 目录供 Emby 读取，脚本与定时任务独立、滞后最长一天。
- **方案**：按映射开关 + 全局扩展名（默认 `jpg,png,nfo,srt,ass,ssa`），复用源端扫描同一趟遍历与 `_ingest_stamp`；首次当天 0 点基线、独立游标失败不推进、原子复制保留 mtime、大小+mtime 跳过、只增改不删除、路径重叠/忽略/junk/符号链接/`strm` 扩展名护栏。替代脚本由用户手动停用。
- **测试**：新增 `test_sidecar_copy.py`、`test_sidecar_copy_scan.py`（自带桩宿主）、`test_sidecar_copy_config_ui.py`。
- **版本更新**：`1.0.1` → `1.1.0`，五处版本字段与索引 `history` 对齐，重建前端产物。
- **真机验证**：2026-12-24 18:40 首轮复制 16 个（跳过 4 个已由旧脚本复制的文件），18:50 增量复制 4 个（新入库的 FSDSS-259 伴生文件），落盘权限与 mtime 正常，无失败；已正式发布到市场并部署 NAS。

---

## 2026-12-24（Rsync115Sync 性能优化 v1.0.1）

**涉及插件：** Rsync115Sync

- **问题**：看板轮询对冷却队列逐条 stat 源目录；待清理列表与后台清理扫描逐文件做 `realpath` 越界检查，大库/网络挂载下开销明显。
- **方案**：队列存在性检查加 60 秒展示层 TTL 缓存；清理扫描改用 `os.scandir` 递归（新增 `tree_walk.py`），去掉逐文件 `realpath`，预计算映射级 `.strm` 路径；判定语义与旧实现保持一致，删除阶段护栏保留。
- **测试**：新增 `test_queue_exists_cache.py`（4 条）与 `test_tree_walk.py`（7 条），均可在无后端环境下运行。
- **版本更新**：`1.0.0` → `1.0.1`，重建前端产物。

---

## 2026-12-21（Rsync115Sync 看板待清理列表 v1.0.0）

**分支：** `feat/rsync115sync-pending-cleanup-list`
**涉及插件：** Rsync115Sync

- **问题**：清理功能上线后，`.strm` 已生成的文件还要经过静默期和下一轮清理扫描才会删除，看板上看不到哪些文件正在等待清理、还要等多久。
- **方案**：新增只读端点 `/pending_cleanup`，复用清理判定实时推导每个已确认视频的等待状态与阻塞原因；看板新增独立「待清理」标签，服务端分页、只读无操作按钮，只在进入标签或手动刷新时取数。
- **一致性**：`_scan_cleanup_pair()` 由清理扫描与待清理列表共用；外层闸门（节流、同步中、删旧重传窗口、锁占用、路径重叠）映射为 `blocked:<reason>`；入口不写台账、不落盘、不抢占执行锁。
- **版本更新**：`0.9.1` → `1.0.0`。

---

## 2026-12-21（Rsync115Sync 0 字节源文件不入队 v0.9.1）

**分支：** `main`
**涉及插件：** Rsync115Sync

- **问题**：启用本地中转库后实测发现，下载尚未完成时整理工具先把一个 0 字节的同名文件整理进了中转库。插件把它加入冷却队列；若不在到期前处理，冷却到期后同步会以大小不同为由，把云端 1.56 GB 的正常文件覆盖成 0 字节。
- **修法**：入队时跳过 0 字节文件并记一条日志。不做永久忽略——文件内容补齐后 ctime 刷新，下一次扫描会重新发现并入队。
- **版本更新**：`0.9.0` → `0.9.1`。

---

## 2026-12-20（Rsync115Sync 本地中转库确认后清理源文件 v0.9.0）

**分支：** `feat/rsync115sync-cleanup-verified-sources`
**涉及插件：** Rsync115Sync

- **问题**：MoviePilot 监听目录直接整理到 `/CloudNAS/115` 时，复制到 CD2 挂载点后即删除源文件；CD2 真正上传失败留下的 `..` 残留无法重传，插件也不覆盖该路径。
- **方案**：监听目录整理目标改为本地中转库，插件把中转库同步到 115；映射级 `cleanup_source` 开关在 strm 确认上传成功后按目录清理源文件与空目录。
- **安全护栏**：目录级确认（直接视频或子树视频）、缺 strm/忽略/冷却/补传/失败/疑似/观察中跳过、`max(mtime, ctime)` 静默期、删旧重传窗口与执行锁、dest/strm_dir/src 重叠与多映射 src 重叠拒绝、路径归属校验。
- **界面与文档**：配置页映射卡片新增开关与四态提示；USAGE/README/DEVELOPMENT 补充中转库配置与边界说明。
- **版本更新**：`0.8.8` → `0.9.0`。

---

## 2026-11-18（Rsync115Sync 看板真实后端分页与首页/末页/跳转改造 v0.8.8）

**分支：** `main`
**涉及插件：** Rsync115Sync

- **真实后端分页**：`store.py` 新增 `count_candidate_split`、`count_where`、`query_where`，`__init__.py` 的 `_api_get_items` 与 `_api_get_ignored` 支持 `page` + `page_size=30` 的 SQL `LIMIT/OFFSET` 与切片分页，按当前激活标签页按需拉取，并保持 `page_size=0` 向后兼容；`_api_get_status` 补充 `ignored_total`。
- **全量操作兜底**：`strm_ops.py` 的 `_api_strm_check`、`_api_strm_generate`、`_api_strm_retry` 支持 `all: true` 参数，避免分页后“全部检查 / 先尝试生成 / 全部删旧重传”遗漏非当前页条目。
- **前端分页条与状态修复**：`Page.vue` 每页改为 30 条，修复 `strmPaged` 分页条此前误绑 `paged` 的问题，5 个列表分页条均补齐「首页」「末页」「跳至 N 页 [跳转]」控件；跨页勾选保留 `selectedStateMap` 以便准确分流 `strm_retry` 与 `sync_item`。
- **版本更新**：`0.8.7` → `0.8.8`。

---

## 2026-11-14（DynamicWeChat 收敛：审查修复与状态谱系）

**分支：** `main`
**涉及插件：** DynamicWeChat
**类型：** 全量审查 + 集中修复（v3.1.7 → v3.3.3）

### 从「更新插件 Cookie 就失效」追到一条问题谱系

用户报告「每次更新插件后 Cookie 都失效」。表面看是更新引起，实际是**每次更新
都触发一次重载**，而重载时本地备份恰好是空的。往下追，连续暴露出 7 个形态不同、
成因相同的缺陷：

| 版本 | 形态 | 表现 |
|---|---|---|
| 3.1.7 | 漏写 | DDNS 分支成功不写 IP 检测状态，旧「失败」永不清除 |
| 3.1.9 | 假成功 | 无 Cookie 可校验却打「保活成功」，页面永远「还没跑过第一轮」 |
| 3.2.0 | 截断式写 | `open(w)` 先清空，异常留 0 字节；重载从空文件恢复 |
| 3.2.1 | 提前 return | `_stopping` 永久 True，所有后台任务启动即被取消 |
| 3.3.0 | 失败不写回 | `ChangeIP` 失败只设 `_ip_changed`，页面永远「IP 检测正常」 |
| 3.3.0 | 异常不更新 | 外层 `except` 只记日志，浏览器连续失败时仍显示「正常」 |
| 3.3.3 | 条件写入 | 「没有可校验的 Cookie」只在 note 为空时写→写下一次后永不过期 |

**共同判据**（可直接用于任何插件自查）：

1. 每个状态字段，**每条执行路径**（成功/失败/异常/无结论）都必须写一次。
2. 写入**不得带「仅当为空时」的条件**——那是制造陈旧状态的捷径。
3. 成功日志要由「真正做过那件事」的变量守卫（`cookie_used`），
   不能由「配置上看起来应该成功」的变量守卫（`_cookie_valid` 的初值）。
4. 持久化必须原子写；0 字节文件比没有文件更糟。
5. 宿主返回 None 的接口（`post_message`）不得当作成功。

### 3.3.0：全量审查一次修掉 14 项

审查覆盖状态记录、并发与生命周期、Cookie 路径、异常吞掉、配置读写一致性。
除上表两条外，最要紧的三条「假成功」：

- 三态 `None`（无结论）被当成 Cookie 失效 → 一次 15 秒超时就误报并清 Cookie
- `post_message` 无返回却被计为「发送成功」，且闩锁永久抑制重试
- 固定可信IP 不校验 IPv4 → 企微拒绝整份列表，代码却报「修改成功」

其余：二维码推送同步有效期（详情页终于能渲染图）、切换 CookieCloud 开关即时
生效、扫码任务互斥、验证码失败后清理、`settings.json` 原子写 + 损坏备份、
`stop_service` 总预算不阻塞宿主、CookieCloud 客户端重建免重启。

### 3.3.1 / 3.3.2 / 3.3.3：三处收尾

- **3.3.1**：「立即检测」按钮与配置页「立即检测一次」职责重复，且检测要开浏览器、
  要等——改为纯取快照的「刷新」，触发检测交还配置页。
- **3.3.2**：刷新按钮报「无效响应」。根因是插件 API 的响应形状是**宿主合同**：
  `events.click.api` 走宿主普通数据客户端，严格校验 `success/message/data`，
  端点必须显式声明 `response_model = schemas.Response[T]`。裸 dict 缺 `message`
  会被判无效。
- **3.3.3**：登录成功后仍显示「没有可校验的 Cookie」——该 note 带
  `and not self._last_keepalive_note` 守卫，写下一次就永不过期。

### 交付状态

v3.3.3，测试 81 项全绿，NAS 已部署（`4a6429d`），用户真机确认无问题。
完整总结见 `plugins.v3/dynamicwechat/DELIVERY_SUMMARY.md`。

---

## 2026-11-12（DynamicWeChat DDNS 分支状态漏写）

**分支：** `main`
**涉及插件：** DynamicWeChat
**类型：** 缺陷修复（陈旧状态）

### v3.1.6 → v3.1.7

用户面板：Cookie「有效·已保活 9小时50分」，IP 检测却显示「失败 · Cookie已失效，
本轮未检测IP」；同页 DDNS 行显示正常。矛盾挂了 9 个多小时。

#### 根因

`CheckIP` 三个来源分支里，**DDNS 的成功路径漏写状态**——Cookie 失效期间的失败
记录没有任何代码路径会覆盖它。3.1.1 修过 keepalive 的同类问题，但没有横向对照
三个 IP 分支，同一模式在第三处出现时漏掉了。

#### 教训

「每个成功路径都要写状态」这类约定，修一处时必须**枚举全部同类路径**逐一核对，
而不是只验证眼前这一处。

---

## 2026-11-11（Rsync115Sync 疑似条目标注 CD2 失败）

**分支：** `main`
**涉及插件：** Rsync115Sync
**类型：** 可用性改进（补信息，不改判定）

### v0.8.5 → v0.8.6

用户报「疑似异常待处理」，并指出该文件在 CD2 上传列表里状态异常。真机查 CD2：

```
status = 10 (FATAL_ERROR), transfered = 0, size = 6.3 GB
```

插件判定正确，但用户无从知道「它不是慢，是 CD2 传失败了」——此前「在传」与
「失败」在插件侧都折叠成同一句「疑似上传异常」。

#### 关键取舍

**只解释、不豁免**：`IN_FLIGHT_STATUSES` 保持不含 ERROR/FATAL_ERROR。把它们
算成在传会让真故障永久消失，这正是 `should_suppress` 注释里写明的红线。
新增独立的 `CD2_FAILED_STATUSES` 只用于生成说明文案。

通知与看板共用 `_cd2_failed_for` 一份结果；查不到时什么都不显示（行为不变）。

---

## 2026-11-11（DynamicWeChat 详情页 chip 化）

**分支：** `main`
**涉及插件：** DynamicWeChat
**类型：** 视觉重构

### 动态企微可信IP v3.1.5 → v3.1.6 —— 大色块横幅换成 VChip + VTable

用户仍不满意详情页设计。双通道评审（设计总监 + 机械核查）拿到量化病根：
**5 种底色上白字对比度 1.92～4.00:1，全部低于 WCAG AA**；典型态 6 条彩条占屏 41%，
最坏态 9 条占 108%；穷举 172 万状态组合，5 色可同页共存。「一切都在喊等于没人在喊」
——告警通胀不是文案问题，是色彩面积问题。

#### 修法

换到宿主原生状态语言（updatewechatip/courseorganizer 已验证）：VChip 徽章
（tonal 主题色）+ VTable 键值表（标签列常驻锚点、数值独立成格、mono 字体）+
卡头摘要行。橙/黄合并为 warning；Cookie 失效一处用 flat 保持唯一警报地位；
四态文案精简（【】删除，chip 承担强调）。**语义与判定零改动**，`_page_snapshot`
零改动。

形状测试 walker 增收 VChip/td/span；新增「不得再有硬编码 hex / _banner」断言。

---

## 2026-11-11（DynamicWeChat 修复 CookieCloud 覆盖写入）

**分支：** `main`
**涉及插件：** DynamicWeChat
**类型：** 严重缺陷修复（数据破坏）

### 动态企微可信IP v3.1.4 → v3.1.5

用户报告「开了 CookieCloud，重启插件后 Cookie 仍然失效」。猜测是别的浏览器配的
CookieCloud 覆盖了它——**方向错了，是插件自己覆盖了 CookieCloud。**

#### 根因（真机解密证实）

解密容器内 CookieCloud 文件，`work.weixin.qq.com` 只剩 2 个边缘 cookie
（`wwrtx.c_gdpr`、`ww_lang`），登录凭证 `wwrtx.sid` 不见了。而 `update_cookie`
的实现是「只上传企微域 + `/update` 整体替换语义」——新版宿主该文件里有 700 个
域名，**那次写入等于把另外 699 个站点的 Cookie 全删了**。

#### 修法

读全量 → 只替换企微域 → 写回；拿不到全量时拒绝写入；写后回读校验 `wwrtx.sid`；
新增本地 `cookie.json` 落盘兜底，读取顺序改为 内存 → 落盘 → 云端。

#### 代价与遗留

被清空的站点 Cookie 需要用户重新同步一次（MP 的站点同步会补回）。另外这次事故
暴露了一个更普遍的问题：**任何「只写自己那部分」的 CookieCloud 客户端都必须先读
全量**——`/update` 不是 upsert。

---

## 2026-11-11（DynamicWeChat 详情页卡片化）

**分支：** `main`
**涉及插件：** DynamicWeChat
**类型：** 详情页布局重设计

### 动态企微可信IP v3.1.3 → v3.1.4

配置页卡片化（3.1.2）之后用户要求详情页同样处理。`get_page` 重写为三张 VCard
（运行状态 / IP 来源 / 扫码登录），与配置页 `_card` 同构。

本轮刻意的克制：**状态条文案、四态语义、配色一个字没动**——3.1.1 评审已把状态
打磨到位，这轮只解决「彩条竖排成墙、没有扫描锚点」的布局问题。新增的唯一内容
是「当前模式 + 当前可信IP」汇总行（多WAN > DDNS > 公网探测，与 CheckIP 实际
优先级一致）。

教训延续：又一个 heredoc 定位 bug（边界表达式写错触发 StopIteration），好在
脚本在写文件前就崩了，文件未损坏。定位逻辑保持「找下一个 def 边界」而非手工
算行号。

---

## 2026-11-11（DynamicWeChat 多DDNS域名与布局调整）

**分支：** `main`
**涉及插件：** DynamicWeChat
**类型：** 功能增强 + 布局微调

### 动态企微可信IP v3.1.2 → v3.1.3

三条用户反馈：固定可信IP 放在高级卡不合理；DDNS 只能填一个域名；多WAN 开关与数量框
6+6 并排挤压。

#### 关键决定

**多域名语义选了「全部都解析、合并成多 IP」**（用户拍板），不是「第一个成功者胜」。
理由：多线路场景要把每个出口 IP 都写进可信白名单，只填第一个会让另一条线路失效。

实现上新增 `resolve_domains()` 纯解析函数，`CheckIP` 与 `click_app_management_buttons`
两个消费点都改用它。**全部域名失败时不静默回退到其他来源**——宁可这轮不改 IP，也不写错。

其余两条是布局：pinned 移入 IP 来源卡（副标题区分「检测来源只取一个」与「固定项始终保留」），
多WAN 行改 4/8 列。

测试 36→40 项。

---

## 2026-11-11（DynamicWeChat 卡片式配置页）

**分支：** `main`
**涉及插件：** DynamicWeChat
**类型：** 配置页布局重设计

### 动态企微可信IP v3.1.1 → v3.1.2 —— VCard 卡片分区

用户对 3.1.1 配置页提出四点：开关行拥挤、分区层级弱、想要卡片分组、扫码流程绕。
`get_form` 重写为五张 VCard（基础/扫码登录/IP来源/通知/高级），每卡「标题 +
一句副标题 + 字段行」。

关键取舍：**扫码登录从基础区独立成卡**——它是首次使用的第二个动作，混在开关
行里让「扫码」看起来像个设置项；触发器说明（「保存后执行一次并自动复位」）
从开关 label 移到卡内独立 alert，开关行恢复短标签。

过程教训：用 shell heredoc 做大段源码替换时 `\n` 被转义成字面量把文件写坏，
`git checkout` 恢复后改用临时文件 + Python 定位替换。**大段替换不要经过 shell
字符串。**

---

## 2026-11-11（DynamicWeChat 评审修复）

**分支：** `main`
**涉及插件：** DynamicWeChat
**类型：** 页面细节修复（评审驱动）

### 动态企微可信IP v3.1.0 → v3.1.1 —— 双通道设计评审抓出「照指引操作必然失败」

用 impeccable critique 对 v3.1.0 页面做了一次双通道评审（独立设计评审 + 机械
事实核查并行、互不可见）。总分 25/40，失分集中在配置页。机械核查给出三个
主观评审抓不到的硬事实：`ddns_ok` 是 7 组状态里唯一只有 1 个渲染分支的；
`_page_snapshot` 有 14 个 key 设而未用；颜色/端点/文案红线零违规。

#### 最有价值的发现

**P0：占位符演示被禁止的值**。label 写「不要填 100000x 开头」，placeholder 却
是 `如 1000002,1000003`——运行期校验精确拒绝这种格式且只写 logger；叠加顶部
绿条（判据只是字段非空），新用户照指引填完会看到绿色「后台任务运行中」而实际
什么都没发生。**照页面指引操作必然失败**是最坏的设计缺陷，修复只值一行
placeholder 加一条站内提示。

#### 根因

占位符写于功能命名阶段（拿真实旧值当示例），后期加了校验却没回头校对文案；
绿条的信息源选了「配置意图」而非「实际结果」——两者在静默失败场景下恰好相反。

#### 修法（用户拍板：先修静默失败链，全部问题都修，死字段补渲染）

- 占位符改真实格式 + 100000x 命中发站内提示
- 顶部绿条绑定 `keepalive_ok`（校验失败→红条；没跑过→灰条）
- keepalive `ok=None` 区分「无结论（note 非空→橙条）」与「没跑过（灰条）」
  ——此前网络故障显示成还没跑过，用户在错误方向重试
- 配置页四区加区标题条（上轮四区只存在于注释）；一次性开关声明自动复位
- 详情页补 DDNS 正常态、pinned 格式错误/正常态（消费死字段）
- 二维码黄条拆两态 + 全部补「请刷新本页」（快照渲染的盲等问题）

#### 测试

形状测试 30→36 项，新增 6 条评审回归（含「校验失败时不得出现『后台任务运行中』」）。

### 遗留

「立即扫码」按钮、验证码页面输入、`cookie_header` 输入框维持另起一轮的决定；
未消费的 11 个快照字段保留（对应状态配置页已表达，详情页重复展示违反
单一信息源）。

---

## 2026-11-10（DynamicWeChat 页面重设计）

---

## 2026-11-10（DynamicWeChat 页面重设计）

**分支：** `main`
**涉及插件：** DynamicWeChat
**类型：** 页面重设计（后台逻辑不变）

### 动态企微可信IP v3.0.2 → v3.1.0 —— 让「代码里知道的状态」变成「页面上看得见的状态」

用户认为详情页与配置页设计不合理。需求分析逐条对照 `Plugin_Dev_Workflow.md`
找到 11 个问题（P1–P11，规格见插件目录 `REDESIGN_REQUIREMENTS.md`），其中三个
最重：

- **Cookie 失效红条在最需要它的时候消失**：红条 gated 在 `_is_special_upload`
  上，而该标志恰在 Cookie 失效后被重置——「提示嵌在被推到极端就消失的条件下」
  的工作流 §1.5 反例。
- **「IP变动后通知」开关看起来开了、保存后没了**：未配第三方 Token 时开关
  不渲染且 init_plugin 静默复位，违反缺前置态必须可见。
- **通知 Token placeholder 教用户填无效内容**：写着支持「微信、AnPush」，
  但渠道识别根本不认这两个。

#### 根因

页面是先写代码、后想界面的产物：信息层级跟着实现变量走，而不是跟着用户
决策走。后端已区分的登录三态、两个独立循环、验证码等待、通道识别结果全部
只在日志里。

#### 修法（用户拍板两项：验证码只做状态可见、魔法语法拆字段）

- 新增只读 `_page_snapshot()`，`get_page` 改纯渲染（修掉渲染中写
  `_qr_code_image = None` 的副作用）；详情页新增插件状态/Cookie 登录态/
  保活循环/IP 检测循环/验证码等待五组状态条，二维码三态分离。
- 配置页按「基础/IP来源/通知/高级」四区重排；`await_ip` 恒显示+缺前置橙色
  警示；测试按钮移入通知区；placeholder 修正为真实渠道；`||wanN` 与
  `ids||url1,url2` 拆成独立字段并做幂等迁移。

#### 页面形状测试抓出的设计漏洞（值得记）

初版快照用 `_is_special_upload` 判「曾经登录过」，形状测试立刻失败：
登录过但 Cookie 失效会被误判为「从未登录」。修正为三条件或
（`_is_special_upload or _saved_cookie or _cookie_lifetime>0`）。
单标志表达不了「曾经登录」——测试先于真机抓到。

### 遗留

- 真机验证清单见 `plugins.v3/dynamicwechat/DEVELOPMENT.md` 3.1.0 节末尾。
- 验证码页面输入、「立即扫码/立即检测」按钮属交互升级，与两个既有缺陷修复
  一样另起一轮。

---

## 2026-11-10（DynamicWeChat V3 迁移）

**分支：** `main`
**涉及插件：** DynamicWeChat
**类型：** 代际迁移（功能不变）

### 动态企微可信IP 3.0.2 —— 把「放错目录的 V3」正式迁到 V3

fork 侧的 v3.0.0–3.0.2（通知系统重构、固定可信IP、合入上游 DDNS 域名模式与
2.1.9 Cookie 校验）从一开始就是**为 V3 准备的版本号**，只是被叠加到了
`plugins.v2/dynamicwechat/`。所以本轮不是「V2 上再跳一次主版本」，而是：

- **V2 目录回滚上游 2.1.9**：`plugins.v2/dynamicwechat/` 两个源文件与
  `package.v2.json` 条目整体还原到 `upstream/main`（V1 的 `package.json` 同理），
  fork 侧的 3.x 工作不再留一份在旧代，从根上消掉同步上游时的双改冲突面；
- **V3 接 3.0.2**：`plugins.v3/dynamicwechat/` 承载全部 3.x 功能，索引版本
  3.0.2、history 保留 v3.0.2/3.0.1/3.0.0。相对 V2 的 2.1.9 正好是主版本跃迁
  —— `_check_v3_release_contract` 按 `package.v2.json` 算出 expected_major=3，
  4.0.0 反而会被门禁拒绝。曾按「V2 3.0.2 → V3 4.0.0」做过一版，方向错在
  把代际和版本号当成两件事，已纠正。

**功能与 UI 不变**，只做合同变更。

#### 迁移前先钉死的事实

全部逐条取自 `jxxghp/MoviePilot` v3 分支源码，没有猜（完整对照表见插件目录
`DEVELOPMENT.md`）：`app.sdk.events` 导出 `eventmanager/Event`；`EventType` 不在
SDK 里、官方插件从 `app.schemas.types` 取；`NotificationType` 已删、compat 别名
指向 `MessageType`（`Plugin` 成员在）；`CookieCloudHelper` 物理位置
`app.adapters.external.cookiecloud`（`app.helper.cookiecloud` 仅是兼容别名）；
`_PluginBase` 从 `app.sdk.plugin` 取；`cloakbrowser` 0.7.2 是纯 Python wheel。

#### 关键决定

- **不顺带修 bug**：`ChangeIP` 二维码分支未置 `_cookie_valid=False`、
  `_push_qr_code_async` 的 `if self._my_send:` 守卫挡住 MP 内置通知用户的
  二维码推送——两个已知缺陷都记录在 `DEVELOPMENT.md` 待办，迁移 diff 保持纯合同变更。
- **不换浏览器栈**：否决了改用 `app.sdk.browser` 的方案，CloakBrowser 的反爬
  指纹是登录流程的核心，换栈等于重写而非迁移。
- **V1/V2 回到上游原样**（2.1.9 / 1.7.3），仅索引加 `"v3": false` 阻断 V3
  回退；`src/UpdateHelp.py` 死代码随 V2 上游原样保留，V3 目录不含它。

#### 测试

`tests/v3/dynamicwechat/test_v3_contract.py` 19 项全部 `--noconftest` 可跑：
AST 静态扫描禁旧前缀导入、SDK 导入必需项、改名符号禁用、版本三元组、索引
`v3: false`、pyproject 合同，加上 `MySender`/`IpLocationParser`/`JsonFieldManager`
纯逻辑。过程中一处测试断言写反：`add_ips` 实际语义是**新 IP 在前**（`new + current`），
这是 V2 以来的既有行为，按实际行为修正测试而非改代码。

#### 遗留

- `scripts/check_v3_imports.py` 需要宿主后端，本机跑不了；其口径由合同测试的
  同前缀静态检查等效覆盖，真机仍应跑一次。
- 真机验证清单（加载日志版本号、DEBUG 下无旧导入告警、保活/检测各一轮）见
  `plugins.v3/dynamicwechat/DEVELOPMENT.md`。
- `UpdateWeChatIp`（书小白版，直接调接口）未迁移，它依赖宿主消息能力接口，
  适配面更大，另起一轮。

---

## 2026-11-10

**分支：** `main`
**涉及插件：** Rsync115Sync
**类型：** 缺陷修复（静默漏传）

### Rsync115Sync v0.5.10 —— 源端游标按 mtime 判据导致「永久静默漏扫」

用户问：「这两处都有媒体，但实际生成的 strm 只有 6 个，是什么问题呢，重启插件数据丢失？」
紧接着补充了一个自己的猜测：「我发现是115上没有这些文件，是因为cd2没上传？」

后者很接近真因，但方向刚好相反 —— **CD2 没有失败，是它从来没有东西可传。**

#### 现象

某季 22 集，只有 6 集有 strm。缺的 14 集在系统里**没有任何痕迹**：
台账 0 条、无告警、插件日志里连文件名都没出现过。

#### 根因（用 ctime 与日志双向证实）

`stat` 显示这 20 个 mkv 的 `nlink` 都是 2 —— 是硬链接，而硬链接会**保留源端 mtime**：

| | mtime（被保留） | ctime（真实落地） | 有 strm |
|---|---|---|---|
| 6 集 | 09:25–09:34 | 09:26–09:38 | ✅ |
| 14 集 | 09:32–09:36 | **09:45–09:58** | ❌ |

扫描判据是 `getmtime > 游标`，而游标每轮推进到 `now_ts`。
日志把因果钉死：

```
09:30:02 游标=09:20:00 候选=23 → 入队 3（ctime 09:26–09:29）
09:42:37 游标=09:30:00 候选=7  → 入队 3（ctime 09:38）
（游标此后 = 09:42:37+，而 14 个文件的 mtime 是 09:32–09:36，永远落在窗口外）
```

**验证补充**：直接查 CD2 挂载点，mkv 恰好也是那 6 集；日志中去重 S04 集号，
同样只有那 6 集。所以 CD2 上传队列是空的 —— 那是**正确**的，不是故障。

「重启丢数据」也不成立：重启发生在次日，文件落地早了一天，而 6 个 strm 的
时间戳都在重启之后。

#### 为什么值得记

1. **症状与根因距离极远**：用户能观察到的只有「strm 少了几个」，而真因是
   文件系统层面的 mtime/ctime 语义差异。中间隔了队列、游标、上传、CD2、strm 五层。
2. **完全静默**：没有一条日志、没有一条告警。若不是用户逐个目录对账，永远发现不了。
3. **不是边缘情况**：qBittorrent 做种硬链接、`cp -p`、`rsync -t`、
   Trash/Link 类工具都会保留 mtime。媒体入库几乎必然经过其中一种。
4. **它解释了一个更广的问题**：任何走「硬链接 + 保留时间戳」入库的媒体都可能中招，
   而不止这一季。

#### 做法

- 判据改为 `max(mtime, ctime)`（ctime 无法被拷贝保留）。
- **冷却基准保持 mtime**：ctime 回答「何时出现」，mtime 回答「何时写完」，
  用错哪个都会产生一类静默错误。
- 重叠窗口保留（它负责同秒批量落盘，与本缺陷是两件事）。
- 新增**定向补传**：`path_filter` 参数让补传可以只处理某一季。历史漏掉的文件
  不会因修好判据而自动回来，补传是唯一补救路径；而原来只能全量补传。

#### 测试

11 条新用例，其中 9 条已用修复前的代码验证会失败。含两条「接入点」断言
（函数写对但没被调用 = 没修）。

#### 一个只有真机才抓得到的缺陷

定向补传做完、单测全绿之后，对着 NAS 实际打了一次请求：

```
POST /backfill_scan {"filter": "天蝎 (2014) .../Season 04"}
→ {"success": true, "data": {"count": 20, "filter": "", ...}}   ← filter 是空的
```

`/backfill_scan` 原本注册成 **GET**，而它从 `body: Optional[Dict]` 读参数 ——
FastAPI 不会把 query string 塞进 body 形参。于是筛选被静默丢弃，
HTTP 200、`success: true`，**看起来完全正常**。

签名合法、逻辑正确、5 条单测全过 —— 静态检查没有任何信号。
改成 POST 后同一请求立刻返回 `count=20` 且样例正确。

已加 `test_scan_endpoint_is_post_not_get`。这条经验的普适形式：
**「参数传进去了吗」不是靠读代码能确认的事**，它取决于框架如何绑定，
只能打一次真实请求看返回。

### Rsync115Sync v0.7.0 —— 失败清单只剩一份，忽略只剩规则（精简阶段 1）

用户要求「完成剩下的阶段，做好代码 Review 和功能测试」。阶段 1 收敛的是
**失败态**：同一件事此前有两份清单、两条相反的结算语义。

- **症状**：传不上去的文件，有时每 2 小时刷一次「存在未完成项」，有时报一次
  就再也不提。用户无法从通知判断"到底还有没有事"。
- **根因**：对账失败同时存在内存与落盘两份清单；冷却就绪路径把失败项留在队列里
  无限重试（于是每轮都发通知），存量补传路径把失败项放进清单后只能等人工
  （于是报一次后永久沉默）。忽略同源：规则与台账文件行两份存储，写入只写一份。
- **做法**：`failed` 成为唯一的传输失败状态（`fail_reason` 区分缺失/残缺）；
  两条路径共用一份清单，retry 候选从它取；通知只在清单**变化**时发；
  忽略删掉台账那一份，遗留行转成 exact 规则后删行。详见 DEVELOPMENT §4.0t。

#### Code review 抓出两条会丢数据的缺陷（均已修复）

1. **忽略迁移覆盖用户规则**：迁移函数本来放在 `_open_store()` 里，早于
   `init_plugin` 载入 `ignored_files`。它往仍是空的规则列表追加迁移结果并
   `save_data`，用户原有的 `contains` 规则被永久覆盖。修法：迁移移到规则载入**之后**。
2. **旧异常清单被静默丢弃**：迁移用 `_allow_legacy_seed` 做判据，而它等价于
   `legacy_migrated != 1` —— 所有已有台账的老用户都已经是 1，于是升级后
   第一次启动跳过迁移，随后清理逻辑又删掉旧键。修法：改用独立的 meta 标记。

另外 4 条真实问题：恢复项只摘缓存导致重载复活（force/backfill/非视频路径
不会再写 status）；失败清单非空就独占 cron 会饿死补传；忽略只摘缓存导致
`/items` 立刻又显示 `broken`；把行改成 failed 时不清其它视图缓存，造成
台账与内存分叉。都已修复并配了回归哨兵。

#### 功能测试：这一次真的跑在真实后端上

此前本机没有 `../MoviePilot`，整个套件只能报 `ModuleNotFoundError`。这次发现
**NAS 的 `mp3` 容器本身就是完整后端**：

```bash
docker exec -w /config/local_plugins \
  -e MOVIEPILOT_BACKEND_PATH=/app -e PYTHONPATH=/config/_pytest_pkgs \
  mp3 python -m pytest tests/v3/rsync115sync -q
```

pytest 是从 `/tmp` 里一份纯 Python 包注入的（容器没有 pip，不改动它的环境）。
结果：**23 failed / 717 passed**，与 v0.6.0 的基线 **23 条失败逐条相同**
（全部是既有失败），通过数 703 → 717。失败集合比对仍然按逐条 diff，不看数量。

> 副作用说明：测试会连上生产 PostgreSQL。跑完核对过生产台账与插件配置未被改动；
> 期间多出的 1 条冷却队列条目是源端扫描自然发现的真实新剧集。

### Rsync115Sync v0.8.4 —— 0.8.2 的致命顺序缺陷（引用早于赋值）

0.8.2 把「CD2 还在传吗」的查询写在结算段，而 ready 出队分支（更早）已经在用
那个集合。Python 对函数内赋值过的名字一律按局部变量处理 → ready 分支抛
`UnboundLocalError` → 整轮同步经外层 except 中止：不出队、不 arm strm、
不更新失败清单。触发条件是「CD2 核对开启 + 本轮有任一文件对账不一致」——
本机恰好是开启的。

`py_compile`、版本门禁、联邦 CSS 门禁全绿：语法完全合法，静态检查看不见控制流。
**只有能在真实环境跑一轮的验证才会暴露它。**

修法是把查询与赋值移到对账之后、出队/结算之前；并加一条**顺序守卫**——
断言赋值语句的文本位置早于第一次引用，改回原位置测试立刻失败。
同一轮 review 还抓出四处：被 hold 的条目会被「恢复」扫描误 retire（文件凭空
消失）、回退时旧重试预算列经 COALESCE 复活、补传出队把被 hold 的条目算作已处理、
回退检查无节流与执行锁会与同步线程并发写同一批映射。

教训（与 v0.8.3 同一条的另一面）：**"编译通过 + 门禁全绿"不等于代码跑得通**。
新的控制流分支要么有执行级用例，要么必须在真机上跑过至少一次。

### Rsync115Sync v0.8.3 —— 测试写进了生产数据（实例化冒烟必须隔离持久化）

用户收到一条「上传失败自动重试已停止 · 电视剧:v081_test/probe.mkv」的真实告警，
问「这是测试数据吗」。那是真机验证的探针（已清），但清理时发现另有一条来源不明
的忽略规则 `电视剧:a.mkv`（`created_by=Web`、`source=strm_dashboard`），
创建时间正好落在一次真实后端套件运行期间。

根因：`test_split_contract.py::test_instantiation_smoke` 要测「真实实例化能不能
发现 AttributeError」，因此用的是真实实例 `Rsync115Sync()`，随后走完整忽略链路
`_api_strm_ignore → _add_ignore_rule → save_data("ignored_files")`。在 NAS 容器里
跑真实后端套件时，`save_data` 写的是**宿主配置库** —— 测试直接改了用户的生产
忽略清单。本机（无后端、桩环境）跑则写进桩里，所以这个泄漏**只在更强的测试
环境上出现**。

修法：实例化照旧真实，但落盘目标全部指向 `tmp_path`（save_data/get_data 换内存
字典、`_ledger` 指向临时 sqlite、四个台账视图重新绑定），并加反向断言
「规则必须出现在本用例的 saved 里」防止回退。

教训：把测试跑在真实环境上，把一类隐患从假阳性变成了真实副作用 ——
测试代码同样是代码，写生产数据与业务代码写生产数据没有区别。

### Rsync115Sync v0.8.2 —— CD2 在传核对统一到失败判定（TODO 10.5）

最后一处「同一判据两套使用」的收敛：CD2 的「在传/排队」核对此前只保护 strm
疑似那条路，对账失败那条路完全不查 —— 大文件还在上传时会被立即判
缺失/残缺并报警，还消耗一次重试计数。

- **hold**：结算判失败前批量问一次 CD2，在传的条目本轮不判失败；ready 轮
  **留在冷却队列**（出队会失去跟踪）。
- **revert**：巡检入口把「上轮判失败、此刻 CD2 在传」的条目移回冷却队列
  （rsync 刚写完时 CD2 可能还没扫到挂载点）；达上限的人工处理项不自动回退。
- 判据只有 `_cd2_in_flight_for` 一个；三态语义（查不到≠没在传）、
  FINISH/ERROR 刻意排除、卡死豁免上限原样保留。

#### 真机验证的假阴性教训

注入假 CD2 队列验证 hold 时，任务 `dest_path` 用挂载点路径
（`/CloudNAS/115/...`）得到「匹配不上」—— 真实队列里是**云端路径**
（mount 映射的 `/115open/HomeTheater/...`）。同一路径的两套坐标，
用错一套就是静默假阴性。另外 60MB 内网直传几秒完成，「真实在传窗口」
抓不到，行为验证只能注入队列。

真机结果：hold →「⏳ 对账不一致但仍在传，本轮不判失败」；revert →
failed 行移回冷却队列（candidate，基准=冷却时长 1/4）。套件 14/738 零回归。

### Rsync115Sync v0.8.1 —— 重试预算：计数、停止、告警（原始需求收尾）

用户最初的「上传失败自动重试 3 次后告警」在三轮精简后落地：`retry_count` +
`exhausted_at` 与 failed 值同记录；首次失败不计数、retry 轮失败 +1、达上限移出
自动重试并单独告警一次；手动重试清零。code review 6 条全部修复，其中两条
会导致数据/语义错误：恢复时不清预算（残留 `exhausted_at` 在下一次失败时复活，
文件永远不自动重试）、开关关闭时也计数（用户一开开关立刻"达上限"，通知宣称
3 次实际 11 次）。

#### 真机验证卡了两次的地方都不是代码问题

探针放在映射 src 下制造持续失败，结果**源端游标扫描把它重新入队** ——
`_ingest_stamp = max(mtime, ctime)`，任何 `touch` 都刷新 ctime，文件在
failed/candidate 间循环，retry 轮被 ready 抢占，计数纹丝不动。可靠验证要
临时关掉扫描开关 + 直接 UPDATE 台账行。第二个坑：直改数据库后运行实例的
`LedgerMapping` **内存缓存不会刷新**，必须重载插件。两次"达上限没触发"
都是验证方法问题 —— 与 DEVELOPMENT §4.0s「守卫必须重建视图（等价重载）」
是同一条原则在真机上的再现。

#### 最终端到端（全部在真实宿主上）

首次失败 count=0 → 定时 retry 轮 +1 → 手动 retry 先清零再计数 → 达上限
`exhausted_at` 落位 + 告警推送 + 看板 `exhausted=True` → 达上限后手动重试
count 归零。真实后端套件 14 failed / 733 passed（相对 0.8.0 零回归）。

### Rsync115Sync v0.8.0 —— 指令按「要做的事」重排，看板补状态图例（精简阶段 2）

阶段 2 收敛的是**入口**：用户说过「命令太多太复杂，不知道用哪个；不清楚文件
状态、不知道下一步做什么」。11 条指令按代码里的 action 排列，而不是按用户的心智。

- 指令 11 → 7，一条对应一次状态推进（状态 / 同步 / 重试 / 忽略 / 补传 / strm / 帮助）。
- `search`+`confirm` 并成 `retry` 的**无状态两步**，删掉内存里的搜索结果
  `_waiting_confirm_retries`（重启即丢，顺序一错就对错对象执行）。
- `force` 并入 `sync --all`（7 天冷却、全量只读对账、配额约束原样保留）；
  `backfill_clear` 并入 `backfill clear`；`strm retry/ignore/prune` 删除
  （看板已有按钮），`strm clear` 保留（看板没有清空入口）。
- 看板新增可折叠「文件状态说明与下一步操作」图例。
- 删除重复取数路径：`/queue` 端点、`/status` 五份逐条 strm 视图、
  `is_ready` 字段 —— 全部由 `/items` 承担。

安全阈值不变：关键字重试仍是「先预览、`all`/序号才执行」、多命中上限 15、
忽略最短 2 字符。

## 2026-11-09

**分支：** `main`
**涉及插件：** Rsync115Sync、P115StrmHelper（流程规范，跨插件）
**类型：** 流程规范 + 两轮 UI 修复

### 一、确立插件开发流程（新增 `docs/Plugin_Dev_Workflow.md`）

用户要求：**未来开发一律「先设计 UI → 罗列开发计划 → 执行开发」，迭代过程中同步记录文档。**

写成了可执行的契约而不是口号，因为它下面每一条都有本次迭代的实证：
`rsync115sync` v0.5.6 做完 CD2 队列核对、测试全绿、`USAGE.md` 写着「强烈建议开启」，
但开关被收在「高级设置」后面 —— 用户填完映射里的「strm 目录」就以为配完了，
那个决定误报率的开关从没出现在他的屏幕上。同轮还有：解释该保护的提示被嵌在
`v-if="watchingCount"` 里，而这个保护的作用正是让观察期归零 ——
**保护一生效，解释它的那行就跟着消失**。

这两处都不是代码缺陷，是「先写代码、后想界面」的必然结果。
文档把这些提炼成可判定的规则：

- **首屏准入判据**：新用户的第一个决定依赖它吗？并给出反例
  （「启用 X」上首屏、X 的关键参数进高级区 —— 用户永远不会调那个参数）。
- **状态提示挂载位置**：挂在它描述的对象上，不挂在恰好同时出现的邻居上。
  自检法是把被描述的事推到极端（全空/全满/全失败），问提示还在不在。
- **四种状态必须可分辨**：未启用 / 已启用但缺前置 / 在跑 / 查不到。
  合并非布尔量会让「看起来在保护」与「实际没保护」无法区分。
- **移动端三条已失败三次的规定**：纵向排布、标签放框外、长串包 `wrap-anywhere`。
- **失败集合比对法**：本机无后端时 pytest 会报大量 `ModuleNotFoundError`，
  数量相同也可能是一换一，必须 diff 排序后的 `FAILED` 列表。

同时在 `CLAUDE.md` 增加 `## Plugin Development Workflow (mandatory)` 段落，
使该流程在每次会话开始时即生效。

### 二、Rsync115Sync v0.5.7 —— 配置页与看板的可用性修复

**① 字面星号（上轮引入）**：说明文字是 Vue 文本插值、不渲染 Markdown，
`是否**正在上传**` 会原样显示星号；`window.confirm` 原生弹窗同理。
三处改为 `<b>` / 去掉。项目原有同类约定（v0.2.4）只覆盖**后端返回的字符串**，
前端模板这一侧是空白 —— 现补回归用例（剥三层注释 + 只扫文本节点）。

**② 「越有用越看不见」（上轮引入）**：见上。改为同级独立块。
守卫用**栈跟踪 div 开合**判定嵌套深度 ——
第一版取「最近的 v-if」，把兄弟关系误判成嵌套，一条正确的实现被自己的哨兵判红；
已用缺陷版与修好版分别验证新判据能抓前者、放行后者。

**③ strm 核心项上移首屏**：「启用 / 宽限期 / 上传中不判疑似」首屏可见，
催办提醒与依赖说明留在高级区。

**④ 显示高级设置移入标题栏**（原为单独一张卡片，占首屏近 80px），
状态持久化到 localStorage（读写包 try/catch，失败回退为收起）。

**⑤ 关闭配置页提示未保存修改**：快照比对而非逐字段 watch ——
后者漏数组内新增元素、且新增字段要各加一遍，迟早漂移。
`__uid` / token / 回显字段不参与比较。

### 三、Rsync115Sync v0.5.8 —— CD2 Token 保存后静默丢失

用户报「cd2 已经提供 token，能测试功能是否正常吗」。测试时先查错了表
（`systemconfig`），实际配置在 Postgres 的 **`plugininstance.config_data`**。

排查中发现一个真 bug：`_api_save_config` 把 token 只赋给实例属性
`self._cd2_api_token`，而方法末尾的 `update_config(config)` 持久化的**是那个字典**，
字典里没有 token。前端又按约定在「已配置」状态下把空 token 的键整个删掉
（表示"保持不变"），于是后端拿不到值、也不写回。

**症状极难自查**：保存返回成功、开关显示已开启、当次会话里 `cd2_api_token_set`
为真（读内存属性）—— 一路绿灯，**只有重载插件后 token 才消失**。

修法：token / 地址 / 开关都以最终生效值回写进 `config` 字典再持久化。
新增 AST 守卫，已用修复前的代码验证它会失败。

同时清掉 4 处**后端返回给用户**的字面星号（看板纯文本区块、`window.confirm`、
聊天纯文本回复三者都不解析 Markdown）。日志里的 `**` 刻意保留。

### 四、CD2 功能真机验证（用用户真实配置）

配置来源：`plugininstance.config_data`（`enabled=true`,
`url=http://192.168.1.8:19798`, token len=36, 3 组映射）。

| 项目 | 结果 |
|---|---|
| 连通 + 上传队列 | ✅ 读到（当前 0 条任务） |
| 挂载映射 | ✅ `/volume2/CloudNAS/115 → /115open/HomeTheater` |
| 路径换算（三组映射） | ✅ 均正确，含 `TV` / `Movies` / `9KG` 层级 |
| 在传判定 | ✅ 传输中/预处理命中；已完成/失败不命中 |
| 豁免期限 | ✅ 1 分钟豁免、7 小时与 25 小时不豁免 |

**过程中的一次误判记录**：路径输出一度显示为 `{{SECRET_…}}`，
我怀疑丢失了 `TV` 层级；实为**终端脱敏过滤器**把云端目录名替换掉了。
分段核对后确认 `['115open','HomeTheater','TV','x.mkv']` 完整。
教训与流程文档 2.2 同源：**结论必须落到真实数据上，不能凭显示结果推断**。

### 五、Rsync115Sync v0.5.9 —— 配置页顶栏与保存按钮固定

用户要求：「配置页面，顶部 title 包含高级设置的按钮部分固定」。

**这轮最大的收获不是修好了什么，而是暴露了一个方法论问题。**

#### 症状与根因

滚动配置页时标题栏（连同「高级设置」开关）与底部「保存配置」一起被滚出视口。

根因必须实测才能拿到：宿主把插件配置包在
`<VDialog scrollable>` → `.v-card` → `.v-card-text.pa-0` 里，而那一层
`.v-card-text` 的高度由 flex 决定、CSS 里没有可被百分比引用的 `height`，
于是插件内所有 `height:100%` 都解析成 `auto` —— 滚动实际上发生在**宿主那一层**，
标题栏与底栏作为它的普通内容一起滚走。移动端走 `fullscreen` 分支，
滚动容器换成 `.v-overlay__content`，同样在插件之外。

#### 第一次判断是错的，而且"验证"过

第一版照搬看板 `Page.vue` 的 flex 高度链（根 div 加 `h-100`），并且用一个
**手写 CSS 的简化 harness** 测出「桌面端修好了」，据此写下双机制设计
（桌面 flex 链、移动 sticky），还加了一条测试断言**禁止使用 sticky**。

真实结构下复测：桌面端根本没修好。两个原因叠加：

1. harness 缺 `.v-dialog` 类 —— `VDialog.css` 的选择器是
   `.v-dialog > .v-overlay__content`，缺类则整套尺寸规则不生效；
2. scoped 哈希取错 —— 正则先命中了 CSS **注释文本**里的 `[data-v-xxxx]`。

**简化 harness 里"看起来对"= 没测。** 这与流程文档 2.2「外部事实必须先落到
真实数据上」是同一条，只不过这次违反它的地方是测试工具本身。

#### 做法

`position: sticky` + 放开**本卡片**的 `overflow`（它继承 `overflow:hidden`，
会成为 sticky 的最近裁剪祖先使其静默失效）。

放开范围是逐项实测定的，不是推出来的：

| 放开哪一层 | 标题栏 | 保存条 |
|---|---|---|
| 都不放开 | ✗ top=-1636 | ✓ |
| **只放开本卡片** | ✓ top=24 | ✓ bottom=876 |
| 只放开宿主 `.v-card` | ✓ | ✗ bottom=2536 |
| 只放开宿主 `.v-card-text` | ✓ | ✗ bottom=2536 |

放开宿主那两层会让底栏失效。另外 `:deep(.v-card)` 编译成后代选择器，
够不到作为**祖先**的宿主卡片 —— 写了也是死代码，故写成一条测试禁止它。

#### 验证

用 headless Chromium 加载**真实构建产物 + 真实 Vuetify 样式表 + 宿主真实 DOM**：

| | 桌面 1280×900 | 移动 390×844 |
|---|---|---|
| 修复前 标题栏 | ✗ `top=-1672` | ✗ `top=-1704` |
| 修复后 标题栏 | ✓ `top=24` | ✓ `top=10` |
| 修复后 保存条 | ✓ `bottom=858`/900 | ✓ `bottom=844`/844 |

新增 `test_config_height_chain.py`（6 条），已用修复前的代码验证其中 3 条会失败。
回归用失败集合比对：186 条失败逐条相同（全部来自无后端），通过数 180 → 186。

### 六、Rsync115Sync v0.6.0 —— 状态迁移不得删行（精简阶段 0，本轮主线之一）

用户先提了「上传失败自动重试 3 次后告警」的需求；分析后发现重试早已存在且**过量**
（ready 路径每 2 小时无限重传、backfill 失败一次后永久静默），随即转向：
「先不做，业务逻辑本身有点复杂了，需要先精简」。梳理业务路径后确立精简主线：
**一个文件一条记录、一个状态字段，队列只是它的查询视图。**

本轮（0.6.0）是精简的地基，同时修掉三个静默 bug：

1. **状态迁移删行**：PQ/SW/SS 是同一张 `files` 表按 status 切的三个视图，
   但业务代码用「旧视图 pop + 新视图赋值」表达"移动"—— `pop` 等于 `DELETE`，
   正交列（成功时刻、补生成标记、入库来源、冷却基准）全部清零。当前进程靠内存
   缓存照常工作，**重载后才暴露**：观察期消失、补生成退回普通宽限期。
   修法是三个迁移入口（`move_key` / `forget_key` / `retire_key`）收死顺序，
   台账模式与降级模式在其中分流（降级时 dict 就是真相源，pop 反而是对的）。
2. **`ingest_source` 被静默重置**：`upsert` 的该列没有 COALESCE，每次改状态都
   回写成默认值 `legacy`，「是扫描漏了还是 webhook 漏了」从此答不出来。
3. **终态删行让「成功过多少个」越用越小**：文件完成即删行，`synced_at` 一起删，
   `synced_files` 统计实际是"仍在跟踪且曾成功的数量"。现在终态留行为 `done`
   （十万级约几 MB，刻意不清理），看板显示累计「已完成 N」。

配套：`/items` 改为按活跃状态取数（排除 `done`）+ `(status, updated_at)` 索引
（十万级留行后全表扫描会让看板越来越卡）；删掉三处「看起来有、实际没有」的
半成品（`bump_retry` 参数、CD2 error 文本解析、`helper_health` 落盘）；
修正两处与后端不符的文案（「入库监听是总闸」—— 实际只拦 webhook；
`source_scan_enabled` 注释引用已废弃常量还说反了默认值）。

新增 `test_state_transition.py`（15 条，不依赖后端，`store.py` 按文件路径加载），
**缺陷版对照 14 失败 / 1 通过** —— 通过的那条记录的正是 pop 的破坏性。回归用
失败集合比对：HEAD 与当前均 189 条失败逐条相同（唯一差异是一个改名测试，两边都因无后端失败）。

> **执行过程里踩了一次本仓自己的坑**：做基线对照时用了 `git stash push -- <插件目录>`，
> 而当时有一个并发 agent 正在写 `src/`。stash 把它当时的 `.vue` 改动一起卷走，
> pop 又因双方都改过同一文件而冲突 —— 前端半程改动一度只存在于 stash 对象里，
> 只能逐文件 `git checkout stash@{0} -- <自己的文件>` 取回，再核对 agent 侧的产物。
> 正确做法是 **`git worktree add /tmp/x HEAD`**：基线侧与当前侧各跑各的，工作树全程不动，
> 不存在和并发写者抢文件的可能。**有并发写者时不要用 stash 做基线。**

## 2026-11-08

**分支：** `main`
**涉及插件：** Rsync115Sync

### Rsync115Sync（`plugins.v3/rsync115sync/`）

**版本：** v0.5.5 → v0.5.6（本仓改动，未同步上游）

#### 问题：一个自我维持的破坏环路

用户的原话：

> 在添加为疑似时能否通过 cd2 的 API 查询是否属于正在排队或者正在上传，因为存在
> 需要真实上传的，也会放疑似，不清楚情况时会一直删除一直重传，目前我是人工去
> cd2 确认的

本插件的疑似判据是「rsync 报成功，宽限期内没有 `.strm`」，而宽限期默认 **5 分钟**。
一条 8 GB 的文件在 CD2 侧要传几十分钟，于是：

    同步报成功 → 5 分钟后判疑似 → 点「删旧重传」
    → 删掉**正在上传**的文件 → 从零重传 → 又传不完 → 又判疑似 → …

每一轮都真实地作废掉已经传完的几个 GB，而且没有任何一条日志说明发生了什么。

在线上实例上直接验证到了这个场景：查询时恰有两条正在上传的条目
（`预处理中 5.7 GB / 8.1 GB`、`预处理中 0.9 GB / 3.6 GB`），
它们正是会走进上述环路的文件。

#### 方案：查询 CD2 上传队列，只做「降噪」不做「放行」

新增 `cd2.py`（纯函数：gRPC-web 编解码 + 路径匹配）与 `cd2_ops.py`（插件侧接线），
在三个位置接入：

| 位置 | 行为 |
|---|---|
| `_strm_check` 到期转疑似前 | 正在传 ⇒ **留在观察期**，不转疑似、不通知 |
| 已有疑似清单 | 正在传 ⇒ 移出清单，附实时进度（第三条清理出口） |
| `_retransfer_keys` 删除前 | 正在传 ⇒ **拒绝删除**并给出进度与预计 |

第三个位置是**唯一挡住真实破坏**的地方：看板勾选、`/rsync_strm retry <序号>`、
`/rsync_retry <文件名>`、全部重传四条入口各有各的前置判定，其中有些针对早已在
清单里的条目、根本不经过「新发现」判定 —— 唯一的共同必经点就是删除。

**设计红线**：查询结果绝不用于判定「上传成功」。查不到（没开、地址错、Token 过期）
一律按原有判据处理并限频记 warning；CD2 状态为 `FINISH`（已完成但没有 strm）
仍然照常报警 —— 那正是要抓的异常。把「不在队列里」当成「上传失败」或把
「在队列里」当成「上传成功」，都会重蹈 v0.3.0 删掉的「云端可见性」错判。

#### 三个在验证阶段才暴露的实现细节

1. **失败与成功的 `grpc-status` 藏在两个不同位置**：成功在 trailer 帧（响应体末尾
   的 `0x80` 帧），鉴权失败在 **HTTP 响应头**，而两种情况 HTTP 码**都是 200**、
   失败时响应体为空。只读 trailer 的实现会把「token 无效」读成「队列为空」 ——
   于是保护看起来在工作、实际一次都没生效，日志里连失败都没有。
   *实测踩到*：错误 token 返回了「0 条任务」。
   修复后同一场景正确返回 `None`（查不到）并进入静默期。

2. **挂载路径与云端路径不是同一个字符串空间**：CD2 报的 `mountPoint` 是
   **它自己看到的宿主机路径**（`/volume2/CloudNAS/115`），而插件配置的 `dest`
   是**容器内**路径（`/CloudNAS/115`）。`dest.startswith(mountPoint)` 恒为假，
   但两者描述同一个挂载。改为按**路径分量**对齐后取最长匹配。

3. **卡死的任务会变成掩护**：若有任务永远停在 `预处理中`，豁免会让对应文件
   **再也不出现在疑似清单里** —— 用户看到"一切正常"，而云端文件其实是残缺的。
   一个把真问题藏起来的保护比没有保护更糟。因此豁免有期限：移动中状态 6 小时、
   暂停状态 24 小时，超时后自动退回原判据并记一条 warning 提示去 CD2 确认。
   CD2 不报上传开始时间，因此"卡住"由**本地已等待时长**推断。

#### 配置

默认**关闭**，需要用户在 CD2 网页「API Tokens」页生成 Token。理由：拿不到 token
时功能会静默失效，若默认开启，用户会以为它在工作。

配置页的 Token 字段**从不回显**已保存值，只回 `cd2_api_token_set` 布尔量；
留空保存＝保持不变（后端按「键存在但为空」判为清除，因此前端保存前会把空串的键
整个删掉 —— 否则用户每保存一次无关配置就静默丢掉一次 token）。
看板明确区分「没开」「开了但没填 Token」「开了在跑」三种状态。

#### 测试

`tests/v3/rsync115sync/test_cd2_query.py`（21 条）用**线上抓包的真实报文**做
回归样本，而不是手工构造 —— 上面三个细节每一个都曾在探测阶段把一个"看起来正确"
的实现判错；手工样本会把同样的误解写进测试里，于是测试全绿而线上全错。

覆盖：帧/消息/trailer 分离、空队列（消息体长度为 0）、鉴权失败位置、
挂载路径分量对齐与兄弟挂载、精确匹配（非前缀）、`FINISH` 不得算作在传、
豁免期限、请求编码。

前端：`vite build` + CSS 门禁通过；版本门禁（strict）通过。
后端测试基线对比：改动前后失败集合**逐条完全相同**（186 条，均因本机缺
`app` 后端而失败），通过数 155 → 176（新增 21 条）。

---

### P115StrmHelper（`plugins.v3/p115strmhelper/`）

**版本：** v3.4.6 → v3.4.7（本仓改动，未同步上游）

**提交：** `3fb390a`

#### 问题：通知只说「1 个」，用户不知道是哪个文件

用户收到：

```
✅【115网盘】生活事件生成 STRM 文件

📄 生成STRM文件 1 个
```

原话是「这是通知，能具体到是哪个文件吗」。N=1 时既不知道文件，也无法判断是不是
自己在等的那个事件，只能再去翻日志。

#### 方案：计数与展示分离

目录事件（整季上传、整目录复制）会一次展开上千个文件，全列会撑爆消息渠道，
只列前几条又会让「N 个」失真。因此把两件事拆开：

| 关注点 | 行为 |
|---|---|
| 计数 | 照常累加，`生成STRM文件 500 个` 永远是真实数量 |
| 展示 | 路径只保留前 `_NOTIFICATION_ITEM_LIMIT`（默认 10）条，其余折成 `... 还有 490 个` |

计数与渲染抽到 `helper/life/notification.py` 的 `NotificationBatch`，**只依赖标准库**，
因此可在无 MoviePilot 后端的环境下直接单测 —— 放在 `client.py` 里做不到，那个模块
一导入就触发 `app.*`。

#### 顺带修掉的静默丢失

原实现是「取计数 → 发送 → 归零」。发送是同步 HTTP 调用，耗时几百毫秒到几秒；
期间若恰好有新事件累加计数器，**归零会把它们一起抹掉**，那次事件不推送也不留痕。

改为「先摘下当前批次 → 立刻换新批次 → 再发送」，发送期间的累加落进新批次。
这条时序约束写在 `_send_notification` 的注释里，防止后续改动退回旧写法。

#### 测试

`tests/v3/p115strmhelper/test_life_notification.py`（7 条，`--noconftest` 可跑）：
单文件带路径、超限折叠、批量计数大于列举数、上限为 0 仍计数、未知类别报错。

#### 部署时暴露的一个坑

`git pull` 后重启，日志仍显示 `加载插件：P115StrmHelper 版本：3.4.6`。
原因是文件变更发生在**旧进程退出、新监听器启动之前**，新 monitor 没看到事件，
`/app/app/plugins/<id>/` 的副本没同步。`touch` 一个文件触发监听后即同步完成。

判断方法：直接比对两边：

```bash
docker exec mp3 diff -rq /config/local_plugins/plugins.v3/<id> /app/app/plugins/<id>
```

以后遇到「pull 了但版本没变」，先查这个而不是反复重启。

## 2026-11-05

**分支：** `main`
**涉及插件：** P115StrmHelper

### P115StrmHelper（`plugins.v3/p115strmhelper/`）

**版本：** v3.3.0 → v3.4.5（本仓改动，未同步上游）

**提交：** `9f1fe2c` → `b75a3f1` → `b3614f2` → `855df37` → `ab868d5` → `待提交`

#### 统一媒体库目录映射

上游把路径配置按功能拆成 `transfer_monitor_paths` / `full_sync_strm_paths` /
`increment_sync_strm_paths` / `monitor_life_paths` / `api_strm_config` /
`share_strm_mp_mediaserver_paths` 等多个字段，
同一个媒体库目录要在 4~5 个页签重复填写。除了配置冗余，还导致跨插件静默失败：
`Rsync115Sync` 的「补生成 strm」只认助手的 `full_sync_strm_paths`，用户只在增量里
配过目录时命令会被助手拒绝，而拒绝提示只发到助手侧，表现为「点了按钮没反应」。

采用**前端统一表 + 双向无损融合**，后端 Python 代码零改动：

- Load：解析五个 legacy 字符串 → 路径归一化 → 按 `local:::remote` 并集聚合为
  `unifiedPaths`，还原每个目录在四个场景的启用状态；
- Save：按勾选条件分发回原字段，CD2 前缀只拼一次，全量未勾选仍写 `#0` 保留命令匹配；
- 媒体服务器路径转换（容器映射翻译）：集中维护 Emby ⇄ MoviePilot 路径映射，统一分发至整理、增量、生活、API 与分享转存全场景；
- 各场景页签保留「独立自定义路径」开关作为逃生通道。

#### v3.4.1 修掉的一个会清空配置的 bug

首版在 `loadConfig()` 里 `Object.assign(config, data)` 之后**同步**调用聚合函数，
而它读的是由异步 watcher 填充的 refs —— 那一瞬间 refs 还是空数组，已有配置被读成
「一行空白」。用户若此时点保存，会把 `full_sync_strm_paths` 等字段覆盖成空串。

修法：聚合改为直接解析 `config.*` 原始字符串，与时序无关；四种格式的解析抽成
纯函数由 watcher 与聚合共用。回归测试里那条用例**故意不 await nextTick**，
以此钉住该场景。

#### 移动端排版

- 路径输入框一律去掉 `label=`，改为框外 `.stacked-label` + 框内 `placeholder`，
  把横向空间全部让给路径文本；
- 复选框 / 开关标签强制 `nowrap` + `keep-all`，消除「一行一个字」的纵向折字；
- 窄屏下两列路径改为各占整行，不再用 flex 硬挤（挤压后输入框会缩到看不见）；
- 继承提示条统一垂直居中，修复开关错位。

#### 小结（可复用的结论）

1. **Vue watcher 是异步的** —— 在 `Object.assign` 之后同步读取由 watcher 派生的
   状态，读到的一定是旧值。要么改读源数据，要么 `await nextTick()`。
2. **"渲染出来再藏掉" vs "让它压根不渲染"** —— 与同仓 `Rsync115Sync` 的结论一致：
   后者稳。不给 `label` 就不会有 Vuetify 的双份 label 与边框缺口问题。
3. 改动集中在 `src/components/composables/usePathManagement.js`，上游升级后端时冲突面最小。

详细设计与测试说明见 `plugins.v3/p115strmhelper/DEVELOPMENT.md`。

---

## 2026-09-14

**提交：** `cd159e7`  
**分支：** `main`  
**涉及插件：** DynamicWeChat、WatchSync

---

### DynamicWeChat（`plugins.v2/dynamicwechat/`）

**版本：** v2.1.8 → v3.0.0

#### 通知系统重构

旧架构中，微信通知与第三方通知耦合在 `MySender` 内部，通过 `_wechat_available` 标志控制降级。新架构将两者解耦：

- **MP 内置通知**：通过 `post_message` 发送，由 MoviePilot 管理所有已配置渠道（微信、Telegram 等），由 `use_mp_notify` 配置项控制
- **第三方通知**：通过 `MySender` 发送（Server酱、PushPlus、IYUU 等），由 `notification_token` 配置项控制
- 两种通知独立并行，互不影响

核心变更：
- 移除 `_wechat_available` 标志和 `_send_wechat` / `_send_v2_wechat` 方法
- `MySender.__init__` 不再接收 `func` 参数，仅负责第三方通道
- 所有通知点（cookie 失效、二维码推送、IP 变更、测试通知）统一为双通道模式
- 修复 `change_ip` 中仍调用已删除的 `diy_channel="WeChat"` 问题

#### 新增配置项

| 配置项 | 说明 | 默认值 |
|--------|------|--------|
| `use_mp_notify` | 是否使用 MP 内置通知 | `True` |
| `pinned_ips` | 固定可信IP，始终保留在可信IP列表中 | `""` |

`pinned_ips` 与检测到的IP通过 `_merge_pinned_ips()` 合并去重后填入企微应用。

#### 缺陷修复

- **`parse_cookie_header` 空值防御**：旧代码对空字符串、无 `=` 字段做了跳过处理，重构时误删。补回 `if not cookie_header: return []` 和 `if '=' not in item: continue`
- **CookieCloud 返回格式兼容**：适配 `download()` 返回 tuple 和非 tuple 两种情况
- **日志级别**：8 处 `debug` → `info` 误提升已恢复（后台循环、扫码等待、任务取消等正常流程）

#### 测试通知功能

详情页新增"测试通知推送"按钮，通过 `GET /test_notify` API 端点触发，同时测试 MP 内置通知和所有第三方通道，返回成功/失败计数。

---

### WatchSync（`plugins.v2/watchsync/`，新增）

**版本：** v3.0.0

#### 功能概述

Emby/极影视观看记录跨用户同步插件。当组内某用户播放、收藏或标记媒体时，自动同步到组内其他用户。

#### 支持的同步类型

| 事件 | 同步内容 |
|------|----------|
| `playback.pause` / `playback.stop` | 播放进度（PositionTicks） |
| `user.favorite` / `item.favorite` / `item.rate` | 收藏状态 |
| `playback.scrobble` / `item.markplayed` | 标记已播放 |
| `item.markunplayed` | 标记未播放 |

#### 片尾自动标记已播放

问题：`playback.stop`/`playback.pause` 在片尾触发时仅同步进度，不标记已播放。依赖 `playback.scrobble` 但该事件在部分 Emby 配置下不触发。

修复：在 `_handle_playback_event` 中检测 `position_ticks >= RunTimeTicks * 0.9`，满足时额外调用 `_sync_played_status_to_targets` 标记目标为已播放。

#### 极影视支持

- 通过 `ModuleManager` 获取 Emby/ZSpace 服务器实例
- 自动发现本机极影视：读取 `/zvideo/zvideo.db` 获取凭证，探测 8021 端口
- `LocalZSpaceInstance`：极影视 Emby 兼容层封装，支持 `get_data` / `post_data`
- 极影视源端进度轮询：`BackgroundScheduler` 定时拉取继续观看列表，检测变化后触发同步

#### 防循环机制

`SyncLoopProtector`：同步操作成功后，将目标用户-媒体-操作类型加入保护缓存（TTL 30秒）。短时间内收到的回弹事件自动跳过。

#### 代码质量修复（Review 后）

- 删除 `_add_to_ignore_cache` 死代码（引用未初始化的 `_sync_ignore_cache`）
- `_init_database()` 从 `__init__` 移至 `init_plugin`，避免 `PLUGIN_DATA_PATH` 未就绪
- 约 80 处 `logger.info` 降为 `logger.debug`（匹配过程、API 详情、属性检查）
- 删除不应提交的 `yarn.lock`

---

### CLAUDE.md

新增 Claude Code 仓库指引文档，覆盖：

- 仓库定位（MoviePilot 插件仓库，非独立运行时）
- 三代目录布局（plugins / plugins.v2 / plugins.v3）
- V3 插件结构与命名规则
- 测试命令（全量、分代、单插件）
- 测试规范（目录位置、导入风格、pytest 风格）
- 开发规则（SDK 导入、版本一致性、依赖管理）
- CI 门禁（版本门禁、测试门禁、依赖安装门禁）
- 文档索引

---

### 代码审查要点备忘

本次 Review 发现的典型问题，后续开发中注意避免：

1. **版本号一致性**：`plugin_version`、`package.json` 的 `version`、`history` 最新三处必须一致
2. **日志级别**：中间匹配过程、API 详情、属性检查用 `debug`；实际操作结果、状态变更用 `info`
3. **删除方法后检查调用点**：`_send_wechat` 删除后，`change_ip` 中的 `diy_channel="WeChat"` 调用未同步清理
4. **属性初始化**：引用 `self.xxx` 前确保 `__init__` 中已初始化
5. **防御性编程**：`cookie_header.split()` 等链式调用前检查空值
6. **`__init__` 中避免副作用**：数据库初始化等依赖运行时配置的操作放到 `init_plugin`
7. **不提交构建产物**：`yarn.lock`、`node_modules` 等不应进入插件目录
