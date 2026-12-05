"""六期 B72 防刷绿·认可类抽检：近期采纳多、几乎不改稿的人，按比例把其采纳的现行版本送进抽检队列；采纳人不能自己抽检。"""
import json
import secrets
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import approval_sample as aps
from app.kb import autopublish
from app.kb import review as rv
from app.models import AuditLog, KbItem, KbReview, KbVersion, User

from .conftest import create_user

NOW = datetime(2026, 12, 5, 2, 0, tzinfo=timezone.utc)


def _approved(reviewer: str, n: int, edited: int = 0, days_ago: int = 1) -> list[int]:
    """造 n 条由 reviewer 内容审核采纳的现行版本（前 edited 条标改过稿）；返回版本编号。"""
    ids = []
    with SessionLocal() as db:
        for i in range(n):
            item = KbItem(doc_id=f"KB-APS{secrets.token_hex(4)}", layer="L2", domain="OPS", product="SOC",
                          doc_type="MTD", stage="通用")
            db.add(item)
            db.flush()
            v = KbVersion(item_id=item.id, version=1, status="published", title="虚拟方法", body="x",
                          source_type="expert", created_by="importer")
            db.add(v)
            db.flush()
            item.current_version_id = v.id
            db.add(KbReview(version_id=v.id, reviewer=reviewer, review_role="content", decision="approve",
                            findings={"edited": True} if i < edited else {},
                            created_at=NOW - timedelta(days=days_ago)))
            ids.append(v.id)
        db.commit()
    return ids


def _states(ids: list[int]) -> list[str | None]:
    with SessionLocal() as db:
        return [db.get(KbVersion, i).sample_state for i in ids]


def _run() -> list[dict]:
    with SessionLocal() as db:
        return aps.run(db, NOW)


def _mine(out: list[dict], who: str) -> dict | None:
    return next((r for r in out if r["reviewer"] == who), None)


def test_rubber_stamp_reviewer_gets_sampled_once():
    who = f"aps-{secrets.token_hex(3)}"
    ids = _approved(who, 25)
    r = _mine(_run(), who)
    assert r == {"reviewer": who, "approved": 25, "edited": 0, "target": 3, "added": 3}
    assert sum(s == "pending" for s in _states(ids)) == 3
    assert _mine(_run(), who)["added"] == 0                     # 可重复执行，不重复抽
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "kb.approval_sample")
                       .order_by(AuditLog.id.desc())).first()
        d = json.loads(a.detail)
        assert d["reviewer"] == who and d["added"] == 3 and "body" not in d


@pytest.mark.parametrize(("n", "edited", "days_ago"), [(10, 0, 1), (25, 5, 1), (25, 0, 40)])
def test_not_flagged_when_few_edited_or_old(n, edited, days_ago):
    who = f"aps-{secrets.token_hex(3)}"
    ids = _approved(who, n, edited, days_ago)
    assert _mine(_run(), who) is None
    assert not any(_states(ids))


def test_sampler_cannot_be_the_approver():
    who, _, _ = create_user(("knowledge_expert",))
    other, _, _ = create_user(("knowledge_expert",))
    ids = _approved(who, 21)
    _run()
    vid = next(i for i, s in zip(ids, _states(ids)) if s == "pending")
    with SessionLocal() as db:
        v = db.get(KbVersion, vid)
        me = db.scalar(select(User).where(User.username == who))
        with pytest.raises(rv.ReviewError) as e:
            autopublish.sample_check(db, me, v, "pass")
        assert e.value.status == 403
        them = db.scalar(select(User).where(User.username == other))
        assert autopublish.sample_check(db, them, v, "pass").sample_state == "passed"
