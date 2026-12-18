"""issue 1531（A231）：团队成员时间线、处置清单列法定须保留底稿、客户排期每日现场场次上限。虚拟客户数据。"""
from __future__ import annotations

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import Deliverable, Project

from .conftest import create_user, logged_in_client
from .test_requirements_a73 import _clients, app


def _me(c) -> str:
    return c.get("/api/auth/me").json()["username"]


def test_team_lists_current_and_departed_members_with_events():
    code, member, pm = _clients()
    newbie = create_user(("consultant",), {})[0]
    assert pm.put(f"/api/projects/{code}/members/{newbie}", json={"project_role": "member"}).status_code == 200
    gone = _me(member)
    assert pm.delete(f"/api/projects/{code}/members/{gone}").status_code == 200
    r = pm.get(f"/api/projects/{code}/team")
    assert r.status_code == 200
    rows = {x["username"]: x for x in r.json()["people"]}
    assert set(rows) >= {pm.username, newbie, gone}
    assert rows[gone]["active"] is False and [e["kind"] for e in rows[gone]["events"]] == ["leave"]
    assert rows[newbie]["active"] is True and rows[newbie]["events"][0]["kind"] == "join"
    assert all(x["since"] for x in rows.values())
    assert set(rows[newbie]["counts"]) == {"interviews", "sections", "signed", "returned"}
    assert r.json()["today"]
    assert member.get(f"/api/projects/{code}/team").status_code == 404           # 已离开即非成员
    out = logged_in_client(app, create_user(("consultant",), {}))
    assert out.get(f"/api/projects/{code}/team").status_code == 404


def test_disposal_lists_statutory_held_and_who_can_act():
    code, member, _pm = _clients()
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add(Deliverable(project_id=p.id, code="D7", title="工作底稿（虚拟）", statutory_hold=True,
                           statutory_basis="依合同第 9 条保存", statutory_hold_by="pm"))
        db.add(Deliverable(project_id=p.id, code="D8", title="不保留的件"))
        db.commit()
    body = member.get(f"/api/projects/{code}/disposal").json()
    assert body["statutory"] == [{"code": "D7", "title": "工作底稿（虚拟）", "basis": "依合同第 9 条保存",
                                  "by": "pm", "method": "保留，不随删除"}]
    assert "项目经理" in body["who"]["confirm"] and "业务负责人" in body["who"]["final"]


def test_client_schedule_carries_daily_max():
    code, member, _ = _clients()
    body = member.get(f"/api/projects/{code}/client-schedule").json()
    assert isinstance(body["daily_max"], int) and body["daily_max"] >= 1
