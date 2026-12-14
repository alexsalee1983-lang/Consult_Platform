"""五期 A80：模型输入补全（交付链数据流审计 20261203 第三节第 3、4、10、13 条）。

- 第 4 条：项目卡的合同范围、不包含项、关键干系人取要点卡已核对字段（经 project.read），严格档不给。
- 第 3 条：答案池已确认 / 自动确认的事实成要点块进 D3 起草（带渠道、来源、题号），严格档跳过。
- 第 10 条：D5 / D6 / D7 起草前给已确认发现摘要；D6 / D7 结构化写入的差距清单取发现表真源；D8 的 D5 要点读结构化真源。
- 第 13 条：改稿事实更正命中 D3 带编号事实时发“事实更正”卡，选 A 平台改 D3 结构化真源。
"""
from __future__ import annotations

import secrets
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import Confirmation, ContractCard, Project, User
from app.models.survey import SurveyAnswer, SurveyPack, SurveyQuestion
from app.project import briefing, deliverables, findings, runs, structured
from app.agents import runtime

from .conftest import create_user, logged_in_client
from .test_assessment import GAP
from .test_deliverables import _base
from .test_deliverables import _new_project as _new_dlv_project
from .test_runs import _new_project, _note, _run, _work, model, proj  # noqa: F401  （fixture）


def _project(code: str) -> tuple:
    db = SessionLocal()
    return db, db.scalar(select(Project).where(Project.code == code))


def _member(code: str, role: str = "member") -> User:
    name = create_user(("consultant",), {code: role})[0]
    with SessionLocal() as db:
        return db.scalar(select(User).where(User.username == name))


# ---- 第 4 条：项目卡合同范围 ----

def _checked_card(code: str, fields: dict) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add(ContractCard(project_id=p.id, version=1, basis_kind="contract", status="checked", fields=fields,
                            created_by="t", checked_by="t"))
        db.commit()


def test_project_card_contract_scope_from_checked_card() -> None:
    code = _new_project()
    user = _member(code)
    with SessionLocal() as db:
        card = runtime.project_card(db, db.merge(user), "solution-designer", code)
    assert "平台暂未录入" not in card and "合同范围、关键干系人：要点卡尚未核对" in card
    _checked_card(code, {
        "scope": {"value": "SOC 监测流程设计\n运营指标体系", "state": "verified", "source": "合同"},
        "exclusions": {"value": "安全设备采购", "state": "clarify", "source": "合同"},   # 待澄清的不算
        "roles": {"value": "甲方：信息科技部负责人\n乙方：项目经理", "state": "verified", "source": "合同"},
    })
    with SessionLocal() as db:
        card = runtime.project_card(db, db.merge(user), "solution-designer", code)
    assert "- 合同范围：包含：SOC 监测流程设计；运营指标体系；不包含：（要点卡未写明）" in card
    assert "- 关键干系人（角色）：甲方：信息科技部负责人；乙方：项目经理" in card
    assert "安全设备采购" not in card and "平台暂未录入" not in card


def test_strict_project_card_has_no_contract_lines() -> None:
    code = _new_project("strict")
    user = _member(code)
    _checked_card(code, {"scope": {"value": "SOC 监测流程设计", "state": "verified", "source": "手填"}})
    with SessionLocal() as db:
        card = runtime.project_card(db, db.merge(user), "solution-designer", code)
    assert "严格保护" in card and "合同范围" not in card and "SOC 监测流程设计" not in card


# ---- 第 3 条：答案池进 D3 ----

