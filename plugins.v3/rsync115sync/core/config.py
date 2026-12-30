"""配置读取与迁移（ConfigMixin）。

从主类搬出；配置状态仍挂组合实例。
"""
from __future__ import annotations

import time
from typing import Any, Dict

from app.sdk.logging import logger

from . import store as _store_mod
from ..strm import strm as _strm
from .ignore import add_rule as _ignore_add_rule


class ConfigMixin:
    """配置读取/迁移方法。"""

    @staticmethod
    def _read_grace_minutes(config: Dict[str, Any]) -> int:
        """
        读取观察宽限期（分钟）。**缺失**回默认，**填了 0** 则夹到下限 1。

        Read the grace window in minutes: missing → default; an explicit 0 → the
        lower bound, not the default.

        ⚠️ 这里刻意**不用** `config.get(k) or default` —— 那个写法把 `0` 和
        "没填" 当成同一件事，于是"我想尽快判定所以填 0"的用户会**静默拿到 5 分钟**，
        而不是他想要的"最短"。差别看似很小（都是等一会儿才判定），但方向是反的：
        用户表达的是"越小越好"，代码给了一个比它大 5 倍的值，而且屏幕上那个框
        显示的就是他填的 0。
        `delay_hours` 同理（那里的 hint 明说"设为 0 可关闭等待"），它用的是
        `config.get(k, default)` 而不是 `or`，语义一致。
        """
        raw = config.get("strm_grace_minutes")
        if raw is None or raw == "":
            return _strm.DEFAULT_GRACE_MINUTES
        try:
            return max(_strm.MIN_GRACE_MINUTES, int(float(raw)))
        except (TypeError, ValueError):
            return _strm.DEFAULT_GRACE_MINUTES

    def _read_source_scan_cron(self, config: Dict[str, Any]) -> str:
        """
        读取源端扫描的 cron 表达式，并兼容旧的「间隔秒数」配置。

        Read the source-scan cron, migrating the old "interval in seconds" key.

        兼容规则（**必须存在**，否则老用户升级后节奏会静默变化）：

          · 有 `source_scan_cron` → 用它；
          · 否则有 `source_scan_interval`（秒）→ 换算成等价的 `*/N * * * *`。
            cron 的最小粒度是分钟，因此向上取整到分钟（600 秒 → `*/10`）；
            小于 60 秒的值按 1 分钟处理，并在日志里说明 —— 静默夹紧会让用户
            以为自己配的 30 秒生效了。
          · 都没有 → 默认 `*/30 * * * *`。

        ⚠️ 表达式本身**不在这里校验**：非法 cron 由 `CronTrigger.from_crontab`
        在注册 service 时抛错，而那条路已有 try/except 与日志（与「定时检查」
        同一个处理方式）。在这里再校验一次会形成两处判据，迟早不一致。
        """
        cron = str(config.get("source_scan_cron") or "").strip()
        if cron:
            return cron

        legacy = config.get("source_scan_interval")
        if legacy is not None:
            try:
                secs = int(float(legacy))
            except (TypeError, ValueError):
                secs = 0
            if secs > 0:
                minutes = max(1, round(secs / 60))
                if secs < 60:
                    logger.info(f"[Rsync115Sync] 源端扫描间隔 {secs} 秒小于 cron 的最小粒度"
                                f"（1 分钟），已按 1 分钟处理")
                logger.info(f"[Rsync115Sync] 源端扫描间隔已从「{secs} 秒」换算为 cron "
                            f"表达式「*/{minutes} * * * *」（该配置项已改为 cron，见配置页）")
                return f"*/{minutes} * * * *"

        return self._SOURCE_SCAN_CRON_DEFAULT

    @staticmethod
    def _warn_on_legacy_grace_unit(config: Dict[str, Any]) -> None:
        """
        旧的 `strm_grace_hours`（小时）已换成 `strm_grace_minutes`（分钟）。

        The grace window unit changed from hours to minutes; the key was renamed.

        ⚠️ **必须显式提示，不能静默换算。** 旧键里存的 `6.0` 表示 6 小时；
        若按同名语义继续读并换个单位解释，它会变成 **6 分钟** —— 而 6 分钟正是
        最坏的一种表现：strm 还没生成就大面积判成"疑似上传异常"，
        于是用户收到一堆假的坏消息，然后开始无视这个功能。
        （换个方向把 `6.0` 当小时再换算成 360 分钟同样错，只是错得不那么吵。）

        正确做法就是**不猜**：值回落到新默认（5 分钟），并明确告诉用户旧值已失效、
        需要自己去配置页重设一次。配置页那栏的 hint 里也写着单位是分钟。

        Static 是为了能在 `__new__` 构造的实例上跑（单测路径）；它只读 config、只写日志。
        """
        if not config or config.get("strm_grace_minutes") is not None:
            return
        legacy = config.get("strm_grace_hours")
        if legacy is None:
            return
        logger.info(f"[Rsync115Sync] ⚠️ 配置项「strm_grace_hours」已废弃：观察宽限期的单位从"
                    f"**小时**改为**分钟**，键名随之改为 strm_grace_minutes。"
                    f"你原来的值（{legacy} 小时）不会被自动换算 —— 静默换个单位去解释同一个数"
                    f"会让 6 小时变成 6 分钟，从而大面积误报。"
                    f"当前已回落到新默认 {5} 分钟，请到配置页「strm 交叉验证」里按分钟重设。")

    def _migrate_legacy_defaults(self, config: Dict[str, Any]):
        """
        把老用户的「旧默认值」平滑迁移到新默认值。

        Migrate legacy defaults to the new ones for existing users.

        只在当前值**恰好等于旧默认串**时才替换——用户只要手工改过任何一个字符，
        就完全不动，绝不覆盖自定义配置。
        A value is replaced ONLY when it exactly equals the old default string.
        If the user changed even one character, nothing is touched — a customised
        setting is never overwritten.

        迁移后必须 update_config 固化，否则存在竞态：用户先打开配置页拿到旧值，
        后端重载完成迁移，用户再保存时又把旧值覆盖回去。
        The result must be persisted via update_config, otherwise a race exists:
        the user opens the form and holds the old values, a reload completes the
        migration, then the user saves and writes the old values back.

        幂等 / idempotent: 迁移后取值已等于新默认，不再匹配旧串，重复调用无副作用。
        """
        try:
            changed = {}
            # ⚠️ 判据写成「当前值 ∈ 该字段的**全部**旧默认串」。这里原先是
            # 逐字段比对**单个**旧默认串，于是第二代旧默认值（含字幕但不含音频
            # 的那串）既不等于第一代、也不等于新默认，永远不被迁移 ——
            # 用户看到的现象是「按文档升级了，音频还是不传」，而配置页那栏
            # 显示着一串看起来很正常的扩展名，无从判断它是"用户自己填的"。
            # Compare against EVERY generation of legacy defaults for that field.
            for field, legacy_values in self._LEGACY_DEFAULTS_ALL.items():
                cur = str(config.get(field) or "").strip()
                if not cur or cur not in legacy_values:
                    continue
                new_value = self._LEGACY_MIGRATION_TARGETS[field]
                setattr(self, self._LEGACY_MIGRATION_ATTRS[field], new_value)
                changed[field] = new_value

            if changed:
                merged = dict(config)
                merged.update(changed)
                self.update_config(merged)
                logger.info(f"[Rsync115Sync] 🔧 已迁移旧默认配置: {', '.join(changed)}")
        except Exception as e:
            # 迁移失败不应影响插件启动，保留原配置即可
            logger.warning(f"[Rsync115Sync] 旧配置迁移失败（保持原值）: {e}")

    def _migrate_legacy_failed_once(self) -> None:
        """
        把旧的 `missing_files` / `corrupt_files` 两份数组一次性迁入 failed 视图。

        ⚠️ 用**独立的** ledger meta 标记，不复用 `legacy_migrated`：后者在
        v0.5/v0.6 就已经置位，老用户升级时会被误判成"已经迁过"，而紧接着
        `_LEDGER_OWNED_DATA_KEYS` 又会删掉旧键 —— 失败清单静默消失，
        看板与 `/status` 显示 0。
        """
        ledger = getattr(self, "_ledger", None)
        if ledger is None:
            return          # 降级模式由 `init_plugin` 的 failed_files 恢复分支处理
        try:
            if ledger.get_meta("legacy_failed_migrated") == "1":
                return
        except Exception:
            return
        now_ts = time.time()
        seeded = 0
        for kind, reason in (("corrupt_files", _store_mod.FAIL_CORRUPT),
                             ("missing_files", _store_mod.FAIL_MISSING)):
            saved = self.get_data(kind) or []
            if not isinstance(saved, list):
                continue
            for k in saved:
                if not isinstance(k, str) or k in self._failed_files:
                    continue
                self._failed_files[k] = {"ts": now_ts, "reason": reason}
                seeded += 1
        ledger.set_meta("legacy_failed_migrated", "1")
        if seeded:
            logger.info(f"[Rsync115Sync] 已把旧异常清单迁入台账 failed "
                        f"状态: {seeded} 个")

    def _migrate_ignored_rows_to_rules(self) -> None:
        """
        把台账里遗留的 `status='ignored'` 文件行一次性转成 exact 规则并删行。

        v0.7.0 起忽略只有一份真相源：`_ignored_rules`（规则）。旧版本曾把
        「映射名:相对路径」形式的规则同时写一份台账文件行，于是同一个"已忽略"
        有两份存储；新增忽略只写规则不写行，两份长期不一致。这里做**反向迁移**：
        每一行转成一条 exact 规则（key 原样作为规则文本），然后删行。

        幂等且只做一次（ledger meta 标记）；`_ignore_add_rule` 自带去重，
        因此即使标记丢失重复执行也不会产生重复规则。
        """
        if self._ledger is None:
            return
        if self._ledger.get_meta("ignored_rows_to_rules") == "1":
            return
        # ⚠️ 不能用 `self._ledger._query`：它**吞掉异常返回空列表**，读失败会被
        # 当成"没有遗留行"，随后 `set_meta` 把迁移标记置位，从此再也不会重试。
        # 这里直接用连接，异常时**不写标记**，下次启动再试。
        try:
            with self._ledger._connect() as conn:
                rows = list(conn.execute(
                    "SELECT key FROM files WHERE status = 'ignored'"))
        except Exception as e:
            logger.warning(f"[Rsync115Sync] 读取遗留忽略行失败（下次启动重试）: {e}")
            return
        added = 0
        for row in rows:
            key = str(row["key"])
            if _ignore_add_rule(self._ignored_rules, key, "exact",
                                created_by="migration", source="ledger"):
                added += 1
            self._ledger.delete(key)
        if added:
            self.save_data("ignored_files", self._ignored_rules)
        self._ledger.set_meta("ignored_rows_to_rules", "1")
        if rows:
            logger.info(f"[Rsync115Sync] 📒 已把 {len(rows)} 条遗留忽略行转为规则"
                        f"（新增 {added} 条，其余已存在）")

    def _migrate_legacy_state_once(self) -> None:
        """
        把旧版 `save_data` 字典里**无法重建**的那部分导入台账，只做一次。

        Migrate the parts of the legacy `save_data` state that CANNOT be rebuilt.

        ## 为什么只迁这两个（而不是全部 18 个字典）

        逐类核对过「丢了能不能靠扫描重建」：

        | 旧字典 | 丢了会怎样 | 处理 |
        |---|---|---|
        | `ignored_files` | **用户手工建的规则，不可重建** —— 丢了那些特意忽略的文件会重新变成告警，得一条条再加 | **必须迁** |
        | `strm_suspects` | 可重建，但会丢失「该文件曾同步成功过」（origin=watch）这一信息 | **建议迁** |
        | `pending_queue` | 扫描按 mtime 重新发现（代价：冷却重新计时）| 丢弃 |
        | `strm_watch` | 扫描重新登记（代价：宽限期重新计时）| 丢弃 |
        | `strm_gen_requested` | 丢失「已补生成过」标记（代价：可能重复点补生成）| 丢弃 |
        | `backfill_queue` | 重扫即可 | 丢弃 |

        迁移标记写进 `meta` 表，因此**重载/重启都不会重复导入**。

        ## 为什么旧的 save_data 键**不删**

        迁移后仍保留旧键，作为「迁移结果对不对」的对照。等新台账稳定运行一段时间
        后再清理 —— 现在就删的话，万一迁移有偏差，用户的数据就真没了。
        """
        if self._ledger is None:
            return
        if self._ledger.get_meta("legacy_migrated") == "1":
            return

        migrated = {"ignored": 0, "suspects": 0}

        # ① 忽略规则：**不可重建**，必须迁
        #
        # ⚠️ v0.7.0 起**不再写台账行**：忽略的真相源就是 `_ignored_rules`
        # （规则支持 exact / contains，台账的 key 装不下"某剧名"这种模式）。
        # 此前这里把「形如 映射名:相对路径」的规则同时写一份 `status='ignored'`
        # 的文件行，于是同一个"已忽略"有两份存储，而新增忽略只写规则不写行 ——
        # `/items` 与「已忽略」页长期不一致。规则本身已经由 `init_plugin`
        # 从 save_data 载入，这里无需再动。
        rules = self.get_data("ignored_files") or []
        if isinstance(rules, list):
            migrated["ignored"] = 0

        # ② strm 疑似清单：可重建，但迁移能保住原始时间戳
        suspects = self.get_data("strm_suspects") or {}
        if isinstance(suspects, dict):
            for key, entry in suspects.items():
                ts = None
                if isinstance(entry, dict):
                    try:
                        ts = float(entry.get("ts") or 0) or None
                    except (TypeError, ValueError):
                        ts = None
                if self._ledger.upsert(str(key), _store_mod.STATUS_SUSPECT,
                                      ingest_source=_store_mod.SOURCE_LEGACY,
                                      enqueued_at=ts, verified_at=ts):
                    migrated["suspects"] += 1

        self._ledger.set_meta("legacy_migrated", "1")
        logger.info(f"[Rsync115Sync] 📒 文件台账已建立，旧数据迁移完成："
                    f"忽略条目 {migrated['ignored']} / 疑似 {migrated['suspects']}"
                    f"（旧 save_data 键已清除，避免陈旧快照被反复回填）")

