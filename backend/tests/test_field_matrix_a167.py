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
    assert f["tier"]["current"] in ("标准保护", "严格保护")
    assert f["next_milestone"]["can_edit"] is True
    assert "升严格保护另需客户书面同意" in f["tier"]["rule"]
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


# ---- 已开的会只读，纪要只能追加更正（不改原确认项，追加一条“追加更正”记录） ----

def _confirmed_kickoff(code: str, member, pm) -> dict:
    m = member.post(f"/api/projects/{code}/meetings", json={"kind": "kickoff"}).json()
    for i in m["items"]:
        assert member.post(f"/api/projects/{code}/meetings/{m['id']}/items/{i['id']}",
                           json={"result": "confirm"}).status_code == 200
    assert pm.post(f"/api/projects/{code}/meetings/{m['id']}/confirm").status_code == 200
    return member.get(f"/api/projects/{code}/meetings/{m['id']}").json()


def test_confirmed_meeting_only_accepts_appended_correction(proj):
    code, member, pm = proj
    m = _confirmed_kickoff(code, member, pm)
    first = m["items"][0]
    before = {i["id"]: (i["result"], i["value"]) for i in m["items"]}
    # 已开的会：原确认项不能改
    r = member.post(f"/api/projects/{code}/meetings/{m['id']}/items/{first['id']}", json={"result": "pending"})
    assert r.status_code == 409
    # 只能追加更正
    r = member.post(f"/api/projects/{code}/meetings/{m['id']}/corrections",
                    json={"item_id": first["id"], "text": "开工日更正为下周一（虚拟）"})
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["category_name"] == "追加更正" and c["result"] == "correction" and first["label"] in c["label"]
    after = member.get(f"/api/projects/{code}/meetings/{m['id']}").json()
    assert {i["id"]: (i["result"], i["value"]) for i in after["items"] if i["id"] in before} == before
    assert sum(1 for i in after["items"] if i["category_name"] == "追加更正") == 1
    with SessionLocal() as db:
        log = db.scalars(select(AuditLog).where(AuditLog.action == "meeting.correction")).all()[-1]
        assert "开工日" not in str(log.detail)


def test_correction_rules(proj):
    code, member, pm = proj
    open_m = member.post(f"/api/projects/{code}/meetings", json={"kind": "kickoff"}).json()
    # 未开完的会直接改确认项，不追加更正
    r = member.post(f"/api/projects/{code}/meetings/{open_m['id']}/corrections", json={"text": "x"})
    assert r.status_code == 409
    for i in open_m["items"]:
        member.post(f"/api/projects/{code}/meetings/{open_m['id']}/items/{i['id']}", json={"result": "confirm"})
    pm.post(f"/api/projects/{code}/meetings/{open_m['id']}/confirm")
    url = f"/api/projects/{code}/meetings/{open_m['id']}/corrections"
    assert member.post(url, json={"text": "  "}).status_code == 422
    assert member.post(url, json={"text": "补充", "item_id": 999999}).status_code == 404
    assert member.post(url, json={"text": "管理口令 password=Abc12345!"}).status_code == 422
    # 不挂在某一项上的整体更正也可以
    assert member.post(url, json={"text": "纪要补一句：下次例会改周三（虚拟）"}).status_code == 201
    outsider = logged_in_client(app, create_user(("consultant",), {}))
    assert outsider.post(url, json={"text": "x"}).status_code == 404
