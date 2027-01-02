"""六期 B50：每月知识建设计划——每月 1 日生成、按“近期要用的必填缺 > 红格 > 橙格”排序、按专家周工时排本月能做完的、
排不下的列下月；月中新缺口或工时变化自动重排（规则版本 + B56 快照编号，只存数值和编号）；知识管理员调优先级须写理由；
给 B73 的完成情况数据接口。只用虚拟缺口。"""
import json
import secrets
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import delete, select

from app.core.db import SessionLocal
from app.kb import month_plan as mp
from app.main import app
from app.models import AuditLog, KbGap
from app.models.kb import KbHealthSnapshot

from .conftest import create_user, logged_in_client

DAY = date(2031, 5, 1)          # 远离“今天”，免得与 worker、其他用例的快照撞日期
CAP = {"experts": 1, "week_minutes": 100000}


def _v33() -> dict:
    return {"rules_version": "v33-1", "recent_days": 90, "products": {}, "heat": {}, "slots": {}}


@pytest.fixture(autouse=True)
def _clean():
    yield
    with SessionLocal() as db:
        db.execute(delete(KbHealthSnapshot).where(KbHealthSnapshot.snap_date >= date(2031, 5, 1),
                                                  KbHealthSnapshot.snap_date <= date(2031, 7, 31)))
        db.commit()


def _gaps(db, tag: str, specs: list[tuple[str, int, date | None]]) -> dict[str, KbGap]:
    out = {}
    for name, demand, need_by in specs:
        g = KbGap(gap_key=f"b50-{tag}-{name}", need="条目", status="open", demand=demand, need_by=need_by, route="draft")
        db.add(g)
        out[name] = g
    db.commit()
    return out


def _rec(tag: str, specs: list[tuple[str, bool, float, str]], domains: dict[str, list[str]] | None = None) -> list[dict]:
    hours = {"依据": 0.25, "方法": 0.5, "实践": 1.0}
    return [{"key": f"b50-{tag}-{n}", "layer": la, "products": ["SOC"], "red": red, "sort": s, "projects": 0,
             "hours": hours[la], "domains": (domains or {}).get(n, [])} for n, red, s, la in specs]


def _close(db, gid: int, reason: str = "published", on: date = DAY) -> None:
    g = db.get(KbGap, gid)
    g.status, g.close_reason = "closed", reason
    g.closed_at = datetime(on.year, on.month, on.day, 3, tzinfo=timezone.utc)
    db.commit()


def test_rank_tiers_then_score_and_pins():
    e = [{"gap": 1, "tier": 2, "score": 9.0, "minutes": 30, "need_by": None},
         {"gap": 2, "tier": 1, "score": 1.0, "minutes": 30, "need_by": None},
         {"gap": 3, "tier": 0, "score": 0.5, "minutes": 30, "need_by": None},
         {"gap": 4, "tier": 1, "score": 5.0, "minutes": 30, "need_by": None}]
    assert [x["gap"] for x in mp.rank(e)] == [3, 4, 2, 1]                # 近期要用的必填缺 > 红格 > 橙格，同档按排序值
    assert [x["gap"] for x in mp.rank(e, {"1": 1})] == [1, 3, 4, 2]      # 知识管理员把 1 调到第 1 位


def test_schedule_fits_month_capacity_rest_next_month():
    e = [{"gap": i, "tier": 0, "score": 1.0, "minutes": 60, "need_by": None} for i in range(1, 8)]
    caps = mp.week_caps(date(2031, 5, 1), 120)       # 5 月：1～7、8～14、15～21、22～28、29～31
    assert [c["week"] for c in caps] == [1, 2, 3, 4, 5] and caps[0]["cap"] == 120 and caps[4]["cap"] == round(120 * 3 / 7)
    planned, nxt = mp.schedule(e, caps)
    assert [x["week"] for x in planned] == [1, 1, 2, 2, 3, 3, 4]       # 每周 120 分钟装两条
    assert nxt == []
    mid = mp.week_caps(date(2031, 5, 20), 120)        # 月中重排：只剩第 3 周 2 天和第 4、5 周
    assert mid[0] == {"week": 3, "cap": round(120 * 2 / 7)}
    planned, nxt = mp.schedule(e, mid)
    assert len(planned) == 3 and [x["gap"] for x in nxt] == [4, 5, 6, 7]   # 34+120+51 分钟装 3 条；排不下的列下月，次序不打乱


