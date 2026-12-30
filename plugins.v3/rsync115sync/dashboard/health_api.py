"""健康自检 API（HealthApiMixin）：只读健康自检与最近摘要。

从主类搬出；文件探测池/并发锁是组合根的运行时辅助，经包根引用。
"""
from __future__ import annotations

import shutil
import time
from typing import Any, Dict, List, Optional

from apscheduler.triggers.cron import CronTrigger
from app.sdk.logging import logger

from .. import _HEALTH_CD2_TIMEOUT, _HEALTH_FS_BUDGET_SECS, _HEALTH_FS_POOL, _HEALTH_RUN_LOCK
from ..cd2 import cd2 as _cd2
from ..core import health as _health
from ..core.paths import pair_name as _pair_name


class HealthApiMixin:
    """健康自检 API。"""

    def _api_health_check(self, body: Optional[Dict[str, Any]] = None):
        """执行只读健康自检（环境 + 参数），可选持久化摘要。"""
        if not _HEALTH_RUN_LOCK.acquire(blocking=False):
            return {"success": False, "message": "已有健康自检正在执行，请稍后再试"}
        try:
            payload = body if isinstance(body, dict) else {}
            persist = bool(payload.get("persist"))
            cfg = payload.get("config")
            if not isinstance(cfg, dict):
                try:
                    cfg = dict(self._api_get_config().get("data") or {})
                except Exception:
                    cfg = {}
            items: List[Dict[str, Any]] = []

            # ---- 环境检查：rsync 命令 ----
            if shutil.which("rsync"):
                items.append(self._health_item(
                    "env:rsync", None, _health.LEVEL_OK, "rsync 命令可用",
                    "系统已安装 rsync，可正常执行同步。"))
            else:
                items.append(self._health_item(
                    "env:rsync", None, _health.LEVEL_SEVERE, "系统未安装 rsync 命令",
                    "请在终端执行 apt update && apt install -y rsync 后重试。"))

            pairs = cfg.get("sync_pairs") if isinstance(cfg.get("sync_pairs"), list) else []
            # 文件系统探测（固定 daemon 线程池 + 10 秒总预算，不遍历目录）
            probe_targets: List[str] = []
            for pair in pairs:
                if isinstance(pair, dict):
                    for fld in ("src", "strm_dir"):
                        val = pair.get(fld)
                        if isinstance(val, str) and val.strip():
                            probe_targets.append(val.strip())
            fs_result = _HEALTH_FS_POOL.probe(probe_targets, _HEALTH_FS_BUDGET_SECS) if probe_targets else {}

            def _pair_name(pair: Dict[str, Any], idx: int) -> str:
                name = str(pair.get("name") or "").strip()
                return name or f"映射 #{idx + 1}"

            for idx, pair in enumerate(pairs):
                if not isinstance(pair, dict):
                    continue
                label = _pair_name(pair, idx)
                src = str(pair.get("src") or "").strip()
                strm_dir = str(pair.get("strm_dir") or "").strip()
                dest = str(pair.get("dest") or "").strip()
                if not src:
                    items.append(self._health_item(
                        f"env:pair:{idx}:src_missing_field", None, _health.LEVEL_SEVERE,
                        f"映射「{label}」未填写本地源目录",
                        "没有源目录无法同步；请在映射卡片填写本地源目录。",
                        pair_index=idx))
                if not dest:
                    items.append(self._health_item(
                        f"env:pair:{idx}:dest_missing_field", None, _health.LEVEL_SEVERE,
                        f"映射「{label}」未填写 CD2 挂载 115 目录",
                        "没有目标目录无法上传；请在映射卡片填写 CD2 挂载 115 目录。",
                        pair_index=idx))
                else:
                    st = fs_result.get(src, "timeout")
                    if st == "ok":
                        items.append(self._health_item(
                            f"env:pair:{idx}:src", None, _health.LEVEL_OK,
                            f"映射「{label}」源目录可读",
                            f"本地源目录存在且可读：{src}", pair_index=idx))
                    elif st == "missing":
                        items.append(self._health_item(
                            f"env:pair:{idx}:src", None, _health.LEVEL_SEVERE,
                            f"映射「{label}」源目录不存在",
                            f"请检查本地源目录路径是否存在且已映射进容器：{src}",
                            pair_index=idx))
                    elif st == "timeout":
                        items.append(self._health_item(
                            f"env:pair:{idx}:src", None, _health.LEVEL_UNVERIFIED,
                            f"映射「{label}」源目录探测超时",
                            "文件系统在预算内未响应，暂无法确认源目录状态。",
                            pair_index=idx))
                    else:
                        items.append(self._health_item(
                            f"env:pair:{idx}:src", None, _health.LEVEL_NOTICE,
                            f"映射「{label}」源目录不可读",
                            f"路径存在但无法作为目录读取（检查权限或是否指向文件）：{src}",
                            pair_index=idx))
                if strm_dir:
                    st = fs_result.get(strm_dir, "timeout")
                    if st == "ok":
                        items.append(self._health_item(
                            f"env:pair:{idx}:strm_dir", None, _health.LEVEL_OK,
                            f"映射「{label}」strm 目录可读",
                            f"strm 目录存在且可读：{strm_dir}", pair_index=idx))
                    elif st == "missing":
                        items.append(self._health_item(
                            f"env:pair:{idx}:strm_dir", None, _health.LEVEL_NOTICE,
                            f"映射「{label}」strm 目录尚不存在",
                            f"外部工具可能稍后创建；如需上传确认/伴生复制请先创建该目录：{strm_dir}",
                            pair_index=idx))
                    elif st == "timeout":
                        items.append(self._health_item(
                            f"env:pair:{idx}:strm_dir", None, _health.LEVEL_UNVERIFIED,
                            f"映射「{label}」strm 目录探测超时",
                            "文件系统在预算内未响应，暂无法确认 strm 目录状态。",
                            pair_index=idx))
                    else:
                        items.append(self._health_item(
                            f"env:pair:{idx}:strm_dir", None, _health.LEVEL_NOTICE,
                            f"映射「{label}」strm 目录不可读",
                            f"路径存在但无法作为目录读取：{strm_dir}", pair_index=idx))

            # ---- CD2 连通性与挂载归属（只读探测，绝不写运行期缓存/退避）----
            stored_url = str(getattr(self, "_cd2_api_url", "") or "")
            stored_token = str(getattr(self, "_cd2_api_token", "") or "")
            creds = _health.resolve_cd2_credentials(cfg, stored_url, stored_token)
            url, token = creds["url"], creds["token"]
            if not token:
                reason = creds["note"] or "未配置 CD2 API Token（或已清空）：无法核对 CD2 连通与挂载归属。"
                items.append(self._health_item(
                    "env:cd2:connectivity", "strm", _health.LEVEL_UNVERIFIED,
                    "CD2 连通性未核实", reason))
                for idx, pair in enumerate(pairs):
                    if isinstance(pair, dict) and str(pair.get("dest") or "").strip():
                        items.append(self._health_item(
                            f"env:pair:{idx}:dest_mount", None, _health.LEVEL_UNVERIFIED,
                            f"映射「{_pair_name(pair, idx)}」CD2 挂载归属未核实",
                            "填写 CD2 API Token 后可核对目标目录是否真的在已挂载目录下。",
                            pair_index=idx))
            elif not creds["valid_scheme"]:
                items.append(self._health_item(
                    "env:cd2:connectivity", "strm", _health.LEVEL_UNVERIFIED,
                    "CD2 连通性未核实",
                    "CD2 API 地址需以 http:// 或 https:// 开头。",
                    current=url))
            else:
                mounts = None
                version = "unknown"
                err_text = ""
                try:
                    mounts = _cd2.fetch_mount_map(url, token, timeout=_HEALTH_CD2_TIMEOUT)
                    try:
                        version = _cd2.fetch_product_version(url, token, timeout=_HEALTH_CD2_TIMEOUT)
                    except Exception:
                        version = "unknown"
                except Exception as exc:
                    msg = str(exc)
                    if token:
                        msg = msg.replace(token, "***")
                    err_text = msg[:120]
                if err_text:
                    items.append(self._health_item(
                        "env:cd2:connectivity", "strm", _health.LEVEL_UNVERIFIED,
                        "CD2 连通性未核实",
                        f"连接失败：{err_text}", current=url))
                    for idx, pair in enumerate(pairs):
                        if isinstance(pair, dict) and str(pair.get("dest") or "").strip():
                            items.append(self._health_item(
                                f"env:pair:{idx}:dest_mount", None, _health.LEVEL_UNVERIFIED,
                                f"映射「{_pair_name(pair, idx)}」CD2 挂载归属未核实",
                                "CD2 接口暂不可达，无法确认目标目录是否在挂载点下。",
                                pair_index=idx))
                else:
                    items.append(self._health_item(
                        "env:cd2:connectivity", "strm", _health.LEVEL_OK,
                        "CD2 连通正常",
                        f"CD2 API 可访问（版本：{version}），当前挂载 {len(mounts or {})} 个目录。",
                        current=version))
                    for idx, pair in enumerate(pairs):
                        if not isinstance(pair, dict):
                            continue
                        dest = str(pair.get("dest") or "").strip()
                        if not dest:
                            # 空 dest 已在上面 CD2 无关循环里报 severe，这里跳过挂载核对
                            continue
                        res = _cd2.match_mount_for_dest(dest, mounts or {})
                        if res.get("matched"):
                            items.append(self._health_item(
                                f"env:pair:{idx}:dest_mount", None, _health.LEVEL_OK,
                                f"映射「{_pair_name(pair, idx)}」CD2 挂载已核实",
                                f"目标目录位于已挂载目录 {res.get('mount_point')} 下。",
                                pair_index=idx))
                        elif res.get("ambiguous"):
                            items.append(self._health_item(
                                f"env:pair:{idx}:dest_mount", None, _health.LEVEL_NOTICE,
                                f"映射「{_pair_name(pair, idx)}」CD2 挂载归属存在歧义",
                                "多个挂载点的路径后缀同样匹配，请人工确认目标目录归属。",
                                pair_index=idx, current=dest))
                        elif not mounts:
                            items.append(self._health_item(
                                f"env:pair:{idx}:dest_mount", None, _health.LEVEL_SEVERE,
                                f"映射「{_pair_name(pair, idx)}」CD2 当前没有任何已挂载目录",
                                "CD2 接口可达但挂载表为空：请确认 CD2 已完成挂载，否则文件可能写入本地磁盘。",
                                pair_index=idx, current=dest))
                        else:
                            items.append(self._health_item(
                                f"env:pair:{idx}:dest_mount", None, _health.LEVEL_SEVERE,
                                f"映射「{_pair_name(pair, idx)}」CD2 目标目录未落在已挂载目录下",
                                "疑似挂载未生效，文件可能写入本地磁盘；请确认 CD2 映射无误"
                                "（若容器与宿主机挂载写法特殊，请人工核对）。",
                                pair_index=idx, current=dest))

            # ---- 参数与映射合理性规则 ----
            try:
                items.extend(_health.evaluate_params(
                    cfg, pairs, cron_factory=lambda expr: CronTrigger.from_crontab(expr)))
            except Exception as exc:
                logger.warning(f"[Rsync115Sync] 健康自检参数规则异常（已忽略）: {exc}")

            counts = {
                _health.LEVEL_OK: 0,
                _health.LEVEL_NOTICE: 0,
                _health.LEVEL_SEVERE: 0,
                _health.LEVEL_UNVERIFIED: 0,
            }
            for it in items:
                lvl = it.get("level")
                if lvl in counts:
                    counts[lvl] += 1
            overall = _health.overall_level(counts)
            highlights: List[str] = []
            budget_chars = 600
            for it in items:
                if it.get("level") == _health.LEVEL_OK:
                    continue
                title = str(it.get("title") or "")
                if not title:
                    continue
                if sum(len(h) for h in highlights) + len(title) > budget_chars:
                    break
                highlights.append(title)
                if len(highlights) >= 5:
                    break
            summary = {
                "checked_at": time.time(),
                "overall": overall,
                "counts": counts,
                "highlights": highlights,
            }
            if persist:
                try:
                    self.save_data("health_summary", summary)
                except Exception:
                    pass
            return {"success": True, "summary": summary, "items": items}
        finally:
            _HEALTH_RUN_LOCK.release()

    def _api_health_summary(self):
        """读取最近一次持久化的健康自检摘要（只读）。"""
        try:
            summary = self.get_data("health_summary")
        except Exception:
            summary = None
        return {"success": True, "summary": summary if isinstance(summary, dict) else None}

    @staticmethod
    def _health_item(item_id: str, group: Optional[str], level: str, title: str,
                     detail: str, pair_index: Optional[int] = None,
                     current: Any = None, suggested: Any = None,
                     fix: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """构造单条健康检查结果项（与 health.evaluate_params 同结构）。"""
        return {
            "id": item_id,
            "group": group,
            "level": level,
            "title": title,
            "detail": detail,
            "current_value": current,
            "suggested_value": suggested,
            "pair_index": pair_index,
            "fix": fix,
        }
