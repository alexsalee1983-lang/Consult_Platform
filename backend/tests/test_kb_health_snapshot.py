"""六期 B56：知识健康每日快照——每天存每格三维值、颜色、最差维、红色级别、规则版本与近期可写率（只存数值和编号）；
按日期或快照编号查热力图，30 天趋势读快照。只用合成数据。"""
from datetime import date, timedelta

import pytest
from sqlalchemy import delete

from app.core.db import SessionLocal
from app.kb import health_snapshot as hs
from app.main import app
from app.models.kb import KbHealthSnapshot

from .conftest import create_user, logged_in_client

DAY = date(2031, 3, 10)        # 远离“今天”，免得与 worker、其他用例的快照撞日期


def _data(score: int = 70, rate: int | None = 50) -> dict:
    cell = {"status": "orange", "score": score, "worst": "enough", "dims": {"enough": score, "fresh": 90, "reliable": 80},
            "dim_colors": {"enough": "orange", "fresh": "orange", "reliable": "green"}, "red_level": "",
            "blocked_reasons": [], "controls": 3, "required_missing_count": 2,
            "required_missing": ["X.A.01.B", "X.A.02.A"], "void_basis": []}
    red = {**cell, "status": "red", "score": 10, "red_level": "blocked", "blocked_reasons": ["void_basis"]}
    return {"rules_version": "r1", "ontology_version": "t1", "recent_days": 90,
            "domains": [{"key": "GOV", "name": "治理"}, {"key": "MON", "name": "监测"}, {"key": "IRR", "name": "响应"}],
            "writable": [{"product": "SOC", "basis": "all", "recent_projects": 0, "chapters": 4, "writable": 2,
                          "rate": rate}],
            "cells": {"SOC": {"GOV": cell, "MON": red, "IRR": {"status": "na"}}}, "errors": []}


@pytest.fixture(autouse=True)
def _clean():
    yield
    with SessionLocal() as db:
        db.execute(delete(KbHealthSnapshot).where(KbHealthSnapshot.snap_date >= date(2031, 1, 1)))
        db.commit()


def test_take_stores_numbers_only_and_is_idempotent_per_day():
    with SessionLocal() as db:
        snap, made = hs.take(db, day=DAY, data=_data())
        again, made2 = hs.take(db, day=DAY, data=_data(score=99))
        assert made and not made2 and again.id == snap.id
        row = db.get(KbHealthSnapshot, snap.id)
        assert row.snap_date == DAY and row.rules_version == "r1" and row.ontology_version == "t1"
        gov = row.cells["SOC"]["GOV"]
        assert gov == {"status": "orange", "score": 70, "worst": "enough",
                       "dims": {"enough": 70, "fresh": 90, "reliable": 80}, "red_level": "",
                       "required_missing_count": 2}           # 首日的值不被同日重跑覆盖；不存检查点清单
        assert row.cells["SOC"]["MON"]["red_level"] == "blocked"
        assert row.cells["SOC"]["IRR"] == {"status": "na"}
        assert row.writable == [{"product": "SOC", "basis": "all", "recent_projects": 0, "chapters": 4,
                                 "writable": 2, "rate": 50}]
        assert hs.latest_id(db) is not None


def test_take_live_overview_today():
    with SessionLocal() as db:
        snap, _ = hs.take(db, day=date(2031, 1, 2))           # 不给 data 就现算 health_dims.overview
        assert snap.rules_version == "r1" and {"SOC", "IRE"} <= set(snap.cells)
        old = set(snap.cells) - {hs.V33}                         # 六期 B70：新口径存在保留键 __v33__
        assert {w["product"] for w in snap.writable} == old
        assert {"SOC", "IRE"} <= set(snap.cells[hs.V33]["products"])


def test_trend_reads_snapshots_in_window():
    with SessionLocal() as db:
        for i, (score, rate) in enumerate(((40, 20), (60, 50), (80, None))):
            hs.take(db, day=DAY - timedelta(days=2 - i), data=_data(score=score, rate=rate))
        hs.take(db, day=DAY - timedelta(days=40), data=_data(score=1))      # 窗口外
        t = hs.trend(db, days=30, end=DAY)
        assert [p["date"] for p in t["points"]] == [str(DAY - timedelta(days=2)), str(DAY - timedelta(days=1)), str(DAY)]
        p = t["points"][0]
        assert p["writable"] == {"SOC": 20} and p["rules_version"] == "r1"
        assert p["colors"] == {"SOC": {"green": 0, "orange": 1, "red": 1, "blocked": 1}}
        cell = hs.trend(db, days=30, end=DAY, product="SOC", domain="GOV")["points"]
        assert [c["cell"]["score"] for c in cell] == [40, 60, 80]
        assert cell[-1]["writable"] == {"SOC": None}


def test_health_dims_by_date_and_snapshot_api():
    with SessionLocal() as db:
        sid = hs.take(db, day=DAY, data=_data())[0].id
    c = logged_in_client(app, create_user(("consultant",)))
    try:
        by_day = c.get(f"/api/kb/health-dims?date={DAY}")
        by_id = c.get(f"/api/kb/health-dims?snapshot={sid}")
        missing = c.get("/api/kb/health-dims?date=2031-02-30")
        none = c.get("/api/kb/health-dims?date=2031-02-27")
        live = c.get("/api/kb/health-dims")
        trend = c.get(f"/api/kb/health-dims/trend?days=30&end={DAY}&product=SOC&domain=GOV")
        bad = c.get("/api/kb/health-dims/trend?days=0")
    finally:
        c.close()
    assert by_day.status_code == 200, by_day.text
    body = by_day.json()
    assert body["snapshot_id"] == sid and body["snapshot_date"] == str(DAY) and body["rules_version"] == "r1"
    assert body["cells"]["SOC"]["GOV"]["score"] == 70 and body["domains"][0] == {"key": "GOV", "name": "治理"}
    assert by_id.json() == body
    assert missing.status_code == 422 and none.status_code == 404
    assert live.status_code == 200 and live.json()["snapshot_id"] == sid      # 现算结果带最近一份快照编号，供立项预检引用
    assert trend.status_code == 200 and [p["cell"]["score"] for p in trend.json()["points"]] == [70]
    assert bad.status_code == 422


def test_worker_daily_takes_snapshot(monkeypatch):
    from app import worker

    called = []
    monkeypatch.setattr(hs, "take", lambda db, **kw: called.append(kw) or (None, True))
    worker._health_snapshot()
    assert called == [{}]
