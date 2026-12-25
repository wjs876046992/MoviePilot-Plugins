"""
健康自检纯规则引擎（不依赖 MoviePilot 宿主）。

Pure rule engine for the plugin health check.

为什么单独成模块：自检要覆盖「参数合理性」与「映射场景判定」两类纯逻辑，
而 `__init__.py` / `strm_ops.py` 等模块都导入 `app.sdk.logging`，在无宿主
环境（如开发机 `pytest --noconftest`）无法加载。这里只用标准库，所有外部
观测（CD2 探测、文件系统探测、Cron 解析）都通过参数注入，便于单测替身与
避免在导入期触发任何 I/O。

对外契约（与计划文档一致）：
- 等级常量 `LEVEL_OK / LEVEL_NOTICE / LEVEL_SEVERE / LEVEL_UNVERIFIED`
- `overall_level(counts)`：severe > 0 → severe；unverified > 0 → unverified；
  notice > 0 → notice；否则 ok。
- `preset_of(pair)` / `preset_changes(key)`：映射场景预设与两个开关值。
- `evaluate_params(config, pairs, cron_factory=None)`：返回参数/映射级检查项。
- `is_valid_cron(expr, cron_factory)`：5 段结构 + 注入解析器。
- `PARAM_HINTS`：字段 → 一句短说明（≤45 字）。
- 路径重叠纯字符串计算 `norm_path_segs` / `is_same_or_child` / `paths_overlap`。
"""

from __future__ import annotations

import os
import posixpath
import queue
import threading
import time
from typing import Any, Callable, Dict, Iterable, List, Optional

# ---------------------------------------------------------------------------
# 等级与汇总
# ---------------------------------------------------------------------------

LEVEL_OK = "ok"
LEVEL_NOTICE = "notice"
LEVEL_SEVERE = "severe"
LEVEL_UNVERIFIED = "unverified"

# 汇总优先级（严重 > 未核实 > 注意 > 正常）
_OVERALL_ORDER = (LEVEL_SEVERE, LEVEL_UNVERIFIED, LEVEL_NOTICE, LEVEL_OK)


def overall_level(counts: Optional[Dict[str, int]]) -> str:
    """按计数汇总总体状态：有严重即严重，其次未核实，再次注意，否则正常。"""
    counts = counts or {}
    for lvl in _OVERALL_ORDER:
        if int(counts.get(lvl) or 0) > 0:
            return lvl
    return LEVEL_OK


# ---------------------------------------------------------------------------
# 映射场景预设（与前端 presetOf / applyPreset 同一规则）
# ---------------------------------------------------------------------------

PRESET_KEEP = "keep"
PRESET_SIDECAR = "sidecar"
PRESET_STAGING = "staging"
PRESET_CUSTOM = "custom"

PRESET_LABELS = {
    PRESET_KEEP: "普通库（保留本地）",
    PRESET_SIDECAR: "普通库 + 刮削同步",
    PRESET_STAGING: "中转库（确认后清理本地）",
    PRESET_CUSTOM: "自定义",
}

# 预设 → (cleanup_source, copy_sidecars)
PRESET_VALUES = {
    PRESET_KEEP: (False, False),
    PRESET_SIDECAR: (False, True),
    PRESET_STAGING: (True, False),
}


def preset_of(pair: Optional[Dict[str, Any]]) -> str:
    """由映射的两个开关推导当前场景；`(True, True)` 不属于任何预设 → 自定义。"""
    p = pair or {}
    cleanup = bool(p.get("cleanup_source"))
    sidecar = bool(p.get("copy_sidecars"))
    if cleanup and sidecar:
        return PRESET_CUSTOM
    if cleanup:
        return PRESET_STAGING
    if sidecar:
        return PRESET_SIDECAR
    return PRESET_KEEP


def preset_changes(preset_key: str) -> Optional[Dict[str, bool]]:
    """返回某个预设要写入的两个开关；未知键（含 custom）返回 None（不改）。"""
    vals = PRESET_VALUES.get(preset_key)
    if vals is None:
        return None
    return {"cleanup_source": vals[0], "copy_sidecars": vals[1]}


