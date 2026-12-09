"""六期 B51：人改动回流学习月度汇总（docs/交付链人机分工与页面.md 第七节 9；docs/知识健康口径v3.3.md 第 11 项）。

复用 B46 静默萃取的痕迹收集（卡片选择、“我来定”理由、人工定稿改动），新增“母版推翻”一类（同一交付件多章被大改），
每月汇总成哪类段落总被改、哪份母版总被推翻；候选照旧走 B46 萃取题派给知识专家、一键认可进 B17（非作者拍板）。
月度任务 jobs.enqueue() 排、每月一次；审计只记计数与哈希；汇总数字进知识健康页（只读，不含项目代号）。"""
import json
import secrets
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.kb import revision_monthly as rmo
from app.main import app
from app.models import AuditLog, Deliverable, ExtractionQuestion, Job, JudgmentEvent, Project
from app.project import extraction_trigger as et
from app.project import silent_mining as sm
from app.services import jobs

from .conftest import create_user, logged_in_client

NOW = datetime(2026, 12, 2, 2, 0, tzinfo=timezone.utc)


@pytest.fixture()
def on(monkeypatch):
    monkeypatch.setattr(get_settings(), "f4_revision_mining", True)
    monkeypatch.setattr(get_settings(), "silent_mining", True)
    monkeypatch.setattr(et, "_experts", lambda db: [])
    with SessionLocal() as db:
        db.execute(delete(ExtractionQuestion))
        db.execute(delete(Job).where(Job.kind == rmo.JOB_KIND))
        db.commit()


def _project(tier: str = "standard") -> tuple[int, str]:
    with SessionLocal() as db:
        p = Project(code=f"BANK-A-{secrets.token_hex(3).upper()}", service="SOC 运营体系设计", industry="银行",
                    tier=tier, flowback_allowed=True)
        p.deliverables = [Deliverable(code="D4", title="差距分析报告", status="signed")]
        db.add(p)
        db.commit()
        return p.id, p.code


def _edit(pid: int, dcode: str, seq: int, bucket: str = "heavy", now: datetime = NOW) -> None:
    with SessionLocal() as db:
        db.add(JudgmentEvent(project_id=pid, kind="edit", deliverable_code=dcode, section_seq=seq, category=bucket,
                             magnitude=0.7, created_at=now - timedelta(days=5), attrs={}))
        db.commit()


def _card(pid: int, cat: str, *, chose: bool, commented: bool = False) -> None:
    with SessionLocal() as db:
        db.add(JudgmentEvent(project_id=pid, kind="card", deliverable_code="D4", category=cat,
                             created_at=NOW - timedelta(days=3),
                             attrs={"options": 2, "chose": chose, "followed": False, "commented": commented}))
        db.commit()


def _tok(prefix: str) -> str:
    return prefix + secrets.token_hex(3)


def _topics(rows: list[dict]) -> dict[str, tuple[int, int]]:
    return {r["topic"]: (r["projects"], r["count"]) for r in rows}


def test_master_overturn_signal(on):
    """同一交付件在一个项目里 ≥2 章被大改算该项目推翻母版一次；≥2 个项目成簇；只一章大改、中改不算。"""
    (p1, _), (p2, _), (p3, _) = _project(), _project(), _project()
    (ps, _) = _project(tier="strict")
    master, single = _tok("M"), _tok("S")
    for pid in (p1, p2, ps):
        _edit(pid, master, 1)
        _edit(pid, master, 2)
    _edit(p3, master, 1, bucket="moderate")
    _edit(p3, master, 2, bucket="moderate")                 # 中改不算推翻
    for pid in (p1, p2):
        _edit(pid, single, 1)                              # 只一章大改不算推翻
    with SessionLocal() as db:
        sigs = {(s.signal, s.topic): (s.projects, s.count) for s in sm.collect(db, NOW)}
    assert sigs[("silent_master", master)] == (2, 4)       # 严格档不算；次数 = 被大改的章数
    assert ("silent_master", single) not in sigs
    assert sm.NAMES["silent_master"] == "母版推翻"


def test_summarize_groups_without_project_codes(on):
    (p1, c1), (p2, c2) = _project(), _project()
    card, self_, dc = _tok("c"), _tok("s"), _tok("E")
    for pid in (p1, p2):
        _card(pid, card, chose=True)
        _card(pid, self_, chose=False, commented=True)
        _edit(pid, dc, 1)
        _edit(pid, dc, 3)
    with SessionLocal() as db:
        s = rmo.summarize(db, NOW)
    assert _topics(s["sections"])[f"{dc}.1"] == (2, 2) and _topics(s["sections"])[f"{dc}.3"] == (2, 2)
    assert _topics(s["masters"])[dc] == (2, 4)
    assert _topics(s["cards"])[card] == (2, 2)
    assert _topics(s["self_decided"])[self_] == (2, 2)
    assert set(s["counts"]) >= {"sections", "masters", "cards", "self_decided"}
    assert s["counts"]["masters"] >= 1
    assert "lenient" in s["calibration"]                   # 复用 B73 签字校准：签字前改得多的章
    text = json.dumps(s, ensure_ascii=False)
    assert c1 not in text and c2 not in text


