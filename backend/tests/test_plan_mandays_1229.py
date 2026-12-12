"""issue 1229 ③④（迁移 0095）：计划与人日——人日（平台记录估算 + 本人确认）、调整计划（版本 +1，超合同工期自动登记变更）、
客户侧安排（访谈日程按角色 × 周）；关口拒签 / 迟签——D4、D5 约定签回日期、拒签按原因分流、迟签提醒文本。

虚拟客户数据；项目用 test_requirements_a73._clients 现建。规则在 app/project/plan_mandays.py。
"""
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import AuditLog, ChangeOrder, Deliverable, InterviewSchedule, Project
from app.project import pm_line

from .test_requirements_a73 import _clients


def _pid(code: str) -> int:
    with SessionLocal() as db:
        return db.scalars(select(Project.id).where(Project.code == code)).one()


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def test_manday_self_confirm_and_summary():
    code, member, pm = _clients()
    r = member.get(f"/api/projects/{code}/mandays")
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["contract_days"] > 0 and b["used_days"] == 0
    assert b["week"] == _monday(date.today()).isoformat()
    me = member.get("/api/auth/me").json()["username"]
    r = member.post(f"/api/projects/{code}/mandays", json={"week": b["week"], "days": 4.5})
    assert r.status_code == 200, r.text
    b = member.get(f"/api/projects/{code}/mandays").json()
    row = next(x for x in b["rows"] if x["username"] == me)
    assert row["confirmed"] == 4.5 and row["status"] == "confirmed"
    assert b["used_days"] == 4.5 and b["series"][-1]["cum"] == 4.5
    assert b["forecast_days"] >= b["contract_days"]
    # 只能确认自己的；周须是周一；天数 0～7
    assert member.post(f"/api/projects/{code}/mandays", json={"week": b["week"], "days": 8}).status_code == 422
    tue = (_monday(date.today()) + timedelta(days=1)).isoformat()
    assert member.post(f"/api/projects/{code}/mandays", json={"week": tue, "days": 1}).status_code == 422
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "plan.manday", AuditLog.project_code == code)).all()
        assert len(a) == 1


def test_non_member_404():
    code, _, _ = _clients()
    _, outsider, _ = _clients()
    assert outsider.get(f"/api/projects/{code}/mandays").status_code == 404
    assert outsider.get(f"/api/projects/{code}/plan/versions").status_code == 404
    assert outsider.get(f"/api/projects/{code}/client-schedule").status_code == 404


def test_plan_adjust_pm_only_and_over_contract_registers_change():
    code, member, pm = _clients()
    body = {"summary": "现场访谈延长 3 天", "shift_days": 3, "client_meeting": False}
    assert member.post(f"/api/projects/{code}/plan/versions", json=body).status_code == 403
    r = pm.post(f"/api/projects/{code}/plan/versions", json=body)
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["version"] == 2 and v["needs_client"] is False
    r = pm.post(f"/api/projects/{code}/plan/versions",
                json={"summary": "推迟中期汇报会", "shift_days": 30, "end_shift_days": 300,
                      "client_meeting": True})
    v2 = r.json()
    assert v2["version"] == 3 and v2["needs_client"] is True and v2["over_contract"] is True
    assert v2["change_order"]
    with SessionLocal() as db:
        co = db.get(ChangeOrder, v2["change_order"]["id"])
        assert co.kind == "time" and co.status == "draft" and co.origin == "调整计划 v3"
    lst = member.get(f"/api/projects/{code}/plan/versions").json()
    assert [x["version"] for x in lst["items"]] == [3, 2] and lst["current"] == 3
    pmv = pm.get(f"/api/projects/{code}/pm").json()["plan"]
    assert pmv["adjust_days"] == 300 and pmv["version"] == 3
    # 机密级检测
    bad = {"summary": "口令 password=Abc12345! 改期", "shift_days": 1, "client_meeting": False}
    r = pm.post(f"/api/projects/{code}/plan/versions", json=bad)
    assert r.status_code == 422 and "Abc12345" not in r.text


def test_client_schedule_by_role_and_week():
    code, member, _ = _clients()
    mon = _monday(date.today())
    s = [{"name": f"访谈{i}", "role": "科技部", "date": (mon + timedelta(days=i % 5)).isoformat(),
          "start": "09:00", "end": "10:00"} for i in range(4)]
    s.append({"name": "访谈x", "role": "风险部", "date": (mon + timedelta(days=7)).isoformat(),
              "start": "09:00", "end": "10:00"})
    with SessionLocal() as db:
        db.add(InterviewSchedule(project_id=_pid(code), auto=[], sessions=s, status="confirmed"))
        db.commit()
    b = member.get(f"/api/projects/{code}/client-schedule").json()
    assert b["weeks"] == [mon.isoformat(), (mon + timedelta(days=7)).isoformat()]
    tech = next(r for r in b["rows"] if r["role"] == "科技部")
    assert tech["counts"] == [4, 0] and tech["overload"] is True
    assert next(r for r in b["rows"] if r["role"] == "风险部")["overload"] is False


def _sign(code: str, dcode: str, days_ago: int) -> None:
    with SessionLocal() as db:
        d = db.scalars(select(Deliverable).where(Deliverable.project_id == _pid(code), Deliverable.code == dcode)).one()
        d.status = "signed"
        d.updated_at = datetime.now(timezone.utc) - timedelta(days=days_ago)
        db.commit()


def test_late_sign_default_due_and_agreed_date_and_reminder():
    code, member, pm = _clients()
    _sign(code, "D4", 5)
    with SessionLocal() as db:
        p = db.scalars(select(Project).where(Project.code == code)).one()
        it = next(x for x in pm_line.chase(db, p)["items"] if x["what"].startswith("D4"))
    assert it["overdue"] and it["late_days"] == 2 and it["due"] == (date.today() - timedelta(days=2)).isoformat()
    due = (date.today() + timedelta(days=3)).isoformat()
    assert member.post(f"/api/projects/{code}/gate-signoffs/D4", json={"due": due}).status_code == 403
    r = pm.post(f"/api/projects/{code}/gate-signoffs/D4", json={"due": due})
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        p = db.scalars(select(Project).where(Project.code == code)).one()
        it = next(x for x in pm_line.chase(db, p)["items"] if x["what"].startswith("D4"))
    assert not it["overdue"] and it["due"] == due
    t = pm.get(f"/api/projects/{code}/gate-signoffs/D4/reminder").json()
    assert due in t["text"] and "D4" not in t["text"][:2]
    assert pm.post(f"/api/projects/{code}/gate-signoffs/D1", json={"due": due}).status_code == 422


def test_refusal_routes_scope_to_change_and_shows_in_chase():
    code, member, pm = _clients()
    _sign(code, "D5", 1)
    r = pm.post(f"/api/projects/{code}/gate-signoffs/D5", json={"refused": True, "route": "scope",
                                                               "reason": "客户要求增加两个子公司"})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["refused"] and b["route_name"] == "范围问题 → 变更" and b["change_order"]
    with SessionLocal() as db:
        p = db.scalars(select(Project).where(Project.code == code)).one()
        it = next(x for x in pm_line.chase(db, p)["items"] if x["what"].startswith("D5"))
        assert it["kind"] == "拒签" and it["overdue"]
        a = db.scalars(select(AuditLog).where(AuditLog.action == "plan.gate_refused",
                                              AuditLog.project_code == code)).one()
        assert "子公司" not in (a.detail or "")
    assert pm.post(f"/api/projects/{code}/gate-signoffs/D5", json={"refused": True, "route": "x",
                                                                   "reason": "a"}).status_code == 422
