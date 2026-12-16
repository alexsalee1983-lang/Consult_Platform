"""六期 #1231（54-v4 n3-slides / n4-slides）：中期汇报、方案评审材料页的“预判问答”页签由 Agent 起草（不落库），人改后用。

中期汇报从顾问确认过的发现取要点（报告还没客户确认，草稿发现不取）；方案评审从目标方案、路线图和未定取舍点取。
模型只经网关；没接模型（演示）问答留空；严格档不在平台起草；审计不记问答原文。虚拟客户数据。
"""
import hashlib

import pytest
from sqlalchemy import select

from app.agents import call
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Deliverable, DeliverableSection, Finding, Project, QualityReview, SectionVersion
from app.project import slides_qa as sq
from app.services import gateway

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project


@pytest.fixture()
def proj():
    code = _new_project()
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    return code, member


def _seed(code: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add_all([
            Finding(project_id=p.id, fid="F-01", domain="值守", item="7×24 值守", conclusion="unmet", priority="高",
                    recommendation="建立夜间值守", status="confirmed"),
            Finding(project_id=p.id, fid="F-03", domain="度量", item="指标体系", conclusion="unmet", priority="高",
                    status="draft"),
        ])
        d5 = db.scalar(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.code == "D5"))
        s = DeliverableSection(deliverable_id=d5.id, seq=1, title="目标运营模型", current_version=1, created_by="t")
        db.add(s)
        db.flush()
        body = "建设分级值守的安全运营中心。"
        db.add(SectionVersion(section_id=s.id, version=1, body=body, char_count=len(body),
                              body_sha=hashlib.sha256(body.encode()).hexdigest(), author="t"))
        db.commit()
    _challenges(code)


CHALLENGE = ("## 挑战清单\n| 挑战者角色 | 可能的问题 | 当前稿件能否应对 | 建议补充 |\n|---|---|---|---|\n"
             "| 审计 | 这条差距出自哪条要求？ | 能 | 无 |\n")


def _challenges(code: str) -> None:
    """#1489：预判问答以质量评审的挑战清单为输入；给 D1、D4、D5 各补一次带挑战清单的已完成评审。"""
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        for d in db.scalars(select(Deliverable).where(Deliverable.project_id == p.id,
                                                      Deliverable.code.in_(("D1", "D4", "D5")))):
            db.add(QualityReview(project_id=p.id, deliverable_id=d.id, revision=d.revision, versions={},
                                 status="done", conclusion="pass", report=CHALLENGE, created_by="t"))
        db.commit()


def _fake(out: object, seen: list | None = None, demo: bool = False):
    def fake(db, code, message, **kw):
        if seen is not None:
            seen.append((code, message, kw.get("extra", "")))
        return call.Result(gateway.Completion(text="{}", model="m", demo=demo), out, "v", "standard")
    return fake


def test_midterm_qa_from_confirmed_findings_only(proj, monkeypatch):
    code, c = proj
    _seed(code)
    seen: list = []
    out = {"qa": [{"q": "为什么值守列高风险？", "a": "夜间无人值守 [F-01]。"}, {"q": "", "a": "空问题丢弃"}]}
    monkeypatch.setattr(sq.call, "call", _fake(out, seen))
    r = c.post(f"/api/projects/{code}/slides-qa/draft", json={"stage": "midterm"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert seen[0][0] == "report-writer" and "中期汇报" in seen[0][2]
    assert "[F-01]" in seen[0][1] and "F-03" not in seen[0][1]       # 草稿发现不进
    assert d["qa"] == [{"q": "为什么值守列高风险？", "a": "夜间无人值守 [F-01]。"}] and d["points"] >= 1
    with SessionLocal() as db:
        log = db.scalars(select(AuditLog).where(AuditLog.action == "slides_qa.draft",
                                                AuditLog.project_code == code)).all()
        assert log and "值守" not in str(log[-1].detail)


def test_review_qa_from_plan(proj, monkeypatch):
    code, c = proj
    _seed(code)
    seen: list = []
    monkeypatch.setattr(sq.call, "call", _fake({"qa": [{"q": "为什么先建运营中心？", "a": "见方案。"}]}, seen))
    r = c.post(f"/api/projects/{code}/slides-qa/draft", json={"stage": "review"})
    assert r.status_code == 200, r.text
    assert "方案评审" in seen[0][2] and "分级值守" in seen[0][1]


def test_no_points_409_and_bad_stage_422(proj, monkeypatch):
    code, c = proj
    monkeypatch.setattr(sq.call, "call", _fake({}))
    assert c.post(f"/api/projects/{code}/slides-qa/draft", json={"stage": "midterm"}).status_code == 409
    assert c.post(f"/api/projects/{code}/slides-qa/draft", json={"stage": "other"}).status_code == 422


def test_demo_and_model_error(proj, monkeypatch):
    code, c = proj
    _seed(code)
    monkeypatch.setattr(sq.call, "call", _fake(None, demo=True))
    d = c.post(f"/api/projects/{code}/slides-qa/draft", json={"stage": "midterm"}).json()
    assert d["demo"] and d["qa"] == []

    def boom(*a, **kw):
        raise gateway.GatewayError("down")
    monkeypatch.setattr(sq.call, "call", boom)
    assert c.post(f"/api/projects/{code}/slides-qa/draft", json={"stage": "midterm"}).status_code == 502


def test_strict_tier_not_drafted():
    code = _new_project(tier="strict")
    c = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    assert c.post(f"/api/projects/{code}/slides-qa/draft", json={"stage": "midterm"}).status_code == 422


def test_non_member_404(proj):
    code, _ = proj
    other = logged_in_client(app, create_user(("consultant",), {}))
    assert other.post(f"/api/projects/{code}/slides-qa/draft", json={"stage": "midterm"}).status_code == 404


def test_kickoff_qa_from_confirm_list(proj, monkeypatch):
    """启动会材料（54-v4 m1 “预判问答”页签）：要点取“请您确认”A～G 的建议值与来源，待补的也列出。"""
    code, c = proj
    _challenges(code)
    seen: list = []
    monkeypatch.setattr(sq.call, "call", _fake({"qa": [{"q": "会出测评结论吗？", "a": "不会，只做差距分析。"}]}, seen))
    r = c.post(f"/api/projects/{code}/slides-qa/draft", json={"stage": "kickoff"})
    assert r.status_code == 200, r.text
    assert "启动会" in seen[0][2]
    assert "[A " in seen[0][1] and "建议" in seen[0][1]
    assert r.json()["qa"] == [{"q": "会出测评结论吗？", "a": "不会，只做差距分析。"}]
