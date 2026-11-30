"""五期 C18：经验萃取其余 5 类信号（在 F4③ 触发引擎上加规则，沿用阈值、三道过滤、打分、派题与跳过率）。

5 类：quality_incident 质量事件、feedback_wrong 顾问标“过时 / 不对”的公司经验条目、practice_reject 公司做法候选被驳回、
card_override 确认卡不按推荐（静默记录）、survey_conflict 调研答案冲突。全部按主题跨项目聚合，问题表不存正文和项目代号；
严格档、不同意回流的项目不出信号；簇类信号涉及项目（条目）数 < MIN_PROJECTS 不成簇。"""
import secrets
from datetime import datetime, timezone

import pytest
from sqlalchemy import delete, select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import (AuditLog, ExtractionQuestion, JudgmentEvent, KbItem, KbPracticeDecision, KbVersion,
                        KnowledgeFeedback, Project, QualityIncident, SurveyAnswer, SurveyPack, User)
from app.project import extraction_trigger as et

from .conftest import create_user

NOW = datetime(2026, 12, 2, 2, 0, tzinfo=timezone.utc)


@pytest.fixture()
def on(monkeypatch):
    monkeypatch.setattr(get_settings(), "f4_revision_mining", True)
    monkeypatch.setattr(et, "_experts", lambda db: [])
    with SessionLocal() as db:
        db.execute(delete(ExtractionQuestion))
        db.commit()


def _run() -> dict:
    with SessionLocal() as db:
        return et.run_week(db, NOW)


def _project(tier: str = "standard", flowback: bool = True) -> tuple[int, str]:
    with SessionLocal() as db:
        p = Project(code=f"C18-{secrets.token_hex(3).upper()}", service="SOC 运营体系设计", industry="银行", tier=tier,
                    flowback_allowed=flowback)
        db.add(p)
        db.commit()
        return p.id, p.code


def _uid() -> int:
    name, _, _ = create_user()
    with SessionLocal() as db:
        return db.scalar(select(User.id).where(User.username == name))


def _item(kind: str = "practice", slot: str = "", published: bool = True) -> tuple[str, int]:
    with SessionLocal() as db:
        item = KbItem(doc_id=f"KB-C18{secrets.token_hex(4)}", layer="L3", domain="OPS", product="SOC", doc_type="MTD",
                      stage="通用", knowledge_kind=kind, slot=slot)
        db.add(item)
        db.flush()
        v = KbVersion(item_id=item.id, version=1, status="published" if published else "pending", title="做法",
                      body="x", source_type="expert")
        db.add(v)
        db.flush()
        item.current_version_id = v.id
        db.commit()
        return item.doc_id, v.id


def _questions(topic: str) -> list[ExtractionQuestion]:
    with SessionLocal() as db:
        rows = list(db.scalars(select(ExtractionQuestion).where(ExtractionQuestion.topic == topic)
                               .order_by(ExtractionQuestion.id)))
        db.expunge_all()
        return rows


def _sig(topic: str) -> list[tuple]:
    return [(x.signal, x.projects, x.count, x.status) for x in _questions(topic)]


def _incident(code: str, category: str, n: int = 1) -> None:
    with SessionLocal() as db:
        for _ in range(n):
            db.add(QualityIncident(project_code=code, category=category, ref_kind="deliverable", ref_id="D4",
                                   reported_by="c18"))
        db.commit()


def _feedback(pid: int, uid: int, doc_id: str, rating: str) -> None:
    with SessionLocal() as db:
        db.add(KnowledgeFeedback(project_id=pid, user_id=uid, doc_id=doc_id, surface="review", ref_id=secrets.randbelow(10**9),
                                 rating=rating))
        db.commit()


def _reject(version_id: int, decision: str = "reject") -> None:
    with SessionLocal() as db:
        db.add(KbPracticeDecision(version_id=version_id, reviewer="expert", decision=decision))
        db.commit()


def _card(pid: int, category: str, followed: bool, chose: bool = True) -> None:
    with SessionLocal() as db:
        db.add(JudgmentEvent(project_id=pid, kind="card", category=category,
                             attrs={"options": 3, "chose": chose, "followed": followed, "commented": False}))
        db.commit()


def _conflict(pid: int, qid: str, conflict: bool = True) -> None:
    with SessionLocal() as db:
        pack = SurveyPack(project_id=pid, code=f"P-{secrets.token_hex(3)}", pack_hash="0" * 64, tier="standard", qids=[qid],
                          created_by="c18")
        db.add(pack)
        db.flush()
        db.add(SurveyAnswer(project_id=pid, pack_id=pack.id, qid=qid, control="SOC-ORG", respondent_role="安全负责人",
                            kind="closed", value="a", conflict=conflict))
        db.commit()


