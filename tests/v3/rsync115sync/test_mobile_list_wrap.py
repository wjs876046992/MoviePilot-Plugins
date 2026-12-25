"""
移动端列表文件名必须换行完整显示。

看板四个标签（冷却队列、异常清单、待清理、已忽略）里的文件名在窄屏
曾被单行省略截断：剧集文件名通常很长（剧名+季+集+分辨率+来源），
只剩开头几个字，用户无法辨认是哪一集。桌面端保留单行省略，窄屏改为换行。
"""

import re
from pathlib import Path

import pytest


def _page_vue() -> str:
    for parent in Path(__file__).resolve().parents:
        p = parent / "plugins.v3" / "rsync115sync" / "src" / "components" / "Page.vue"
        if p.is_file():
            return p.read_text(encoding="utf-8")
    pytest.skip("Page.vue 未找到")


def _template(src: str) -> str:
    return src[src.find("<template>"):src.rfind("</template>")]


def _css(src: str) -> str:
    return src[src.rfind("</template>"):]


def test_list_titles_use_dedicated_wrapping_class():
    """四个标签里的文件名必须用 .list-row-title，不再用 text-truncate。"""
    body = _template(_page_vue())
    assert "text-truncate" not in body, (
        "列表文件名仍带 text-truncate（Vuetify 带 !important 的 nowrap），窄屏无法换行"
    )

    titles = re.findall(
        r'<div[^>]*class="([^"]*list-row-title[^"]*)"[^>]*>\s*\{\{\s*([^}]+?)\s*\}\}',
        body,
    )
    exprs = {expr.strip() for _, expr in titles}
    expected = {"item.key", "entry.file", "entry.key", "key", "rule.rule"}
    assert expected <= exprs, (
        f"这些列表标题缺少 list-row-title 类：{sorted(expected - exprs)}"
    )

    assert re.search(
        r'<div[^>]*class="[^"]*wrap-anywhere[^"]*"[^>]*>\s*\{\{\s*item\.rel_path\s*\}\}',
        body,
    ), "待清理列表的相对路径必须保留 wrap-anywhere 才能完整换行"


def test_mobile_media_query_allows_full_wrap():
    """窄屏下 .list-row-title 取消省略并允许任意字符换行，内层容器可收缩。"""
    src = _page_vue()
    css = _css(src)

    base = re.search(r"\.list-row-title\s*\{(.*?)\}", css, re.DOTALL)
    assert base, "找不到 .list-row-title 基础规则"
    assert "text-overflow: ellipsis" in base.group(1), "桌面端应保留单行省略"

    media_start = css.find("@media (max-width: 599.98px)")
    assert media_start != -1, "找不到移动端媒体查询"
    media = css[media_start:]

    mobile = re.search(r"\.list-row-title\s*\{(.*?)\}", media, re.DOTALL)
    assert mobile, "移动端媒体查询里缺少 .list-row-title 覆盖规则"
    block = mobile.group(1)
    assert "white-space: normal" in block, "窄屏必须取消 nowrap 才能换行"
    assert "text-overflow: clip" in block, "窄屏必须取消省略号"
    assert "word-break: break-all" in block and "overflow-wrap: anywhere" in block, (
        "路径/剧集名不含空格，必须在任意字符处断行"
    )

    assert re.search(
        r"\.list-row-main\s*>\s*div\s*\{[^}]*min-width:\s*0", media, re.DOTALL
    ), "内层文字容器必须 min-width:0，否则 flex 子项会拒绝收缩"
    assert re.search(
        r"\.list-row-main\s*>\s*div:last-child\s*\{[^}]*flex:\s*1 1 auto", media, re.DOTALL
    ), "内层文字容器必须占满剩余宽度，换行后才不会溢出卡片"
