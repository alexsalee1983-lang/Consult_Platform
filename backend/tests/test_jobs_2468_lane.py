"""#2468：kb.source_fill_backfill 单条可跑满 3600 秒、一次排几十条（每个回传批次一条），留在日常道唯一槽位会把
kb.candidate_promote、tasks.refresh 等全堵在后面（环境 K 12-30 实测：53 条排队，发布停两天）。改固定走批量道。"""
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import Job
from app.services import jobs

BACKFILL = "kb.source_fill_backfill"
PLAIN = "test.plain_2468"


@jobs.handler(PLAIN)
def _plain(payload, ctx):
    return None


def test_backfill_takes_bulk_lane_not_short_lane(monkeypatch):
    monkeypatch.setattr(get_settings(), "job_bulk_kinds", "kb.evidence_fill")    # .env 没写也生效
    monkeypatch.setattr(get_settings(), "job_bulk_workers", 3)
    assert BACKFILL in jobs.bulk_kinds()
    kinds = [BACKFILL, PLAIN]
    with SessionLocal() as db:
        for j in db.scalars(select(Job).where(Job.kind.in_(kinds))):
            db.delete(j)
        db.commit()
        b = jobs.enqueue(db, BACKFILL, {}, created_by="tester")
        p = jobs.enqueue(db, PLAIN, {}, created_by="tester")
        got = jobs.claim(db, "w", lane=jobs.LANE_SHORT, kinds=kinds)
        assert got is not None and got.id == p                                  # 日常道先领排在后面的日常任务
        assert jobs.claim(db, "w", lane=jobs.LANE_SHORT, kinds=kinds) is None   # 日常道不领回扫
        got = jobs.claim(db, "w", lane=jobs.LANE_BULK, kinds=kinds)
        assert got is not None and got.id == b
        for j in db.scalars(select(Job).where(Job.kind.in_(kinds))):
            db.delete(j)
        db.commit()
    assert jobs.job_timeout(BACKFILL) == 3600                                   # 时限不变
    monkeypatch.setattr(get_settings(), "job_bulk_workers", 0)
    assert BACKFILL not in jobs.bulk_kinds()                                    # 关批量道时回日常道
