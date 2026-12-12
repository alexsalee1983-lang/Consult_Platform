"""#1237 G2：兑现告知模板对客户的承诺——客户要求 5 个工作日、安全事件 24 小时通知、改严格档、访问记录摘要。
虚拟客户，文号只用占位编号。"""
import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, ClientRequest, Project, User
from app.project import client_requests as cr
from app.project import my_tasks as mt

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project

BJ = timezone(timedelta(hours=8))


@pytest.fixture()
def proj():
    code = _new_project()
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    pm_user = create_user(("consultant",), {code: "manager"})
    pm = logged_in_client(app, pm_user)
    return code, member, pm, pm_user[0]


def _url(code: str, tail: str = "") -> str:
    return f"/api/projects/{code}/client-requests{tail}"


def _reg(c, code: str, kind: str, received: datetime, ref: str = "客函〔2026〕12 号") -> dict:
    r = c.post(_url(code), json={"kind": kind, "ref": ref, "received_at": received.isoformat()})
    assert r.status_code == 201, r.text
    return r.json()


def test_due_five_working_days_and_incident_24h():
    fri = datetime(2026, 12, 11, 10, 0, tzinfo=BJ)                     # 周五
    assert cr.due_of("local_only", fri) == datetime(2026, 12, 18, 23, 59, 59, tzinfo=BJ)   # 跳过周六日
    assert cr.due_of("incident", fri) == fri + timedelta(hours=24)


def test_manager_registers_member_reads_outsider_404(proj):
    code, member, pm, _ = proj
    now = datetime.now(timezone.utc)
    r = _reg(pm, code, "access_log", now - timedelta(hours=1))
    assert r["status"] == "open" and r["kind_name"] == "查看访问记录摘要" and r["overdue"] is False
    body = member.get(_url(code)).json()
    assert [x["id"] for x in body["requests"]] == [r["id"]] and body["manager"] is False and body["tier"] == "standard"
    assert member.post(_url(code), json={"kind": "opt_out", "ref": "x", "received_at": now.isoformat()}).status_code == 403
    outsider = logged_in_client(app, create_user(("consultant",), {}))
    assert outsider.get(_url(code)).status_code == 404
    # 提前删除不在这里登记（走资料删除流程），未来时间不收，文号过机密级检测
    assert pm.post(_url(code), json={"kind": "early_delete", "ref": "x", "received_at": now.isoformat()}).status_code == 422
    assert pm.post(_url(code), json={"kind": "opt_out", "ref": "x",
                                     "received_at": (now + timedelta(days=1)).isoformat()}).status_code == 422
    assert pm.post(_url(code), json={"kind": "opt_out", "ref": "password=Sup3rSecret!",
                                     "received_at": now.isoformat()}).status_code == 422


def test_incident_overdue_escalates_to_lead_and_done_records_notice(proj):
    code, _, pm, pm_name = proj
    found = datetime.now(timezone.utc) - timedelta(hours=30)
    inc = _reg(pm, code, "incident", found, ref="SEC-1211-01")
    assert inc["overdue"] is True
    with SessionLocal() as db:
        me = db.scalar(select(User).where(User.username == pm_name))
        cards = [t for t in mt.collect(db, me) if t.kind == "client_request"]
        assert len(cards) == 1 and cards[0].urgent and "已超期" in cards[0].title
    lead = create_user(("project_lead",))
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == lead[0]))
        esc = [t for t in mt.collect(db, u) if t.kind == "client_overdue" and t.ref_id == inc["id"]]
        assert len(esc) == 1 and esc[0].layer_on(datetime.now().date()) == "today"
        assert "SEC-1211-01" not in esc[0].title                    # 升级卡不带文号
    r = pm.post(_url(code, f"/{inc['id']}/done"), json={"done_ref": "电话 + 邮件 MAIL-0001"})
    assert r.status_code == 200 and r.json()["status"] == "done"
    assert pm.post(_url(code, f"/{inc['id']}/done"), json={"done_ref": "x"}).status_code == 409
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == lead[0]))
        assert not [t for t in mt.collect(db, u) if t.kind == "client_overdue" and t.ref_id == inc["id"]]
        log = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                AuditLog.action == "project.client_request.done")).all()
        assert log and json.loads(log[-1].detail)["overdue"] is True and "MAIL-0001" not in log[-1].detail


