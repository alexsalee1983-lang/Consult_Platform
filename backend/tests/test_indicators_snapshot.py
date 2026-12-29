"""#2396（总成 2.7 / 6.0 第 7 条）：指标看板读快照 + 写入时更新的表版本号，命中时不扫明细表；有写入即按原口径重算。"""
from __future__ import annotations

import secrets

import pytest

from app.core.db import SessionLocal
from app.main import app
from app.models import AgentRun, Job, Project
from app.services import indicators_snapshot

from .conftest import create_user, logged_in_client

# 现算时会读的明细表；快照命中时一条都不该出现
DETAIL = ("sign_offs", "judgment_events", "section_versions", "deliverable_sections", "kb_versions", "kb_reviews",
          "agent_runs", "confirmations", "evidence")


@pytest.fixture()
def snap(monkeypatch):
    monkeypatch.setattr(indicators_snapshot, "SNAPSHOT_TTL", 600.0)
    indicators_snapshot.clear()
    yield
    indicators_snapshot.clear()


@pytest.fixture()
def lead():
    return create_user(("consultant", "project_lead"), {})


def _runs(body: dict) -> dict:
    return next(m for m in body["metrics"] if m["key"] == "agent_runs")["detail"]


def _strip(body: dict) -> dict:
    return {k: v for k, v in body.items() if k != "speed"} | {"speed": {k: body["speed"][k] for k in ("adoption", "rework")}}


def test_hit_reads_no_detail_tables(snap, lead, count_sql) -> None:
    with logged_in_client(app, lead) as c:
        first = c.get("/api/indicators?days=30")
        assert first.status_code == 200
        with count_sql() as stmts:
            again = c.get("/api/indicators?days=30")
        assert again.status_code == 200
        assert _strip(again.json()) == _strip(first.json())
        assert {"threshold_ms", "total", "slow"} <= set(again.json()["speed"])   # 速度块进程内计数照旧现取
    low = [s.lower() for s in stmts]
    scanned = [t for t in DETAIL if any(f" {t}" in s or f'"{t}"' in s for s in low)]
    assert not scanned, scanned
    assert len(stmts) <= 12, len(stmts)   # 登录会话、权限各几条 + 表版本号 1 条 + jobs/llm_usage 最大编号 1 条


def test_write_invalidates(snap, lead) -> None:
    with logged_in_client(app, lead) as c:
        before = _runs(c.get("/api/indicators?days=30").json())
        with SessionLocal() as db:   # 业务会话提交 → 表版本号加 1 → 快照过期
            p = Project(code=f"SNP-{secrets.token_hex(3).upper()}", service="SOC 运营体系设计", industry="银行",
                        tier="standard")
            db.add(p)
            db.flush()
            db.add(AgentRun(project_id=p.id, status="failed", created_by="t"))
            db.commit()
        after = _runs(c.get("/api/indicators?days=30").json())
        assert after["runs"] == before["runs"] + 1 and after["runs_failed"] == before["runs_failed"] + 1


def test_new_job_invalidates(snap, lead) -> None:
    """jobs 不进表版本号（写得太频繁），新增任务靠最大编号识别。"""
    with logged_in_client(app, lead) as c:
        before = _runs(c.get("/api/indicators?days=30").json())
        with SessionLocal() as db:
            db.add(Job(kind="kb.parse", status="failed", last_error="ValueError: x"))
            db.commit()
        after = _runs(c.get("/api/indicators?days=30").json())
        assert after["jobs"] == before["jobs"] + 1 and after["jobs_failed"] == before["jobs_failed"] + 1


def test_new_day_or_ttl_recomputes(snap, lead, monkeypatch) -> None:
    calls: list[int] = []
    from app.api import indicators as api

    real = api._board
    monkeypatch.setattr(api, "_board", lambda db, days: calls.append(days) or real(db, days))
    with logged_in_client(app, lead) as c:
        c.get("/api/indicators?days=30")
        c.get("/api/indicators?days=30")
        assert calls == [30]
        c.get("/api/indicators?days=7")                     # 每个时间窗各一份
        assert calls == [30, 7]
        from app.project import task_store
        monkeypatch.setattr(task_store, "stamp", lambda: "2099-01-01/x")   # 跨天或改设置
        c.get("/api/indicators?days=30")
        assert calls == [30, 7, 30]
        monkeypatch.setattr(indicators_snapshot, "SNAPSHOT_TTL", 0.0)       # 关掉即每次现算
        c.get("/api/indicators?days=30")
        assert calls == [30, 7, 30, 30]
