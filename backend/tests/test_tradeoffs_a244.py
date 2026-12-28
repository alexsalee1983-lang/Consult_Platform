"""六期 A244（总成 v3.5 5.14.1、附录 B #24）：取舍决策卡与选定联动。只用虚拟数据。

- 每个选项五项：做法、成本量级、周期、风险、对路线图的影响；同业做法引知识条目编号（带链接由前端出）。
- 建议项 + 理由、“须客户高层定 / 顾问可定”（项目经理切换）、选项五项行内改（卡未表决，版本 +1）。
- 选定（顾问可定的卡任一顾问；须客户高层定的卡只项目经理即会上记录人）→ 联动预览列将重写的目标方案章节、
  路线图任务数、进附录的未选项 → 确认后：目标方案对应章节、路线图已写章节、评审 PPT 标“需更新”；
  后台任务由方案与制度设计 Agent 重写目标方案章节，以“取舍重写”卡逐段给顾问确认，不静默替换；
  未选项进目标方案附录留痕（合成 Word 末尾“附录　取舍决策未选选项”）。
"""
import io
import json

import pytest
from docx import Document
from sqlalchemy import select

from app.agents import call
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Confirmation, Deliverable, DeliverableSection, Job, Project
from app.project import kb_writable
from app.project import tradeoffs as tr
from app.services import gateway, jobs

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project
from .test_gap_judgement import _seed
from .test_plan_a115 import MEASURES, _kb_result, _write


@pytest.fixture()
def proj(monkeypatch):
    monkeypatch.setattr(kb_writable, "_run", lambda db, p, eng=None: ("SOC", _kb_result()))
    code = _new_project()
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    pm = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    _seed(code)
    return code, member, pm


def _opt(key: str, text: str) -> dict:
    return {"key": key, "text": text, "cost": "中", "period": "2 个季度", "risk": f"{text}的风险",
            "roadmap": f"{text}：分类分级 2 个季度", "pros": "", "cons": "",
            "impact": {"D5": f"{text}测算", "D6": "", "D7": f"{text}项目包"}, "peer": ["K-0101"]}


def _card(code: str, decider: str = "consultant", section: int | None = 1) -> int:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        c = Confirmation(project_id=p.id, kind=tr.KIND, title="数据分类分级推进方式", agent=tr.AGENT_NAME,
                         agent_code=tr.AGENT, options=[_opt("A", "一步到位全行打标"), _opt("B", "先核心系统后推广"),
                                                       _opt("C", "按业务条线分批")],
                         recommendation="B", reason="先核心系统能在年中前完成定级打标", deliverable_code="D5",
                         section_seq=section, subject=tr.DECIDER_PREFIX + decider if decider else "")
        db.add(c)
        db.commit()
        return c.id


def _plan(code: str) -> None:
    _write(code, "D5", [("目标", "三年内建成数据安全管理体系（虚拟）。"), ("分类分级推进", "待取舍决策卡定后写。")])
    ms = [dict(m) for m in MEASURES]
    ms[0]["tradeoff"] = 0                       # 占位：真实卡号在测试里回填
    _write(code, "D7", [("措施清单", "M-01 建立夜间值守"), ("短中长期路线图", "按短中长期排")], {"measures": ms})


def _tag_measure(code: str, cid: int) -> None:
    from app.models import SectionVersion
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d = db.scalar(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.code == "D7"))
        s = db.scalar(select(DeliverableSection).where(DeliverableSection.deliverable_id == d.id,
                                                       DeliverableSection.seq == 1))
        v = db.scalar(select(SectionVersion).where(SectionVersion.section_id == s.id))
        src = dict(v.sources)
        ms = [dict(m) for m in src["structured"]["measures"]]
        ms[0]["tradeoff"] = cid
        src["structured"] = {"measures": ms}
        v.sources = src
        db.commit()


def _url(code: str, tail: str = "") -> str:
    return f"/api/projects/{code}/tradeoffs{tail}"


def _sections(code: str, dcode: str) -> dict[int, DeliverableSection]:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d = db.scalar(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.code == dcode))
        rows = db.scalars(select(DeliverableSection).where(DeliverableSection.deliverable_id == d.id)).all()
        for s in rows:
            db.expunge(s)
        return {s.seq: s for s in rows}


def _run_rewrite(code: str, monkeypatch, out: dict) -> None:
    def fake(db, agent, message, **kw):
        assert agent == tr.AGENT and kw["parse"] is call.json_object
        assert "先核心系统后推广" in message and "待取舍决策卡定后写" in message
        return call.Result(gateway.Completion(text="{}", model="m", demo=False), out, "v", "standard")
    monkeypatch.setattr(tr.call, "call", fake)
    with SessionLocal() as db:
        job = db.scalars(select(Job).where(Job.kind == tr.REWRITE_JOB, Job.project_code == code)
                         .order_by(Job.id.desc())).first()
        assert job is not None
        jobs.run(db, job)


