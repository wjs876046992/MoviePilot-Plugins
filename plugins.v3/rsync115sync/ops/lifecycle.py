"""生命周期与宿主契约（LifecycleMixin）：实例初始化、服务注册、配置保存与命令入口。

从主类搬出；实例状态仍挂在组合实例的 self 上（字段初始化即本类的 __init__）。
本模块经组合根导入（主类定义之前），依赖的模块级辅助/常量此时已就位。
"""
from __future__ import annotations

import subprocess
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from apscheduler.triggers.cron import CronTrigger
from app.sdk.events import Event, eventmanager
from app.schemas.types import EventType
from app.sdk.logging import logger

from .. import _normalize_strm_generator
from ..core import store as _store_mod
from ..core.constants import (
    AUTO_RETRY_ENABLED_DEFAULT as _AUTO_RETRY_ENABLED_DEFAULT,
    AUTO_RETRY_LIMIT_DEFAULT as _AUTO_RETRY_LIMIT_DEFAULT,
    CD2_API_URL_DEFAULT as _CD2_API_URL_DEFAULT,
    CD2_QUERY_ENABLED_DEFAULT as _CD2_QUERY_ENABLED_DEFAULT,
    HELPER_HEALTH_STARTUP_DELAY as _HELPER_HEALTH_STARTUP_DELAY,
    STRM_GENERATOR_DEFAULT as _STRM_GENERATOR_DEFAULT,
)
from ..core.store import Store as _Store

# 宿主调度门面：缺失时降级为 None（与组合根同一容错约定）
try:
    from app.sdk.scheduler import update_plugin_job as _update_plugin_job
except Exception:  # pragma: no cover - 兼容旧宿主
    _update_plugin_job = None

try:
    from app.sdk.scheduler import add_plugin_once_job as _add_plugin_once_job
except Exception:  # pragma: no cover - 兼容旧宿主
    _add_plugin_once_job = None


