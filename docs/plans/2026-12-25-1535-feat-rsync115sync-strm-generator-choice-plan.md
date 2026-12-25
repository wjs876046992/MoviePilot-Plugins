# Rsync115Sync `.strm` 生成方式选择与交叉验证开关解耦（alpha）- Plan

## UI 设计（先定界面）

### 配置页 `Config.vue`：「strm 交叉验证」首屏卡片

```
┌─ strm 交叉验证 ───────────────────────────────────────────────┐
│ 启用 strm 交叉验证                                 [switch]   │
│                                                               │
│ （启用时显示）                                                │
│ .strm 生成方式                                               │
│   [P115StrmHelper ▾]  选项：                                  │
│     · p115     → P115StrmHelper（支持一键「先尝试生成 strm」）  │
│     · external → 外部工具（如 LitePan）生成，不检测助手        │
│   状态说明（四态，见下）                                       │
│ 观察宽限期（分钟）[ 5 ]                                       │
│ 上传中文件不判疑似（查询 CD2 队列）[switch]                    │
│ CD2 API 地址 / Token（开启 CD2 队列核对时显示）                │
└───────────────────────────────────────────────────────────────┘
```

| 状态 | 文案 | 配色 |
|---|---|---|
| 交叉验证关闭 | 已关闭交叉验证：不再登记观察与判定疑似；本地仍会检查 .strm 是否生成（供「确认后清理」使用） | 中性 |
| 开启 + P115StrmHelper | 已选择 P115StrmHelper：支持看板「先尝试生成 strm」与助手未运行提醒 | 中性/成功 |
| 开启 + 外部工具 | 已选择外部工具：.strm 生成后自动解除观察，不检测 P115StrmHelper，也不显示助手告警 | 中性/成功 |
| 生成方式异常值 | 已回退为 P115StrmHelper（未识别的生成方式） | 警告（后端规范化值，回显合法值） |

- 生成方式选择放在首屏卡片（不用展开高级设置）；标签放框外 `.stacked-label`，移动端 `setting-row-stacked`。
- 选择 `external` 时：隐藏高级区的「依赖边界对照表」「先尝试生成 strm 的启用前提」中对补生成强绑定的描述或改写为「外部生成模式」说明。
- 文案无 Markdown，不写内部术语。

### 看板 `Page.vue`

- `strm_generator === 'external'` 时：
  - **不显示**「先尝试生成 strm」按钮（两处：批量操作栏、单行操作），也不显示「先尝试生成 strm 当前不可用」警告框；
  - 图例中的「先点『先尝试生成 strm』」提示改为「等待外部工具生成 .strm（生成后自动移出）」；
  - 说明文案「先尝试生成 strm 只对接 P115StrmHelper…」改为「外部生成模式下由 LitePan 等外部工具生成 .strm，出现后即自动确认」。
- `strm_check_enabled === false` 时：现有逻辑已不触发观察横幅与助手告警，保持不变。

## 计划（核对清单）

### 目标
用户可以选择「P115StrmHelper」或「外部工具（如 LitePan）」生成 `.strm`；选外部工具或关闭交叉验证时，不再出现 P115StrmHelper 健康告警或补生成入口，也不影响删旧重传与基于 `.strm` 的确认后清理。

### 非目标
- 不做 CD2 云端确认状态机（上一份大计划不执行，保留文档仅作参考）。
- 不改删旧重传逻辑（核实后确认其不依赖任何外部插件）。
- 不直连 LitePan API / Webhook。
- 不改版本号、不发市场、不部署 NAS（alpha，版本保持 `1.1.1`；Vue 产物 `dist/` 照常重建）。

### 任务清单

- [ ] 1. 后端 `strm_generator` 配置读写与规范化
  - `constants.py` 新增 `STRM_GENERATOR_DEFAULT = "p115"`、合法值集合 `{"p115", "external"}`。
  - `__init__` 默认属性、`init_plugin` 读取、`_api_get_config` 返回、`_api_save_config` 赋值并回写 `config` 字典；`getattr(self, "_strm_generator", "p115")` 兼容 `__new__` 实例。