# 五项选项、建议项与理由、须客户高层定 / 顾问可定、同业做法条目
def test_question_out_five_fields_and_decider(proj):
    code, member, _ = proj
    cid = _card(code, "exec")
    q = next(x for x in member.get(_url(code)).json()["questions"] if x["id"] == cid)
    o = q["options"][1]
    assert (o["text"], o["cost"], o["period"], o["risk"], o["roadmap"]) == (
        "先核心系统后推广", "中", "2 个季度", "先核心系统后推广的风险", "先核心系统后推广：分类分级 2 个季度")
    assert o["peer"] == ["K-0101"]
    assert q["recommendation"] == "B" and q["reason"].startswith("先核心系统")
    assert q["decider"] == "exec" and q["decider_name"] == "须客户高层定"


# Agent 起草按五项给选项，带同业做法条目、须谁定和对应目标方案章
def test_agent_parse_five_fields():
    p = tr._parse_question({"title": "日志平台", "recommendation": "B", "reason": "扩容即可", "decider": "consultant",
                            "section": 3, "options": [
                                {"text": "新建", "cost": "高", "period": "4 个季度", "risk": "建设期留存不一致",
                                 "roadmap": "日志任务 4 个季度", "peer": ["K-0201", "不是编号 很长很长很长很长很长很长很长很长很长"]},
                                {"text": "扩容现有", "cost": "低", "period": "3 个季度", "risk": "先统一口径",
                                 "roadmap": "日志任务 3 个季度"}]})
    assert p is not None
    assert p["options"][0]["cost"] == "高" and p["options"][0]["roadmap"] == "日志任务 4 个季度"
    assert p["options"][0]["peer"] == ["K-0201"] and p["options"][1]["peer"] == []
    assert p["decider"] == "consultant" and p["section"] == 3
    assert "成本量级" in tr.TASK and "对路线图的影响" in tr.TASK


# 选项五项行内改：卡未表决才可改，版本 +1；命中机密级检测拒收；审计只记卡号、字段名、版本
def test_edit_option_inline(proj):
    """AC-p59-plan-pack-05：行内改选项五项，卡新版本；审计记卡编号、字段名、版本，不记原文。"""
    code, member, _ = proj
    cid = _card(code)
    r = member.post(_url(code, f"/{cid}/option"), json={"key": "A", "cost": "高", "period": "3 个季度"})
    assert r.status_code == 200, r.text
    o = r.json()["options"][0]
    assert o["cost"] == "高" and o["period"] == "3 个季度" and o["ver"] == 2
    assert member.post(_url(code, f"/{cid}/option"), json={"key": "Z", "cost": "低"}).status_code == 422
    assert member.post(_url(code, f"/{cid}/option"), json={"key": "A", "text": ""}).status_code == 422
    r = member.post(_url(code, f"/{cid}/option"), json={"key": "A", "risk": "管理口令 password=Abc12345! 外泄"})
    assert r.status_code == 422
    with SessionLocal() as db:
        log = db.scalars(select(AuditLog).where(AuditLog.action == tr.EDIT_ACTION, AuditLog.result == "allowed")).all()
        det = json.loads(log[0].detail)
        assert len(log) == 1 and det["fields"] == ["cost", "period"] and det["version"] == 2
        assert "3 个季度" not in str(log[0].detail)
    assert member.post(_url(code, f"/{cid}"), json={"choice": "B"}).status_code == 200
    assert member.post(_url(code, f"/{cid}/option"), json={"key": "A", "cost": "低"}).status_code == 409


# 设为建议项 + 理由（理由必填）；“须客户高层定 / 顾问可定”只项目经理切换
def test_recommend_and_decider(proj):
    """AC-p59-plan-pack-07：建议项不写理由拦截；须谁定只有项目经理能切，成员 403。"""
    code, member, pm = proj
    cid = _card(code)
    assert member.post(_url(code, f"/{cid}/recommend"), json={"key": "C", "reason": ""}).status_code == 422
    assert member.post(_url(code, f"/{cid}/recommend"), json={"key": "D", "reason": "x"}).status_code == 422
    r = member.post(_url(code, f"/{cid}/recommend"), json={"key": "C", "reason": "条线口径已统一"})
    assert r.status_code == 200 and r.json()["recommendation"] == "C" and r.json()["reason"] == "条线口径已统一"
    assert member.post(_url(code, f"/{cid}/decider"), json={"decider": "exec"}).status_code == 403
    assert pm.post(_url(code, f"/{cid}/decider"), json={"decider": "boss"}).status_code == 422
    r = pm.post(_url(code, f"/{cid}/decider"), json={"decider": "exec"})
    assert r.status_code == 200 and r.json()["decider_name"] == "须客户高层定"


# 须客户高层定的卡：顾问不能在方案材料里直接选，由项目经理（会上记录人）选；通用确认卡入口同样拦
def test_exec_card_only_manager_records(proj):
    code, member, pm = proj
    cid = _card(code, "exec")
    assert member.post(_url(code, f"/{cid}"), json={"choice": "B"}).status_code == 403
    assert member.post(f"/api/confirmations/{cid}/resolve", json={"choice": "B"}).status_code == 403
    assert pm.post(_url(code, f"/{cid}"), json={"choice": "B"}).status_code == 200


