# rsync115sync 巨无霸文件拆分方案

- 对象：`plugins.v3/rsync115sync/__init__.py`（主类 `Rsync115Sync` 5541 行 / 97 方法，`_execute_sync` 958 行、复杂度 125）
- 目标：**可读性优先**，同时顺带补上 `_execute_sync` 的端到端可测性（TODO P1-3）
- 原则：只搬代码、不改行为；小步多提交；每步跑测试 + 结构哨兵
- 依据：主类 97 方法的职责归组统计（见文末附录）

## 一、拆分四原则（沿用仓库既有约定，不另起炉灶）

1. **可变状态留实例，Mixin 只搬代码**。现有 `StrmOpsMixin`/`CommandsMixin`/`SyncOpsMixin`/`Cd2OpsMixin` 就是这个约定，继续沿用；不要改成持有状态的独立对象，否则制造"谁是真相源"的第二份答案。
2. **纯函数下沉到无宿主模块**。`paths.py`/`store.py`/`tree_walk.py`/`sidecar_copy.py` 已示范：不 `import app.*`，可被 `importlib` 在无后端机器上直接单测。判定逻辑（结算、候选过滤、配额）都按这个标准下沉。
3. **宿主能力只在组合根注入**。`__init__.py` 统一把 `_PluginManager`/`MessageType` 注入兄弟模块，子模块不各自 `from app.*`。
4. **小步提交 + 哨兵**。每搬一个域提交一次，跑 `test_split_contract.py` 等结构哨兵，防止"已删判据复活"；复杂度用 ruff `C901` 回归。

## 二、目标目录结构

主 `__init__.py` 瘦身为**组合根 + 装配**（目标 ≤300 行），业务按职责域拆到子模块：

```
plugins.v3/rsync115sync/
  __init__.py            # 组合根：导入宿主、注入、class Rsync115Sync(...Mixins, _PluginBase)；仅装配，≤300 行
  lifecycle.py           # LifecycleMixin：init_plugin/get_service/stop_service/save_data/_migrate_*
  config.py              # 配置解析/校验/迁移：_read_grace_minutes/_read_source_scan_cron/_warn_on_legacy_grace_unit/_migrate_legacy_defaults
  ingest.py              # IngestMixin：入库三通道（扫描/webhook/伴生）
  ledger_bind.py         # 台账装配：_open_store/_bind_ledger_maps/_seed_ledger_from_saved/_adopt_into_ledger/_ledger_row_to_item
  ratelimit.py           # 配额/窗口/退避：_check_rate_limit/_consume_upload_quota/_roll_window_if_needed/_apply_risk_backoff/_window_reset_minutes
  progress.py            # 已有，主类 5 个 _progress_* 方法并入
  notify.py              # 通知收口：_post_reply/_safe_emit/_notify_*（与 strm_ops/commands 的通知归一）
  sync/                  # 同步执行子包（本方案核心，见第三节）
    __init__.py
    runner.py            # RsyncRunner：无插件状态的 rsync 执行器
    audit.py             # 对账（现 _audit_files_integrity 纯函数化）
    settle.py            # 批次结算纯函数
    executor.py          # SyncExecutorMixin：_execute_sync 只编排
  dashboard/             # 看板 API 按端点域拆
    status_api.py        # _api_get_status/_ledger_overview
    items_api.py         # _api_get_items/_paginate_items/_state_counts/_api_sync_item
    config_api.py        # _api_get_config/_api_save_config/_api_get_ignored/_api_add_ignore/_api_remove_ignore
    health_api.py        # _api_health_check/_api_health_summary/_health_item（health.py 的纯判定保留不动）
    cleanup_api.py       # _api_get_pending_cleanup/_api_reject_pending/_api_confirm_pending
  # 已有模块保持不动：paths/store/strm/strm_ops/commands/sync_ops/cd2/cd2_ops/cleanup/tree_walk/sidecar_copy/webhook/constants/health/ignore
```

每个新模块行数预算 **≤400 行**；`store.py`（1123 行）可后续把 `LedgerFieldMap`/`LedgerMapping` 拆到 `ledger_views.py`，属可选第五步。

## 三、核心：`_execute_sync` 958 行怎么拆

这是可读性最差、也最值得拆的一段。按"执行器 / 对账 / 结算 / 编排"四层切：

### 1. `runner.py` — `RsyncRunner`（无插件状态，~250 行）

把"构建命令 → 临时清单 → Popen → 双读线程 → 停滞看门狗 → 退出码分类 → 清理"整体抽成独立类，只依赖**传入的配置值与回调**，不碰 `self._*`：

```python
@dataclass
class RsyncResult:
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool
    cost_secs: int
    transferred: int

class RsyncRunner:
    def __init__(self, *, rsync_timeout: int, task_timeout: int,
                 on_segment: Callable[[str], Optional[str]],  # 进度片段回调
                 on_clock: Callable[[], None]):               # 进度心跳回调
        ...

    def build_cmd(self, src, dest, files_from, excludes) -> list[str]: ...
    def run(self, cmd: list[str]) -> RsyncResult:   # 含临时清单 mkstemp + finally 清理
```

