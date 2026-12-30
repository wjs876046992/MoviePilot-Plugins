# MoviePilot-Plugins 扫描报告：p115strmhelper / rsync115sync

- 仓库：`https://github.com/wjs876046992/MoviePilot-Plugins`（`main`）
- 范围：`plugins.v3/p115strmhelper`（201 个源 `.py`，约 51,189 行；另有 99 个测试文件）、`plugins.v3/rsync115sync`（17 个 `.py`，约 15,928 行）；未拉取 `wheels/` 下 104 个 `.whl` 二进制
- 方法：ruff 0.17.8（`E9/F/B/S/ASYNC/PIE/RUF/C901` 规则）+ 人工通读关键链路；未运行插件、未执行测试（本机为 Python 3.12，插件要求 `>=3.14` 且有宿主依赖），以下运行时影响均为基于代码的推断
- 总体结论：两个插件整体成熟度较高（台账 SQLite/WAL、限流退避、失败清单收敛、strm 观察期、较多测试与设计注释）。本次给出 **1 个正确性缺陷、3 个性能优化、3 个健壮性问题、3 个低优先级改进**，建议顺序：P0 → P1 → P2。

---

## 优先级总览

| 编号 | 级别 | 插件 | 位置 | 摘要 |
|---|---|---|---|---|
| P0-1 | 正确性 | rsync115sync | `__init__.py:5359-5378, 5471-5476` | 目录不可用（挂载掉线）时，补传队列条目被永久移出，且不进失败清单 |
| P1-1 | 性能 | rsync115sync | `__init__.py:5736-5817` | 对账阶段每文件 2 次 FUSE `stat` 且串行；注释实测 102 个文件耗时 3.5 分钟 |
| P1-2 | 健壮性 | rsync115sync | `__init__.py:5134-5138, 5312-5316` | 用可预测的 `/tmp/rsync_files_<秒>_<idx>.txt`，异常/并发时残留或互相覆盖 |
| P1-3 | 性能 | p115strmhelper | `core/cache.py:211-226`、`helper/r302/__init__.py:550-554` | `same_playback` 下 `count_by_pick_code` 每次全量遍历 302 缓存（最多 8096 条） |
| P2-1 | 性能/稳定 | p115strmhelper | `api.py:923-1048`、`core/p115.py:330-355` | async 路由中直接调用同步 DB/网络查询，会阻塞事件循环 |
| P2-2 | 性能/健壮性 | rsync115sync | `store.py:162-209` | 每次 SQLite 读写都新建连接并重复执行 `PRAGMA journal_mode=WAL`；写失败静默 |
| P2-3 | 健壮性 | p115strmhelper | `helper/strm/full/__init__.py:1135-1138, 278-282` | 等待本地全量扫描无超时；扫描线程非 daemon，挂载卡死会让全量同步永久挂起 |
| P3-1 | 性能 | p115strmhelper | `helper/life/client.py:2249-2262` | 生活事件循环内每条事件重复解析两份扩展名配置 |
| P3-2 | 维护性 | 两者 | `__init__.py` / `strm_ops.py` 等 | 超长方法（`_execute_sync` 958 行、复杂度 126；`_dispatch_command` 60 等） |
| P3-3 | 性能 | rsync115sync | `__init__.py:1831-1849` | 源端游标扫描每 30 分钟 `os.walk` + 每文件独立 `os.stat` |

---

## P0-1（正确性）补传遇到挂载不可用时，条目从队列和失败清单同时"消失"

**位置**：`plugins.v3/rsync115sync/__init__.py:5359-5378`、`5471-5476`

`_execute_sync` 中，源/目标目录不可用时走 `if not audit_valid:` 分支：

```python
unsettled_keys.update(attempted_keys)          # 5365：不会进入失败清单（5491 处跳过）
...
elif mode in ("ready", "retry", "backfill"):
    # 注释：它们仍留在原队列，下一轮继续判
    total_missing.extend(attempted_keys)
if mode == "backfill":
    for rel_p in pair_files:
        k = f"{pair_name}:{rel_p}"
        if k not in self._backfill_done_keys:
            self._backfill_done_keys.add(k)     # 5373-5377：却又标记为"已完成"
```

本轮结束时的 `5471-5476` 会按 `_backfill_done_keys` 从持久化的 `_backfill_queue` 里删掉这些 key 并落盘。结果：

