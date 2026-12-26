"""#2189（60-v10 kopsk“采集量 · 近 8 周”）：采集回传按周汇总——每周通过文件数、整批拒收文件数与批次数。

只读审计 kb.gap.return 的计数（不碰原文）；拒收审计自 #2189 起带 files，旧记录没有按 0 计、批次照数。
"""
from __future__ import annotations

from datetime import timedelta

import pytest
from app.core import audit
from app.core.db import SessionLocal, utcnow
from app.core.permissions import CONSULTANT, KNOWLEDGE_ADMIN
from app.kb import gap_pool
from app.main import app

from .conftest import create_user, logged_in_client


@pytest.fixture(scope="module")
def people():
    made = {"admin": logged_in_client(app, create_user((KNOWLEDGE_ADMIN,))),
            "consultant": logged_in_client(app, create_user((CONSULTANT,)))}
    yield made
    for c in made.values():
        c.__exit__(None, None, None)


def _seed() -> None:
    with SessionLocal() as db:
        audit.record(db, actor="t", action="kb.gap.return", result="allowed", batch="aa", files=7, closed=1)
        audit.record(db, actor="t", action="kb.gap.return", result="allowed", batch="bb", files=5, closed=0)
        audit.record(db, actor="t", action="kb.gap.return", result="blocked", batch="cc", files=3, problems={"offlist": 1})
        audit.record(db, actor="t", action="kb.gap.return", result="blocked", batch="dd", problems={"sha256": 2})


def test_weekly_returns_buckets_by_iso_week() -> None:
    _seed()
    now = utcnow()
    with SessionLocal() as db:
        w = gap_pool.weekly_returns(db, weeks=8, today=now.date())
        assert len(w) == 8
        last = w[-1]
        assert last["week"] == f"W{now.date().isocalendar().week:02d}"
        assert last["passed"] >= 12 and last["rejected"] >= 3 and last["rejected_batches"] >= 2
        # 两周后看：本周的数落到倒数第三格
        later = gap_pool.weekly_returns(db, weeks=8, today=now.date() + timedelta(days=14))
        assert later[-3]["passed"] == last["passed"] and later[-1]["passed"] == 0


def test_weekly_returns_api_staff_only(people) -> None:
    assert people["consultant"].get("/api/kb/sources/returns/weekly").status_code == 403
    r = people["admin"].get("/api/kb/sources/returns/weekly")
    assert r.status_code == 200
    body = r.json()
    assert len(body) == 8 and {"week", "start", "passed", "rejected", "rejected_batches"} <= set(body[0])


def test_blocked_audit_now_carries_files() -> None:
    """拒收审计带文件数（不含原文），走势里拒收量才有数。"""
    import inspect
    assert "files=report.count" in inspect.getsource(gap_pool._import_checked).split("if not report.ok", 1)[1].split("return report, 0", 1)[0]

