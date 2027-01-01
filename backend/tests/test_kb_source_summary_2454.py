"""六期 #2454（v10 kopsk“来源与采集”表）：按权威类别汇总——白名单网址数（正式来源）、最近采集（最近回传过的下发包）、
状态（最近一包整包拒收记问题数）。只读计数，只用虚拟网址与示范来源，只限知识侧。"""
import secrets
from datetime import timedelta

import pytest
from sqlalchemy import delete

from app.core.db import SessionLocal, utcnow
from app.core.permissions import CONSULTANT, KNOWLEDGE_ADMIN
from app.kb import gap_pool
from app.main import app
from app.models import KbDispatchPack, KbSource

from .conftest import create_user, logged_in_client

HOST = "https://sum2454.example.gov"


@pytest.fixture(autouse=True)
def seed():
    tag = secrets.token_hex(3)

    def wipe() -> None:
        with SessionLocal() as db:
            db.execute(delete(KbDispatchPack).where(KbDispatchPack.code.like("PS-%")))
            db.execute(delete(KbSource).where(KbSource.url.like(f"{HOST}%")))
            db.commit()
    wipe()
    now = utcnow()
    with SessionLocal() as db:
        def src(i: int, kind: str, level: int, status: str = "active") -> KbSource:
            return KbSource(code=f"SR-S{tag[:2].upper()}{i}", name=f"示范来源{i}（虚拟）", url=f"{HOST}/{tag}/{i}/",
                            host="sum2454.example.gov", license="公开发布", authority_kind=kind,
                            authority_level=level, status=status, created_by="t")
        db.add_all([src(1, "示范法律", 1), src(2, "示范法律", 1), src(3, "示范标准", 2), src(4, "示范标准", 2, "candidate"),
                    src(5, "示范监管", 1)])
        db.add_all([
            KbDispatchPack(code=f"PS-{tag}1", batch="2026-W52", urls=[f"{HOST}/{tag}/1/a.html"], status="passed",
                           returned_at=now - timedelta(days=3)),
            KbDispatchPack(code=f"PS-{tag}2", batch="2026-W53", urls=[f"{HOST}/{tag}/2/b.html"], status="passed",
                           returned_at=now - timedelta(days=1)),
            KbDispatchPack(code=f"PS-{tag}3", batch="2026-W53", urls=[f"{HOST}/{tag}/5/c.html"], status="rejected",
                           problems=3, returned_at=now - timedelta(days=1)),
            KbDispatchPack(code=f"PS-{tag}4", batch="2026-W53", urls=[f"{HOST}/{tag}/3/d.html"], status="dispatched"),
        ])
        db.commit()
    yield now
    wipe()


def _mine(rows: list[dict]) -> dict[str, dict]:
    return {r["kind"]: r for r in rows if r["kind"] in ("示范法律", "示范标准", "示范监管")}


def test_summary_groups_by_kind(seed):
    with SessionLocal() as db:
        rows = gap_pool.source_summary(db)
    got = _mine(rows)
    # 白名单只算正式来源：标准类候选那一条不计
    assert {k: v["urls"] for k, v in got.items()} == {"示范法律": 2, "示范标准": 1, "示范监管": 1}
    assert got["示范法律"]["failed"] == 0 and got["示范法律"]["last_at"] is not None
    assert (seed - got["示范法律"]["last_at"].replace(tzinfo=seed.tzinfo)).days == 1      # 取最近回传那一包（1 天前，不是 3 天前）
    assert got["示范监管"]["failed"] == 3
    assert got["示范标准"]["last_at"] is None and got["示范标准"]["failed"] == 0                # 只下发未回传不算采集


def test_summary_endpoint_knowledge_only():
    admin = logged_in_client(app, create_user((KNOWLEDGE_ADMIN,)))
    other = logged_in_client(app, create_user((CONSULTANT,)))
    try:
        r = admin.get("/api/kb/sources/summary")
        assert r.status_code == 200
        assert _mine(r.json())["示范监管"] == {**_mine(r.json())["示范监管"], "urls": 1, "failed": 3}
        assert other.get("/api/kb/sources/summary").status_code == 403
    finally:
        admin.close()
        other.close()
