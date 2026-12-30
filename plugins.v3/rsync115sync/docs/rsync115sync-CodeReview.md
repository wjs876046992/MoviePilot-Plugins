# rsync115sync Code Review

- 仓库：`wjs876046992/MoviePilot-Plugins`
- 审查版本：分支 `fix/rsync115sync-audit-p0-safe` @ `374787c`（含本轮已合入的 P0-1 / P1-2 / P2-2 修复；`main` 为 `e2ec21f`）
- 范围：`plugins.v3/rsync115sync` 全部 17 个 `.py`（约 15,954 行）+ 4 个 `.md` 文档；前端 `src/`、`dist/` 与构建产物未审查
- 方法：ruff 0.17.x（`E9,F,B,S,ASYNC,PIE,RUF,C901`）+ 人工通读关键链路；源码缓存 `.temp/rs-review/src`
- 未运行测试：本机 Python 3.12，插件要求 `>=3.14` 且依赖 MoviePilot 宿主；以下运行时影响均为代码推断，性能数据引自源码注释中的实测记录

## 总体评价

这是一个**成熟度很高**的插件，多处设计明显经过真实踩坑打磨，本轮未发现新的 P0 级正确性缺陷：

- **架构**：Mixin 拆分（`StrmOpsMixin`/`CommandsMixin`/`SyncOpsMixin`/`Cd2OpsMixin`）只搬代码、可变状态留插件实例，符合宿主约束；宿主能力（`_PluginManager`/`MessageType`）由组合根 `__init__.py:186/188` 统一注入，避免双份真相。
- **台账**：SQLite + WAL + 全参数化 SQL；`LedgerMapping`/`LedgerFieldMap` 把状态/正交列暴露成 dict 视图，~175 处读写点零改动；事件流水批量单事务写（`store.log_events`）。
- **安全**：CD2 探测有 SSRF host 绑定 + Token 三态（`health.resolve_cd2_credentials`），Token 绝不发往异 host；gRPC 只读、双位置状态码处理（`cd2.call_grpc_web`）；`sidecar_copy` 原子写 + 路径穿越护栏 + 禁写 `.strm`；`tree_walk` 跳过符号链接目录、`cleanup` 多重删除护栏。
- **可靠性**：`HealthFsPool` 用固定 daemon 槽位 + 绝对截止时刻把 FUSE 卡死的线程泄漏封顶；`_lock`/`_HEALTH_RUN_LOCK` 均 `acquire(blocking=False)` 早退 + `try/finally release`，异常安全；webhook 多路径合并、不凭字段名推测路径。
- **测试**：配套结构哨兵（AST 断言已删判据不得复活）+ 大量状态机/限流/护栏用例。

剩余问题集中在**性能观察项、少量健壮性残留与可维护性**，分级如下。

## 优先级总览

| 级别 | 模块 | 位置 | 摘要 |
|---|---|---|---|
| P1（观察项） | `__init__.py` | `_audit_files_integrity` L5744+ | 对账逐文件串行 FUSE `stat`，实测 102 文件耗时 3.5 分钟；并发方案已因风控暂缓 |
| P2 | `__init__.py` | L5137 / L5322 | 临时 files-from 清单清理不在 `finally`，传输阶段异常会残留 |
| P2 | `store.py` | L195 / L201 | 写失败节流告警走 stdlib logger 而非宿主 logger，可能不进插件日志 |
| P2 | 多模块 | 见下 | God class / 超长方法：`_execute_sync` 复杂度 125、`Rsync115Sync` 5548 行 97 方法等 |
| P3 | 多模块 | 见下 | 未使用导入、无占位符 f-string、若干微优化 |

## 详细发现

### P1（观察项，已决策暂缓）对账阶段 FUSE stat 放大

`_audit_files_integrity`（L5744）增量分支对每个文件依次 `os.path.exists(src)` → `exists(dest)` → `getsize(src)` → `getsize(dest)`，即每文件 2 次 CD2 挂载点 `stat` 且完全串行。源码注释（L5380 附近）实测：102 个文件 rsync 仅 2 秒（全秒传），对账却用 3 分半，反推单次 FUSE stat 约 1 秒。

- 并发探测（4~8 线程）可数量级缩短，但 stat 缓存未命中时可能打向 115，会放大风控压力——**用户已决策暂缓**，保留为观察项。
- 可选低风险子项（不引入并发）：把每端 `exists + getsize` 合并为一次 `os.stat`（`try/except OSError` 区分缺失），系统调用减半；`force` 全量分支用 `os.scandir` 的 `DirEntry.stat()` 复用源端 stat。收益有限但是纯本地改动，无风控风险。

### P2-1 临时清单清理不在 finally

L5137 `tempfile.mkstemp` 创建清单（已修复可预测路径问题），但清理只在 L5322 的正常路径执行。若 `Popen`、读线程或对账阶段抛异常，临时文件残留。建议把"创建清单 → rsync → 清理"整段包进 `try/finally`，`finally` 中 `os.remove`（吞 `OSError`）。

