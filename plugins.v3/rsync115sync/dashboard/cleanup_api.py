"""待清理 API（CleanupApiMixin）：待清理清单（只读）。

从主类搬出；状态仍留组合实例。
"""
from __future__ import annotations

from app.sdk.logging import logger


class CleanupApiMixin:
    """待清理 API。"""

    def _api_get_pending_cleanup(self, page: int = 1, page_size: int = 0):
        """
        待清理列表：实时推导、只读、服务端分页。

        Pending-cleanup list: derived live from the source tree and existing
        `.strm` files, read-only, paginated on the server.

        不写台账、不落盘、不加入 5 秒状态轮询；只在用户进入「待清理」标签或
        手动刷新时请求。`page_size<=0` 时返回全部条目（与 `/items` 的旧行为一致）。
        """
        try:
            items = self._collect_pending_cleanup_items()
        except Exception as e:
            logger.warning(f"[Rsync115Sync] 待清理列表计算失败: {e}")
            return {"success": False, "message": "待清理列表计算失败，请查看插件日志"}
        return {"success": True,
                "data": self._paginate_items(items, len(items), page, page_size)}
