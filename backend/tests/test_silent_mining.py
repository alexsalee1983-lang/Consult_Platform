"""五期 B46：工作痕迹静默萃取（docs/交付链人机分工与页面.md 第九节 5）。

每月归纳卡片选择、“我来定”理由、人工定稿改动、客户批注处理、方案取舍五类痕迹（只用计数和类别，不读正文），
跨项目（≥2 个、非严格档、同意回流）成簇的生成带证据（项目数、次数，去标识）的候选做法，复用 F4 萃取问题表派给知识专家；
专家一键认可（候选做法原样投料进 B17）、改（照旧 answer）、不认（skip）。开关默认关、生产不开；顾问不额外做事。"""
import secrets
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Deliverable, ExtractionQuestion, JudgmentEvent, KbUpload, Project, RevisionFeature, User
from app.project import extraction_trigger as et
from app.project import silent_mining as sm
from app.services import storage

from .conftest import create_user, logged_in_client

NOW = datetime(2026, 12, 2, 2, 0, tzinfo=timezone.utc)


@pytest.fixture()
def on(monkeypatch):
    monkeypatch.setattr(get_settings(), "f4_revision_mining", True)
    monkeypatch.setattr(get_settings(), "silent_mining", True)
    monkeypatch.setattr(et, "_experts", lambda db: [])
    with SessionLocal() as db:
        db.execute(delete(ExtractionQuestion))
        db.commit()


def _project(tier: str = "standard", flowback: bool = True) -> tuple[int, int, str]:
    with SessionLocal() as db:
        p = Project(code=f"B46-{secrets.token_hex(3).upper()}", service="SOC 运营体系设计", industry="银行", tier=tier,
                    flowback_allowed=flowback)
        d = Deliverable(code="D4", title="差距分析报告", status="signed")
        p.deliverables = [d]
        db.add(p)
        db.commit()
        return p.id, d.id, p.code


def _card(pid: int, cat: str, *, chose: bool, followed: bool = False, commented: bool = False, dcode: str = "D4",
          at: datetime = NOW - timedelta(days=3)) -> None:
    with SessionLocal() as db:
        db.add(JudgmentEvent(project_id=pid, kind="card", deliverable_code=dcode, category=cat, created_at=at,
                             attrs={"options": 2, "chose": chose, "followed": followed, "commented": commented}))
        db.commit()


def _edit(pid: int, dcode: str, seq: int, bucket: str = "heavy") -> None:
    with SessionLocal() as db:
        db.add(JudgmentEvent(project_id=pid, kind="edit", deliverable_code=dcode, section_seq=seq, category=bucket,
                             magnitude=0.6, created_at=NOW - timedelta(days=5), attrs={}))
        db.commit()


def _comment(pid: int, did: int, key: str, kind: str = "client_accept") -> None:
    with SessionLocal() as db:
        db.add(RevisionFeature(project_id=pid, deliverable_id=did, section_key=key, source="comment", kind=kind,
                               count=1, change_ratio=0.0, text_hash="0" * 16, created_at=NOW - timedelta(days=4)))
        db.commit()


def _sig(topic: str) -> list[tuple]:
    with SessionLocal() as db:
        return [(q.signal, q.projects, q.count, q.status) for q in db.scalars(
            select(ExtractionQuestion).where(ExtractionQuestion.topic == topic).order_by(ExtractionQuestion.id))]


def _tok(prefix: str = "") -> str:
    return prefix + secrets.token_hex(3)


def test_off_by_default(monkeypatch):
    assert get_settings().model_fields["silent_mining"].default is False
    monkeypatch.setattr(get_settings(), "f4_revision_mining", True)
    monkeypatch.setattr(get_settings(), "silent_mining", False)
    with SessionLocal() as db:
        n = db.scalar(select(ExtractionQuestion.id).order_by(ExtractionQuestion.id.desc()).limit(1))
        assert sm.run_month(db, NOW)["new"] == 0
        assert db.scalar(select(ExtractionQuestion.id).order_by(ExtractionQuestion.id.desc()).limit(1)) == n
    monkeypatch.setattr(get_settings(), "silent_mining", True)
    monkeypatch.setattr(get_settings(), "app_env", "prod")
    assert not sm.enabled()


