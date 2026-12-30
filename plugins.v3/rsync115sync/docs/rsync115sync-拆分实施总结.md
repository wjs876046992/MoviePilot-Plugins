# rsync115sync 拆分实施总结（阶段 1–4）

- 仓库：`wjs876046992/MoviePilot-Plugins`
- 分支：`fix/rsync115sync-audit-p0-safe`
- 拆分前基线：`74b6051`（主类 `Rsync115Sync` 5541 行 / 97 方法，`__init__.py` 5859 行）
- 拆分后：`17344a9`（`__init__.py` 617 行，主类 3 个方法 + 类属性装配）
- 原则：只搬代码不改行为，小步提交，每步编译/静态检查/测试回归

## 一、结果总览

| 指标 | 拆分前 | 拆分后 |
|---|---|---|
| `__init__.py` 行数 | 5859 | 617 |
| 主类方法数 | 97 | 3（仅 3 个宿主事件处理器） |
| Python 文件数 | 17 | 34（新增 7 个 Mixin 模块 + `sync/` 4 文件 + `dashboard/` 6 文件 + `ingest.py`） |
| 总代码行数 | 约 15954 | 约 16395（新增模块头注释/import 重复） |
| 单模块上限 | `__init__.py` 5859 | 2848（`strm_ops.py`，既有大 Mixin，未在本次范围） |

## 二、提交链

| 提交 | 阶段 | 文件 / 行 | 内容 |
|---|---|---|---|
| `74b6051` | 扫描修复（前置） | 6 files +199/−22 | P0-1 补传出队、P1-2 mkstemp 临时清单、P2-2 SQLite WAL/告警、P2-1 302 解析移线程（后续回归由下一提交修正） |
| `374787c` | 回归修复 | 2 files +88/−13 | 302 路径端点的 `to_thread` 恢复返回值解包，修 NameError；契约测试补解包断言 + 桩运行时用例 |
| `8ac2047` | P2 收尾 | 3 files +57/−4 | 临时清单 finally 兜底、台账写失败告警接入宿主 logger（懒解析，保留无后端可测） |
| `95af2cc` | **阶段 1** | 7 files +474/−273 | 抽 `RsyncRunner`（命令构建/临时清单 finally/双读线程/看门狗）与 `settle` 纯判定（5 函数）；`_execute_sync` 958→约 760 行编排 |
| `404855c` | **阶段 2** | 2 files +1109/−1020 | 入库域 21 方法（约 1015 行）搬为 `ingest.py` 的 `IngestMixin`；主类 97→76 方法 |
| `188cae0` | **阶段 3** | 8 files +1084/−955 | 看板 API 19 方法（约 946 行）搬入 `dashboard/` 子包 5 个 Mixin；主类 76→57 方法 |
| `17344a9` | **阶段 4** | 12 files +3515/−3362 | lifecycle/config/ledger_bind/ratelimit/notify/progress/executor 归位；主类 57→3 方法；`__init__.py` 4632→617 行 |

## 三、各阶段要点

### 阶段 1：RsyncRunner + settle 纯判定
- 新增 `sync/runner.py`（`RsyncResult` / `RsyncRunner`）：`build_cmd` 黄金参数、`run_with_files`（mkstemp 唯一 0600 清单 + `finally` 清理）、Popen、双读线程、停滞看门狗、退出码；可注入 `popen`/`sleep`，无宿主依赖。
- 新增 `sync/settle.py`：`merge_round_failed` / `next_retry_count` / `should_mark_exhausted` / `compute_backfill_done` / `was_audited`。
- `_execute_sync` 的命令构建、执行段、临时清单与结算判定改为调用 runner/settle；删除主流程里的 `tempfile` 与 `_temp_list_files` 兜底（清单生命周期收进 runner）。
- 测试：新增 `test_sync_runner.py`（4）、`test_sync_settle.py`（5）；`test_audit_mount_and_temp_list.py` 清单断言指向 runner。

### 阶段 2：IngestMixin
- `ingest.py` 新增 `IngestMixin`（21 方法）：源端游标扫描、webhook 入库、伴生文件复制。
- 模块级辅助 `_ingest_stamp` / `_today_start_ts` / `_is_video_file` / `_webhook_event_info_class` 留在组合根，`ingest.py` 经包根引用（主类定义前导入，避免循环）。
- 主类 97→76 方法，`__init__.py` 5648→4633 行。

