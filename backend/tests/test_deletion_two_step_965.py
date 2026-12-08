"""六期 #965（54-v4 定稿）：资料删除两步——项目经理在收尾“处置”发起（输项目代号 + 勾声明，
验收、复盘、归档三步未完成不能发起）→ 咨询业务负责人终确认（再输代号 + 勾声明）。"""
from __future__ import annotations

from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.permissions import CONSULTANT, PROJECT_LEAD
from app.main import app
from app.models import AuditLog, Project, ProjectDeletion

from .conftest import create_user, logged_in_client
from .test_client_docs import _docx, _proof
from .test_runs import _new_project


def _audit(code: str, action: str) -> list[AuditLog]:
    with SessionLocal() as db:
        return list(db.scalars(select(AuditLog).where(AuditLog.project_code == code, AuditLog.action == action)
                               .order_by(AuditLog.id)))


def _req(c, code: str, typed: str | None = None, declared: bool = True):
    return c.post(f"/api/projects/{code}/disposal/delete-request",
                  json={"project_code": code if typed is None else typed, "declared": declared})


def _finish_three_steps(c, code: str) -> None:
    """验收（验收单签回）→ 复盘（本项目无可沉淀）→ 归档（处置清单已确认）。"""
    with SessionLocal() as db:
        db.scalar(select(Project).where(Project.code == code)).retro_state = "skipped"
        db.commit()
    assert _proof(c, code, _docx("验收单 甲方签字"), kind="acceptance").status_code == 201
    assert c.post(f"/api/projects/{code}/disposal/confirm",
                  json={"delete_confirmed": True, "project_code": code}).status_code == 200


def test_manager_cannot_request_before_three_steps():
    code = _new_project()
    with logged_in_client(app, create_user((CONSULTANT,), {code: "manager"})) as c:
        body = c.get(f"/api/projects/{code}/disposal").json()
        assert [s["key"] for s in body["steps"]] == ["accept", "retro", "archive"]
        assert not any(s["done"] for s in body["steps"]) and body["can_request_delete"] is False
        r = _req(c, code)
        assert r.status_code == 409 and "验收" in r.json()["detail"], r.text
        assert _audit(code, "project.deletion.request") == []


def test_two_step_request_then_lead_final_confirm():
    code = _new_project()
    pm = create_user((CONSULTANT,), {code: "manager"})
    member = create_user((CONSULTANT,), {code: "member"})
    lead = create_user((PROJECT_LEAD,))
    with logged_in_client(app, pm) as c, logged_in_client(app, member) as m, logged_in_client(app, lead) as ld:
        _finish_three_steps(c, code)
        body = c.get(f"/api/projects/{code}/disposal").json()
        assert all(s["done"] for s in body["steps"]) and body["can_request_delete"] is True

        assert _req(m, code).status_code == 403                               # 只有项目经理发起
        assert _req(c, code, declared=False).status_code == 422               # 必须勾声明
        assert _req(c, code, typed="BANK-X").status_code == 422               # 代号不符
        r = _req(c, code)
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["kind"] == "closeout" and d["status"] == "pending" and d["requested_by"] == pm[0]
        assert _req(c, code).status_code == 409                               # 已有未完成的申请
        assert c.get(f"/api/projects/{code}/disposal").json()["deletion"]["status"] == "pending"
        row = _audit(code, "project.deletion.request")[-1]
        assert row.actor == pm[0] and '"declared": true' in row.detail

        # 业务负责人终确认：再输代号 + 勾声明
        url = f"/api/deletions/{d['id']}/confirm"
        assert ld.post(url, json={"flowback": "none"}).status_code == 422
        assert ld.post(url, json={"flowback": "none", "project_code": code, "declared": False}).status_code == 422
        assert ld.post(url, json={"flowback": "none", "project_code": "BANK-X", "declared": True}).status_code == 422
        r = ld.post(url, json={"flowback": "none", "project_code": code, "declared": True})
        assert r.status_code == 200 and r.json()["status"] == "confirmed", r.text
        row = _audit(code, "project.deletion.confirm")[-1]
        assert row.actor == lead[0] and row.result == "allowed" and '"declared": true' in row.detail


def test_lead_can_cancel_manager_request():
    code = _new_project()
    pm, lead = create_user((CONSULTANT,), {code: "manager"}), create_user((PROJECT_LEAD,))
    with logged_in_client(app, pm) as c, logged_in_client(app, lead) as ld:
        _finish_three_steps(c, code)
        d = _req(c, code).json()
        r = ld.post(f"/api/deletions/{d['id']}/cancel", json={"reason": "归档未齐，退回项目经理"})
        assert r.status_code == 200 and r.json()["status"] == "cancelled", r.text
        with SessionLocal() as db:
            assert db.get(ProjectDeletion, d["id"]).status == "cancelled"
