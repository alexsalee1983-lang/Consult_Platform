"""六期 A230（issue 1529）：信息源地图与五条同步规则。

依据总成 v3.2 5.5“信息源地图”、《调研与数据同步优化方案》第二节 S1～S5、演示 v7 p59-sources 与“停用部门”弹框：
13 类主数据各一个源头；改全景字段前看影响；改后三种传法（级联 / 需更新 / 只提示）；
停用部门 = 改全景干系人（停用不删除，修订保留），日程、问卷级联，段落标需更新；启动会回流的部门落全景干系人。
"""
from datetime import date

import pytest
from sqlalchemy import func, select

from app.core.db import SessionLocal
from app.main import app
from app.models import (AuditLog, Deliverable, DeliverableSection, InterviewSchedule, Project, ProjectFactRevision,
                        SectionVersion)
from app.models.survey import SelfEvalPack, SurveyAnswer, SurveyPack

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project
from .test_meetings_a103 import _item, _mark, _mark_rest, _open

KEY = "stakeholders.departments"


@pytest.fixture()
def proj():
    code = _new_project()
    user = create_user(("consultant",), {code: "member"})
    c = logged_in_client(app, user)
    yield code, c
    c.__exit__(None, None, None)


def _pid(db, code: str) -> int:
    return db.scalar(select(Project.id).where(Project.code == code))


def _put(c, code: str, key: str, value: str) -> dict:
    rev = next(f for d in c.get(f"/api/projects/{code}/facts").json()["dimensions"] for f in d["fields"]
               if f["key"] == key)["revision"]
    r = c.put(f"/api/projects/{code}/facts/{key}", json={"value": value}, headers={"If-Match": str(rev)})
    assert r.status_code == 200, r.text
    return r.json()


def _section(db, pid: int, dcode: str, body: str, sources: dict | None = None) -> int:
    d = db.scalar(select(Deliverable).where(Deliverable.project_id == pid, Deliverable.code == dcode))
    seq = (db.scalar(select(func.max(DeliverableSection.seq)).where(DeliverableSection.deliverable_id == d.id)) or 0) + 1
    s = DeliverableSection(deliverable_id=d.id, seq=seq, title="一章", current_version=1, created_by="t")
    db.add(s)
    db.flush()
    db.add(SectionVersion(section_id=s.id, version=1, body=body, char_count=len(body), body_sha="x" * 64,
                          sources=sources or {}, author="t"))
    return s.id


def _seed(code: str) -> None:
    """虚拟客户：两个部门，审计部有 2 场访谈、1 份已发问卷、1 份已导入问卷（含答案）、1 段正文提到它。"""
    with SessionLocal() as db:
        pid = _pid(db, code)
        db.add(InterviewSchedule(project_id=pid, auto=[], status="sent", rev=3, sessions=[
            {"name": "张某", "role": "审计部负责人", "date": "2026-12-14", "start": "09:00", "end": "10:00"},
            {"name": "李某", "role": "审计部", "date": "2026-12-15", "start": "09:00", "end": "10:00"},
            {"name": "王某", "role": "信息科技部", "date": "2026-12-15", "start": "10:00", "end": "11:00"}]))
        pack = SurveyPack(project_id=pid, code="P-01", pack_hash="h" * 64, tier="standard", qids=[], created_by="t")
        db.add(pack)
        db.flush()
        for n, (role, st) in enumerate([("审计部", "sent"), ("审计部", "imported"), ("信息科技部", "sent")]):
            db.add(SelfEvalPack(project_id=pid, pack_id=pack.id, code=f"S-0{n + 1}", respondent_role=role,
                                pack_hash="h" * 64, qids=[], due_date=date(2026, 12, 20), status=st, created_by="t"))
        db.add(SurveyAnswer(project_id=pid, pack_id=pack.id, qid="SOC-ORG-001", control="ORG-1", respondent_role="审计部",
                            kind="closed", value="A"))
        _section(db, pid, "D3", "审计部负责内部审计。")
        _section(db, pid, "D3", "信息科技部负责运维。")
        db.commit()


# 信息源地图：13 类主数据各一个源头、五条规则；成员可看
def test_source_map_lists_13_classes_and_five_rules(proj):
    code, c = proj
    body = c.get(f"/api/projects/{code}/sources").json()
    assert len(body["rules"]) == 5 and body["rules"][0]["name"] == "一类一个源头"
    assert len(body["classes"]) == 13
    assert all(x["source"] and x["downstream"] and x["modes"] for x in body["classes"])
    assert {m for x in body["classes"] for m in x["modes"]} <= {"cascade", "stale", "notify"}
    dept = body["classes"][0]
    assert "部门" in dept["name"] and dept["source"] == "项目全景 › 干系人" and dept["fact_keys"] == [KEY]
    assert body["departments"] == []


