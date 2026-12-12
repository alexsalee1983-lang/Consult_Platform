"""六期 A167：客户关键人（54-v4 设置 › 团队与转交）。联系方式、角色可改；已出现在签回文件里的人不删、不改名，
只标离任 / 换人；授权书签字人改名只能经变更登记。虚拟客户，姓名只用占位符。"""
import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project


@pytest.fixture()
def proj():
    code = _new_project()
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    pm = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    return code, member, pm


def _url(code: str, kid: int | None = None, tail: str = "") -> str:
    u = f"/api/projects/{code}/key-persons"
    return u + (f"/{kid}" if kid is not None else "") + tail


def _add(c, code: str, **kw) -> dict:
    body = {"name": "【姓名1】", "role": "科技部总经理（牵头）", "contact": "010-****-1201"} | kw
    r = c.post(_url(code), json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_manager_adds_and_edits_contact_and_role(proj):
    code, member, pm = proj
    k = _add(pm, code)
    assert k["status"] == "active" and k["version"] == 1 and k["can_delete"] is True and k["can_rename"] is True
    r = pm.patch(_url(code, k["id"]), json={"contact": "010-****-1202", "role": "分管副行长（决策）"})
    assert r.status_code == 200, r.text
    assert r.json()["contact"] == "010-****-1202" and r.json()["version"] == 2
    # 成员能看，不能改
    rows = member.get(_url(code)).json()
    assert [x["id"] for x in rows["persons"]] == [k["id"]] and rows["manager"] is False
    assert member.post(_url(code), json={"name": "【姓名2】", "role": "参与"}).status_code == 403
    assert member.patch(_url(code, k["id"]), json={"contact": "x"}).status_code == 403
    assert member.delete(_url(code, k["id"])).status_code == 403


def test_unsigned_person_can_be_renamed_and_deleted(proj):
    code, _, pm = proj
    k = _add(pm, code)
    assert pm.patch(_url(code, k["id"]), json={"name": "【姓名9】"}).json()["name"] == "【姓名9】"
    assert pm.delete(_url(code, k["id"])).status_code == 204
    assert pm.get(_url(code)).json()["persons"] == []


def test_signed_person_no_delete_no_rename_only_leave_or_replace(proj):
    code, _, pm = proj
    k = _add(pm, code)
    r = pm.patch(_url(code, k["id"]), json={"signed": True})
    assert r.status_code == 200 and r.json()["signed"] is True and r.json()["can_delete"] is False
    # 签回过：不能撤销标记、不能改名、不能删
    assert pm.patch(_url(code, k["id"]), json={"signed": False}).status_code == 409
    r = pm.patch(_url(code, k["id"]), json={"name": "【姓名9】"})
    assert r.status_code == 409 and "离任" in r.json()["detail"]
    assert pm.delete(_url(code, k["id"])).status_code == 409
    # 联系方式、角色仍可改
    assert pm.patch(_url(code, k["id"]), json={"contact": "010-****-1299"}).status_code == 200
    # 换人：原人标离任，新人一行，指向关系留痕
    r = pm.post(_url(code, k["id"], "/leave"), json={"replacement": {"name": "【姓名5】", "role": "科技部总经理（牵头）"}})
    assert r.status_code == 200, r.text
    rows = {x["id"]: x for x in pm.get(_url(code)).json()["persons"]}
    old = rows[k["id"]]
    assert old["status"] == "left" and old["replaced_by"] in rows and rows[old["replaced_by"]]["name"] == "【姓名5】"
    # 离任的人只读
    assert pm.patch(_url(code, k["id"]), json={"contact": "x"}).status_code == 409
    assert pm.post(_url(code, k["id"], "/leave"), json={}).status_code == 409


def test_leave_without_replacement(proj):
    code, _, pm = proj
    k = _add(pm, code, signed=True)
    r = pm.post(_url(code, k["id"], "/leave"), json={})
    assert r.status_code == 200 and r.json()["status"] == "left" and r.json()["replaced_by"] is None


def test_authorization_signer_name_only_via_change_register(proj):
    code, _, pm = proj
    k = _add(pm, code, signer=True)
    assert k["can_rename"] is False and k["can_delete"] is False
    r = pm.patch(_url(code, k["id"]), json={"name": "【姓名7】"})
    assert r.status_code == 409 and "变更登记" in r.json()["detail"]
    assert pm.patch(_url(code, k["id"]), json={"signer": False}).status_code == 409
    assert pm.post(_url(code, k["id"], "/leave"), json={}).status_code == 409
    assert pm.delete(_url(code, k["id"])).status_code == 409
    assert pm.patch(_url(code, k["id"]), json={"role": "分管副行长（决策）"}).status_code == 200


def test_validation_guard_and_audit_without_values(proj):
    code, _, pm = proj
    assert pm.post(_url(code), json={"name": " ", "role": "参与"}).status_code == 422
    assert pm.post(_url(code), json={"name": "x" * 65, "role": "参与"}).status_code == 422
    r = pm.post(_url(code), json={"name": "【姓名3】", "role": "参与", "contact": "password=P@ssw0rd!"})
    assert r.status_code == 422 and "机密级" in r.json()["detail"]
    k = _add(pm, code)
    assert pm.patch(_url(code, k["id"]), json={"nope": 1}).status_code == 422
    assert pm.patch(_url(code, k["id"]), json={}).status_code == 422
    assert pm.patch(_url(code, 999999), json={"role": "x"}).status_code == 404
    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.action == "project.key_person",
                                                 AuditLog.project_code == code)).all()
        assert logs and all("姓名" not in str(x.detail) and "010-" not in str(x.detail) for x in logs)


