"""六期 #1788：总成附录 F.10 示范验收用例的后端条件（写入数据、审计、404）转 pytest。

只补 test_onsite_research_1585.py 没有覆盖的 AC；已覆盖的见 PR 描述对照表。虚拟客户数据，项目现建。
"""
import json
from datetime import date

from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, ResearchPoint
from app.project import research

from .conftest import create_user, logged_in_client
from .test_onsite_research_1585 import (_base, _note, _project, _run_jobs, _session, _survey, _wrap,  # noqa: F401
                                        proj)
from .test_deliverables import _new_project


def _rows(c, code: str) -> dict:
    mx = c.get(f"{_base(code)}/matrix").json()
    return mx, {r["checkpoint"]: {**r, "by": {x["source"]: x for x in r["cells"]}} for r in mx["rows"]}


def test_ac_ov_01_02_said_then_verified(proj):  # noqa: F811
    """AC-p59-onsite-ov-01：只有问卷答案 → 问卷格有说法、行已答未证；
    AC-p59-onsite-ov-02：又收到挂该检查点、与问卷一致的资料 → 两格证实、行已证实、覆盖率增加。"""
    code, lead, *_ , lu, _ = proj
    _session(lead, code, lead=lu)
    _survey(code, {"CP-X": ("oral", "B"), "CP-Y": ("oral", "")})
    _, rows = _rows(lead, code)
    assert rows["CP-X"]["by"]["survey"]["state"] == "said" and rows["CP-X"]["by"]["survey"]["state_name"] == "有说法"
    assert rows["CP-X"]["state_name"] == "已答未证"
    before = lead.get(f"{_base(code)}/matrix").json()["coverage"]["verified"]
    _survey(code, {"CP-X": ("extract", "B")})                           # 资料抽取，挂同一检查点、说法一致
    mx, rows = _rows(lead, code)
    assert rows["CP-X"]["by"]["survey"]["state"] == "verified" and rows["CP-X"]["by"]["docs"]["state"] == "verified"
    assert rows["CP-X"]["state_name"] == "已证实"
    assert mx["coverage"]["verified"] == before + 1


def test_ac_ov_03_two_depts_conflict_asks_each(proj):  # noqa: F811
    """AC-p59-onsite-ov-03：两部门要点说法相反 → 两格矛盾；两部门下一场会前“本场先确认”各多 1 题。"""
    code, lead, *_ , lu, _ = proj
    _survey(code, {"CP-Z": ("oral", "")})
    a = _session(lead, code, dept="信息科技部", lead=lu)
    b = _session(lead, code, dept="运营管理部", lead=lu)
    na = _session(lead, code, dept="信息科技部", day=date(2026, 12, 23), start=False)
    nb = _session(lead, code, dept="运营管理部", day=date(2026, 12, 23), start=False)
    with SessionLocal() as db:
        p = _project(db, code)
        for i, (m, dept) in enumerate(((a, "信息科技部"), (b, "运营管理部"))):
            db.add(ResearchPoint(project_id=p.id, code=f"I-9{i}-01", statement="虚拟要点", checkpoint="CP-Z", dept=dept,
                                 evidence_state="conflict", sessions=[m["id"]], status="confirmed"))
        db.commit()
        research.refresh_gap_asks(db, None, p)
    _, rows = _rows(lead, code)
    by = rows["CP-Z"]["by"]
    assert by["interview:信息科技部"]["state_name"] == "矛盾" and by["interview:运营管理部"]["state_name"] == "矛盾"
    asks = [x for x in lead.get(f"{_base(code)}/asks").json()["asks"] if x["checkpoint"] == "CP-Z"]
    assert sorted((x["dept"], x["kind"], x["target_session"]) for x in asks) == [
        ("信息科技部", "confirm", na["id"]), ("运营管理部", "confirm", nb["id"])]
    for s in (na, nb):
        first = lead.get(f"{_base(code)}/sessions/{s['id']}").json()["first_confirm"]
        assert [x["checkpoint"] for x in first].count("CP-Z") == 1


