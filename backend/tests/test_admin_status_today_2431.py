"""#2431（60-v10 padmin 运行状况）：计数行补“今日请求”“后台任务（今天）总数与失败”。只用虚拟数据，不含客户原文。"""
import time
from datetime import timedelta

from app.core import metrics
from app.core.db import SessionLocal, utcnow
from app.main import app
from app.models import Job

from .conftest import create_user, logged_in_client


def test_requests_today_counts_since_beijing_midnight() -> None:
    metrics.reset_api_latency()
    now = time.time()
    bj_midnight = (now + 8 * 3600) // 86400 * 86400 - 8 * 3600
    for _ in range(7000):                       # 超过每小时留样上限 _HOUR_CAP，总数仍要准
        metrics.record_api_ms(5, now)
    metrics.record_api_ms(5, bj_midnight - 60)  # 昨天（北京时间）最后一分钟，不算今天
    assert metrics.api_requests_today(now) == 7000
    metrics.reset_api_latency()
    assert metrics.api_requests_today(now) == 0


def test_status_trend_has_requests_today_and_jobs_finished() -> None:
    c = logged_in_client(app, create_user(("sys_admin",)))
    try:
        before = c.get("/api/admin/status-trend").json()
        now = utcnow()
        with SessionLocal() as db:
            db.add(Job(kind="test.today", status="done", payload="{}", finished_at=now))
            db.add(Job(kind="test.today", status="failed", payload="{}", finished_at=now))
            db.add(Job(kind="test.today", status="done", payload="{}", finished_at=now - timedelta(days=2)))
            db.add(Job(kind="test.today", status="queued", payload="{}"))   # 没跑完不算
            db.commit()
        d = c.get("/api/admin/status-trend").json()
    finally:
        c.__exit__(None, None, None)
    assert len(d["job_finished"]) == 7
    assert d["job_finished"][6] - before["job_finished"][6] == 2
    assert d["job_finished"][4] - before["job_finished"][4] == 1
    assert d["job_failed"][6] - before["job_failed"][6] == 1
    assert isinstance(d["requests_today"], int) and d["requests_today"] >= 1   # 本测试的 /api/ 请求已计入
