"""看板状态 API（StatusApiMixin）：/status、台账概览与事件流水。

从主类搬出；状态（_last_status / _strm_* / _ledger 等）仍留组合实例。
"""
from __future__ import annotations

import time
from typing import Any, Dict, Optional

from app.sdk.logging import logger

from ..strm import strm as _strm
from ..core.constants import (
    STRM_GEN_DIR_LIMIT,
    STRM_GENERATOR_DEFAULT as _STRM_GENERATOR_DEFAULT,
)


class StatusApiMixin:
    """看板状态/概览 API。"""

    def _api_get_status(self):
        now_ts = time.time()
        threshold = self._delay_hours * 3600
        ready_count, cooling_count, stale_count = self._count_queue(now_ts, threshold)
        webhook_stat = dict(self._webhook_stat_now())
        # 看板要能直接回答「webhook 这条路到底通不通」。只给累计计数还不够：
        # 用户配好发送端后最常见的问题是「到底有没有请求打进来」，
        # 而 0 次既可能是没配、也可能是配错地址 —— 报文的最后结构摘要
        # 正是用来区分这两者的（没请求 = 没配好；有请求但未识别 = 字段名要加）。
        # 注：这里曾补一个 `channels` 字段（当前生效的渠道白名单），白名单已移除。
        return {
            "success": True,
            "data": {
                "is_running": self._is_running,
                # webhook 运行态：计数 + 最近报文的**字段结构**（不记值）。
                "webhook": webhook_stat,
                # 入库闸门挡下的扩展名分布（累计，扩展名 → 次数）。
                # 看板据此显示「哪些类型正在被丢弃」—— 这是此前完全缺失的一维：
                # 丢弃只写 debug，界面上零痕迹（音频曾因此全丢而不自知）。
                # getattr 兜底：本方法会被 `__new__` 构造的实例（单测/部分宿主路径）
                # 调用，此时 `__init__` 没跑过、该属性不存在。为看板统计抛
                # AttributeError 会把「同步本身完全正常」表现成异常（本项目已记录过
                # 这一类缺陷，见 _webhook_stat_now 的同一处理）。
                # 源端游标扫描（主入库通道）的可见状态
                "source_scan_enabled": self._source_scan_enabled,
                # 总开关与 Webhook 入库闸门：看板据此决定 Webhook 异常提示是否展示
                # （关闭 webhook 时不该弹路由/被拒告警）。getattr 兜底 __new__ 实例。
                "enabled": bool(getattr(self, "_enabled", False)),
                "listen_transfer": bool(getattr(self, "_listen_transfer", True)),
                "source_scan_cron": self._source_scan_cron,
                "source_cursor": dict(self._source_cursor),
                "source_scan_last": self._source_scan_last,
                "ready_count": ready_count,
                "cooling_count": cooling_count,
                # 源端文件已不存在、等待同步轮清理的条目数（不计入上面两个数字）
                "stale_count": stale_count,
                "delay_hours": self._delay_hours,
                "last_status": self._last_status,
                "sync_pairs_count": len(self._sync_pairs),
                # 补传进度与限流状态，供看板展示
                "backfill_remaining": len(self._backfill_queue),
                "backfill_total": self._backfill_total,
                # ⚠️ 这里曾有 source_scan_enabled / source_scan_interval 的**第二份**
                # （直接读属性，无 getattr 兜底）。字典里重复的键不会报错、后者胜出，
                # 于是上面那份带兜底的写法被悄悄架空 —— `__new__` 构造的实例调本方法
                # 仍会 AttributeError。重复键是这类"看起来已经修了"的典型来源，
                # 加字段时务必先 grep 确认该键不存在。
                # strm 交叉验证：只给**配置与非逐条运行态**。
                # ⚠️ v0.8.0 删除了五份逐条视图（strm_suspects / strm_watch_detail /
                # strm_watch_clocks / strm_watching / strm_gen_requested）：看板早已
                # 改从 `/items` 的 `state` 派生同一批数据，这五份是同一事实的第二套
                # 取数路径。`/status` 保留的是"配置与整体健康"，不属于某个文件。
                "strm_regrace_hours": _strm.REGRACE_HOURS,
                "strm_grace_minutes": self._strm_grace_minutes,
                "strm_check_enabled": self._strm_check_enabled,
                "strm_generator": getattr(self, "_strm_generator", _STRM_GENERATOR_DEFAULT),
                "strm_suspect_remind_hours": getattr(self, "_strm_suspect_remind_hours", self.DEFAULT_STRM_SUSPECT_REMIND_HOURS),
                "strm_suspect_remind_start_hour": getattr(self, "_strm_suspect_remind_start_hour", self.DEFAULT_STRM_SUSPECT_REMIND_START_HOUR),
                "strm_suspect_remind_end_hour": getattr(self, "_strm_suspect_remind_end_hour", self.DEFAULT_STRM_SUSPECT_REMIND_END_HOUR),
                # CD2 上传队列查询的运行态。看板据此显示「这个保护到底有没有
                # 在工作」—— 它与 strm 交叉验证是**两个独立的保护**，一个
                # 开着不代表另一个也开着（默认就是关的）。
                # getattr 兜底：__new__ 构造的最小实例没有这些属性。
                "cd2_query_enabled": bool(getattr(self, "_cd2_query_enabled", False)),
                "cd2_api_url": getattr(self, "_cd2_api_url", ""),
                "cd2_token_set": bool(getattr(self, "_cd2_api_token", "")),
                "cd2_last_error": getattr(self, "_cd2_last_error", ""),
                "cd2_backoff_remaining": max(
                    0, int(float(getattr(self, "_cd2_backoff_until", 0.0) or 0.0) - now_ts)),
                "strm_gen_dir_limit": STRM_GEN_DIR_LIMIT,
                "strm_helper_ok": self._strm_helper_ready(),
                # 助手健康（有无人在生成 .strm）——与上面的"补生成是否可用"是两个问题：
                # 前者决定看板要不要挂"交叉验证可能大面积误报"的横幅，后者只决定
                # 「先尝试生成 strm」按钮的可点性。合并会让其中一个说假话。
                # 内部对 `_strm_check_enabled` / `_sync_pairs` 已做 getattr 兜底，
                # 因此 `__new__` 构造的最小实例上调用也安全。
                "helper_health": self._helper_health(),
                "rate_limit_enabled": self._rate_limit_enabled,
                "upload_window_count": self._upload_window_count,
                "upload_max_per_window": self._upload_max_per_window,
                # 窗口长度：看板用它把"还剩几个窗口"换算成分钟数
                # （`预计需要约 N 个窗口（N × M 分钟）`）。此前看板读的是
                # `statusData.upload_window_secs || 1800` —— 而 /status 从来不返回
                # 这个键，于是那行文案**永远按 1800 秒算**，即使用户把窗口改成了
                # 其它值。默认值恰好正确，所以这个缺口一直没被发现。
                #
                # ⚠️ 必须带 getattr 兜底：本方法会被 `__new__` 构造的实例调用
                # （单测与部分宿主路径），此时 `__init__` 没跑过。
                # 我加这个键时漏了兜底，当场让 5 条既有用例报 AttributeError ——
                # 同一个坑本文件里已经记过两次（见上方两条同款注释），这是第三次。
                # 新增任何 /status 字段时，先问自己：`__new__` 实例上它有值吗？
                "upload_window_secs": int(
                    getattr(self, "_upload_window_secs", 1800)),
                "upload_blocked_until": self._upload_blocked_until,
                # v0.8.5（TODO 9）：距当前窗口重置的分钟数。前端据此把
                # 「本窗口已用 N / 上限 M」补全成「约 N 分钟后重置」——
                # 用户关心的其实正是"还要等多久"。
                # 窗口从没启动过（_upload_window_start=0）时给 0，前端不显示。
                "upload_window_reset_min": self._window_reset_minutes(now_ts),
                # 历史风控退避次数：频繁退避 = 阈值该调了。缺属性兜底同上。
                "backoff_count": int(getattr(self, "_backoff_count", 0)),
                "last_force_ts": self._last_force_ts,
                "force_cooldown_days": self._force_cooldown_days,
                # 台账概览：一行一个文件，状态就是它的处境。
                # ⚠️ 这里给**计数**而不是明细：明细按状态各走各的端点（队列、
                # 观察清单、待处理、忽略都有），而这个字段回答的是"台账到底
                # 记了多少、都在什么状态" —— 用户要知道 SQLite 里是不是真的
                # 有东西，不必为此翻数据库。
                "ledger": self._ledger_overview(),
                # 传输进度快照（**只在跑同步时有值**，空闲为 None）。
                # 前端据此整块显示/隐藏进度区，不必逐个字段判空。
                # ⚠️ 它是瞬时观测：任务结束就被清掉（见 _progress_reset /
                # _progress_snapshot_clear）—— 留着过期数字比没有更糟。
                "ignored_total": len(getattr(self, "_ignored_rules", []) or []),
                "progress": self._progress_snapshot(),
            }
        }

    def _ledger_overview(self) -> Dict[str, Any]:
        """
        台账概览（各状态计数 + 同步成功数 + 事件流水行数）。

        Ledger overview. Never raises: a broken ledger degrades to an empty dict
        rather than breaking the whole dashboard.

        `synced_files` 与其它计数**不是互斥的**（同一个文件状态可能是待处理、
        而它历史上成功同步过）—— 它回答的是另一个问题：
        「这个台账到底见过多少真的传上去过的文件」，也就是用户要的
        「便于区分已成功的」。
        """
        ledger = getattr(self, "_ledger", None)
        if ledger is None:
            return {}
        try:
            counts = ledger.count_by_status()
            rows = ledger._query("SELECT COUNT(*) n FROM files WHERE synced_at IS NOT NULL")
            events = ledger._query("SELECT COUNT(*) n FROM events")
            return {
                "status_counts": counts,
                "total": sum(counts.values()),
                "synced_files": rows[0]["n"] if rows else 0,
                "events": events[0]["n"] if events else 0,
            }
        except Exception as e:
            logger.debug(f"[Rsync115Sync] 台账概览读取失败（已忽略）: {e}")
            return {}

    def _api_recent_events(self, limit: int = 20, before_id: Optional[int] = None):
        """按主键倒序读取最近事件（只读，键集分页）。"""
        try:
            n = max(1, min(50, int(limit)))
        except Exception:
            n = 20
        before: Optional[int] = None
        if before_id is not None:
            try:
                before = int(before_id)
            except Exception:
                before = None
        ledger = getattr(self, "_ledger", None)
        if ledger is None:
            return {"success": True, "items": [], "degraded": True}
        # 台账不可用（打不开/建表失败）时降级；只读查询失败由下方 except 降级
        if not getattr(ledger, "usable", False):
            return {"success": True, "items": [], "degraded": True}
        try:
            items = ledger.recent_events(limit=n, before_id=before)
        except Exception:
            return {"success": True, "items": [], "degraded": True}
        return {"success": True, "items": items, "degraded": False}
