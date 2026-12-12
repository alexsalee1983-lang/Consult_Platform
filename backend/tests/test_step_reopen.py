"""issue 1233（54-v4 M.reopen，工序页三态）：已完成的工序页可以“重新打开”——已签署的交付件回到起草（v+1 草稿）。

- 只有项目经理能重新打开，原因必填；签署记录只追加一条 reopen（原因写在记录里），已签版本留存只读；
- 未签署的交付件 409；非成员 404；审计只记原因长度，不记原文。
"""
from __future__ import annotations

import secrets

from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Deliverable, Project, SignOff
from app.seed import DELIVERABLES

from .conftest import create_user, logged_in_client

WHY = "客户书面确认 BG-02 为正式变更，需补一章"


def _project(status: str = "signed") -> tuple[str, tuple, tuple]:
    code = f"RO-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard")
        p.deliverables = [Deliverable(code=f"D{i + 1}", title=t) for i, t in enumerate(DELIVERABLES)]
        db.add(p)
        db.flush()
        d = next(x for x in p.deliverables if x.code == "D4")
        d.status = status
        if status == "signed":
            db.add(SignOff(project_id=p.id, deliverable_id=d.id, action="sign", revision=d.revision, versions={}, actor="pm"))
        db.commit()
    return code, create_user(("consultant",), {code: "manager"}), create_user(("consultant",), {code: "member"})


def test_manager_reopens_signed_deliverable_with_reason():
    code, manager, member = _project()
    url = f"/api/projects/{code}/deliverables/D4/reopen"
    assert logged_in_client(app, member).post(url, json={"reason": WHY}).status_code == 403   # 只有项目经理
    m = logged_in_client(app, manager)
    assert m.post(url, json={"reason": " "}).status_code == 422                                  # 原因必填
    r = m.post(url, json={"reason": WHY})
    assert r.status_code == 200, r.text
    assert (r.json()["code"], r.json()["status"]) == ("D4", "drafting")
    with SessionLocal() as db:
        p = db.scalars(select(Project).where(Project.code == code)).one()
        d = next(x for x in p.deliverables if x.code == "D4")
        assert d.status == "drafting"
        flow = db.scalars(select(SignOff).where(SignOff.deliverable_id == d.id).order_by(SignOff.id)).all()
        assert [s.action for s in flow] == ["sign", "reopen"] and flow[-1].comment == WHY
        a = db.scalars(select(AuditLog).where(AuditLog.action == "deliverable.reopen", AuditLog.project_code == code)).all()
        assert len(a) == 1 and WHY not in str(a[0].detail) and "manual" in str(a[0].detail)   # 审计不记原因原文
    assert m.post(url, json={"reason": WHY}).status_code == 409                                  # 已在起草，不能再开


def test_unsigned_409_and_non_member_404():
    code, manager, _ = _project("drafting")
    url = f"/api/projects/{code}/deliverables/D4/reopen"
    assert logged_in_client(app, manager).post(url, json={"reason": WHY}).status_code == 409
    other = create_user(("consultant",), {})
    assert logged_in_client(app, other).post(url, json={"reason": WHY}).status_code == 404