def test_ac_onsite_05_confirm_all_audit_codes_no_text(proj):  # noqa: F811
    """AC-p59-onsite-05：Shift+Y 全部认 → 高把握要点已认；审计记要点编号与动作，不记文字。"""
    code, lead, _, pm, lu, _ = proj
    s = _session(lead, code, lead=lu)
    _note(lead, code, s["id"], "fact", text="告警 7×24 值守", checkpoint="CP-1")
    _wrap(lead, code, s["id"])
    _run_jobs()
    pts = lead.get(f"{_base(code)}/points?session={s['id']}").json()
    want = sorted(p["code"] for g in pts["groups"] for p in g["points"])
    assert want
    r = lead.post(f"{_base(code)}/points/confirm-all", json={"session": s["id"]})
    assert r.status_code == 200 and r.json()["confirmed"] == len(want)
    assert lead.get(f"{_base(code)}/points?session={s['id']}").json()["pending"] == 0
    with SessionLocal() as db:
        log = db.scalars(select(AuditLog).where(AuditLog.action == "research.point_all", AuditLog.project_code == code)
                         .order_by(AuditLog.id.desc())).first()
    detail = json.loads(log.detail)
    assert sorted(detail["points"]) == want and detail["act"] == "confirm"
    assert "值守" not in log.detail                                     # 红线 4


def test_ac_ov_05_threshold_in_custom_diff_and_audit(proj):  # noqa: F811
    """AC-p59-onsite-ov-05：项目经理把阈值改为 60% → 第六条满足；交付设置“与默认不同的项”出现该项；审计记原值、新值。"""
    code, lead, _, pm, lu, _ = proj
    _survey(code, {"CP-1": ("oral", "B"), "CP-2": ("oral", "B"), "CP-3": ("oral", "B"), "CP-4": ("oral", "B"),
                   "CP-5": ("oral", "B")})
    _survey(code, {"CP-1": ("extract", "B"), "CP-2": ("extract", "B"), "CP-3": ("extract", "B")})
    _session(lead, code, lead=lu)                                         # 开过场次才算关口
    with SessionLocal() as db:
        assert any("未达 80%" in x for x in research.gate_missing(db, _project(db, code)))
    th = pm.get(f"/api/projects/{code}/customizations").json()["thresholds"]
    assert th == [{"key": "coverage_min", "name": "取证覆盖率阈值", "value": 0.8, "default": 0.8, "set_by": ""}]
    assert pm.post(f"{_base(code)}/coverage-threshold", json={"value": 0.6}).status_code == 200
    with SessionLocal() as db:
        assert not any("未达" in x for x in research.gate_missing(db, _project(db, code)))
        log = db.scalars(select(AuditLog).where(AuditLog.action == "research.coverage_min", AuditLog.project_code == code)
                         .order_by(AuditLog.id.desc())).first()
    d = json.loads(log.detail)
    assert d["old"] == 0.8 and d["new"] == 0.6
    th = lead.get(f"/api/projects/{code}/customizations").json()["thresholds"]
    assert th[0]["value"] == 0.6 and th[0]["default"] == 0.8 and th[0]["set_by"]


def test_ac_ov_06_standard_no_tech_column(proj):  # noqa: F811
    """AC-p59-onsite-ov-06：标准深度项目总览没有“技术验证”列。"""
    code, lead, *_ , lu, _ = proj
    _survey(code, {"CP-1": ("oral", "B")})
    _session(lead, code, lead=lu)
    mx = lead.get(f"{_base(code)}/matrix").json()
    assert all(c["key"] != "tech" and "技术验证" not in c["name"] for c in mx["columns"])


def test_ac_onsite_08_non_member_404_points_and_threshold():
    """AC-p59-onsite-08：非项目成员访问现场调研各接口一律 404（补要点、追问、阈值、交付设置定制）。"""
    code = _new_project()
    out = logged_in_client(app, create_user(("consultant",), {}))
    try:
        for url in ("points", "asks", "daily"):
            assert out.get(f"{_base(code)}/{url}").status_code == 404
        assert out.post(f"{_base(code)}/coverage-threshold", json={"value": 0.6}).status_code == 404
        assert out.get(f"/api/projects/{code}/customizations").status_code == 404
    finally:
        out.__exit__(None, None, None)
