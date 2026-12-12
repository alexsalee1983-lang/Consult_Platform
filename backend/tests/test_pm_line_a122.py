"""六期 A122：项目管理横线（页头进入）——主计划与关口预测、周报、问题与风险、变更单候选、催收。

验收表（docs/项目交付整体框架.md 第十节）第 7、8、28 行；虚拟客户数据，项目用 test_deliverables._new_project 现建。
"""
import io
from datetime import date, timedelta

import pytest
from docx import Document
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, ClientAck, Project, SelfEvalPack, SurveyPack
from app.project import pm_line

from .conftest import create_user, logged_in_client
from .test_contract_a40 import _card, _store
from .test_deliverables import _new_project
from .test_meetings_a103 import _mark, _mark_rest, _open

MILESTONES = "启动：第 1～2 周 启动会与 D1\n调研：第 3～5 周 现场调研\n分析：第 6～8 周 差距分析"
PERIOD = "2027-01-04 至 2027-03-29"


@pytest.fixture()
def proj():
    code = _new_project()
    _store(code, _card(period=PERIOD, milestones=MILESTONES))
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    pm = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    return code, member, pm


def _project(db, code: str) -> Project:
    return db.scalar(select(Project).where(Project.code == code))


def _kickoff(member, pm, code: str, **changes: str) -> None:
    """启动会回流：changes 里的键按“改为…”、值为空串的按“待定”，其余确认。"""
    m = _open(member, code)
    for key, value in changes.items():
        _mark(member, code, m, key, "change" if value else "pending", value)
    _mark_rest(member, code, m)
    r = pm.post(f"/api/projects/{code}/meetings/{m['id']}/confirm")
    assert r.status_code == 200, r.text


def _plan(code: str, today: date) -> dict:
    with SessionLocal() as db:
        return pm_line.plan(db, _project(db, code), today=today)


def _by_stage(plan: dict) -> dict:
    return {x["stage"]: x for x in plan["milestones"]}


# ---- 主计划与关口预测 ----

def test_plan_from_card_on_track(proj):
    code, _, _ = proj
    p = _plan(code, date(2027, 1, 6))
    ms = _by_stage(p)
    assert p["start"] == "2027-01-04" and p["week"] == 1
    assert [x["stage"] for x in p["milestones"]] == ["启动", "调研", "分析"]
    assert ms["启动"]["planned"] == "2027-01-17" and ms["启动"]["predicted"] == "2027-01-17"
    assert ms["分析"]["planned"] == "2027-02-28" and ms["分析"]["slip_days"] == 0
    assert p["finish"]["planned"] == "2027-02-28" and p["finish"]["predicted"] == "2027-02-28"
    assert all(x["status"] in ("current", "upcoming") for x in p["milestones"])


def test_blackout_from_kickoff_reflow_shifts_later_milestones(proj):
    """验收第 7 行：回流加不可用时段后主计划避开。"""
    code, member, pm = proj
    _kickoff(member, pm, code, blackout="2027-01-25 至 2027-01-31 年终决算封网")
    ms = _by_stage(_plan(code, date(2027, 1, 6)))
    assert ms["启动"]["predicted"] == "2027-01-17"                       # 不可用时段在启动之后，不动
    assert ms["调研"]["predicted"] == "2027-02-14" and ms["调研"]["slip_days"] == 7
    assert ms["分析"]["predicted"] == "2027-03-07"
    assert "不可用" in ms["调研"]["reason"]


def test_start_changed_at_kickoff_replans(proj):
    code, member, pm = proj
    _kickoff(member, pm, code, start="2027-01-11 至 2027-04-05")
    p = _plan(code, date(2027, 1, 12))
    assert p["start"] == "2027-01-11"
    assert _by_stage(p)["启动"]["planned"] == "2027-01-24"
    assert p["reflow_events"] >= 1


def test_late_phase_pushes_forecast(proj):
    code, _, _ = proj
    today = date(2027, 1, 20)                                            # 第 3 周还在启动
    ms = _by_stage(_plan(code, today))
    assert ms["启动"]["status"] == "late"
    assert ms["启动"]["predicted"] == (today + timedelta(days=7)).isoformat()
    assert ms["调研"]["slip_days"] == ms["启动"]["slip_days"] > 0
    with SessionLocal() as db:
        p = _project(db, code)
        p.phase = 1
        db.commit()
    ms = _by_stage(_plan(code, today))
    assert ms["启动"]["status"] == "done" and ms["调研"]["slip_days"] == 0


# ---- 问题与风险、变更单候选 ----

def test_pending_items_go_to_issues_and_extra_request_to_change_candidates(proj):
    code, member, pm = proj
    _kickoff(member, pm, code, escalation="", extra_requests="另需一次全行安全意识培训（虚拟）")
    with SessionLocal() as db:
        p = _project(db, code)
        iss = pm_line.issues(db, p, today=date(2027, 1, 20))
        ch = pm_line.change_candidates(db, p)
    labels = [x["text"] for x in iss["items"] if x["kind"] == "issue"]
    assert any("问题升级路径" in t and "待定" in t for t in labels)
    assert any(x["kind"] == "risk" and "启动" in x["text"] for x in iss["items"])   # 第 3 周未出启动
    assert ch["counts"]["candidate"] == 1
    assert ch["items"][0]["source"] == "启动会回流" and ch["items"][0]["status"] == "draft"


