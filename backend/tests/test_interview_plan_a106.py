"""六期 A106：访谈提纲（一角色一卡）与日程自动排（app/project/interview_plan.py）。

提纲按受访角色一角色一卡（目的、主问题、追问、现场要看、重点深挖），启动会新增角色按相近模板派生；
日程纯程序：先管理后执行、避开周末与全员不可用时段、个人不可用日，排不下的写原因；审计不记姓名；非成员 404。"""
import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog
from app.project import interview_plan as ip

from .conftest import create_user, logged_in_client


def test_manager_first_and_avoid_blackout_and_personal_off():
    people = [{"name": "张工", "role": "IT运维"}, {"name": "李总", "role": "安全负责人"},
              {"name": "王工", "role": "运营值班"}]
    out = ip.schedule(people, {"start": "2027-03-05", "end": "2027-03-10"},   # 03-05 周五，06/07 周末
                      blackout=[{"start": "2027-03-05"}], unavailable=[{"name": "王工", "date": "2027-03-08"}],
                      minutes={"安全负责人": 60, "IT运维": 45, "运营值班": 45})
    s = {x["name"]: x for x in out["sessions"]}
    assert s["李总"]["date"] == "2027-03-08" and s["李总"]["start"] == "09:00"   # 管理先排、跳过封网日与周末
    assert s["张工"]["date"] == "2027-03-08" and s["张工"]["start"] == "10:15"   # 60 分钟 + 15 分钟间隔
    assert s["王工"]["date"] == "2027-03-09"                                     # 本人 03-08 不可用
    assert out["unscheduled"] == [] and out["counts"]["sessions"] == 3


def test_overflow_unscheduled_with_reason_and_bad_window():
    people = [{"name": f"人{i}", "role": "安全分析"} for i in range(6)]
    out = ip.schedule(people, {"start": "2027-03-08", "end": "2027-03-08"}, minutes={"安全分析": 120})
    assert out["counts"]["sessions"] == 2 and len(out["unscheduled"]) == 4
    assert all(u["reason"] for u in out["unscheduled"])
    with pytest.raises(ip.PlanError):
        ip.schedule(people, {"start": "2027-03-08", "end": "2027-03-01"})
    empty = ip.schedule(people[:1], {"start": "2027-03-06", "end": "2027-03-07"})   # 只有周末
    assert empty["unscheduled"][0]["reason"].startswith("现场窗口内没有可用工作日")


def test_nearest_template_prefers_same_level():
    assert ip.nearest("信息科技部负责人", ["安全负责人", "运营值班", "IT运维"]) == "安全负责人"
    assert ip.nearest("网络运维", ["安全负责人", "运营值班", "IT运维"]) == "IT运维"
    assert ip.nearest("x", []) is None


def test_outline_cards_and_derived_role_api():
    c = logged_in_client(app, create_user(("consultant",), {"BANK-A": "member"}))
    r = c.get("/api/projects/BANK-A/survey/interview-plan", params={"extra": ["信息科技部负责人"]})
    assert r.status_code == 200, r.text
    cards = r.json()["cards"]
    assert cards and {"role", "purpose", "main", "followup", "observe", "deep_dive", "minutes"} <= set(cards[0])
    managers = [c_["manager"] for c_ in cards]
    assert managers == sorted(managers, reverse=True)                     # 管理角色在前
    d = next(c_ for c_ in cards if c_["role"] == "信息科技部负责人")
    assert d["derived_from"] and d["manager"]


def test_schedule_api_audit_no_names_and_non_member():
    c = logged_in_client(app, create_user(("consultant",), {"BANK-A": "member"}))
    body = {"people": [{"name": "虚拟甲", "role": "安全负责人"}, {"name": "虚拟乙", "role": "新角色运维"}],
            "window": {"start": "2027-03-08", "end": "2027-03-09"}}
    r = c.post("/api/projects/BANK-A/survey/interview-plan/schedule", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["counts"]["sessions"] == 2
    with SessionLocal() as db:
        log = db.scalars(select(AuditLog).where(AuditLog.action == "survey.interview_schedule")
                         .order_by(AuditLog.id.desc())).first()
        assert log and "虚拟甲" not in str(log.detail)
    bad = c.post("/api/projects/BANK-A/survey/interview-plan/schedule",
                 json={**body, "window": {"start": "2027-03-09", "end": "2027-03-01"}})
    assert bad.status_code == 422
    other = logged_in_client(app, create_user(("consultant",), {}))
    assert other.get("/api/projects/BANK-A/survey/interview-plan").status_code == 404
    assert other.post("/api/projects/BANK-A/survey/interview-plan/schedule", json=body).status_code == 404
