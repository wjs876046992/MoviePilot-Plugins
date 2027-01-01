"""
文件台账：SQLite 持久化层（唯一的有状态存储）。

File ledger: the plugin's SQLite persistence layer.

## 为什么换成 SQLite（而不是继续用 save_data 字典）

改造前有 **18 个 `save_data` 字典**，其中 5 个是"与文件有关的状态"
（`pending_queue` / `strm_watch` / `strm_suspects` / `ignored_files` /
`strm_gen_requested`）。它们的问题是**同一个文件的信息散在多个字典里**：

    某文件上传失败 → 它同时出现在 strm_watch 里（旧）、strm_suspects 里（新）、
                     可能还有 strm_gen_requested 里（补生成过）
    → 探查"这个文件到底怎么了"要在三个字典之间对照
    → 每个字典的清理时机不同（`_prune_orphan_gen_markers` 就是为"孤儿标记"专门写的）
    → 加任何新状态都要想清楚"这个字典要不要同步清理"

换成一个 `files` 表、一行一个文件、一个 `status` 字段贯穿全生命周期后，
"这个文件现在处于什么状态"变成一个字段的取值，不再是三个字典的交叉推断。

## 设计要点

1. **一行一个文件**，主键是队列 key（`映射名:相对路径`）—— 与全插件既有口径一致。
2. **`status` 是唯一的状态权威**，取值见 `STATUS_*`。流转是**线性**的，不回退。
3. **`events` 表只增不改**：排查"这个文件经历过什么"时不用猜。
4. **`meta` 表放迁移标记**，保证旧的 `save_data` 数据只导入一次。
5. 所有写操作走 `_write()`，统一 `commit` 与异常兜底 —— 台账写失败绝不能让
   同步流程崩掉（宁可丢一条记录，也不能中断正在进行的传输）。

## 数据落在哪三处（2026-09-26 在真机上逐处核实过）

| 数据 | 位置 | 内容 |
|---|---|---|
| **文件台账** | `<插件数据目录>/ledger.sqlite3`（**本插件自己的文件**） | 一行一个文件的全生命周期（本模块） |
| **用户配置** | 宿主 DB 的 `plugininstance.config_data` 列 | 开关 / cron / `sync_pairs` / 扩展名… |
| **运行态小状态** | 宿主 DB 的 `plugindata` 表（`save_data` 的落点） | 见下表 |

⚠️ **宿主 DB 不一定是 SQLite**：实测那台 NAS 上 `DB_TYPE=postgresql`
（`mp_postgres:5432/moviepilot`）。容器里那个 `/config/user.db` 是**空壳**
（只有 3 个无关插件的行）—— 排查配置问题时别被它误导。
`plugininstance` / `plugindata` 这两张表在两种 DB 里同名。

⚠️ **配置的落点也不唯一**：多数插件在 `systemconfig` 的 `plugin.<名字>` 键里，
而本插件在 `plugininstance.config_data`。宿主有两条保存路径
（见 `_refresh_scheduler_after_config_save` 的说明），排查时两处都要看。

## 与 `save_data` 的分工（不要混）

台账只放**与文件有关**的状态。以下仍是 `save_data`，因为它们不是"某个文件的状态"：

    upload_window_count / upload_blocked_until / last_force_ts   —— 限流窗口
    source_cursor / source_scan_last                            —— 扫描游标
    webhook_stat                                                —— 运行态计数
    strm_notified                                               —— 通知闩锁

判据：如果一个值的变化**必然伴随某个文件的处理**，它属于台账；否则留在 `save_data`。

⚠️ `source_cursor` 是**记账**（"我看到哪里了"），不是查询条件。已明确**不做成
可编辑字段**：实测往回拨游标会让已同步完成的文件**重新入队**
（队列幂等只在条目仍在队列时生效，而同步成功后台账行已被删除），
代价是重传或每轮空转 + 重复通知。要"捞一批老文件"请用「存量补传」——
它按**状态**（从未处理过）筛，而不是按时间猜。
"""

from __future__ import annotations

import json
import os
import sqlite3
import logging
import threading
import time
from collections.abc import MutableMapping
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

# ---- 状态取值 ------------------------------------------------------------
# 每个取值都对应"这个文件此刻该被怎样处理"。
#
# ⚠️ **终态留行**（v0.6.0 起）：文件走完流程后改成 `done`，**不再删行**。
# 此前是删行 + 靠 `synced_at` 回答"是否曾成功"，但删行会把 `synced_at` 一起删掉，
# 于是 `/status` 的 `ledger.synced_files` 随文件完成而**减少** —— 一个宣称
# "累计成功数"的指标实际是"当前仍在跟踪且曾成功的数量"。留行之后它才是累计值，
# 而且"任取一个文件，一处就能回答它走到哪一步"这个目标才成立。
# 代价是表会随媒体库增长（十万级约几 MB），**刻意不做保留期清理**：
# 清理会重新引入"这个文件去哪了"的不可解释性。
#
# ⚠️⚠️ **跨状态迁移的铁律**：PQ / SW / SS 是**同一张表的三个视图**，
# 一个 key 只有一行。因此「从旧视图 pop + 往新视图赋值」= **删行重建**，
# 会把正交列（synced_at / gen_requested_at / ingest_source / src_mtime）全部丢掉。
# 正确写法是 **先写目标视图（upsert 同行改 status），再 `forget_key(源视图, key)`
# 只摘缓存**。`pop` 只用于**真正不再跟踪**的场合（源端已删、被忽略、非视频脏数据）。
# 这条规则曾造成两个静默 bug：重传成功后观察行被删（重载即丢观察）、
# 补生成标记在移回观察期时丢失（重载后退回普通宽限期）。
# The three mappings are views over ONE row per key: pop-then-set deletes and
# recreates the row, silently dropping orthogonal columns. Write the target view
# first, then forget the source cache. pop is only for genuine untracking.
STATUS_CANDIDATE = "candidate"            # 已发现、正在等冷却结束
STATUS_PENDING_VERIFY = "pending_verify"  # 已同步，等待宽限期后查 strm
STATUS_SUSPECT = "suspect"                # 宽限期到仍无 strm —— 待人工处理（自带完整告警/催办/恢复状态机，与 failed 分开）
STATUS_FAILED = "failed"                  # 对账判定缺失/残缺 —— 唯一的传输失败态（fail_reason 区分成因）
STATUS_DONE = "done"                      # 终态：已送达（strm 已出现，或本就不需要 strm）

# ⚠️ 没有 `ignored` 状态（v0.7.0 删除）：忽略的真相源是 `_ignored_rules`
# （支持 exact / contains 的**规则**），台账装不下"某剧名"这类模式规则。
# 此前台账里另有一份 status='ignored' 的**文件行**，于是同一个"已忽略"有两份
# 存储：新增忽略只写规则、不写行，`/items` 与「已忽略」页长期不一致。
# 迁移方式：把遗留的 ignored 行一次性转成 exact 规则并删行（见 __init__
# 的 `_migrate_ignored_rows_to_rules`）。
ALL_STATUSES = (
    STATUS_CANDIDATE, STATUS_PENDING_VERIFY,
    STATUS_SUSPECT, STATUS_FAILED, STATUS_DONE,
)

