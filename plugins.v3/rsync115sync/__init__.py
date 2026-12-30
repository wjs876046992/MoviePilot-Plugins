import os
import re
import shlex
import shutil
import subprocess
import threading
import time
import traceback
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from app.sdk.events import Event, eventmanager
from app.sdk.plugin import _PluginBase
from app.schemas.types import EventType
from app.sdk.logging import logger
from apscheduler.triggers.cron import CronTrigger

try:
    from app.schemas.types import MessageType
except Exception:  # pragma: no cover - 兼容不同版本宿主
    MessageType = None

# 宿主公开的窄调度门面。用于保存配置后**主动重建本插件的定时任务** ——
# 配置走本插件自己的 API 时，宿主不会替我们刷新调度（详见 _refresh_scheduled_job）。
# 缺失时降级为 None，不影响插件加载：旧宿主上没有它只是需要手动重载。
# Narrow scheduler facade from the host SDK; None on older hosts.
try:
    from app.sdk.scheduler import update_plugin_job as _update_plugin_job
except Exception:  # pragma: no cover - 兼容旧宿主
    _update_plugin_job = None

# 插件管理器：用于确认 strm 助手插件是否真的在运行。
# 只有当它确实加载并启用时才值得去发那条命令 —— 否则命令会石沉大海，
# 而用户已经在看板上点过按钮，无从判断是「没装」还是「装了没生效」。
# Plugin manager, used to check whether the strm helper plugin is actually running.
try:
    from app.sdk.plugin import PluginManager as _PluginManager
except Exception:  # pragma: no cover - 兼容旧宿主
    _PluginManager = None

# 一次性任务门面：助手健康检查的**首次**探测要延后执行（见
# `_schedule_startup_helper_check` 的说明）。缺失时降级为不排程 ——
# 那只是少一次启动告警，定期复查仍会在下一轮 cron 里跑，不该让插件加载失败。
# One-shot scheduling facade for the deferred first health probe. None on older hosts.
try:
    from app.sdk.scheduler import add_plugin_once_job as _add_plugin_once_job
except Exception:  # pragma: no cover - 兼容旧宿主
    _add_plugin_once_job = None

# 宿主 webhook 事件的 payload 模型。实现 `webhook_parser` 时必须返回它的实例 ——
# 宿主在 WebhookChain 里直接把它交给 eventmanager，返回别的类型（或 None）都会
# 让整条链静默结束。桩环境下退化成一个「能带任意属性」的最小替身。
try:
    from app.schemas.mediaserver import WebhookEventInfo as _HostWebhookEventInfo
except Exception:  # pragma: no cover - 桩环境
    _HostWebhookEventInfo = None

    # ⚠️ 替身类必须定义在这个 except 块**内部**（而不是模块顶层）：
    # 注册契约测试用 AST 取「源文件里第一个 ClassDef」当作插件主类，
    # 顶层再放一个类会让它取错对象，表现为一批「缺少基类契约方法」的误报。
    class _FallbackWebhookEventInfo:  # type: ignore[no-redef]
        """桩环境替身：只保证能挂属性，供单测验证认领逻辑。"""

        def __init__(self, **kwargs: Any) -> None:
            for key, value in kwargs.items():
                setattr(self, key, value)


def _webhook_event_info_class():
    """返回宿主可用的 WebhookEventInfo 类型（桩环境用替身）。"""
    return _HostWebhookEventInfo or _FallbackWebhookEventInfo


# ---- 已删除：MoviePilot 整理完成事件订阅（2026-09-25） ----
# 这里曾有 `_transfer_success_events()` 与模块级 `_TRANSFER_SUCCESS_EVENTS`，
# 用于订阅宿主按文件类型分派的三个「整理成功」事件。**整条已移除**，理由四条：
#
#   1. 只覆盖整理链路 —— 手动放进媒体库、外部工具搬入（本插件的 9KG 场景）、
#      MoviePilot 之外的下载完成，都不产生整理事件；
#   2. durable outbox **不重放** —— 插件忙/重载/重启期间的事件进有限重试，
#      超过上限即永久丢弃，且事后无从补发；
#   3. 宿主版本相关 —— 后两个事件靠 `getattr` 探测，旧宿主只有 TransferComplete，
#      字幕与音频**静默全丢**；
#   4. 装饰器在**类体**求值 —— v0.1.7 拆分时被误删过一次（DEVELOPMENT §3.8），
#      删掉不报错，只是永远收不到事件，属最难自查的一类回归。
#
# 替代它的主通道是**源端游标扫描**（`_scan_source_cursor`）：判据基于文件自身
# mtime 与上次成功同步的游标，与上述四点全部无关 —— 它看得见手动入库与 9KG、
# 游标落盘后重载可续、不依赖宿主版本、也不靠装饰器注册。
# webhook 保留为「9KG 专属通道 + 加速器」，不再承担完整性。
#
# The host transfer-event subscription was removed entirely (see above). The
# primary ingest channel is now a source-root cursor scan driven by file mtime;
# the webhook channel is kept as an accelerator only. Records kept in
# DEVELOPMENT §3.8 / §4.0f.
def _today_start_ts(now_ts: Optional[float] = None) -> float:
    """
    今天 0 点的本地时间戳 —— 源端扫描的**首次基线**。

    Local midnight of today, used as the first-scan baseline.

    为什么首次基线取当日 0 点、而不是「当前时刻」也不是「只记不入队」：
      · 取当前时刻 → 今天已入库的文件 mtime 比它旧，**成为永久漏**；
      · 「只记不入队」引导阶段 → 同一个问题，还要多维护一份"基线已建立"状态。
      · 取当日 0 点 → 今天入库的全部覆盖（扫描本来也只在今天的时间尺度上
        有意义），且与 sync_115.sh 的 `--since` 缺省行为一致。
    代价是首次启用可能会把今天已入库的存量一并捞进队列 —— 这是**期望行为**
    （它们确实还没上传），且队列有冷却与批次上限兜住，不会瞬时打满配额。
    """
    import datetime as _dt
    now = _dt.datetime.fromtimestamp(now_ts if now_ts is not None else time.time())
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight.timestamp()