- 条目从 `_backfill_queue` 被移除（下一轮不会继续判，与 5370 行注释相反）；
- 同时因为 `k in unsettled_keys`，它们也不进 `round_failed` / 失败台账；
- 挂载抖动一次，这一批补传任务就彻底脱离跟踪，只能等下次全量扫描重新发现。

**建议修复**：删除 5373-5377 的 `if mode == "backfill": ... _backfill_done_keys.add(k)` 分支（该分支只在 `not audit_valid` 内，语义上本来就不该算完成）；补一条"目标目录不存在 + mode=backfill"的单测，断言 `_backfill_queue` 长度不变且失败清单无新增。

---

## P1-1（性能）对账阶段 FUSE `stat` 次数过多且完全串行

**位置**：`plugins.v3/rsync115sync/__init__.py:5736-5817`（增量分支 5757-5777，全量分支 5784-5816）

代码里的实测注释（5380-5383）："102 个文件 rsync 只跑 2 秒（全秒传），随后对账用了 3 分半"。

增量对账每个文件依次执行：

```python
if self._is_ignored(key) or not os.path.exists(src_f): ...   # stat 1（源）
if not os.path.exists(dest_f): ...                           # stat 2（目标，CD2 FUSE）
if os.path.getsize(src_f) != os.path.getsize(dest_f): ...    # stat 3（源）+ stat 4（目标 FUSE）
```

即每个文件 **2 次 CD2 挂载点 `stat`**，顺序执行。按 102 个文件、204 次 FUSE stat 反推，单次约 1 秒，与 3.5 分钟完全吻合；源码目录的 2 次本地 stat 是重复的。`force` 全量对账更重：`os.walk` 后再 `exists(dest)+getsize(src)+getsize(dest)`。

**优化建议**（按收益排序）：

1. **合并 stat**：每端只做一次 `os.stat`，用 `try/except OSError` 区分 missing；`src.st_size` 与 `dst.st_size` 直接比较。单文件从 4 次减为 2 次（目标端 FUSE stat 次数不变，但源端减半）。
2. **目标端有界并发探测**：用 `ThreadPoolExecutor(max_workers=4~8)` 并行对 `pair_files` 做目标端 `stat`（先 `stat` 源端拿到 size 与存在性，再并发 `stat` 目标端）。此做法把串行等待变为并发，对 3.5 分钟这类场景是数量级改善。
3. `force` 全量对账用 `os.scandir` 递归替代 `os.walk`，复用 `DirEntry.stat()`，避免对源文件重复 `os.stat`。
4. 并发数应可配置并尊重风控：默认 4，退避期或限流开关开启时退回串行；`stat` 是否触发 115 API 取决于 CD2 元数据缓存，需在真机实测确认不会放大风控。

**预期**：对账阶段耗时明显下降（按 5380 行实测数据与 4 路并发估算，3.5 分钟可压到几十秒量级；需实测确认 CD2 侧承受能力）。

---

## P1-2（健壮性）`/tmp` 临时清单文件路径可预测、无 `finally`、跨实例可能冲突

**位置**：`plugins.v3/rsync115sync/__init__.py:5134-5138`、`5312-5316`

```python
temp_list_file = f"/tmp/rsync_files_{int(time.time())}_{idx}.txt"
with open(temp_list_file, "w", encoding="utf-8") as f: ...
...
if temp_list_file and os.path.exists(temp_list_file):
    try: os.remove(temp_list_file) ...
```

问题：
- 文件名只含秒级时间戳和映射序号：同一秒内两个插件实例/重载后的旧线程并跑会互相覆盖或互删，导致 rsync 读到别人的清单；
- 共享 `/tmp` 下可预测文件名有符号链接跟随风险（Python `open` 会跟随已存在的符号链接）；
- `Popen` 之前若抛异常，或读线程阶段异常，文件不会清理；
- 非 Linux 环境（无 `/tmp`）直接不可用。

**建议**：改用 `tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix=f"rsync115sync-{os.getpid()}-", suffix=".txt", dir=<插件数据目录或 tempfile.gettempdir()>, delete=False)`，整段传输包在 `try/finally` 中删除。

---

## P1-3（性能）`same_playback` 下 302 缓存计数是 O(全缓存)