# 「活跃」状态：需要被载入内存视图、需要被巡检与看板默认展示的那些。
# `done` 刻意不在其中 —— 十万级终态行不该进内存，也不该出现在看板默认列表里。
# Active statuses get an in-memory view; `done` deliberately does not.
ACTIVE_STATUSES = (
    STATUS_CANDIDATE, STATUS_PENDING_VERIFY,
    STATUS_SUSPECT, STATUS_FAILED,
)

# `failed` 的成因（fail_reason 列取值）。⚠️ `no_strm` **不在**这里 ——
# 宽限期到仍无 strm 走 `suspect`，那套告警/催办/补生成/恢复状态机是独立的，
# 并进 failed 会重写 strm_ops 全部按 suspect 分支的逻辑（0.7.0 有意不做，
# 见 DEVELOPMENT §4.0t 的否决记录）。
FAIL_MISSING = "missing"    # 目标端不存在
FAIL_CORRUPT = "corrupt"    # 大小不一致 / stat 失败

# 入库来源：两条并列的入库通道（见 __init__.py 的「入库入口一览」）。
# 记下来是为了能回答"是扫描漏了还是 webhook 漏了"。
SOURCE_SCAN = "scan"
SOURCE_WEBHOOK = "webhook"
# 旧数据迁移进来时无法追溯来源，统一标成它（区别于上面两个"实时"来源）。
SOURCE_LEGACY = "legacy"

_SCHEMA_VERSION = 1


