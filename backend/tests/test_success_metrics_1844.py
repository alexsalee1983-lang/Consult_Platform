"""六期 F.11 续（#1844）：v3.5 成功指标块与“速度”块（每页主动作用时、返工、Agent 建议采纳率、慢交互）。

只按项目、产品聚合，不出个人排名、不出项目代号；不记内容（红线 4）；JUDGMENT_CAPTURE 关时对应格“未开启采集”。
虚拟客户数据。
"""
import json
import secrets
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.core import audit, metrics
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, JudgmentEvent, Meeting, MeetingItem, Project, ResearchPoint
from app.services import success_metrics

from .conftest import create_user, logged_in_client
from .test_onsite_research_1585 import _base, _note, _session, proj  # noqa: F401

NOW = datetime.now(timezone.utc)


def _win() -> tuple[datetime, datetime]:
    """调用时取窗口：审计行按真实时间落，模块导入时定的 NOW 在 CI 分片里可能已过去十几分钟。"""
    now = datetime.now(timezone.utc)
    return now - timedelta(days=1), now + timedelta(minutes=1)


@pytest.fixture()
def capture(monkeypatch):
    monkeypatch.setattr(get_settings(), "judgment_capture", True)


def _seed() -> tuple[str, str]:
    """一个产品下两个项目：收尾用时、要点确认、挂点、要点判断、事实清单溯源各造几条。"""
    service = f"成功指标测试产品-{secrets.token_hex(3)}"
    codes = []
    with SessionLocal() as db:
        for wrap_ms in ((40_000, 50_000), (90_000,)):
            p = Project(code=f"SM-{secrets.token_hex(3).upper()}", service=service, industry="银行", tier="standard")
            db.add(p)
            db.flush()
            codes.append(p.code)
            for ms in wrap_ms:
                audit.record(db, actor="lead", action="research.wrap", result="ok", project_code=p.code,
                             session=1, receivables=0, asks=0, notes=0, elapsed_ms=ms)
            m = Meeting(project_id=p.id, kind="interview", created_by="lead", status="points_pending",
                        wrapped_at=NOW - timedelta(hours=1))
            db.add(m)
            db.flush()
            for by in ("agent", "agent", "agent", "user"):   # 3 条仍是 Agent 挂点（采纳）
                db.add(MeetingItem(meeting_id=m.id, category="", key="", label="", kind="note", checkpoint="CP-1",
                                   checkpoint_by=by))
            db.add(JudgmentEvent(project_id=p.id, kind="anchor", category="agent", created_at=NOW,
                                 attrs={"was_agent": True, "same": False}))   # 1 条 Agent 挂点被改
            for cat in ("confirm", "confirm", "confirm", "edit", "delete"):
                db.add(JudgmentEvent(project_id=p.id, kind="point", category=cat, created_at=NOW, attrs={}))
            db.add(JudgmentEvent(project_id=p.id, kind="card", category="pick", created_at=NOW,
                                 attrs={"chose": True, "followed": True}))
            db.add(JudgmentEvent(project_id=p.id, kind="edit", category="light", created_at=NOW, attrs={}))
            t0 = NOW - timedelta(hours=2)
            while (t0 + timedelta(hours=8)).hour >= 23:      # 北京时间不跨零点，三条同一天
                t0 -= timedelta(hours=1)
            for i, (src, lead) in enumerate((([1], []), ([], ["值班台账.xlsx"]), ([], []))):
                db.add(ResearchPoint(project_id=p.id, code=f"I-01-0{i}", statement="虚拟要点", status="confirmed",
                                     source_items=src, lead_names=lead, sessions=[m.id], conflict_with=[],
                                     confirmed_by="lead", confirmed_at=t0 + timedelta(minutes=6 * i)))
        db.commit()
    return service, codes[0]


def _row(rep: dict, key: str) -> dict:
    return next(x for x in rep["metrics"] if x["key"] == key)


def _prod(m: dict, service: str):
    return next(x["value"] for x in m["by_product"] if x["product"] == service)


def test_success_metrics_by_product(capture):
    service, code = _seed()
    with SessionLocal() as db:
        rep = success_metrics.summary(db, *_win())
    assert rep["capture"] is True
    assert {x["key"] for x in rep["metrics"]} == {"wrap_seconds", "daily_confirm_minutes", "anchor_adoption",
                                                  "point_kept", "fact_traceable"}
    wrap = _row(rep, "wrap_seconds")
    assert wrap["target"] == 60 and wrap["unit"] == "秒" and _prod(wrap, service) == 50.0   # 40、50、90 秒中位
    assert _prod(_row(rep, "daily_confirm_minutes"), service) == 12.0        # 首条到末条 12 分钟
    assert _prod(_row(rep, "anchor_adoption"), service) == 0.75              # 每项目 3 留 / 1 改
    assert _prod(_row(rep, "point_kept"), service) == 0.6                    # 认 3 / 认改删 5
    assert _prod(_row(rep, "fact_traceable"), service) == round(4 / 6, 3)    # 每项目 3 条里 2 条能追到
    blob = json.dumps(rep, ensure_ascii=False)
    assert code not in blob and "lead" not in blob                            # 不出项目代号、不出人


