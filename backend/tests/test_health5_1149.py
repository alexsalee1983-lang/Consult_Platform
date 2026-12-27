"""六期 #1149 D13：我的项目一项目一卡——五灯小雷达、主要问题按“客户 / 我方 / 知识”分（54-v4 PCARD）。

五灯按已有数据现算（关口预测、变更登记、事实卡、催收、变更人日），没有数据为灰；主要问题每类最多两条、红在前。
虚拟客户，项目用 test_deliverables._new_project 现建。
"""
from datetime import date

from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import ChangeOrder, Project
from app.project import health5

from .conftest import create_user, logged_in_client
from .test_contract_a40 import _card, _store
from .test_deliverables import _new_project

PERIOD = "2027-01-04 至 2027-03-29"
MILESTONES = ("启动：第 1～2 周 启动会与 D1\n调研：第 3～5 周 现场调研\n"
              "分析：第 6～8 周 中期汇报\n设计：第 9～11 周 方案评审会")


def _health(code: str, today: date) -> dict:
    with SessionLocal() as db:
        return health5.card(db, db.scalar(select(Project).where(Project.code == code)), today=today)


def _lights(h: dict) -> dict[str, str]:
    return {x["axis"]: x["light"] for x in h["lights"]}


def test_shape_five_axes_three_groups_and_grey_without_data():
    code = _new_project()
    h = _health(code, date(2027, 1, 6))
    assert [x["axis"] for x in h["lights"]] == ["进度", "范围", "证据", "客户", "投入"]
    assert [g["group"] for g in h["issues"]] == ["客户", "我方", "知识"]
    lt = _lights(h)
    assert lt["进度"] == "g" and lt["证据"] == "g"          # 没有排期、还没有事实：灰，不冒充绿灯
    assert lt["范围"] == "ok" and lt["投入"] == "ok"
    assert all(0 <= x["score"] <= 100 and x["why"] for x in h["lights"])
    assert h["thresholds_note"] == f"阈值按规则集 {h['rule_version']}"


def test_late_plan_and_change_orders_light_up_and_group_issues():
    code = _new_project()
    _store(code, _card(period=PERIOD, milestones=MILESTONES))
    on_time = _health(code, date(2027, 1, 6))
    assert _lights(on_time)["进度"] == "ok"
    assert on_time["next_meeting"] == {"name": "启动会", "date": "2027-01-17", "stage": "启动", "page": "n1-meet"}
    assert on_time["next_gate"]["stage"] == "启动"
    with SessionLocal() as db:
        pid = db.scalar(select(Project.id).where(Project.code == code))
        for i in range(3):
            db.add(ChangeOrder(project_id=pid, request=f"新增制度 {i}", source="会议纪要", status="draft", created_by="t"))
        db.commit()
    late = _health(code, date(2027, 2, 24))             # 启动阶段计划 01-17 结束，现在仍未走出
    lt = _lights(late)
    assert lt["进度"] == "r" and lt["范围"] == "r"
    assert late["light"] == "r"
    ours = next(g for g in late["issues"] if g["group"] == "我方")["items"]
    assert 1 <= len(ours) <= 2 and ours[0]["light"] == "r"           # 红在前：阶段落后风险
    assert any("变更" in x["text"] for x in ours) or len(ours) == 2
    assert all(len(g["items"]) <= 2 for g in late["issues"])


def test_api_member_only():
    code = _new_project()
    me = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    r = me.get(f"/api/projects/{code}/health")
    assert r.status_code == 200, r.text
    assert set(r.json()) >= {"lights", "issues", "next_meeting", "next_gate", "kb", "light"}
    other = logged_in_client(app, create_user(("consultant",), {}))
    assert other.get(f"/api/projects/{code}/health").status_code == 404


def test_health_light_single_source():
    """A188：项目健康灯只有一个来源（health5.card）——单卡、我的项目整页、项目总览雷达同一项目同一组灯。"""
    code = _new_project()
    _store(code, _card(period=PERIOD, milestones=MILESTONES))
    lead = logged_in_client(app, create_user(("project_lead",), {code: "member"}))
    one = lead.get(f"/api/projects/{code}/health").json()
    bulk = lead.get("/api/projects/health").json()[code]
    port = next(x for x in lead.get("/api/portfolio").json() if x["code"] == code)
    trio = lambda xs: [(x["axis"], x["light"], x["score"]) for x in xs]   # noqa: E731
    assert trio(one["lights"]) == trio(bulk["lights"]) == trio(port["radar"])
    assert one["light"] == bulk["light"]


def test_input_light_by_duration_not_mandays():
    """#2012（总成 9.2 人日全部下线）：“投入”灯按变更工期（天）占合同工期，文字不出人日；老的人日影响不再计入。"""
    code = _new_project()
    _store(code, _card(period=PERIOD, milestones=MILESTONES))
    with SessionLocal() as db:
        pid = db.scalar(select(Project.id).where(Project.code == code))
        db.add(ChangeOrder(project_id=pid, request="老条目（人日）", source="会议纪要", status="effective", created_by="t",
                           days=50))
        db.commit()
    h = _health(code, date(2027, 1, 6))
    inp = next(x for x in h["lights"] if x["axis"] == "投入")
    assert inp["light"] == "ok" and inp["why"] == "工期未变"
    assert "人日" not in str(h)
