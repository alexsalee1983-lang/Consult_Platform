"""六期 #2246：直接采集（白名单内）不占每周 cap，cap 只限需要人确认的来源确认车道；run_week 不再从 confirm 名额里扣
已转正式的缺口；下发包另有独立的每轮网址上限（与 confirm 名额无关）。只用虚拟网址与示范来源。"""
from datetime import date

import pytest
from sqlalchemy import delete, select

from app.core.db import SessionLocal
from app.kb import acquisition as acq
from app.kb import gap_pool
from app.kb.acquisition import Signal
from app.models import KbDispatchPack, KbGap, KbSource

TODAY = date(2026, 12, 27)
HOST = "https://dn.example.gov.cn"
WL = (f"{HOST}/",)


def test_plan_week_direct_not_counted_in_cap() -> None:
    gaps = acq.merge_signals(
        [Signal(f"GB/T 9000{i}", "external", f"e{i}", impact=9, authority=1) for i in range(3)]
        + [Signal(f"{HOST}/law-{i}", "external", f"w{i}", impact=0) for i in range(2)])
    plan = acq.plan_week(gaps, TODAY, thresholds={}, whitelist=WL, cap=2)
    assert sorted(g.key for g in plan.direct) == [f"{HOST}/law-0", f"{HOST}/law-1"]
    assert len(plan.confirm) == 2 and len(plan.deferred) == 1
    assert all(not g.key.startswith(HOST) for g in plan.confirm + plan.deferred)


@pytest.fixture()
def db_clean():
    def wipe() -> None:
        with SessionLocal() as db:
            db.execute(delete(KbGap))
            db.execute(delete(KbDispatchPack))
            db.execute(delete(KbSource).where(KbSource.url.like(f"{HOST}%")))
            db.commit()
    wipe()
    with SessionLocal() as db:
        db.add(KbSource(code="SR-D2246", name="示范部公开法规库（虚拟）", url=f"{HOST}/", host="dn.example.gov.cn",
                        license="公开发布", authority_kind="法律", authority_level=1, status="active", created_by="t"))
        db.commit()
    yield
    wipe()


def test_run_week_promoted_not_deducted_from_confirm(db_clean) -> None:
    with SessionLocal() as db:
        gap_pool.record(db, [Signal(f"{HOST}/ok-{i}", "usage", f"p{i}") for i in range(3)]
                        + [Signal(f"GB/T 8000{i}", "external", f"c{i}", impact=5) for i in range(3)])
        for r in db.scalars(select(KbGap).where(KbGap.gap_key.like(f"{HOST}/ok-%"))):
            r.plan = gap_pool.CONFIRMED                   # 来源确认过、来源已转正式 → promoted
        db.commit()
        out = gap_pool.run_week(db, TODAY, cap=2)
        assert out["direct"] == 3 and out["confirm"] == 2 and out["deferred"] == 1


def test_dispatch_has_own_per_round_limit(db_clean) -> None:
    assert gap_pool.DISPATCH_MAX >= 500                   # 默认足够大，不限每天产出
    with SessionLocal() as db:
        db.add_all([KbGap(gap_key=f"{HOST}/d-{i}.html", plan="direct", status="open", score=i) for i in range(5)])
        db.commit()
        pkg, code = gap_pool.dispatch_with_pack(db, limit=2, actor="t")
        assert [t["url"] for t in pkg["tasks"]] == [f"{HOST}/d-4.html", f"{HOST}/d-3.html"]
        pack = db.scalar(select(KbDispatchPack).where(KbDispatchPack.code == code))
        assert len(pack.gap_ids) == 2
        assert len(gap_pool.dispatch_with_pack(db, actor="t")[0]["tasks"]) == 5


def test_dispatch_limit_follows_review_outflow(monkeypatch) -> None:
    """负责人 12-27：分批放量，每轮在途网址上限跟近 24 小时初审流出挂钩，夹在 DISPATCH_FLOOR～DISPATCH_MAX 之间。"""
    from app.kb import flow_beat
    with SessionLocal() as db:
        for n, want in ((0, gap_pool.DISPATCH_FLOOR), (300, 300), (99999, gap_pool.DISPATCH_MAX)):
            monkeypatch.setattr(flow_beat, "_reviewed", lambda *a, n=n, **k: n)
            assert gap_pool.dispatch_limit(db) == want


def test_api_and_package_use_dispatch_limit(db_clean, monkeypatch) -> None:
    """#2296：API 导出与 dispatch_package 也走 dispatch_limit()，不再是固定 DISPATCH_MAX。"""
    from app.core.permissions import KNOWLEDGE_ADMIN
    from app.main import app

    from .conftest import create_user, logged_in_client
    seen: list[int] = []
    real = gap_pool.dispatch_with_pack

    def spy(db, rule=None, *, limit=gap_pool.DISPATCH_MAX, actor="cli"):
        seen.append(limit)
        return real(db, rule, limit=limit, actor=actor)
    monkeypatch.setattr(gap_pool, "dispatch_with_pack", spy)
    monkeypatch.setattr(gap_pool, "dispatch_limit", lambda db: 7)
    with SessionLocal() as db:
        gap_pool.dispatch_package(db, actor="t")
    admin = logged_in_client(app, create_user((KNOWLEDGE_ADMIN,)))
    try:
        assert admin.get("/api/kb/sources/dispatch").status_code == 200
    finally:
        admin.__exit__(None, None, None)
    assert seen == [7, 7]
