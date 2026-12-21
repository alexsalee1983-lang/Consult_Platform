"""六期 issue 1949：路由权限三方对账（前端路由与菜单 ↔ 后端 PROTECTED ↔ 权限矩阵）的后端一侧。

红线 6：非项目成员看不到项目（返回 404）。逐条扫描全部 /api/projects/{code}/... 接口（新增接口自动纳入），
非成员访问一个存在的项目，状态码必须与访问不存在的项目完全一致且不成功，响应体（把项目代号换掉后）也必须一样——
否则就能借状态码或响应差异探出项目是否存在。
"""
import re

import pytest

from app.core.permissions import CONSULTANT
from app.main import app

from .conftest import create_user, logged_in_client
from .routes import all_routes

PROJECT = "BANK-A"
GHOST = "NOPE-1949"
_PARAM = re.compile(r"\{([^}]+)\}")


def _fill(path: str, code: str) -> str:
    return _PARAM.sub(lambda m: code if m.group(1) == "code" else ("D1" if m.group(1) == "dcode" else "1"), path)


PROJECT_ROUTES = sorted(
    (method, path)
    for path, methods in all_routes(app)
    if path.startswith("/api/projects/{code}")
    for method in methods - {"HEAD", "OPTIONS"}
)


def test_project_routes_collected():
    assert len(PROJECT_ROUTES) > 50, "没扫到项目接口，路由展开方式可能变了"


@pytest.fixture(scope="module")
def outsider():
    c = logged_in_client(app, create_user((CONSULTANT,), {"MFG-C": "member"}))
    yield c
    c.__exit__(None, None, None)


@pytest.mark.parametrize(("method", "path"), PROJECT_ROUTES, ids=[f"{m} {p}" for m, p in PROJECT_ROUTES])
def test_outsider_cannot_tell_project_exists(outsider, method, path):
    real = outsider.request(method, _fill(path, PROJECT), json={})
    ghost = outsider.request(method, _fill(path, GHOST), json={})
    assert real.status_code >= 400, f"非成员 {method} {path} 竟然 {real.status_code}"
    assert real.status_code == ghost.status_code, f"{method} {path}：存在项目 {real.status_code}，不存在项目 {ghost.status_code}"
    assert real.text.replace(PROJECT, GHOST) == ghost.text, f"{method} {path}：响应体随项目是否存在而不同"


# ---- 三方对账：前端调用 ↔ 后端路由 ↔ PROTECTED ↔ 权限矩阵 ----

def _audit():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("route_audit", Path(__file__).resolve().parents[2] / "scripts" / "route_audit.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_TAIL = re.compile(r"\$\{[^}]*$")   # 正则在空白处截断的 `${条件 ? "x" : ""}` 后缀：开新段的当通配，贴在段尾的去掉


def _front_paths() -> list[tuple[str, str]]:
    from pathlib import Path

    mod, src = _audit(), Path(__file__).resolve().parents[2] / "frontend" / "src"
    out = []
    for f in sorted(src.rglob("*.js*")):
        if ".test." in f.name or f.suffix not in (".js", ".jsx"):
            continue
        for m in mod._PATH.finditer(f.read_text(encoding="utf-8")):
            raw = m.group(1)
            p = _TAIL.sub(lambda t: "{x}" if raw[t.start() - 1] == "/" else "", raw)
            if p.rstrip("/") != "/api":   # 只写了前缀 "/api/" 的（离线队列按前缀判断）不是接口
                out.append((f.name, p))
    return out


def _routes():
    mod = _audit()
    return mod, [mod._segments(p) for p, _ in all_routes(app) if p.startswith("/api")]


def test_every_frontend_api_call_has_a_backend_route():
    """前端调了后端没有的接口，点了只会 404；路由删了或改名时这里先红。"""
    mod, back = _routes()
    calls = _front_paths()
    assert len(calls) > 100
    dangling = [f"{f}: {p}" for f, p in calls if not any(mod._same(mod._segments(p), b) for b in back)]
    assert dangling == []


def test_protected_and_matrix_only_list_real_routes():
    """PROTECTED、权限矩阵里的路径都得是现有路由（全 404 的“已下线接口”行除外），免得测的是早已不存在的地址、对账形同虚设。"""
    from .test_auth import PROTECTED
    from .test_permissions import MATRIX

    mod, back = _routes()
    known = lambda p: any(mod._same(mod._segments(p), b) for b in back)  # noqa: E731
    assert [p for _, p in PROTECTED if not known(p)] == []
    stale = [f"{m} {p}" for (m, p, _), exp in MATRIX if not known(p) and set(exp) != {404}]
    assert stale == []


def test_matrix_covers_project_visibility_for_core_project_pages():
    """项目栏、驾驶舱、交付管理等核心项目页所用的接口在权限矩阵里逐格断言了“成员 200、非成员 404”。"""
    from .test_permissions import COLUMNS, MATRIX

    rows = {(m, p.split("?")[0]): dict(zip(COLUMNS, exp)) for (m, p, _), exp in MATRIX}
    for path in ("/api/projects/BANK-A", "/api/projects/BANK-A/cockpit", "/api/projects/BANK-A/panorama",
                 "/api/projects/BANK-A/node-states", "/api/projects/BANK-A/timeline"):
        row = rows.get(("GET", path))
        assert row and row["member"] == 200 and row["outsider"] == 404, path