# ---- 催收 ----

def test_chase_three_kinds(proj):
    """验收第 8 行：资料按承诺日期进催收，接口人成为催收对象；确认、签字一起催。"""
    code, member, pm = proj
    _kickoff(member, pm, code, daily_contact="信息科技部 张工（虚拟）",
             materials="安全管理制度汇编：有，张工，2027-01-15")
    today = date(2027, 1, 18)
    with SessionLocal() as db:
        p = _project(db, code)
        sp = SurveyPack(project_id=p.id, code="P-01", pack_hash="x", tier="standard", qids=[], created_by="t")
        db.add(sp)
        db.flush()
        db.add(SelfEvalPack(project_id=p.id, pack_id=sp.id, code="S-01", respondent_role="安全负责人", pack_hash="x",
                            qids=[], due_date=date(2027, 1, 22), status="sent", created_by="t"))
        d5 = next(d for d in p.deliverables if d.code == "D5")
        d5.status = "signed"
        db.commit()
        out = pm_line.chase(db, p, today=today)
    kinds = {x["kind"] for x in out["items"]}
    assert {"资料", "确认"} <= kinds
    mat = next(x for x in out["items"] if x["kind"] == "资料" and x["due"] == "2027-01-15")
    assert mat["overdue"] is True and mat["contact"] == "信息科技部 张工（虚拟）"
    assert any(x["kind"] == "资料" and x["due"] == "2027-01-22" and not x["overdue"] for x in out["items"])
    assert any(x["kind"] == "确认" and "D5" in x["what"] for x in out["items"])
    assert out["counts"]["overdue"] >= 1
    with SessionLocal() as db:                                           # 登记客户确认后不再催
        p = _project(db, code)
        db.add(ClientAck(project_id=p.id, deliverable_code="D5", source="email", role="lead",
                         confirmed_on=today, scope="全文", created_by="t"))
        db.commit()
        assert not any(x["kind"] == "确认" for x in pm_line.chase(db, p, today=today)["items"])


# ---- 周报与接口 ----

def test_overview_and_weekly_report_export(proj):
    code, member, _ = proj
    r = member.get(f"/api/projects/{code}/pm")
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) >= {"plan", "issues", "change_orders", "chase", "summary"}
    w = member.get(f"/api/projects/{code}/pm/weekly-report").json()
    assert w["title"].startswith(code) and w["sections"] and "本周" in w["text"]
    with SessionLocal() as db:
        statuses = {d.status for d in _project(db, code).deliverables}
    assert statuses and any(s["heading"] == "节点状态" for s in w["sections"])
    edited = w["text"] + "\n人审补充：下周三现场访谈（虚拟）"
    x = member.post(f"/api/projects/{code}/pm/weekly-report/export", json={"text": edited})
    assert x.status_code == 200, x.text
    assert "wordprocessingml" in x.headers["content-type"]
    paras = "\n".join(p.text for p in Document(io.BytesIO(x.content)).paragraphs)
    assert "人审补充" in paras
    with SessionLocal() as db:
        log = db.scalar(select(AuditLog).where(AuditLog.project_code == code,
                                               AuditLog.action == "project.weekly_report_export"))
        assert log is not None and "人审补充" not in str(log.detail)


def test_weekly_report_export_guard_blocks_secret(proj):
    code, member, _ = proj
    r = member.post(f"/api/projects/{code}/pm/weekly-report/export",
                    json={"text": "周报\n数据库口令 password=Xk9#mQ2$vL7!pR4z"})
    assert r.status_code == 422


def test_non_member_404():
    code = _new_project()
    other = logged_in_client(app, create_user(("consultant",), {}))
    assert other.get(f"/api/projects/{code}/pm").status_code == 404
    assert other.get(f"/api/projects/{code}/pm/weekly-report").status_code == 404



def test_weekly_auto_final_without_exceptions(proj):
    """六期 G5 #1240（总成第 219 行人工收窄）：周报无例外自动定稿、导出前不必审；有问题风险或逾期催收才提示先看。"""
    code, member, _ = proj
    w = member.get(f"/api/projects/{code}/pm/weekly-report").json()
    ov = member.get(f"/api/projects/{code}/pm").json()
    n = len(ov["issues"]["items"]) + sum(1 for x in ov["chase"]["items"] if x["overdue"])
    assert w["exceptions"] == n and w["auto_final"] is (n == 0)
    assert ("无例外，已自动定稿" in w["note"]) is (n == 0)
    assert "人审" not in w["note"]
    from app.project import pm_line
    with SessionLocal() as db:
        p = _project(db, code)
        real = pm_line.overview
        try:
            pm_line.overview = lambda db_, p_, t_=None: {**real(db_, p_, t_), "issues": {"items": [
                {"kind": "issue", "text": "虚拟问题"}]}}
            w2 = pm_line.weekly_report(db, p)
        finally:
            pm_line.overview = real
    assert w2["auto_final"] is False and w2["exceptions"] >= 1 and "例外" in w2["note"]