def test_run_month_records_counts_only_and_once(on):
    """审计表只追加：各用例用不同月份，互不干扰。"""
    now = datetime(2030, 1, 15, 2, 0, tzinfo=timezone.utc)
    (p1, c1), (p2, _) = _project(), _project()
    master = _tok("M")
    for pid in (p1, p2):
        _edit(pid, master, 1, now=now)
        _edit(pid, master, 2, now=now)
    with SessionLocal() as db:
        r = rmo.run(db, now)
    assert r["month"] == "2030-01" and r["status"] == "done"
    assert r["candidates"]["new"] >= 1                     # 候选走 B46 萃取题
    with SessionLocal() as db:
        q = db.scalar(select(ExtractionQuestion).where(ExtractionQuestion.signal == "silent_master",
                                                       ExtractionQuestion.topic == master))
        assert q is not None and q.status == "pending"
        text = sm.candidate(q)
        assert "母版" in text and c1 not in text
        assert not any(w in text for w in ("测评结论", "密评结论", "认证结论"))
        logs = [a.detail for a in db.scalars(select(AuditLog).where(AuditLog.action == rmo.ACTION))
                if json.loads(a.detail)["month"] == "2030-01"]
    assert len(logs) == 1
    d = json.loads(logs[0])
    assert d["month"] == "2030-01" and d["counts"]["masters"] >= 1 and len(d["summary_sha256"]) == 64
    assert master not in logs[0] and c1 not in logs[0]     # 审计只记计数与哈希
    with SessionLocal() as db:
        assert rmo.run(db, now + timedelta(days=3))["status"] == "skipped"   # 同月只做一次
        assert sum(json.loads(d)["month"] == "2030-01" for d in db.scalars(
            select(AuditLog.detail).where(AuditLog.action == rmo.ACTION))) == 1


def test_run_without_silent_mining_still_summarizes(on, monkeypatch):
    monkeypatch.setattr(get_settings(), "silent_mining", False)
    with SessionLocal() as db:
        r = rmo.run(db, datetime(2030, 3, 15, tzinfo=timezone.utc))
    assert r["status"] == "done" and r["candidates"]["new"] == 0


def test_enqueue_due_monthly(on):
    now = datetime(2030, 5, 15, tzinfo=timezone.utc)
    with SessionLocal() as db:
        j = rmo.enqueue_due(db, now)
        assert j is not None
        assert rmo.enqueue_due(db, now) is None            # 已排、没做完的不重复排
        job = db.get(Job, j)
        assert job.kind == rmo.JOB_KIND and job.created_by == "platform"
        db.execute(delete(Job).where(Job.kind == rmo.JOB_KIND))
        db.commit()
        rmo.run(db, now)
        assert rmo.enqueue_due(db, now + timedelta(days=1)) is None   # 本月已汇总
        assert rmo.enqueue_due(db, now + timedelta(days=31)) is not None   # 下个月再排
    assert rmo.JOB_KIND in jobs.registered()


def test_health_endpoint_numbers_only(on):
    now = datetime.now(timezone.utc)
    (p1, c1), (p2, _) = _project(), _project()
    master = _tok("M")
    for pid in (p1, p2):
        _edit(pid, master, 1, now=now)
        _edit(pid, master, 2, now=now)
    with SessionLocal() as db:
        rmo.run(db, now)
    admin = create_user(("knowledge_admin",))
    with logged_in_client(app, admin) as c:
        r = c.get("/api/kb/health/revision-monthly")
    assert r.status_code == 200, r.text
    body = r.json()
    assert _topics(body["summary"]["masters"])[master] == (2, 4)
    cur = next(h for h in body["history"] if h["month"] == now.strftime("%Y-%m"))
    assert cur["counts"]["masters"] >= 1 and body["month"] == now.strftime("%Y-%m")
    assert c1 not in r.text
    with logged_in_client(app, create_user(("consultant",))) as c:   # A170：健康总览对业务角色只读
        assert c.get("/api/kb/health/revision-monthly").status_code == 200
    with logged_in_client(app, create_user(("security_auditor",))) as c:
        assert c.get("/api/kb/health/revision-monthly").status_code == 403