class Store:
    """
    文件台账。所有方法都是**幂等**的，重复调用不会产生重复行或错误。

    Idempotent by design: the plugin may retry the same operation (a webhook
    resend, a re-run of the sweep), and storage must not care.
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        # ⚠️ 构造**不能抛异常**。台账是辅助设施：它打不开时相关功能应降级为
        # 空操作，而不是让插件加载失败（那会让整个同步功能都不可用 ——
        # 用户看到的现象是"插件装不上了"，与"账本坏了"完全不成比例）。
        # `_init_schema` 失败后仍留一个可用的对象，后续读写各自兜底返回空。
        self.usable = False
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._init_schema()
            self._upgrade_schema()
            self.usable = True
        except Exception:
            pass

    # ---- 连接 --------------------------------------------------------
    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        # 与 animeupscale 同口径：等锁 30 秒、WAL 模式（读不阻塞写）。
        # `journal_mode=WAL` 是数据库文件的**持久属性**，只在 `_init_schema`
        # 建库时设一次即可；每次连接重跑会在高并发读写交替时额外抢文件级锁。
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _write(self, sql: str, params: Iterable[Any] = ()) -> bool:
        """
        单条写操作。**失败返回 False 而不抛异常** —— 台账是辅助设施，
        它出问题绝不能让正在进行的同步流程中断（那才是真正丢数据的事）。

        ⚠️ 返回值是**布尔**，不是行数 —— 绝大多数调用方（`upsert` / `delete` /
        `set_field`）只关心"成没成"。需要行数的（如 `prune_events`）自己走
        `conn.total_changes`，见 `_write_count`。这个区别曾经害过一次：
        旧的事件裁剪方法直接转发了本函数的返回值，于是日志打出
        「事件流水已裁剪 **True** 条」—— 那句日志既无法读出信息，
        又掩盖了"到底裁没裁"这个唯一有用的信号。
        Boolean, not a row count: a caller that needs the count (see
        `_write_count`) must not forward this return value into a message.
        """
        try:
            with self._connect() as conn:
                conn.execute(sql, tuple(params))
            return True
        except Exception as exc:
            self._warn_write_failed("write", exc)
            return False

    def _warn_write_failed(self, kind: str, exc: Exception) -> None:
        """写失败节流告警：台账写失败不该打断同步，但也不能在日志里完全隐形。

        优先走宿主 logger（进入插件日志体系）；本模块刻意不在导入期依赖宿主，
        以便无后端环境独立加载测试，故宿主 logger 在调用时懒解析，缺失则退回
        标准库 logger（仍会向 root 传播）。
        """
        now = time.time()
        last = getattr(self, "_last_write_warn_ts", 0.0)
        if now - last >= 300:
            self._last_write_warn_ts = now
            msg = f"[Rsync115Sync] ⚠ 台账 {kind} 写库失败（5 分钟内只告警一次）：{exc}"
            try:
                from app.sdk.logging import logger as _host_logger
                _host_logger.warning(msg)
            except Exception:
                logging.getLogger("rsync115sync.store").warning(msg)

    def _write_count(self, sql: str, params: Iterable[Any] = ()) -> int:
        """
        像 `_write` 一样写，但返回**受影响行数**（失败返回 0）。

        Same as `_write` but returns how many rows changed (0 on failure).
        """
        try:
            with self._connect() as conn:
                before = conn.total_changes
                conn.execute(sql, tuple(params))
                return conn.total_changes - before
        except Exception as exc:
            self._warn_write_failed("write_count", exc)
            return 0

    def _query(self, sql: str, params: Iterable[Any] = ()) -> List[sqlite3.Row]:
        try:
            with self._connect() as conn:
                return list(conn.execute(sql, tuple(params)))
        except Exception:
            return []

    # ---- 建表 --------------------------------------------------------
    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS files (
                    key              TEXT PRIMARY KEY,
                    pair             TEXT NOT NULL,
                    rel_path         TEXT NOT NULL,
                    status           TEXT NOT NULL,
                    -- 入库来源（scan / webhook / legacy），用于区分两条通道的可靠性
                    ingest_source    TEXT NOT NULL DEFAULT 'legacy',
                    -- 源文件 mtime：用于判断"文件后来又被改过"（改了就该重新走一遍）
                    src_mtime        REAL,
                    -- 各阶段时刻。**冷却/宽限期都按这里的字段计时**，
                    -- 不再另存一份时间戳（那是"双钟问题"的来源）
                    enqueued_at      REAL,
                    synced_at        REAL,
                    verified_at      REAL,
                    gen_requested_at REAL,
                    retry_count      INTEGER NOT NULL DEFAULT 0,
                    -- 重试预算耗尽时刻（NULL=未达上限）。达上限后移出自动重试，
                    -- 但仍留在 failed 清单等人工处理；手动重试清零（NULL）。
                    exhausted_at     REAL,
                    last_error       TEXT,
                    -- failed 的成因（missing / corrupt）。与 status 同生命周期：
                    -- 成功离开 failed 时清空（clear_fail_reason）。
                    fail_reason      TEXT,
                    -- 疑似来源（watch / scan）。改造前放在
                    -- `_strm_suspects[key]["origin"]`：这条疑点是同步后观察判出来的、
                    -- 还是主动扫描扫出来的 —— 可信度不同，看板要显示。
                    origin           TEXT,
                    updated_at       REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_files_status ON files(status);
                CREATE INDEX IF NOT EXISTS idx_files_pair   ON files(pair);
                -- 看板分页用：按状态过滤后还要按 updated_at 排序。只有单列 status
                -- 索引时，SQLite 取出行后仍要做一次临时排序；十万级终态留行之后
                -- 这个排序会成为每次刷新看板的主要成本。
                CREATE INDEX IF NOT EXISTS idx_files_status_updated
                    ON files(status, updated_at);

                -- 事件流水：只增不改。排查"这个文件经历过什么"时不用猜。
                CREATE TABLE IF NOT EXISTS events (
                    id     INTEGER PRIMARY KEY AUTOINCREMENT,
                    key    TEXT NOT NULL,
                    at     REAL NOT NULL,
                    action TEXT NOT NULL,
                    detail TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_events_key ON events(key);
                CREATE INDEX IF NOT EXISTS idx_events_at ON events(at);

                -- 迁移标记与其它单值元数据
                CREATE TABLE IF NOT EXISTS meta (
                    k TEXT PRIMARY KEY,
                    v TEXT
                );

                -- 待删种子：中转清理后要删除的 qB/TR 任务（key = 映射名:种子 hash）
                CREATE TABLE IF NOT EXISTS torrent_cleanup (
                    key             TEXT PRIMARY KEY,
                    pair            TEXT NOT NULL,
                    hash            TEXT NOT NULL,
                    downloader      TEXT,
                    torrent_name    TEXT,
                    videos          TEXT,
                    resolved        INTEGER NOT NULL DEFAULT 0,
                    attempts        INTEGER NOT NULL DEFAULT 0,
                    last_error      TEXT,
                    failed_notified INTEGER NOT NULL DEFAULT 0,
                    created_at      REAL NOT NULL,
                    updated_at      REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_torrent_cleanup_pair
                    ON torrent_cleanup(pair);
                """
            )
            # WAL 是数据库文件的持久属性，仅在建库时设置一次（_connect 不再每次重设）
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")

    def _upgrade_schema(self) -> None:
        """
        给**已存在**的台账补新增列。

        第 1 批已经部署过，用户机器上可能已有 `ledger.sqlite3`；
        `CREATE TABLE IF NOT EXISTS` 不会给已有表加列，因此必须显式补。
        `ALTER TABLE ADD COLUMN` 重复执行会报错，所以先查 `PRAGMA table_info`。

        Idempotent ADD COLUMN for ledgers created by an earlier build.
        """
        # ⚠️ 只补**当前版本真正会写**的列。历史上有过一列 `dest`（云端可见性
        # 结论），它随那整套判定一起删了 —— 已经建过表的机器上那一列会留着，
        # 空着不碍事；这里不再补，免得新库上凭空多出一列没人写的字段。
        # Only columns the current build actually writes are added here.
        want = {"files": [("origin", "TEXT"), ("fail_reason", "TEXT"),
                          ("exhausted_at", "REAL")]}
        try:
            with self._connect() as conn:
                for table, cols in want.items():
                    have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
                    for name, decl in cols:
                        if name not in have:
                            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
        except Exception:
            pass

    # ---- meta --------------------------------------------------------
    def get_meta(self, key: str) -> Optional[str]:
        rows = self._query("SELECT v FROM meta WHERE k = ?", (key,))
        return rows[0]["v"] if rows else None

    def meta_keys(self, prefix: str = "") -> List[str]:
        """列出指定前缀的 meta 键名（用于清理已删除映射遗留的标记）。"""
        if prefix:
            rows = self._query(
                "SELECT k FROM meta WHERE k LIKE ? ORDER BY k", (prefix + "%",))
        else:
            rows = self._query("SELECT k FROM meta ORDER BY k")
        return [str(r["k"]) for r in rows]

    def set_meta(self, key: str, value: str) -> bool:
        return self._write(
            "INSERT INTO meta(k, v) VALUES(?, ?) "
            "ON CONFLICT(k) DO UPDATE SET v = excluded.v",
            (key, str(value)),
        )

    # ---- 文件行 ------------------------------------------------------
    @staticmethod
    def split_key(key: str) -> tuple:
        """
        把队列 key 拆成 (映射名, 相对路径)。

        ⚠️ 只按**第一个**冒号拆：任务名本身可以含冒号（`paths.split_pair_key`
        已注明这一点）。用 `split(":", 1)` 与全插件口径一致。
        """
        pair, _, rel = str(key).partition(":")
        return pair, rel

    def upsert(self, key: str, status: str, *, pair: str = "", rel_path: str = "",
               ingest_source: Optional[str] = None, src_mtime: Optional[float] = None,
               enqueued_at: Optional[float] = None, synced_at: Optional[float] = None,
               verified_at: Optional[float] = None,
               gen_requested_at: Optional[float] = None,
               origin: Optional[str] = None,
               last_error: Optional[str] = None,
               fail_reason: Optional[str] = None,
               retry_count: Optional[int] = None,
               exhausted_at: Optional[float] = None) -> bool:
        """
        插入或更新一行。**只覆盖显式传入的字段**（None 表示"不动"），
        因此调用方不必先读一遍再写 —— 避免读改写竞态。

        ⚠️ `ingest_source` 也走"不动"语义（v0.6.0 修正）：此前它是
        `= excluded.ingest_source` 且默认值为 `legacy`，于是**每一次改状态**
        （登记观察、转疑似、移回观察期）都会把入库来源悄悄重置成 `legacy`，
        "是扫描漏了还是 webhook 漏了"这个问题从此再也答不出来。
        现在：INSERT 时缺省补 `legacy`，UPDATE 时只在显式传值才覆盖。
        `retry_count` / `exhausted_at`（v0.8.1 重新接线）：重试预算的两列。
        `retry_count` 是**覆盖**语义（显式传值才算，缺省保持旧值 —— 但值为
        None 与值为 0 都能用 COALESCE 表达，因为 None=不动、0=显式清零）；
        `exhausted_at` 达上限时写时间戳、手动重试清零用 NULL —— 但 upsert 的
        COALESCE **写不了 NULL**（同 `clear_field` 的教训），所以"清零"必须走
        `clear_field("exhausted_at")`，不在这里表达。
        `fail_reason`（v0.7.0）与 status `failed` 配套：记录缺失/残缺成因。
        它与 status 同生命周期（成功离开 failed 时必须清空），所以走 upsert
        而不是列视图 —— `clear_fail_reason` 负责清空。
        """
        now = time.time()
        if not pair or not rel_path:
            p, r = self.split_key(key)
            pair = pair or p
            rel_path = rel_path or r
        try:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO files (key, pair, rel_path, status, ingest_source,
                                       src_mtime, enqueued_at, synced_at, verified_at,
                                       gen_requested_at, last_error, fail_reason,
                                       retry_count, exhausted_at,
                                       origin, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET
                        status           = excluded.status,
                        -- COALESCE：新值为 NULL 时保留旧值（"不动"语义）
                        ingest_source    = COALESCE(?, files.ingest_source),
                        src_mtime        = COALESCE(excluded.src_mtime, files.src_mtime),
                        enqueued_at      = COALESCE(excluded.enqueued_at, files.enqueued_at),
                        synced_at        = COALESCE(excluded.synced_at, files.synced_at),
                        verified_at      = COALESCE(excluded.verified_at, files.verified_at),
                        gen_requested_at = COALESCE(excluded.gen_requested_at, files.gen_requested_at),
                        last_error       = COALESCE(excluded.last_error, files.last_error),
                        fail_reason      = COALESCE(excluded.fail_reason, files.fail_reason),
                        retry_count      = COALESCE(?, files.retry_count),
                        exhausted_at     = COALESCE(excluded.exhausted_at, files.exhausted_at),
                        origin           = COALESCE(excluded.origin, files.origin),
                        updated_at       = excluded.updated_at
                    """,
                    (key, pair, rel_path, status, ingest_source or SOURCE_LEGACY,
                     src_mtime, enqueued_at,
                     synced_at, verified_at, gen_requested_at, last_error, fail_reason,
                     # INSERT 分支：NOT NULL DEFAULT 0，显式 None 会违反约束，
                     # 缺省补 0（DEFAULT 只在省略列时生效，显式 NULL 不触发）。
                     retry_count if retry_count is not None else 0,
                     exhausted_at,
                     origin, now,
                     # UPDATE 分支用的独立参数：None 才能表达"不动"
                     ingest_source, retry_count),
                )
            return True
        except Exception:
            return False

    def clear_fail_reason(self, key: str) -> bool:
        """
        清空 fail_reason（置 NULL）。

        ⚠️ 为什么需要它：`upsert` 的 COALESCE 语义**没有任何办法**写 NULL
        （同 `clear_field` 存在的理由）。文件成功离开 failed（重传成功、
        被忽略、转终态）时必须清掉成因，否则下一次它再进 failed 时，
        看板会把上一轮的旧成因与新判定混在一起。
        """
        return self._write(
            "UPDATE files SET fail_reason = NULL WHERE key = ?", (key,))

    def set_field(self, key: str, field: str, value: Any) -> bool:
        """
        只改一行的某一个字段，**不动 status、不动其它字段**。

        Update a single column without touching the row's status or siblings.

        ⚠️ 存在的理由：`upsert` 的写语义是"插一行或整行更新"，而有些字段与
        status 是**正交**的 —— 补生成标记（`gen_requested_at`）就属于这一类：
        它描述"这个文件被请过补生成"，与"这个文件现在处于 candidate 还是
        pending_verify"毫无关系。用 `upsert` 去写它就必须连 status 一起写，
        而调用方（一个字典替身）压根不知道当前 status 是什么。
        Carrying status along would force the caller to know something it has no
        business knowing; this writes exactly one column.
        """
        return self._write(f"UPDATE files SET {field} = ? WHERE key = ?", (value, key))

    def clear_field(self, key: str, field: str) -> bool:
        """
        把一行的某个字段置为 **NULL**（与 `set_field(key, field, None)` 不同：
        后者在 `upsert` 的语义里是"不修改"，会静默地什么都不做）。

        ⚠️ 这个区别是有代价的教训：`upsert` 用 `COALESCE(excluded.x, files.x)`
        表达"没传的字段就别动"，于是**没有任何办法**通过它写入 NULL。
        清空一个正交字段（撤销"已补生成"标记）必须走这条路。
        NULL cannot be expressed through upsert's COALESCE semantics.
        """
        return self._write(f"UPDATE files SET {field} = NULL WHERE key = ?", (key,))

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        rows = self._query("SELECT * FROM files WHERE key = ?", (key,))
        return dict(rows[0]) if rows else None

    def by_status(self, status: str) -> List[Dict[str, Any]]:
        rows = self._query(
            "SELECT * FROM files WHERE status = ? ORDER BY updated_at", (status,))
        return [dict(r) for r in rows]

    def count_by_status(self) -> Dict[str, int]:
        rows = self._query("SELECT status, COUNT(*) AS n FROM files GROUP BY status")
        out = {s: 0 for s in ALL_STATUSES}
        for r in rows:
            out[str(r["status"])] = int(r["n"])
        return out

    def count_candidate_split(self, now_ts: float, threshold: float) -> tuple:
        """按冷却阈值拆算 candidate 状态的 (cooling, ready) 条数（SQL 聚合）。"""
        rows = self._query(
            "SELECT "
            "  SUM(CASE WHEN (? - COALESCE(enqueued_at, 0.0)) < ? THEN 1 ELSE 0 END) AS cooling_n, "
            "  SUM(CASE WHEN (? - COALESCE(enqueued_at, 0.0)) >= ? THEN 1 ELSE 0 END) AS ready_n "
            "FROM files WHERE status = ?",
            (float(now_ts), float(threshold), float(now_ts), float(threshold), STATUS_CANDIDATE),
        )
        if not rows:
            return 0, 0
        r = rows[0]
        return int(r["cooling_n"] or 0), int(r["ready_n"] or 0)

    def count_where(self, where_sql: str, params: Iterable[Any] = ()) -> int:
        """按条件统计 files 表行数，用于后端真实分页的 total 计算。"""
        sql = f"SELECT COUNT(*) AS n FROM files WHERE {where_sql}"
        rows = self._query(sql, params)
        return int(rows[0]["n"]) if rows else 0

    def query_where(self, where_sql: str, params: Iterable[Any] = (), *,
                    limit: int = 0, offset: int = 0) -> List[Dict[str, Any]]:
        """按条件分页查询 files 表（固定按 updated_at, key 排序以保证翻页稳定）。"""
        sql = f"SELECT * FROM files WHERE {where_sql} ORDER BY updated_at, key"
        q_params: List[Any] = list(params)
        if limit and int(limit) > 0:
            sql += " LIMIT ? OFFSET ?"
            q_params.extend([int(limit), max(0, int(offset))])
        return [dict(r) for r in self._query(sql, q_params)]

    def page_by_status(self, statuses: Iterable[str], *, limit: int = 0,
                       offset: int = 0) -> List[Dict[str, Any]]:
        """
        按状态取行，可选分页。**看板取数用它，不再全表扫描**。

        为什么必须带状态过滤：终态 `done` 留行之后，`files` 表会涨到媒体库规模
        （十万级），而需要展示的活跃行通常只有几百到几千。`SELECT * FROM files`
        会把十万行全部读出来、排序、折成条目、序列化成 JSON 交给浏览器 ——
        每次刷新看板都付一遍这个代价。

        `limit<=0` 表示不分页（取全部命中行）。排序带 `key` 作次级键：
        没有确定性 tiebreaker 时，LIMIT/OFFSET 在相同 updated_at 的行之间
        可能跳行或重复，翻页会"丢条目"。
        """
        names = [str(s) for s in statuses]
        if not names:
            return []
        marks = ",".join("?" for _ in names)
        sql = (f"SELECT * FROM files WHERE status IN ({marks}) "
               f"ORDER BY updated_at, key")
        params: List[Any] = list(names)
        if limit and int(limit) > 0:
            sql += " LIMIT ? OFFSET ?"
            params.extend([int(limit), max(0, int(offset))])
        return [dict(r) for r in self._query(sql, params)]

    def set_status(self, key: str, status: str, **kw: Any) -> bool:
        return self.upsert(key, status, **kw)

    def delete(self, key: str) -> bool:
        return self._write("DELETE FROM files WHERE key = ?", (key,))

    # ---- 事件流水 ----------------------------------------------------
    def log_events(self, rows: Iterable[Any]) -> bool:
        """
        批量写事件流水：**一次连接、一次事务**，行数不限。

        Why a batch helper: the cleanup sweep used to open one connection (with a
        per-connection `PRAGMA journal_mode=WAL` round-trip) for **every cleaned
        file**, so deleting N files cost N SQLite connections. Collecting the
        `(key, action, detail)` tuples and flushing once per pair keeps the event
        rows byte-identical while collapsing the connection count to one.

        ⚠️ 与 `log_event` 的失败语义一致：失败返回 False 而不抛 —— 台账是辅助
        设施，事件写丢绝不能让正在进行的清理/同步中断。
        """
        pending = [(key, action, detail) for key, action, detail in rows]
        if not pending:
            return True
        try:
            with self._connect() as conn:
                conn.executemany(
                    "INSERT INTO events(key, at, action, detail) VALUES(?, ?, ?, ?)",
                    [(key, time.time(), action, detail)
                     for key, action, detail in pending],
                )
            return True
        except Exception:
            return False

    def log_event(self, key: str, action: str, detail: str = "") -> bool:
        return self.log_events([(key, action, detail)])

    def prune_events(self, max_age_secs: float = 30 * 86400,
                     keep_per_key: int = 20) -> int:
        """
        事件流水有界保留：删除早于 `max_age_secs` 的记录，并把每个 key 裁到
        最近 `keep_per_key` 条，返回删掉的行数（int，不是 bool）。

        与更早的事件裁剪实现的关键差别：**不再按「key 不在 files 表中」立即删除
        离场记录**。同步完成的文件会从活跃台账移出（或落 done 终态），它的一生
        轨迹要保留到时间窗口自然过期，才能让看板「最近动态」回答「这个文件后来
        怎么样了」。长期运行不重载的实例由周期维护点每 24 小时节流调用一次。
        """
        cutoff = time.time() - float(max_age_secs)
        removed = self._write_count(
            "DELETE FROM events WHERE at < ?", (cutoff,))
        removed += self._write_count(
            "DELETE FROM events WHERE id NOT IN ("
            "  SELECT id FROM ("
            "    SELECT id, ROW_NUMBER() OVER ("
            "      PARTITION BY key ORDER BY id DESC) AS rn"
            "    FROM events) WHERE rn <= ?)",
            (int(keep_per_key),),
        )
        return removed

    def recent_events(self, limit: int = 20,
                      before_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """按主键倒序读取最近事件（只读，供看板「最近动态」键集分页）。

        `id` 是自增主键，`ORDER BY id DESC` 直接走主键倒序，不需要额外排序或
        OFFSET；`before_id` 传入当前列表最旧一条的 id 即可取下一页更早记录。

        ⚠️ **故意不走 `_query`（它吞掉所有 sqlite 异常并返回空表）**：调用方
        是「最近动态」端点，异常必须能冒泡到端点的降级分支，否则台账坏了会
        被报成"没有事件"（degraded=False），用户看到的是一条空列表而不是
        「数据暂不可用」。其它读方法（by_status 等）继续返回空以保护同步主流程。
        Read-only: unlike `_query`, sqlite errors here propagate so the read-only
        endpoint can degrade explicitly instead of reporting a silently empty feed.
        """
        n = max(1, int(limit))
        with self._connect() as conn:
            if before_id is None:
                rows = conn.execute(
                    "SELECT id, key, at, action, detail FROM events "
                    "ORDER BY id DESC LIMIT ?", (n,))
            else:
                rows = conn.execute(
                    "SELECT id, key, at, action, detail FROM events "
                    "WHERE id < ? ORDER BY id DESC LIMIT ?", (int(before_id), n))
            return [dict(r) for r in rows]

    def events_of(self, key: str, limit: int = 50) -> List[Dict[str, Any]]:
        rows = self._query(
            "SELECT * FROM events WHERE key = ? ORDER BY at DESC LIMIT ?", (key, limit))
        return [dict(r) for r in rows]

    # ---- 待删种子 ----------------------------------------------------
    @staticmethod
    def torrent_key(pair: str, torrent_hash: str) -> str:
        """待删种子记录的主键：映射名 + 小写种子 hash。"""
        return f"{pair}:{str(torrent_hash or '').strip().lower()}"

    @staticmethod
    def _torrent_row(row: Any) -> Dict[str, Any]:
        """把待删种子行转成字典，并把 videos JSON 解析回列表。"""
        out = dict(row)
        raw = out.get("videos")
        try:
            out["videos"] = json.loads(raw) if raw else []
        except Exception:
            out["videos"] = []
        out["resolved"] = bool(out.get("resolved"))
        out["failed_notified"] = bool(out.get("failed_notified"))
        return out

    def upsert_torrent(self, key: str, *, pair: str = "", torrent_hash: str = "",
                       downloader: Optional[str] = None,
                       torrent_name: Optional[str] = None,
                       videos: Optional[List[Dict[str, Any]]] = None,
                       resolved: Optional[bool] = None,
                       last_error: Optional[str] = None,
                       attempts: Optional[int] = None,
                       failed_notified: Optional[bool] = None) -> bool:
        """
        插入或更新一条待删种子记录。显式传入的字段才覆盖（None 表示不动），
        与 `files` 表的 `upsert` 同一语义。
        """
        now = time.time()
        try:
            videos_json = json.dumps(videos, ensure_ascii=False) if videos is not None else None
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO torrent_cleanup (key, pair, hash, downloader,
                                                 torrent_name, videos, resolved,
                                                 attempts, last_error, failed_notified,
                                                 created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET
                        pair            = COALESCE(?, torrent_cleanup.pair),
                        hash            = COALESCE(?, torrent_cleanup.hash),
                        downloader      = COALESCE(excluded.downloader, torrent_cleanup.downloader),
                        torrent_name    = COALESCE(excluded.torrent_name, torrent_cleanup.torrent_name),
                        videos          = COALESCE(excluded.videos, torrent_cleanup.videos),
                        resolved        = COALESCE(?, torrent_cleanup.resolved),
                        attempts        = COALESCE(?, torrent_cleanup.attempts),
                        last_error      = COALESCE(excluded.last_error, torrent_cleanup.last_error),
                        failed_notified = COALESCE(?, torrent_cleanup.failed_notified),
                        updated_at      = excluded.updated_at
                    """,
                    (key, pair, str(torrent_hash or "").strip().lower(), downloader,
                     torrent_name, videos_json,
                     1 if resolved else 0, attempts if attempts is not None else 0,
                     last_error, 1 if failed_notified else 0, now, now,
                     pair or None, str(torrent_hash or "").strip().lower() or None,
                     None if resolved is None else (1 if resolved else 0),
                     attempts, None if failed_notified is None else (1 if failed_notified else 0)),
                )
            return True
        except Exception as exc:
            self._warn_write_failed("upsert_torrent", exc)
            return False

    def get_torrent(self, key: str) -> Optional[Dict[str, Any]]:
        """按主键读取一条待删种子记录。"""
        rows = self._query("SELECT * FROM torrent_cleanup WHERE key = ?", (key,))
        return self._torrent_row(rows[0]) if rows else None

    def list_torrents(self, pair: Optional[str] = None) -> List[Dict[str, Any]]:
        """列出待删种子记录，可按映射过滤。"""
        if pair:
            rows = self._query(
                "SELECT * FROM torrent_cleanup WHERE pair = ? ORDER BY created_at, key",
                (pair,))
        else:
            rows = self._query(
                "SELECT * FROM torrent_cleanup ORDER BY created_at, key")
        return [self._torrent_row(r) for r in rows]

    def delete_torrent(self, key: str) -> bool:
        """删除一条待删种子记录（删除成功或确认种子已不存在时）。"""
        return self._write("DELETE FROM torrent_cleanup WHERE key = ?", (key,))

    def mark_torrent_resolved(self, key: str, videos: List[Dict[str, Any]], *,
                              downloader: Optional[str] = None,
                              torrent_name: Optional[str] = None) -> bool:
        """写入解析出的视频清单并把记录标记为已解析。"""
        return self.upsert_torrent(
            key, videos=videos, resolved=True,
            downloader=downloader, torrent_name=torrent_name)

    def mark_torrent_failure(self, key: str, error: str, *,
                             notified: Optional[bool] = None,
                             count_attempt: bool = True) -> bool:
        """记录一次删除/解析失败：累加次数、写入原因，可选更新通知标志。"""
        now = time.time()
        try:
            with self._connect() as conn:
                conn.execute(
                    """
                    UPDATE torrent_cleanup
                       SET attempts = attempts + ?,
                           last_error = ?,
                           failed_notified = COALESCE(?, failed_notified),
                           updated_at = ?
                     WHERE key = ?
                    """,
                    (1 if count_attempt else 0, str(error or ""),
                     None if notified is None else (1 if notified else 0),
                     now, key),
                )
            return True
        except Exception:
            return False