# ---------------------------------------------------------------------------
# 字段一句话说明（≤45 字；前端/后端/测试共用同一份文案基线）
# ---------------------------------------------------------------------------

PARAM_HINTS: Dict[str, str] = {
    "enabled": "总开关：关闭后 Webhook 入库与源端扫描都不运行",
    "listen_transfer": "Webhook 推送入库总闸，源端扫描另有开关",
    "source_scan_enabled": "遍历本地源目录发现新入库，不依赖外部通知",
    "source_scan_cron": "多久扫一次源目录：建议 15~60 分钟一次",
    "notify": "同步结果、疑似异常与催办提醒的推送总开关",
    "delay_hours": "入库后等多久上传：建议 4~24 小时，0 表示不等待",
    "cron": "多久巡检并上传到期文件：建议每 1~2 小时一次",
    "media_extensions": "允许同步的扩展名白名单（逗号分隔）",
    "exclude_patterns": "命中即跳过的排除规则（每行一条，仅源端生效）",
    "sidecar_copy_extensions": "复制到 strm 目录的伴生文件扩展名（逗号分隔）",
    "rsync_timeout": "rsync 无输出超时秒数：建议 600",
    "task_timeout": "单次同步最长秒数：建议 3600",
    "rate_limit_enabled": "按时间窗口限制上传文件数，防止 115 风控",
    "upload_batch_size": "单批提交文件数上限：建议 50~200，超出下轮再传",
    "upload_max_per_window": "一个窗口最多传几个文件：建议 200~500",
    "upload_window_secs": "限流窗口秒数：建议 1800，不低于 300",
    "backoff_secs": "命中风控后暂停秒数：建议 3600",
    "rate_limit_keywords": "命中即暂停并退避的错误关键词（每行一条）",
    "force_cooldown_days": "全量校验最小间隔天数：建议 7 天，勿频繁跑",
    "auto_retry_enabled": "传不上去的文件是否自动重试",
    "auto_retry_limit": "自动重试次数上限：建议 1~5 次，达上限即告警",
    "strm_check_enabled": "用 .strm 指针文件作为上传成功的独立见证",
    "strm_generator": "由谁生成 .strm：P115StrmHelper 或外部工具",
    "strm_grace_minutes": "传完等多久判缺 strm：建议 5~120 分钟",
    "strm_suspect_remind_hours": "疑似异常催办间隔小时：0 为关闭催办",
    "strm_suspect_remind_start_hour": "催办时段开始小时：建议 9",
    "strm_suspect_remind_end_hour": "催办时段结束小时：建议 21",
    "cd2_query_enabled": "上传中不判疑似、不删旧重传（查询 CD2 队列）",
    "cd2_api_url": "CD2 API 地址：填 MoviePilot 容器能访问到的地址",
    "cd2_api_token": "CD2 API Token：用于队列核对与健康自检",
    # 映射级字段
    "name": "任务备注名称：用于日志与清单前缀，建议用短名",
    "src": "本地源目录：需在 MoviePilot 容器内可访问",
    "dest": "CD2 挂载 115 目录：对应的网盘目标目录",
    "strm_dir": "strm 目录：用于上传确认与刮削文件复制",
    "pan_dir": "网盘目录：仅「先尝试生成 strm」需要",
    "all_ext": "关闭=只传白名单扩展名；开启=该映射全部上传",
    "cleanup_source": "确认上传成功后删除源文件（释放本地空间）",
    "copy_sidecars": "把源目录的刮削文件复制到 strm 目录",
}


# ---------------------------------------------------------------------------
# Cron 校验（结构检查 + 注入解析器；不导入 apscheduler）
# ---------------------------------------------------------------------------

