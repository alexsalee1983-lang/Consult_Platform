"""#1151 上线前差距③：D30 公司做法确认、来源确认任务卡；D31 知识待办 3 个工作日提醒、7 天升级；D32 基准数据认可卡。"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select

from app.core import clock
from app.core.db import SessionLocal
from app.core.permissions import KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT, PROJECT_LEAD
from app.kb import expert_bench, gap_pool
from app.kb import review as rv
from app.kb.acquisition import Signal
from app.kb.items import ItemMeta, VersionContent, create_item
from app.models import KbGap, KbReview, KbVersion, User
from app.project import my_tasks as mt

from .conftest import create_user

BODY = "## 做法\n\n按示范步骤开展值班交接。\n\n## 适用\n\n中型 SOC。"
HOST = "https://d30.example.org"


def _user(*roles: str) -> User:
    name = create_user(roles)[0]
    with SessionLocal() as db:
        return db.scalar(select(User).where(User.username == name))


def _candidate(author: User, doc_type: str) -> int:
    with SessionLocal() as db:
        m = ItemMeta(layer="L2", domain="OPS", product="SOC", doc_type=doc_type, stage="设计", capabilities=["运营"])
        c = VersionContent(title=f"示范{doc_type}{uuid.uuid4().hex[:6]}", body=BODY, source_type="expert",
                           source_detail="专家萃取：示范")
        v = create_item(db, m, c, created_by=author.username)
        v.deid_status = "passed"
        db.commit()
        rv.submit(db, db.merge(author), v)
        db.add(KbReview(version_id=v.id, reviewer="agent:kb-reviewer", review_role="agent", decision="approve",
                        comment="依据：专家萃取访谈记录", findings={}))
        db.commit()
        return v.id


def _age(version_id: int, days: int) -> None:
    with SessionLocal() as db:
        db.get(KbVersion, version_id).submitted_at = datetime.now(timezone.utc) - timedelta(days=days)
        db.commit()


def _mine(user: User) -> list[mt.Task]:
    with SessionLocal() as db:
        return mt.collect_items(db, db.merge(user))


@pytest.fixture()
def gaps():
    def wipe() -> None:
        with SessionLocal() as db:
            db.execute(delete(KbGap))
            db.commit()
    wipe()
    with SessionLocal() as db:
        gap_pool.record(db, [Signal(f"{HOST}/notice/1", "external", "EV-D30A", impact=5, authority=1),
                             Signal(f"{HOST}/notice/2", "external", "EV-D30B", impact=3, authority=1)])
        gap_pool.run_week(db, date(2026, 12, 7))
        ids = [g.id for g in db.scalars(select(KbGap).where(KbGap.plan == "confirm"))]
    yield ids
    wipe()


def test_practice_and_benchmark_cards_for_expert():
    author, expert = _user(KNOWLEDGE_EXPERT), _user(KNOWLEDGE_EXPERT)
    tpl, bmk = _candidate(author, "TPL"), _candidate(author, "BMK")
    mine = {t.ref_id: t for t in _mine(expert) if t.ref_id in (tpl, bmk) and t.kind not in ("kb_compliance",)}
    assert mine[tpl].kind == "practice" and mine[tpl].action == "去认可"
    assert mine[bmk].kind == "benchmark" and mine[bmk].know_type == "认可"
    assert mine[bmk].link == f"/kb/card/practice?v={bmk}"
    assert mt.KINDS["benchmark"] == "基准数据认可"
    with SessionLocal() as db:                           # 专家工作台照样取到公司做法、基准数据
        ids = {c["version_id"] for c in expert_bench.cards(db, db.merge(expert))["cards"]}
    assert {tpl, bmk} <= ids


def test_kinds_all_available():
    with SessionLocal() as db:
        s = mt.summary(db, _user(KNOWLEDGE_EXPERT))
    assert s["kinds"]["practice"]["available"] and s["kinds"]["source_confirm"]["available"]


def test_source_confirm_card_for_admin_only(gaps):
    admin, expert = _user(KNOWLEDGE_ADMIN), _user(KNOWLEDGE_EXPERT)
    cards = [t for t in _mine(admin) if t.kind == "source_confirm"]
    assert len(cards) == 1 and cards[0].count == 2 and "d30.example.org" in cards[0].title
    assert cards[0].link == f"/kb/card/source?ref={cards[0].ref_id}" and cards[0].know_type == "批新来源"
    assert not [t for t in _mine(expert) if t.kind == "source_confirm"]


def test_remind_after_3_workdays_and_escalate_after_7_days(gaps):
    author, expert, lead = _user(KNOWLEDGE_EXPERT), _user(KNOWLEDGE_EXPERT), _user(PROJECT_LEAD)
    fresh, mid, old = (_candidate(author, "TPL") for _ in range(3))
    _age(mid, 5)                                         # 5 个自然日 ≥ 3 个工作日（任意起点）
    _age(old, 8)
    with SessionLocal() as db:
        for g in db.scalars(select(KbGap).where(KbGap.id.in_(gaps))):
            g.opened_at = datetime.now(timezone.utc) - timedelta(days=8)
        db.commit()
    by = {t.ref_id: t for t in _mine(expert) if t.kind == "practice"}
    assert not by[fresh].late
    assert by[mid].late and by[mid].layer_on(clock.today()) == "today" and "3 个工作日" in by[mid].situation
    assert by[old].late and "已升级" in by[old].situation
    esc = [t for t in _mine(lead) if t.kind == "kb_overdue"]
    assert len(esc) == 1 and esc[0].count >= 2           # 超 7 天的公司做法 1 条 + 来源确认 2 条
    assert esc[0].group == "exception"
    assert esc[0].link == "/kb/card/overdue"            # #1234 K2：卡内督办，不再落旧审批队列
    rows = esc[0].items                                  # 卡内明细：事项、派给、已等天数，不含正文
    assert {r["kind"] for r in rows} >= {"practice", "source_confirm"}
    assert all(r["days"] >= 7 and set(r) == {"kind", "kind_name", "title", "assignee", "days"} for r in rows)
    assert not [t for t in _mine(expert) if t.kind == "kb_overdue"]


def test_stage_rule():
    now = datetime(2026, 12, 10, 9, tzinfo=timezone.utc)   # 周四
    assert mt.remind_stage(now - timedelta(days=2), now) == 0
    assert mt.remind_stage(datetime(2026, 12, 4, 9, tzinfo=timezone.utc), now) == 1   # 上周五 → 3 个工作日
    assert mt.remind_stage(now - timedelta(days=7), now) == 2


def test_conflict_card_says_arbitrate_and_opens_practice_card():
    """K2 ②：知识审核 Agent 判“可能重复或冲突”的公司做法，卡上写“裁决冲突”，按钮“去裁决”，直达认可页（冲突题在卡内答）。"""
    author, expert = _user(KNOWLEDGE_EXPERT), _user(KNOWLEDGE_EXPERT)
    vid = _candidate(author, "TPL")
    with SessionLocal() as db:
        r = db.scalar(select(KbReview).where(KbReview.version_id == vid, KbReview.review_role == "agent"))
        r.findings = {"checks": {"no_conflict": {"pass": False, "reason": "与已有做法分级口径不同"}}}
        db.commit()
    t = next(t for t in _mine(expert) if t.ref_id == vid and t.kind == "practice")
    assert t.situation.startswith("裁决冲突") and t.action == "去裁决"
    assert t.link == f"/kb/card/practice?v={vid}"
    plain = _candidate(author, "TPL")                     # 没判冲突的照旧
    t2 = next(t for t in _mine(expert) if t.ref_id == plain and t.kind == "practice")
    assert not t2.situation.startswith("裁决冲突") and t2.action == "去认可"
