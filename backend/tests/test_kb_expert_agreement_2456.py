"""#2456（负责人 2027-01-01“按建议”选 B）：专家一致率 = 依据层家族 Agent 抽检与原审一致的比例（近 30 天、按条）；
经验/方法层（非依据层）人工抽检另列。原审即自动发布时的结论（通过），抽检判通过即一致；Agent 拿不准不计入分母。
/api/kb/stats 的 expert_agreement 与指标看板 kb_board.expert_agreement 同源。只用虚拟数据。"""
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select

from app.core.db import SessionLocal, utcnow
from app.kb import agent_sample
from app.main import app
from app.models import KbItem, KbReview, KbVersion
from app.services import indicators

from .conftest import create_user, logged_in_client

FAR = datetime(2003, 6, 1, tzinfo=timezone.utc)      # 远离其他用例的时间窗，计数只含本用例造的


def _review(db, doc_type: str, role: str, decision: str, at: datetime, reviewer: str = "") -> None:
    tag = secrets.token_hex(4)
    item = KbItem(doc_id=f"KB-EA{tag}", layer="L1", domain="GOV", product="GEN", doc_type=doc_type, stage="通用")
    db.add(item)
    db.flush()
    v = KbVersion(item_id=item.id, version=1, status="published", title=f"一致率样例{tag}", source_type="public",
                  auto_review="", sample_state="")   # 不进自动发布门禁窗口
    db.add(v)
    db.flush()
    db.add(KbReview(version_id=v.id, reviewer=reviewer or (agent_sample.REVIEWER if role == agent_sample.ROLE else "km1"),
                    review_role=role, decision=decision, created_at=at))
    db.flush()


def _seed(db, at: datetime) -> None:
    A = agent_sample.ROLE
    for d in ("approve", "approve", "approve", "reject"):
        _review(db, "SRC", A, d, at)
    _review(db, "REF", A, "flag", at)                         # 拿不准：不计分母，单列
    _review(db, "ENF", A, "approve", at - timedelta(days=31))  # 窗外
    _review(db, "MTD", "sample", "approve", at)               # 方法层人工抽检
    _review(db, "PIT", "sample", "reject", at)                # 实践层人工抽检
    _review(db, "SRC", "sample", "approve", at)               # 依据层人工（校准复核）不进人工另列


def test_agreement_basis_agent_and_manual_listed_separately() -> None:
    with SessionLocal() as db:
        _seed(db, FAR)
        r = agent_sample.agreement(db, FAR - timedelta(days=30), FAR + timedelta(seconds=1))
        db.rollback()
    assert r["basis"] == {"checked": 4, "agree": 3, "unsure": 1, "rate": 75.0}
    assert r["manual"] == {"checked": 2, "agree": 1, "rate": 50.0}


def test_agreement_empty_window_is_none() -> None:
    with SessionLocal() as db:
        r = agent_sample.agreement(db, datetime(1990, 1, 1, tzinfo=timezone.utc), datetime(1990, 2, 1, tzinfo=timezone.utc))
    assert r["basis"]["rate"] is None and r["manual"]["rate"] is None


def test_kb_board_expert_agreement_same_source() -> None:
    with SessionLocal() as db:
        _seed(db, FAR)
        b = indicators.kb_board(db, FAR - timedelta(days=30), FAR + timedelta(seconds=1))
        db.rollback()
    assert b["expert_agreement"] == 75.0


def _cleanup() -> None:
    """提交过的样例删掉，不影响其他用例的抽检计数。"""
    with SessionLocal() as db:
        vids = select(KbVersion.id).join(KbItem, KbItem.id == KbVersion.item_id).where(KbItem.doc_id.like("KB-EA%"))
        db.execute(delete(KbReview).where(KbReview.version_id.in_(vids)))
        ids = list(db.scalars(select(KbItem.id).where(KbItem.doc_id.like("KB-EA%"))))
        db.execute(delete(KbVersion).where(KbVersion.item_id.in_(ids)))
        db.execute(delete(KbItem).where(KbItem.id.in_(ids)))
        db.commit()


def test_kb_stats_expert_agreement_counts_only() -> None:
    """只出计数，顾问（A52 只读计数）也拿得到。"""
    with SessionLocal() as db:
        _seed(db, utcnow())
        db.commit()
    c = logged_in_client(app, create_user(("consultant",)))
    try:
        e = c.get("/api/kb/stats").json()["expert_agreement"]
    finally:
        c.close()
        _cleanup()
    assert e["days"] == 30
    assert e["basis"]["checked"] >= 4 and e["basis"]["agree"] >= 3 and e["manual"]["checked"] >= 2
    assert "KB-EA" not in str(e)