# ==========================================================================
# 台账支持的「字典替身」：以 SQLite 为真相源、对外仍是 dict 接口
# ==========================================================================

class LedgerFieldMap(MutableMapping):
    """
    把一个**台账字段**暴露成 dict 接口 —— 与 `LedgerMapping` 同一手法，
    只是它对应的不是某个 status，而是某一列。

    Expose a single ledger *column* as a dict-like view.

    ## 它为什么必须存在

    台账里有两类状态：

      · **与 status 一一对应**的（冷却队列 = candidate、观察期 = pending_verify、
        待处理 = suspect）—— 用 `LedgerMapping` 一个替身顶一个队列；
      · **与 status 正交**的（`gen_requested_at`：这个文件被请过补生成）——
        一个文件既可能在 candidate 也可能在 pending_verify，同时又是"补生成过"的。

    第二类如果硬塞进某个 status 替身，就必须先知道"它现在是什么 status"，
    而调用方（`_strm_gen_requested.pop(key)` 这种）只知道 key。做成独立的一列视图，
    调用点依旧一行不用改。

    ⚠️ 它**不做插入**：`self[k] = ts` 只更新已存在的行。若 key 不在台账里，
    写会被静默跳过 —— 这是对的，因为"给一个台账里没有的文件打补生成标记"
    在语义上没有意义（那个文件已经不受跟踪了），凭空 INSERT 会造出一行
    没有 status 的幽灵记录。
    Zero status: this view never inserts, so a write for a key the ledger no longer
    tracks is a no-op instead of a ghost row.
    """

    def __init__(self, ledger: "Store", field: str):
        self._ledger = ledger
        self._field = field
        self._lock = threading.RLock()
        self._cache: Dict[str, float] = {}
        self._load()

    def _load(self) -> None:
        with self._lock:
            self._cache = {}
            if self._ledger is None or not getattr(self._ledger, "usable", False):
                return
            for row in self._ledger._query(
                    f"SELECT key, {self._field} AS v FROM files WHERE {self._field} IS NOT NULL"):
                try:
                    self._cache[str(row["key"])] = float(row["v"])
                except (TypeError, ValueError):
                    continue

    def reload(self) -> None:
        self._load()

    # ---- MutableMapping ------------------------------------------------
    def __getitem__(self, key: str) -> float:
        with self._lock:
            return self._cache[key]

    def __setitem__(self, key: str, value: Any) -> None:
        try:
            ts = float(value)
        except (TypeError, ValueError):
            return
        with self._lock:
            self._cache[key] = ts
        if self._ledger is not None:
            self._ledger.set_field(key, self._field, ts)

    def __delitem__(self, key: str) -> None:
        with self._lock:
            self._cache.pop(key, None)
        if self._ledger is not None:
            self._ledger.clear_field(key, self._field)

    def pop(self, key, *args):
        """与 `LedgerMapping.pop` 同一理由：`q.pop(k, None)` 必须不抛异常。"""
        with self._lock:
            if key in self._cache:
                value = self._cache.pop(key)
                existed = True
            else:
                existed = False
        if existed:
            if self._ledger is not None:
                self._ledger.clear_field(key, self._field)
            return value
        if args:
            return args[0]
        raise KeyError(key)

    def setdefault(self, key, default=None):
        with self._lock:
            if key in self._cache:
                return self._cache[key]
        self[key] = default
        return default

    def clear(self) -> None:
        with self._lock:
            keys = list(self._cache)
            self._cache.clear()
        for key in keys:
            if self._ledger is not None:
                self._ledger.clear_field(key, self._field)

    def update(self, other=(), **kwargs) -> None:      # type: ignore[override]
        items = dict(other, **kwargs) if other else dict(**kwargs)
        for k, v in items.items():
            self[k] = v

    def keys(self):
        with self._lock:
            return self._cache.copy().keys()

    def values(self):
        with self._lock:
            return self._cache.copy().values()

    def items(self):
        with self._lock:
            return self._cache.copy().items()

    def get(self, key, default=None):
        with self._lock:
            return self._cache.get(key, default)

    def __iter__(self):
        with self._lock:
            return iter(list(self._cache))

    def __len__(self) -> int:
        with self._lock:
            return len(self._cache)

    def __contains__(self, key: object) -> bool:
        with self._lock:
            return key in self._cache

    def __repr__(self) -> str:
        return f"<LedgerFieldMap {self._field} n={len(self._cache)}>"





