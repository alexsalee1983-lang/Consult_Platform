"""六期 F2（走查 14 条）：任务卡深链直达要办的那一项；驾驶舱“本项目待办 · 逾期”；卡片 ≤15 分钟；
全组与“我的”同一排序口径；不在本人清单里的卡告诉在谁那里。"""
import secrets
from datetime import date, timedelta

from app.core.db import SessionLocal
from app.main import app
from app.models import Confirmation, KbGap, Project, User
from app.project import my_tasks as mt

from .conftest import create_user, logged_in_client


def _project() -> tuple[str, int]:
    code = f"DL-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard")
        db.add(p)
        db.commit()
        return code, p.id


def test_confirmation_card_deep_links_to_the_card_and_flags_overdue():
    code, pid = _project()
    pm = create_user(("consultant",), {code: "manager"})
    with SessionLocal() as db:
        db.add_all([Confirmation(project_id=pid, kind="scope", title="确认值班模式", agent="方案设计 Agent", recommendation="A"),
                    Confirmation(project_id=pid, kind="scope", title="超时未定", agent="方案设计 Agent", recommendation="A",
                                 remind_stage=1)])
        db.commit()
        ids = {c.title: c.id for c in db.query(Confirmation).filter(Confirmation.project_id == pid)}
    with logged_in_client(app, pm) as c:
        tasks = [t for t in c.get("/api/my-tasks").json()["tasks"] if t["project_code"] == code]
    fresh = next(t for t in tasks if t["ref_id"] == ids["确认值班模式"])
    late = next(t for t in tasks if t["ref_id"] == ids["超时未定"])
    assert fresh["link"] == f"/project/{code}?focus=card:{ids['确认值班模式']}"
    assert fresh["overdue"] is False and late["overdue"] is True
    assert all(t["part"] == 0 for t in tasks)


def test_overdue_by_due_date():
    t = mt.Task(kind="selfeval", ref_id=1, title="x", link="/", due=date.today() - timedelta(days=1))
    assert t.overdue_on(date.today()) is True
    assert mt.Task(kind="selfeval", ref_id=2, title="y", link="/", due=date.today()).overdue_on(date.today()) is False


def test_long_batch_card_splits_into_parts_of_at_most_15_minutes():
    big = mt.Task(kind="kb_content", ref_id=7, title="批次 B1 待审", link="/kb/review?batch=B1", count=7)
    small = mt.Task(kind="kb_content", ref_id=8, title="批次 B2 待审", link="/kb/review?batch=B2", count=3)
    one = mt.Task(kind="domain_review", ref_id=9, title="统一域", link="/kb/signoff", count=1)
    out = mt.split_long([big, small, one])
    parts = [t for t in out if t.ref_id == 7]
    assert [(t.count, t.part) for t in parts] == [(3, 1), (3, 2), (1, 3)]
    assert all(t.minutes <= mt.CARD_MAX_MINUTES and t.link == big.link for t in parts)
    assert parts[0].title == "批次 B1 待审（第 1/3 份，3 条）"
    assert [t for t in out if t.ref_id == 8][0].part == 0       # 15 分钟以内不拆
    assert [t for t in out if t.ref_id == 9][0].part == 0       # 单条不拆


def test_group_queue_sorted_by_priority_like_mine():
    key = f"grp-{secrets.token_hex(4)}"
    with SessionLocal() as db:
        db.add(KbGap(gap_key=key, need="条目", status="open", route="extract", assignee="expert_x", remind_stage=1))
        db.commit()
    expert = logged_in_client(app, create_user(("knowledge_expert",)))
    rows = expert.get("/api/my-tasks/group").json()["rows"]
    pri = [r["priority"] for r in rows]
    assert pri == sorted(pri, reverse=True) and all(p > 0 for p in pri)


def test_locate_tells_who_holds_a_knowledge_card_but_not_project_cards():
    name = "ex_" + secrets.token_hex(4)
    create_user(("knowledge_expert",), username=name)
    with SessionLocal() as db:
        u = db.query(User).filter(User.username == name).one()
        u.display_name = "陈专家"
        g = KbGap(gap_key=f"loc-{secrets.token_hex(4)}", need="条目", status="open", route="extract", assignee=name)
        db.add(g)
        db.commit()
        gid = g.id
    code, pid = _project()
    with SessionLocal() as db:
        cf = Confirmation(project_id=pid, kind="scope", title="别人的项目卡", agent="方案设计 Agent")
        db.add(cf)
        db.commit()
        cid = cf.id
    consultant = logged_in_client(app, create_user(("consultant",)))
    r = consultant.get(f"/api/my-tasks/locate?kind=kb_gap&ref_id={gid}")
    assert r.status_code == 200 and r.json()["state"] == "other" and r.json()["who"] == "陈专家"
    r = consultant.get(f"/api/my-tasks/locate?kind=confirmation&ref_id={cid}")
    assert r.json() == {"state": "none", "who": "", "title": ""}      # 非成员不外露项目卡
    assert consultant.get("/api/my-tasks/locate?kind=kb_gap&ref_id=999999").json()["state"] == "none"
