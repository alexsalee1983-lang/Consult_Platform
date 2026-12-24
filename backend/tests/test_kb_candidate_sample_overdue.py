"""六期 B88（#2119）：候选（status=candidate）抽检 pending 超 3 天，派知识专家抽检卡并列入入库例外清单。

覆盖 3 天前后、已判关卡、不重复派（全组只一人一张、例外清单只一行）。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update

from app.core.db import SessionLocal
from app.core.permissions import KNOWLEDGE_EXPERT
from app.kb import agent_sample, candidate, ingest_run
from app.kb.items import ItemMeta, VersionContent, create_item
from app.models import KbReview, KbVersion, User
from app.project import my_tasks as mt

from .conftest import create_user

BODY = "## 要求\n\n应定期开展访问控制策略复核。\n\n## 适用\n\n通用。"


MADE: list[int] = []


@pytest.fixture(autouse=True)
def _cleanup():
    """候选留在库里会被其他测试的 promote_due 扫到（公司做法须他人确认才发布），用完改为已拒收。"""
    yield
    with SessionLocal() as db:
        db.execute(update(KbVersion).where(KbVersion.id.in_(MADE)).values(status="rejected"))
        db.commit()
    MADE.clear()


def _user(*roles: str) -> User:
    name = create_user(roles)[0]
    with SessionLocal() as db:
        return db.scalar(select(User).where(User.username == name))


def _cand(author: User, days: float, auto_review: str = "agent", flag: bool = False) -> int:
    with SessionLocal() as db:
        m = ItemMeta(layer="L2", domain="OPS", product="SOC", doc_type="TPL", stage="设计", capabilities=["运营"])
        c = VersionContent(title=f"候选抽检{uuid.uuid4().hex[:6]}", body=BODY, source_type="expert",
                           source_detail="专家萃取：示范")
        v = create_item(db, m, c, created_by=author.username)
        v.status, v.auto_review, v.sample_state = candidate.STATUS, auto_review, "pending"
        v.candidate_since = datetime.now(timezone.utc) - timedelta(days=days)
        if flag:
            db.add(KbReview(version_id=v.id, reviewer="agent:kb-sampler", review_role=agent_sample.ROLE, decision="flag",
                            comment="Agent 抽检：拿不准，转人工抽检", findings={}))
        db.commit()
        MADE.append(v.id)
        return v.id


def _cards(user: User, vid: int) -> list[mt.Task]:
    with SessionLocal() as db:
        return [t for t in mt.collect_items(db, db.merge(user), routed=True) if t.kind == "sample" and t.ref_id == vid]


def _group_rows(vid: int) -> list[dict]:
    with SessionLocal() as db:
        return [r for r in mt.group(db, "sample") if r["ref_id"] == vid]


def _exc(vid: int) -> list[dict]:
    with SessionLocal() as db:
        return [r for r in ingest_run.exceptions(db) if r.get("version_id") == vid]


def test_overdue_candidate_gets_one_sample_card_and_exception_row():
    author = _user(KNOWLEDGE_EXPERT)
    experts = [_user(KNOWLEDGE_EXPERT) for _ in range(2)]
    old = _cand(author, 3.5)
    rows = _group_rows(old)                                    # 全组只派一人一张（共享库里可能派给别的专家）
    assert len(rows) == 1 and rows[0]["assignee"] != author.username     # 不派回作者
    assert _cards(author, old) == []
    with SessionLocal() as db:
        assignee = db.scalar(select(User).where(User.username == rows[0]["assignee"]))
    got = _cards(assignee, old)
    assert len(got) == 1 and got[0].link.endswith(f"version={old}")
    assert sum(len(_cards(e, old)) for e in experts if e.username != assignee.username) == 0
    exc = _exc(old)
    assert [r["kind"] for r in exc] == ["sample_overdue"]
    assert exc[0]["label"] == ingest_run.EXCEPTION_KINDS["sample_overdue"]


def test_fresh_candidate_not_dispatched():
    author = _user(KNOWLEDGE_EXPERT)
    _user(KNOWLEDGE_EXPERT)
    fresh = _cand(author, 2.5, auto_review="platform")
    assert _group_rows(fresh) == []
    assert _exc(fresh) == []


def test_platform_unsure_candidate_overdue_listed_once():
    author = _user(KNOWLEDGE_EXPERT)
    _user(KNOWLEDGE_EXPERT)
    vid = _cand(author, 4, auto_review="platform", flag=True)
    assert len(_group_rows(vid)) == 1
    assert [r["kind"] for r in _exc(vid)] == ["unsure"]        # 拿不准的候选也进清单，不与超时重复列


def test_judged_candidate_card_closes():
    author = _user(KNOWLEDGE_EXPERT)
    _user(KNOWLEDGE_EXPERT)
    vid = _cand(author, 5)
    assert len(_group_rows(vid)) == 1
    with SessionLocal() as db:
        db.get(KbVersion, vid).sample_state = "passed"
        db.commit()
    assert _group_rows(vid) == []
    assert _exc(vid) == []


def test_resolve_release_overdue_candidate_marks_passed():
    author = _user(KNOWLEDGE_EXPERT)
    vid = _cand(author, 4)
    with SessionLocal() as db:
        v = db.get(KbVersion, vid)
        assert ingest_run.exception_kind(db, v) == "sample_overdue"
        assert ingest_run.resolve(db, v, "admin-x", "release") == candidate.STATUS
        assert v.sample_state == "passed"
