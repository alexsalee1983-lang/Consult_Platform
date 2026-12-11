"""六期 A117：⑰ 方案评审回流（借 A103 会议表 kind review）。只用虚拟数据。

依据：docs/工作项编号.md A117；docs/项目交付整体框架.md ⑰、示意 36 ⑰ 屏。
发现表沿用 A112 测试种子（test_gap_judgement._seed）：F-01、F-03 有差距。
"""
import io
import re

import pytest
from docx import Document
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, ChangeOrder, Deliverable, DeliverableSection, Job, Project, SectionVersion, User
from app.project import deliverables as dsvc
from app.project import plan_review, revise, stages, structured
from app.services import jobs

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project
from .test_gap_judgement import _seed

RET = "plan/review-return"
OPINION = "度量指标太多，建议精简到 8 个核心指标"
MEASURES = [
    {"id": "M-01", "title": "建立夜间值守", "priority": "高", "owner": "安全运营部", "period": "3 个月",
     "acceptance": "排班表与值守记录齐全", "phase": "短期", "start_month": 1, "months": 3, "gaps": ["F-01"]},
    {"id": "M-02", "title": "完善运营指标", "priority": "中", "owner": "安全运营部", "period": "6 个月",
     "acceptance": "指标月报连续三期", "phase": "中期", "start_month": 7, "months": 6, "gaps": ["F-03"]},
    {"id": "M-03", "title": "指标自动采集", "priority": "低", "owner": "信息科技部", "period": "6 个月",
     "acceptance": "主要指标自动出数", "phase": "中期", "start_month": 9, "months": 6, "gaps": ["F-03"],
     "depends": ["M-02"]},
]


def _setup(code: str, pm_name: str, roadmap: bool = True) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d5 = db.scalar(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.code == "D5"))
        for i, (title, body) in enumerate([("目标运营模型", "两级值守"), ("运营指标", "共 20 个指标")], 1):
            s = DeliverableSection(deliverable_id=d5.id, seq=i, title=title, current_version=1, created_by="t")
            db.add(s)
            db.flush()
            db.add(SectionVersion(section_id=s.id, version=1, body=body, char_count=len(body), body_sha="0" * 64,
                                  sources={}, author="t"))
        db.commit()
        if not roadmap:                                  # 严格档无书面同意不收交付件内容，只用直接种的 D5 章
            return
        user = db.scalar(select(User).where(User.username == pm_name))
        d7 = db.scalar(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.code == "D7"))
        dsvc.write_structured(db, user, p, d7, {"measures": MEASURES})
        db.commit()


@pytest.fixture()
def proj():
    code = _new_project()
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    pm_user = create_user(("consultant",), {code: "manager"})
    pm = logged_in_client(app, pm_user)
    _seed(code)
    _setup(code, pm_user[0])
    return code, member, pm


def _url(code: str, tail: str = "") -> str:
    return f"/api/projects/{code}/{RET}{tail}"


def _add(c, code: str, target: str, text: str = OPINION) -> dict:
    r = c.post(_url(code, "/opinions"), json={"text": text, "target": target})
    assert r.status_code == 200, r.text
    return r.json()


def _stale(code: str) -> set[str]:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        return {f"{d.code}-{s.seq}" for d in p.deliverables for s in d.sections if s.stale_reason}


