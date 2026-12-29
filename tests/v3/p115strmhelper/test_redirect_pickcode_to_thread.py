"""302 路径解析移出事件循环的契约测试（无后端可运行）。

两层断言：
1. AST 契约：三个端点必须把同步解析放进 asyncio.to_thread，并且**接收返回值**
   （只写 await 不接返回值会让 resolved_pickcode / error_response 未定义，
   运行时 NameError —— 本测试的第一版就漏掉了这一点）。
2. 桩运行时：把端点函数从源码中抽出、用桩 Api 编译执行，确认真的能把
   解析出的 pickcode 传回 _redirect_url_impl。
"""

import ast
import asyncio
from pathlib import Path

API_PATH = Path(__file__).resolve().parents[3] / "plugins.v3" / "p115strmhelper" / "api.py"

EXPECTED = {"redirect_url_get_path", "redirect_url_post_path", "redirect_url_head_path"}


def _endpoint_nodes():
    tree = ast.parse(API_PATH.read_text(encoding="utf-8"))
    return [
        n for n in ast.walk(tree)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in EXPECTED
    ]


def test_redirect_path_endpoints_offload_pickcode_resolution_to_thread():
    src = API_PATH.read_text(encoding="utf-8")
    assert "import asyncio" in src
    found = set()
    for node in _endpoint_nodes():
        body = ast.unparse(node)
        assert "asyncio.to_thread(" in body, f"{node.name} 未将同步解析放进线程池"
        assert "await " in body
        # 必须存在「二元组解包 = await asyncio.to_thread(...)」的赋值，
        # 否则后续引用的 resolved_pickcode / error_response 是未定义名字。
        assigns = [
            stmt for stmt in ast.walk(node)
            if isinstance(stmt, ast.Assign)
            and isinstance(stmt.value, ast.Await)
            and isinstance(stmt.value.value, ast.Call)
            and ast.unparse(stmt.value.value.func) == "asyncio.to_thread"
        ]
        assert assigns, f"{node.name} 未接收 to_thread 的返回值"
        ok = False
        for stmt in assigns:
            for target in stmt.targets:
                if (
                    isinstance(target, ast.Tuple)
                    and len(target.elts) == 2
                    and {ast.unparse(e) for e in target.elts}
                    == {"resolved_pickcode", "error_response"}
                ):
                    ok = True
        assert ok, f"{node.name} 的返回值必须解包为 (resolved_pickcode, error_response)"
        found.add(node.name)
    assert found == EXPECTED


def _load_endpoint_with_stubs(name):
    node = next(n for n in _endpoint_nodes() if n.name == name)
    node.decorator_list = []
    code = compile(ast.Module(body=[node], type_ignores=[]), "<api-extract>", "exec")

    class _ApiStub:
        @staticmethod
        def _resolve_pickcode_from_args(args, pickcode):
            return "PICKCODE123456789", None

        @staticmethod
        def _create_error_response(msg, status_code=400):
            return "error", msg

        @staticmethod
        async def _redirect_url_impl(request, pickcode, *args, **kwargs):
            return "redirect", pickcode

    ns = {"asyncio": asyncio, "Api": _ApiStub, "Request": object, "Response": object}
    exec(code, ns)
    return ns[name]


def test_redirect_path_endpoints_pass_resolved_pickcode_through():
    for name in sorted(EXPECTED):
        fn = _load_endpoint_with_stubs(name)
        result = asyncio.run(fn(request=None, args="/movies/x.mkv"))
        assert result == ("redirect", "PICKCODE123456789"), (
            f"{name} 未把解析出的 pickcode 传回 302 实现（返回值丢失或未定义）"
        )