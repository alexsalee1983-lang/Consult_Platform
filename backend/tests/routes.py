"""测试用：列出应用的全部路由（方法、完整路径）。

FastAPI 0.141 起 app.routes 里放的是嵌套的 include 对象（_IncludedRouter），没有 path / methods，
直接遍历 app.routes 会一条 /api 路由都拿不到，依赖它的“接口全覆盖”类测试就悄悄变成空跑（#1124 渗透测试 W-01）。
"""
from __future__ import annotations


def all_routes(app) -> list[tuple[str, frozenset[str]]]:
    """[(完整路径, 方法集合)]，递归展开 include 进来的路由器，前缀逐层拼接。"""
    out: list[tuple[str, frozenset[str]]] = []

    def walk(routes, prefix: str) -> None:
        for r in routes:
            inner = getattr(r, "original_router", None)
            if inner is not None:
                walk(inner.routes, prefix + (r.include_context.prefix or ""))
            elif getattr(r, "path", None) is not None:
                out.append((prefix + r.path, frozenset(getattr(r, "methods", None) or ())))

    walk(app.routes, "")
    assert out, "没有取到任何路由，FastAPI 内部结构可能又变了"
    return out


def api_paths(app) -> set[str]:
    return {p for p, _ in all_routes(app) if p.startswith("/api")}