### 阶段 3：dashboard 子包
- `dashboard/status_api.py`（3）、`items_api.py`（7）、`config_api.py`（5）、`health_api.py`（3）、`cleanup_api.py`（1）。
- 查看指标：`/status`、台账概览、统一列表/分页、配置读写、健康自检、待清理清单。
- 主类 76→57 方法，`__init__.py` 4632→3690 行；`test_no_cloud_verdict.py` 的 `_ledger_overview` 断言位置同步到 `dashboard/status_api.py`。

### 阶段 4：lifecycle / config / ledger_bind / ratelimit / notify / progress / executor
- 新增 `lifecycle.py`（13，含 `__init__`/`init_plugin`/`get_api`/`get_service`/`save_data` 等）、`config.py`（7）、`ledger_bind.py`（16）、`ratelimit.py`（9）、`notify.py`（3）、`progress_ops.py`（5）、`sync/executor.py`（6，含 `_execute_sync`/`_audit_files_integrity`）。
- `sync_ops.py` 搬出 8 个限流/退避方法 → `ratelimit.py`（余 9 个队列/补传方法）；`commands.py` 搬出 2 个回复方法 → `notify.py`（余 11 个）；`ingest.py` 补入 6 个入库辅助（`_enqueue_one_path`/`_cooldown_basis`/`_wh_stat` 等）。
- **关键约束（发现并纠正）**：宿主按 `owner_class.__name__` 解析事件处理器，以下三个方法必须定义在 `Rsync115Sync` 自己的类体里，不能放 Mixin，否则静默失效：
  - `handle_command`（`@eventmanager.register(EventType.PluginAction)`）
  - `on_message_action`（`@eventmanager.register(EventType.MessageAction)`）
  - `on_webhook_message`（`@eventmanager.register(EventType.WebhookMessage)`）

  阶段 2 曾把 `on_webhook_message` 搬入 `ingest.py`，阶段 4 初稿把 `handle_command`/`on_message_action` 搬入 `lifecycle.py`——均已搬回主类类体，并在类体与 Mixin 文档中固化该约定（主类最终只保留这 3 个方法）。
- 主类 57→3 方法，`__init__.py` 4632→617 行（压缩删除方法后的多余空行）；`test_audit_mount_and_temp_list.py` 的 P0-1 哨兵位置同步到 `sync/executor.py`。

## 四、拆分后模块清单（当前 HEAD 实测）

| 行数 | 文件 | 类型（方法数） |
|---:|---|---|
| 2848 | `strm_ops.py` | `StrmOpsMixin`(47) |
| 1328 | `ingest.py` | `IngestMixin`(26) |
| 1131 | `store.py` | `Store`(29) / `LedgerFieldMap`(18) / `LedgerMapping`(25) |
| 1068 | `sync/executor.py` | `SyncExecutorMixin`(6) |
| 1032 | `commands.py` | `CommandsMixin`(11) |
| 921 | `cd2.py` | 模块函数（25） |
| 907 | `lifecycle.py` | `LifecycleMixin`(13) |
| 646 | `strm.py` | 模块函数（19） |
| 618 | `health.py` | `HealthFsPool`(4) + 模块函数（13） |
| 617 | `__init__.py` | `Rsync115Sync`(3) + 模块函数（5） |
| 540 | `ledger_bind.py` | `LedgerBindMixin`(16) |
| 468 | `cd2_ops.py` | `Cd2OpsMixin`(14) |
| 390 | `constants.py` | — |
| 374 | `sync_ops.py` | `SyncOpsMixin`(9) |
| 346 | `dashboard/items_api.py` | `ItemsApiMixin`(7) |
| 332 | `paths.py` | 模块函数（18） |
| 322 | `webhook.py` | 模块函数（12） |
| 306 | `cleanup.py` | 模块函数（8） |
| 297 | `config.py` | `ConfigMixin`(7) |
| 293 | `dashboard/health_api.py` | `HealthApiMixin`(3) |
| 212 | `sidecar_copy.py` | 模块函数（7） |
| 200 | `dashboard/config_api.py` | `ConfigApiMixin`(5) |
| 192 | `ratelimit.py` | `RatelimitMixin`(9) |
| 192 | `dashboard/status_api.py` | `StatusApiMixin`(3) |
| 188 | `sync/runner.py` | `RsyncResult`(1) / `RsyncRunner`(4) |
| 119 | `progress.py` | 模块函数（2） |
| 113 | `progress_ops.py` | `ProgressMixin`(5) |
| 95 | `ignore.py` | 模块函数（4） |
| 92 | `notify.py` | `NotifyMixin`(3) |
| 90 | `tree_walk.py` | 模块函数（1） |
| 72 | `sync/settle.py` | 模块函数（5） |
| 30 | `dashboard/cleanup_api.py` | `CleanupApiMixin`(1) |
| 15 | `dashboard/__init__.py` | 导出 |
| 1 | `sync/__init__.py` | 包标记 |

