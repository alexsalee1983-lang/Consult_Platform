"""#2017（#2007 后端缺数，60-v10 项目列表 / 项目总览）：组合视图每行补 plan（起止与关口计划 / 预测日）、交付深度、
本周客户会；团队负载每人补本周会议场次与待处理确认卡数。只给日期、会名和计数，不给内容。虚拟客户。"""
import json
from datetime import date, timedelta

from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.main import app
from app.models import ClientMeetingPlan, Confirmation, Project

from .conftest import create_user, logged_in_client
from .test_contract_a40 import _card, _store
from .test_deliverables import _new_project

PERIOD = "2027-01-04 至 2027-03-29"
MILESTONES = "启动：第 1～2 周 启动会与 D1\n调研：第 3～5 周 现场调研\n分析：第 6～8 周 中期汇报"


def _pid(db, code: str) -> int:
    return db.scalar(select(Project.id).where(Project.code == code))


def _meeting(code: str, name: str, on: date | None, arrangement: str = "added") -> None:
    with SessionLocal() as db:
        db.add(ClientMeetingPlan(project_id=_pid(db, code), name=name, arrangement=arrangement, on_date=on,
                                 reason="虚拟", updated_by="t"))
        db.commit()


def _monday() -> date:
    t = clock.today()
    return t - timedelta(days=t.weekday())


def test_portfolio_row_has_plan_gates_depth_and_week_meetings():
    code, bare = _new_project(), _new_project()
    _store(code, _card(period=PERIOD, milestones=MILESTONES))
    mon = _monday()
    _meeting(code, "临时沟通会", mon + timedelta(days=6))
    _meeting(code, "补充访谈会", mon + timedelta(days=1))
    _meeting(code, "下周的会", mon + timedelta(days=7))           # 不在本周
    _meeting(code, "上周的会", mon - timedelta(days=1))
    _meeting(code, "跳过的会", mon + timedelta(days=2), "skipped")   # 跳过的不算
    with logged_in_client(app, create_user(("consultant", "project_lead"))) as c:
        got = {i["code"]: i for i in c.get("/api/portfolio").json()}
    it = got[code]
    assert it["depth"] in {"standard", "deep"}
    plan = it["plan"]
    assert plan["start"] == "2027-01-04" and plan["end"]
    assert [g["stage"] for g in plan["gates"]] == ["启动", "调研", "分析"]
    assert all(set(g) == {"stage", "planned", "predicted", "done"} and g["planned"] and g["done"] is False
               for g in plan["gates"])
    assert it["week_meetings"] == [{"date": (mon + timedelta(days=1)).isoformat(), "name": "补充访谈会"},
                                   {"date": (mon + timedelta(days=6)).isoformat(), "name": "临时沟通会"}]
    b = got[bare]
    assert b["plan"] is None and b["week_meetings"] == [] and b["depth"] in {"standard", "deep"}   # 没排期给 null，前端写“未排期”


def test_projects_health_lists_all_week_meetings():
    code = _new_project()
    mon = _monday()
    _meeting(code, "临时沟通会", mon + timedelta(days=3))
    _meeting(code, "补充访谈会", mon)
    with logged_in_client(app, create_user(("consultant",), {code: "member"})) as c:
        h = c.get("/api/projects/health").json()[code]
    assert [m["name"] for m in h["week_meetings"]] == ["补充访谈会", "临时沟通会"]


def test_team_load_has_week_meetings_and_open_cards():
    a, b = _new_project(), _new_project()
    mon = _monday()
    _meeting(a, "临时沟通会", mon + timedelta(days=2))
    _meeting(b, "补充访谈会", mon + timedelta(days=4))
    _meeting(b, "下周的会", mon + timedelta(days=8))
    name = create_user(("consultant",), {a: "manager", b: "member"})[0]
    other = create_user(("consultant",), {b: "manager"})[0]
    with SessionLocal() as db:
        pa, pb = _pid(db, a), _pid(db, b)
        db.add_all([Confirmation(project_id=pa, kind="scope", title="不应出现的卡题", agent="虚拟 Agent", created_by=name),
                    Confirmation(project_id=pa, kind="scope", title="平台卡归项目经理", agent="虚拟 Agent"),
                    Confirmation(project_id=pa, kind="scope", title="已处理", agent="虚拟 Agent", created_by=name,
                                 status="resolved"),
                    Confirmation(project_id=pb, kind="scope", title="b 的平台卡", agent="虚拟 Agent")])
        db.commit()
    with logged_in_client(app, create_user(("consultant", "project_lead"))) as c:
        body = c.get("/api/portfolio/team-load").json()
    rows = {r["name"]: r for r in body["rows"]}
    assert rows[name]["meetings"] == 2 and rows[name]["cards"] == 2
    assert rows[other]["meetings"] == 1 and rows[other]["cards"] == 1
    assert "不应出现" not in json.dumps(body, ensure_ascii=False) and a not in json.dumps(body)
