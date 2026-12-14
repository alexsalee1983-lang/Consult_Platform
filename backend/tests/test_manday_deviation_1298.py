"""issue 1298（#1240 二c）：人日偏差超过 0.5 天提醒项目经理。

偏差 = 截至上周（本周一之前）本人确认的实际人日 − 计划人日（合同 + 已生效变更，按合同工期线性折算到本周一）；
|偏差| > 0.5 天给项目经理出一张“我的任务”卡（manday_deviation），不超过不打扰；成员看不到。
复用 #1229 ③ 的人日表（manday_entries），不另建迁移。虚拟客户数据；规则在 app/project/plan_mandays.py。
"""
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import MandayEntry, Project
from app.project import my_tasks, plan_mandays

from .test_requirements_a73 import _clients

MON = date.today() - timedelta(days=date.today().weekday())
TODAY = MON + timedelta(days=2)       # issue 1459：固定“今天”为本周三，导入与执行跨零点（周日→周一）也不错位


class _FixedDate(date):
    @classmethod
    def today(cls) -> date:
        return TODAY


@pytest.fixture
def window(monkeypatch):
    """合同工期 10 周、已过 4 周：计划人日 = 合同 × 0.4；规则里的 date.today() 固定为 TODAY。"""
    monkeypatch.setattr(plan_mandays, "date", _FixedDate)
    monkeypatch.setattr(my_tasks, "date", _FixedDate)          # “我的任务”取 today 后传给 deviation_projects
    monkeypatch.setattr(plan_mandays, "_window", lambda db, p, today: (MON - timedelta(weeks=4), MON + timedelta(weeks=6)))


def _setup(code: str, *days: float) -> tuple[int, float]:
    with SessionLocal() as db:
        p = db.scalars(select(Project).where(Project.code == code)).one()
        for i, d in enumerate(days):
            db.add(MandayEntry(project_id=p.id, username=f"u{i}", week=MON - timedelta(weeks=1 + i), confirmed=d))
        db.commit()
        dev = plan_mandays.deviation(db, p)
        assert dev is not None
        return p.id, dev["planned"]


def _cards(c, code: str) -> list[dict]:
    r = c.get("/api/my-tasks")
    assert r.status_code == 200, r.text
    return [t for t in r.json()["tasks"] if t["kind"] == "manday_deviation" and t["project_code"] == code]


def test_over_half_day_reminds_manager_only(window):
    code, member, pm = _clients()
    with SessionLocal() as db:
        p = db.scalars(select(Project).where(Project.code == code)).one()
        planned = plan_mandays.deviation(db, p, entries_required=False)["planned"]
    assert planned > 1
    _setup(code, planned + 1.5)
    with SessionLocal() as db:
        p = db.scalars(select(Project).where(Project.code == code)).one()
        dev = plan_mandays.deviation(db, p)
    assert dev["over"] is True and dev["deviation"] == pytest.approx(1.5, abs=0.11)
    cards = _cards(pm, code)
    assert len(cards) == 1 and "超出" in cards[0]["title"]
    assert cards[0]["link"] == f"/project/{code}/plan"            # issue 1333：人日页签下线，提醒落在甘特页“问题与风险”
    assert _cards(member, code) == []                       # 只给项目经理


def test_within_half_day_no_card(window):
    code, _, pm = _clients()
    with SessionLocal() as db:
        p = db.scalars(select(Project).where(Project.code == code)).one()
        planned = plan_mandays.deviation(db, p, entries_required=False)["planned"]
    _setup(code, planned - 0.4)
    assert _cards(pm, code) == []


def test_under_plan_also_reminds(window):
    code, _, pm = _clients()
    with SessionLocal() as db:
        p = db.scalars(select(Project).where(Project.code == code)).one()
        planned = plan_mandays.deviation(db, p, entries_required=False)["planned"]
    _setup(code, max(planned - 2, 0))
    cards = _cards(pm, code)
    assert len(cards) == 1 and "少于" in cards[0]["title"]