说明：Mixin 方法数合计 185，加上主类 3 个事件处理器 = 188 个方法（与拆分前 97 主类 + 既有 Mixin 方法一致，无重名、无遗漏）。

## 五、拆分原则与约定

1. **状态留实例、Mixin 只搬代码**：`self._*` 状态全部留在组合实例上；Mixin 类体只放方法。
2. **纯函数下沉无宿主模块**：`paths.py` / `store.py` / `tree_walk.py` / `sidecar_copy.py` / `sync/runner.py` / `sync/settle.py` 均不 `import app.*`，可 `importlib` 独立测试。
3. **宿主能力经组合根**：`MessageType` / `_PluginManager` 由 `__init__.py` 注入；模块级辅助与运行时锁/池留 `__init__.py`，新模块在组合根**主类定义前**导入，通过 `from . import ...`（或子包 `from .. import ...`）引用，已就位的名字才可解析。
4. **事件入口必须留主类类体**：`handle_command` / `on_message_action` / `on_webhook_message` 按 `owner_class.__name__` 解析，放 Mixin 会静默跳过；类体与 Mixin 文档均已写明。
5. **小步提交 + 哨兵**：每个阶段独立提交、逐阶段 `py_compile` / ruff / `self.*` 完整性 / 测试回归；`test_split_contract.py` 等结构哨兵保留。

## 六、验证与未覆盖

本机（Python 3.12，无 MoviePilot 宿主）已执行：
- 全量 `py_compile` 通过；
- ruff `F821/F811/E402`：仅剩 3 处已知宿主注入误报（`commands.py` 的 `MessageType`、`strm_ops.py` 的 `_PluginManager`）；
- `self.*` 调用完整性校验：所有 Mixin 的 `self.xxx()` 均可在主类/Mixin/宿主基类解析；
- Mixin 方法无重名（185 个），主类保留 3 个事件处理器；方法总数 188 与拆分前一致；
- 本机可跑测试 **39 passed**（`test_sync_runner` / `test_sync_settle` / `test_audit_mount_and_temp_list` / `test_no_cloud_verdict` 可跑部分 / `test_split_contract` AST 部分）。

未能本机运行（需真实后端 `app` 包，建议 NAS 容器 `MOVIEPILOT_BACKEND_PATH=/app` 跑完整套件）：
- `test_ingest_event.py`、`test_webhook_ingest.py`、`test_rate_limit.py`、`test_transfer_progress.py`、`test_batch_settlement*.py`、`test_core_sync_paths.py` 等；
- `test_no_cloud_verdict.py::test_no_status_value_without_a_writer`（import `app.plugins.rsync115sync.store`）；
- `test_split_contract.py::test_combined_class_exposes_full_surface` / `test_instantiation_smoke`（import 插件包并实例化）。

真机回归重点：`/rsync_*` 命令、按钮回调、webhook 入库、插件实例化冒烟、一次真实同步（含进度与对账）。

## 七、遗留与后续

- `__init__.py` 617 行（未达方案中「≤300 行」的规划目标）：由 import 区设计注释（约 297 行）、类属性装配块（默认值/迁移表/上限常量）与 3 个事件处理器构成。未为压数字删注释或把装配数据搬离组合根；若后续仍要瘦身，可把类属性块移入 `LifecycleMixin`（实例 `self.*` 访问不受影响，`plugin_name`/`plugin_version` 需留主类）。
- 阶段 5（可选，未做）：`store.py` 1117 行，可把 `LedgerFieldMap` / `LedgerMapping` 拆到 `ledger_views.py`。
- Code Review 遗留：P1 对账 FUSE `stat` 串行（已决策暂缓，可做低风险子项「合并单端 stat」）；`strm_ops.py` 2848 行既有大 Mixin 未在本次拆分范围。
- 合并前请在真实后端跑完上述测试与真机回归。

> AI生成
