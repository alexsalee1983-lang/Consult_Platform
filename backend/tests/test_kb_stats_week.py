"""#2443（v10 kopsk 页头进展汇总）：/api/kb/stats 给“本周入库”= 近 7 天发布数，与 published_30d 同口径。只用虚拟数据。"""
import secrets
from datetime import timedelta

from app.core.db import SessionLocal, utcnow
from app.main import app
from app.models import KbItem, KbVersion

from .conftest import create_user, logged_in_client


def _published(db, days_ago: int) -> None:
    tag = secrets.token_hex(4)
    item = KbItem(doc_id=f"KB-W{tag}", layer="L1", domain="GOV", product="GEN", doc_type="REG", stage="通用")
    db.add(item)
    db.flush()
    db.add(KbVersion(item_id=item.id, version=1, status="published", title=f"本周样例{tag}", source_type="public",
                     published_at=utcnow() - timedelta(days=days_ago)))


def test_stats_published_7d_counts_last_week_only():
    c = logged_in_client(app, create_user(("knowledge_expert",)))
    before = c.get("/api/kb/stats").json()
    with SessionLocal() as db:
        _published(db, 1)
        _published(db, 3)
        _published(db, 20)
        db.commit()
    after = c.get("/api/kb/stats").json()
    assert after["published_7d"] - before["published_7d"] == 2
    assert after["published_30d"] - before["published_30d"] == 3
