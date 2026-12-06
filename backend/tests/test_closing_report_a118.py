"""六期 A118：⑱ D8 结项汇报（汇报对象人填、结论先行、要点只取客户确认版、预判问答、回避话题不出现、写入 D8 导出 PPT）。

联动第 25 条（docs/项目交付整体框架.md）：D8 要点只取客户确认版，回避话题不出现。虚拟客户数据。
"""
import hashlib
import io

import pytest
from pptx import Presentation
from sqlalchemy import select

from app.agents import call
from app.core.db import SessionLocal
from app.main import app
from app.models import (AuditLog, Deliverable, DeliverableSection, Finding, Meeting, MeetingItem, Project,
                        SectionVersion)
from app.project import closing_report as cr
from app.services import gateway

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project


@pytest.fixture()
def proj():
    code = _new_project()
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    return code, member


def _project(db, code: str) -> Project:
    return db.scalar(select(Project).where(Project.code == code))


def _seed(code: str, sign: tuple[str, ...] = ("D4", "D5")) -> None:
    with SessionLocal() as db:
        p = _project(db, code)
        db.add_all([
            Finding(project_id=p.id, fid="F-01", domain="值守", item="7×24 值守", conclusion="unmet", priority="高",
                    recommendation="建立夜间值守", status="confirmed"),
            Finding(project_id=p.id, fid="F-02", domain="外包", item="外包商管理", conclusion="partial", priority="中",
                    recommendation="外包合同补安全条款", status="confirmed"),
            Finding(project_id=p.id, fid="F-03", domain="度量", item="指标体系", conclusion="unmet", priority="高",
                    status="draft"),                               # 草稿不进汇报
        ])
        d5 = db.scalar(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.code == "D5"))
        s = DeliverableSection(deliverable_id=d5.id, seq=1, title="目标运营模型", current_version=1, created_by="t")
        db.add(s)
        db.flush()
        body = "建设分级值守的安全运营中心。其余略。"
        db.add(SectionVersion(section_id=s.id, version=1, body=body, char_count=len(body),
                              body_sha=hashlib.sha256(body.encode()).hexdigest(), author="t"))
        for d in p.deliverables:
            if d.code in sign:
                d.status = "signed"
        db.commit()


def _kickoff(code: str) -> None:
    with SessionLocal() as db:
        p = _project(db, code)
        m = Meeting(project_id=p.id, kind="kickoff", status="confirmed", created_by="t")
        db.add(m)
        db.flush()
        db.add_all([
            MeetingItem(meeting_id=m.id, category="C", key="exec_audience", label="高层汇报对象",
                        suggested="分管副行长", result="change", value="分管副行长与信息科技部总经理"),
            MeetingItem(meeting_id=m.id, category="C", key="decision", label="决策机制", suggested="科技委员会",
                        result="confirm"),
            MeetingItem(meeting_id=m.id, category="C", key="daily_contact", label="日常接口人", suggested="科技部专员",
                        result="confirm"),
        ])
        db.commit()


def _fake(out: dict, seen: list | None = None):
    def fake(db, code, message, **kw):
        if seen is not None:
            seen.append((code, message))
        return call.Result(gateway.Completion(text="{}", model="m", demo=False), out, "v", "standard")
    return fake


def test_view_takes_audience_from_kickoff_c_and_lists_unconfirmed_sources(proj):
    code, c = proj
    _kickoff(code)
    _seed(code, sign=("D4",))
    r = c.get(f"/api/projects/{code}/closing-report")
    assert r.status_code == 200, r.text
    v = r.json()
    assert [a["key"] for a in v["audience_candidates"]] == ["exec_audience", "decision"]   # 只取汇报相关的 C 类
    assert v["audience_candidates"][0]["value"] == "分管副行长与信息科技部总经理"            # 改后值
    assert {m["code"] for m in v["missing"]} == {"D5", "D7"}                              # 未签署的不取
    assert v["export"].endswith("/deliverables/D8/export?format=pptx")


def test_draft_conclusion_first_only_confirmed_points_and_avoids_topics(proj, monkeypatch):
    code, c = proj
    _seed(code)
    seen: list = []
    out = {"conclusion": "值守与外包两项差距需优先整改 [F-01]。",
           "qa": [{"q": "夜间值守要多少人？", "a": "按 D5 测算 [F-01]。"},
                  {"q": "外包商怎么管？", "a": "合同补条款 [F-02]。"}]}
    monkeypatch.setattr(cr.call, "call", _fake(out, seen))
    r = c.post(f"/api/projects/{code}/closing-report/draft",
               json={"audience": "分管副行长", "minutes": 20, "avoid": ["外包"]})
    assert r.status_code == 200, r.text
    d = r.json()
    assert seen[0][0] == "report-writer"
    text = " ".join([d["conclusion"], *d["gap"], *d["plan"], *(q["q"] + q["a"] for q in d["qa"])])
    assert "外包" not in text                                         # 回避话题不出现
    assert "F-03" not in text and "[F-01]" in " ".join(d["gap"])      # 只取确认过的发现
    assert any("D5" in x for x in d["plan"])
    assert d["removed"] == 3 and len(d["qa"]) == 1 and d["pages"] == 6
    with SessionLocal() as db:
        log = db.scalars(select(AuditLog).where(AuditLog.action == "closing_report.draft",
                                                AuditLog.project_code == code)).all()
        assert log and "分管副行长" not in str(log[-1].detail) and "外包" not in str(log[-1].detail)