class LedgerMapping(MutableMapping):
    """
    把台账里的某一类状态暴露成 dict 接口 —— 现有读写点**一行都不用改**。

    Expose one status class of the ledger as a plain dict-like object, so the
    ~175 existing read/write sites (`q[key] = ts` / `key in q` / `q.pop(k)` /
    `q.items()`) keep working untouched.

    ## 为什么用这个办法而不是"逐个改读写点"

    改造前 `pending_queue` / `strm_watch` / `strm_suspects` / `ignored` 四类状态
    合计约 175 处读写。逐个改写有两个问题：

      1. **量大且分散** —— 任何一处漏改都是静默的行为差异（例如某个分支仍在读
         旧字典，表现为"看板上有时对有时不对"）；
      2. **不可回滚** —— 一旦改了一半，代码处于两套状态并存且不一致的中间态。

    用替身类之后，切换点只有**构造处一行**：`self._pending_queue = LedgerMapping(...)`。
    行为差异被限制在一个类里，可单独测试、可单独回退。

    ## 内存缓存 + 写穿（write-through）

    读全部走内存缓存（性能：`.items()` 在循环里被频繁调用，每次都查 SQLite
    会明显变慢）；写同时改缓存与 SQLite。

    **真相源是 SQLite**：缓存只在进程内有效，重启后从台账重建。因此若 SQLite
    写失败，内存里会短暂领先于台账 —— 这是刻意的取舍（宁可丢一条记录的持久化，
    也不能因为台账故障中断同步），失败会记 warning。

    ## 只暴露与文件有关的字段

    值统一是 `Dict[str, Any]`（台账整行）。但旧代码里有两种用法：
      · `_pending_queue[key] = ts`      —— 写**裸时间戳**
      · `_strm_suspects[key] = {...}`   —— 写**字典**
    因此 `__setitem__` 需要兼容两种：给标量时按"时间戳"存进该状态对应的
    时间字段，给字典时按字段名存。见 `_to_row`。
    """

    def __init__(self, ledger: "Store", status: str, *,
                 ts_field: str = "enqueued_at",
                 extra_from_value: Optional[Dict[str, str]] = None,
                 events: Optional[Dict[str, str]] = None):
        """
        :param ledger: 台账
        :param status: 本替身对应的 status 取值（candidate / pending_verify / ...）
        :param ts_field: `self[k] = <标量>` 时，那个标量写进哪个时间字段
        :param extra_from_value: `self[k] = {..}` 时，字典的哪些键映射到台账字段
            （未列出的键会被忽略 —— 台账是强 schema，不能让调用方塞任意字段）
        :param events: `{值里的键名: 事件 action}` —— 写入时附带记一条事件流水。
            见下方「为什么事件记在这一层」。
        """
        self._ledger = ledger
        self._status = status
        self._ts_field = ts_field
        self._extra = dict(extra_from_value or {})
        self._events = dict(events or {})
        self._lock = threading.RLock()
        self._cache: Dict[str, Any] = {}
        self._load()

    def _note(self, key: str, value: Any) -> None:
        """
        按 `events` 映射记一条事件流水。

        ⚠️ **为什么事件记在这一层，而不是在几十个业务调用点各加一行**：
        `events` 表建了却没有人写，就是一张**空表** —— 它占着"这个文件经历过什么
        可以查"的承诺，而查出来永远是空。而逐个业务点去加 `log_event`，等于把
        "什么算一个状态变更"的判断复制到几十处，迟早漂移成一半写一半不写
        （比完全没写更糟：那时你会相信它）。
        记在这里的好处是**它不可能漂移** —— 所有状态变更都必须经过本类的
        `__setitem__`，而本类是那些状态的唯一入口。

        Why here and not at each business call site: the events table was created but
        never written, and scattering log_event across dozens of call sites would let
        "what counts as a transition" drift into half-covered, which is worse than none.
        Every mutation must pass through this class, so this cannot drift.
        """
        if not self._events or self._ledger is None:
            return
        action = self._events.get(self._event_key_of(value))
        if action:
            detail = ""
            if action == "fail" and isinstance(value, dict):
                detail = str(value.get("reason") or value.get("fail_reason") or "")[:200]
            self._ledger.log_event(key, action, detail)

    def _event_key_of(self, value: Any) -> str:
        """把写入的值换算成 `events` 映射的键（标量一律算作"入队"）。"""
        if isinstance(value, dict):
            for name in self._events:
                if name in value:
                    return name
            return ""
        # 裸标量：`_ts_field` 就是它的语义（`_pending_queue[k] = ts` → 入队）
        return self._ts_field if self._ts_field in self._events else ""

    # ---- 载入 --------------------------------------------------------
    def _load(self) -> None:
        """从台账重建内存缓存。台账不可用时留空缓存（降级为空集合）。"""
        with self._lock:
            self._cache = {}
            if self._ledger is None or not getattr(self._ledger, "usable", False):
                return
            for row in self._ledger.by_status(self._status):
                self._cache[str(row["key"])] = self._row_to_value(row)

    def reload(self) -> None:
        """外部改过台账后重新载入（跨实例共享同一台账时用）。"""
        self._load()

    def _row_to_value(self, row: Any) -> Any:
        """
        台账行 → 旧代码期望的值形态。

        ⚠️ 还原成**与改造前一致**的形状是这一步的关键：旧代码会写
        `entry.get("origin")`、`entry.get("ts")` 等，形状不对就是
        KeyError/TypeError。宁可在这里多写几行转换，也不要让调用方感知到存储变了。
        """
        row = dict(row)
        ts = row.get(self._ts_field)
        # 只有"时间戳型"的队列还原成裸标量（`_pending_queue[key] = ts` 的语义）；
        # 其余还原成字典（`_strm_suspects[key] = {...}` 的语义）。
        if self._ts_field == "enqueued_at" and not self._extra:
            return ts if ts is not None else 0.0
        out: Dict[str, Any] = {}
        if ts is not None:
            out["ts"] = ts
        for field, key_name in self._extra_inverse().items():
            if row.get(field) is not None:
                out[key_name] = row[field]
        return out

    def _extra_inverse(self) -> Dict[str, str]:
        """`{台账字段: 值里的键名}`（构造参数是反过来的，这里翻一次）。"""
        return {v: k for k, v in self._extra.items()}

    def _to_row(self, value: Any) -> Dict[str, Any]:
        """旧代码给的值 → 台账字段。兼容裸标量与字典两种。"""
        if isinstance(value, (int, float)):
            return {self._ts_field: float(value)}
        if isinstance(value, dict):
            row: Dict[str, Any] = {}
            if "ts" in value:
                row[self._ts_field] = value["ts"]
            for key_name, field in self._extra.items():
                if key_name in value:
                    row[field] = value[key_name]
            return row
        return {}

    # ---- MutableMapping 接口 ----------------------------------------
    def __getitem__(self, key: str) -> Any:
        with self._lock:
            return self._cache[key]

    def __setitem__(self, key: str, value: Any) -> None:
        with self._lock:
            self._cache[key] = value
        self._note(key, value)
        if self._ledger is None:
            return
        fields = self._to_row(value)
        # `self[k] = ts` 的语义是"新入队"：缺 enqueued_at 时补当前时刻，
        # 否则该行没有计时基准，后续"到期没到期"就算不出来。
        if self._ts_field == "enqueued_at" and self._ts_field not in fields:
            fields[self._ts_field] = time.time()
        if not self._ledger.upsert(key, self._status, **fields):
            # 不抛：台账故障不该中断同步（见 Store._write 的说明）
            pass

    def __delitem__(self, key: str) -> None:
        with self._lock:
            existed = key in self._cache
            self._cache.pop(key, None)
        if existed and self._events and self._ledger is not None:
            # 离场也记一条，并把**从哪个队列走的**写进 detail。
            #
            # ⚠️ 它答不出"为什么走"（同步成功 / 被忽略 / 源端已删走的是同一个
            # 出口）—— 那是调用方的语义，不是替身能知道的。它给出的是"什么时候
            # 走的、从哪个队列"，配上前后两条日志里的原因就能串起来。
            #
            # 离场事件保留在 30 天时间窗口内（见 prune_events），让「最近动态」
            # 能回答"它怎么从列表里消失了"。
            self._ledger.log_event(key, "dequeue", self._status)
        if self._ledger is not None:
            self._ledger.delete(key)

    def __iter__(self):
        with self._lock:
            return iter(list(self._cache))

    def __len__(self) -> int:
        with self._lock:
            return len(self._cache)

    def __contains__(self, key: object) -> bool:
        with self._lock:
            return key in self._cache

    def clear(self) -> None:
        """清空该状态的全部条目（只删本状态的行，不动其它状态）。"""
        with self._lock:
            keys = list(self._cache)
            self._cache.clear()
        for key in keys:
            if self._ledger is not None:
                self._ledger.delete(key)

    def forget(self, key: str) -> bool:
        """
        只从本视图的内存缓存里摘掉，**不动台账行**。返回是否真的摘掉了一条。

        用于跨状态迁移的第二步：目标视图的 `__setitem__` 已经把这一行改成别的
        status 了，本视图只是还留着一份过期缓存。**这里绝不能用 `pop`** ——
        那会 DELETE 整行，把刚写进去的目标状态和所有正交列一起删掉。
        Cache-only eviction. pop would DELETE the row that the target view just
        wrote, taking every orthogonal column with it.
        """
        with self._lock:
            if key in self._cache:
                self._cache.pop(key, None)
                return True
            return False

    def retire(self, key: str, **fields: Any) -> bool:
        """
        把本视图里的一行送入终态 `done`（同行 UPDATE，正交列全部保留），并摘掉缓存。

        **不建 `done` 视图**：十万级终态行不该载入内存，只通过 `page_by_status`
        按需读取。

        事件流水保留并补写一条 `done`：完成轨迹要让看板「最近动态」能看到，
        由 `prune_events` 的 30 天时间窗口 + 每 key 20 条上限自然收敛，不再在
        完成瞬间删除该 key 的全部历史。
        """
        with self._lock:
            if key not in self._cache:
                return False
            self._cache.pop(key, None)
        if self._ledger is not None:
            self._ledger.upsert(key, STATUS_DONE, **fields)
            # 完成不再抹掉历史：补写一条 done 事件，由 30 天窗口 + 每 key 20 条
            # 上限自然收敛（见 prune_events）。写失败不抛，台账是辅助设施。
            self._ledger.log_event(key, "done")
        return True

    def pop(self, key, *args):
        """
        ⚠️ 必须自己实现 `pop` 而不是依赖 MutableMapping 的默认实现：
        默认实现是 `try: v=self[key] except KeyError: ...`，那会走 `__getitem__`，
        对**不存在的 key 抛 KeyError**，而本插件到处在用 `q.pop(k, None)`
        ——语义上应当与 dict 完全一致。直接代理到缓存即可。
        """
        with self._lock:
            if key in self._cache:
                value = self._cache.pop(key)
                existed = True
            else:
                existed = False
        if existed:
            if self._events and self._ledger is not None:
                self._ledger.log_event(key, "dequeue", self._status)
            if self._ledger is not None:
                self._ledger.delete(key)
            return value
        if args:
            return args[0]
        raise KeyError(key)

    def update(self, other=(), **kwargs) -> None:      # type: ignore[override]
        """批量写入（`_pending_queue.update({...})` 之类）。"""
        items = dict(other, **kwargs) if other else dict(**kwargs)
        for k, v in items.items():
            self[k] = v

    def setdefault(self, key, default=None):
        with self._lock:
            if key in self._cache:
                return self._cache[key]
        self[key] = default
        return default

    def keys(self):
        with self._lock:
            return self._cache.copy().keys()

    def values(self):
        with self._lock:
            return self._cache.copy().values()

    def items(self):
        with self._lock:
            return self._cache.copy().items()

    def get(self, key, default=None):
        with self._lock:
            return self._cache.get(key, default)

    def __repr__(self) -> str:
        return f"<LedgerMapping {self._status} n={len(self._cache)}>"


