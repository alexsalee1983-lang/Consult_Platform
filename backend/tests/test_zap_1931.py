"""issue 1931（#1758 ZAP 完整版三轮复核）：中危 Path Traversal 误报、低危 XSS Weakness / Timestamp、info 敏感信息在 URL。

1. GET /api/kb/health/overview 的 product / industry / region 只当筛选值（字典键、等值比较），不拼文件路径；
   规则与配置文件路径固定（knowledge/controls/...），传 ../ 之类的值不读任何额外文件，结果与“不存在的值”一致。
2. GET /api/kb/stats 回 application/json 且带 X-Content-Type-Options: nosniff；前端不用 dangerouslySetInnerHTML。
4. GET /api/projects/{code}/research/points?session= 的 session 是调研场次编号（整数），不是会话凭据，非整数 422。
"""
import builtins
import pathlib
from pathlib import Path

import pytest

from app.main import app

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project

FRONTEND_SRC = Path(__file__).resolve().parents[2] / "frontend" / "src"
EVIL = ["../../etc/passwd", "..%2f..%2fetc", r"..\..\win.ini", "/etc/passwd", "....//....//"]


@pytest.fixture()
def reader():
    c = logged_in_client(app, create_user(("knowledge_expert",)))
    yield c
    c.__exit__(None, None, None)


@pytest.fixture()
def opened(monkeypatch):
    """记下请求期间打开的所有文件路径。"""
    seen: list[str] = []
    real_open, real_path_open = builtins.open, pathlib.Path.open

    def spy_open(file, *a, **kw):  # noqa: ANN001, ANN002, ANN003
        seen.append(str(file))
        return real_open(file, *a, **kw)

    def spy_path_open(self, *a, **kw):  # noqa: ANN001, ANN002, ANN003
        seen.append(str(self))
        return real_path_open(self, *a, **kw)

    monkeypatch.setattr(builtins, "open", spy_open)
    monkeypatch.setattr(pathlib.Path, "open", spy_path_open)
    return seen


def _shape(ov: dict) -> tuple:
    """去掉回显的筛选值（JSON 字符串回显，不是文件内容），只比计算结果。"""
    rows = [{k: v for k, v in r.items() if k not in ("industry", "jurisdiction")} for r in ov["products"]]
    return rows, ov["heat"], ov["writable_rate"], ov["defined_rate"]


@pytest.mark.parametrize("field", ["product", "industry", "region"])
def test_overview_params_are_filters_not_paths(reader, opened, field):
    base = reader.get("/api/kb/health/overview", params={field: "ZZQ"})
    assert base.status_code == 200
    for v in EVIL:
        r = reader.get("/api/kb/health/overview", params={field: v})
        limit = 16 if field != "industry" else 32
        if len(v) > limit:
            assert r.status_code == 422
            continue
        assert r.status_code == 200
        assert _shape(r.json()) == _shape(base.json())          # 与不存在的筛选值同一结果
        assert "root:x:" not in r.text and "[fonts]" not in r.text
    assert not [p for p in opened if "passwd" in p or "win.ini" in p or ".." in p.replace("\\", "/").split("/")]


def test_kb_stats_json_nosniff(reader):
    r = reader.get("/api/kb/stats")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/json")
    assert r.headers["x-content-type-options"] == "nosniff"


def test_frontend_no_dangerously_set_inner_html():
    hits = [str(p) for p in FRONTEND_SRC.rglob("*.js*") if "dangerouslySetInnerHTML" in p.read_text(encoding="utf-8")]
    assert hits == []


def test_points_session_is_int_id_not_credential():
    code = _new_project()
    c = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    try:
        assert c.get(f"/api/projects/{code}/research/points", params={"session": 1}).status_code == 200
        assert c.get(f"/api/projects/{code}/research/points", params={"session": "../../etc"}).status_code == 422
        assert c.get(f"/api/projects/{code}/research/points", params={"session": "abc"}).status_code == 422
    finally:
        c.__exit__(None, None, None)