def _ingest_stamp(file_path: str) -> float:
    """
    文件「落入源端目录」的时刻 —— 取 mtime 与 ctime 中**较晚**的那个。

    When a file appeared in the source tree: the later of mtime and ctime.

    ## 为什么不能只看 mtime（v0.5.10 实测的永久漏扫）

    源端扫描的判据是 `mtime > 游标`，而游标每轮推进到扫描时刻。硬链接、
    `cp -p`、`rsync -t`、以及绝大多数媒体整理工具（qBittorrent 做种时的
    硬链接、Trash/Link 类工具）都会**保留源端 mtime**：

        2026-11-08 09:25–09:36  20 个 mkv 以 mtime 09:25–09:36 落地
        2026-11-08 09:45–09:58  其中 14 个才真正被硬链接进媒体库目录
                                （ctime=09:45–09:58，mtime 仍是 09:32–09:36）

    游标在 09:42:37 那一轮就推进到了扫描时刻。此后这 14 个文件的 mtime
    永远早于游标，**每一轮扫描都判定它们"不新"，永久跳过** —— 它们从未
    进过队列，于是既不上传、也不生成 strm、更不会触发任何告警。
    实测结果：22 集里只有 6 集有 strm，缺的 14 集在系统里毫无痕迹。

    ctime 无法被「保留」：任何建立硬链接、复制、改名的操作都会刷新它
    （写 inode 元数据时由内核置为当前时刻）。所以对"何时出现"这个问题，
    ctime 才是可靠信号，mtime 只反映"源端内容何时写入"。

    ## 为什么取 max 而不是只用 ctime

    有些场景 ctime 会**早于** mtime 而仍然有意义 —— 例如某些网络文件系统
    或跨设备拷贝会把 mtime 设成当前时刻（`cp` 不带 `-p` 时 mtime=复制完成
    时刻）。取两者较大值可以同时覆盖：
      · 保留旧 mtime 的硬链接/`cp -p`  → ctime 兜住
      · 正常拷贝（mtime 被设为当前）    → mtime 兜住

    ## 代价

    ctime 每次 stat 都要取，与 mtime 同一次 `os.stat` 调用即可拿到，开销为零。
    风险在于**误收**：任何重新建立硬链接的操作都会刷新 ctime，让已同步的
    文件再次成为候选。这是可以接受的 —— 队列按 key 幂等，rsync 又有
    `--size-only`，重复候选是空操作。而漏扫是永久损失，两者代价不对称，
    与 `SOURCE_CURSOR_OVERLAP_SECS` 的取舍理由完全一致。
    """
    st = os.stat(file_path)
    return max(st.st_mtime, st.st_ctime)