def is_valid_cron(expr: Any, cron_factory: Optional[Callable[[str], Any]] = None) -> bool:
    """校验 5 段 Cron 表达式。

    `cron_factory` 为注入的解析函数（生产传 `CronTrigger.from_crontab`）。
    未注入时只做 5 段结构检查（返回 True），由调用方决定是否使用解析器。
    """
    if not isinstance(expr, str):
        return False
    text = expr.strip()
    if not text or len(text.split()) != 5:
        return False
    if cron_factory is None:
        return True
    try:
        cron_factory(text)
        return True
    except Exception:
        return False


def cron_items(config: Dict[str, Any], cron_factory: Optional[Callable[[str], Any]] = None) -> List[Dict[str, Any]]:
    """校验两个 Cron 字段并生成检查项。"""
    items: List[Dict[str, Any]] = []
    cfg = config or {}
    if not is_valid_cron(cfg.get("cron"), cron_factory):
        items.append({
            "id": "cron_invalid",
            "group": "ingest",
            "level": LEVEL_SEVERE,
            "title": "定时检查 Cron 规则格式不合法",
            "detail": "该表达式无法被解析，定时巡检不会执行。请改为 5 段式 Cron（如 0 */2 * * *）。",
            "current_value": cfg.get("cron"),
            "suggested_value": "0 */2 * * *",
            "pair_index": None,
            "fix": None,
        })
    scan_on = bool(cfg.get("source_scan_enabled"))
    if not is_valid_cron(cfg.get("source_scan_cron"), cron_factory):
        items.append({
            "id": "source_scan_cron_invalid",
            "group": "ingest",
            "level": LEVEL_SEVERE if scan_on else LEVEL_NOTICE,
            "title": "源端扫描 Cron 规则格式不合法",
            "detail": "该表达式无法被解析；开启源端扫描时会导致新入库无法被发现。请改为 5 段式 Cron（如 */30 * * * *）。",
            "current_value": cfg.get("source_scan_cron"),
            "suggested_value": "*/30 * * * *",
            "pair_index": None,
            "fix": None,
        })
    return items


# ---------------------------------------------------------------------------
# 路径纯字符串重叠判断（不调用 os.path.realpath，避免 FUSE 阻塞）
# ---------------------------------------------------------------------------

def norm_path_segs(path: Any) -> str:
    """把路径规范化为 POSIX 风格字符串（去重复斜杠与尾斜杠）。"""
    if not isinstance(path, str):
        return ""
    text = path.strip().replace("\\", "/")
    if not text:
        return ""
    norm = posixpath.normpath(text)
    return "" if norm == "." else norm


def is_same_or_child(child: Any, parent: Any) -> bool:
    """child 与 parent 相同，或位于 parent 之下（按路径段判断，不按裸字符串前缀）。"""
    c = norm_path_segs(child)
    p = norm_path_segs(parent)
    if not c or not p:
        return False
    if c == p:
        return True
    if p == "/":
        return c.startswith("/")
    return c.startswith(p + "/")


def paths_overlap(a: Any, b: Any) -> bool:
    """两个路径是否重叠（相同或互为父子目录）。"""
    return is_same_or_child(a, b) or is_same_or_child(b, a)


# ---------------------------------------------------------------------------
# 参数与映射合理性规则
# ---------------------------------------------------------------------------

def _as_float(value: Any, default: Optional[float] = None) -> Optional[float]:
    try:
        if value is None or isinstance(value, bool):
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_int(value: Any, default: Optional[int] = None) -> Optional[int]:
    f = _as_float(value, None)
    if f is None:
        return default
    try:
        return int(f)
    except (TypeError, ValueError):
        return default


def _pair_label(pair: Dict[str, Any], idx: int) -> str:
    name = str((pair or {}).get("name") or "").strip()
    return name or f"映射 #{idx + 1}"


def _param_item(
    item_id: str,
    group: str,
    level: str,
    title: str,
    detail: str,
    current: Any,
    suggested: Any,
    pair_index: Optional[int] = None,
    fix_key: Optional[str] = None,
    fix_value: Any = None,
) -> Dict[str, Any]:
    fix = None
    if fix_key is not None:
        fix = {"scope": "global", "key": fix_key, "value": fix_value}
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