- [ ] 2. `external` 模式隔离 P115StrmHelper 依赖（仅在助手专属方法内改）
  - `_helper_health`：非 `p115` 返回 `needed=False, ok=True`。
  - `_helper_health_check`：非 `p115` 直接返回 ok 状态、不通知。
  - `_strm_helper_ready`：非 `p115` 返回 `ready=False, reason="当前使用外部 strm 生成方式"`。
  - `_api_strm_generate`：非 `p115` 直接拒绝并给出中文原因（不调用 `_helper_running()`）。
  - 不改 `_strm_check`、`_strm_arm_watch`、`_strm_scan`、`_retransfer_keys` 等自包含方法的源码引用（保住 `test_helper_dependency_boundary.py`）。
- [ ] 3. 关闭 `strm_check_enabled` 时不再积压 `pending_verify`
  - 在 `_strm_arm_watch`（或 `_settle_candidate_batch` 分流，注意不引入 helper 引用）在 `not _strm_check_enabled` 时把成功 key 直接落台账 `done`（`STATUS_DONE` + `synced_at`），不进 `_strm_watch`、返回 0 armed。
  - 当保存配置为 `strm_check_enabled=False` 时，把当前 `_strm_watch` 中已有的观察条目 retire 为 `done`（清理源文件闸门本身仍查 `strm_exists`，因此不会因落 `done` 而多删文件；但会解除「key 在观察清单中」的阻塞）。在 `init_plugin` 若配置为 False 且 `_strm_watch` 非空，也做一次同样的历史遗留清理（只针对 `LedgerMapping` 或普通 dict 通用处理）。
- [ ] 4. 前端 `Config.vue` 与 `Page.vue` 改造 + `pnpm build`
  - 添加字段默认值 `strm_generator: 'p115'`，四态提示与显隐逻辑，外部模式下不显示助手依赖提示块。
  - 看板外部模式隐藏补生成按钮与不可用警告、更新图例与文案。
- [ ] 5. 测试与文档
  - 新增 `tests/v3/rsync115sync/test_strm_generator_choice.py`（无后端纯逻辑/静态断言测试，覆盖后端方法隔离与前端模板契约）。
  - 更新 `plugins.v3/rsync115sync/USAGE.md`、`README.md`、`DEVELOPMENT.md` 与 `docs/Development_Log.md`（说明外部生成模式与开关语义、确认删旧重传不依赖外部插件）。

### 验证方式
- `uv run --with pytest pytest tests/v3/rsync115sync/test_strm_generator_choice.py tests/v3/rsync115sync/test_cd2_query.py --noconftest -q`
- 全量无后端测试与基线失败集合逐条 diff（`git stash` 基线法）。
- `cd plugins.v3/rsync115sync && pnpm build` + `python3 .github/scripts/check_federation_css.py`
- `CHECK_STRICT_PLUGINS=rsync115sync python3 .github/scripts/check_plugin_versions.py package.json package.v2.json package.v3.json`
- `python3 -m compileall plugins.v3/rsync115sync` 与 `git diff --check`

### 风险与依赖
- 关闭交叉验证时把遗留 `_strm_watch` retire 为 `done`：核实 `key_blocked` 与 `cleanup` 行为 —— 清理仍检查 `strm_exists(v)`，所以不会在没有 `.strm` 时误删源文件。
- `_settle_candidate_batch` / `test_batch_settlement_shared.py` 等静态测试若断言了方法体文本，改 `_strm_arm_watch` 而非 `_settle_candidate_batch` 更安全；实现前先查相关测试约束。
- `test_helper_dependency_boundary.py` 要求 helper 标记只能出现在补生成方法内：`_strm_arm_watch` 里只用 `_strm_check_enabled`（非 helper 标记）没问题。
