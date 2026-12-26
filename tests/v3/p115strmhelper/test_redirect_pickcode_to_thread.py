"""302 路径解析移出事件循环的契约测试（无后端可运行）。"""

import ast
from pathlib import Path

API_PATH = Path(__file__).resolve().parents[3] / "plugins.v3" / "p115strmhelper" / "api.py"


def test_redirect_path_endpoints_offload_pickcode_resolution_to_thread():
    tree = ast.parse(API_PATH.read_text(encoding="utf-8"))
    src = API_PATH.read_text(encoding="utf-8")
    assert "import asyncio" in src
    expected = {"redirect_url_get_path", "redirect_url_post_path", "redirect_url_head_path"}
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in expected:
            body = ast.unparse(node)
            assert "asyncio.to_thread(" in body, f"{node.name} 未将同步解析放进线程池"
            assert "await " in body
            found.add(node.name)
    assert found == expected