def evaluate_params(
    config: Dict[str, Any],
    pairs: Optional[Iterable[Dict[str, Any]]] = None,
    cron_factory: Optional[Callable[[str], Any]] = None,
) -> List[Dict[str, Any]]:
    """执行 R16 全部参数与映射合理性规则，返回检查项列表。

    每项结构：{id, group, level, title, detail, current_value,
    suggested_value, pair_index, fix}。`group` 为对应详细设置分组键
    （全局参数项用于「去修改」自动展开分组），`pair_index` 为映射下标。
    """
    cfg = config or {}
    plist = list(pairs if pairs is not None else (cfg.get("sync_pairs") or []))
    items: List[Dict[str, Any]] = []

    enabled = bool(cfg.get("enabled"))
    scan_on = bool(cfg.get("source_scan_enabled"))
    cleanup_any_strm = False

    # ---- 映射级规则 ----
    for idx, pair in enumerate(plist):
        if not isinstance(pair, dict):
            continue
        label = _pair_label(pair, idx)
        cleanup = bool(pair.get("cleanup_source"))
        sidecar = bool(pair.get("copy_sidecars"))
        strm_dir = norm_path_segs(pair.get("strm_dir"))
        if strm_dir:
            cleanup_any_strm = True

        if cleanup and not strm_dir:
            items.append(_param_item(
                f"pair:{idx}:cleanup_missing_strm_dir",
                "strm",
                LEVEL_SEVERE,
                f"映射「{label}」开启了确认后删除源文件，但没有填 strm 目录",
                "清理需要该目录下对应视频的 .strm 作为上传成功凭据；缺 strm 目录时清理闸门不会放行任何文件。",
                "未填 strm 目录", "在「更多映射设置」中填写 strm 目录",
                pair_index=idx,
            ))

        if cleanup and sidecar:
            items.append(_param_item(
                f"pair:{idx}:cleanup_and_sidecar",
                "strm",
                LEVEL_NOTICE,
                f"映射「{label}」同时开启了删除源文件与复制刮削伴生文件",
                "清理可能在下一轮伴生复制前删除源目录的 nfo/图片/字幕；建议只保留其中一项，或确认你能接受该时序。",
                "两项同时开启", "关闭其中一项",
                pair_index=idx,
            ))

        if enabled and sidecar and not strm_dir:
            items.append(_param_item(
                f"pair:{idx}:sidecar_missing_strm_dir",
                "strm",
                LEVEL_NOTICE,
                f"映射「{label}」开启了复制刮削伴生文件，但没有填 strm 目录",
                "没有目标目录时复制不会生效。",
                "未填 strm 目录", "在「更多映射设置」中填写 strm 目录",
                pair_index=idx,
            ))

        if enabled and sidecar and not scan_on:
            items.append(_param_item(
                f"pair:{idx}:sidecar_scan_disabled",
                "strm",
                LEVEL_NOTICE,
                f"映射「{label}」开启了复制刮削伴生文件，但源端扫描已关闭",
                "伴生复制跟随源端扫描执行；源端扫描关闭时复制不会运行（不会自动替你打开源端扫描）。",
                "源端扫描关闭", "开启源端扫描或关闭复制刮削伴生文件",
                pair_index=idx,
            ))

        # strm_dir 路径冲突：与任一映射（含本映射）的 src / dest 重叠 → 严重
        if strm_dir:
            hit_fields: List[str] = []
            for j, other in enumerate(plist):
                if not isinstance(other, dict):
                    continue
                for fld in ("src", "dest"):
                    target = other.get(fld)
                    if paths_overlap(strm_dir, target):
                        hit_fields.append(f"{_pair_label(other, j)} 的 {fld}")
            if hit_fields:
                items.append(_param_item(
                    f"pair:{idx}:strm_dir_overlap",
                    "strm",
                    LEVEL_SEVERE,
                    f"映射「{label}」的 strm 目录与其它目录重叠",
                    "strm 目录不能与任何映射的本地源目录或 CD2 挂载目标目录重叠，否则复制/清理可能相互波及：" + "、".join(hit_fields[:4]),
                    strm_dir, "改为独立的 strm 目录",
                    pair_index=idx,
                ))
            # 与其它映射的 strm_dir 重叠且双方都开启 copy_sidecars → 严重
            for j, other in enumerate(plist):
                if j == idx or not isinstance(other, dict):
                    continue
                if not bool(other.get("copy_sidecars")):
                    continue
                if not sidecar:
                    continue
                other_strm = other.get("strm_dir")
                if other_strm and paths_overlap(strm_dir, other_strm):
                    items.append(_param_item(
                        f"pair:{idx}:strm_dir_shared_copy",
                        "strm",
                        LEVEL_SEVERE,
                        f"映射「{label}」与「{_pair_label(other, j)}」共用 strm 目录且都开启了伴生复制",
                        "两个都开启复制时共用同一个 strm 目录会互相覆盖同名文件；共用目录只允许其中一个开启复制。",
                        strm_dir, "分开 strm 目录或关闭其中一个映射的复制",
                        pair_index=idx,
                    ))
                    break

    # ---- 全局开关一致性规则 ----
    if bool(cfg.get("strm_check_enabled")) and not cleanup_any_strm:
        items.append(_param_item(
            "global:strm_check_no_dir",
            "strm",
            LEVEL_NOTICE,
            "开启了 strm 交叉验证，但没有任何映射填写 strm 目录",
            "没有 strm 目录时观察与疑似判定不会覆盖任何文件；填写映射的 strm 目录或关闭交叉验证。",
            "无映射填 strm 目录", "为需要的映射填写 strm 目录",
        ))

    # ---- 数值参数区间规则 ----
    # delay_hours: 4~24（0 也提示）
    delay = _as_float(cfg.get("delay_hours"), None)
    if delay is not None and not (4 <= delay <= 24):
        items.append(_param_item(
            "global:delay_hours_range",
            "ingest",
            LEVEL_NOTICE,
            "入库冷却延迟时长不在建议范围",
            "建议 4~24 小时，留足字幕下载与刮削时间；0 表示不等待。",
            cfg.get("delay_hours"), 4,
            fix_key="delay_hours", fix_value=4,
        ))

    # strm_grace_minutes: 5~120
    grace = _as_int(cfg.get("strm_grace_minutes"), None)
    if grace is not None and not (5 <= grace <= 120):
        items.append(_param_item(
            "global:strm_grace_range",
            "strm",
            LEVEL_NOTICE,
            "观察宽限期不在建议范围",
            "建议 5~120 分钟；大文件多时适当调大（如 30~60），过短会误报。",
            cfg.get("strm_grace_minutes"), 30,
            fix_key="strm_grace_minutes", fix_value=30,
        ))

    # auto_retry_limit: 仅开启自动重试时 1~5
    if bool(cfg.get("auto_retry_enabled")):
        retry_limit = _as_int(cfg.get("auto_retry_limit"), None)
        if retry_limit is not None and not (1 <= retry_limit <= 5):
            items.append(_param_item(
                "global:auto_retry_limit_range",
                "retry",
                LEVEL_NOTICE,
                "自动重试次数上限不在建议范围",
                "建议 1~5 次；达到上限即停止并告警。",
                cfg.get("auto_retry_limit"), 3,
                fix_key="auto_retry_limit", fix_value=3,
            ))

    # 限流相关规则
    rate_on = bool(cfg.get("rate_limit_enabled"))
    batch = _as_int(cfg.get("upload_batch_size"), None)
    window_cap = _as_int(cfg.get("upload_max_per_window"), None)
    if rate_on and batch is not None and window_cap is not None and window_cap > 0 and batch > window_cap:
        suggested = max(1, min(200, window_cap))
        items.append(_param_item(
            "global:upload_batch_gt_window",
            "rate",
            LEVEL_NOTICE,
            "单批文件数上限大于单窗口上限",
            "一批提交量超过窗口配额没有意义，建议把单批上限降到窗口上限以内。",
            cfg.get("upload_batch_size"), suggested,
            fix_key="upload_batch_size", fix_value=suggested,
        ))
    elif rate_on and batch is not None and not (1 <= batch <= 200):
        items.append(_param_item(
            "global:upload_batch_range",
            "rate",
            LEVEL_NOTICE,
            "单批文件数上限不在建议范围",
            "建议 1~200；小文件扎堆时大批量最容易触发风控。",
            cfg.get("upload_batch_size"), "1~200 之间",
        ))
    if rate_on and window_cap is not None and not (100 <= window_cap <= 1000):
        items.append(_param_item(
            "global:upload_window_cap_range",
            "rate",
            LEVEL_NOTICE,
            "单窗口上传文件数上限不在建议范围",
            "建议 100~1000；这是防风控的主要闸门。",
            cfg.get("upload_max_per_window"), "100~1000 之间",
        ))
    if rate_on:
        win_secs = _as_int(cfg.get("upload_window_secs"), None)
        if win_secs is not None and not (300 <= win_secs <= 7200):
            items.append(_param_item(
                "global:upload_window_secs_range",
                "rate",
                LEVEL_NOTICE,
                "限流窗口时长不在建议范围",
                "建议 300~7200 秒（默认 1800）；窗口越短峰值越高。",
                cfg.get("upload_window_secs"), "300~7200 之间",
            ))
        backoff = _as_int(cfg.get("backoff_secs"), None)
        if backoff is not None and not (1800 <= backoff <= 14400):
            items.append(_param_item(
                "global:backoff_secs_range",
                "rate",
                LEVEL_NOTICE,
                "风控退避时长不在建议范围",
                "建议 1800~14400 秒（默认 3600），给 115 侧缓冲时间。",
                cfg.get("backoff_secs"), "1800~14400 之间",
            ))

    force_days = _as_int(cfg.get("force_cooldown_days"), None)
    if force_days is not None and not (1 <= force_days <= 30):
        items.append(_param_item(
            "global:force_cooldown_range",
            "rate",
            LEVEL_NOTICE,
            "全量校验冷却天数不在建议范围",
            "建议 1~30 天（默认 7）；全量校验会遍历全部目录、请求量大。",
            cfg.get("force_cooldown_days"), "1~30 之间",
        ))

    rsync_to = _as_int(cfg.get("rsync_timeout"), None)
    if rsync_to is not None and not (120 <= rsync_to <= 3600):
        items.append(_param_item(
            "global:rsync_timeout_range",
            "retry",
            LEVEL_NOTICE,
            "rsync I/O 超时不在建议范围",
            "建议 120~3600 秒（默认 600），过短易误杀慢盘、过长会久等死锁。",
            cfg.get("rsync_timeout"), "120~3600 之间",
        ))

    task_to = _as_int(cfg.get("task_timeout"), None)
    if task_to is not None and not (1800 <= task_to <= 14400):
        items.append(_param_item(
            "global:task_timeout_range",
            "retry",
            LEVEL_NOTICE,
            "单次任务最大超时不在建议范围",
            "建议 1800~14400 秒（默认 3600），避免进程僵死。",
            cfg.get("task_timeout"), "1800~14400 之间",
        ))

    # ---- Cron 规则 ----
    items.extend(cron_items(cfg, cron_factory))

    return items


