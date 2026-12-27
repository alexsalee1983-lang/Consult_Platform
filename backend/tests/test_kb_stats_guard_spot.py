"""#1960：运营指标“护栏抽检不通过率”接上专家抽检结果。/api/kb/stats 的 guard_spot 与自动发布暂停门禁同源
（autopublish.sample_stats），platform + agent 合计并给分项；pending 不计，#1675 作废的旧版不计。只用虚拟数据。"""
import secrets

from sqlalchemy import select, update

from app.core.db import SessionLocal
from app.kb import autopublish
from app.main import app
from app.models import KbItem, KbReview, KbVersion

from .conftest import create_user, logged_in_client


def _version(db, kind: str, state: str, status: str = "published") -> KbVersion:
    tag = secrets.token_hex(4)
    item = KbItem(doc_id=f"KB-T{tag}", layer="L1", domain="GOV", product="GEN", doc_type="REG", stage="通用")
    db.add(item)
    db.flush()
    v = KbVersion(item_id=item.id, version=1, status=status, title=f"抽检样例{tag}", source_type="public",
                  auto_review=kind, sample_state=state)
    db.add(v)
    db.flush()
    return v


def _isolate(db) -> list[tuple[int, str]]:
    """先把库里其他用例留下的抽检结果挪开（结束时还原），计数才是本用例造的。"""
    old = list(db.execute(select(KbVersion.id, KbVersion.sample_state).where(KbVersion.sample_state != "")).all())
    db.execute(update(KbVersion).where(KbVersion.sample_state != "").values(sample_state=""))
    db.commit()
    return old


def _restore(db, old) -> None:
    for vid, state in old:
        db.execute(update(KbVersion).where(KbVersion.id == vid).values(sample_state=state))
    db.commit()


def _guard(c) -> dict:
    return c.get("/api/kb/stats").json()["guard_spot"]


def test_guard_spot_counts_platform_and_agent():
    c = logged_in_client(app, create_user(("knowledge_expert",)))
    with SessionLocal() as db:
        old = _isolate(db)
        made: list[int] = []
        try:
            assert _guard(c) == {"checked": 0, "failed": 0, "platform": {"checked": 0, "failed": 0},
                                 "agent": {"checked": 0, "failed": 0}}
            for kind, state in [(autopublish.PLATFORM, "passed"), (autopublish.PLATFORM, "failed"),
                                (autopublish.PLATFORM, "pending"), (autopublish.AGENT, "failed")]:
                made.append(_version(db, kind, state).id)
            gone = _version(db, autopublish.PLATFORM, "failed", status="rejected")   # #1675 作废的旧版不计
            db.add(KbReview(version_id=gone.id, reviewer=autopublish.PLATFORM, review_role=autopublish.PLATFORM,
                            decision="reject", comment=autopublish.SUPERSEDE_REASON))
            made.append(gone.id)
            db.commit()
            g = _guard(c)
            assert (g["checked"], g["failed"]) == (2 + 1, 1 + 1)
            assert g["platform"] == {"checked": 2, "failed": 1} and g["agent"] == {"checked": 1, "failed": 1}
            assert g["checked"] == autopublish.sample_stats(db)["checked"] + autopublish.sample_stats(
                db, autopublish.AGENT)["checked"]                                    # 与暂停门禁同一口径
        finally:
            db.execute(update(KbVersion).where(KbVersion.id.in_(made)).values(sample_state=""))
            _restore(db, old)
            c.close()


def test_guard_spot_readable_by_consultant():
    """只出计数，顾问（A52 只读计数）也拿得到。"""
    c = logged_in_client(app, create_user(("consultant",)))
    try:
        g = c.get("/api/kb/stats").json()["guard_spot"]
        assert set(g) == {"checked", "failed", "platform", "agent"}
    finally:
        c.close()
