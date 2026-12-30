"""看板条目 API（ItemsApiMixin）：统一列表、分页、单条同步与手动触发。

从主类搬出；状态仍留组合实例。
"""
from __future__ import annotations

import time
from typing import Any, Dict, List

from app.sdk.logging import logger

from ..core import store as _store_mod


class ItemsApiMixin:
    """看板条目/触发 API。"""

    def _api_get_items(self, state: str = "", page: int = 1, page_size: int = 0):
        """
        看板的**唯一**取数入口：一张表、一行一个文件、一个 `state` 字段。

        The dashboard's single data source: one row per file, one `state` field.

        ## 为什么要这么改（② 的结构简化）

        这个插件此前有**五个并列的清单**，各有一套 API、命令、看板标签：

            cooling（冷却队列）/ failed（对账异常）/ suspect（strm 疑似）
            / watching（观察期）/ ignored（忽略）

        但它们在**存储层早就统一了** —— 全部是 `files` 表里 `status` 的不同取值
        （见 `store.py` 的状态定义）。看板却仍然按"五个清单"组织，于是同一份数据
        在界面上被切成五块、各有各的判据，用户看到的是"五个地方要分别理解"。

        这里把**存储层已有的真相**直接透出来：一个列表 + `state` 字段，
        看板与命令面按 `state` 过滤/分组即可，不再需要五套并行的取数逻辑。

        ## state 取值与它们的"下一步"

        | state | 用户看到 | 该做什么 |
        |---|---|---|
        | `cooling` | 等冷却 | 等（或 `sync` 提前传） |
        | `ready` | 可传 | 会自动传；可 `sync` 立即传 |
        | `watching` | 刚传完，等 strm | 等（或 `strm scan` 立即判定） |
        | `suspect` | strm 没出来 | `strm gen` → 仍无再 `retry` |
        | `broken` | 对账发现缺失/残缺 | `retry` |

        ⚠️ `cooling` / `ready` 是**同一个 status（candidate）按冷却时间拆的**
        —— 存储层不存"是否就绪"，那是时间的函数，每次读取时算（与
        `_count_queue` 的判据逐字相同，两处不能漂移）。
        ⚠️ `broken` 是台账 `status='failed'` 的对外名（v0.7.0 起）：缺失/残缺
        是**文件状态**，由 `fail_reason` 区分成因，不再是从 `_last_status`
        叠加的第二份清单。只有台账不可用时才退回读那份投影。
        ⚠️ 没有 `ignored` state：忽略是**规则**（`_ignored_rules`），不是文件状态。

        ## 取数范围与分页（v0.6.0）

        **终态 `done` 不在默认取数范围内**。终态留行之后 `files` 表会涨到媒体库
        规模（十万级），而需要展示的活跃行通常只有几百到几千。此前是
        `SELECT * FROM files ORDER BY updated_at` 全表扫描 + 全量序列化，
        每次刷新看板都付一遍十万行的代价。现在按 `ACTIVE_STATUSES` 过滤，
        走 `(status, updated_at)` 索引。

        `page_size>0` 时按页返回，`states` 计数仍是**全量活跃集合**的计数
        （角标不能只数当前页）。`state` 可按单个状态过滤。三个参数都是普通
        类型且有默认值 —— 端点签名会被 FastAPI introspect，不传参时行为与
        旧版一致（返回全部活跃条目）。
        """
        now_ts = time.time()
        threshold = self._delay_hours * 3600
        items: List[Dict[str, Any]] = []
        done_total = 0
        states: Dict[str, int] = {}

        try:
            wanted_list = [s.strip() for s in str(state or "").split(",") if s.strip()]
            psize = int(page_size or 0)
            pnum = max(1, int(page or 1))
        except (TypeError, ValueError):
            wanted_list, psize, pnum = [], 0, 1

        ledger = getattr(self, "_ledger", None)
        if ledger is not None:
            try:
                status_counts = ledger.count_by_status()
                done_total = int(status_counts.get(_store_mod.STATUS_DONE, 0))
                if status_counts.get(_store_mod.STATUS_CANDIDATE, 0) > 0:
                    cooling_n, ready_n = ledger.count_candidate_split(now_ts, threshold)
                    if cooling_n > 0:
                        states["cooling"] = cooling_n
                    if ready_n > 0:
                        states["ready"] = ready_n
                for st_key, api_state in (
                    (_store_mod.STATUS_PENDING_VERIFY, "watching"),
                    (_store_mod.STATUS_SUSPECT, "suspect"),
                    (_store_mod.STATUS_FAILED, "broken"),
                ):
                    cnt = int(status_counts.get(st_key, 0))
                    if cnt > 0:
                        states[api_state] = cnt

                clauses: List[str] = []
                params: List[Any] = []
                if not wanted_list:
                    marks = ",".join("?" for _ in _store_mod.ACTIVE_STATUSES)
                    clauses.append(f"status IN ({marks})")
                    params.extend(_store_mod.ACTIVE_STATUSES)
                else:
                    wanted_set = set(wanted_list)
                    has_cooling = "cooling" in wanted_set
                    has_ready = "ready" in wanted_set
                    if has_cooling and has_ready:
                        clauses.append("status = ?")
                        params.append(_store_mod.STATUS_CANDIDATE)
                    elif has_cooling:
                        clauses.append("(status = ? AND (? - COALESCE(enqueued_at, 0.0)) < ?)")
                        params.extend([_store_mod.STATUS_CANDIDATE, now_ts, threshold])
                    elif has_ready:
                        clauses.append("(status = ? AND (? - COALESCE(enqueued_at, 0.0)) >= ?)")
                        params.extend([_store_mod.STATUS_CANDIDATE, now_ts, threshold])
                    for api_state, st_key in (
                        ("watching", _store_mod.STATUS_PENDING_VERIFY),
                        ("suspect", _store_mod.STATUS_SUSPECT),
                        ("broken", _store_mod.STATUS_FAILED),
                    ):
                        if api_state in wanted_set:
                            clauses.append("status = ?")
                            params.append(st_key)

                if not clauses:
                    total = 0
                    pages = 1
                    pnum = 1
                    rows = []
                else:
                    where_sql = " OR ".join(clauses)
                    if psize > 0:
                        total = ledger.count_where(where_sql, params)
                        pages = max(1, -(-total // psize))
                        pnum = min(pnum, pages)
                        offset = (pnum - 1) * psize
                        rows = ledger.query_where(where_sql, params, limit=psize, offset=offset)
                    else:
                        rows = ledger.query_where(where_sql, params)
                        total = len(rows)
                        pages = 1
                        pnum = 1

                # CD2 失败状态一次性批量查（v0.8.6）：只对当前页的 suspect 条目查询
                suspect_keys = [r["key"] for r in rows
                                if str(r["status"]) == _store_mod.STATUS_SUSPECT]
                try:
                    cd2_failed = (self._cd2_failed_for(suspect_keys)
                                  if suspect_keys and hasattr(self, "_cd2_failed_for") else {})
                except Exception as exc:
                    logger.debug(f"[Rsync115Sync] 看板 CD2 失败状态查询失败（已忽略）: {exc}")
                    cd2_failed = {}
                items = [self._ledger_row_to_item(r, now_ts, threshold, cd2_failed)
                         for r in rows]
            except Exception as e:
                # 台账读取失败降级为空列表（不炸整个看板）—— 与 _ledger_overview 同取向
                logger.debug(f"[Rsync115Sync] 台账条目读取失败（已忽略）: {e}")
                total, pages, pnum = 0, 1, 1
        else:
            # ---- 对账失败（v0.7.0）：只有台账不可用时才从降级字典补投影 ----
            for kind, label in (("missing_files", "缺失"), ("corrupt_files", "残缺")):
                for key in (self._last_status.get(kind) or []):
                    items.append({"key": key, "state": "broken", "detail": label,
                                  "pair": "", "rel_path": "", "notes": []})
            states = self._state_counts(items)
            if wanted_list:
                wanted_set = set(wanted_list)
                items = [it for it in items if it.get("state") in wanted_set]
            page_data = self._paginate_items(items, len(items), pnum, psize)
            items = page_data["items"]
            total = page_data["total"]
            pages = page_data["pages"]
            pnum = page_data["page"]

        return {"success": True,
                "data": {"items": items,
                         "states": states,
                         "total": total,
                         "page": pnum,
                         "page_size": psize,
                         "pages": pages,
                         "done_total": done_total,
                         "delay_hours": self._delay_hours}}

    @staticmethod
    def _paginate_items(items: List[Any], total: int, page: int, page_size: int) -> Dict[str, Any]:
        """服务端分页：解析页码、纠偏越界、切片并返回统一信封（page_size<=0 时不分页）。"""
        try:
            psize = int(page_size or 0)
            pnum = max(1, int(page or 1))
        except (TypeError, ValueError):
            psize, pnum = 0, 1
        total = int(total)
        if psize > 0:
            pages = max(1, -(-total // psize))
            pnum = min(pnum, pages)
            start = (pnum - 1) * psize
            items = items[start:start + psize]
        else:
            pages = 1
            pnum = 1
        return {"items": items, "total": total, "page": pnum,
                "page_size": psize, "pages": pages}

    @staticmethod
    def _state_counts(items: List[Dict[str, Any]]) -> Dict[str, int]:
        """按 state 计数 —— 看板的角标直接读它，不再各算各的。"""
        out: Dict[str, int] = {}
        for it in items:
            out[it["state"]] = out.get(it["state"], 0) + 1
        return out

    def _api_sync_item(self, body: Dict[str, Any]):
        """
        手动触发单条记录的同步/重试。

        请求体: { "key": "任务名:相对路径" }
        无论该文件是「冷却缓冲中」还是「已就绪」，都会立即定向上传；
        若它仍在冷却队列中，会被移出队列，避免稍后被定时任务重复同步一次。
        """
        body = body or {}
        keys = body.get("keys") if isinstance(body.get("keys"), list) else None
        if not keys:
            single = (body.get("key") or "").strip()
            if not single:
                return {"success": False, "message": "缺少 key 参数"}
            keys = [single]
        keys = [str(k).strip() for k in keys if str(k).strip()]
        if not keys:
            return {"success": False, "message": "缺少 key 参数"}

        if self._is_running:
            return {"success": False, "message": "已有任务正在运行，请稍后再试"}

        # 移出冷却队列（本次已经手动提前上传，无需再排队）。
        # ⚠️ 只摘缓存不删行：传成功后 arm_watch 会把同一行改成 pending_verify；
        # 传失败则这一行仍是 candidate，下一轮 ready 会继续处理它 —— 与 ready
        # 路径「失败留队列」的语义一致。此前 pop 会删行，失败的文件从此只在
        # 内存异常清单里，重载即丢。
        popped = 0
        for k in keys:
            if k in self._pending_queue:
                _store_mod.forget_key(self._pending_queue, k)
                popped += 1
        if popped:
            self.save_data("pending_queue", self._pending_queue)

        logger.info(f"[Rsync115Sync] 用户从看板手动触发同步: {', '.join(keys)}（其中 {popped} 条来自冷却队列）")
        self._start_sync_thread(mode="retry", custom_files=keys)
        return {"success": True, "message": f"已触发同步：{len(keys)} 个文件"}

    def _api_trigger_sync(self):
        if self._is_running:
            return {"success": False, "message": "已有任务正在运行"}
        self._start_sync_thread(mode="ready")
        return {"success": True, "message": "已触发同步任务"}

    def _api_run_now(self):
        """
        「立即运行一次」：**不等两个 cron**，立刻扫一次源端并跑一次就绪同步。

        Run once right now, skipping both schedules: the source scan is executed
        immediately and a ready-sync is started without waiting for the cron tick.

        ## 它绕过什么、不绕过什么（这是本端点最需要说清的一件事）

        | | 是否绕过 |
        |---|---|
        | 源端扫描的 cron 节奏 | ✅ 绕过 —— 立刻扫一次 |
        | 同步的 cron 节奏 | ✅ 绕过 —— 立刻跑一轮 ready |
        | **文件冷却时长**（`delay_hours`） | ❌ **不绕过** |
        | 限流窗口 / 退避 / 批次上限 | ❌ 不绕过 |
        | 忽略清单 / 扩展名闸门 | ❌ 不绕过 |

        **为什么冷却不在此列**：冷却期的现职是"等文件写完"（源端扫描没有"写完了"
        这个信号，而正在写入的文件 mtime 恰恰最新），绕过它等于把半截文件传给
        115 —— 那正是 §3.10 记录的云端残留的成因。想立刻传某个**已经冷却到位**
        的文件，用列表里的单条「立即同步」（`/sync_item`），那个是定向上传。

        所以本按钮的真实语义是「**别等下一班，现在就查一次**」：
        它把"发现"提前，再把"已经到期的"传上去。若队列里的文件都还在冷却中，
        返回消息会**明说**有多少个在冷却、还要等多久 —— 否则用户会以为按钮没生效。

        :return: 含本次扫描结果与排队情况的响应
        """
        if self._is_running:
            return {"success": False, "message": "已有任务正在运行，请稍后再试"}

        # ① 立刻扫一次源端（本地 IO、零 115 API，与 _api_backfill_scan 同性质）
        scanned = 0
        scan_err = ""
        if self._source_scan_enabled:
            try:
                scanned = self._scan_source_cursor()
            except Exception as err:
                # 扫描失败不该拦住同步：同步处理的是**已经**在队列里的文件
                scan_err = str(err)
                logger.warning(f"[Rsync115Sync] 「立即运行一次」的源端扫描失败（已忽略，继续同步）: {err}")
        else:
            scan_err = "源端扫描已关闭，本次只同步已入队的文件"

        # ② 统计排队情况，让返回消息能直接回答"为什么一个也没传"
        now_ts = time.time()
        threshold = self._delay_hours * 3600
        ready_count, cooling_count, stale_count = self._count_queue(now_ts, threshold)
        # ⚠️ 只在**仍在冷却**的条目里取最小值。
        # 第一版写成对 `_pending_queue.values()` 全体取 `min`，于是已经就绪的条目
        # 会贡献一个负的剩余量，把结果压成 0 —— 消息里就出现了
        # 「1 个仍在冷却中（最快还需约 0 分钟）」这种自相矛盾的话
        # （实测：那个文件实际还有 4 小时）。已就绪的条目本来也不该参与这个数。
        remaining = [threshold - (now_ts - basis) for basis in list((self._pending_queue or {}).values())]
        pending_remainders = [r for r in remaining if r > 0]
        cooling_min = max(0, int(min(pending_remainders, default=0) / 60))

        # ③ 立刻跑一轮 ready（不等同步 cron）
        self._start_sync_thread(mode="ready")

        parts = [f"已立即执行：源端扫描新增 {scanned} 个文件入队"]
        if scan_err:
            parts.append(f"（{scan_err}）")
        if cooling_count:
            parts.append(f"当前 {cooling_count} 个仍在冷却中"
                         f"（最快还需约 {cooling_min} 分钟），它们不在本轮传输范围")
        if ready_count:
            parts.append(f"{ready_count} 个已就绪，正在传输")
        elif not cooling_count:
            parts.append("队列中没有待传输文件")
        if stale_count:
            parts.append(f"{stale_count} 个条目的源文件已不存在，将在本轮清理")
        parts.append("限流与批次上限照常生效，可在看板「冷却队列」标签查看进度")
        return {"success": True,
                "message": "；".join(parts),
                "data": {"scanned": scanned, "ready": ready_count,
                         "cooling": cooling_count, "stale": stale_count}}

    def _api_trigger_retry(self):
        if self._is_running:
            return {"success": False, "message": "已有任务正在运行"}
        self._start_sync_thread(mode="retry")
        return {"success": True, "message": "已触发重试任务"}