**位置**：`plugins.v3/p115strmhelper/core/cache.py:160-232`、`helper/r302/__init__.py:550-554`

`R302Cache.count_by_pick_code` 通过 `async for key_str, _ in self._cache.items(region=...)` 遍历整个缓存、逐 key 做前缀匹配。缓存 `maxsize=8096`，若宿主缓存后端是 Redis，这就是一次远程全量扫描。

`get_downurl_open` 在缓存 miss 并拿到互斥锁后：

```python
if configer.get_config("same_playback") and await r302cacher.count_by_pick_code(pickcode) > 0:
    post_pickcode = await self.get_pickcode_for_copy(pickcode)
```

即每台新设备/每个新 UA 首次播放同一文件，都会先做一次 O(N) 扫描。请求越多、缓存越满，延迟越高，且占用事件循环。

**建议**：为 `R302Cache` 增加按 `pick_code` 的二级索引（例如内存 `dict[pick_code, set[(ua, expire_at)]]`，`set()` 时登记、读取时惰性剔除过期项、`clear()` 时清空）；或让宿主缓存提供前缀匹配 API；`count_by_pick_code` 只查索引。

---

## P2-1（性能/稳定）async 路由里执行同步 DB/115 查询会阻塞事件循环

**位置**：`plugins.v3/p115strmhelper/api.py:923-1048`（`_resolve_pickcode_from_args`，第 995 / 1019 / 1043 行三处调用）、`core/p115.py:330-355`

`redirect_url_get_path`（`async def`）直接调用同步的 `_resolve_pickcode_from_args`：
- 路径分支 → `get_pickcode_by_path` → `FileDbHelper.get_by_path`（同步 SQLAlchemy 查询）；DB 未命中时 `get_id(...)` + `client.to_pickcode(...)`，均为同步 115 网络调用；
- 数字 ID 分支 → `servicer.client.to_pickcode(file_id)`，同步网络调用。

在 ASGI 事件循环中，这意味着路径模式 STRM 的每次播放请求都可能卡住整个服务（其他 302 跳转、看板 API 一起等）。

**建议**：改为 `await asyncio.to_thread(Api._resolve_pickcode_from_args, args, pickcode)`；给 `(path 或 id) → pickcode` 加 TTL/LRU 缓存（路径→pickcode 基本不变，可缓存数小时）；无缓存命中的路径再走线程。

---

## P2-2（性能/健壮性）rsync115sync 的 SQLite 每次操作新建连接并重复设置 WAL

**位置**：`plugins.v3/rsync115sync/store.py:162-209`

```python
def _connect(self):
    conn = sqlite3.connect(self.path, timeout=30)
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA journal_mode=WAL")      # 每次连接都执行
```

`journal_mode=WAL` 是数据库文件的持久属性，建库时执行一次即可；每次 `_write/_query/_write_count` 都重新执行会产生额外锁竞争与开销。看板 `/status` 一次轮询会触发 `_count_queue` + `_ledger_overview` 多次查询（每次一条新连接），批量同步时 upsert + 事件流水也会产生成百上千次连接。另 `_write` 的 `except Exception: return False` 完全静默，台账写失败在日志里不可见。

**建议**：
1. 在 `_init_schema` 中执行一次 `PRAGMA journal_mode=WAL`，并加 `PRAGMA synchronous=NORMAL`（WAL 下安全且减少 fsync）；
2. 按线程缓存连接（`threading.local()` + `check_same_thread=False` 不需要，因每线程自用），或至少在 `_connect` 去掉重复的 `journal_mode` PRAGMA；
3. `_write/_write_count` 失败时 `logger.warning/ debug` 一次（避免刷屏），便于发现"台账静默降级"。

---

## P2-3（健壮性）全量 STRM 同步等待本地清理扫描无超时

**位置**：`plugins.v3/p115strmhelper/helper/strm/full/__init__.py:1135-1138`、`251-284`

```python
if self.remove_unless_strm:
    while local_tree_task_thread.is_alive():
        logger.info("【全量STRM生成】扫描本地媒体库运行中...")
        sleep(10)
```

