"""#2236（总成 6.2 第 4 条）：健康总览点格按角色收窄。顾问（含项目经理）只看状态、受影响章节与原因计数；
知识专家、知识管理员、业务负责人拿完整格。只用虚拟账号与仓库内虚拟槽位。"""
import pytest

from app.core.db import SessionLocal
from app.kb import reconcile as rc
from app.main import app

from .conftest import create_user, logged_in_client

URL = "/api/kb/health/cell?product=SOC&domain=GOV"
TRIMMED = {"product", "domain", "domain_name", "rules_version", "state", "scope", "chapters", "reasons", "note"}
HIDDEN = ("slots", "basis", "todo", "fill", "other_scopes", "contexts", "layers", "platform_filling")


def test_consultant_gets_trimmed_cell() -> None:
    with logged_in_client(app, create_user(("consultant",))) as c:
        r = c.get(URL)
    assert r.status_code == 200
    body = r.json()
    assert set(body) == TRIMMED
    assert {"state", "chapters", "reasons"} <= set(body)
    assert not any(k in body for k in HIDDEN)
    assert all(isinstance(ch, str) for ch in body["chapters"])                # 只有章节名
    assert all(isinstance(v, int) for v in body["reasons"].values())         # 只有计数


def test_consultant_response_has_no_clause_or_slot_titles() -> None:
    with SessionLocal() as db:
        full = rc.cell(db, "SOC", "GOV")
    assert full is not None
    with logged_in_client(app, create_user(("consultant",))) as c:
        text = c.get(URL).text
    titles = {s["title"] for s in full["slots"]} - set(full["chapters"])
    clauses = {x["clause"] for x in (full["basis"] or {}).get("items", [])}
    for t in titles | clauses:
        assert t and t not in text, t


@pytest.mark.parametrize("roles", [("knowledge_expert",), ("knowledge_admin",), ("project_lead",)])
def test_full_cell_for_knowledge_roles_and_lead(roles) -> None:
    with SessionLocal() as db:
        full = rc.cell(db, "SOC", "GOV")
    with logged_in_client(app, create_user(roles)) as c:
        r = c.get(URL)
    assert r.status_code == 200 and r.json() == full


def test_status_codes_unchanged() -> None:
    with logged_in_client(app, create_user(("consultant",))) as c:
        assert c.get("/api/kb/health/cell?product=NOPE&domain=GOV").status_code == 404
    for roles in (("sys_admin",), ("security_auditor",)):
        with logged_in_client(app, create_user(roles)) as c:
            assert c.get(URL).status_code == 403