def test_build_stores_numbers_in_snapshot_and_refreshes():
    tag = secrets.token_hex(3)
    with SessionLocal() as db:
        g = _gaps(db, tag, [("near", 2, None), ("red", 0, None), ("orange", 0, None), ("other", 0, None)])
        ids = {k: v.id for k, v in g.items()}
        assert mp.due(db, DAY) == "monthly"
        rec = _rec(tag, [("near", True, 1.0, "方法"), ("red", True, 3.0, "实践"), ("orange", False, 9.0, "依据")])
        plan = mp.build(db, DAY, reason="monthly", rec=rec, v33=_v33(), experts=1, week_minutes=100000)
        snap = db.scalar(select(KbHealthSnapshot).where(KbHealthSnapshot.snap_date == DAY))
        assert snap.cells[mp.KEY]["revision"] == 1 and plan["snapshot_id"] == snap.id
        assert plan["rules_version"] == mp.RULES_VERSION and plan["reconcile_rules"] == "v33-1"
        mine = [x for x in plan["items"] if x["gap"] in ids.values()]
        assert [x["gap"] for x in mine] == [ids["near"], ids["red"], ids["orange"], ids["other"]]
        assert [x["minutes"] for x in mine] == [30, 60, 15, 30]
        assert tag not in json.dumps(snap.cells[mp.KEY], ensure_ascii=False)    # 只存编号和数值，不存缺口键
        assert mp.due(db, DAY, **CAP) is None
        # 月中：完成一条、进来一条新缺口 → 自动重排，已完成的保留在计划里
        _close(db, ids["near"], on=date(2031, 5, 3))
        _gaps(db, tag, [("new", 0, None)])
        assert mp.due(db, date(2031, 5, 10), **CAP) == "refresh"
        plan2 = mp.build(db, date(2031, 5, 10), reason="refresh", rec=rec, v33=_v33(), experts=1, week_minutes=100000)
        assert plan2["revision"] == 2 and plan2["snapshot_id"] != plan["snapshot_id"]
        assert [h["revision"] for h in plan2["history"]] == [1, 2]
        got = {x["gap"] for x in plan2["items"]}
        assert ids["near"] in got and ids["other"] in got
        assert mp.due(db, date(2031, 5, 10), **CAP) is None
        assert mp.due(db, date(2031, 5, 10), experts=3, week_minutes=100000) == "refresh"   # 专家工时变化也重排
        # B73 数据接口：只给数值
        out = mp.outcome(db, "2031-05")
        assert out["plan"] and out["target"] == len(plan2["items"]) and out["done"] >= 1
        assert out["revisions"] == 2 and plan["snapshot_id"] in out["snapshot_ids"]
        assert set(out["by_tier"]) <= set(mp.TIERS.values())
        for gid in ids.values():
            _close(db, gid, "dropped")
        db.execute(delete(KbGap).where(KbGap.gap_key.like(f"b50-{tag}-%")))
        db.commit()


def test_ensure_enqueues_once():
    from app.models import Job
    from app.services import jobs

    with SessionLocal() as db:
        db.execute(delete(Job).where(Job.kind == mp.JOB_KIND))
        db.commit()
        first = mp.ensure(db, date(2031, 6, 1))
        assert first is not None and mp.ensure(db, date(2031, 6, 1)) is None     # 已有没做完的不重复排
        job = db.get(Job, first)
        assert json.loads(job.payload) == {"reason": "monthly", "today": "2031-06-01"}
        db.execute(delete(Job).where(Job.kind == mp.JOB_KIND))
        db.commit()
    assert mp.JOB_KIND in jobs.registered()