### P2-2 台账写失败告警的 logger 归属

`store._warn_write_failed`（L195）用 `logging.getLogger("rsync115sync.store")`（L201）输出节流 warning，而非宿主 `app.sdk.logging.logger`。需确认该 stdlib logger 的输出会进入插件日志/宿主日志体系；否则"写失败不再完全静默"的修复在实际日志里仍可能看不见。建议改用宿主 logger，或验证 root 传播确实落到插件日志。

### P2-3 可维护性：God class 与超长方法

ruff `C901`（阈值 10）命中 38 处，最高几个：

| 方法 | 位置 | 圈复杂度 |
|---|---|---|
| `_execute_sync` | `__init__.py:4778` | 125 |
| `_dispatch_command` | `commands.py:539` | 60 |
| `_api_health_check` | `__init__.py:2681` | 47 |
| `evaluate_params` | `health.py:197` | 33 |
| `_reply_strm_keyword` | `strm_ops.py:1502` | 25 |
| `_strm_scan` | `strm_ops.py:1315` | 24 |

类规模：`Rsync115Sync` 5548 行 / 97 方法，`StrmOpsMixin` 2747 行 / 47 方法，`CommandsMixin` 1027 行 / 13 方法。

不建议为拆而拆。优先把 `_execute_sync` 中的**纯判定**（候选过滤、批次结算、配额预扣/退还）继续下沉到 `paths.py`/`store.py` 风格的纯函数模块，并补 `_execute_sync` 端到端测试（TODO.md P1-3 已列此计划）——本轮 P0-1 正是这类分支缺陷，纯函数 + 测试能直接拦住。

### P3 低优先级清理

- **未使用导入（F401）**：`__init__.py` 的 `re` 及 `MAX_PATH_CHARS`/`P115_PAN_DIR_HINT`/`P115_PAN_MAPPING_FIELD`/`P115_STRM_COMMAND`/`P115_STRM_HELPER_PLUGIN`/`RETRY_KEYWORD_LIMIT`/`STRM_CHECK_INTERVAL`/`STRM_SCAN_LIMIT`/`filter_ignored`；`strm_ops.py` 的 `re`；`store.py` 的 `os`；`cd2_ops.py` 的 `CD2_API_URL_DEFAULT`/`CD2_QUERY_ENABLED_DEFAULT`；`commands.py` 的 `eventmanager`。注意部分是组合根注入/重导出用途，删除前确认无外部引用。
- **无占位符 f-string（F541，54 处）**：纯噪音，可批量去掉 `f` 前缀。
- **微优化**：`cleanup.py:189` `int()` 作用于已是 int 的值（RUF046）；`commands.py:981` 多次 `startswith` 可合并为 tuple（PIE810）；`cd2.py:546` `range(0, n)` 冗余 start（PIE808）；`cd2.py:563` 解包变量 `rest` 未用（RUF059）。
- **`tree_walk._scan` 递归**（L45）：极深目录理论上可触 `RecursionError`；媒体库目录深度通常远小于 1000，风险极低，可选改迭代栈。

## 已核查的误报 / 非问题

- **F821 `MessageType`（commands.py:45）/ `_PluginManager`（strm_ops.py:39-40）**：均由组合根 `__init__.py:186/188` 在导入期注入为模块全局，运行时存在；`_plugin_manager_cls` 还有包根优先 + 兜底解析。非缺陷。
- **B023 闭包捕获循环变量（`__init__.py:5202-5231`）**：rsync 读线程在进入下一轮循环前已 `join`，不存在跨轮次引用。安全。
- **S608 SQL 字符串构造（store.py 多处）**：`set_field/clear_field` 的 `field` 来自内部常量或 `LedgerFieldMap` 固定列；`count_where/query_where` 的 `where_sql` 由固定片段 + 参数化值构成，看板 `state` 用户输入只匹配固定枚举（cooling/ready/watching/suspect/broken），未知值不产生子句。**无 SQL 注入**。
- **S603 subprocess（`__init__.py:5171`）**：rsync 以列表参数调用、`shell=False`，路径来自配置/本地扫描，无 shell 注入。
- **S310 urlopen（cd2.py:776/779）**：调用前 `resolve_cd2_credentials` 已校验 `http/https`  scheme 并做 host 绑定，`file:` 等 scheme 不可达。
- **S324 sha1（strm.py:163）**：用于按钮回调的 10 字符 key 指纹（非密码学/完整性用途），sha1 在此可接受。
- **S112 try-except-pass（29 处）**：多为台账/通知/CD2 查询的降级容错，符合"辅助设施失败不中断同步主流程"的既定设计。

## 未覆盖 / 限制

- 前端 `src/`（Vue/JS）与 `dist/` 构建产物未审查。
- 未运行动态测试（缺宿主依赖、Python 版本不匹配）；性能收益为代码分析与源码注释实测数据推算。
- 审查基于分支 `374787c`；若后续合入 `main` 或继续改动，行号需重新核对。

> AI生成
