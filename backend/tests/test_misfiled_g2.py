"""#1237 G2 第 7 条：客户误交的资料“立即删除并告知客户”（合同第 X.2 条第 2 款，告知模板:170）。

删除证据时勾“客户误交”→ 删除照常执行，同时在客户要求与通知台账登记一条“误交资料删除并告知客户”，
期限 24 小时，进项目经理的我的任务；项目经理写告知方式与凭证后落实。资料还没删的不能落实。虚拟客户。"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import AuditLog, ClientRequest
from app.project import client_requests as cr

from .test_local_only import team  # noqa: F401  （复用项目 fixture）


def _note(c, code: str) -> str:
    r = c.post(f"/api/projects/{code}/notes", json={"kind": "interview", "title": "访谈 SOC 负责人",
                                                    "interviewee_role": "SOC 负责人", "content": "夜间值班一人。"})
    assert r.status_code == 201, r.text
    return r.json()["code"]


def test_due_misfiled_24h():
    t = datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)
    assert cr.due_of("misfiled", t) == t + timedelta(hours=24)
    assert "misfiled" in cr.KINDS


def test_delete_as_misfiled_registers_notice_and_pm_closes(team):  # noqa: F811
    code, c, pm, _, _ = team
    ev = _note(c, code)
    r = c.delete(f"/api/projects/{code}/evidences/{ev}?misfiled=true")      # 录入人删除，勾“客户误交”
    assert r.status_code == 200, r.text
    body = pm.get(f"/api/projects/{code}/client-requests").json()
    [req] = [x for x in body["requests"] if x["kind"] == "misfiled"]
    assert req["ref"] == ev and req["status"] == "open" and req["kind_name"] == "误交资料删除并告知客户"
    assert 23 <= req["hours_left"] <= 24
    tasks = pm.get("/api/my-tasks").json()
    assert any(t["kind"] == "client_request" and ev in t["title"] for t in tasks.get("tasks", tasks.get("items", [])))
    done = pm.post(f"/api/projects/{code}/client-requests/{req['id']}/done", json={"done_ref": "邮件 MAIL-0001"})
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "done"
    with SessionLocal() as db:
        logs = list(db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                      AuditLog.action == "project.client_request")))
    assert logs and all("夜间值班" not in (a.detail or "") for a in logs)


def test_plain_delete_registers_nothing(team):  # noqa: F811
    code, c, pm, _, _ = team
    ev = _note(c, code)
    assert c.delete(f"/api/projects/{code}/evidences/{ev}").status_code == 200
    assert not [x for x in pm.get(f"/api/projects/{code}/client-requests").json()["requests"]
                if x["kind"] == "misfiled"]


def test_manual_misfiled_cannot_close_before_evidence_deleted(team):  # noqa: F811
    code, c, pm, _, _ = team
    ev = _note(c, code)
    now = datetime.now(timezone.utc)
    r = pm.post(f"/api/projects/{code}/client-requests", json={"kind": "misfiled", "ref": ev,
                                                               "received_at": now.isoformat()})
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    blocked = pm.post(f"/api/projects/{code}/client-requests/{rid}/done", json={"done_ref": "电话 TEL-01"})
    assert blocked.status_code == 409 and ev in blocked.json()["detail"]
    assert c.delete(f"/api/projects/{code}/evidences/{ev}").status_code == 200
    assert pm.post(f"/api/projects/{code}/client-requests/{rid}/done",
                   json={"done_ref": "电话 TEL-01"}).status_code == 200
    with SessionLocal() as db:
        assert db.scalar(select(ClientRequest).where(ClientRequest.id == rid)).status == "done"