def test_api_view_readonly_and_admin_priority_with_reason(monkeypatch):
    tag = secrets.token_hex(3)
    day = date(2031, 7, 1)
    monkeypatch.setattr(mp, "today", lambda: day)
    with SessionLocal() as db:
        g = _gaps(db, tag, [("a", 0, None), ("b", 0, None)])
        ids = [g["a"].id, g["b"].id]
        mp.build(db, day, reason="monthly", rec=_rec(tag, [("a", True, 5.0, "方法"), ("b", True, 1.0, "方法")],
                                                          {"a": ["GOV"], "b": ["ZZ9"]}),
                 v33=_v33(), experts=1, week_minutes=100000)
    consultant = logged_in_client(app, create_user(("consultant",)))
    admin = logged_in_client(app, create_user(("knowledge_admin",)))
    try:
        r = consultant.get("/api/kb/health/month-plan")
        assert r.status_code == 200, r.text
        v = r.json()
        assert v["month"] == "2031-07" and v["can_adjust"] is False and v["target"] >= 2
        assert {"target", "done", "progress", "weeks", "items", "next_count", "rules_version", "snapshot_id"} <= set(v)
        assert len(v["weeks"]) == 5 and v["weeks"][-1]["planned"] == v["target"]
        mine = [x["gap_id"] for x in v["items"] if x["gap_id"] in ids]
        assert mine == ids
        dom = {x["gap_id"]: x["domain"] for x in v["items"] if x["gap_id"] in ids}
        assert dom == {ids[0]: "治理与战略", ids[1]: "ZZ9"}     # #2444：域按本体给名称，对不上本体的给原键
        body = {"gap_id": ids[1], "rank": 1, "reason": "下周银行项目要用，先补"}
        assert consultant.post("/api/kb/health/month-plan/priority", json=body).status_code == 403   # 业务角色只读
        assert admin.post("/api/kb/health/month-plan/priority", json={**body, "reason": ""}).status_code == 422
        assert admin.post("/api/kb/health/month-plan/priority", json={**body, "gap_id": 999999999}).status_code == 404
        r = admin.post("/api/kb/health/month-plan/priority", json=body)
        assert r.status_code == 200, r.text
        v = admin.get("/api/kb/health/month-plan").json()
        assert v["can_adjust"] is True and v["items"][0]["gap_id"] == ids[1] and v["items"][0]["pinned"]
        assert v["revision"] == 2
        out = admin.get("/api/kb/health/month-plan/outcome?month=2031-07").json()
        assert out["plan"] and out["revisions"] == 2
        with SessionLocal() as db:
            row = db.scalars(select(AuditLog).where(AuditLog.action == "kb.month_plan.priority")
                             .order_by(AuditLog.id.desc())).first()
            assert "下周银行" not in row.detail and json.loads(row.detail)["reason_len"] == len(body["reason"])
    finally:
        consultant.__exit__(None, None, None)
        admin.__exit__(None, None, None)
        with SessionLocal() as db:
            db.execute(delete(KbGap).where(KbGap.gap_key.like(f"b50-{tag}-%")))
            db.commit()