- 临时清单的创建/`finally` 清理**收进 runner**，本轮 P2-1 的兜底逻辑自然归位，不再散落在 `_execute_sync`。
- 进度解析（`_consume_rsync_segment`）通过回调注入，runner 不认识插件。
- **可测性**：测试里用假 `rsync` 脚本（`#!/bin/sh` 打印进度帧/退出码）替换 `cmd[0]`，即可做端到端，正好落地 TODO P1-3。

### 2. `audit.py` — 对账纯函数化

现 `_audit_files_integrity` 改为 `audit_files(src, dest, pair_name, *, all_ext, rel_paths, stat=os.stat, is_ignored)`，`stat` 可注入，便于用假文件系统测试；FUSE stat 合并（P1 观察项的低风险子项）也只改这一处。

### 3. `settle.py` — 批次结算纯函数

把"出队 / 失败清单 / 配额预扣与退还 / strm arm / unsettled_keys"等**判定**抽成纯函数：

```python
def settle_pair(outcome: PairInput) -> PairOutcome:
    """输入：审计结果、rsync 结果、模式、配额状态；输出：出队集合、新增失败、strm arm 集合、通知动作"""
```

本轮 P0-1（backfill 误出队）正是这类分支缺陷——结算纯函数化后可直接用参数化测试覆盖每个分支，不再需要 958 行里读出来。

### 4. `executor.py` — `SyncExecutorMixin._execute_sync` 只编排（目标 ≤200 行、复杂度 ≤15）

```python
for idx, pair in enumerate(self._sync_pairs):
    candidates = self._collect_candidates(pair, mode)      # 小函数
    if not candidates: continue
    result = self._runner.run(self._runner.build_cmd(...))  # runner.py
    audit = audit_files(src, dest, ...)                      # audit.py
    outcome = settle_pair(...)                               # settle.py
    self._apply_outcome(outcome)                             # 写台账/队列/strm（薄）
self._notify_summary(...)                                    # notify.py
```

## 四、迁移步骤与验收（每步独立提交、行为不变）

| 阶段 | 内容 | 验收 |
|---|---|---|
| 1（收益最大） | 抽 `RsyncRunner` + 临时清单归位；`settle.py` 纯函数化 | 新增 runner 假 rsync 端到端用例 + 结算参数化用例；现有测试全绿；`_execute_sync` ≤200 行 |
| 2 | `ingest.py`（IngestMixin，21 方法 / 1016 行） | `test_ingest_event`/`test_webhook_ingest` 等全绿 |
| 3 | `dashboard/*.py`（18 方法 / 930 行） | 看板 API 用例全绿；`_api_health_check` 复杂度 47 顺带拆子项 |
| 4 | `lifecycle.py`/`config.py`/`ratelimit.py`/`notify.py`/`ledger_bind.py` 归位 | 主 `__init__.py` ≤300 行；结构哨兵通过 |
| 5（可选） | `store.py` 拆 `ledger_views.py` | store 行为用例全绿 |

**完成判据**：主 `__init__.py` ≤300 行；单模块 ≤400 行；`_execute_sync` 复杂度 ≤15；`pytest` 全绿；`test_split_contract` 等哨兵通过；ruff `C901` 主流程不再超标。

## 五、明确不做的

- 不为拆而拆：`store.py`/`cd2.py` 等本身内聚的模块保持完整。
- 不改 Mixin 为持有状态的独立对象（违反现有"状态留实例"约定）。
- 不在拆分中夹带行为变更（如顺带改限流阈值、改对账并发），行为优化另起提交。

## 附录：主类 97 方法职责归组（用于映射）

| 域 | 方法数 | 行数 | 代表方法 |
|---|---|---|---|
| 同步执行 sync | 8 | 1243 | `_execute_sync`(958)、`_audit_files_integrity`(82)、`_scheduled_sync`(90)、`_consume_rsync_segment` |
| 入库 ingest | 21 | 1016 | `_scan_source_cursor`(194)、`_enqueue_ingest_paths`(164)、`_collect_sibling_files`(90)、`webhook_parser` |
| 看板 API | 18 | 930 | `_api_health_check`(244)、`_api_get_items`(171)、`_api_get_status`(117)、`_api_save_config`(102) |
| 生命周期/迁移 | 8 | 550 | `init_plugin`(265)、`get_service`、`save_data`、`_migrate_*` |
| 进度 progress | 5 | 93 | `_progress_update`、`_progress_snapshot` |
| 其它（装配/忽略/台账绑定/命令入口等） | 34 | 1277 | `__init__`(293)、`_bind_ledger_maps`(76)、`_enqueue_one_path`(72)、`_cooldown_basis`(79) |

注：限流/配额/通知相关方法分布在 `sync_ops.py`（SyncOpsMixin）与 `commands.py`（CommandsMixin），第二阶段归位到 `ratelimit.py`/`notify.py` 时一并处理，避免两处真相。

> AI生成