def test_other_project_person_is_404(proj):
    code, _, pm = proj
    k = _add(pm, code)
    other = _new_project()
    pm2 = logged_in_client(app, create_user(("consultant",), {other: "manager"}))
    assert pm2.patch(_url(other, k["id"]), json={"role": "x"}).status_code == 404


def test_non_member_404(proj):
    code, _, pm = proj
    k = _add(pm, code)
    outsider = logged_in_client(app, create_user(("consultant",), {}))
    assert outsider.get(_url(code)).status_code == 404
    assert outsider.patch(_url(code, k["id"]), json={"role": "x"}).status_code == 404


def test_field_matrix_lists_key_persons_row(proj):
    code, _, pm = proj
    _add(pm, code)
    f = {x["key"]: x for x in pm.get(f"/api/projects/{code}/field-matrix").json()["fields"]}
    assert f["key_persons"]["mode"] == "edit" and "离任" in f["key_persons"]["rule"]
    assert f["key_persons"]["current"] == "在任 1 · 离任 0"


def test_attitude_and_last_contact_columns_issue_1353(proj):
    """issue 1353：54-v4 驾驶舱 ⑥ 表头 角色 / 作用 / 态度·关注 / 上次接触，补两列字段，项目经理可改并留痕。"""
    code, member, pm = proj
    k = _add(pm, code, attitude="关注监管检查", last_contact="01-05 电话")
    assert k["attitude"] == "关注监管检查" and k["last_contact"] == "01-05 电话"
    r = pm.patch(_url(code, k["id"]), json={"attitude": "支持", "last_contact": "01-07 现场"})
    assert r.status_code == 200, r.text
    assert r.json()["attitude"] == "支持" and r.json()["last_contact"] == "01-07 现场" and r.json()["version"] == 2
    row = member.get(_url(code)).json()["persons"][0]
    assert row["attitude"] == "支持" and row["last_contact"] == "01-07 现场"
    assert member.patch(_url(code, k["id"]), json={"attitude": "x"}).status_code == 403
    # 不填默认空串；超长拒收；签回过的人这两列仍可改
    k2 = _add(pm, code, name="【姓名2】")
    assert k2["attitude"] == "" and k2["last_contact"] == ""
    assert pm.patch(_url(code, k2["id"]), json={"attitude": "长" * 65}).status_code == 422
    pm.patch(_url(code, k2["id"]), json={"signed": True})
    assert pm.patch(_url(code, k2["id"]), json={"last_contact": "01-06 电话"}).status_code == 200
    # 审计只记字段名，不记内容
    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.action == "project.key_person")).all()
    assert logs and all("监管" not in x.detail and "电话" not in x.detail for x in logs)