def test_human_gap_in_plan_gets_assignee_and_one_card(monkeypatch):
    """AC-health-09 / #1730（总成 6.2 / 走查 C10）：计划行“由谁”是人时自动派人出补齐卡；同一缺口只一张卡，重排不改已派的人。"""
    from app.kb import gap_plan
    from app.models import User
    from app.project import my_tasks

    tag = secrets.token_hex(3)
    day = date(2031, 6, 1)
    vet = create_user(("consultant",))
    other = create_user(("consultant",))
    monkeypatch.setattr(gap_plan, "_veterans", lambda db, products, prod=None: [vet[0]])
    with SessionLocal() as db:
        g = _gaps(db, tag, [("ext", 0, None), ("agt", 0, None)])
        g["ext"].route = "extract"
        db.commit()
        ids = {k: v.id for k, v in g.items()}
        rec = _rec(tag, [("ext", True, 5.0, "实践"), ("agt", True, 1.0, "方法")])
        mp.build(db, day, reason="monthly", rec=rec, v33=_v33(), **CAP)
        assert db.get(KbGap, ids["ext"]).assignee == vet[0]
        assert db.get(KbGap, ids["agt"]).assignee == ""                 # agent 类不派人
        u = db.scalar(select(User).where(User.username == vet[0]))
        cards = [t for t in my_tasks.collect(db, u) if t.kind == "kb_gap" and t.ref_id == ids["ext"]]
        assert len(cards) == 1
        # 重复 build、调优先级：不改已派的人、不出第二张卡
        monkeypatch.setattr(gap_plan, "_veterans", lambda db, products, prod=None: [other[0]])
        mp.build(db, day, reason="refresh", rec=rec, v33=_v33(), **CAP)
        monkeypatch.setattr(mp, "today", lambda: day)
        admin = db.scalar(select(User).where(User.username == create_user(("knowledge_admin",))[0]))
        mp.priority(db, admin, ids["agt"], 1, "先补这条")
        db.expire_all()
        assert db.get(KbGap, ids["ext"]).assignee == vet[0]
        assert len([t for t in my_tasks.collect(db, u) if t.kind == "kb_gap" and t.ref_id == ids["ext"]]) == 1
        o = db.scalar(select(User).where(User.username == other[0]))
        assert not [t for t in my_tasks.collect(db, o) if t.kind == "kb_gap" and t.ref_id == ids["ext"]]
        rows = list(db.scalars(select(AuditLog).where(AuditLog.action == "kb.month_plan.assign")))
        mine = [json.loads(r.detail) for r in rows if json.loads(r.detail).get("gap") == ids["ext"]
                and json.loads(r.detail).get("assignee") in (vet[0], other[0])]   # 别的用例删缺口后编号可复用
        assert len(mine) == 1 and mine[0]["assignee"] == vet[0] and mine[0]["source"] == "月计划"
        assert tag not in rows[-1].detail                               # 只记编号与用户名，不记缺口键
        # view：“由谁”列
        v = {x["gap_id"]: x for x in mp.view(db, can_adjust=False, day=day)["items"]}
        assert v[ids["ext"]]["who_kind"] == "human" and v[ids["ext"]]["who"]
        assert v[ids["agt"]]["who_kind"] == "agent" and v[ids["agt"]]["who"] == "平台在补"
        for gid in ids.values():
            _close(db, gid, "dropped")
        db.execute(delete(KbGap).where(KbGap.gap_key.like(f"b50-{tag}-%")))
        db.commit()


def test_human_gap_falls_back_to_expert_then_admin():
    """做过同类项目的人都没有时：兜底派知识专家（按在办最少），再没有派知识管理员。"""

    from collections import Counter

    from app.models import User, UserRole

    exp = create_user(("knowledge_expert",))[0]
    with SessionLocal() as db:
        experts = set(db.scalars(select(User.username).join(UserRole, UserRole.user_id == User.id).where(
            UserRole.role_code == "knowledge_expert", User.is_active.is_(True))))
        load = Counter({u: 9 for u in experts - {exp}})
        assert mp.fallback(db, load) == exp                            # 知识专家按在办最少
        admins = set(db.scalars(select(User.username).join(UserRole, UserRole.user_id == User.id).where(
            UserRole.role_code == "knowledge_admin")))
        got = mp.fallback(db, Counter(), skip=sorted(experts))         # 专家都跳过（转过手）→ 知识管理员兜底
        assert got in admins or (not admins and got == "")