def test_five_traces_month_scope_and_evidence(on):
    (p1, d1, c1), (p2, d2, c2), (p3, _, _) = _project(), _project(), _project()
    (ps, ds, _), (pn, dn, _) = _project(tier="strict"), _project(flowback=False)
    card, self_, tr, dc, ck, solo = _tok("c"), _tok("s"), _tok("T"), _tok("E"), _tok("K."), _tok("o")
    for pid in (p1, p2):
        _card(pid, card, chose=True)                       # 没按推荐
        _card(pid, self_, chose=False, commented=True)     # 我来定：没选选项、写了理由
        _card(pid, "方案取舍", chose=True, followed=True, dcode=tr)
        _edit(pid, dc, 2)
        _comment(pid, d1 if pid == p1 else d2, ck)
    _card(p3, card, chose=True, followed=True)             # 按推荐的不算
    _edit(p3, dc, 2, bucket="light")                        # 小改不算
    for pid, did in ((ps, ds), (pn, dn)):                   # 严格档、不同意回流不算
        _card(pid, card, chose=True)
        _comment(pid, did, ck)
    _card(p1, solo, chose=True)
    _card(p2, solo, chose=True, at=NOW - timedelta(days=40))   # 上个月以前的不算 → 只剩 1 个项目，不成簇
    with SessionLocal() as db:
        r = sm.run_month(db, NOW)
    assert r["new"] >= 5
    assert _sig(card) == [("silent_card", 2, 2, "pending")]
    assert _sig(self_) == [("silent_self", 2, 2, "pending")]
    assert _sig(tr) == [("silent_tradeoff", 2, 2, "pending")]
    assert _sig(f"{dc}.2") == [("silent_edit", 2, 2, "pending")]
    assert _sig(ck) == [("silent_comment", 2, 2, "pending")]
    assert _sig(solo) == []
    with SessionLocal() as db:
        q = db.scalar(select(ExtractionQuestion).where(ExtractionQuestion.topic == card))
        text = sm.candidate(q)
        assert "2 个项目" in text and "2 次" in text and c1 not in text and c2 not in text
        assert not any(w in text for w in ("测评结论", "密评结论", "认证结论"))
        assert "silent" not in et.question_text(q) and card in et.question_text(q)
        logs = [a.detail for a in db.scalars(select(AuditLog).where(AuditLog.action == "b46.silent_mining.run"))]
        assert logs and not any(c1 in d or card in d for d in logs)
    with SessionLocal() as db:                              # 同月再跑：30 天内问过不重复
        assert sm.run_month(db, NOW)["new"] == 0


def _asked(uid: int, signal: str = "silent_card") -> int:
    with SessionLocal() as db:
        q = ExtractionQuestion(signal=signal, topic=_tok("a"), projects=3, count=4, score=0.9, status="asked",
                               assignee_id=uid, asked_at=NOW, due_at=NOW + timedelta(days=7))
        db.add(q)
        db.commit()
        return q.id


def _uid(username: str) -> int:
    with SessionLocal() as db:
        return db.scalar(select(User.id).where(User.username == username))


def test_endorse_one_click(on, monkeypatch):
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "put", lambda area, key, data, ct: None)
    expert, other = create_user(("knowledge_expert",)), create_user(("knowledge_expert",))
    q1, q2, q3 = _asked(_uid(expert[0])), _asked(_uid(expert[0]), "card_override"), _asked(_uid(other[0]))
    with logged_in_client(app, expert) as c:
        assert c.post(f"/api/extraction/questions/{q3}/endorse").status_code == 404      # 别人的题
        assert c.post(f"/api/extraction/questions/{q2}/endorse").status_code == 409      # 不是候选做法，没有可认可的稿
        r = c.post(f"/api/extraction/questions/{q1}/endorse")
        assert r.status_code == 200, r.text
        up_id = r.json()["upload_id"]
        assert c.post(f"/api/extraction/questions/{q1}/endorse").status_code == 409
        assert r.json()["candidate"] and "候选做法" in r.json()["candidate"]
    with SessionLocal() as db:
        up = db.get(KbUpload, up_id)
        assert up.source_project == "" and up.filename.startswith("静默萃取-")
        assert db.get(ExtractionQuestion, q1).status == "answered"
    monkeypatch.setattr(get_settings(), "silent_mining", False)
    with logged_in_client(app, expert) as c:
        assert c.post(f"/api/extraction/questions/{q1}/endorse").status_code == 404
    with logged_in_client(app, create_user(("consultant",))) as c:
        assert c.post(f"/api/extraction/questions/{q1}/endorse").status_code == 403


def test_my_tasks_lists_own_questions(on):
    """#696：萃取题、候选做法进“我的任务”，点卡在“我的任务”抽屉里处理（#923）；别人的题不出现，开关关了不出现。"""
    expert, other = create_user(("knowledge_expert",)), create_user(("knowledge_expert",))
    q1, q2, q3 = _asked(_uid(expert[0])), _asked(_uid(expert[0]), "card_override"), _asked(_uid(other[0]))
    with logged_in_client(app, expert) as c:
        tasks = {t["ref_id"]: t for t in c.get("/api/my-tasks").json()["tasks"] if t["kind"] == "extraction"}
    assert set(tasks) == {q1, q2}
    assert tasks[q1]["link"] == f"/my-tasks?extraction={q1}" and tasks[q1]["action"] == "去认可"
    assert tasks[q2]["action"] == "去回答"
    assert q3 not in tasks
    get_settings().f4_revision_mining = False
    try:
        with logged_in_client(app, expert) as c:
            assert not [t for t in c.get("/api/my-tasks").json()["tasks"] if t["kind"] == "extraction"]
    finally:
        get_settings().f4_revision_mining = True


def test_cli_silent_mining(on, capsys):
    from app import cli

    assert cli.main(["silent-mining"]) == 0
    assert "静默萃取：" in capsys.readouterr().out