# 注意：宿主事件入口（handle_command / on_message_action / on_webhook_message）必须
# 定义在 Rsync115Sync 类体内（宿主按 owner_class.__name__ 解析），不在本 Mixin。
class LifecycleMixin:
    """生命周期/宿主契约/命令入口；实例状态由 __init__ 定义。"""

    def __init__(self):
        super().__init__()
        self._enabled: bool = False
        self._listen_transfer: bool = True
        # 源端游标扫描（入库发现的**主通道**，取代已删除的整理事件订阅）
        self._source_scan_enabled: bool = self._SOURCE_SCAN_ENABLED_DEFAULT
        self._source_scan_cron: str = self._SOURCE_SCAN_CRON_DEFAULT
        self._notify: bool = True
        # ---- Webhook 入库（第二来源，见 webhook.py 头注释）----
        # 注：这里曾有 `_webhook_channels`（来源渠道过滤，默认 emby），已于
        # 2026-09-24 移除。本插件的 webhook 入口**只认显式发给自己的报文**
        # （`source=rsync115sync` / `X-Webhook-Target` 头），处理侧同样只接受
        # 自己认领的结果 —— 别的媒体服务器推来的事件由**平台自己的解析器**
        # 处理，我们既不监听也不处理，因此不再需要一份渠道白名单。
        # 详见 DEVELOPMENT §4.0a ③-b。
        # webhook 运行态：累计收入计数 + 最近一次报文的字段结构摘要。
        # 必须持久化（save_data）而不是只放内存：用户排查时习惯「推一条 → 重载插件
        # → 去看板确认」，只在内存里的话重载即清零，永远看不到刚推的那一条。
        # 计数只增不清，用作「这条路是否真的在工作」的证据。
        # 初始化走 _wh_stat()，保证「模板只有一处真相」，不在类体里再放一份可变默认值。
        self._webhook_stat: Dict[str, Any] = self._wh_stat()

        # 入库闸门挡下的扩展名累计分布（扩展名 → 次数），供看板回答
        # 「哪一类文件正在被静默丢弃」。**累计不清零**，与 webhook_stat 同理：
        # 它是一条「这条路是不是在丢东西」的证据，清掉就等于让问题再次隐形。
        # 说明：这里曾是整个插件里最危险的一处盲区 —— 闸门丢弃只记 debug，
        # 看板四个计数里没有它，于是「音频 100% 被丢」潜伏了多个版本。

        # 4h：源端扫描没有"文件写完了"信号，冷却期因此多了一层职责 —— 等文件写完
        # （正在写入的文件 mtime 恰恰最新）。2h 对慢写的大文件不够，见 USAGE。
        # 文件台账（SQLite）。
        #
        # ⚠️ 属性名**不要**用 `self._store`：那是宿主插件基类内部极可能占用的
        # 名字（本仓的测试桩就用它存 `save_data` 的数据），撞名会让 `save_data`
        # 直接 `TypeError: 'NoneType' object does not support item assignment` ——
        # 而报错点在**宿主基类**里，从堆栈看不出和台账有关。
        # 实测踩到过：改完台账后 `test_instantiation_smoke` 挂在
        # `_add_ignore_rule → save_data` 上，查了几步才发现是取名撞了。
        # 用 `_ledger` 这种本插件专属的名字，从根上避免。
        #
        # **惰性打开**：`__new__` 构造的实例（单测/部分宿主
        # 路径）没有 `get_data_path`，此时不能抛异常 —— 台账缺失时相关功能降级
        # 为空操作，而不是让整个插件加载失败。
        # Lazy: instances built via `__new__` have no data path; a missing ledger
        # must degrade to no-ops, never break plugin loading.
        self._ledger: Optional[_Store] = None

        self._delay_hours: float = 4.0
        self._cron: str = "0 */2 * * *"

        # 多目录映射对列表:
        # [{"name": "电视剧", "src": "/path/TV", "dest": "/mnt/115/TV", "all_ext": False,
        #   "strm_dir": "/path/strm/TV" 或 "", "pan_dir": "/HomeTheater/TV" 或 ""}]
        # Directory mapping pairs. Each entry maps one local source root to one
        # CD2-mounted 115 destination root; `all_ext` disables extension filtering.
        # `strm_dir`（可选，与 src 不同根、由用户配置）启用 strm 交叉验证：
        # 同步成功后观察对应 strm 是否在宽限期内生成，未生成即疑似上传异常。
        # Optional per-pair strm root (different root, user-configured). When set,
        # a successful sync arms a watch: if the matching .strm never appears within
        # the grace window, the file is flagged as a suspected upload failure.
        #
        # `pan_dir`（可选）是该映射在 **115 网盘**里的目录，供「先尝试生成 strm」
        # 把参数传给 strm 助手使用。必须由用户显式填写：
        #   - 助手只接受它 full_sync_strm_paths 里存在的网盘路径；
        #   - 本地 strm 目录与网盘目录**不必同构**，无法从前者推导出后者；
        #   - 反查助手配置属跨插件耦合，对方改字段即静默失效。
        # `pan_dir` is the mapping's directory **on the 115 cloud**, used when asking
        # the strm helper to regenerate pointers. It must be explicit: the helper only
        # accepts its own full-sync paths, and the local and cloud trees need not
        # correspond, so no derivation from local paths can be sound.
        self._sync_pairs: List[Dict[str, Any]] = []

        # ---- strm 交叉验证（利用 strm 插件生成的本地 .strm 作为独立见证）----
        # ---- Strm cross-validation ----
        #
        # 为什么需要它：CD2 改名失败后，挂载视图显示"文件存在且正常"，插件的
        # 对账与 --size-only 都会被蒙蔽（见 DEVELOPMENT.md 3.11）。而 strm 插件
        # 生成 .strm 的依据与 CD2 视图无关 —— 它是第三方视角的独立见证人，
        # 且读取它只是本地文件系统操作，零 115 API。
        #
        # 三态生命周期（_strm_watch：待观察 → _strm_suspects：疑似异常）：
        #   待观察：同步成功后登记，宽限期内不报警（strm 生成不实时，
        #           可能还在上传/刮削中）；
        #   疑似异常：宽限期到期仍未生成 → 入清单、看板展示、可推送通知，
        #           用户提供处理按钮（删旧重传），**不做无确认的自动重传**
        #           —— strm 插件自身漏生成（媒体不识别/开关关闭）也会表现
        #           为"该有而没有"，与真异常不可区分，误报源无法排除；
        #   解除：重传成功或 strm 已生成 → 移出清单。
        self._strm_watch: Dict[str, float] = {}        # key → 同步成功时间戳
        # key → {"ts": 首次疑似时间戳, "origin": "watch"|"scan"}
        #
        # 为什么值从「时间戳」变成「字典」：疑似有两个来源，可信度不同，
        # 必须分开记录，否则用户看到一批疑似却不知道「为什么突然多出来这些」——
        #   watch：同步成功过、宽限期到期仍无 strm（**可信度高**，该文件确实传过）
        #   scan ：主动扫描发现源端有、strm 端没有（**可能是从未上传过**，属正常存量）
        # 旧格式（纯 float）在 _load 时自动迁移，见 init_plugin。
        # Value shape changed from float to dict to record the suspect's origin.
        self._strm_suspects: Dict[str, Dict[str, Any]] = {}

        # ---- 对账失败清单（v0.7.0 收敛为台账 failed 状态）----
        # key → {"ts": 判失败时刻, "reason": "missing"|"corrupt"}
        # 此前对账失败散在两处并行清单（`_last_status["missing_files"/
        # "corrupt_files"]` 内存 + `save_data` 落盘各一份），且 ready 与
        # backfill 的失败语义相反：ready 失败项留在冷却队列里**无限重试**，
        # backfill 失败项进清单后**只能等人工**。现在统一为：失败进这份清单
        # （台账 status=failed），retry 模式的候选就是它 —— 两条路径共一个预算。
        # One failure list in the ledger; retry candidates come from it.
        self._failed_files: Dict[str, Dict[str, Any]] = {}
        # 上传失败自动重试预算（v0.8.1）：默认关闭，见 constants 说明。
        self._auto_retry_enabled: bool = _AUTO_RETRY_ENABLED_DEFAULT
        self._auto_retry_limit: int = _AUTO_RETRY_LIMIT_DEFAULT
        # 失败清单的重试**不能**独占每一轮 cron：只要队列非空就 return 的话，
        # 一个永远修不好的条目（例如源文件已被删除）会让补传队列永久排队。
        # 若一轮 retry 既没恢复任何条目、也没有实际传输，就把重试推迟到
        # 这个时刻之后，把中间几轮让给补传。
        self._failed_retry_stalled_until: float = 0.0

        self._strm_grace_minutes: int = 5              # 宽限期（分钟），可配置
        self._strm_check_enabled: bool = True          # 总开关（有 strm_dir 的映射才实际生效）
        self._strm_generator: str = "p115"             # .strm 生成方式：p115 / external
        self._strm_last_check: float = 0.0             # 上次巡检时间（节流）
        self._cleanup_last_run: float = 0.0
        self._strm_notified: bool = False              # 疑似清单是否已推送过通知
        self._strm_last_notified_ts: float = 0.0       # 上次推送疑似异常通知/提醒的时间戳
        self._strm_suspect_remind_hours: int = self.DEFAULT_STRM_SUSPECT_REMIND_HOURS
        self._strm_suspect_remind_start_hour: int = self.DEFAULT_STRM_SUSPECT_REMIND_START_HOUR
        self._strm_suspect_remind_end_hour: int = self.DEFAULT_STRM_SUSPECT_REMIND_END_HOUR
        # 已请 strm 助手补生成过的 key → 时间戳。
        # 记录它的目的是**防止无限重试**：用户可能反复点「尝试生成」，而助手每次
        # 都会真的去遍历云端目录（有成本）。已请求过的条目在看板标出，让用户先看
        # 结果再决定是否再试，而不是无痕地重复发起。
        # Keys already handed to the helper, so repeated clicks do not silently
        # re-trigger cloud traversals.
        self._strm_gen_requested: Dict[str, float] = {}

        # ---- CD2 上传队列查询（v0.5.6）----
        # 判疑似 / 执行删旧重传前，先问 CD2「这个文件此刻是不是还在上传」。
        # 解决的是「大文件传不完 → 判疑似 → 删旧重传 → 从零重传」这个
        # 自我维持的破坏环路，详见 cd2_ops.py 头注释。
        #
        # ⚠️ 默认关闭：它需要一个 CD2 API Token，且拿不到 token 时会静默失效。
        # 一个"看起来在工作"的保护比没有保护更糟，所以必须由用户显式开启。
        # Off by default — a safeguard that silently does nothing is worse than none.
        self._cd2_query_enabled: bool = _CD2_QUERY_ENABLED_DEFAULT
        self._cd2_api_url: str = _CD2_API_URL_DEFAULT
        self._cd2_api_token: str = ""
        # 运行态：查询缓存与失败静默期。**不持久化** —— 它们描述的是"此刻
        # 这台机器能不能连上 CD2"，重启后必须重新探测，不能沿用旧结论。
        # Runtime-only: connectivity must be re-probed after a reload.
        self._cd2_cache: Dict[str, Any] = {}
        self._cd2_mount_cache: Dict[str, Any] = {}
        self._cd2_backoff_until: float = 0.0
        self._cd2_last_error: str = ""

        # strm 助手健康检查的运行态（见 strm_ops._helper_health_check）。
        # ⚠️ 这两项**刻意不持久化、也不跨重载恢复**：
        #   · `_helper_health_state` 为 None 表示「本进程还没探过」，重载后首次探测
        #     会重新建立基线 —— 若从磁盘恢复旧状态，插件重载（升级、保存配置）时
        #     就会因为「基线说健康、现在不健康」而重复推一条同样的掉线通知。
        #   · `_helper_health_notified` 是通知闩锁，同理只应该在**同一进程内**
        #     挡住重复推送；跨进程保留等于让一次掉线永久静音。
        # Health probe runtime state. Deliberately NOT persisted: restoring it across a
        # reload would re-fire the same "helper down" notification on every reload.
        self._helper_health_state: Optional[Dict[str, Any]] = None
        self._helper_health_last: float = 0.0
        self._helper_health_notified: bool = False

        # 严格继承 sync_115.sh 的参数设置 (绝不用 --inplace, --temp-dir, --partial)
        # Parameters strictly inherited from sync_115.sh.
        # --inplace / --temp-dir / --partial are deliberately NEVER used, because
        # 115's instant-upload (秒传) requires a complete file to hash.
        self._media_extensions: str = self.DEFAULT_MEDIA_EXTENSIONS
        self._exclude_patterns: str = self.DEFAULT_EXCLUDE_PATTERNS
        self._sidecar_copy_extensions: str = self.DEFAULT_SIDECAR_COPY_EXTENSIONS
        self._sidecar_copy_cursor: Dict[str, Dict[str, Any]] = {}
        self._sidecar_skip_warned: Dict[str, str] = {}
        self._sidecar_exts_warned_for: Optional[str] = None
        self._rsync_timeout: int = self.DEFAULT_RSYNC_TIMEOUT
        self._task_timeout: int = self.DEFAULT_TASK_TIMEOUT

        # ---- 上传限流与风控退避（防小文件高频上传触发 115 风控）----
        # Upload throttling and anti-abuse back-off, protecting against 115's
        # rate limiting triggered by bursts of small files.
        # 全局生效：ready / retry / force / 补传 共用同一套窗口计数。
        # Applies globally: ready / retry / force / back-fill all share one
        # window counter and one back-off state.
        # 单位时间是硬闸门，与“单次取多少文件”的分批参数正交，两者都需要。
        # The time-based quota is a hard gate and is orthogonal to the per-run
        # batch size — both are required, they solve different problems.
        self._rate_limit_enabled: bool = True
        self._upload_batch_size: int = 200          # 单批上限 / max files per rsync run
        self._upload_max_per_window: int = 500      # 单窗口配额 / max files per window
        self._upload_window_secs: int = 1800        # 窗口长度(秒) / window length in seconds
        self._backoff_secs: int = 3600              # 退避时长(秒) / back-off duration
        # 命中任一关键词即判定为风控 / any keyword hit is treated as rate limiting
        self._rate_limit_keywords: str = (
            "too many requests\nrate limit\n429\ntoo frequent\n频繁\n操作过快\n请稍后"
        )

        # 限流运行时状态（持久化：窗口计数与退避必须跨重载、跨重启保留）
        # Persisted throttling state. The window counter and back-off deadline
        # must survive reloads and host restarts, otherwise a restart would
        # silently reset the quota and let the next batch bypass the limiter.
        self._upload_window_start: float = 0.0
        self._upload_window_count: int = 0
        self._upload_blocked_until: float = 0.0
        # 历史风控退避次数（v0.8.5，TODO 9）：看板用它回答「阈值合不合理」。
        # 触发时 +1 并随限流状态持久化；重载从 save_data 恢复。
        self._backoff_count: int = 0
        # 当前批次实际提交给 rsync 的文件数，用于成功后扣减配额
        # Files actually handed to rsync in the current batch, used to charge
        # the quota before the transfer starts.
        self._current_batch_size: int = 0

        # 全量校验（force）冷却：该模式会遍历 115 挂载点全目录，
        # 请求量按媒体库文件数计，必须限频而非随意手动触发。
        # Cool-down for the full-verification (force) mode. It walks the entire
        # 115 mount, costing one request per file in the library, so it must be
        # rate-limited rather than freely triggered by hand.
        self._force_cooldown_days: int = 7
        self._last_force_ts: float = 0.0

        # 锁与运行时状态
        self._lock = threading.Lock()
        self._is_running: bool = False
        self._retry_handoff_active: bool = False
        self._current_process: Optional[subprocess.Popen] = None
        # ---- 传输进度（看板显示用；见 progress.py 的模块说明）----
        #
        # 它是一次同步任务的**瞬时观测**，不是可恢复的状态：进程死了进度就没了
        # （本插件刻意不用 --partial/--inplace —— 115 的秒传要求完整文件参与
        # 哈希，断点续传会让已传部分作废）。因此它**不进台账、不落盘**，
        # 只在内存里给看板读。
        # Transient by design: it is an observation of a running process, not
        # resumable state. Never persisted.
        self._progress: Dict[str, Any] = {}
        # 读取线程写、/status 读，必须加锁。锁本身也必须在实例上 ——
        # 模块级锁会让宿主的两个虚拟分身互相阻塞（见 test_split_contract）。
        self._progress_lock = threading.Lock()
        # 补传扫描互斥锁：防止用户连点按钮触发多次并发的全库目录遍历
        # 与上面的 _lock 分开：扫描是只读的，不应阻塞（也不应被）同步任务占用，
        # 但必须与其他扫描互斥
        self._backfill_scan_lock = threading.Lock()

        # 冷却队列: { "任务名:相对路径": 入库时间戳 float }
        self._pending_queue: Dict[str, float] = {}

        # 待确认的交互重试列表（关键字查找结果）：[{"key": "...", "path": "..."}]

        # 冷却队列等待期错过的入库事件：{"任务名:相对路径": 首次错过时间戳}
        #
        # 为什么需要它：事件走 durable outbox（at-least-once），投递时若插件不可用
        # 会进入有限重试，**超过重试上限即永久丢失**。事件一旦错过就不会重放，
        # 只能在每轮同步开头扫一次源端目录、拿文件 mtime 与本队列比对来补齐。
        #
        # （早期注释称「宿主只在整理批次收尾时广播」，该说法已撤回，见 3.8.1：
        #  事件是**按文件即时发布**的，与按批次合并的用户通知是两条独立路径。）
        #
        # ⚠️ 这里曾有 `_missed_queue` + `_missed_last_scan`（「错过入库待补扫清单」），
        # 已于 2026-09-25 删除，它被 `_source_cursor` 取代。删除理由是**语义重复
        # 且危险**：那个队列的注释写着「不参与冷却计时」——它的原意是"这些文件
        # 已经比原计划多等了很久，再等一轮毫无意义"，但实现成了**无条件跳过冷却**，
        # 于是源端扫描刚发现一个 10 秒前刚落地的文件，也会被判为"错过的"并立即上传。
        # 现在两个场景由冷却基准 `min(发现时刻, mtime)` 自动区分，不需要第二个队列。
        # The missed-event queue was removed: "skip cool-down unconditionally" made a
        # freshly-dropped file upload immediately. `_source_cursor` replaces it.

        # 源端扫描游标：映射名 → 「上次成功扫描的时刻」。
        # 与 sync_115.sh 的 data/last_sync_<job> 同构，是「不漏」的判据所在。
        # 落盘文件而非 save_data 语义上的小状态：条目数 = 映射数（通常个位数）。
        self._source_cursor: Dict[str, float] = {}
        # 上次源端扫描的时刻，供看板与指令回显（0 表示尚未扫描过）
        self._source_scan_last: float = 0.0

        # 存量补传队列（独立于 pending_queue，不参与冷却计时）
        # 条目格式与其它清单一致："任务名:相对路径"
        self._backfill_queue: List[str] = []
        # 补传进度快照，用于看板/指令回显
        self._backfill_total: int = 0

        # 忽略规则清单（结构化方案 B）
        # [ { "rule": str, "match": "exact"|"contains", "created_at": str, "created_by": str, "source": "chat"|"web" } ]
        self._ignored_rules: List[Dict[str, Any]] = []

        self._last_status: Dict[str, Any] = {
            "state": "idle",
            "start_time": None,
            "end_time": None,
            "success": True,
            "error": "",
            "missing_files": [],      # 完全缺失列表
            "corrupt_files": [],      # 大小异常列表
        }

    def init_plugin(self, config: dict = None):
        """
        初始化插件：读取配置并恢复持久化状态。

        Initialise the plugin. Must be safely re-callable — the host invokes it on
        every reload, restart and virtual-instance creation. Restores the
        cool-down queue, anomaly lists, back-fill queue and throttle state
        so no progress is lost across reloads.
        """
        if config:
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
            self._sidecar_copy_extensions = str(
                config.get("sidecar_copy_extensions")
                or self.DEFAULT_SIDECAR_COPY_EXTENSIONS)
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
            # 上传失败自动重试预算（v0.8.1）：默认关闭，见 constants 说明。
            self._auto_retry_enabled = bool(
                config.get("auto_retry_enabled", _AUTO_RETRY_ENABLED_DEFAULT))
            try:
                self._auto_retry_limit = max(
                    1, min(9, int(config.get("auto_retry_limit")
                                   or _AUTO_RETRY_LIMIT_DEFAULT)))
            except (TypeError, ValueError):
                self._auto_retry_limit = _AUTO_RETRY_LIMIT_DEFAULT
            # strm 交叉验证配置（总开关与宽限期；每映射的 strm_dir 在 sync_pairs 内）
            self._strm_check_enabled = bool(config.get("strm_check_enabled", True))
            self._strm_generator = _normalize_strm_generator(
                config.get("strm_generator", _STRM_GENERATOR_DEFAULT))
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
            # CD2 上传队列查询（默认关闭，见 constants 里该段说明）
            self._cd2_query_enabled = bool(
                config.get("cd2_query_enabled", _CD2_QUERY_ENABLED_DEFAULT))
            self._cd2_api_url = str(config.get("cd2_api_url") or _CD2_API_URL_DEFAULT).strip()
            self._cd2_api_token = str(config.get("cd2_api_token") or "").strip()
            self._warn_on_legacy_grace_unit(config)
            # 老配置迁移：把「从未调整过」的旧默认值平滑升到新默认值
            self._migrate_legacy_defaults(config)

        # 恢复限流窗口与退避状态（必须早于任何上传判定）
        self._load_rate_limit_state()
        self._last_force_ts = float(self.get_data("last_force_ts") or 0.0)

        # 打开文件台账（SQLite）并做一次性迁移。
        # ⚠️ 必须排在下面的字典恢复**之前**：迁移要用那些字典的内容。
        self._open_store()

        # 恢复持久化数据
        #
        # ⚠️ 三个字典（pending_queue / strm_watch / strm_suspects）在台账可用时
        # **不再从 save_data 恢复** —— 否则这一步会把 `_bind_ledger_maps()` 装好的
        # 替身又覆盖回普通 dict，真相源悄悄变回旧字典（而台账看起来"能用"）。
        # 实测踩到过：绑完替身紧接着被这里覆盖，两个存储并存且不一致。
        # ⚠️ 台账可用时**不是"跳过恢复"**，而是把旧数据喂进台账 —— 见
        # `_seed_ledger_from_saved` 的说明。跳过会让"升级后第一次启动"丢数据。
        saved_queue = self.get_data("pending_queue") or {}
        if isinstance(saved_queue, dict):
            self._seed_ledger_from_saved(self._pending_queue, saved_queue, "enqueued_at")
        # v0.7.0：旧的两份对账异常清单一次性迁入 failed 视图。
        # ⚠️ 判据**不能**用 `_allow_legacy_seed`（等价于 legacy_migrated != 1）：
        # 所有已有台账的老用户都已经跑过那一步（=1），升级后第一次启动会被判成
        # "无需迁移"，随后 `_LEDGER_OWNED_DATA_KEYS` 又删掉旧键 —— 失败清单
        # 静默丢失。这里用**独立的** meta 标记，保证对老用户也真的执行一次。
        self._migrate_legacy_failed_once()
        # last_status 里的两个数组保留为**兼容投影**（/status 对外形状不变、
        # 前端与测试仍在读），每轮结算后由 failed 视图重建 —— 它们不再被
        # 当作独立状态写入。
        saved_failed = self.get_data("failed_files") or {}
        if isinstance(saved_failed, dict) and saved_failed:
            if getattr(self, "_ledger", None) is None:
                # 降级模式：普通 dict 就是真相源，必须**每次**恢复，
                # 不能沿用 `_allow_legacy_seed` 的一次性判据（那是给台账
                # 首启迁移用的）。
                self._failed_files = {
                    k: v for k, v in saved_failed.items() if isinstance(v, dict)}
            else:
                self._seed_ledger_from_saved(self._failed_files, saved_failed,
                                             "verified_at")
        self._sync_failed_projection()
        saved_ignored = self.get_data("ignored_files") or []
        if isinstance(saved_ignored, list):
            self._ignored_rules = saved_ignored
        # ⚠️ 必须在 `_ignored_rules` **载入之后**再做迁移：迁移会往规则列表里
        # 追加条目并 `save_data("ignored_files", ...)`。若在 `_open_store()` 里
        # 提前执行（它早于本段），列表还是空的 —— 用户原有的 contains 规则会被
        # 那份"只含迁移结果"的列表覆盖，永久丢失。
        self._migrate_ignored_rows_to_rules()
        self._prune_ignored_failed()
        # 恢复源端扫描游标（主通道的「看到了哪里」，必须跨重载续上）
        saved_cursor = self.get_data("source_cursor") or {}
        if isinstance(saved_cursor, dict):
            self._source_cursor = {str(k): float(v) for k, v in saved_cursor.items()}
        self._source_scan_last = float(self.get_data("source_scan_last") or 0.0)
        if self._source_cursor:
            newest = max(self._source_cursor.values())
            logger.info(f"[Rsync115Sync] 🔍 已恢复源端扫描游标：{len(self._source_cursor)} 个映射，"
                        f"最近一次推进于 {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(newest))}")
        self._restore_sidecar_cursor()
        if not self._strm_check_enabled:
            self._retire_strm_watch_if_disabled()

        # 恢复 webhook 运行态（累计计数与最近一次报文摘要）。
        # 逐字段合并而不是整体替换：运行态字典跨版本会增加字段，整体替换会把
        # 新版本新增的计数键抹掉，看板取字段时拿到 KeyError。
        # 入库闸门挡下的扩展名分布（累计）。与 webhook_stat 同样必须持久化：
        # 它的全部价值就是「长期累计」，重载即清零等于没有。
        saved_wh_stat = self.get_data("webhook_stat") or {}
        if isinstance(saved_wh_stat, dict):
            self._webhook_stat_now().update(saved_wh_stat)

        # 恢复未完成的补传队列，保证跨重载/重启继续推进
        saved_backfill = self.get_data("backfill_queue") or []
        if isinstance(saved_backfill, list):
            self._backfill_queue = saved_backfill
        self._backfill_total = int(self.get_data("backfill_total") or 0)
        if self._backfill_queue:
            logger.info(f"[Rsync115Sync] 📦 已恢复存量补传队列：剩余 {len(self._backfill_queue)} 个"
                        f"（原始 {self._backfill_total} 个），将由定时巡检继续推进")

        # 恢复 strm 交叉验证状态（待观察清单必须跨重载延续，否则宽限期重新计时）
        saved_watch = self.get_data("strm_watch") or {}
        if isinstance(saved_watch, dict):
            self._seed_ledger_from_saved(self._strm_watch, saved_watch, "enqueued_at")
        saved_suspects = self.get_data("strm_suspects") or {}
        if isinstance(saved_suspects, dict):
            self._seed_ledger_from_saved(
                self._strm_suspects, self._migrate_strm_suspects(saved_suspects),
                "verified_at")

        # ---- 补生成标记**必须最后 seeding** ----
        #
        # ⚠️ 顺序是**承重的**，不是风格问题：`_strm_gen_requested` 是
        # `LedgerFieldMap`（**按列**的视图），而它刻意**不做插入** ——
        # 标记必须挂在一个已存在的 `files` 行上。若在 `strm_watch` /
        # `strm_suspects` 的 seeding **之前**写它，那些行还不存在，
        # 写入会被静默丢弃 ⇒ 升级用户的「已补生成过」标记全部丢失
        # （表现：看板不再标记「补生成后仍无」，用户可能对同一批文件
        #   反复发起补生成，每次都让助手遍历一遍云端目录）。
        #
        # 这条顺序陷阱是实测踩出来的：单测里若只放 `strm_gen_requested`
        # 而不放 watch/suspects，它反而会通过 —— 因为没有任何行可挂，
        # 也就没有可观察的差异。有用例同时覆盖三者来锁住这个顺序。
        saved_gen = self.get_data("strm_gen_requested") or {}
        if isinstance(saved_gen, dict):
            self._seed_ledger_from_saved(self._strm_gen_requested, saved_gen,
                                         "gen_requested_at")

        # ---- 陈旧快照到此为止（必须在**所有** seeding 之后）----
        #
        # ⚠️ 必须放在**所有 seeding 调用之后**（我第一版放进了迁移函数里，
        # 而迁移发生在 seeding 之前 —— 于是首启时先把待迁数据删光，
        # seeding 再来读就只能读到空，升级用户的队列直接丢失）。
        #
        # 为什么必须删：台账接管后这几个键再也不会被更新（写进去的是替身，
        # 被 `save_data` 覆盖点跳过），留着就是一份**永不刷新的陈旧快照**。
        # 而 `_seed_ledger_from_saved` 曾经每次加载都拿它回填 ——
        # 那正是「每 2 小时复活 102 个已同步文件并推一条成功通知」的成因
        # （完整链条见 `_seed_ledger_from_saved` 的说明）。
        # 删掉之后，即使将来有人误把回填逻辑接回来，也没有可利用的旧数据了。
        if self._ledger is not None:
            for _stale in self._LEDGER_OWNED_DATA_KEYS:
                try:
                    self.del_data(_stale)
                except Exception:
                    pass
            # 载入即清洗历史脏数据（非视频 / 已忽略 / 源端已删 / 映射取消验证）。
            # 放在这里而不是只在写入时过滤：写入过滤拦不住升级前已落盘的坏条目，
            # 用户会看到一堆永远处理不掉的东西，只能手工改数据文件。
            self._prune_invalid_strm_suspects()
        # ⚠️ 补生成标记**不再从这里恢复**：它已切到台账的 `gen_requested_at`
        # 列，`_bind_ledger_maps()` 构造列视图时已经把内容载入内存。
        # 首启（台账里还没有这一列的值）时，`_seed_ledger_from_saved` 会把旧的
        # `save_data("strm_gen_requested")` 内容喂进台账 —— 迁移路径仍然兜住。
        # 观察清单同样要载入即清洗（非视频文件永远不会生成 strm）。
        # ⚠️ 必须放在 `_strm_gen_requested` 恢复**之后**：清洗会连带失效该文件的
        # 补生成标记，早于此处调用就只能清掉一个空的标记字典，旧标记会留下来，
        # 看板据此把新条目误标成「补生成后仍无」。
        self._prune_invalid_strm_watch()
        # 孤儿补生成标记：两个清单里都没有的 key 却还留着「请求过生成」的记录。
        # ⚠️ 必须排在**两个清单的清洗之后** —— 先跑的话，那些本轮才被判为无效、
        # 正准备摘掉的条目，其标记此刻还「有主」，会被漏掉。
        self._prune_orphan_gen_markers()
        self._strm_notified = bool(self.get_data("strm_notified") or False)
        self._strm_last_notified_ts = float(self.get_data("strm_last_notified_ts") or 0.0)
        if self._strm_watch or self._strm_suspects:
            logger.info(f"[Rsync115Sync] 📺 已恢复 strm 交叉验证状态："
                        f"待观察 {len(self._strm_watch)} / 疑似异常 {len(self._strm_suspects)}")

        # 启动摘要：此前 init_plugin 一条日志都没有，导致用户无法从日志判断
        # 到底装的是哪个版本、事件是否已注册、映射是否读到 —— 排查「入库数量对不上」
        # 时只能靠猜。这里把关键状态一次性打出来，版本号放在最前面便于核对。
        # Startup summary. Without it there was no way to tell from the logs which
        # version was actually loaded, which made version mix-ups undiagnosable.
        try:
            pair_summary = ", ".join(
                f"{(p.get('name') or p.get('src') or '?')}=>{(p.get('dest') or '?')}"
                for p in self._sync_pairs
            ) or "（无）"
            logger.info(
                f"[Rsync115Sync] v{self.plugin_version} 初始化完成 | "
                f"启用={self._enabled} 监听入库={self._listen_transfer} | "
                f"冷却={self._delay_hours}h 定时={self._cron} | "
                f"源端扫描={'cron ' + self._source_scan_cron if self._source_scan_enabled else '关'} | "
                f"映射 {len(self._sync_pairs)} 组: {pair_summary} | "
                f"队列: 冷却 {len(self._pending_queue)} / 补传 {len(self._backfill_queue)} | "
                f"限流={'开' if self._rate_limit_enabled else '关'}"
                f"({self._upload_batch_size}/批, {self._upload_max_per_window}/窗口)"
            )
            # 单独一行报告「认领钩子是否真的声明出去了」。
            # 为什么要专门报这个：2026-09-22 真机排查了三轮（Content-Type 400、
            # 尾斜杠 307、映射配置）才定位到真因 —— 插件实现了 webhook_parser
            # 却没在 get_module() 里声明，于是**宿主的模块调度器根本看不到本插件**
            # （宿主会打「请求插件 X 执行：webhook_parser」而那条日志从不出现，
            # 但没人会平白无故去核对一条**不存在**的日志）。这类失效不报错、
            # 无堆栈、grep 方法名还命中，只能靠一条明确的正面日志来自证。
            # 同时它还能立刻暴露「NAS 上的插件不是最新版」这种部署问题 ——
            # 启动摘要里的版本号与这行是否出现，两者一对就能判断。
            try:
                declared = self.get_module() or {}
            except Exception:
                declared = {}
            if "webhook_parser" in declared:
                logger.info("[Rsync115Sync] 认领钩子已注册（webhook_parser 已向宿主声明）："
                            "source=rsync115sync 的平台 webhook 报文会被本插件接管。"
                            "若此后再看不到任何 webhook 日志，请按 USAGE 的「到达=0 排查清单」逐项检查")
            else:
                logger.error("[Rsync115Sync] 认领钩子**未注册** —— get_module() 没有声明 "
                             "webhook_parser，宿主的模块调度器看不到本插件，"
                             "source=rsync115sync 的报文将完全无响应且无任何日志。"
                             "这通常意味着你跑的不是最新版插件（见 DEVELOPMENT §9.17）")
        except Exception as log_err:  # 摘要日志失败绝不能影响插件加载
            logger.warning(f"[Rsync115Sync] 初始化摘要日志输出失败（已忽略）: {log_err}")

        # 最后一步：排一次**延迟**的 strm 助手健康检查（见方法说明）。
        # 放在所有状态恢复之后，保证 `_sync_pairs` / `_strm_check_enabled` 已就位。
        self._schedule_startup_helper_check()

    def _schedule_startup_helper_check(self) -> None:
        """
        排一次延迟的助手健康检查，用于覆盖「启动即静默」这个空窗。

        Schedule a deferred helper health probe after startup.

        ## 为什么不能在这里直接查

        宿主按插件逐个 `init_plugin` 并**在 init_plugin 返回之后**才写入运行表
        （`lifecycle.py`：`instance.init_plugin(...)` → `self._running[current_id] = instance`）。
        因此本插件初始化时，`P115StrmHelper` 是否已经在表里取决于**加载顺序** ——
        直接同步检查会读到「助手不存在」这个假状态，然后推一条错误告警。

        延迟到宿主把所有插件都加载完之后再判，才是可信的。用宿主公开的一次性任务
        门面（`add_plugin_once_job`，见 Plugin_Development §9.3）而不是自建
        `threading.Timer`：后者会在插件重载时留下一个指向旧实例的游离线程。

        ## 失败一律静默降级

        旧的宿主没有这个门面（导入期已降级为 None），或调度器尚未就绪
        （`add_plugin_once_job` 返回 False）—— 两种情况下都不重试、不报错：
        定期复查（挂在 `_scheduled_sync` 上）会在下一轮 cron 里补上这次探测，
        功能完整。启动检查只是「让问题更早被看见」的增强，不是功能前提。

        ⚠️ 同一任务 ID 重复追加时宿主只保留最后一次，因此反复重载不会堆积任务；
        插件重载换成新实例后宿主会丢弃旧实例登记的任务。
        """
        # 运行时从组合根解析：测试/宿主 patch 的是 `app.plugins.rsync115sync`
        # 上的门面（组合根是唯一真相），导入期绑定值会绕过这些注入点。
        # 2026-12-30 重构后本模块位于 ops/ 子包，`__package__` 是 `...rsync115sync.ops`
        # 而非组合根；组合根是插件包顶层。优先取 `app.plugins.rsync115sync`，
        # 其次取本模块上包链的顶层（测试用 fake 包名加载组合根时也成立）。
        root = sys.modules.get("app.plugins.rsync115sync")
        job = (getattr(root, "_add_plugin_once_job", None)
               if root is not None else None)
        if job is None:
            # 测试用 fake 包名加载组合根时，patch 落在组合根模块上
            pkg_name = (__package__ or "").split(".")[0]
            fake_root = sys.modules.get(pkg_name) if pkg_name else None
            job = getattr(fake_root, "_add_plugin_once_job", None) if fake_root is not None else None
        if job is None:
            job = _add_plugin_once_job
        if job is None:
            logger.debug("[Rsync115Sync] 宿主未提供 add_plugin_once_job，"
                         "跳过启动期助手健康检查（定期复查仍会在下一轮 cron 生效）")
            return
        try:
            scheduled = job(
                self.__class__.__name__,
                "helper_health_startup",
                self._helper_health_check,
                "115同步：启动检查 strm 助手",
                delay_seconds=_HELPER_HEALTH_STARTUP_DELAY,
                func_kwargs={"force": True},
            )
        except Exception as err:
            logger.debug(f"[Rsync115Sync] 排程启动期助手健康检查失败（已忽略）: {err}")
            return
        if not scheduled:
            logger.debug("[Rsync115Sync] 调度器未就绪，启动期助手健康检查未排上"
                         "（定期复查仍会在下一轮 cron 生效）")

    def get_state(self) -> bool:
        return self._enabled

    def get_service(self) -> List[Dict[str, Any]]:
        """
        注册**两个**定时服务：入库发现（扫描）与冷却就绪同步。

        Registers two services: ingest discovery (scan) and cool-down sync.

        ⚠️ 为什么必须是两个、不能合成一个：这两者的**节奏由不同因素决定**，
        合并会互相绑架。

          · **发现层的节奏**只该由「媒体多久出现一次」决定 —— 默认 30 分钟一轮，
            与上传无关。它很便宜（纯本地 os.walk，零 115 API），但**不是零成本**：
            大库下每轮要整树遍历一次，所以没必要扫得比"入库发生"更勤。
          · **传输层的节奏**由冷却时长与 cron 决定，还要与补传队列争批次与配额。

        合并到传输 cron 里的后果是实测过的：`_scheduled_sync` 第一件事是
        `if self._resume_backfill_if_pending(): return` —— 补传队列非空时整轮
        **只跑补传**，扫描一次都不跑。于是一个几千条的补传队列会给发现层断粮，
        而看板上完全看不出「扫描被跳过了」。
        Discovery must not be starved by the transfer layer's batch quota.
        """
        services = []

        # ① 入库发现（主通道）：固定间隔，不由用户 cron 控制
        if self._enabled and self._source_scan_enabled:
            try:
                services.append({
                    "id": "Rsync115Sync_SourceScan",
                    "name": "源端扫描入库（主通道）",
                    "trigger": CronTrigger.from_crontab(self._source_scan_cron),
                    "func": self._scan_source_cursor_safe,
                    "kwargs": {}
                })
            except Exception as e:
                logger.error(f"[Rsync115Sync] 源端扫描服务注册失败: {e}")

        # ② 冷却就绪同步 + 补传续跑（用户可配 cron）
        if self._enabled and self._cron:
            try:
                services.append({
                    "id": "Rsync115Sync_Cron",
                    "name": "定时检查并同步115冷却就绪媒体",
                    "trigger": CronTrigger.from_crontab(self._cron),
                    "func": self._scheduled_sync,
                    "kwargs": {}
                })
            except Exception as e:
                logger.error(f"[Rsync115Sync] 定时规则解析失败: {e}")
        return services

    def get_module(self) -> Dict[str, Any]:
        """
        声明本插件接管的宿主模块方法。

        ⚠️ **实现 `webhook_parser` 方法本身不会让宿主调用它** —— 宿主是从
        `get_module()` 返回的「方法名 → 方法」映射里收集 provider 的
        （`app/runtime/extensions/plugin/projection.py:92` 的 `modules()`：
        `declared = plugin.get_module()`，`None` 直接 `continue`）。
        基类默认实现返回 `None`，因此**漏写这个声明 = 认领通道整条静默失效**：
        宿主不会报错、`webhook_parser` 一行日志都不会有、`source=rsync115sync`
        的报文只会交给宿主自己的 Emby/Jellyfin/Plex 解析器（它们不认识这个
        source，于是返回 None），最终现象就是「平台收到请求、插件毫无反应」。

        这正是 2026-09-22 真机联调排查了 Content-Type 与尾斜杠两轮之后
        才发现的**真正原因** —— 前三轮所有排查都建立在「插件已被调用」这个
        错误前提上。教训：跨系统静默失效时，要先验证**链路是否真的接通**，
        再排查链路上的每一步；`tests/v3/rsync115sync/test_registration_contract.py`
        的 `test_webhook_parser_is_declared_in_get_module` 就是为此加的哨兵。

        Returns
        -------
        Dict[str, Any]
            模块方法名 → 绑定方法。当前只声明 `webhook_parser`。
        """
        return {
            "webhook_parser": self.webhook_parser,
        }

    @staticmethod
    def get_render_mode() -> Tuple[str, Optional[str]]:
        """
        声明使用 Vue 联邦组件渲染，产物目录为 dist/assets。

        Declare Vue module-federation rendering; the built bundle lives in
        dist/assets and is served by the host.
        """
        return "vue", "dist/assets"

    def get_form(self) -> Tuple[List[dict], Dict[str, Any]]:
        return [], {}

    def get_page(self) -> List[dict]:
        return []

    def stop_service(self):
        """
        停止插件：终止在跑的 rsync 进程并复位运行标志。

        Stop the plugin: kill any running rsync process and clear the running
        flag, so a reload does not leave an orphan transfer behind.
        """
        if self._current_process:
            try:
                self._current_process.kill()
            except Exception:
                pass
        self._is_running = False

    def get_api(self) -> List[Dict[str, Any]]:
        """
        注册插件 HTTP API（供看板与配置页调用）。

        Register the plugin HTTP API consumed by the dashboard and config page.
        Paths are relative; the host mounts them under /plugin/Rsync115Sync/.
        """
        return [
            {"path": "/status", "endpoint": self._api_get_status, "methods": ["GET"], "auth": "bear"},
            # 统一条目列表：一行一个文件 + state 字段（存储层早就统一了，
            # 这里把真相直接透给界面，见 `_api_get_items` 的说明）。
            {"path": "/items", "endpoint": self._api_get_items, "methods": ["GET"], "auth": "bear"},
            {"path": "/pending_cleanup", "endpoint": self._api_get_pending_cleanup, "methods": ["GET"], "auth": "bear"},
            # ⚠️ `/queue` 已于 v0.8.0 删除：界面与外部调用都已切到 `/items`
            # （按 `state` 过滤等价于旧 `/queue`），留着它只是同一事实的第二份
            # 取数路径。实测 grep 全仓已无调用方。
            # 健康自检（只读探测，绝不写缓存/退避、不创建测试文件）：
            # POST 接收未保存表单快照做预检；persist=true 时才更新最近一次摘要。
            {"path": "/health_check", "endpoint": self._api_health_check, "methods": ["POST"], "auth": "bear"},
            {"path": "/health_summary", "endpoint": self._api_health_summary, "methods": ["GET"], "auth": "bear"},
            # 看板「最近动态」只读事件流（键集分页，按主键倒序）。
            {"path": "/events", "endpoint": self._api_recent_events, "methods": ["GET"], "auth": "bear"},
            {"path": "/config", "endpoint": self._api_get_config, "methods": ["GET"], "auth": "bear"},
            {"path": "/config", "endpoint": self._api_save_config, "methods": ["POST"], "auth": "bear"},
            {"path": "/sync", "endpoint": self._api_trigger_sync, "methods": ["POST"], "auth": "bear"},
            # 「立即运行一次」：先扫一次源端（不等扫描 cron），再跑一次就绪同步
            # （不等同步 cron）。**不绕过冷却** —— 见 _api_run_now 的说明。
            {"path": "/run_now", "endpoint": self._api_run_now, "methods": ["POST"], "auth": "bear"},
            {"path": "/retry", "endpoint": self._api_trigger_retry, "methods": ["POST"], "auth": "bear"},
            {"path": "/sync_item", "endpoint": self._api_sync_item, "methods": ["POST"], "auth": "bear"},
            {"path": "/ignored", "endpoint": self._api_get_ignored, "methods": ["GET"], "auth": "bear"},
            {"path": "/ignore", "endpoint": self._api_add_ignore, "methods": ["POST"], "auth": "bear"},
            {"path": "/unignore", "endpoint": self._api_remove_ignore, "methods": ["POST"], "auth": "bear"},
            # ⚠️ /backfill_scan 从 GET 改为 POST（v0.5.10）：它现在接受 filter 参数，
            # 而 FastAPI 不会把 query string 塞进 `body: Optional[Dict]`，GET 下
            # 参数会被静默丢弃（真机实测：传了 filter，返回里 filter 仍是空串）。
            # 它本来也不是幂等读取 —— 会遍历全库、还带并发锁 —— 动作型端点用 POST
            # 语义上也更正确，与 /backfill_start 一致。
            {"path": "/backfill_scan", "endpoint": self._api_backfill_scan, "methods": ["POST"], "auth": "bear"},
            {"path": "/backfill_start", "endpoint": self._api_backfill_start, "methods": ["POST"], "auth": "bear"},
            {"path": "/backfill_clear", "endpoint": self._api_backfill_clear, "methods": ["POST"], "auth": "bear"},
            # 注意：没有 /strm_suspects 端点。strm 疑似清单由 /status 的
            # strm_suspects 字段一并返回，看板只依赖 /status 一处取数；
            # 早先注册过一个返回同样数据的 GET /strm_suspects，全仓库零调用，
            # 已移除避免两条取数路径返回同一份状态而产生分歧。
            {"path": "/strm_check", "endpoint": self._api_strm_check, "methods": ["POST"], "auth": "bear"},
            # ⚠️ 曾注册过 /strm_confirm_failed 与 /strm_probe，随「云端可见性」整套
            # 一并移除：前者靠的是一道已被证明判错的守卫（见 _api_strm_retry），
            # 后者本身就是那条判据的入口。判据只剩 strm 存在与否。
            {"path": "/strm_scan", "endpoint": self._api_strm_scan, "methods": ["POST"], "auth": "bear"},
            {"path": "/strm_prune", "endpoint": self._api_strm_prune, "methods": ["POST"], "auth": "bear"},
            {"path": "/strm_ignore", "endpoint": self._api_strm_ignore, "methods": ["POST"], "auth": "bear"},
            {"path": "/strm_clear", "endpoint": self._api_strm_clear, "methods": ["POST"], "auth": "bear"},
            {"path": "/strm_retry", "endpoint": self._api_strm_retry, "methods": ["POST"], "auth": "bear"},
            # ⚠️ 本插件**唯一**依赖外部插件的端点：它把命令交给 P115StrmHelper 执行。
            # 其余全部端点（含 strm 观察/扫描/清理/删旧重传）都是自包含的 ——
            # 在 UI 与文档里必须区分清楚，否则用户会以为不装助手就用不了 strm 功能。
            # The only endpoint that depends on another plugin; everything else,
            # including the whole strm cross-validation feature, is self-contained.
            {"path": "/strm_generate", "endpoint": self._api_strm_generate, "methods": ["POST"], "auth": "bear"},
        ]


    def save_data(self, key, value, *args, **kwargs):
        """
        拦截「把台账替身交给宿主持久化」这一类调用。

        Trap attempts to hand a ledger-backed mapping to the host's persistence.

        ## 为什么必须拦（这是一个真出过的事故）

        第 2 批把四类状态切成台账替身后，**代码里约 19 处
        `self.save_data("strm_watch", self._strm_watch)` 一类调用没有清掉**。
        在真实宿主上这些调用会把替身对象交给 SQLAlchemy 的 JSON 列，
        于是抛：

            TypeError: Object of type LedgerMapping is not JSON serializable

        而它抛在 `_execute_sync → _strm_arm_watch` 这个**极其要命的位置** ——
        实机日志里是「同步过程发生异常」，整轮同步就此终止。
        本轮 102 个文件一个都没传成，而它们又都留在冷却队列里，
        于是看板上「入库延迟」与「异常清单」显示成同一个 102。

        ⚠️ **本地的桩宿主抓不到它**：桩的 `save_data` 只是 `self._store[k] = v`，
        任何对象都收得下。只有真实宿主才会把它当 JSON 序列化 ——
        所以这条护栏必须写在插件里，不能指望单测。

        ## 为什么是"跳过"而不是"报错"

        台账可用时，替身自己已经把内容写进 SQLite 了，这次 `save_data`
        是**冗余且有害**的（既抛异常，又试图把一份过期的快照写回宿主）。
        台账不可用时，属性是**普通 dict**，那时 `save_data` 就是唯一的持久化
        手段 —— 必须照常放行。两种情形用 `isinstance` 精确区分，
        正是"台账替身"与"普通字典"的本质差别。
        Skip when (and only when) the value is a ledger-backed mapping: the mapping
        already persisted itself, and the host would fail to JSON-encode it. Plain
        dicts (the degraded path) still go through, where save_data *is* the storage.
        """
        ledger_cls = getattr(_store_mod, "LedgerMapping", None)
        field_cls = getattr(_store_mod, "LedgerFieldMap", None)
        for cls in (ledger_cls, field_cls):
            if cls is not None and isinstance(value, cls):
                logger.debug(
                    f"[Rsync115Sync] 已跳过 save_data({key!r})：值是台账替身 "
                    f"{type(value).__name__}，它已自行落库；交给宿主会因 JSON 序列化而抛异常")
                return True
        return super().save_data(key, value, *args, **kwargs)

    def _refresh_scheduled_job(self) -> bool:
        """
        保存配置后重建本插件的定时任务。

        Rebuild this plugin's scheduler jobs after the config is saved.

        ⚠️ **为什么必须显式做这件事**：宿主有两条保存路径，只有一条会重建调度 ——

          PUT  /plugin/{id}                      → PluginConfigCommand.update()
                                                   → save → initialize
                                                   → refresh_registrations()  ← 重建在这里
          POST /plugin/Rsync115Sync/config       → 本插件的 _api_save_config
                                                   → update_config()          ← 只写库

        配置页用的是**本插件自己的端点**，因此此前改了 cron 只是写进数据库，
        APScheduler 里跑的仍是旧表达式 —— 表现为「cron 改成每 5 分钟，却再也
        看不到任何执行日志」。改「启用/监听入库」这类开关同理不会刷新事件订阅。

        用宿主公开的 SDK 门面（app.sdk.scheduler）而不是内部模块，符合插件边界要求。
        On failure we only warn: the config itself is already saved, so a scheduler
        refresh problem must not make the user think the save failed.
        """
        if _update_plugin_job is None:
            logger.warning("[Rsync115Sync] 宿主未提供 app.sdk.scheduler.update_plugin_job，"
                           "无法主动重建定时任务（配置已保存，如需立即生效请手动重载插件）")
            return False
        try:
            # 插件 ID 用类名：宿主注册表以类名为键，且分身场景下运行类名即实例 ID
            _update_plugin_job(self.__class__.__name__)
            logger.info(f"[Rsync115Sync] 🔁 已按新配置重建定时任务（cron={self._cron}）")
            return True
        except Exception as err:
            logger.warning(f"[Rsync115Sync] 定时任务重建失败（配置已保存，可手动重载插件）: {err}")
            return False