def test_fallback_skips_people_at_max_open():
    """#1740：兜底也遵守在办上限；全满则不派（缺口留空）。"""
    from collections import Counter

    from app.kb import gap_plan
    from app.models import User, UserRole

    with SessionLocal() as db:
        names = set(db.scalars(select(User.username).join(UserRole, UserRole.user_id == User.id).where(
            UserRole.role_code.in_(("knowledge_expert", "knowledge_admin")), User.is_active.is_(True))))
        assert names or create_user(("knowledge_expert",))
        names = set(db.scalars(select(User.username).join(UserRole, UserRole.user_id == User.id).where(
            UserRole.role_code.in_(("knowledge_expert", "knowledge_admin")), User.is_active.is_(True))))
        assert mp.fallback(db, Counter({u: gap_plan.MAX_OPEN for u in names})) == ""
        one = sorted(names)[0]
        full = Counter({u: gap_plan.MAX_OPEN for u in names - {one}})
        assert mp.fallback(db, full) == one


def test_priority_staffs_with_same_products_as_build(monkeypatch):
    """#1740：priority 派人与 build 同口径（产品归属取对账缺口，不退回关键词归属）。"""
    from app.kb import gap_plan, reconcile
    from app.models import User

    tag = secrets.token_hex(3)
    day = date(2031, 7, 1)
    seen: list[set] = []
    monkeypatch.setattr(gap_plan, "_veterans", lambda db, products, prod=None: seen.append(set(products)) or [])
    with SessionLocal() as db:
        g = _gaps(db, tag, [("ext", 0, None)])
        g["ext"].route = "extract"
        db.commit()
        gid = g["ext"].id
        rec = _rec(tag, [("ext", True, 5.0, "实践")])
        rec[0]["products"] = ["ZZ-PROD"]
        monkeypatch.setattr(reconcile, "gap_list", lambda db: (rec, None))
        mp.build(db, day, reason="monthly", rec=rec, v33=_v33(), **CAP)
        monkeypatch.setattr(mp, "today", lambda: day)
        admin = db.scalar(select(User).where(User.username == create_user(("knowledge_admin",))[0]))
        mp.priority(db, admin, gid, 1, "调一下")
        assert seen and all(s == {"ZZ-PROD"} for s in seen)
        _close(db, gid, "dropped")
        db.execute(delete(KbGap).where(KbGap.gap_key.like(f"b50-{tag}-%")))
        db.commit()


def test_progress_for_health_ring(monkeypatch):
    """issue 2617（v10.2 健康总览同心三环的第三环“本月补齐进度”）：没有本月计划为 None；有计划 = 已补 ÷ 目标（不含不做），
    健康总览接口带 month_progress。"""
    tag = secrets.token_hex(3)
    day = date(2031, 6, 1)
    monkeypatch.setattr(mp, "today", lambda: day)
    with SessionLocal() as db:
        assert mp.progress(db) is None
        g = _gaps(db, tag, [("a", 0, None), ("b", 0, None)])
        plan = mp.build(db, day, reason="monthly", rec=_rec(tag, [("a", True, 5.0, "方法"), ("b", True, 1.0, "方法")]),
                        v33=_v33(), experts=1, week_minutes=100000)
        _close(db, g["a"].id, on=date(2031, 6, 2))
        want = mp.view(db, can_adjust=False, day=day)["progress"]
        assert mp.progress(db) == want and want == round(100 / len(plan["items"]))
    lead = logged_in_client(app, create_user(("project_lead",)))
    r = lead.get("/api/kb/health/overview")
    assert r.status_code == 200 and r.json()["month_progress"] == want
    with SessionLocal() as db:
        for gid in (g["a"].id, g["b"].id):
            _close(db, gid, "dropped")
        db.execute(delete(KbGap).where(KbGap.gap_key.like(f"b50-{tag}-%")))
        db.commit()
