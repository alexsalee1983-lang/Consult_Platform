"""六期 #1149 D15：异常处理 › 记录结论异议（54-v4 M.xdispute）；D17：对外格式并入密级、术语。

结论异议：成员登记（涉及结论、客户说法、处理级别 1～3），项目经理升级级别、结案（保留差距项并列客户意见 / 已修订）；
客户说法属项目区内容，过机密级检测，审计只记长度。用语只用差距分析、符合性初判、整改建议。虚拟客户。"""
import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, ConclusionDispute

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project


@pytest.fixture()
def proj():
    code = _new_project()
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    pm = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    outsider = logged_in_client(app, create_user(("consultant",), {}))
    return code, member, pm, outsider


def _url(code: str, did: int | None = None) -> str:
    return f"/api/projects/{code}/disputes" + (f"/{did}" if did is not None else "")


BODY = {"conclusion": "差距项 G-07 分类分级未覆盖非结构化数据", "client_view": "客户认为共享盘已纳入分类分级范围", "level": 1}


def test_member_records_dispute_and_lists(proj):
    code, member, pm, _ = proj
    r = member.post(_url(code), json=BODY)
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["level"] == 1 and d["status"] == "open" and d["level_name"].startswith("第 1 级")
    rows = pm.get(_url(code)).json()
    assert [x["id"] for x in rows["disputes"]] == [d["id"]] and rows["open"] == 1 and rows["manager"] is True
    assert member.get(_url(code)).json()["manager"] is False


def test_audit_has_no_client_text(proj):
    code, member, _, _ = proj
    member.post(_url(code), json=BODY)
    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.action == "project.dispute")).all()
    assert logs and all("非结构化" not in (x.detail or "") and "共享盘" not in (x.detail or "") for x in logs)


def test_validation_and_guard(proj):
    code, member, _, _ = proj
    assert member.post(_url(code), json={**BODY, "conclusion": " "}).status_code == 422
    assert member.post(_url(code), json={**BODY, "level": 4}).status_code == 422
    r = member.post(_url(code), json={**BODY, "client_view": "管理口令 password=Abc12345!xyz"})
    assert r.status_code == 422 and "机密级" in r.json()["detail"]
    with SessionLocal() as db:
        assert db.scalars(select(ConclusionDispute)).all() == [] or all(
            "Abc12345" not in x.client_view for x in db.scalars(select(ConclusionDispute)))


def test_manager_escalates_and_closes(proj):
    code, member, pm, _ = proj
    d = member.post(_url(code), json=BODY).json()
    assert member.patch(_url(code, d["id"]), json={"level": 2}).status_code == 403
    r = pm.patch(_url(code, d["id"]), json={"level": 2})
    assert r.status_code == 200 and r.json()["level"] == 2
    assert pm.patch(_url(code, d["id"]), json={"outcome": "bogus"}).status_code == 422
    r = pm.patch(_url(code, d["id"]), json={"outcome": "kept"})
    assert r.status_code == 200 and r.json()["status"] == "closed" and "客户意见" in r.json()["outcome_name"]
    assert pm.patch(_url(code, d["id"]), json={"level": 3}).status_code == 409
    assert pm.get(_url(code)).json()["open"] == 0


def test_outsider_404(proj):
    code, _, _, outsider = proj
    assert outsider.get(_url(code)).status_code == 404
    assert outsider.post(_url(code), json=BODY).status_code == 404


def test_project_deletion_covers_disputes():
    from app.project import disputes
    assert callable(disputes.delete_for_project)


def test_client_format_lists_level_and_terms(proj):
    code, member, _, _ = proj
    r = member.get(f"/api/projects/{code}/client-template")
    assert r.status_code == 200, r.text
    f = r.json()["format"]
    assert code in f["level"] and f["terms"] == {"term": 0, "number": 0}
    assert "差距" in f["wording"]