`__remove_unless_strm_local` 的线程是非 daemon 的（`Thread(target=..., args=...)` 未设 `daemon=True`）。若本地媒体库在 SMB/NFS/FUSE 挂载上发生卡顿（NAS 常见），该线程可能长期不返回，全量同步线程永久停在循环里，占用 `_full_sync_running` 状态、阻塞后续增量/一次性任务，并阻止进程退出。

**建议**：设置截止时间（如可配置 10 分钟或按目录规模估算），超时记 warning、跳过本轮失效 STRM 清理并继续后续流程；扫描线程设 `daemon=True`；`local_tree_task_thread.join(timeout=...)`。同理，`finally` 中的 `collector_thread.join()`、`result_queue.join()`（1115-1116、1229-1230）建议在 collector 线程外层加兜底，避免 collector 意外退出时主线程永久等 `task_done`。

---

## P3-1（性能）生活事件循环内重复解析配置

**位置**：`plugins.v3/p115strmhelper/helper/life/client.py:2249-2262`

`for event in reversed(events_batch):` 循环体内每处理一条事件就重新执行：

```python
self.rmt_mediaext = [f".{ext.strip()}" for ext in configer.get_config("user_rmt_mediaext").replace("，", ",").split(",")]
self.rmt_mediaext_set = set(self.rmt_mediaext)
self.download_mediaext_set = {...}
```

事件多时是纯重复计算。把它们提到循环外（或配置更新时缓存）即可。

---

## P3-2（维护性）超长方法与复杂度

ruff `C901`（阈值 40）结果：

| 插件 | 方法 | 行数 | 圈复杂度 |
|---|---|---|---|
| rsync115sync | `_execute_sync`（`__init__.py:4777`） | 958 | 126 |
| rsync115sync | `_dispatch_command`（`commands.py:539`） | 491 | 60 |
| rsync115sync | `_api_health_check`（`__init__.py:2680`） | 244 | 47 |
| p115strmhelper | `u115_open.upload`（`core/u115_open.py:279`） | 652 | 62 |
| p115strmhelper | `generate_strm_files`（`helper/strm/full/__init__.py:795`） | 458 | 52 |
| p115strmhelper | `_create`（`helper/life/client.py:547`） | 385 | 50 |
| p115strmhelper | `p115disk.upload`（`core/p115disk.py:91`） | 554 | 49 |

不必为拆而拆：建议优先把 `_execute_sync` 中**纯判定**（候选过滤、结算出队、配额判定）继续下沉到 `paths.py` 这类纯函数模块，并为 `_execute_sync` 补端到端测试（TODO.md 的 P1 第 3 项已有此计划），这样 P0 这类分支缺陷能被测试直接拦住。

---

## P3-3（性能）源端游标扫描每次全量 `os.walk` + 每文件 `stat`

**位置**：`plugins.v3/rsync115sync/__init__.py:1831-1849`

默认每 30 分钟对每个映射全目录遍历，每个文件调用 `_ingest_stamp(full)`（内部一次 `os.stat`）。几十万文件的库上每次都是数万次 stat。可改用 `os.scandir` 递归，利用 `DirEntry.stat()` 的缓存（Windows 与部分文件系统上为免费信息），减少路径解析与重复 stat。优先级不高，属"顺手可做"。

---

## 附：ruff 结果中已核实为误报/无需处理的项

- `rsync115sync/commands.py:45 F821 MessageType`：组合根 `__init__.py:185` 在导入时注入 `commands_mod.MessageType`，运行时正常。
- `__init__.py:5188-5221 B023`（闭包捕获循环变量）：读取线程在进入下一轮循环前已 `join`，不存在跨轮次引用。
- `p115strmhelper` 的 B02/B00 等告警集中在 `tests/` 目录，不影响运行时代码。
- `S608` 动态 SQL 告警：`store.py` 的列名/状态值来自内部常量映射，`legacy.py`/`_sqlitedict.py` 的拼接来自固定表名或内部 key，未见用户可控输入直入 SQL。

## 未覆盖 / 限制

- 未拉取、未审查 `wheels/` 内的编译产物（Rust 扩展 `full_strm_sync` 等）。
- 未运行插件与测试套件；所有性能收益为代码分析与源码注释中的实测数据推算，实施后需在 NAS 真机复测。
- 未做前端 `src/` 与 `dist/` 的性能/构建审查（本轮聚焦两个插件的后端逻辑）。

> AI生成