def test_draft_needs_client_confirmed_version(proj, monkeypatch):
    code, c = proj
    _seed(code, sign=())
    monkeypatch.setattr(cr.call, "call", _fake({}))
    r = c.post(f"/api/projects/{code}/closing-report/draft", json={"minutes": 30})
    assert r.status_code == 409


def test_strict_tier_not_drafted_on_platform():
    code = _new_project("strict")
    c = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    r = c.post(f"/api/projects/{code}/closing-report/draft", json={"minutes": 30})
    assert r.status_code == 422


def test_guard_blocks_secrets_in_avoid_topics(proj, monkeypatch):
    code, c = proj
    _seed(code)
    monkeypatch.setattr(cr.call, "call", _fake({}))
    r = c.post(f"/api/projects/{code}/closing-report/draft",
               json={"minutes": 30, "avoid": ["password=Abc12345!xyz"]})
    assert r.status_code == 422


def test_write_d8_four_chapters_and_export_pptx(proj):
    code, c = proj
    _seed(code)
    r = c.post(f"/api/projects/{code}/closing-report/write",
               json={"audience": "分管副行长", "minutes": 30, "avoid": ["外包"],
                     "conclusion": "值守差距需优先整改 [F-01]。",
                     "qa": [{"q": "外包商怎么办？", "a": "略"}, {"q": "多久整改完？", "a": "按路线图分三阶段。"}]})
    assert r.status_code == 200, r.text
    assert r.json()["written"] == 4 and r.json()["removed"] == 2
    with SessionLocal() as db:
        d8 = db.scalar(select(Deliverable).where(Deliverable.project_id == _project(db, code).id,
                                                 Deliverable.code == "D8"))
        titles = [s.title for s in sorted(d8.sections, key=lambda s: s.seq)]
        bodies = "\n".join(s.versions[-1].body for s in d8.sections)
    assert titles == list(cr.CHAPTERS)
    assert "外包" not in bodies and "多久整改完" in bodies and "分管副行长" in bodies
    again = c.post(f"/api/projects/{code}/closing-report/write",
                   json={"audience": "分管副行长", "minutes": 30, "avoid": ["外包"],
                         "conclusion": "值守差距需优先整改 [F-01]。", "qa": [{"q": "多久整改完？", "a": "按路线图分三阶段。"}]})
    assert again.status_code == 200 and again.json()["written"] == 0               # 内容相同不新建版本
    x = c.get(f"/api/projects/{code}/deliverables/D8/export?format=pptx")
    assert x.status_code == 200, x.text
    assert len(Presentation(io.BytesIO(x.content)).slides) >= 4


def test_write_rejects_conclusion_with_avoided_topic_and_foreign_outline(proj):
    code, c = proj
    _seed(code)
    r = c.post(f"/api/projects/{code}/closing-report/write",
               json={"minutes": 30, "avoid": ["外包"], "conclusion": "外包问题最突出。"})
    assert r.status_code == 422
    with SessionLocal() as db:
        d8 = db.scalar(select(Deliverable).where(Deliverable.project_id == _project(db, code).id,
                                                 Deliverable.code == "D8"))
        db.add(DeliverableSection(deliverable_id=d8.id, seq=1, title="交付链起草的章", current_version=1,
                                  created_by="t"))
        db.commit()
    r = c.post(f"/api/projects/{code}/closing-report/write", json={"minutes": 30, "conclusion": "结论。"})
    assert r.status_code == 409


def test_pages_follow_minutes():
    assert cr.pages_for(5) == cr.MIN_PAGES and cr.pages_for(30) == 10 and cr.pages_for(180) == cr.MAX_PAGES


def test_draft_model_error_returns_502_and_demo_falls_back_to_program_conclusion(proj, monkeypatch):
    code, c = proj
    _seed(code)

    def boom(*a, **kw):
        raise gateway.GatewayError("down")
    monkeypatch.setattr(cr.call, "call", boom)
    assert c.post(f"/api/projects/{code}/closing-report/draft", json={"minutes": 30}).status_code == 502

    def demo(*a, **kw):
        return call.Result(gateway.Completion(text="", model="demo", demo=True), None, "v", "standard")
    monkeypatch.setattr(cr.call, "call", demo)
    d = c.post(f"/api/projects/{code}/closing-report/draft", json={"minutes": 30}).json()
    assert d["demo"] and d["qa"] == [] and d["conclusion"].startswith("本次差距分析")
