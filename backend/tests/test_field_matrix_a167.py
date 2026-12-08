"""六期 A167：项目主数据按字段可改矩阵（54-v4 设置 › 团队与转交）。虚拟客户，项目用 _new_project 现建。"""
import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Meeting, Project

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project


@pytest.fixture()
def proj():
    code = _new_project()
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    pm = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    return code, member, pm


def _fields(c, code: str) -> dict:
    r = c.get(f"/api/projects/{code}/field-matrix")
    assert r.status_code == 200, r.text
    return {f["key"]: f for f in r.json()["fields"]}


def test_matrix_lists_modes_per_field(proj):
    code, member, pm = proj
    f = _fields(pm, code)
    for k in ("code", "client", "contract", "tier", "scope"):
        assert f[k]["mode"] == "change" and "变更登记" in f[k]["rule"]
        assert f[k]["can_edit"] is False
    assert f["signed"]["mode"] == "locked"
    assert f["meetings"]["mode"] == "edit" and "已开的会只读" in f["meetings"]["rule"]
    assert f["tier"]["current"] in ("标准数据档", "严格档")
    assert f["next_milestone"]["can_edit"] is True
    assert "升严格档另需客户书面同意" in f["tier"]["rule"]
    # 普通成员能看，不能改
    assert _fields(member, code)["next_milestone"]["can_edit"] is False


def test_matrix_counts_open_and_held_meetings(proj):
    code, _, pm = proj
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add_all([Meeting(project_id=p.id, kind="kickoff", status="confirmed", created_by="t"),
                    Meeting(project_id=p.id, kind="review", status="open", created_by="t")])
        db.commit()
    assert _fields(pm, code)["meetings"]["current"] == "未开 1 · 已开 1"


@pytest.mark.parametrize("field,value", [("code", "BANK-Z"), ("tier", "strict"), ("scope", "加组织"),
                                         ("contract", "100"), ("client", "某行"), ("signed", "x")])
def test_locked_fields_rejected_via_change_register(proj, field, value):
    code, _, pm = proj
    r = pm.patch(f"/api/projects/{code}", json={field: value})
    assert r.status_code == 409 and "变更登记" in r.json()["detail"]
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert p is not None                      # 代号没被改
        log = db.scalars(select(AuditLog).where(AuditLog.action == "project.field_edit",
                                                AuditLog.project_code == code)).all()[-1]
        assert log.result == "blocked" and value not in str(log.detail)   # 审计不记取值


def test_mixed_patch_rejected_as_a_whole(proj):
    code, _, pm = proj
    r = pm.patch(f"/api/projects/{code}", json={"next_milestone": "启动会", "tier": "strict"})
    assert r.status_code == 409
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert p.next_milestone != "启动会" and p.tier == "standard"


def test_manager_edits_editable_field_member_403(proj):
    code, member, pm = proj
    assert member.patch(f"/api/projects/{code}", json={"next_milestone": "启动会 12-16"}).status_code == 403
    r = pm.patch(f"/api/projects/{code}", json={"next_milestone": "启动会 12-16"})
    assert r.status_code == 200, r.text
    assert r.json()["next_milestone"] == "启动会 12-16"
    assert _fields(pm, code)["next_milestone"]["current"] == "启动会 12-16"


def test_edit_fields_elsewhere_and_unknown_422(proj):
    code, _, pm = proj
    assert pm.patch(f"/api/projects/{code}", json={"members": "x"}).status_code == 422
    assert pm.patch(f"/api/projects/{code}", json={"nope": "x"}).status_code == 422
    assert pm.patch(f"/api/projects/{code}", json={}).status_code == 422
    assert pm.patch(f"/api/projects/{code}", json={"next_milestone": "x" * 200}).status_code == 422


def test_guard_blocks_confidential_value(proj):
    code, _, pm = proj
    r = pm.patch(f"/api/projects/{code}", json={"next_milestone": "password=P@ssw0rd!"})
    assert r.status_code == 422 and "机密级" in r.json()["detail"]


def test_non_member_404(proj):
    code, _, _ = proj
    outsider = logged_in_client(app, create_user(("consultant",), {}))
    assert outsider.get(f"/api/projects/{code}/field-matrix").status_code == 404
    assert outsider.patch(f"/api/projects/{code}", json={"next_milestone": "x"}).status_code == 404
