"""issue 1342（#1335 后续）：会后固定回流材料状态 + “请您确认”会上 / 会后打标落库。

虚拟客户数据；项目用 test_deliverables._new_project 现建（SOC 产品，products/soc.yaml inputs.meeting_returns）。
"""
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Meeting, Project
from app.project import meeting_returns as mr
from app.project import pm_line

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project
from .test_meetings_a103 import _mark_rest, _open


@pytest.fixture()
def proj():
    code = _new_project()
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    pm = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    return code, member, pm


def _pack(c, code: str) -> dict:
    r = c.get(f"/api/projects/{code}/kickoff-pack")
    assert r.status_code == 200, r.text
    return r.json()


def _where(pack: dict, key: str) -> str:
    return next(i["where"] for i in pack["confirm"] if i["key"] == key)


def _confirmed(code: str, member, pm, days_ago: int = 0) -> dict:
    m = _open(member, code)
    _mark_rest(member, code, m)
    assert pm.post(f"/api/projects/{code}/meetings/{m['id']}/confirm").status_code == 200
    if days_ago:
        with SessionLocal() as db:
            row = db.get(Meeting, m["id"])
            row.confirmed_at = row.confirmed_at - timedelta(days=days_ago)
            db.commit()
    return member.get(f"/api/projects/{code}/meetings/{m['id']}").json()


# 第 2 条：会前切换会上 / 会后并落库；开会时会后项自动记待定；开会后不能再改
def test_where_toggle_persists_and_opening_marks_after_items_pending(proj):
    code, member, _ = proj
    pack = _pack(member, code)
    assert _where(pack, "decision") == "after" and _where(pack, "scope_org") == "on" and not pack["where_locked"]
    r = member.post(f"/api/projects/{code}/kickoff-pack/where/scope_org", json={"where": "after"})
    assert r.status_code == 200, r.text
    r = member.post(f"/api/projects/{code}/kickoff-pack/where/decision", json={"where": "on"})
    assert _where(r.json(), "scope_org") == "after" and _where(r.json(), "decision") == "on"
    assert next(i for i in r.json()["confirm"] if i["key"] == "decision")["default_where"] == "after"
    assert member.post(f"/api/projects/{code}/kickoff-pack/where/nope", json={"where": "on"}).status_code == 404
    assert member.post(f"/api/projects/{code}/kickoff-pack/where/decision", json={"where": "x"}).status_code == 422

    m = _open(member, code)
    res = {i["key"]: i["result"] for i in m["items"]}
    assert res["scope_org"] == "pending" and res["exec_audience"] == "pending"   # 改成会后 + 基线默认会后
    assert res["decision"] == "" and res["tier"] == ""                           # 改回会上 + 默认会上
    assert _pack(member, code)["where_locked"]
    assert member.post(f"/api/projects/{code}/kickoff-pack/where/tier", json={"where": "after"}).status_code == 409
    with SessionLocal() as db:
        acts = {a.action for a in db.scalars(select(AuditLog).where(AuditLog.project_code == code))}
    assert "meeting.where" in acts


def test_where_non_member_404(proj):
    code, _, _ = proj
    outsider = logged_in_client(app, create_user(("consultant",), {}))
    assert outsider.post(f"/api/projects/{code}/kickoff-pack/where/decision", json={"where": "on"}).status_code == 404


# 第 1 条：固定材料由产品配置给出，确认后有截止；登记已回流、可撤销
def test_returns_from_product_config_with_due_and_toggle(proj):
    code, member, pm = proj
    m = _open(member, code)
    keys = [r["key"] for r in m["returns"]]
    assert keys == ["minutes_signed", "sign_in", "confirm_auth", "contacts"]
    assert all(r["due"] is None and r["state"] == "wait" for r in m["returns"])   # 会还没确认，没有截止
    m = _confirmed(code, member, pm)
    due = date.fromisoformat(m["returns"][0]["due"])
    assert due - clock.today() in (timedelta(days=4), timedelta(days=3), timedelta(days=5))   # 北京时间当天 + 4
    r = member.post(f"/api/projects/{code}/meetings/{m['id']}/returns/sign_in", json={"returned": True})
    assert r.status_code == 200, r.text
    row = next(x for x in r.json()["returns"] if x["key"] == "sign_in")
    assert row["state"] == "ok" and row["returned_by"]
    r = member.post(f"/api/projects/{code}/meetings/{m['id']}/returns/sign_in", json={"returned": False})
    assert next(x for x in r.json()["returns"] if x["key"] == "sign_in")["state"] == "wait"
    assert member.post(f"/api/projects/{code}/meetings/{m['id']}/returns/nope", json={"returned": True}).status_code == 404
    outsider = logged_in_client(app, create_user(("consultant",), {}))
    assert outsider.post(f"/api/projects/{code}/meetings/{m['id']}/returns/sign_in",
                         json={"returned": True}).status_code == 404


# 逾期：进催收（驾驶舱“客户”灯）与项目经理“我的任务”；回流后收卡
def test_overdue_returns_bubble_to_chase_and_my_tasks(proj):
    code, member, pm = proj
    m = _confirmed(code, member, pm, days_ago=10)
    assert all(r["state"] == "late" for r in m["returns"])
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        ch = pm_line.chase(db, p)
    names = {x["what"] for x in ch["items"] if x["source"] == "会后回流"}
    assert "参会签到表" in names and "会议纪要客户签认版" in names
    assert all(x["overdue"] for x in ch["items"] if x["source"] == "会后回流")

    def cards(c) -> list[dict]:
        r = c.get("/api/my-tasks")
        assert r.status_code == 200, r.text
        return [t for t in r.json()["tasks"] if t["kind"] == "meeting_return" and t["project_code"] == code]

    assert len(cards(pm)) == 1 and not cards(member)          # 一会一张卡，只给项目经理
    assert cards(pm)[0]["link"] == f"/project/{code}/n1-meet?tab=back"   # A188（N-01）：落到该会的“回收”页签
    for k in ("minutes_signed", "sign_in", "confirm_auth", "contacts"):
        member.post(f"/api/projects/{code}/meetings/{m['id']}/returns/{k}", json={"returned": True})
    assert not cards(pm)


def test_delete_for_project_clears_rows(proj):
    code, member, pm = proj
    member.post(f"/api/projects/{code}/kickoff-pack/where/decision", json={"where": "on"})
    m = _confirmed(code, member, pm)
    member.post(f"/api/projects/{code}/meetings/{m['id']}/returns/sign_in", json={"returned": True})
    from app.models import ConfirmWhere, MeetingReturn
    from app.project import meetings

    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        meetings.delete_for_project(db, p.id)
        db.commit()
        assert not db.scalars(select(MeetingReturn).where(MeetingReturn.meeting_id == m["id"])).all()
        assert not db.scalars(select(ConfirmWhere).where(ConfirmWhere.project_id == p.id)).all()
    assert mr.WHERE["after"] == "会后"
