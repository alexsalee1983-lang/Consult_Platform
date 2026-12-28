"""六期 A245：路线图 A + C（总成 v3.5 第 5.14.3 节）：表格编辑、批量平移、程序排程（可复现）、恢复 Agent 起草版。

只用虚拟数据（BANK-A 类虚拟项目）。真源仍是 D7 结构化数据，不建表、不迁移。
"""
import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Deliverable, Project, User
from app.project import deliverables as dsvc
from app.project import roadmap_table as rmt
from app.project import structured

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project
from .test_gap_judgement import _seed

MEASURES = [
    {"id": "M-01", "title": "建立夜间值守", "priority": "高", "owner": "安全运营部", "period": "3 个月",
     "acceptance": "排班表与值守记录齐全", "phase": "短期", "start_month": 1, "months": 3, "gaps": ["F-01"]},
    {"id": "M-02", "title": "完善运营指标", "priority": "中", "owner": "安全运营部", "period": "6 个月",
     "acceptance": "指标月报连续三期", "phase": "中期", "start_month": 7, "months": 6, "gaps": ["F-03"]},
    {"id": "M-03", "title": "指标自动采集", "priority": "低", "owner": "信息科技部", "period": "6 个月",
     "acceptance": "主要指标自动出数", "phase": "中期", "start_month": 10, "months": 6, "gaps": ["F-03"],
     "depends": ["M-02"]},
]


@pytest.fixture()
def proj():
    code = _new_project()
    mu = create_user(("consultant",), {code: "member"})
    member = logged_in_client(app, mu)
    outsider = logged_in_client(app, create_user(("consultant",), {}))
    _seed(code)
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        u = db.scalar(select(User).where(User.username == mu[0]))
        d7 = db.scalar(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.code == "D7"))
        dsvc.write_structured(db, u, p, d7, {"measures": MEASURES}, agent_code="report")   # Agent 起草版
        db.commit()
    return code, member, outsider


def _u(code: str, tail: str) -> str:
    return f"/api/projects/{code}/plan/timeline/{tail}"


def _row(t: dict, mid: str) -> dict:
    return next(r for r in t["rows"] if r["id"] == mid)


def _actions(code: str) -> list[str]:
    with SessionLocal() as db:
        return list(db.scalars(select(AuditLog.action).where(AuditLog.project_code == code,
                                                            AuditLog.action.like("plan.roadmap%"))))


def test_table_quarters_and_permissions(proj):
    code, member, outsider = proj
    assert outsider.get(_u(code, "table")).status_code == 404
    t = member.get(_u(code, "table")).json()
    assert t["quarters"] == 12 and t["agent_draft"] is True and t["default_template"] == "三阶段"
    r3 = _row(t, "M-03")
    assert (r3["start_q"], r3["end_q"], r3["quarters"], r3["phase"]) == (4, 5, 2, "中期")
    assert r3["depends"] == ["M-02"] and r3["owner"] == "信息科技部" and r3["gaps"] == ["F-03"]
    assert all(r["conflicts"] == [] for r in t["rows"])
    assert [p["name"] for p in t["phases"]] == ["短期", "中期", "长期"] and t["phases"][0]["end_q"] == 2


def test_inline_edit_and_conflict(proj):
    """AC-p59-plan-pack-12：行内改起始季度，依赖冲突 422 不落库。"""
    code, member, _ = proj
    # 改起始季度：阶段按起始月归段；改工期按季度折月；改来源决策卡、牵头部门
    r = member.post(_u(code, "table"), json={"edits": [{"id": "M-02", "start_q": 2, "quarters": 1, "tradeoff": "7"},
                                                       {"id": "M-01", "owner": "信息科技部"}]})
    assert r.status_code == 200, r.text
    m2 = _row(r.json(), "M-02")
    assert (m2["start_q"], m2["quarters"], m2["phase"], m2["tradeoff"]) == (2, 1, "短期", "7")
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        m = {x["id"]: x for x in structured.load(db, p.id, "D7")["measures"]}
    assert m["M-02"]["start_month"] == 4 and m["M-02"]["months"] == 3 and m["M-01"]["owner"] == "信息科技部"
    # 依赖冲突（M-03 依赖的 M-02 开始得更晚）：422、不落库
    bad = member.post(_u(code, "table"), json={"edits": [{"id": "M-03", "start_q": 1}]})
    assert bad.status_code == 422 and "M-03" in bad.json()["detail"]
    assert _row(member.get(_u(code, "table")).json(), "M-03")["start_q"] == 4
    assert member.post(_u(code, "table"), json={"edits": [{"id": "M-99", "start_q": 1}]}).status_code == 422
    assert member.post(_u(code, "table"), json={"edits": [{"id": "M-01", "priority": "急"}]}).status_code == 422
    # 改阶段：起始季度移到该阶段第一个季度
    r = member.post(_u(code, "table"), json={"edits": [{"id": "M-03", "phase": "长期"}]}).json()
    assert _row(r, "M-03")["start_q"] == 7
    assert "plan.roadmap_edit" in _actions(code)