# 验收 1、2：评审意见逐条处理（接受 / 变更单 / Agent 回改待审），确认前影响预览；路线图程序重排并提示资源冲突
def test_review_flow(proj):
    code, member, pm = proj
    assert member.get(_url(code)).json()["meeting"] is None
    m = member.post(_url(code)).json()
    assert m["kind"] == "review" and m["status"] == "open"
    assert member.post(_url(code)).json()["id"] == m["id"]                       # 未确认不重复建
    assert member.post(_url(code, "/opinions"), json={"text": "x", "target": "D9-1"}).status_code == 422
    assert member.post(_url(code, "/opinions"), json={"text": "x", "target": "D5-9"}).status_code == 422
    assert member.post(_url(code, "/opinions"), json={"text": "x", "target": "RM:M-99"}).status_code == 422
    bad = member.post(_url(code, "/opinions"), json={"text": "口令是 P@ssw0rd!2026 请勿外传", "target": "D5-1"})
    assert bad.status_code == 422
    rm = _add(member, code, "RM:M-02", "运营指标提前到短期")
    co = _add(member, code, "D5-1", "增加信用卡中心值班组，纳入两级值守")
    rw = _add(member, code, "D5-2")
    ac = _add(member, code, "D5-1", "目标模型图换成客户口径")
    assert rm["target_name"] == "路线图措施“完善运营指标”" and rw["target_name"] == "目标方案第 2 章"

    def mark(i: dict, **body) -> object:
        return member.post(_url(code, f"/items/{i['id']}"), json=body)
    assert mark(rm, result="maybe").status_code == 422
    assert mark(rm, result="accept").status_code == 422                          # 路线图调整要写起始月
    assert mark(rm, result="rework").status_code == 422                          # 回改要落到章
    assert mark(rm, result="accept", start_month=2, months=4).json()["start_month"] == 2
    assert mark(co, result="change_order").status_code == 200
    assert mark(rw, result="rework", value="保留 8 个核心指标").status_code == 200
    pv = member.get(_url(code, "/preview")).json()
    assert pv["unmarked"] == 1
    assert mark(ac, result="accept").status_code == 200
    pv = member.get(_url(code, "/preview")).json()
    kinds = [e["kind"] for e in pv["effects"]]
    assert {"change_order", "rework", "stale", "roadmap", "resource_conflict"} <= set(kinds)
    bar = next(b for b in pv["gantt"] if b["id"] == "M-02")
    assert bar["start"] == 2 and bar["end"] == 5 and bar["phase"] == "短期" and bar["before"] == [7, 12]
    assert pv["conflicts"]["resource"][0]["measures"] == ["M-01", "M-02"]       # 安全运营部第 2～3 月重叠
    assert pv["conflicts"]["depends"] == []
    assert _stale(code) == set()                                                # 预览不落库

    assert member.post(_url(code, "/confirm")).status_code == 403                # 只有项目经理
    r = pm.post(_url(code, "/confirm"))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "confirmed" and out["change_orders"] == 1 and len(out["rework_jobs"]) == 1
    assert {"D5-1", "D5-2"} <= _stale(code)
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        ms = {x["id"]: x for x in structured.load(db, p.id, "D7")["measures"]}
        assert (ms["M-02"]["start_month"], ms["M-02"]["months"], ms["M-02"]["phase"]) == (2, 4, "短期")
        assert db.scalar(select(ChangeOrder).where(ChangeOrder.project_id == p.id,
                                                   ChangeOrder.source == plan_review.SOURCE)) is not None
        job = db.scalar(select(Job).where(Job.kind == plan_review.JOB_KIND, Job.project_code == code))
        assert job is not None and OPINION in job.payload
        logs = list(db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                      AuditLog.action.like("plan.review%"))))
        assert logs and all(OPINION not in str(x.detail) and "信用卡" not in str(x.detail) for x in logs)
    assert member.post(_url(code, "/opinions"), json={"text": "再加一条", "target": "D5-1"}).status_code == 409
    assert pm.post(_url(code, "/confirm")).status_code == 409


# #1197：“涉及”改下拉，选项与校验提示只用中文名，不出现内部编号
def test_targets_dropdown_no_codes(proj):
    code, member, pm = proj
    member.post(_url(code))
    got = member.get(_url(code)).json()["targets"]
    pairs = {t["value"]: t["name"] for t in got}
    assert pairs["D5"] == "目标方案整件" and pairs["D5-2"] == "目标方案第 2 章　运营指标"
    assert pairs["RM:M-01"] == "路线图措施“建立夜间值守”" and "D7" in pairs
    code_re = re.compile(r"D\d|RM:|M-\d")
    assert not any(code_re.search(t["name"] + t["group"]) for t in got)
    for bad in ("D9-1", "D5-9", "RM:M-99", "随便写"):
        r = member.post(_url(code, "/opinions"), json={"text": "x", "target": bad})
        assert r.status_code == 422 and not code_re.search(r.json()["detail"]), r.text
    i = _add(member, code, "D5")
    r = member.post(_url(code, f"/items/{i['id']}"), json={"result": "rework"})
    assert r.status_code == 422 and not code_re.search(r.json()["detail"]), r.text
    rows = member.get(_url(code)).json()["table"]["rows"]
    assert rows[0][2] == "目标方案整件"


# 验收 3：评审意见处理表生成，作为 D5 + D7 合成 Word 的附件
def test_table_is_plan_appendix(proj):
    code, member, pm = proj
    member.post(_url(code))
    i = _add(member, code, "D5-2")
    member.post(_url(code, f"/items/{i['id']}"), json={"result": "accept"})
    got = member.get(_url(code)).json()
    assert got["table"]["head"][:3] == ["序号", "评审意见", "涉及"]
    assert got["table"]["rows"][0][1] == OPINION and got["table"]["rows"][0][3] == "接受"
    r = member.get(f"/api/projects/{code}/plan/export.docx")
    assert r.status_code == 200, r.text
    doc = Document(io.BytesIO(r.content))
    assert any(p.text.endswith("评审意见处理表") for p in doc.paragraphs)
    cells = {c.text for t in doc.tables for row in t.rows for c in row.cells}
    assert OPINION in cells and "目标方案第 2 章" in cells