# ==========================================================================
# 跨视图迁移的三个入口 —— 业务代码只用这三个，不要直接 pop
# ==========================================================================
#
# ⚠️ 为什么要包一层而不是让调用点自己判断：台账**可用**时三个视图共用一张表，
# 「摘掉旧视图」必须只动缓存；台账**不可用**时它们是三个独立的普通 dict，
# 「摘掉旧视图」就是 pop。同一个业务动作在两种模式下语义不同，散在几十个
# 调用点各判一次必然漏。收在这里，漏不了。
# The degraded path uses plain dicts where pop IS correct; the ledger path shares
# one row, where pop is destructive. One place decides, so no call site can drift.

def forget_key(mapping: Any, key: str) -> bool:
    """
    跨状态迁移后清理旧视图（配合 `move_key` 使用，或用于「行已被别处改成别的
    status」的场合）。**不删台账行**。
    """
    if isinstance(mapping, LedgerMapping):
        return mapping.forget(key)
    try:
        mapping.pop(key, None)
    except Exception:
        return False
    return True


def move_key(src: Any, key: str, dst: Any, value: Any) -> None:
    """
    把一个 key 从 `src` 视图迁到 `dst` 视图。

    ⚠️ **顺序不可颠倒**：先写目标（台账模式下是同行 UPDATE，正交列全部保留），
    再摘源缓存。反过来先 pop 源就是删行，随后写目标等于插一行全新的 ——
    `synced_at` / `gen_requested_at` / `ingest_source` 全部丢失，而且当前进程
    靠内存缓存看起来一切正常，**重载之后才暴露**。这正是 v0.6.0 修的两个 bug。
    Write the destination first, then evict the source cache. Reversing the order
    deletes and recreates the row, losing orthogonal columns — invisibly until reload.
    """
    dst[key] = value
    forget_key(src, key)


def retire_key(mapping: Any, key: str, **fields: Any) -> bool:
    """
    把一行送入终态 `done`（已送达 / strm 已出现），保留行与正交列。

    降级模式下没有台账，只能从 dict 里移除 —— 那时 `save_data` 才是持久化手段，
    而终态本就不需要再被跟踪。
    """
    if isinstance(mapping, LedgerMapping):
        return mapping.retire(key, **fields)
    try:
        mapping.pop(key, None)
    except Exception:
        return False
    return True