def test_current_week_and_no_entries_ignored(window):
    code, _, pm = _clients()
    assert _cards(pm, code) == []                           # 没人填人日：不打扰
    with SessionLocal() as db:
        p = db.scalars(select(Project).where(Project.code == code)).one()
        db.add(MandayEntry(project_id=p.id, username="u9", week=MON, confirmed=7))   # 本周还没过完，不计
        db.commit()
        assert plan_mandays.deviation(db, p) is None
    assert _cards(pm, code) == []


def test_mandays_payload_carries_deviation(window):
    code, member, _ = _clients()
    with SessionLocal() as db:
        p = db.scalars(select(Project).where(Project.code == code)).one()
        planned = plan_mandays.deviation(db, p, entries_required=False)["planned"]
    _setup(code, planned + 3)
    b = member.get(f"/api/projects/{code}/mandays").json()
    assert b["deviation"]["over"] is True and "计划" in b["deviation"]["text"]


def test_real_window_does_not_crash():
    code, _, pm = _clients()
    with SessionLocal() as db:
        p = db.scalars(select(Project).where(Project.code == code)).one()
        db.add(MandayEntry(project_id=p.id, username="u1", week=MON - timedelta(weeks=1), confirmed=3))
        db.commit()
        d = plan_mandays.deviation(db, p)
        assert d is None or {"actual", "planned", "over"} <= d.keys()
    assert pm.get("/api/my-tasks").status_code == 200


# ---- issue 1348：确认入口下线后，实际人日改从工时日志（平台内编辑记录）按周累计，本人确认数覆盖 ----

def _log(db, p: Project, who: str, days: list[date]) -> None:
    """在本项目一份交付件里按给定日期各写一版章节（每天一条编辑记录）。"""
    from datetime import datetime, time, timezone

    from app.models import Deliverable, DeliverableSection, SectionVersion
    d = Deliverable(code="D2", title="工时日志示范", status="draft")
    p.deliverables.append(d)
    db.flush()
    s = DeliverableSection(deliverable_id=d.id, seq=1, title="章节", current_version=len(days), created_by=who)
    db.add(s)
    db.flush()
    for i, day in enumerate(days, start=1):
        db.add(SectionVersion(section_id=s.id, version=i, body="正文", char_count=2, body_sha="x", author=who,
                              created_at=datetime.combine(day, time(10), tzinfo=timezone.utc)))
    db.commit()


def test_actual_from_edit_log_without_confirmation(window):
    """没人确认过人日，也按编辑记录估算：上周 3 天 + 上上周 6 天（每周封顶 5 天）= 8 天；本周的编辑不计。"""
    code, _, pm = _clients()
    w1, w2 = MON - timedelta(weeks=1), MON - timedelta(weeks=2)
    with SessionLocal() as db:
        p = db.scalars(select(Project).where(Project.code == code)).one()
        _log(db, p, "u1", [w1, w1 + timedelta(days=1), w1 + timedelta(days=2),
                           *[w2 + timedelta(days=i) for i in range(6)], MON])
        dev = plan_mandays.deviation(db, p)
    assert dev is not None and dev["actual"] == 8
    planned = dev["planned"]
    cards = _cards(pm, code)
    assert len(cards) == (1 if abs(8 - planned) > 0.5 else 0)


def test_confirmed_overrides_logged_week(window):
    """同一人同一周有本人确认数时以确认数为准，其余周仍取编辑记录。"""
    code, member, _ = _clients()
    w1, w2 = MON - timedelta(weeks=1), MON - timedelta(weeks=2)
    with SessionLocal() as db:
        p = db.scalars(select(Project).where(Project.code == code)).one()
        _log(db, p, "u1", [w1, w1 + timedelta(days=1), w2])
        db.add(MandayEntry(project_id=p.id, username="u1", week=w1, confirmed=0.5))
        db.commit()
        assert plan_mandays.deviation(db, p)["actual"] == 1.5          # 上周确认 0.5 + 上上周记录 1
    b = member.get(f"/api/projects/{code}/mandays").json()
    assert b["used_days"] == 1.5 and [x["cum"] for x in b["series"]] == [1, 1.5]