# ---- 已拆分到兄弟模块 / extracted to sibling modules ----
# 功能域子包（2026-12-30 由根目录平铺迁入，导入面同步改为子包路径）：
#   · core/   基础层：constants / paths / store / ignore / health / ratelimit / config / ledger_bind
#   · strm/   strm 交叉验证：strm（纯逻辑）/ strm_ops（Mixin + Web API）/ cleanup / tree_walk
#   · sync/   同步链路：sync_ops（限流/退避/补传队列）/ ingest / webhook / sidecar_copy / progress
#   · cd2/    CD2 上传队列查询：cd2（客户端）/ cd2_ops（Mixin）
#   · ops/    命令与生命周期：commands / lifecycle / notify
#   · dashboard/  看板 API Mixin（未移动）
# 状态红线不变：宿主会重新执行本文件，但插件自行导入的模块全局量是共享的，
# 状态红线不变：宿主会重新执行本文件，但插件自行导入的模块全局量是共享的，
# 因此**可变状态必须留在插件实例上**——Mixin 搬的是代码不是状态（见各模块头注释），
# 组合根（本文件）负责把宿主能力绑定（_PluginManager / MessageType）注入兄弟模块。
#
# 这里用下划线别名导入，是为了让类体与既有调用点无需到处加模块前缀 ——
# 类体在求值时能读到本模块的全局名字。
from .cd2 import cd2 as _cd2  # noqa: E402
from .sync import sidecar_copy as _sidecar_copy  # noqa: E402
from .strm import strm as _strm  # noqa: E402
from .strm import strm_ops as strm_ops_mod  # noqa: E402
from .strm.strm_ops import StrmOpsMixin  # noqa: E402
from .sync.sync_ops import SyncOpsMixin  # noqa: E402
# CD2 上传队列查询：判疑似前先问一句「这个文件是不是还在传」，
# 避免把大文件正在上传误判成异常、进而被删旧重传打断（见 cd2_ops 头注释）。
from .cd2.cd2_ops import Cd2OpsMixin  # noqa: E402
from .ops import commands as commands_mod  # noqa: E402
from .ops.commands import CommandsMixin  # noqa: E402
# 组合根注入：宿主能力绑定以 __init__.py 为唯一真相（见 commands.py 头注释）。
commands_mod.MessageType = MessageType  # noqa: E402
# 组合根注入：宿主能力绑定以 __init__.py 为唯一真相，strm_ops 不留拷贝（见其模块头注释）。
strm_ops_mod._PluginManager = _PluginManager  # noqa: E402
from .core.constants import (  # noqa: E402
    DEFAULT_EXCLUDE_PATTERNS,
    DEFAULT_MEDIA_EXTENSIONS,
    DEFAULT_RSYNC_TIMEOUT,
    DEFAULT_SIDECAR_COPY_EXTENSIONS,
    DEFAULT_STRM_SUSPECT_REMIND_END_HOUR,
    DEFAULT_STRM_SUSPECT_REMIND_HOURS,
    DEFAULT_STRM_SUSPECT_REMIND_START_HOUR,
    DEFAULT_TASK_TIMEOUT,
    HELPER_HEALTH_STARTUP_DELAY as _HELPER_HEALTH_STARTUP_DELAY,
    LEGACY_DEFAULTS as _LEGACY_DEFAULTS,
    LEGACY_DEFAULTS_ALL as _LEGACY_DEFAULTS_ALL,
    MAX_LOGGED_PATHS as _MAX_LOGGED_PATHS,
    MAX_PATH_CHARS as _MAX_PATH_CHARS,
    # CD2 上传队列查询的默认值（见 constants 里该段的设计说明）
    CD2_API_URL_DEFAULT as _CD2_API_URL_DEFAULT,
    CD2_QUERY_ENABLED_DEFAULT as _CD2_QUERY_ENABLED_DEFAULT,
    SOURCE_CURSOR_OVERLAP_SECS as _SOURCE_CURSOR_OVERLAP_SECS,
    SOURCE_SCAN_CRON_DEFAULT as _SOURCE_SCAN_CRON_DEFAULT,
    SOURCE_SCAN_ENABLED_DEFAULT as _SOURCE_SCAN_ENABLED_DEFAULT,
    SOURCE_SCAN_INTERVAL_LEGACY_DEFAULT as _SOURCE_SCAN_INTERVAL_LEGACY_DEFAULT,
    P115_PAN_DIR_HINT as _P115_PAN_DIR_HINT,
    P115_PAN_MAPPING_FIELD as _P115_PAN_MAPPING_FIELD,
    P115_STRM_COMMAND as _P115_STRM_COMMAND,
    P115_STRM_HELPER_PLUGIN as _P115_STRM_HELPER_PLUGIN,
    RETRY_KEYWORD_LIMIT as _RETRY_KEYWORD_LIMIT,
    AUTO_RETRY_ENABLED_DEFAULT as _AUTO_RETRY_ENABLED_DEFAULT,
    AUTO_RETRY_LIMIT_DEFAULT as _AUTO_RETRY_LIMIT_DEFAULT,
    SIDECAR_EXTS as _SIDECAR_EXTS,
    STRM_CHECK_INTERVAL as _STRM_CHECK_INTERVAL,
    STRM_GENERATOR_DEFAULT as _STRM_GENERATOR_DEFAULT,
    STRM_GENERATOR_VALUES as _STRM_GENERATOR_VALUES,
    STRM_GEN_DIR_LIMIT,
    STRM_SCAN_LIMIT,
    STRM_VIDEO_EXTENSIONS,
    TOLERATED_EXIT_CODES as _TOLERATED_EXIT_CODES,
)
from .core.ignore import (  # noqa: E402
    add_rule as _ignore_add_rule,
    filter_ignored as _ignore_filter,
    is_ignored as _ignore_is_ignored,
    remove_rule as _ignore_remove_rule,
)
from .core.paths import (  # noqa: E402
    brief_paths as _brief_paths,
    excluded_dir_names as _excluded_dir_names,
    ext_of as _ext_of,
    force_problem_rel_paths as _force_problem_rel_paths,
    is_junk_file_name as _is_junk_file_name,
    merge_force_anomalies as _merge_force_anomalies,
    pair_for_path as _pair_for_path,
    pair_name as _pair_name,
    paths_overlap as _paths_overlap,
    src_root as _src_root,
    strm_root as _strm_root,
    success_keys_after_audit as _success_keys_after_audit,
    valid_extension as _wh_valid_extension,
    valid_exts_of as _valid_exts_of,
)
# Webhook 报文解析（纯逻辑，无状态）。认领判据也在这里（判定「这条报文是不是发给
# 本插件的」），但它不再是某个自建端点的内部函数 —— 自建端点已于 2026-09-22 移除，
# 现在唯一的载体是宿主的平台 webhook 链路，见 DEVELOPMENT §9.18。
from .sync import webhook as _wh  # noqa: E402
from .sync import progress as _progress  # noqa: E402
from .sync.runner import RsyncRunner  # noqa: E402
from .sync import settle as _settle  # noqa: E402
from .core import store as _store_mod  # noqa: E402
from .core.store import Store as _Store  # noqa: E402
from .core import health as _health  # noqa: E402