# ---------------------------------------------------------------------------
# 运行时辅助（仍是纯标准库，便于 --noconftest 测试）
# ---------------------------------------------------------------------------

def resolve_cd2_credentials(config_cfg: Optional[Dict[str, Any]],
                            stored_url: str,
                            stored_token: str) -> Dict[str, Any]:
    """按 Token 三态与地址绑定规则解析 CD2 探测凭据。

    - `cd2_api_token` 键存在 → 用其值（空串/空白即用户明确无 Token）
    - 键缺失 → 仅当解析后的地址与已存地址一致才沿用已存 Token；地址换了而
      没填新 Token 时返回空 Token 并给出说明，绝不把已存 Token 发往新地址
    - 地址必须以 http:// 或 https:// 开头

    返回 `{url, token, note, valid_scheme}`。
    """
    cfg = config_cfg if isinstance(config_cfg, dict) else {}
    raw_url = cfg.get("cd2_api_url")
    url = str(raw_url).strip() if raw_url is not None and str(raw_url).strip() else str(stored_url or "").strip()
    note = ""
    if "cd2_api_token" in cfg:
        token = str(cfg.get("cd2_api_token") or "").strip()
    else:
        norm_url = url.rstrip("/")
        norm_stored = str(stored_url or "").strip().rstrip("/")
        if norm_url and norm_url == norm_stored:
            token = str(stored_token or "").strip()
        elif norm_url:
            token = ""
            note = "已更换 CD2 地址，请为新地址显式填写 Token（不会把已存 Token 发往新地址）"
        else:
            token = ""
    valid_scheme = url.lower().startswith("http://") or url.lower().startswith("https://")
    return {"url": url, "token": token, "note": note, "valid_scheme": valid_scheme}


