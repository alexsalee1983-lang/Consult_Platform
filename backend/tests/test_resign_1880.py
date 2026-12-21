"""六期 issue 1880（总成附录 C 动作表、F.10 AC-docs-07）：交付件总表“补签”。

已签且有章被标“需更新”的交付件：项目详情的交付件带 stale 与 allowed_actions（resign 限签署人 = 项目经理）；
签署人补签后记签署记录（action=resign）、清“需更新”标记；非签署人 403，未签或无“需更新”409，签署不可代理。
"""
import secrets

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal, utcnow
from app.main import app
from app.models import AuditLog, Deliverable, DeliverableSection, Project, SignOff

from .conftest import create_user, logged_in_client


def _project() -> str:
    code = f"RS-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard")
        d4 = Deliverable(code="D4", title="差距分析报告", status="signed", revision=1)
        d4.sections = [DeliverableSection(seq=1, title="现状概述", current_version=1, created_by="x",
                                          stale_reason="范围变更纳入", stale_at=utcnow())]
        d5 = Deliverable(code="D5", title="整改建议", status="signed", revision=1)
        d5.sections = [DeliverableSection(seq=1, title="建议", current_version=1, created_by="x")]
        d6 = Deliverable(code="D6", title="路线图", status="drafting", revision=1)
        d6.sections = [DeliverableSection(seq=1, title="路线", current_version=1, created_by="x",
                                          stale_reason="范围变更纳入", stale_at=utcnow())]
        p.deliverables = [d4, d5, d6]
        db.add(p)
        db.commit()
    return code


@pytest.fixture()
def team():
    code = _project()
    users = [create_user(("consultant",), {code: role}) for role in ("manager", "member")]
    clients = [logged_in_client(app, u) for u in users]
    yield code, *clients
    for c in clients:
        c.__exit__(None, None, None)


def _rows(c, code: str) -> dict:
    r = c.get(f"/api/projects/{code}")
    assert r.status_code == 200, r.text
    return {d["code"]: d for d in r.json()["deliverables"]}


def test_ac_docs_07_list_marks_resign_for_signer_only(team):
    code, pm, member = team
    rows = _rows(pm, code)
    assert rows["D4"]["stale"] is True and rows["D4"]["allowed_actions"] == ["resign"]
    assert rows["D5"]["stale"] is False and rows["D5"]["allowed_actions"] == []      # 已签无需更新
    assert rows["D6"]["stale"] is True and rows["D6"]["allowed_actions"] == []       # 未签
    m = _rows(member, code)["D4"]
    assert m["stale"] is True and m["allowed_actions"] == [] and "签署人" in m["blocked_reason"]


def test_resign_by_signer_clears_stale_and_records(team):
    code, pm, member = team
    url = f"/api/projects/{code}/deliverables/%s/signoff/resign"
    assert member.post(url % "D4", json={"comment": ""}).status_code == 403
    assert pm.post(url % "D5", json={}).status_code == 409
    assert pm.post(url % "D6", json={}).status_code == 409
    assert pm.post(url % "D4", json={}, headers={"X-Proxy-For": "someone"}).status_code == 403   # 签署不可代理
    r = pm.post(url % "D4", json={"comment": "范围变更不影响本件结论"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "signed"
    rows = _rows(pm, code)
    assert rows["D4"]["stale"] is False and rows["D4"]["allowed_actions"] == []
    assert pm.post(url % "D4", json={}).status_code == 409
    with SessionLocal() as db:
        d = db.scalar(select(Deliverable).join(Project).where(Project.code == code, Deliverable.code == "D4"))
        assert d.status == "signed" and all(not s.stale_reason and s.stale_at is None for s in d.sections)
        assert [s.action for s in db.scalars(select(SignOff).where(SignOff.deliverable_id == d.id))] == ["resign"]
        acts = [(a.action, a.result) for a in db.scalars(select(AuditLog).where(AuditLog.project_code == code))]
    assert ("deliverable.resign", "allowed") in acts and ("deliverable.resign", "denied") in acts