def test_change_to_strict_closes_request_and_takes_effect(proj):
    code, member, pm, _ = proj
    req = _reg(pm, code, "to_strict", datetime.now(timezone.utc))
    # 未改档不能直接落实
    assert pm.post(_url(code, f"/{req['id']}/done"), json={"done_ref": "x"}).status_code == 409
    assert member.post(f"/api/projects/{code}/tier", json={"tier": "strict", "ref": "客函 13 号"}).status_code == 403
    assert pm.post(f"/api/projects/{code}/tier", json={"tier": "standard", "ref": "x"}).status_code == 422
    r = pm.post(f"/api/projects/{code}/tier", json={"tier": "strict", "ref": "客函 13 号"})
    assert r.status_code == 200, r.text
    assert r.json()["tier"] == "strict" and r.json()["closed"] == 1
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert p.tier == "strict" and p.flowback_allowed is False      # 严格档不回流（红线 5）
        assert db.get(ClientRequest, req["id"]).status == "done"
    # 改档即时生效：严格档拒收资料上传
    up = pm.post(f"/api/projects/{code}/documents", files={"file": ("a.txt", "值班制度".encode(), "text/plain")})
    assert up.status_code == 422
    assert pm.post(f"/api/projects/{code}/tier", json={"tier": "strict", "ref": "x"}).status_code == 409


def test_opt_out_requires_flowback_off(proj):
    code, _, pm, _ = proj
    req = _reg(pm, code, "opt_out", datetime.now(timezone.utc))
    assert pm.post(_url(code, f"/{req['id']}/done"), json={"done_ref": "x"}).status_code == 409
    with SessionLocal() as db:
        db.scalar(select(Project).where(Project.code == code)).flowback_allowed = False
        db.commit()
    assert pm.post(_url(code, f"/{req['id']}/done"), json={"done_ref": "收尾页已关回流"}).status_code == 200


def test_access_summary_counts_only_no_detail(proj):
    code, member, pm, _ = proj
    _reg(pm, code, "access_log", datetime.now(timezone.utc), ref="REF-SECRET-9")
    assert member.get(f"/api/projects/{code}/access-summary").status_code == 403
    r = pm.get(f"/api/projects/{code}/access-summary")
    assert r.status_code == 200
    rows = r.json()["rows"]
    assert rows and all(set(x) == {"date", "actor", "category", "denied", "count"} for x in rows)
    assert any(x["category"] == "登记客户要求" for x in rows)
    csv = pm.get(f"/api/projects/{code}/access-summary?format=csv")
    assert csv.status_code == 200 and csv.headers["content-type"].startswith("text/csv")
    text = csv.text
    assert "日期（北京时间）" in text and code in text and "REF-SECRET-9" not in text


def test_access_csv_escapes_formula_prefix(proj, monkeypatch):
    """#1124 W-14：CSV 单元格以 = + - @ 开头时加单引号，防表格软件当公式执行。"""
    from app.project import client_requests as svc
    code, _, pm, _ = proj
    evil = [{"date": "2026-12-12", "actor": a, "category": "登记客户要求", "denied": False, "count": 1}
            for a in ("=HYPERLINK(\"x\")", "+1", "-1", "@SUM(A1)", "pm-a")]
    monkeypatch.setattr(svc, "access_summary", lambda *a, **k: evil)
    text = pm.get(f"/api/projects/{code}/access-summary?format=csv").text
    for a in ("=HYPERLINK", "+1", "-1", "@SUM"):
        assert f",'{a}" in text.replace('"', "")
    assert ",pm-a," in text
