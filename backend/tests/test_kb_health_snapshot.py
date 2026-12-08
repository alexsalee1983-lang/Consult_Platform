"""六期 B56：知识健康每日快照——一天一份、只存数值和编号；v3.3 第 4 波起只存 B70 对账口径（旧三维健康度已下线）。只用合成数据。"""
from datetime import date

import pytest
from sqlalchemy import delete

from app.core.db import SessionLocal
from app.kb import health_snapshot as hs
from app.main import app
from app.models.kb import KbHealthSnapshot

from .conftest import create_user, logged_in_client

DAY = date(2031, 3, 10)        # 远离“今天”，免得与 worker、其他用例的快照撞日期


def _v33(rate: int | None = 50) -> dict:
    return {"rules_version": "v33-1", "recent_days": 90, "basis_rate": 80, "fabricated": 0,
            "products": {"SOC": {"basis": "recent", "rate": rate, "defined_rate": 70, "basis_rate": 80}},
            "heat": {"SOC": {"GOV": {"status": "weak", "ok": 1, "weak": 1, "missing": 0}}}, "slots": {}}


@pytest.fixture(autouse=True)
def _clean():
    yield
    with SessionLocal() as db:
        db.execute(delete(KbHealthSnapshot).where(KbHealthSnapshot.snap_date >= date(2031, 1, 1)))
        db.commit()


def test_take_stores_numbers_only_and_is_idempotent_per_day():
    with SessionLocal() as db:
        snap, made = hs.take(db, day=DAY, v33=_v33())
        again, made2 = hs.take(db, day=DAY, v33=_v33(rate=99))
        assert made and not made2 and again.id == snap.id
        row = db.get(KbHealthSnapshot, snap.id)
        assert row.snap_date == DAY and row.rules_version == "v33-1" and row.recent_days == 90
        assert set(row.cells) == {hs.V33}                                     # 只存新口径，不再存三维格子
        assert row.writable == [{"product": "SOC", "basis": "recent", "rate": 50}]   # 首日的值不被同日重跑覆盖
        assert hs.latest_id(db) is not None


def test_take_live_reconcile():
    with SessionLocal() as db:
        snap, _ = hs.take(db, day=date(2031, 1, 2))           # 不给 v33 就现算 reconcile.snapshot_data
        assert set(snap.cells) == {hs.V33}
        assert {"SOC", "IRE"} <= set(snap.cells[hs.V33]["products"])
        assert {w["product"] for w in snap.writable} == set(snap.cells[hs.V33]["products"])
        assert snap.rules_version == snap.cells[hs.V33]["rules_version"]


def test_old_endpoints_retired():
    c = logged_in_client(app, create_user(("knowledge_admin",)))
    try:
        codes = [c.get(u).status_code for u in ("/api/kb/readiness", "/api/kb/health-dims", "/api/kb/health-dims/trend")]
    finally:
        c.close()
    assert codes == [404, 404, 404]


def test_worker_daily_takes_snapshot(monkeypatch):
    from app import worker

    called = []
    monkeypatch.setattr(hs, "take", lambda db, **kw: called.append(kw) or (None, True))
    worker._health_snapshot()
    assert called == [{}]


def test_b76_trend_marks_ontology_version_change():
    """B76：本体升版处趋势线标口径变更；早先没记本体版本的快照（空）不算变更。"""
    from datetime import timedelta

    from app.kb import reconcile as rc

    with SessionLocal() as db:
        hs.take(db, day=DAY, v33=_v33(), ontology="")
        hs.take(db, day=DAY + timedelta(days=1), v33=_v33(), ontology="v1")
        hs.take(db, day=DAY + timedelta(days=2), v33=_v33(), ontology="v2")
        hs.take(db, day=DAY + timedelta(days=3), v33=_v33(), ontology="v2")
        t = hs.trend_v33(db, days=10, end=DAY + timedelta(days=3))
    assert [p["ontology_version"] for p in t["points"]] == ["", "v1", "v2", "v2"]
    assert [p["ontology_changed"] for p in t["points"]] == [False, False, True, False]
    assert [p["rules_changed"] for p in t["points"]] == [False] * 4
    page = rc._page_trend(t)
    assert [p["note"] for p in page["points"]] == ["", "", "本体升版", ""]
    assert page["points"][2]["ontology_version"] == "v2"


def test_b76_take_records_current_ontology_version(monkeypatch):
    from app.kb import expert_signoff as es

    monkeypatch.setattr(es, "ontology_version", lambda db, base=None: "v7")
    with SessionLocal() as db:
        snap, _ = hs.take(db, day=DAY, v33=_v33())
        assert snap.ontology_version == "v7"