_VIDEO_EXT_SET = {e.strip().lower() for e in STRM_VIDEO_EXTENSIONS.split(",") if e.strip()}

# 健康自检的运行时辅助：固定 2 个 daemon 工作线程的文件探测池（懒启动、复用）
# 与后端非阻塞单飞锁（避免并发自检重复探测）。
_HEALTH_FS_POOL = _health.HealthFsPool(workers=2)
_HEALTH_RUN_LOCK = threading.Lock()
_HEALTH_CD2_TIMEOUT = 4.0
_HEALTH_FS_BUDGET_SECS = 10.0


def _normalize_strm_generator(value: Any) -> str:
    """规范化 `.strm` 生成方式；未知值回退 p115（兼容老配置）。"""
    val = str(value or "").strip().lower()
    return val if val in _STRM_GENERATOR_VALUES else _STRM_GENERATOR_DEFAULT


def _is_video_file(path: str) -> bool:
    """判定文件是否为视频文件（用于触发伴生外挂字幕匹配）。"""
    return _ext_of(path).lower() in _VIDEO_EXT_SET


from .sync.ingest import IngestMixin  # noqa: E402
from .dashboard import (  # noqa: E402
    CleanupApiMixin,
    ConfigApiMixin,
    HealthApiMixin,
    ItemsApiMixin,
    StatusApiMixin,
)


from .ops.lifecycle import LifecycleMixin  # noqa: E402
from .core.config import ConfigMixin  # noqa: E402
from .core.ledger_bind import LedgerBindMixin  # noqa: E402
from .core.ratelimit import RatelimitMixin  # noqa: E402
from .ops.notify import NotifyMixin  # noqa: E402
from .sync.progress_ops import ProgressMixin  # noqa: E402
from .sync.executor import SyncExecutorMixin  # noqa: E402