def test_eight_signals_registered():
    assert len(et.SIGNALS) == 8 and set(et.SIGNALS) == set(et.SIGNAL_NAMES) == set(et.PRIORITY)
    assert all(len(s) <= 24 for s in et.SIGNALS)


def test_quality_incident_by_category(on):
    cat = f"qi_{secrets.token_hex(3)}"
    (_, ca), (_, cb), (_, cs) = _project(), _project(), _project(tier="strict")
    _incident(ca, cat, 2)
    _incident(cb, cat, 1)
    _incident(cs, cat, 5)                         # 严格档不计
    _incident("", cat, 5)                         # 不属项目不计
    _run()
    assert _sig(cat) == [("quality_incident", 2, 3, "pending")]


def test_feedback_wrong_only_on_company_experience(on):
    uid = _uid()
    practice, _ = _item("practice")
    public, _ = _item("")
    (a, _), (b, _), (c, _) = _project(), _project(), _project()
    for pid in (a, b, c):
        _feedback(pid, uid, practice, "wrong")
        _feedback(pid, uid, public, "wrong")       # 公开知识走缺口池（A17），不出萃取题
    _feedback(a, uid, practice, "useful")          # 有用不计
    _feedback(b, uid, practice, "outdated")
    _run()
    assert _sig(practice) == [("feedback_wrong", 3, 4, "pending")]
    assert _questions(public) == []


def test_practice_reject_by_slot_and_known_filter(on):
    slot, solo, done = f"s-{secrets.token_hex(3)}", f"s-{secrets.token_hex(3)}", f"s-{secrets.token_hex(3)}"
    for _ in range(3):
        _, vid = _item("practice", slot, published=False)
        _reject(vid)
        _reject(vid)
    _, vid = _item("practice", slot, published=False)
    _reject(vid, "adopt")                         # 采纳不计
    _, vid = _item("practice", solo, published=False)
    _reject(vid)                                  # 只一条候选，不成簇
    _item("practice", done)                       # 槽位已有已发布做法 → known
    for _ in range(2):
        _, vid = _item("practice", done, published=False)
        _reject(vid)
    _run()
    assert _sig(slot) == [("practice_reject", 3, 6, "pending")]
    assert _questions(solo) == []
    assert [(x.signal, x.filter_reason) for x in _questions(done)] == [("practice_reject", "known")]


def test_card_override_cluster(on):
    cat, solo = f"c-{secrets.token_hex(3)}", f"c-{secrets.token_hex(3)}"
    (a, _), (b, _), (c, _) = _project(), _project(), _project(flowback=False)
    for pid in (a, b):
        _card(pid, cat, followed=False)
        _card(pid, cat, followed=False)
        _card(pid, cat, followed=True)            # 按推荐不计
        _card(pid, cat, followed=False, chose=False)   # 没选不计
    _card(c, cat, followed=False)                 # 不同意回流不计
    _card(a, solo, followed=False)
    _run()
    assert _sig(cat) == [("card_override", 2, 4, "pending")]
    assert _questions(solo) == []


def test_survey_conflict_cluster(on):
    qid, solo = f"SOC-C18-{secrets.token_hex(2)}", f"SOC-C18-{secrets.token_hex(2)}"
    (a, _), (b, _), (c, _) = _project(), _project(), _project()
    for pid in (a, b, c):
        _conflict(pid, qid)
        _conflict(pid, qid, conflict=False)       # 无冲突不计
    _conflict(a, solo)
    _run()
    assert _sig(qid) == [("survey_conflict", 3, 3, "pending")]
    assert _questions(solo) == []


def test_questions_text_and_audit_no_codes(on):
    cat = f"qi_{secrets.token_hex(3)}"
    for _ in range(3):
        _incident(_project()[1], cat, 2)
    _run()
    for sig in et.SIGNALS:
        q = ExtractionQuestion(signal=sig, topic="T", projects=2, count=3)
        assert "T" in et.question_text(q) and "C18-" not in et.question_text(q)
    [q] = _questions(cat)
    assert "质量事件" in et._view(q)["question"]
    with SessionLocal() as db:
        log = db.scalar(select(AuditLog).where(AuditLog.action == "f4.extraction.run").order_by(AuditLog.id.desc()))
        assert cat not in log.detail and "C18-" not in log.detail