class HealthFsPool:
    """固定 N 个 daemon 工作线程的文件探测池（懒启动、永久复用）。

    为什么不每次自检新建 `ThreadPoolExecutor`：FUSE 挂载卡死时线程会一直阻塞
    在内核 D 状态，每次新建都会泄漏新的非 daemon 线程并拖住进程退出。固定
    daemon 槽位把最坏泄漏封顶在 N 个，且不随调用次数增长。
    """

    def __init__(self, workers: int = 2):
        self._workers = max(1, int(workers))
        self._q: "queue.Queue" = queue.Queue()
        self._started = False
        self._start_lock = threading.Lock()

    def _ensure_started(self) -> None:
        with self._start_lock:
            if self._started:
                return
            for i in range(self._workers):
                t = threading.Thread(
                    target=self._loop, name=f"rsync115sync-health-{i}", daemon=True)
                t.start()
            self._started = True

    def _loop(self) -> None:
        while True:
            item = self._q.get()
            if item is None:
                return
            path, holder = item
            try:
                if not os.path.exists(path):
                    holder["result"] = "missing"
                elif not os.path.isdir(path):
                    holder["result"] = "unreadable"
                elif os.access(path, os.R_OK):
                    holder["result"] = "ok"
                else:
                    holder["result"] = "unreadable"
            except Exception:
                holder["result"] = "unreadable"
            finally:
                holder["done"].set()

    def probe(self, paths: Iterable[Any], budget_secs: float = 10.0) -> Dict[str, str]:
        """并发探测一组路径，总预算 `budget_secs`；超时项返回 `'timeout'`。"""
        self._ensure_started()
        uniq: List[str] = []
        for p in paths:
            if isinstance(p, str) and p.strip() and p not in uniq:
                uniq.append(p)
        holders: Dict[str, Dict[str, Any]] = {}
        for p in uniq:
            holder = {"done": threading.Event(), "result": None}
            holders[p] = holder
            self._q.put((p, holder))
        deadline = time.monotonic() + max(0.01, float(budget_secs))
        out: Dict[str, str] = {}
        for p, holder in holders.items():
            remaining = deadline - time.monotonic()
            if remaining > 0:
                holder["done"].wait(remaining)
            out[p] = holder["result"] if holder["done"].is_set() and holder["result"] else "timeout"
        return out


__all__ = [
    "LEVEL_OK",
    "LEVEL_NOTICE",
    "LEVEL_SEVERE",
    "LEVEL_UNVERIFIED",
    "PRESET_KEEP",
    "PRESET_SIDECAR",
    "PRESET_STAGING",
    "PRESET_CUSTOM",
    "PRESET_LABELS",
    "PRESET_VALUES",
    "PARAM_HINTS",
    "overall_level",
    "preset_of",
    "preset_changes",
    "is_valid_cron",
    "cron_items",
    "evaluate_params",
    "norm_path_segs",
    "is_same_or_child",
    "paths_overlap",
    "resolve_cd2_credentials",
    "HealthFsPool",
]
