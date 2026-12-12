"""六期 #1237 G2 第 8 条：法定须保留的工作底稿例外（告知模板第 X.3.4 条）。

项目经理或咨询业务负责人（须为项目成员）标注交付件为法定须保留并写法规依据；删除项目资料时该交付件及其
章节、版本保留（继续按保密义务保护），其余照常删除；审计不记依据原文。"""
import json
import secrets

import pytest
from sqlalchemy import select

from app.cli import main as cli_main
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Deliverable, Project
from app.models.deliverable import DeliverableSection, SectionVersion
from app.project import deletion

from .conftest import create_user, logged_in_client

BASIS = "《会计师事务所执业质量控制准则》工作底稿保存期限"
OUTLINE = {"titles": ["现状", "差距"]}
SECTION = {"body": "法定保留测试正文：交接班记录为纸质。"}


@pytest.fixture()
def proj():
    pm = create_user(("consultant",))
    code = f"SH-{secrets.token_hex(3).upper()}"
    assert cli_main(["create-project", "--code", code, "--tier", "standard", "--manager", pm[0]]) == 0
    member = create_user(("consultant",), {code: "member"})
    lead = create_user(("project_lead",), {code: "member"})
    outsider = create_user(("project_lead",))
    clients = [logged_in_client(app, u) for u in (pm, member, lead, outsider)]
    yield code, *clients
    for c in clients:
        c.__exit__(None, None, None)


def _url(code: str, dcode: str) -> str:
    return f"/api/projects/{code}/deliverables/{dcode}/statutory-hold"


def test_statutory_hold_permissions_and_validation(proj):
    code, pm, member, lead, outsider = proj
    assert outsider.post(_url(code, "D7"), json={"hold": True, "basis": BASIS}).status_code == 404   # 非成员
    assert member.post(_url(code, "D7"), json={"hold": True, "basis": BASIS}).status_code == 403    # 普通成员
    assert pm.post(_url(code, "D7"), json={"hold": True, "basis": "  "}).status_code == 422         # 缺依据
    assert pm.post(_url(code, "D7"), json={"hold": True}).status_code == 422
    assert pm.post(_url(code, "D7"), json={"hold": True, "basis": "依" * 201}).status_code == 422
    assert pm.post(_url(code, "D7"), json={"hold": True, "basis": "管理员口令为 Passw0rd!2026"}).status_code == 422
    assert pm.post(_url(code, "D99"), json={"hold": True, "basis": BASIS}).status_code == 404
    assert pm.get(f"/api/projects/{code}/deliverables/D7").json()["statutory_hold"] is False

    r = pm.post(_url(code, "D7"), json={"hold": True, "basis": BASIS})
    assert r.status_code == 200, r.text
    assert r.json()["statutory_hold"] is True and r.json()["statutory_basis"] == BASIS
    d = pm.get(f"/api/projects/{code}/deliverables/D7").json()
    assert d["statutory_hold"] is True and d["statutory_basis"] == BASIS
    r = lead.post(_url(code, "D7"), json={"hold": False, "basis": ""})                              # 咨询业务负责人
    assert r.status_code == 200 and r.json()["statutory_hold"] is False and r.json()["statutory_basis"] == ""

    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                 AuditLog.action == "project.statutory_hold")
                          .order_by(AuditLog.id)).all()
    assert {a.result for a in logs} >= {"allowed", "denied"}
    assert all(BASIS not in (a.detail or "") for a in logs)
    ok = [json.loads(a.detail) for a in logs if a.result == "allowed"]
    assert ok[0]["deliverable"] == "D7" and ok[0]["basis_len"] == len(BASIS) and ok[0]["basis_sha"]


def test_purge_keeps_statutory_deliverable(proj):
    code, pm, *_ = proj
    for dcode in ("D7", "D6"):
        assert pm.put(f"/api/projects/{code}/deliverables/{dcode}/outline", json=OUTLINE).status_code == 200
        assert pm.put(f"/api/projects/{code}/deliverables/{dcode}/sections/1", json=SECTION).status_code == 201
    assert pm.post(_url(code, "D7"), json={"hold": True, "basis": BASIS}).status_code == 200
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        counts = deletion.purge(db, p)
        db.commit()
        assert counts["statutory_kept"] == 1
        left = db.scalars(select(Deliverable).where(Deliverable.project_id == p.id)).all()
        assert [d.code for d in left] == ["D7"] and left[0].statutory_hold
        secs = db.scalars(select(DeliverableSection).where(DeliverableSection.deliverable_id == left[0].id)).all()
        assert len(secs) == 2
        vers = db.scalars(select(SectionVersion).where(SectionVersion.section_id.in_([s.id for s in secs]))).all()
        assert len(vers) == 1 and "交接班" in vers[0].body
        assert counts["deliverables"] >= 1 and counts["section_versions"] == 1      # D6 及其他照常删除
        assert any("法定须保留工作底稿" in x for x in deletion.KEPT)
