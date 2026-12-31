"""六期 A175：季度评审一页（可写率走势对照签字前修改率、写稿用时、返工次数；只看相关，不做归因）。"""
from __future__ import annotations

import secrets
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import delete

from app.core import clock
from app.core import audit
from app.core.db import SessionLocal
from app.kb.health_snapshot import V33
from app.kb.sign_calibration import ACTION as SIGN
from app.main import app
from app.models import Deliverable, Project, SignOff
from app.models.kb import KbHealthSnapshot
from app.project import my_tasks as mt
from app.services import quarter_review as qr

from .conftest import create_user, logged_in_client

FAR = date(2031, 2, 10)            # 评审 2030 年第 4 季度，避开其他用例的数据
Q = date(2030, 10, 1)


def test_quarter_dates() -> None:
    assert qr.reviewed(date(2026, 12, 7)) == date(2026, 7, 1)
    assert qr.reviewed(date(2027, 1, 3)) == date(2026, 10, 1)
    assert qr.label(date(2026, 10, 1)) == "2026 年第 4 季度"
    assert qr.due(date(2027, 1, 3)) == date(2027, 1, 31)
    assert qr._next(date(2026, 10, 1)) == date(2027, 1, 1) and qr._next(date(2026, 4, 1)) == date(2026, 7, 1)


def test_summary_four_metrics_three_quarters() -> None:
    with SessionLocal() as db:
        db.execute(delete(KbHealthSnapshot).where(KbHealthSnapshot.snap_date.in_(
            (date(2030, 11, 1), date(2030, 12, 20)))))
        db.add_all([KbHealthSnapshot(snap_date=date(2030, 11, 1), rules_version="t",
                                     cells={V33: {"rules_version": "t", "products": {"SOC": {"rate": 10}}}}),
                    KbHealthSnapshot(snap_date=date(2030, 12, 20), rules_version="t",
                                     cells={V33: {"rules_version": "t",
                                                  "products": {"SOC": {"rate": 60}, "IRE": {"rate": 50}}}})])
        p = Project(code=f"QTR-{secrets.token_hex(3).upper()}", service="SOC 运营体系设计", industry="银行",
                    tier="standard")
        db.add(p)
        db.flush()
        d = Deliverable(code="D2", title="示范", status="signed", revision=1)
        p.deliverables.append(d)
        db.flush()
        at = datetime(2030, 11, 5, tzinfo=timezone.utc)
        db.add_all([SignOff(project_id=p.id, deliverable_id=d.id, action=a, revision=1, versions={}, actor="t",
                            created_at=at + timedelta(hours=i)) for i, a in enumerate(("submit", "return", "submit",
                                                                                        "return", "submit", "sign"))])
        db.commit()
        rep = qr.summary(db, FAR)
        assert rep["quarter"] == "2030-10-01" and rep["label"] == "2030 年第 4 季度" and not rep["archived"]
        assert [m["key"] for m in rep["metrics"]] == ["writable", "sign_edit", "draft_hours", "rework"]
        assert [x["label"] for x in rep["quarters"]] == ["2030 年第 2 季度", "2030 年第 3 季度", "2030 年第 4 季度"]
        cur = rep["quarters"][-1]
        assert cur["writable"] == 55.0          # 取季度内最后一份快照的产品平均
        assert cur["rework"] == 2 and cur["sign_edit"] is None and cur["draft_hours"] is None
        assert rep["quarters"][0]["writable"] is None and rep["quarters"][0]["rework"] == 0
        assert p.code not in str(rep)           # 只出数字，不出项目代号


# AC-kact-09
def test_sign_edit_last_signing_only(monkeypatch: pytest.MonkeyPatch) -> None:
    # 审计时钟固定到独立时段，避开同库其他用例刚写的签字校准记录（审计表只追加，不能事后改 at）
    at = datetime(2029, 3, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(audit, "utcnow", lambda: at)
    with SessionLocal() as db:
        audit.record(db, actor="t", action=SIGN, result="recorded", project_code="QTR-X", ref=91001,
                     deliverable="D2", chapters={"k1": ["writable", 0.9]})
        audit.record(db, actor="t", action=SIGN, result="recorded", project_code="QTR-X", ref=91001,
                     deliverable="D2", chapters={"k1": ["writable", 0.1], "k2": ["weak", 0.3]})
        assert qr.sign_edit(db, at - timedelta(minutes=1), at + timedelta(minutes=1)) == 20.0


def test_api_archive_and_task_card() -> None:
    lead = create_user(("consultant", "project_lead"), {})
    mgr = create_user(("consultant",), {})
    with logged_in_client(app, mgr) as c:
        assert c.get("/api/indicators/quarter").status_code == 403
        assert c.post("/api/indicators/quarter/archive").status_code == 403
    with SessionLocal() as db:
        q = qr.reviewed(clock.today())
        was = qr.archived(db, q)
    with logged_in_client(app, lead) as c:
        r = c.get("/api/indicators/quarter")
        assert r.status_code == 200 and len(r.json()["quarters"]) == 3
        if not was:
            kinds = [t["kind"] for t in c.get("/api/my-tasks").json()["tasks"]]
            assert "quarter_review" in kinds
        assert c.post("/api/indicators/quarter/archive").json() == {"quarter": str(q), "archived": True}
        assert c.get("/api/indicators/quarter").json()["archived"] is True
        assert "quarter_review" not in [t["kind"] for t in c.get("/api/my-tasks").json()["tasks"]]
    with SessionLocal() as db:
        assert qr.tasks(db) == [] and qr.tasks(db, FAR + timedelta(days=400))[0]["kind"] == "quarter_review"
        assert mt.ACTION["quarter_review"] == "去看"


def test_default_today_is_beijing_at_quarter_boundary(monkeypatch: pytest.MonkeyPatch) -> None:
    """#2456 CI：UTC 12-31 23:43 已是北京 01-01，默认“今天”按北京时间，评审季度与 clock.today() 一致。"""
    at = datetime(2026, 12, 31, 23, 43, tzinfo=timezone.utc)
    monkeypatch.setattr(qr, "clock_today", lambda: clock.today(at))
    with SessionLocal() as db:
        assert qr.summary(db)["quarter"] == str(date(2026, 10, 1))
        assert qr.tasks(db) == [] or "2026 年第 4 季度" in qr.tasks(db)[0]["title"]
