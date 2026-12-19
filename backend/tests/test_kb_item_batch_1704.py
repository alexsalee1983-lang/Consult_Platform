"""六期 #1704（v10 走查后续）：知识全景条目列表批量条——批量确认、退回、归档、转派。只用虚拟样例条目。"""
import json
import uuid

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import expert_ux
from app.kb.items import ItemMeta, VersionContent, create_item
from app.main import app
from app.models import AuditLog, KbReview, KbReviewAssignment, KbVersion

from .conftest import create_user, logged_in_client


@pytest.fixture
def kb_admin():
    user = create_user(("knowledge_admin",))
    c = logged_in_client(app, user)
    yield c, user[0]
    c.__exit__(None, None, None)


def _pending(source: str = "expert", author: str = "") -> tuple[str, int]:
    """建一条待审版本，返回 (条目编号, 版本 id)。expert 来源只要内容审核；public 来源要内容 + 合规。"""
    author = author or create_user(("knowledge_expert",))[0]
    with SessionLocal() as db:
        m = ItemMeta(layer="L2", domain="OPS", product="SOC", doc_type="MTD", stage="设计", capabilities=["运营"])
        c = VersionContent(title=f"示范批量{uuid.uuid4().hex[:6]}", body="## 做法\n\n示范。", source_type=source,
                           source_detail="专家萃取：示范" if source == "expert" else "GB/T 示范-2026")
        v = create_item(db, m, c, created_by=author)
        v.status, v.submitted_by = "in_review", author
        v.deid_status = "passed" if source == "expert" else "not_needed"
        db.commit()
        return v.item.doc_id, v.id


def _audits(action: str) -> list[dict]:
    with SessionLocal() as db:
        return [json.loads(a.detail) for a in db.scalars(select(AuditLog).where(AuditLog.action == action))]


def _status(vid: int) -> str:
    with SessionLocal() as db:
        return db.get(KbVersion, vid).status


def test_batch_return_rejects_pending_with_reason_hashed_in_audit(kb_admin):
    c, admin = kb_admin
    (d1, v1), (d2, v2) = _pending(), _pending("public")
    reason = "依据条款对不上，请按新版标准改写第二节"
    r = c.post("/api/kb/items/batch", json={"doc_ids": [d1, d2, "KB-NOPE"], "action": "return", "reason": reason})
    assert r.status_code == 200, r.text
    assert sorted(r.json()["done"]) == sorted([d1, d2])
    assert [s["doc_id"] for s in r.json()["skipped"]] == ["KB-NOPE"]
    assert _status(v1) == _status(v2) == "rejected"
    with SessionLocal() as db:                                     # 退回意见留给作者看（知识区），与单条退回一致
        rv_ = db.scalar(select(KbReview).where(KbReview.version_id == v1, KbReview.decision == "reject"))
        assert rv_.reviewer == admin and rv_.comment == reason
    a = [x for x in _audits("kb.item_batch") if x.get("op") == "return" and d1 in x.get("doc_ids", [])][0]
    assert a["reason_len"] == len(reason) and reason not in json.dumps(a, ensure_ascii=False)


@pytest.mark.parametrize("body", [
    {"action": "return", "reason": "  "},                         # 退回必填理由
    {"action": "reassign", "to": "nobody_1704"},                  # 只能转给在用的知识专家 / 知识管理员
    {"action": "delete"},                                         # 不认识的动作
])
def test_batch_bad_input_400(kb_admin, body):
    c, _ = kb_admin
    d, vid = _pending()
    r = c.post("/api/kb/items/batch", json={"doc_ids": [d], **body})
    assert r.status_code == 400, r.text
    assert _status(vid) == "in_review"


def test_batch_reassign_sets_manual_assignee_and_planner_keeps_it(kb_admin):
    c, _ = kb_admin
    to = create_user(("knowledge_expert",))[0]                    # 没建专长档案：自动派单本不会派给他
    (d1, v1), (d2, _) = _pending(), _pending(author=to)           # 第二条是他自己写的：不能派给作者
    r = c.post("/api/kb/items/batch", json={"doc_ids": [d1, d2], "action": "reassign", "to": to})
    assert r.status_code == 200, r.text
    assert r.json()["done"] == [d1] and r.json()["skipped"][0]["doc_id"] == d2
    with SessionLocal() as db:
        expert_ux.assign_pending(db)                              # 定时派单不收回人工转派
        a = db.scalar(select(KbReviewAssignment).where(KbReviewAssignment.version_id == v1))
        assert a.assignee == to
        assert expert_ux.assignee_map(db)[v1] == to


def test_batch_confirm_uses_single_review_rules(kb_admin):
    c, admin = kb_admin
    (dp, vp), (de, ve) = _pending("public"), _pending("expert")
    r = c.post("/api/kb/items/batch", json={"doc_ids": [dp, de], "action": "confirm"})
    assert r.status_code == 200, r.text
    assert r.json()["done"] == [dp]                               # 公开资料：知识管理员做合规审核通过
    assert r.json()["skipped"][0]["doc_id"] == de                 # 专家萃取不需要合规审核：跳过并给原因
    assert r.json()["skipped"][0]["reason"]
    with SessionLocal() as db:
        assert db.scalar(select(KbReview).where(KbReview.version_id == vp, KbReview.reviewer == admin)).decision == "approve"
    assert _status(vp) == "in_review" and _status(ve) == "in_review"   # 还差内容审核，不越过单条规则


def test_batch_archive_only_takes_candidates(kb_admin):
    c, _ = kb_admin
    d, _ = _pending()
    r = c.post("/api/kb/items/batch", json={"doc_ids": [d], "action": "archive"})
    assert r.status_code == 200, r.text
    assert r.json()["done"] == [] and r.json()["skipped"] == [{"doc_id": d, "reason": "不是归档候选"}]


def test_batch_needs_knowledge_admin():
    user = create_user(("knowledge_expert",))
    c = logged_in_client(app, user)
    try:
        d, _ = _pending()
        assert c.post("/api/kb/items/batch", json={"doc_ids": [d], "action": "confirm"}).status_code == 403
    finally:
        c.__exit__(None, None, None)
