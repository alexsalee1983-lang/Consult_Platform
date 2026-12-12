"""六期 A115：⑮ 目标方案与实施路线图（D5 + D7 一个工作页、合成 Word、路线图出图、评审 PPT）。只用虚拟数据。

依据：docs/工作项编号.md A115；docs/项目交付整体框架.md ⑮、示意 36。
发现表沿用 A112 测试种子（test_gap_judgement._seed）：F-01 高风险不符合、F-03 部分符合、F-06 已签署不符合。
"""
import io

import pytest
from docx import Document
from pptx import Presentation
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Deliverable, DeliverableSection, Project, SectionVersion
from app.project import kb_writable, plan_d5d7

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project
from .test_gap_judgement import _seed

KB = {"D5": {1: "writable", 2: "weak"}, "D7": {1: "blocked"}}


def _kb_result() -> dict:
    ok = {"slot": "SOC-D5-ok", "layer": "依据", "state": "ok", "reasons": [], "checkpoint": "X.1"}
    weak = {"slot": "SOC-D5-staff", "layer": "方法", "state": "weak", "reasons": ["untrusted"], "checkpoint": "X.2"}
    miss = {"slot": "SOC-D7-basis", "layer": "依据", "state": "missing", "reasons": ["none"], "checkpoint": "X.3"}
    slots = {"writable": [ok], "weak": [ok, weak], "blocked": [miss]}
    return {"industry": "银行", "jurisdiction": "CN", "rate": 50, "chapter_list": [
        {"chapter": f"SOC.{dc}.ch{seq}", "title": "", "status": st, "slots": slots[st]}
        for dc, chs in KB.items() for seq, st in chs.items()]}


MEASURES = [
    {"id": "M-01", "title": "建立夜间值守", "priority": "高", "owner": "安全运营部", "period": "3 个月",
     "acceptance": "排班表与值守记录齐全", "phase": "短期", "start_month": 1, "months": 3, "gaps": ["F-01"]},
    {"id": "M-02", "title": "完善运营指标", "priority": "中", "owner": "待定", "period": "6 个月",
     "acceptance": "", "phase": "中期", "start_month": 7, "months": 6, "gaps": ["F-99"]},
    {"id": "M-03", "title": "建设自动化编排", "priority": "低", "owner": "信息科技部", "period": "12 个月",
     "acceptance": "编排覆盖主要告警场景", "phase": "长期", "start_month": 19, "months": 12, "gaps": []},
]


def _write(code: str, dcode: str, chapters: list[tuple[str, str]], structured: dict | None = None) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d = db.scalar(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.code == dcode))
        for i, (title, body) in enumerate(chapters, 1):
            s = DeliverableSection(deliverable_id=d.id, seq=i, title=title, current_version=1, created_by="t")
            db.add(s)
            db.flush()
            src = {"structured": structured} if structured is not None and i == 1 else {}
            db.add(SectionVersion(section_id=s.id, version=1, body=body, char_count=len(body), body_sha="0" * 64,
                                  sources=src, author="t"))
        db.commit()


@pytest.fixture()
def proj(monkeypatch):
    monkeypatch.setattr(kb_writable, "_run", lambda db, p, eng=None: ("SOC", _kb_result()))
    code = _new_project()
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    _seed(code)
    return code, member


def _url(code: str, tail: str) -> str:
    return f"/api/projects/{code}/plan/{tail}"


def _roadmap(code: str) -> None:
    _write(code, "D7", [("措施清单", "M-01 建立夜间值守"), ("短中长期路线图", "按短中长期排")],
           {"measures": MEASURES})


# ⑮ D5 + D7 一个工作页：两件各自的章节知识可写点、勉强章只出骨架、只放待你处理
def test_workpage_two_parts_and_todo(proj):
    code, member = proj
    _roadmap(code)
    r = member.get(_url(code, "workpage"))
    assert r.status_code == 200, r.text
    w = r.json()
    assert [x["code"] for x in w["parts"]] == ["D5", "D7"]
    d5 = {s["seq"]: s for s in w["parts"][0]["sections"]}
    assert [s["title"] for s in w["parts"][0]["sections"]][:2] == ["目标运营模型", "组织与人员测算"]
    assert d5[1]["mode"] == "write" and d5[1]["points"] == ["SOC-D5-ok"]
    assert d5[2]["mode"] == "skeleton" and "SOC-D5-staff" in d5[2]["skeleton"]
    d7 = {s["seq"]: s for s in w["parts"][1]["sections"]}
    assert d7[1]["mode"] == "blocked"
    kinds = {t["kind"] for t in w["todo"]}
    assert {"kb_weak", "kb_blocked", "elements", "untraced", "uncovered"} <= kinds
    assert all(t["count"] > 0 for t in w["todo"])
    assert w["roadmap"]["measures"] == 3


