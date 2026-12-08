"""六期 B73：签字交付件连续校准（docs/知识健康口径v3.3.md 第七节第 11 行）——签署时记各章可写状态与签字前改动率
（复用 revision_mining 按行对比，不记正文）；可写却改得多、不能写却几乎没改算背离；同章背离多出“规则校准”卡给知识专家，
处理进审计后不再出；一致率进 F2。只用虚拟客户与合成数据；对账结果打桩（仓库配置暂无新格式槽位）。"""
import json
import secrets
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.core import audit
from app.core.db import SessionLocal
from app.kb import reconcile as rc
from app.kb import sign_calibration as sc
from app.main import app
from app.models import (AuditLog, Deliverable, DeliverableSection, Project, QualityReview, SectionVersion, SignOff,
                        User)
from app.project import kb_writable, quality
from app.project import my_tasks as mt

from .conftest import create_user, logged_in_client

CAL = rc.CALIBRATION
DRAFT = "现状：值班 6 人。\n建议：建立值班制度。\n建议：每季度演练。\n结论：差距 3 项。"
LIGHT = DRAFT                                                      # 几乎没改
HEAVY = "现状：值班 6 人，夜间无人。\n建议：先补交接班记录。\n结论：差距 5 项。"


def test_rules_calibration_params():
    assert rc.load_rules().calibration == {"window_days": 180, "heavy": 0.3, "light": 0.1, "min_samples": 3,
                                           "diverge_rate": 0.5}
    base = {"version": "r1", "contexts": [{"industry": "银行", "jurisdiction": "CN"}],
            "trusted_grades": {"依据": [], "方法": [], "实践": []}, "start_weights": [{"weight": 1}]}
    for bad in ({"heavy": 0.05}, {"extra": 1}, {"min_samples": 0}, {"diverge_rate": 2}):
        with pytest.raises(ValueError, match="calibration"):
            rc.parse_rules({"reconcile": {**base, "calibration": bad}}, 90)


def test_judge_aggregate_latest():
    assert sc.judge("writable", 0.2, CAL) == "ok" and sc.judge("writable", 0.5, CAL) == "lenient"
    assert sc.judge("blocked", 0.5, CAL) == "ok" and sc.judge("blocked", 0.0, CAL) == "strict"
    assert sc.judge("weak", 0.9, CAL) is None
    t = datetime(2031, 1, 1, tzinfo=timezone.utc)
    rows = [(t, {"ref": 1, "chapters": {"X.D4.ch1": ["writable", 0.9]}}),
            (t + timedelta(days=1), {"ref": 1, "chapters": {"X.D4.ch1": ["writable", 0.0]}}),   # 重签只取最后一次
            (t, {"ref": 2, "chapters": {"X.D4.ch1": ["blocked", 0.0], "X.D4.ch2": ["weak", 1], "bad": ["x"]}})]
    assert sc.aggregate(sc._latest(rows), CAL) == {"X.D4.ch1": {"n": 2, "ok": 1, "lenient": 0, "strict": 1}}


def _project(final: str = HEAVY, tier: str = "standard", flowback: bool = True, status: str = "signed") -> str:
    code = f"B73-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier=tier, flowback_allowed=flowback)
        d = Deliverable(code="D4", title="差距分析报告", status=status, revision=1)
        p.deliverables = [d]
        db.add(p)
        db.flush()
        for seq, agent in ((1, "writer"), (2, "")):
            s = DeliverableSection(deliverable_id=d.id, seq=seq, title="章", current_version=2, created_by="u")
            s.versions = [SectionVersion(version=1, body=DRAFT, char_count=1, body_sha="x", author="u", agent_code=agent),
                          SectionVersion(version=2, body=final, char_count=1, body_sha="x", author="u", agent_code="")]
            db.add(s)
        db.flush()
        if status == "signed":
            db.add(SignOff(project_id=p.id, deliverable_id=d.id, action="sign", revision=1,
                           versions={"1": 2, "2": 2}, actor="pm"))
        db.commit()
    return code


def _result(status: str = "writable") -> dict:
    return {"industry": "银行", "rate": 50, "chapter_list": [
        {"chapter": "SOC.D4.ch1", "title": "", "status": status, "slots": []},
        {"chapter": "SOC.D4.ch2", "title": "", "status": "blocked", "slots": []}]}


@pytest.fixture
def stub(monkeypatch):
    monkeypatch.setattr(kb_writable, "_run", lambda db, p, eng=None: ("SOC", _result()))


def _load(db, code: str) -> tuple[Project, Deliverable]:
    p = db.scalar(select(Project).where(Project.code == code))
    return p, p.deliverables[0]


def test_edit_rates_reuse_revision_mining():
    with SessionLocal() as db:
        _, d = _load(db, _project(HEAVY))
        rates = sc.edit_rates(db, d)
        assert set(rates) == {1} and rates[1] >= 0.5        # 第 2 章没有 Agent 初稿，不出
        _, d = _load(db, _project(LIGHT))
        assert sc.edit_rates(db, d) == {1: 0.0}