def test_departments_parse_from_stakeholders(proj):
    code, c = proj
    _put(c, code, KEY, "信息科技部｜接口人（信息科技部）\n审计部|接口人（审计部）\n\n风险管理部")
    deps = c.get(f"/api/projects/{code}/sources").json()["departments"]
    assert [(d["name"], d["contact"], d["active"]) for d in deps] == [
        ("信息科技部", "接口人（信息科技部）", True), ("审计部", "接口人（审计部）", True), ("风险管理部", "", True)]


# 改前看影响 + 停用不删除：预览计数与实际一致；日程、问卷级联；段落标需更新；已收记录与修订保留
def test_retire_department_preview_matches_cascade(proj):
    code, c = proj
    _put(c, code, KEY, "信息科技部｜接口人（信息科技部）\n审计部｜接口人（审计部）")
    _seed(code)
    pre = c.get(f"/api/projects/{code}/departments/impact", params={"name": "审计部"}).json()
    counts = {x["kind"]: x["count"] for x in pre["impacts"]}
    assert counts == {"sessions": 2, "questionnaires": 1, "outlines": 2, "paragraphs": 1, "answers": 1}
    modes = {x["kind"]: x["mode"] for x in pre["impacts"]}
    assert modes["sessions"] == modes["questionnaires"] == modes["outlines"] == "cascade"
    assert modes["paragraphs"] == "stale" and modes["answers"] == "keep"
    rev = pre["revision"]
    assert c.post(f"/api/projects/{code}/departments/retire", json={"name": "审计部", "revision": rev - 1}
                  ).status_code == 409
    r = c.post(f"/api/projects/{code}/departments/retire", json={"name": "审计部", "revision": rev})
    assert r.status_code == 200, r.text
    assert {x["kind"]: x["count"] for x in r.json()["impacts"]} == counts
    with SessionLocal() as db:
        pid = _pid(db, code)
        sch = db.scalar(select(InterviewSchedule).where(InterviewSchedule.project_id == pid))
        assert [s["role"] for s in sch.sessions] == ["信息科技部"] and sch.rev == 4 and sch.status == "draft"
        st = {p.code: p.status for p in db.scalars(select(SelfEvalPack).where(SelfEvalPack.project_id == pid))}
        assert st == {"S-01": "superseded", "S-02": "imported", "S-03": "sent"}
        assert db.scalar(select(SurveyAnswer).where(SurveyAnswer.project_id == pid)) is not None
        secs = db.scalars(select(DeliverableSection).join(Deliverable).where(Deliverable.project_id == pid)
                          .order_by(DeliverableSection.seq)).all()
        assert [bool(s.stale_reason) for s in secs] == [True, False]
        revs = db.scalars(select(ProjectFactRevision).where(ProjectFactRevision.project_id == pid,
                                                            ProjectFactRevision.key == KEY)).all()
        assert len(revs) == 2                                                    # 修订保留，没有删行
        log = db.scalars(select(AuditLog).where(AuditLog.action == "facts.department_retire")).all()[-1]
        assert "审计部" not in str(log.detail)                                    # 审计不记原文
    deps = c.get(f"/api/projects/{code}/sources").json()["departments"]
    assert [(d["name"], d["active"]) for d in deps] == [("信息科技部", True), ("审计部", False)]
    assert "已退出调研" in deps[1]["note"]
    # 再停用同一部门：409；停用后影响为 0
    assert c.post(f"/api/projects/{code}/departments/retire",
                  json={"name": "审计部", "revision": rev + 1}).status_code == 409


# issue 1592：“审计部”不能误命中“内部审计部”的场次、问卷、答案与段落（无论内部审计部是否登记在干系人里）
@pytest.mark.parametrize("registered", [True, False])
def test_retire_department_exact_match(proj, registered):
    code, c = proj
    _put(c, code, KEY, "审计部" + ("\n内部审计部" if registered else ""))
    with SessionLocal() as db:
        pid = _pid(db, code)
        db.add(InterviewSchedule(project_id=pid, auto=[], status="draft", rev=1, sessions=[
            {"name": "张某", "role": "审计部负责人", "date": "2026-12-14", "start": "09:00", "end": "10:00"},
            {"name": "赵某", "role": "内部审计部", "date": "2026-12-15", "start": "09:00", "end": "10:00"},
            {"name": "钱某", "role": "内部审计部负责人", "date": "2026-12-15", "start": "10:00", "end": "11:00"}]))
        pack = SurveyPack(project_id=pid, code="P-01", pack_hash="h" * 64, tier="standard", qids=[], created_by="t")
        db.add(pack)
        db.flush()
        for n, role in enumerate(["审计部", "内部审计部"]):
            db.add(SelfEvalPack(project_id=pid, pack_id=pack.id, code=f"S-0{n + 1}", respondent_role=role,
                                pack_hash="h" * 64, qids=[], due_date=date(2026, 12, 20), status="sent", created_by="t"))
        db.add(SurveyAnswer(project_id=pid, pack_id=pack.id, qid="SOC-ORG-001", control="ORG-1",
                            respondent_role="内部审计部", kind="closed", value="A"))
        _section(db, pid, "D3", "内部审计部负责内部审计。")
        db.commit()
    pre = c.get(f"/api/projects/{code}/departments/impact", params={"name": "审计部"}).json()
    assert {x["kind"]: x["count"] for x in pre["impacts"]} == {
        "sessions": 1, "questionnaires": 1, "outlines": 1, "paragraphs": 0, "answers": 0}
    r = c.post(f"/api/projects/{code}/departments/retire", json={"name": "审计部", "revision": pre["revision"]})
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        pid = _pid(db, code)
        sch = db.scalar(select(InterviewSchedule).where(InterviewSchedule.project_id == pid))
        assert [s["role"] for s in sch.sessions] == ["内部审计部", "内部审计部负责人"]
        st = {p.code: p.status for p in db.scalars(select(SelfEvalPack).where(SelfEvalPack.project_id == pid))}
        assert st == {"S-01": "superseded", "S-02": "sent"}
        secs = db.scalars(select(DeliverableSection).join(Deliverable).where(Deliverable.project_id == pid)).all()
        assert not any(s.stale_reason for s in secs)