# 起草前再取一次可写状态：知识补齐后同一章由骨架变可写
def test_writable_refetched_before_drafting(proj):
    code, member = proj
    r = member.get(_url(code, "sections/D5/2/writable"))
    assert r.status_code == 200 and r.json()["mode"] == "skeleton" and "待顾问补写" in r.json()["skeleton"]
    KB["D5"][2] = "writable"
    try:
        r = member.get(_url(code, "sections/D5/2/writable"))
        assert r.json()["mode"] == "write" and r.json()["skeleton"] == ""
    finally:
        KB["D5"][2] = "weak"
    assert member.get(_url(code, "sections/D4/1/writable")).status_code == 404
    assert member.get(_url(code, "sections/D5/99/writable")).status_code == 404


# 路线图程序出图（短 / 中 / 长期）、项目包四要素校验、每项追溯 D4 发现编号
def test_roadmap_chart_elements_and_trace(proj):
    code, member = proj
    assert member.get(_url(code, "workpage")).json()["roadmap"]["bars"] == []          # D7 还没有结构化真源
    _roadmap(code)
    rm = member.get(_url(code, "workpage")).json()["roadmap"]   # #1204 下线独立路由，出图数据随工作页给
    assert [p["name"] for p in rm["phases"]] == ["短期", "中期", "长期"]
    assert [p["count"] for p in rm["phases"]] == [1, 1, 1]
    bars = {b["id"]: b for b in rm["bars"]}
    assert bars["M-01"]["start"] == 1 and bars["M-01"]["end"] == 3 and bars["M-01"]["missing"] == []
    assert set(bars["M-02"]["missing"]) == {"责任部门", "验收标准"}
    assert bars["M-01"]["trace"] == ["F-01"] and bars["M-01"]["untraced"] == []
    assert bars["M-02"]["untraced"] == ["F-99"] and bars["M-03"]["untraced"] == ["（没有对应发现）"]
    assert rm["horizon"] == 30
    assert rm["uncovered"] == ["F-03", "F-06"]                              # 不符合 / 部分符合但没有措施覆盖


# 导出合成一份 Word：D5 在前、D7 在后，章节编号不变，未签署标草稿
def test_combined_word(proj):
    code, member = proj
    assert member.get(_url(code, "export.docx")).status_code == 409        # 两件都还没有正文
    _write(code, "D5", [("目标运营模型", "建设统一的安全运营中心（虚拟）。")])
    _roadmap(code)
    r = member.get(_url(code, "export.docx"))
    assert r.status_code == 200, r.text
    doc = Document(io.BytesIO(r.content))
    text = "\n".join(p.text for p in doc.paragraphs)
    assert plan_d5d7.NAME in text
    assert text.index("建设统一的安全运营中心") < text.index("M-01 建立夜间值守")
    assert "D5-1" in text and "D7-2" in text
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "plan.export").order_by(AuditLog.id.desc())).first()
        assert a is not None and a.result == "allowed" and "安全运营中心" not in str(a.detail)


def test_combined_word_outward_blocked(proj):
    code, member = proj
    _write(code, "D5", [("目标运营模型", "经测评，该单位等保测评结论为符合。")])
    assert member.get(_url(code, "export.docx")).status_code == 422


# 一键生成评审 PPT（复用中期汇报抽页版式）
def test_review_pptx(proj):
    code, member = proj
    _write(code, "D5", [("目标运营模型", "建设统一的安全运营中心（虚拟）。")])
    _roadmap(code)
    r = member.get(_url(code, "review.pptx"))
    assert r.status_code == 200, r.text
    prs = Presentation(io.BytesIO(r.content))
    texts = "\n".join(sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.has_text_frame)
    tables = [[[c.text for c in row.cells] for row in sh.table.rows] for s in prs.slides for sh in s.shapes
              if sh.has_table]
    for title in ("目标方案要点", "实施路线图", "项目包", "请您评审"):
        assert title in texts
    assert "草稿" in texts
    gantt = next(t for t in tables if t[0][0] == "措施")
    assert gantt[1][0].startswith("M-01") and "■" in gantt[1][1]
    pack = next(t for t in tables if t[0][0] == "编号")
    assert pack[1][-1] == "F-01"


def test_non_member_404(proj):
    code, _ = proj
    other = logged_in_client(app, create_user(("consultant",), {}))
    for path in ("workpage", "export.docx", "review.pptx", "sections/D5/1/writable"):
        assert other.get(_url(code, path)).status_code == 404