class Rsync115Sync(LifecycleMixin, IngestMixin, StatusApiMixin, ItemsApiMixin, ConfigMixin, ConfigApiMixin, HealthApiMixin, CleanupApiMixin, LedgerBindMixin, StrmOpsMixin, SyncOpsMixin, CommandsMixin, NotifyMixin, RatelimitMixin, ProgressMixin, SyncExecutorMixin, Cd2OpsMixin, _PluginBase):

    # ⚠️ 以下三个宿主事件处理器必须留在 Rsync115Sync 自己的类体里，不能挪进任何 Mixin：
    # 宿主按 owner_class.__name__ 查插件实例，Mixin 声明会被静默跳过（见本类体后文说明）。
    @eventmanager.register(EventType.PluginAction)
    def handle_command(self, event: Event):
        """
        /rsync_* 远程指令的统一入口（实现见 `CommandsMixin._dispatch_command`）。

        Entry point for every /rsync_* command; the implementation lives in
        `CommandsMixin._dispatch_command`. This wrapper exists **only** to give the
        handler the right owner class — see the block comment above.
        """
        return self._dispatch_command(event)
    @eventmanager.register(EventType.MessageAction)
    def on_message_action(self, event: Event):
        """
        通知按钮的点击回调（实现见 `CommandsMixin._handle_button_action`）。

        Inline-keyboard callback handler for notification buttons.

        ## ⚠️ 按钮回调**不是**斜杠命令（2026-10-06 实测踩到）

        第一版把按钮的 `callback_data` 写成了 `/rsync_strm gen`，以为宿主会当命令执行。
        实测点下去只回一句「回调数据格式错误，请检查！」，插件侧**收不到任何事件**。

        宿主真正的规则（`app/chain/message.py` 的 `callback_routes`）是**白名单**，
        只认这些前缀：

            [PLUGIN]<插件ID>|<内容>    transfer:  skill:  sites:
            subscribes:  media:  update:  agent_choice

        `/` 开头的斜杠命令**不在其中** —— 它会落到兜底分支，由宿主回那句报错。
        （早先在 `telegram/module.py` 里看到的「非管理员点斜杠命令按钮则拒绝」
        那段校验，是给 **Agent 会话的确认按钮**用的，不是通用能力。我把那一处
        当成了通用机制 —— 这是"看到一半就下结论"。）

        正确形状是 `[PLUGIN]Rsync115Sync|<动作> [目标]`，宿主会把它解析成
        `(plugin_id, content)` 并广播 `MessageAction` 事件。

        ⚠️ 与 `handle_command` 同理：处理器**必须**定义在插件类体里，Mixin 里
        声明会因 `owner_class.__name__` 查不到插件而被静默跳过。
        """
        return self._handle_button_action(event)
    @eventmanager.register(EventType.WebhookMessage)
    def on_webhook_message(self, event: Event):
        """
        事件入口：仅做异常兜底，业务逻辑见 _handle_webhook_event。

        Entry point for host-delivered webhooks (Emby today; any module that ships a
        webhook_parser tomorrow). Guarded so a malformed payload can never be
        recorded as a host-level plugin error.
        """
        try:
            self._handle_webhook_event(event)
        except Exception as err:
            logger.error(f"[Rsync115Sync] v{self.plugin_version} 处理 webhook 事件时异常"
                         f"（已兜底，不影响其它事件）: {err}")
            logger.debug(f"[Rsync115Sync] webhook 事件异常堆栈:\n{traceback.format_exc()}")
    plugin_name = "115网盘同步助手"
    plugin_desc = "需依赖 CloudDrive2 (CD2) 将 115 网盘挂载到本地宿主机并映射至 MoviePilot 容器。专为 CD2 挂载 115 打造：支持入库 N 小时冷却后同步、双向对账审计、关键字查找入库重试与手机端交互指令。"
    plugin_icon = "mdi-cloud-sync"
    plugin_version = "1.1.5"
    plugin_author = "HermanWu"

    # rsync 退出码语义见 constants.TOLERATED_EXIT_CODES（含逐码说明）
    _TOLERATED_EXIT_CODES = _TOLERATED_EXIT_CODES

    # 伴生字幕扩展名见 constants.SIDECAR_EXTS（含设计动机说明）
    _SIDECAR_EXTS = _SIDECAR_EXTS

    # ---- 默认参数（与 sync_115.sh 对齐）/ Defaults, aligned with sync_115.sh ----
    # 以下默认值来自 constants.py（模块顶部已导入）。保留为类属性是为了兼容
    # 既有的 self.DEFAULT_* 调用点，并让类自描述其默认行为。
    # Defaults imported from constants.py; kept as class attributes so existing
    # `self.DEFAULT_*` call sites keep working and the class stays self-describing.
    DEFAULT_MEDIA_EXTENSIONS = DEFAULT_MEDIA_EXTENSIONS
    DEFAULT_EXCLUDE_PATTERNS = DEFAULT_EXCLUDE_PATTERNS
    DEFAULT_SIDECAR_COPY_EXTENSIONS = DEFAULT_SIDECAR_COPY_EXTENSIONS
    DEFAULT_RSYNC_TIMEOUT = DEFAULT_RSYNC_TIMEOUT
    DEFAULT_TASK_TIMEOUT = DEFAULT_TASK_TIMEOUT
    DEFAULT_STRM_SUSPECT_REMIND_HOURS = DEFAULT_STRM_SUSPECT_REMIND_HOURS
    DEFAULT_STRM_SUSPECT_REMIND_START_HOUR = DEFAULT_STRM_SUSPECT_REMIND_START_HOUR
    DEFAULT_STRM_SUSPECT_REMIND_END_HOUR = DEFAULT_STRM_SUSPECT_REMIND_END_HOUR

    # 历史默认值与源端扫描参数：迁移逻辑（_migrate_legacy_defaults）与 __init__
    # 都通过 self.* 访问它们。**别名必须保留** —— 直接删掉类属性会让
    # `self._SOURCE_SCAN_ENABLED_DEFAULT` 抛 AttributeError（拆分时实测踩到）。
    # These aliases are load-bearing: __init__ and _migrate_legacy_defaults read them
    # through `self.*`, so removing the class attributes breaks instantiation.
    _LEGACY_DEFAULTS = _LEGACY_DEFAULTS
    _LEGACY_DEFAULTS_ALL = _LEGACY_DEFAULTS_ALL
    # 迁移目标值与「字段 → 实例属性名」的映射。写成表而不是 if 链：
    # 每加一代旧默认值，只需往 constants 的表里加一项，这里不必改。
    _LEGACY_MIGRATION_TARGETS = {
        "media_extensions": DEFAULT_MEDIA_EXTENSIONS,
        "exclude_patterns": DEFAULT_EXCLUDE_PATTERNS,
        "rsync_timeout": DEFAULT_RSYNC_TIMEOUT,
    }
    _LEGACY_MIGRATION_ATTRS = {
        "media_extensions": "_media_extensions",
        "exclude_patterns": "_exclude_patterns",
        "rsync_timeout": "_rsync_timeout",
    }
    # 源端游标扫描的节奏与重叠窗口（见 constants.SOURCE_SCAN_*）。
    _SOURCE_SCAN_CRON_DEFAULT = _SOURCE_SCAN_CRON_DEFAULT
    _SOURCE_SCAN_ENABLED_DEFAULT = _SOURCE_SCAN_ENABLED_DEFAULT
    _SOURCE_SCAN_INTERVAL_LEGACY_DEFAULT = _SOURCE_SCAN_INTERVAL_LEGACY_DEFAULT
    _SOURCE_CURSOR_OVERLAP_SECS = _SOURCE_CURSOR_OVERLAP_SECS


    # ---- 忽略规则：匹配逻辑在 ignore.py，本类只负责持久化 ----
    # 状态（_ignored_rules 列表）留在实例上，模块不持有副本，避免出现两个真相来源。


    # ================= 入库入口一览（改动前必读） =================
    #
    # 本插件现有**两条**入库来源，两者的分工必须保持清晰：
    #
    #   ① 源端游标扫描（主通道，`_scan_source_cursor`）—— **完整性的唯一承担者**。
    #      按文件 mtime 与持久化游标比对，覆盖整理入库、手动入库、外部搬入、
    #      以及插件不可用期间发生的一切。它不依赖宿主事件，因此没有「事件丢失」
    #      这个失效模式。定时 service 驱动，默认 30 分钟一轮。
    #
    #   ② Webhook（`on_webhook_message`，本文件下方）—— 「9KG 专属通道 + 加速器」。
    #      它让文件**早一点**进队列，但**不承担完整性**：即使它整条失效，
    #      主通道仍会在下一轮扫描时把同一个文件捞回来（去重由队列幂等保证）。
    #
    # ⚠️ 历史上这里还有第三条：订阅宿主的整理完成事件
    # （`TransferComplete` / `SubtitleTransferComplete` / `AudioTransferComplete`）。
    # **已于 2026-09-25 整条删除**，理由见本文件顶部「已删除」注释块与
    # DEVELOPMENT §4.0f。删除它没有替代损失：上述四种事件覆盖不到的场景，
    # 主通道本来就覆盖；而主通道覆盖不了的场景（事件永久丢失），它也覆盖不了。
    #
    # ⚠️ 下方 `on_webhook_message` 的装饰器**删掉不会有任何报错**：
    # 表现为「发送端明明推了，手动放进媒体库的文件却要靠扫描才补上」，
    # 日志里连一条 webhook 记录都没有。改动本文件时务必保留。
    #
    # 与整理事件的关键差异（照抄代码前必读）：
    #   · TransferComplete **在** _SNAPSHOT_EVENTS 内 → 走 event.snapshot() 拿类型化快照
    #   · WebhookMessage **不在** _SNAPSHOT_EVENTS 内（只登记了 payload 模型）→
    #     快照拿不到 payload，必须直接读 event_data 的属性（repo 内 watchsync 同写法）
    # 这条差异是实测源码结论（app/runtime/event/contracts.py），不是推测。
    # ================= 注册事件处理器（必须在**本类体内**，理由见下） =================
    #
    # ⚠️ 这两个方法**必须**定义在 `Rsync115Sync` 自己的类体里，**不能**挪进
    # `CommandsMixin` / 任何 Mixin —— 挪进去会让整个功能静默死亡。
    #
    # ## 为什么（实测结论，2026-09-28）
    #
    # 宿主解析事件处理器实例的方式是「按**声明类的类名**查插件」：
    #
    #     # app/runtime/extensions/plugin/manager.py
    #     def resolve_event_handler_instance(self, owner_class):
    #         plugin_id = owner_class.__name__          # ← 用类名字符串
    #         if self._plugins.get(plugin_id) is not owner_class:
    #             return None                            # ← 查不到就放弃投递
    #         plugin = self._running_plugins.get(plugin_id)
    #
    # 而 `handle_command` 曾定义在 `commands.py` 的 `CommandsMixin` 里，于是
    #
    #     owner_class.__name__ == "CommandsMixin"   ≠   "Rsync115Sync"
    #     → resolve 返回 None → invoke_sync 第一行 `if not resolved: return`
    #     → **处理器被静默跳过**：没有异常、没有日志、宿主照样打印
    #       「开始执行…执行完成」（那是它自己的，与插件无关）。
    #
    # 现象就是用户实测的：「发 /rsync_status，日志显示执行完成，但没有任何回复」。
    # 更糟的是**全部** /rsync_* 指令一起失效（它们都由这个方法分发）。
    #
    # 对照：`on_webhook_message` 一直定义在本类里，所以它的 owner_class 是
    # `Rsync115Sync`，解析正常 —— 这也解释了为什么 webhook 入库一直好用、
    # 而命令一直没反应却看不出原因。
    #
    # 仓内其它 V3 插件（bangumicoll / neodbsync / tvfirstwatch / doubansync）
    # 的 PluginAction 处理器**也都定义在各自 `__init__.py` 的插件类里**，
    # 这是宿主的硬性约定，不是风格偏好。
    # The host resolves a handler's plugin instance by `owner_class.__name__`, so a
    # handler declared in a mixin resolves to nothing and is dropped silently.
    # Every other V3 plugin in this repo declares its PluginAction handler on the
    # plugin class itself. Do not move these into a mixin.


    # ---- 目录展开：webhook 发送端最自然的「通知入库」是推一个目录 ----

    # 目录展开的上限。一个 Webhook 报文能带进来的文件数必须有界：发送端若是
    # 「推整个 9KG 根目录」，无上限展开会让一次请求把冷却队列灌进上万个条目
    # （115 侧随之而来的是风控配额被瞬间打满）。超出部分**不静默截断** ——
    # 计数进 truncated，日志里明说少了多少，用户才知道该改成推子目录。
    DIR_EXPAND_LIMIT = 500

    # `all_ext` 映射下单目录同级文件的展开上限（见 _collect_sibling_files）。
    # 与 DIR_EXPAND_LIMIT 同量级但更小：这条路兜的是「一部电影一个目录」，
    # 正常几到几十个文件；几百个说明用户把整库塞进了同一个目录，
    # 那种情况下应该推目录而不是推文件。
    SIBLING_EXPAND_LIMIT = 300


    # ================= 胁持宿主模块方法（webhook_parser） =================


    # ================= 渲染模式与基类抽象方法实现 =================


    # ================= 认领宿主 webhook 解析（必须实现，理由见下） =================
    #
    # ⚠️ 这不是可选优化，是**必须**实现的。宿主的 `webhook_parser` 是「模块方法」，
    # 其契约（app/runtime/extensions/module/contracts.py:1089）为：
    #     aggregation = FIRST_NON_EMPTY   # 取第一个非空结果
    #     plugin_short_circuit = True     # 非空即短路
    #     public_to_plugins = True        # 插件可实现
    # 而调度顺序是**插件优先、宿主殿后**（dispatcher.py:169）。两者相加的语义是：
    #
    #     任何启用的插件只要实现了 webhook_parser 并返回非空结果，
    #     宿主的 Emby / Jellyfin / Plex 解析器就**再也不会被调用**。
    #
    # （已用宿主自己的调度代码复现：插件返回非空 → 第二个 provider 的 call_mode
    #  变为 STOP、不被调用；见 DEVELOPMENT.md 9.11。）
    #
    # 所以不实现它等于赌「别的插件永远不实现这个钩子」。赌输的后果是：宿主的
    # WebhookEventInfo 根本不会被构造 → WebhookMessage 不广播 → 本插件一行日志都没有，
    # 现象与「Emby 回调没配好」完全一致，用户没有任何可自查的线索。
    #
    # ## ⚠️ 认领判据只认「显式收件人」，绝不按 channel 认领
    #
    # 曾经想按配置里的 `webhook_channels`（默认 emby）来认领 —— 那是个严重错误：
    # 宿主的 Emby 解析器产出的 `channel` **就是** `emby`
    # （`emby.py:1082` `WebhookEventInfo(event=..., channel="emby")`）。按它认领会把
    # 宿主本来能正常处理的 Emby 报文抢过来、短路掉宿主解析器，于是健康检查、图片
    # 获取等宿主功能一起失效 —— 而本插件只想要一个路径，代价完全不成比例。
    #
    # 现在的判据是**发送端必须显式声明收件人为本插件**，且只认一个明确的标识：
    #     `source=rsync115sync`（查询串）或 `x-webhook-target: rsync115sync`（请求头）
    # 宿主自己的解析器按 source 去查**新媒体服务器实例**，`rsync115sync` 不是实例名，
    # 因此它们只会返回 None 并继续往下走，不存在「抢错」的可能。
    #
    # 三条全部满足才认领，缺一条都返回 None：
    #   1. 显式收件人标识命中
    #   2. 插件本身已启用且监听入库事件
    #   3. 报文里确实含**本插件映射下的**路径（只凭自报标识就认领会吞掉别人报文）
    #
    # ## ⚠️ 签名与请求体形态
    #
    # 签名必须与宿主调用方式一致（`base.py:514` 以 body/form/args 三个关键词调用）。
    # 参数名不匹配时宿主**不会报错也不会告警**（兼容阶段只诊断不拒绝 provider），
    # 表现为「回调 200、插件收不到」，属最难查的一类。
    #
    # `/api/v1/webhook/` 的 body 是 **`await request.body()` 的原始 bytes**
    # （`app/api/endpoints/webhook.py`），不是解析好的 dict；`form` 拿到的是
    # `await request.form()`。因此这里把三种载体都试一遍：form → body → args。
    # （Emby 走 form、Jellyfin/TrimeMedia 走 body、Plex 走 form —— 各家不一。）
    #
    # ## ⚠️⚠️ 本函数之外还有一种「连这里都到不了」的失败（实测踩坑）
    #
    # 宿主端点在调用 provider 之前就先 `form = await request.form()`。若发送端用
    # `Content-Type: multipart/form-data` 却发**裸 JSON body**（没有 boundary ——
    # 很多 webhook 配置界面的「Content-Type 下拉框」会诱导用户这么选），starlette
    # 会直接抛 `400 Missing boundary in multipart`，请求在**进入本函数之前**就被拒。
    # 此时本插件一行日志都不会有，而宿主日志里只有一条 400、内容为空 ——
    # 用户看到的现象正是「MP 平台能看到请求，但看不到具体信息，插件也没日志」。
    # 这是**发送端配置问题**，插件无法在此函数里兜住（那个 400 发生在 provider 调度
    # 之前，SDK 也没有路由中间件钩子；曾写过一版路由级探测代码，因永远不可达而删除，
    # 详见 DEVELOPMENT §9.16）。能做的只有**可观测**：让这个失败在现象上与「到了但
    # 认领失败」区分开 —— 靠看板的「平台解析入口到达」计数（本函数之外的
    # `_note_webhook_claim_attempt`）始终为 0，即可判定请求没到插件，接着去查
    # Content-Type。
    WEBHOOK_TARGET = "rsync115sync"


    # 收件人标识可出现的载体：查询串、请求头（form 与 body 里也一并找，兼容
    # 把标识写进 JSON 的发送端）。
    _WEBHOOK_TARGET_KEYS = ("source", "target", "channel", "x-webhook-target")


    # ================= Web API 接口 (支撑独立前端页面) =================


    # ================= Webhook 入库运行态 =================
    #
    # 现在只有一条通道：宿主的 `webhook_parser` 契约（认领确认发给本插件的报文）。
    # 自建匿名端点已于 2026-09-22 移除，原因见 DEVELOPMENT §9.18。


    # ================= 健康自检与最近动态（只读） =================


    # ================= 文件台账（SQLite） =================

    # ---- 台账替身不得交给宿主持久化 / must never reach the host's JSON column ----
    _LEDGER_BACKED_ATTRS = (
        "_pending_queue", "_strm_watch", "_strm_suspects", "_strm_gen_requested",
    )


    # 与文件状态有关、已迁到台账的那几个 `save_data` 键。
    # ⚠️ 它们必须在下一次加载前**清掉**，理由见 `_seed_ledger_from_saved` 的说明。
    _LEDGER_OWNED_DATA_KEYS = (
        "pending_queue", "strm_watch", "strm_suspects", "strm_gen_requested",
        # v0.7.0：failed 成为台账状态；旧的 missing/corrupt 数组在迁移后
        # 也不能再留着，否则下一次首启会被当成"新数据"再迁一遍。
        "failed_files", "missing_files", "corrupt_files",
    )


    # ================= Webhook 入库配置 =================
    # 现已**没有任何 webhook 配置项**，这一节只剩说明：
    #   · 自建匿名端点及其四条防护（开关/密钥/路径白名单/IP 白名单）
    #     随端点在 2026-09-22 一并移除 —— 见 DEVELOPMENT §9.18。
    #   · 来源渠道白名单（默认 `emby`）在 2026-09-24 移除 —— 见 §4.0a ③-b：
    #     本插件只认 `source=rsync115sync`，其它来源归平台自己的解析器，
    #     因此不存在「需要用户声明接收哪些渠道」这件事。
    # 保留本注释是为了让「配置页/接口里为什么没有 webhook 项」有据可查。


    # ================= 存量媒体补传（零 API 本地扫描） =================


    # ---- 传输进度 / transfer progress ------------------------------------