def test_capture_off_shows_not_enabled():
    service, _ = _seed()
    assert get_settings().judgment_capture is False
    with SessionLocal() as db:
        rep = success_metrics.summary(db, *_win())
        speed = success_metrics.speed(db, *_win())
    assert rep["capture"] is False
    for key in ("anchor_adoption", "point_kept"):
        m = _row(rep, key)
        assert m["value"] is None and m["note"] == "未开启采集" and m["by_product"] == []
    assert _prod(_row(rep, "wrap_seconds"), service) == 50.0                  # 不依赖开关的照常算
    assert speed["adoption"] == {"capture": False, "note": "未开启采集", "rows": []}


def test_speed_adoption_and_rework(capture):
    _seed()
    with SessionLocal() as db:
        sp = success_metrics.speed(db, *_win())
    rows = {r["kind"]: r for r in sp["adoption"]["rows"]}
    assert set(rows) == {"anchor", "point", "card", "edit"}
    assert {"label", "adopted", "edited", "rejected", "rate"} <= set(rows["point"])
    assert rows["point"]["adopted"] >= 6 and rows["point"]["edited"] >= 2 and rows["point"]["rejected"] >= 2
    assert rows["card"]["adopted"] >= 2 and rows["edit"]["edited"] >= 2
    assert {r["key"] for r in sp["rework"]["rows"]} == {"sections", "returns"}
    assert sp["rework"]["days"] == 7


def test_client_perf_main_action_timing():
    c = logged_in_client(app, create_user(("consultant",)))
    route = "/project/:code/onsite"

    def page() -> dict:
        rows = [p for p in metrics.speed_summary(top=1000)["pages"] if p["route"] == route]
        return rows[0] if rows else {"total": 0, "slow": 0, "main": 0, "main_ms": 0}

    b = page()
    try:
        for ms in (20_000, 40_000):
            r = c.post("/api/client-perf", json={"route": route, "action": "main", "ms": ms})
            assert r.status_code == 204, r.text
        r = c.post("/api/client-perf/batch", json={"rows": [{"route": route, "action": "click", "ms": 120}]})
        assert r.status_code == 204, r.text
        assert c.post("/api/client-perf/batch", json={"rows": [{"route": route, "action": "click", "ms": 1,
                                                                 "text": "页面内容"}]}).status_code == 422
    finally:
        c.__exit__(None, None, None)
    a = page()
    assert a["main"] - b["main"] == 2 and a["main_ms"] - b["main_ms"] == 60_000
    assert a["main_avg_ms"] == round(a["main_ms"] / a["main"])
    assert a["total"] - b["total"] == 1 and a["slow"] - b["slow"] == 1      # 主动作用时不算交互次数


def test_wrap_records_elapsed_ms_only(proj):  # noqa: F811
    code, lead, *_ = proj
    s = _session(lead, code)
    _note(lead, code, s["id"], "fact", text="虚拟速记内容", checkpoint="CP-1")
    r = lead.post(f"{_base(code)}/sessions/{s['id']}/wrap", json={"elapsed_ms": 31_000})
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        row = db.scalars(select(AuditLog).where(AuditLog.project_code == code, AuditLog.action == "research.wrap")
                         .order_by(AuditLog.id.desc())).first()
    assert json.loads(row.detail)["elapsed_ms"] == 31_000 and "虚拟速记内容" not in row.detail


def test_confirm_all_counts_as_point_kept(proj, capture):  # noqa: F811
    code, _lead, _scribe, pm, *_ = proj
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add(ResearchPoint(project_id=p.id, code="I-77-01", statement="虚拟待确认要点", status="draft",
                             source_items=[1], lead_names=[], sessions=[], conflict_with=[]))
        db.commit()
        pid = p.id
    r = pm.post(f"{_base(code)}/points/confirm-all", json={})
    assert r.status_code == 200 and r.json()["confirmed"] == 1, r.text
    with SessionLocal() as db:
        evs = list(db.scalars(select(JudgmentEvent).where(JudgmentEvent.project_id == pid,
                                                          JudgmentEvent.kind == "point")))
    assert [e.category for e in evs] == ["confirm"]


def test_indicators_api_has_success_and_speed():
    lead = create_user(("consultant", "project_lead"), {})
    with logged_in_client(app, lead) as c:
        body = c.get("/api/indicators?days=30").json()
    assert {"capture", "metrics", "projects"} <= set(body["success"])
    assert {"threshold_ms", "pages", "adoption", "rework"} <= set(body["speed"])