def test_batch_shift_saved_as_edits(proj):
    """AC-p59-plan-pack-12：批量后移按 edits 保存，冲突拦截。"""
    code, member, _ = proj
    r = member.post(_u(code, "table"), json={"edits": [{"id": "M-02", "start_q": 4}, {"id": "M-03", "start_q": 5}]})
    assert r.status_code == 200, r.text
    assert _row(r.json(), "M-02")["start_q"] == 4 and _row(r.json(), "M-03")["start_q"] == 5
    # 只把被依赖方后移到依赖方之后 → 冲突 422
    assert member.post(_u(code, "table"), json={"edits": [{"id": "M-02", "start_q": 6}]}).status_code == 422
    assert member.post(_u(code, "table"), json={"edits": [{"id": "M-01", "start_q": 13}]}).status_code == 422


def test_plan_is_reproducible_and_respects_constraints():
    """AC-p59-plan-pack-14：排程结果可复现、遵守约束与例外。"""
    a = rmt.plan(MEASURES, "一步到位")
    assert a == rmt.plan(MEASURES, "一步到位")                       # 可复现
    m = {x["id"]: x for x in a["measures"]}
    assert m["M-02"]["start_month"] == 1 and m["M-03"]["start_month"] == 7   # 依赖按完成后开始、季度吸附
    assert m["M-01"]["start_month"] == 1 and a["exceptions"] == []
    three = {x["id"]: x for x in rmt.plan(MEASURES, "三阶段")["measures"]}
    assert three["M-03"]["start_month"] == 19 and three["M-03"]["phase"] == "长期"
    cap = rmt.plan(MEASURES, "一步到位", capacity=1)
    cm = {x["id"]: x for x in cap["measures"]}
    assert cm["M-01"]["start_month"] == 1 and cm["M-02"]["start_month"] == 4     # 每季度只能 1 项并行
    tight = rmt.plan(MEASURES, "三阶段", budget_years=1)
    assert {e["id"] for e in tight["exceptions"]} == {"M-03"} and tight["exceptions"][0]["kind"] == "budget"
    dl = rmt.plan([{**MEASURES[0], "months": 9}], "一步到位", deadline_q=2)
    assert dl["exceptions"][0]["kind"] == "deadline"
    assert "改期" in a["explanation"] and len(a["hash"]) == 16
    with pytest.raises(rmt.RoadmapError):
        rmt.plan(MEASURES, "随便排")


def test_schedule_preview_accept_and_restore(proj):
    """AC-p59-plan-pack-14：原 / 新对照预览不落库，接受才写回，可恢复 Agent 起草版。"""
    code, member, _ = proj
    pv = member.post(_u(code, "schedule"), json={"template": "一步到位"}).json()
    assert pv["changed"] == ["M-02", "M-03"] and _row({"rows": pv["after"]}, "M-02")["start_q"] == 1
    assert _row(member.get(_u(code, "table")).json(), "M-02")["start_q"] == 3            # 预览不落库
    assert member.post(_u(code, "schedule"), json={"template": "x"}).status_code == 422
    ok = member.post(_u(code, "schedule"), json={"template": "一步到位", "accept": True})
    assert ok.status_code == 200, ok.text
    assert _row(ok.json(), "M-02")["start_q"] == 1 and ok.json()["schedule"]["hash"] == pv["hash"]
    assert member.post(_u(code, "schedule"), json={"template": "一步到位", "accept": True}).status_code == 409
    back = member.post(_u(code, "restore"))
    assert back.status_code == 200, back.text
    assert _row(back.json(), "M-02")["start_q"] == 3
    assert {"plan.roadmap_schedule", "plan.roadmap_restore"} <= set(_actions(code))


def test_no_draft(proj):
    """AC-p59-plan-pack-02：路线图没有 Agent 起草版，空表、写接口 409。"""
    code = _new_project()
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    t = member.get(_u(code, "table")).json()
    assert t["rows"] == [] and t["agent_draft"] is False
    assert member.post(_u(code, "table"), json={"edits": [{"id": "M-01", "start_q": 2}]}).status_code == 409
    assert member.post(_u(code, "restore")).status_code == 409