# 联动预览：列出将重写的目标方案章节、路线图任务数、进附录的未选项
def test_preview_lists_linkage(proj):
    """AC-p59-plan-pack-10：选定前联动预览（章节、路线图任务数、附录未选项），不落库。"""
    code, member, _ = proj
    _plan(code)
    cid = _card(code, section=2)
    _tag_measure(code, cid)
    r = member.get(_url(code, f"/{cid}/preview?choice=B"))
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["sections"] == [{"seq": 2, "title": "分类分级推进"}]
    assert v["roadmap_tasks"] == 1 and v["appendix"] == ["A", "C"]
    assert v["roadmap"] == "先核心系统后推广：分类分级 2 个季度"
    assert v["badges"] == ["目标方案", "整改建议路线图", "评审 PPT"]


# 选定 → 目标方案对应章、路线图、评审 PPT 标“需更新”；Agent 重写稿以卡逐段确认，原文不动；采用后才写新版本
def test_choose_links_rewrite_and_confirm_per_section(proj, monkeypatch):
    """AC-p59-plan-pack-11：选定后标需更新，重写稿逐段采用，不静默替换。"""
    code, member, _ = proj
    _plan(code)
    cid = _card(code, section=2)
    r = member.post(_url(code, f"/{cid}"), json={"choice": "B"})
    assert r.status_code == 200, r.text
    d5, d7 = _sections(code, "D5"), _sections(code, "D7")
    assert d5[2].stale_reason == tr.STALE_REASON and d5[1].stale_reason == ""
    assert all(s.stale_reason == tr.STALE_REASON for s in d7.values())
    v = member.get(_url(code)).json()
    assert v["badges"] == {"D5": True, "D7": True, "review_ppt": True}
    _run_rewrite(code, monkeypatch, {"sections": [
        {"seq": 2, "body": "先核心系统完成定级打标，再按同一口径推广到其余系统（虚拟）。"},
        {"seq": 1, "body": "不在受影响范围的章不收"}]})
    assert _sections(code, "D5")[2].current_version == 1                     # 不静默替换
    v = member.get(_url(code)).json()
    rw = v["rewrites"]
    assert len(rw) == 1 and rw[0]["seq"] == 2 and "先核心系统完成定级打标" in rw[0]["body"]
    assert rw[0]["original"] == "待取舍决策卡定后写。"
    r = member.post(f"/api/confirmations/{rw[0]['id']}/resolve", json={"choice": "A"})
    assert r.status_code == 200, r.text
    s = _sections(code, "D5")[2]
    assert s.current_version == 2 and s.stale_reason == ""
    assert member.get(_url(code)).json()["rewrites"] == []
    assert member.get(_url(code)).json()["badges"]["D5"] is False


# 顾问选“保留原文”：不写新版本，本章复核过（清需更新）
def test_rewrite_keep_original(proj, monkeypatch):
    """AC-p59-plan-pack-11：保留原文不写新版本。"""
    code, member, _ = proj
    _plan(code)
    cid = _card(code, section=2)
    member.post(_url(code, f"/{cid}"), json={"choice": "B"})
    _run_rewrite(code, monkeypatch, {"sections": [{"seq": 2, "body": "先核心系统完成定级打标（虚拟）。"}]})
    rid = member.get(_url(code)).json()["rewrites"][0]["id"]
    assert member.post(f"/api/confirmations/{rid}/resolve", json={"choice": "B"}).status_code == 200
    s = _sections(code, "D5")[2]
    assert s.current_version == 1 and s.stale_reason == ""


# 未选项进目标方案附录留痕：视图列出，合成 Word 末尾“附录　取舍决策未选选项”
def test_unselected_options_into_appendix(proj):
    """AC-p59-plan-pack-10：未选项进目标方案附录。"""
    code, member, _ = proj
    _plan(code)
    cid = _card(code)
    member.post(_url(code, f"/{cid}"), json={"choice": "B"})
    ap = member.get(_url(code)).json()["appendix"]
    assert [x["key"] for x in ap] == ["A", "C"] and ap[0]["title"] == "数据分类分级推进方式"
    assert ap[0]["text"] == "一步到位全行打标" and ap[0]["chosen"] == "B"
    r = member.get(f"/api/projects/{code}/plan/export.docx")
    assert r.status_code == 200, r.text
    text = "\n".join(p.text for p in Document(io.BytesIO(r.content)).paragraphs)
    assert "取舍决策未选选项" in text and "一步到位全行打标" in text and "按业务条线分批" in text


def test_new_endpoints_other_project_404(proj):
    code, _, _ = proj
    cid = _card(code)
    other = logged_in_client(app, create_user(("consultant",), {}))
    assert other.post(_url(code, f"/{cid}/option"), json={"key": "A", "cost": "低"}).status_code == 404
    assert other.post(_url(code, f"/{cid}/recommend"), json={"key": "A", "reason": "x"}).status_code == 404
    assert other.post(_url(code, f"/{cid}/decider"), json={"decider": "exec"}).status_code == 404