def _answers(code: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        for qid, label in (("SOC-ORG-901", "有专人 7×24 值守"), ("SOC-TEC-902", "已接入核心日志源"),
                           ("SOC-PRC-903", "有书面分级标准"), ("SOC-PRC-904", "有复盘机制")):
            if db.scalar(select(SurveyQuestion.id).where(SurveyQuestion.qid == qid)) is None:
                db.add(SurveyQuestion(qid=qid, control=qid[:7], kind="closed", text="现状",
                                      options=[{"key": "A", "label": label}, {"key": "B", "label": "没有"}]))
        pack = SurveyPack(project_id=p.id, code=f"P-{secrets.token_hex(3)}", pack_hash="0" * 64, tier=p.tier,
                          qids=[], created_by="t")
        db.add(pack)
        db.flush()

        def add(qid: str, status: str, **kw) -> None:
            db.add(SurveyAnswer(project_id=p.id, pack_id=pack.id, qid=qid, control=qid[:7], kind="closed",
                                respondent_role=kw.pop("role", "安全运营负责人"), value="A", fact_status=status, **kw))

        add("SOC-ORG-901", "confirmed", channel="onsite", source="evidence", confirmed_role="信息科技部负责人")
        add("SOC-TEC-902", "auto", channel="prefill", source="document")
        add("SOC-PRC-903", "pending", channel="self_assess", source="self")                  # 待确认不给
        add("SOC-PRC-904", "confirmed", channel="onsite", source="oral", conflict=True)       # 矛盾不给
        db.commit()


def test_answer_points_confirmed_and_auto_only() -> None:
    code = _new_project()
    _answers(code)
    db, p = _project(code)
    try:
        text = briefing.answer_points(db, p)
        assert text.startswith(briefing.ANSWER_MARK)
        assert "- [SOC-ORG-901] SOC-ORG：有专人 7×24 值守（渠道：现场题卡；来源：现场证据；" in text
        assert "信息科技部负责人确认" in text
        assert "- [SOC-TEC-902] SOC-TEC：已接入核心日志源（渠道：资料预填；来源：客户资料；" in text and "平台自动确认" in text
        assert "SOC-PRC-903" not in text and "SOC-PRC-904" not in text
    finally:
        db.close()


def test_answer_points_skipped_for_strict_project() -> None:
    code = _new_project("strict")
    _answers(code)
    db, p = _project(code)
    try:
        assert briefing.answer_points(db, p) == ""
    finally:
        db.close()


def test_d3_step_gets_answer_pool_block(proj, model) -> None:  # noqa: F811
    code, c = proj
    _note(c, code)
    _answers(code)
    rid = c.post(f"/api/projects/{code}/runs").json()["id"]
    _work()
    assert _run(c, code, rid)["status"] == "done"
    prompt = model.prompt("交付链第 3 步")
    assert briefing.ANSWER_MARK in prompt and "[SOC-ORG-901]" in prompt and "# 本项目证据" in prompt
    assert briefing.ANSWER_MARK not in model.prompt("起草 D5")


def test_d3_structured_accepts_question_ids_as_evidence() -> None:
    r = structured.check("D3", {"facts": [{"id": "F-01", "statement": "有专人值守", "evidence": ["SOC-ORG-901"]}]})
    assert not r.errors


# ---- 第 10 条：发现表真源到 D5 / D6 / D7，D8 的 D5 用结构化真源 ----

def _confirmed_findings(db, p) -> None:
    findings.sync_from_gap(db, p, GAP)
    rows = {f.control_code: f for f in findings.list_for_project(db, p)}
    for k in ("G-01", "G-02", "G-03"):
        findings.advance(db, p, rows[k], "confirmed")
    rows["G-02"].priority = "高"
    db.commit()


def _fake_run() -> SimpleNamespace:
    return SimpleNamespace(steps=[SimpleNamespace(step=k, status="done", output=f"## {k}\n内容 [O-01]。")
                                 for k in ("gap", "design", "policy")])


def test_d5_d6_d7_inputs_get_confirmed_findings() -> None:
    code = _new_project()
    db, p = _project(code)
    try:
        by = {s.deliverable: s for s in runs.steps(db, p)}
        assert briefing.FINDINGS_MARK not in runs._step_inputs(db, p, _fake_run(), by["D5"])[0]   # 没有确认发现
        _confirmed_findings(db, p)
        for dcode in ("D5", "D6", "D7"):
            text = runs._step_inputs(db, p, _fake_run(), by[dcode])[0]
            assert text.startswith(briefing.FINDINGS_MARK), dcode
            assert "已确认发现 3 条" in text and "- [F-02]" in text and "优先级高" in text
            assert "- [F-04]" not in text                                       # 草稿不给
        assert briefing.findings_points(db, p, "D8") == "" and briefing.findings_points(db, p, "D3") == ""
    finally:
        db.rollback()
        db.close()


def _measure(i: int, gaps: list[str]) -> dict:
    return {"id": f"M-{i:02d}", "title": f"措施 {i}", "priority": "中", "owner": "安全运营部", "period": "3 个月",
            "acceptance": "制度发布并试运行一个月", "phase": "短期", "start_month": 1, "months": 3, "gaps": gaps}


def test_d6_d7_gap_list_from_findings() -> None:
    code = _new_dlv_project()
    user = _member(code)
    db, p = _project(code)
    try:
        u = db.merge(user)
        _confirmed_findings(db, p)
        d7 = deliverables.get_deliverable(db, p, "D7")
        out = deliverables.write_structured(db, u, p, d7, {"measures": [_measure(1, ["F-01"])],
                                                           "gap_list": [{"id": "G-99", "title": "模型给的"}]})
        saved = structured.load(db, p.id, "D7")
        assert [g["id"] for g in saved["gap_list"]] == ["F-01", "F-02"]         # 不符合、部分符合；符合项与草稿不进
        assert any("F-02" in w and "没有措施覆盖" in w for w in out["warnings"])
        d6 = deliverables.get_deliverable(db, p, "D6")
        out = deliverables.write_structured(db, u, p, d6, {"policies": [
            {"id": "P-01", "title": "安全运营管理办法", "action": "新建", "gaps": ["F-02"],
             "chapters": [{"title": "总则", "articles": ["为规范安全运营，制定本办法。"]}]}]})
        assert [g["id"] for g in structured.load(db, p.id, "D6")["gap_list"]] == ["F-01", "F-02"]
        assert any("F-01" in w and "没有制度覆盖" in w for w in out["warnings"])
    finally:
        db.rollback()
        db.close()


def test_d8_points_use_d5_structured_source() -> None:
    code = _new_dlv_project()
    user = _member(code)
    db, p = _project(code)
    try:
        d5 = deliverables.get_deliverable(db, p, "D5")
        deliverables.write_structured(db, db.merge(user), p, d5, {
            "model": [{"title": "组织模式", "text": "设夜间初筛岗，白班负责分析。其余后续细化。"}],
            "staffing": [{"role": "初筛", "seats": 1, "shifts": 3, "factor": 1.5, "headcount": 5}]})
        text = briefing.points(db, p)
        assert "## D5 设计方案（结构化真源）" in text and "人员测算合计 5 人" in text
        assert "- [D5 §组织模式] 设夜间初筛岗，白班负责分析。" in text and "其余后续细化" not in text
        assert "[D5 §目标运营模型]" not in text                                 # 不再读渲染后的正文首句
    finally:
        db.rollback()
        db.close()


# ---- 第 13 条：事实更正回写 D3 结构化真源 ----

@pytest.fixture()
def dproj():
    code = _new_dlv_project()
    user = create_user(("consultant",), {code: "member"})
    c = logged_in_client(app, user)
    yield code, c, user[0]
    c.__exit__(None, None, None)


def _setup_fact_edit(code: str, name: str, c) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        u = db.scalar(select(User).where(User.username == name))
        deliverables.write_structured(db, u, p, deliverables.get_deliverable(db, p, "D3"), {"facts": [
            {"id": "F-01", "statement": "交接记录覆盖率 60%，抽查 600 份", "evidence": ["O-01"], "confidence": "高"},
            {"id": "F-02", "statement": "告警覆盖率 60%", "evidence": ["I-09"], "confidence": "高"}]})
        d4 = deliverables.get_deliverable(db, p, "D4")
        deliverables.set_outline(db, u, p, d4, ["现状概述"])
        deliverables.write_section(db, u, p, d4, 1, "现状：交接记录覆盖率 60% [O-01]。", agent_code="report-writer")
    assert c.put(f"{_base(code)}/sections/1", json={"body": "现状：交接记录覆盖率 80% [O-01]。"}).status_code == 201


def _fix_cards(code: str) -> list[Confirmation]:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        return list(db.scalars(select(Confirmation).where(Confirmation.project_id == p.id,
                                                          Confirmation.kind == "事实更正")))


def test_fact_edit_sends_d3_fact_fix_card_and_a_rewrites_source(dproj) -> None:
    code, c, name = dproj
    _setup_fact_edit(code, name, c)
    r = c.post(f"{_base(code)}/sections/1/intent")
    assert r.status_code == 200 and r.json()["intent"] == "事实" and r.json()["fact_cards"] == 1
    assert c.post(f"{_base(code)}/sections/1/intent").json()["fact_cards"] == 0      # 同一处不重复发
    cards = _fix_cards(code)
    assert len(cards) == 1 and cards[0].deliverable_code == "D3" and "F-01" in cards[0].title   # F-02 证据不相交
    assert "600 份" not in cards[0].reason and "交接记录" not in cards[0].reason      # 卡里只放编号与数值
    assert c.post(f"/api/confirmations/{cards[0].id}/resolve", json={"choice": "A"}).status_code == 200
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        facts = {f["id"]: f["statement"] for f in structured.load(db, p.id, "D3")["facts"]}
    assert facts == {"F-01": "交接记录覆盖率 80%，抽查 600 份", "F-02": "告警覆盖率 60%"}


def test_fact_fix_card_b_leaves_d3(dproj) -> None:
    code, c, name = dproj
    _setup_fact_edit(code, name, c)
    c.post(f"{_base(code)}/sections/1/intent")
    card = _fix_cards(code)[0]
    assert c.post(f"/api/confirmations/{card.id}/resolve", json={"choice": "B", "resolution": "客户口径不同，D3 不改"}
                  ).status_code == 200
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert structured.load(db, p.id, "D3")["facts"][0]["statement"].startswith("交接记录覆盖率 60%")
