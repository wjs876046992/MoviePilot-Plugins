"""看板配置 API（ConfigApiMixin）：配置读写与忽略规则增删。

从主类搬出；状态仍留组合实例。
"""
from __future__ import annotations

from typing import Any, Dict

from .. import _normalize_strm_generator
from ..core.constants import (
    AUTO_RETRY_ENABLED_DEFAULT as _AUTO_RETRY_ENABLED_DEFAULT,
    AUTO_RETRY_LIMIT_DEFAULT as _AUTO_RETRY_LIMIT_DEFAULT,
    CD2_API_URL_DEFAULT as _CD2_API_URL_DEFAULT,
    CD2_QUERY_ENABLED_DEFAULT as _CD2_QUERY_ENABLED_DEFAULT,
    STRM_GENERATOR_DEFAULT as _STRM_GENERATOR_DEFAULT,
)


class ConfigApiMixin:
    """看板配置/忽略规则 API。"""

    def _api_get_config(self):
        return {
            "success": True,
            "data": {
                "enabled": self._enabled,
                "listen_transfer": self._listen_transfer,
                "source_scan_enabled": self._source_scan_enabled,
                "source_scan_cron": self._source_scan_cron,
                # webhook（第二入库来源）：入口只认 `source=rsync115sync`，
                # 无可配置项。曾有的渠道白名单已随其移除（DEVELOPMENT §4.0a）。
                "strm_check_enabled": self._strm_check_enabled,
                "strm_generator": getattr(self, "_strm_generator", _STRM_GENERATOR_DEFAULT),
                "strm_grace_minutes": self._strm_grace_minutes,
                "strm_suspect_remind_hours": self._strm_suspect_remind_hours,
                "strm_suspect_remind_start_hour": self._strm_suspect_remind_start_hour,
                "strm_suspect_remind_end_hour": self._strm_suspect_remind_end_hour,
                # CD2 上传队列查询。**token 不回传完整值** —— 配置页只需要
                # 知道"是否已填"，回传原值会让凭据出现在每一次配置读取的响应里
                # （浏览器缓存、日志、代理）。已填时给一个哨兵串，前端据此显示
                # 「已配置（留空表示保持不变）」。
                # The token is never echoed; a sentinel tells the UI one is set.
                "cd2_query_enabled": self._cd2_query_enabled,
                "cd2_api_url": self._cd2_api_url,
                "cd2_api_token_set": bool(self._cd2_api_token),
                "cd2_last_error": self._cd2_last_error,
                "notify": self._notify,
                "delay_hours": self._delay_hours,
                "cron": self._cron,
                "sync_pairs": self._sync_pairs,
                "media_extensions": self._media_extensions,
                "exclude_patterns": self._exclude_patterns,
                "sidecar_copy_extensions": getattr(
                    self, "_sidecar_copy_extensions", self.DEFAULT_SIDECAR_COPY_EXTENSIONS),
                "rsync_timeout": self._rsync_timeout,
                "task_timeout": self._task_timeout,
                "rate_limit_enabled": self._rate_limit_enabled,
                "upload_batch_size": self._upload_batch_size,
                "upload_max_per_window": self._upload_max_per_window,
                "upload_window_secs": self._upload_window_secs,
                "backoff_secs": self._backoff_secs,
                "rate_limit_keywords": self._rate_limit_keywords,
                "force_cooldown_days": self._force_cooldown_days,
                "auto_retry_enabled": self._auto_retry_enabled,
                "auto_retry_limit": self._auto_retry_limit,
            }
        }

    def _api_save_config(self, config: Dict[str, Any]):
        if not config:
            return {"success": False, "message": "配置数据为空"}
        self._enabled = config.get("enabled", False)
        self._listen_transfer = config.get("listen_transfer", True)
        self._source_scan_enabled = bool(
            config.get("source_scan_enabled", self._SOURCE_SCAN_ENABLED_DEFAULT)
        )
        self._source_scan_cron = self._read_source_scan_cron(config)
        self._notify = config.get("notify", True)
        self._delay_hours = float(config.get("delay_hours", 4.0))
        self._cron = config.get("cron", "0 */2 * * *")
        self._sync_pairs = config.get("sync_pairs") or []
        self._media_extensions = config.get("media_extensions") or self.DEFAULT_MEDIA_EXTENSIONS
        self._exclude_patterns = config.get("exclude_patterns") or self.DEFAULT_EXCLUDE_PATTERNS
        raw_sidecar_exts = config.get("sidecar_copy_extensions")
        self._sidecar_copy_extensions = str(
            raw_sidecar_exts if str(raw_sidecar_exts or "").strip()
            else self.DEFAULT_SIDECAR_COPY_EXTENSIONS)
        config["sidecar_copy_extensions"] = self._sidecar_copy_extensions
        self._rsync_timeout = int(config.get("rsync_timeout") or self.DEFAULT_RSYNC_TIMEOUT)
        self._task_timeout = int(config.get("task_timeout") or self.DEFAULT_TASK_TIMEOUT)
        # 上传限流配置：允许用户按自己的风控容忍度调整
        self._rate_limit_enabled = bool(config.get("rate_limit_enabled", True))
        self._upload_batch_size = max(0, int(config.get("upload_batch_size") or 200))
        self._upload_max_per_window = max(0, int(config.get("upload_max_per_window") or 500))
        self._upload_window_secs = max(1, int(config.get("upload_window_secs") or 1800))
        self._backoff_secs = max(1, int(config.get("backoff_secs") or 3600))
        if config.get("rate_limit_keywords"):
            self._rate_limit_keywords = config.get("rate_limit_keywords")
        self._force_cooldown_days = max(0, int(config.get("force_cooldown_days") or 7))
        # 上传失败自动重试预算（与 init_plugin 保持一致）
        self._auto_retry_enabled = bool(
            config.get("auto_retry_enabled", _AUTO_RETRY_ENABLED_DEFAULT))
        try:
            self._auto_retry_limit = max(
                1, min(9, int(config.get("auto_retry_limit")
                               or _AUTO_RETRY_LIMIT_DEFAULT)))
        except (TypeError, ValueError):
            self._auto_retry_limit = _AUTO_RETRY_LIMIT_DEFAULT
        # strm 交叉验证配置（与 init_plugin 保持一致）
        self._strm_check_enabled = bool(config.get("strm_check_enabled", True))
        self._strm_generator = _normalize_strm_generator(
            config.get("strm_generator", _STRM_GENERATOR_DEFAULT))
        config["strm_generator"] = self._strm_generator
        if not self._strm_check_enabled:
            self._retire_strm_watch_if_disabled()
        self._strm_grace_minutes = self._read_grace_minutes(config)
        self._strm_suspect_remind_hours = max(
            0, int(config.get("strm_suspect_remind_hours", self.DEFAULT_STRM_SUSPECT_REMIND_HOURS))
        )
        self._strm_suspect_remind_start_hour = max(
            0, min(23, int(config.get("strm_suspect_remind_start_hour", self.DEFAULT_STRM_SUSPECT_REMIND_START_HOUR)))
        )
        self._strm_suspect_remind_end_hour = max(
            0, min(23, int(config.get("strm_suspect_remind_end_hour", self.DEFAULT_STRM_SUSPECT_REMIND_END_HOUR)))
        )
        # CD2 上传队列查询（与 init_plugin 保持一致）
        self._cd2_query_enabled = bool(
            config.get("cd2_query_enabled", _CD2_QUERY_ENABLED_DEFAULT))
        self._cd2_api_url = str(config.get("cd2_api_url") or _CD2_API_URL_DEFAULT).strip()
        # ⚠️ token 的保存语义是**三态**，不能直接赋值：
        #   · 字段缺失（老前端/未渲染）：保持原值；
        #   · 空串：用户明确清空 ⇒ 清空；
        #   · 非空：覆盖。
        #
        # 🔴 **必须同时回写进 `config` 字典**（这是上线后实测到的真 bug）：
        # 本方法末尾的 `update_config(config)` 持久化的是**这个字典**，
        # 只把值赋给 `self._cd2_api_token` 的话，内存里有、配置库里没有 ——
        # 重载插件后 token 就没了，而界面上看起来"已保存成功"。
        # 现象极难自查：保存返回成功、开关显示已开启、只有「填了 Token」
        # 的提示始终不出现（因为 `cd2_api_token_set` 读的是内存属性，
        # 当次会话里为真，重载后变假）。
        # The dict is what gets persisted; assigning only to the instance attribute
        # silently loses the token on reload.
        #
        # 另外**不要**把空串原样写进 config：`cd2_api_token_set` 为真而我们收到
        # 空串时，"键缺失 = 保持原值"才是正确语义 —— 由前端 `_payloadForBackend`
        # 保证（它在已配置状态下把空 token 的键整个删掉）。这里只处理
        # "键确实存在"的情况，并把结果同步回字典。
        if "cd2_api_token" in config:
            self._cd2_api_token = str(config.get("cd2_api_token") or "").strip()
            config["cd2_api_token"] = self._cd2_api_token
        else:
            # 键缺失（前端判为"保持不变"）：把内存里的现值写进字典，
            # 否则 `update_config` 会把该字段从配置里抹掉。
            config["cd2_api_token"] = self._cd2_api_token
        # 同理：地址与开关也要以最终生效值回写，避免 "内存/配置库" 分叉。
        config["cd2_api_url"] = self._cd2_api_url
        config["cd2_query_enabled"] = self._cd2_query_enabled
        # 配置变了，缓存的连通性结论立刻失效 —— 否则用户刚填对地址，
        # 还要等缓存过期或静默期结束才生效，看起来像"填了没用"。
        self._cd2_cache = {}
        self._cd2_mount_cache = {}
        self._cd2_backoff_until = 0.0
        self._warn_on_legacy_grace_unit(config)
        self.update_config(config)
        refreshed = self._refresh_scheduled_job()
        return {
            "success": True,
            "message": "配置保存成功" + ("" if refreshed else "（定时任务重建失败，请手动重载插件）"),
        }

    def _api_get_ignored(self, page: int = 1, page_size: int = 0):
        rules = getattr(self, "_ignored_rules", []) or []
        try:
            psize = int(page_size or 0)
            pnum = max(1, int(page or 1))
        except (TypeError, ValueError):
            psize = 0
        if psize <= 0:
            return {"success": True, "data": rules}
        return {"success": True,
                "data": self._paginate_items(rules, len(rules), pnum, psize)}

    def _api_add_ignore(self, body: Dict[str, Any]):
        rule = (body or {}).get("rule", "").strip()
        match = (body or {}).get("match", "contains")
        if not rule:
            return {"success": False, "message": "规则不能为空"}
        ok = self._add_ignore_rule(rule=rule, match=match, created_by="Web", source="web")
        return {"success": ok, "message": "已加入忽略清单" if ok else "规则已存在或添加失败"}

    def _api_remove_ignore(self, body: Dict[str, Any]):
        idx = (body or {}).get("index")
        rule = (body or {}).get("rule")
        target = idx if isinstance(idx, int) else rule
        if target is None:
            return {"success": False, "message": "缺少指定索引或规则"}
        ok = self._remove_ignore_rule(target)
        return {"success": ok, "message": "已从忽略清单移除" if ok else "未找到匹配规则"}
