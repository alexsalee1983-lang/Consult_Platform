"""六期 A97（《平台整体设计总成》2.2、2.3；知识中心 v3.2 第八节 4.3）：专家每周可用工时上限。

知识专家的知识任务卡按排序值累计预计分钟，超出每周上限的不进本人队列，只计入“已排队”；
我的任务右栏给出本周工时（上限、已排）。非知识专家不给这一栏。
"""
from datetime import date

from app.main import app
from app.project import my_tasks as mt

from .conftest import create_user, logged_in_client

TODAY = date(2026, 12, 4)
W = mt.Weights(impact=1.0, uncertainty=1.0, quota=50)


def _t(kind: str, title: str, impact: float = 0.0) -> mt.Task:
    return mt.Task(kind=kind, ref_id=hash(title) % 10000, title=title, link="/", impact=impact)


def test_cap_knowledge_stops_at_weekly_minutes():
    ranked = mt.rank([_t("kb_content", f"k{i}", impact=i) for i in range(5)] + [_t("poison", "p")], W, today=TODAY)
    per = next(t for t in ranked if t.know_type).minutes
    shown, queued = mt.cap_knowledge(ranked, 20, minutes=per * 2)
    assert [t.title for t in shown if t.know_type] == ["k4", "k3"]   # 按排序值装满工时为止
    assert queued == 3
    assert "p" in {t.title for t in shown}                          # 例外卡不受工时上限


def test_cap_knowledge_without_minutes_keeps_count_rule():
    ranked = mt.rank([_t("kb_content", f"k{i}", impact=i) for i in range(5)], W, today=TODAY)
    shown, queued = mt.cap_knowledge(ranked, 2)
    assert queued == 3 and len(shown) == 2


def test_api_week_hours_only_for_knowledge_expert():
    ex = create_user(("knowledge_expert",))
    with logged_in_client(app, ex) as c:
        body = c.get("/api/my-tasks").json()
    assert body["week"]["cap_minutes"] == 960
    assert 0 <= body["week"]["planned_minutes"] <= 960
    pm = create_user(("consultant",))
    with logged_in_client(app, pm) as c:
        assert c.get("/api/my-tasks").json()["week"] is None
