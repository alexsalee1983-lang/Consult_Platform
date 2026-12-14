"""六期 A189：前后端权限对拍（后端这一半）。

frontend/src/visibilityApi.json 每个页面键写明前端可见角色和对应接口：可见角色不得 403，
不可见角色必须 403（wider 列出的后端放宽角色除外，表里须写理由）。前端 visibilityApi.test.js 用同一张表核对 visibility.js。
改 visibility.js 或接口权限时两边一起改这张表。只用虚拟账号。
"""
import json
from pathlib import Path

import pytest

from app.main import app

from .conftest import create_user, logged_in_client

TABLE = json.loads((Path(__file__).resolve().parents[2] / "frontend/src/visibilityApi.json").read_text(encoding="utf-8"))["pages"]
ROLES = ["consultant", "project_lead", "knowledge_expert", "knowledge_admin", "sys_admin", "security_auditor"]


@pytest.fixture(scope="module")
def clients():
    cs = {r: logged_in_client(app, create_user(roles=(r,))) for r in ROLES}
    yield cs
    for c in cs.values():
        c.close()


@pytest.mark.parametrize("key", sorted(TABLE))
def test_frontend_visibility_matches_backend(clients, key: str) -> None:
    page = TABLE[key]
    for role in ROLES:
        code = clients[role].get(page["api"]).status_code
        if role in page["roles"]:
            assert code != 403, f"{key}：前端给 {role} 入口，后端 {page['api']} 却 403"
        elif role in page.get("wider", []):
            assert page.get("理由"), f"{key}：后端对 {role} 放宽须写理由"
        elif role in page.get("report", []):
            assert code == 403, f"{key}：{role} 只报告，列表接口应 403"
        else:
            assert code == 403, f"{key}：前端不给 {role} 入口，后端 {page['api']} 却返回 {code}"


def test_poison_report_open_to_expert(clients) -> None:
    # 专家在投毒处置页签只报告：报告接口不 403（条目不存在时 404/422 都算放行）
    r = clients["knowledge_expert"].post("/api/kb/poison/report", json={"doc_id": "GOV-0001", "note": "x"})
    assert r.status_code != 403
