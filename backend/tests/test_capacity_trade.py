"""六期 A97 后续（#791）：专家本周工时排满后，影响在办项目的知识卡转一张“排不上，需取舍”卡给负责人。

《平台整体设计总成》2.3“排不上，需取舍”行、容量行；知识中心 v3.2 4.3：超出的不进专家队列，
转一张卡给咨询业务负责人，选加人、延期或放弃该章（示意 27 d:trade 抽屉）。
卡上只给张数、分钟数和在办项目数，不给项目代号（负责人不一定是项目成员，红线 6）。
"""
from datetime import date

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, User
from app.project import capacity_trade as ct
from app.project import my_tasks as mt

from .conftest import create_user, logged_in_client

TODAY = date(2026, 12, 4)
W = mt.Weights(impact=1.0, uncertainty=1.0, quota=50)


def _t(kind: str, title: str, impact: float = 0.0, **kw) -> mt.Task:
    return mt.Task(kind=kind, ref_id=hash(title) % 10000, title=title, link="/", impact=impact, **kw)


def test_overflow_is_minutes_beyond_weekly_cap_regardless_of_count_cap():
    ranked = mt.rank([_t("kb_content", f"k{i}", impact=i) for i in range(5)] + [_t("poison", "p")], W, today=TODAY)
    per = next(t for t in ranked if t.know_type).minutes
    over = ct.overflow(ranked, per * 2)
    assert [t.title for t in over] == ["k2", "k1", "k0"]          # 按排序值装满后剩下的
    assert ct.overflow(ranked, per * 10) == []


def test_only_cards_that_affect_live_projects_need_a_trade():
    assert ct.affects(_t("kb_content", "a", projects=(3,)))
    assert ct.affects(_t("kb_gap", "b", demand=2))
    assert not ct.affects(_t("kb_content", "c"))                  # 没有在办项目要用：排队等就行，不打扰负责人


def _fake_expert_tasks(monkeypatch, n: int = 3):
    per = mt.MINUTES["kb_content"]

    def tasks(db, user):
        return [_t("kb_content", f"{user.username}-k{i}", impact=1, projects=(i % 2 + 1,)) for i in range(n)] + \
               [_t("kb_content", f"{user.username}-idle")]
    monkeypatch.setattr(ct, "_expert_tasks", tasks)
    monkeypatch.setattr(ct, "_week_minutes", lambda: per)          # 每周只装得下一张
    return per


@pytest.fixture()
def lead_and_expert(monkeypatch):
    _fake_expert_tasks(monkeypatch)
    ex = create_user(("knowledge_expert",))
    lead = create_user(("project_lead",))
    with SessionLocal() as db:
        ex_id = db.scalar(select(User.id).where(User.username == ex[0]))
    return lead, ex, ex_id


def _trade_cards(c) -> list[dict]:
    return [t for t in c.get("/api/my-tasks").json()["tasks"] if t["kind"] == ct.KIND]


def test_lead_gets_one_trade_card_per_full_expert(lead_and_expert):
    lead, ex, ex_id = lead_and_expert
    with logged_in_client(app, lead) as c:
        cards = [t for t in _trade_cards(c) if t["ref_id"] == ex_id]
    assert len(cards) == 1
    t = cards[0]
    assert t["group"] == "exception" and t["domain"] == "knowledge" and t["know_type"] == ""
    assert "排不上" in t["title"] and "2 张卡" in t["title"]       # 3 张影响项目的，装下 1 张
    assert "2 个在办项目" in t["impact_text"]
    assert "BANK" not in t["title"] + t["impact_text"] + t["supplement"]
    assert "加人" in t["supplement"] and "延期" in t["supplement"] and "放弃该章" in t["supplement"]
    with logged_in_client(app, ex) as c:                           # 专家本人不收这张卡
        assert _trade_cards(c) == []


def test_lead_decides_once_card_gone_and_audited(lead_and_expert):
    lead, _, ex_id = lead_and_expert
    with logged_in_client(app, lead) as c:
        r = c.post("/api/my-tasks/trade", json={"expert_id": ex_id, "choice": "delay"})
        assert r.status_code == 200, r.text
        assert r.json()["choice"] == "延期"
        assert all(t["ref_id"] != ex_id for t in _trade_cards(c))   # 本周不再出现
        assert c.post("/api/my-tasks/trade", json={"expert_id": ex_id, "choice": "add"}).status_code == 404
        assert c.post("/api/my-tasks/trade", json={"expert_id": ex_id, "choice": "zzz"}).status_code == 422
    with SessionLocal() as db:
        row = db.scalars(select(AuditLog).where(AuditLog.action == "tasks.trade").order_by(AuditLog.id.desc())).first()
    assert row is not None and row.result == "ok"


def test_trade_needs_project_lead(lead_and_expert):
    _, ex, ex_id = lead_and_expert
    with logged_in_client(app, ex) as c:
        assert c.post("/api/my-tasks/trade", json={"expert_id": ex_id, "choice": "drop"}).status_code == 403


def test_no_card_for_unknown_expert(lead_and_expert):
    lead, _, _ = lead_and_expert
    with logged_in_client(app, lead) as c:
        assert c.post("/api/my-tasks/trade", json={"expert_id": 999999, "choice": "drop"}).status_code == 404


def test_week_start_is_utc_so_sqlite_compare_holds_across_beijing_monday():
    # 北京时间周一 02:00 = UTC 周日 18:00：周起点须换成 UTC 再与库里的 UTC 时间比较（SQLite 按字符串比）
    from datetime import UTC, datetime
    ws = ct._week_start(datetime(2026, 12, 6, 18, 0, tzinfo=UTC))
    assert ws.utcoffset().total_seconds() == 0
    assert ws == datetime(2026, 12, 6, 16, 0, tzinfo=UTC)
    assert ws.replace(tzinfo=None) <= datetime(2026, 12, 6, 18, 0)
