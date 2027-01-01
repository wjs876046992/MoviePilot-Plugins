"""通知与回复通道（NotifyMixin）：_plugin_mtype / _post_reply / _notify_retry_exhausted。

从 CommandsMixin 与主类搬出；状态仍留组合实例。
"""
from __future__ import annotations

from typing import Dict, List, Optional

from app.sdk.events import Event
from app.sdk.logging import logger

from .commands import _message_type_cls
from ..core.constants import MAX_LOGGED_PATHS as _MAX_LOGGED_PATHS


class NotifyMixin:
    """通知/回复方法。"""

    def _notify_retry_exhausted(self, keys: List[str]) -> None:
        """
        达上限告警：一批文件耗尽自动重试预算，通知用户「已停止、需人工处理」。

        只发一次（只在 exhausted 从 NULL → 非 NULL 的转变瞬间触发，由结算的
        `newly_exhausted` 保证）；`notify` 关闭时静默（状态仍已落盘，看板可见）。
        """
        if not self._notify:
            logger.info(f"[Rsync115Sync] 📉 {len(keys)} 个文件耗尽自动重试预算"
                        f"（通知未开启，仅落盘）")
            return
        mtype = self._plugin_mtype()
        listed = "\n".join(f"• {k}" for k in keys[: _MAX_LOGGED_PATHS])
        more = (f"\n（另有 {len(keys) - _MAX_LOGGED_PATHS} 个未列出）"
                if len(keys) > _MAX_LOGGED_PATHS else "")
        text = (
            f"📉 上传失败自动重试已停止\n"
            f"以下 {len(keys)} 个文件连续失败 {self._auto_retry_limit} 次，"
            f"已停止自动重试、等待人工处理：\n{listed}{more}\n\n"
            f"处理方式：看板「对账异常」里点重试（会重新计数），"
            f"或 /rsync_ignore <剧名> 忽略。"
        )
        if mtype is None:
            logger.warning(f"[Rsync115Sync] 宿主 MessageType 不可用，已跳过达上限告警"
                           f"以免广播：{text.replace(chr(10), ' | ')}")
        else:
            self.post_message(mtype=mtype, title="115网盘上传失败", text=text)

    def _notify_torrent_delete_failed(self, pair: str, torrent_name: str,
                                      hash_prefix: str, error: str) -> None:
        """
        种子删除失败通知（同一记录只在首次失败时调用）。

        `notify` 关闭时静默（状态已落盘，看板「最近动态」可见）。文案为纯文本，
        不含 Markdown，聊天与看板都能原样显示。
        """
        if not self._notify:
            logger.info(f"[Rsync115Sync] [{pair}] 种子 {hash_prefix} 删除失败"
                        f"（通知未开启，仅落盘）: {error}")
            return
        mtype = self._plugin_mtype()
        text = (
            f"🧲 中转清理删除种子失败\n"
            f"映射：{pair}\n"
            f"种子：{torrent_name or hash_prefix}（{hash_prefix}）\n"
            f"原因：{error}\n"
            f"源文件清理已照常完成，该种子会在下一轮清理扫描自动重试。"
        )
        if mtype is None:
            logger.warning(f"[Rsync115Sync] 宿主 MessageType 不可用，已跳过种子删除失败通知"
                           f"以免广播：{text.replace(chr(10), ' | ')}")
        else:
            self.post_message(mtype=mtype, title="115网盘同步助手", text=text)

    @staticmethod
    def _plugin_mtype():
        """
        返回插件通知使用的消息类型。

        使用「插件」场景：宿主据此读取系统「通知场景开关」里配置的受众范围，
        默认 admin，即只发给各渠道管理员，而不再广播给全部用户。
        """
        if _message_type_cls() is None:
            return None
        for attr in ("Plugin", "Other"):
            mtype = getattr(_message_type_cls(), attr, None)
            if mtype is not None:
                return mtype
        return None

    def _post_reply(self, event: Optional[Event], text: str,
                    buttons: Optional[List[List[Dict[str, str]]]] = None):
        """
        回复用户主动发起的命令。

        必须使用 userid 参数指定接收者：post_message 的形参名为 userid，
        若误传 user，该字段会被 Message 模型丢弃，导致 userid 为空，
        消息降级为“广播给所有渠道”，每个用户都会收到本条回复。

        `buttons` 与通知共用同一形态（Telegram inline keyboard）：宿主对
        **定向回复**与通知走同一条 Message 通路，`buttons` 照常渲染 ——
        这是 `/rsync_strm list` 能在聊天里直接给操作按钮的基础。
        传入前调用方必须先过 `strm.sanitize_buttons`（64 字节上限会让
        **整条**消息发送失败，不是只丢那个按钮）。
        """
        if not event:
            return
        try:
            data = event.event_data or {}
            self.post_message(
                channel=data.get("channel"),
                userid=data.get("user"),
                title="115网盘同步助手",
                text=text,
                buttons=buttons,
            )
        except Exception as e:
            logger.warning(f"[Rsync115Sync] 命令回复发送失败: {e}")