def test_retire_unknown_department_404(proj):
    code, c = proj
    _put(c, code, KEY, "信息科技部")
    assert c.get(f"/api/projects/{code}/departments/impact", params={"name": "不存在部"}).status_code == 404
    assert c.post(f"/api/projects/{code}/departments/retire",
                  json={"name": "不存在部", "revision": 1}).status_code == 404


# 改前看影响（一般字段）：引用该字段的段落数 = 保存后实际标“需更新”的段落数；结构性下游只提示
def test_fact_impact_preview_matches_stale(proj):
    code, c = proj
    with SessionLocal() as db:
        pid = _pid(db, code)
        _section(db, pid, "D3", "目标段", {"facts": {"drivers.reasons": 1}})
        _section(db, pid, "D4", "目标段二", {"facts": {"drivers.reasons": 1, "risks.risks": 2}})
        _section(db, pid, "D4", "无关段", {"facts": {"risks.risks": 1}})
        db.commit()
    pre = c.get(f"/api/projects/{code}/facts/drivers.reasons/impact").json()
    assert {x["kind"]: (x["count"], x["mode"]) for x in pre["impacts"]}["paragraphs"] == (2, "stale")
    _put(c, code, "drivers.reasons", "监管检查")
    with SessionLocal() as db:
        secs = db.scalars(select(DeliverableSection).join(Deliverable).where(Deliverable.project_id == _pid(db, code))
                          .order_by(Deliverable.code, DeliverableSection.seq)).all()
        assert sum(1 for s in secs if s.stale_reason) == 2
    assert c.get(f"/api/projects/{code}/facts/nope.nope/impact").status_code == 404


def test_stakeholder_impact_notifies_schedule_and_questionnaires(proj):
    code, c = proj
    _seed(code)
    pre = c.get(f"/api/projects/{code}/facts/{KEY}/impact").json()
    got = {x["kind"]: (x["count"], x["mode"]) for x in pre["impacts"]}
    assert got["sessions"] == (3, "notify") and got["questionnaires"] == (2, "notify")


# 启动会回流的部门与接口人直接落全景干系人
def test_kickoff_line_contacts_land_in_stakeholders():
    code = _new_project()
    pm = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    m = _open(pm, code)
    _mark(pm, code, m, "line_contacts", "change", "信息科技部：接口人（信息科技部）；审计部：接口人（审计部）")
    _mark_rest(pm, code, m)
    assert _item(m, "line_contacts")
    assert pm.post(f"/api/projects/{code}/meetings/{m['id']}/confirm").status_code == 200
    body = pm.get(f"/api/projects/{code}/facts").json()
    f = next(x for d in body["dimensions"] for x in d["fields"] if x["key"] == KEY)
    assert f["source_type"] == "meeting" and f["source_ref"] == "启动会回流"
    deps = pm.get(f"/api/projects/{code}/sources").json()["departments"]
    assert [(d["name"], d["contact"]) for d in deps] == [("信息科技部", "接口人（信息科技部）"), ("审计部", "接口人（审计部）")]


def test_non_member_404(proj):
    code, _ = proj
    other = logged_in_client(app, create_user(("consultant",), {}))
    assert other.get(f"/api/projects/{code}/sources").status_code == 404
    assert other.get(f"/api/projects/{code}/departments/impact", params={"name": "审计部"}).status_code == 404
    assert other.get(f"/api/projects/{code}/facts/{KEY}/impact").status_code == 404
    assert other.post(f"/api/projects/{code}/departments/retire", json={"name": "审计部", "revision": 1}
                      ).status_code == 404