def test_record_at_sign_only_counts_no_text(stub):
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == create_user(("consultant",))[0]))
        p, d = _load(db, _project(HEAVY))
        got = sc.record_at_sign(db, user, p, d)
        assert list(got) == ["SOC.D4.ch1"] and got["SOC.D4.ch1"][0] == "writable"
        row = db.scalars(select(AuditLog).where(AuditLog.action == sc.ACTION).order_by(AuditLog.id.desc())).first()
        assert row.project_code == p.code and "值班" not in row.detail and "建议" not in row.detail
        for kw in ({"tier": "strict"}, {"flowback": False}):            # 严格档、不同意回流不记
            p2, d2 = _load(db, _project(HEAVY, **kw))
            assert sc.record_at_sign(db, user, p2, d2) is None


def test_quality_sign_records_calibration(stub):
    code = _project(HEAVY, status="review")
    user = create_user(("consultant",), {code: "manager"})
    with SessionLocal() as db:
        p, d = _load(db, code)
        r = QualityReview(project_id=p.id, deliverable_id=d.id, revision=1, status="done", created_by="x")
        db.add(r)
        db.flush()
        db.add(SignOff(project_id=p.id, deliverable_id=d.id, action="submit", revision=1, versions={},
                       review_id=r.id, actor="x"))
        db.commit()
        u = db.scalar(select(User).where(User.username == user[0]))
        orig = quality.gate
        quality.gate = lambda db_, d_: quality.Gate(ok=True, reasons=[], review=r, waived=0)
        try:
            quality.sign(db, u, p, d)
        finally:
            quality.gate = orig
        row = db.scalars(select(AuditLog).where(AuditLog.action == sc.ACTION, AuditLog.project_code == code)).first()
        assert row is not None and json.loads(row.detail)["chapters"]["SOC.D4.ch1"][0] == "writable"


def _seed(chapter: str, status: str, rate: float, n: int) -> None:
    with SessionLocal() as db:
        for _ in range(n):
            audit.record(db, actor="pm", action=sc.ACTION, result="recorded", project_code="BANK-A",
                         ref=secrets.randbelow(10 ** 9), product="T", deliverable="D4", chapters={chapter: [status, rate]})


def test_card_metrics_and_decision():
    key = f"T{secrets.token_hex(3)}.D4.ch1"
    _seed(key, "writable", 0.8, 2)
    with SessionLocal() as db:
        assert not [c for c in sc.cards(db) if c["chapter"] == key]          # 样本不足 3 不出卡
    _seed(key, "writable", 0.0, 1)
    strict_key = f"T{secrets.token_hex(3)}.D4.ch2"
    _seed(strict_key, "blocked", 0.0, 3)
    ex = create_user(roles=("knowledge_expert",))
    with SessionLocal() as db:
        mine = {c["chapter"]: c for c in sc.cards(db) if c["chapter"] in (key, strict_key)}
        assert mine[key]["direction"] == "lenient" and (mine[key]["diverged"], mine[key]["n"]) == (2, 3)
        assert mine[strict_key]["direction"] == "strict"
        user = db.scalar(select(User).where(User.username == ex[0]))
        tasks = [t for t in mt.collect(db, user) if t.kind == "rule_calibration" and t.ref_id == mine[key]["ref_id"]]
        assert len(tasks) == 1 and tasks[0].group == "approve" and tasks[0].action == "去校准"
        assert tasks[0].link == f"/kb/card/calibration?ref={tasks[0].ref_id}"     # 六期 A156：直达单卡处理页
        assert "规则偏松" in tasks[0].title and "2/3" in tasks[0].title
        m = sc.metrics(db)
        assert m["judged"] >= 6 and m["lenient"] >= 2 and m["strict"] >= 3 and 0 <= m["rate"] <= 100

    ref = mine[key]["ref_id"]
    admin = logged_in_client(app, create_user(roles=("knowledge_admin",)))
    expert = logged_in_client(app, ex)
    body = admin.get("/api/kb/health/calibration").json()
    assert any(c["ref_id"] == ref for c in body["cards"]) and "rate" in body["metrics"]
    assert admin.post(f"/api/kb/health/calibration/{ref}", json={"decision": "accept"}).status_code == 403
    assert expert.post(f"/api/kb/health/calibration/{ref}", json={"decision": "maybe"}).status_code == 422
    assert expert.post(f"/api/kb/health/calibration/{ref}", json={"decision": "accept"}).status_code == 200
    assert expert.post(f"/api/kb/health/calibration/{ref}", json={"decision": "dismiss"}).status_code == 404
    assert all(c["ref_id"] != ref for c in admin.get("/api/kb/health/calibration").json()["cards"])


def test_indicators_has_sign_calibration():
    lead = logged_in_client(app, create_user(roles=("project_lead",)))
    r = lead.get("/api/indicators?days=30")
    assert r.status_code == 200 and set(r.json()["sign_calibration"]) >= {"judged", "consistent", "rate"}