# 验收 4：全部意见处理、回改结束、方案与制度定稿签字后，设计 → 验收关口变绿
def test_design_gate(proj, monkeypatch):
    code, member, pm = proj
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert stages.design_exit_missing(db, p) == []                         # 旧流程没开过回流不查
    member.post(_url(code))
    i = _add(member, code, "D5-2")
    gate = member.get(_url(code)).json()["gate"]
    assert gate["green"] is False and "评审意见还有 1 条没处理" in gate["missing"]
    member.post(_url(code, f"/items/{i['id']}"), json={"result": "rework"})
    assert pm.post(_url(code, "/confirm")).status_code == 200
    gate = member.get(_url(code)).json()["gate"]
    assert any("Agent 回改进行中" in x for x in gate["missing"])

    # Agent 回改：按意见改该章，写入新版本待审（模型不可用时由顾问按“需更新”改）
    monkeypatch.setattr(revise, "_rewrite", lambda db, user, project, d, seq, items: "精简后保留 8 个核心指标。")
    with SessionLocal() as db:
        job = db.scalar(select(Job).where(Job.kind == plan_review.JOB_KIND, Job.project_code == code))
        payload = __import__("json").loads(job.payload)
        job.status = "done"
        db.commit()
    plan_review._job(payload, jobs.JobContext(job_id=0, kind=plan_review.JOB_KIND, attempt=1, project_code=code,
                                              created_by=""))
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        s = next(s for d in p.deliverables if d.code == "D5" for s in d.sections if s.seq == 2)
        assert s.current_version == 2 and not s.stale_reason
        assert stages.design_exit_missing(db, p) == ["方案与制度定稿签字：D5、D6、D7 未签署"]
        p.phase = stages.DESIGN
        db.commit()
        assert stages.target(db, p) == stages.DESIGN                            # 关口未绿不出设计段
        for d in p.deliverables:
            if d.code in plan_review.CODES:
                d.status = "signed"
        db.commit()
        assert plan_review.gate(db, p)["green"] is True
        assert stages.target(db, p) > stages.DESIGN


# 验收 5：严格档不回流原文、不让 Agent 回改
def test_strict_no_text():
    code = _new_project("strict")
    pm_user = create_user(("consultant",), {code: "manager"})
    pm = logged_in_client(app, pm_user)
    _seed(code)
    _setup(code, pm_user[0], roadmap=False)
    pm.post(_url(code))
    i = _add(pm, code, "D5-2", "客户原话不该进平台")
    assert i["text"] == plan_review.STRICT_TEXT
    assert pm.post(_url(code, f"/items/{i['id']}"), json={"result": "rework"}).status_code == 422
    assert pm.post(_url(code, f"/items/{i['id']}"), json={"result": "change_order"}).status_code == 422
    assert pm.post(_url(code, f"/items/{i['id']}"), json={"result": "change_order", "value": "增加一个值班组"}
                   ).status_code == 200
    with SessionLocal() as db:
        assert "客户原话" not in str(db.scalars(select(SectionVersion.body)).all())
        from app.models import MeetingItem
        assert all("客户原话" not in (x.suggested + x.label) for x in db.scalars(select(MeetingItem)))
    rows = pm.get(_url(code)).json()["table"]["rows"]
    assert rows[0][1] == plan_review.STRICT_TEXT


# 路线图程序重排：依赖方顺延；客户要提前的措施早于它依赖的措施 → 依赖冲突，确认被拦
def test_reschedule_rules(proj):
    code, member, pm = proj
    r = plan_review.reschedule(MEASURES, {"M-02": (10, 3)})
    bars = {b["id"]: b for b in r["bars"]}
    assert bars["M-03"]["start"] == 10 and bars["M-03"]["moved"] and r["conflicts"]["depends"] == []
    r = plan_review.reschedule(MEASURES, {"M-03": (2, 3)})
    assert r["conflicts"]["depends"][0]["depends_on"] == "M-02"
    member.post(_url(code))
    i = _add(member, code, "RM:M-03", "自动采集提前做")
    member.post(_url(code, f"/items/{i['id']}"), json={"result": "accept", "start_month": 2})
    r = pm.post(_url(code, "/confirm"))
    assert r.status_code == 409 and "依赖冲突" in r.json()["detail"]


def test_non_member_404(proj):
    code, _, _ = proj
    other = logged_in_client(app, create_user(("consultant",), {}))
    assert other.get(_url(code)).status_code == 404
    assert other.post(_url(code)).status_code == 404
