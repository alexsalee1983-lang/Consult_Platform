"""六期 #2227：知识专家批量“同意 Agent 意见”（在审与待抽检），逐条走 review / sample_check。"""
import json
import uuid

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.kb import agent_review as ar
from app.kb import compliance_auto, importer, sources
from app.kb import review as rv
from app.kb.files import parse_entry
from app.models import AuditLog, KbItem, KbReview, KbVersion, User

from .conftest import create_user, logged_in_client

LAW = "第一条 为了保障示范审核安全，制定本法。\n第二条 运营者应当每年开展一次风险评估。\n"
BODY = "## 第二条 风险评估\n\n依据第二条，运营者应当每年开展一次风险评估，可结合年度检查一并进行。"
URL = "/api/kb/versions/agree-agent"
PASS = {"checks": {k: {"pass": True, "reason": "与原文一致"} for k in ar.CHECKS}, "issues": [], "conclusion": "通过",
        "agent": "ok", "rules_failed": [], "verdict": {"verdict": "include", "label": "收录", "reasons": []}}


def _with(**over) -> dict:
    return {**json.loads(json.dumps(PASS, ensure_ascii=False)), **over}


FAIL = _with(conclusion="存疑", issues=[{"severity": "阻断", "check": "faithful", "location": "第二段",
                                       "problem": "频次与原文不符", "suggestion": "改为每年"}])
UNSURE = _with(conclusion="存疑", checks={**PASS["checks"], "applicability": {"pass": False, "reason": "存疑：适用范围没写清"}})
CONFLICT = _with(conclusion="存疑", dual={"conflict": True, "first": {}, "second": {"status": "ok"}})


@pytest.fixture()
def lib():
    """作者（知识专家）、另两位知识专家、知识管理员，和一部已发布的示范法。"""
    users = [create_user(r) for r in (("knowledge_expert",), ("knowledge_expert",), ("knowledge_expert",),
                                      ("knowledge_admin",))]
    with SessionLocal() as db:
        people = [db.scalar(select(User).where(User.username == u[0])) for u in users]
        title = f"示范同意法{uuid.uuid4().hex[:6]}"
        entries = sources.split_doc(sources.Doc(file="l.txt", title=title, code="主席令第9号", version="2029"),
                                    LAW.encode())[0]
        author, expert, _, admin = people
        for e in entries:
            importer.import_entry(db, author, e)
            v = db.scalar(select(KbItem).where(KbItem.import_key == e.key)).versions[-1]
            rv.submit(db, author, v)
            rv.review(db, expert, v, "content", "approve")
            rv.review(db, admin, v, "compliance", "approve")
    yield users, title
    with SessionLocal() as db:
        for e in entries:
            db.scalar(select(KbItem).where(KbItem.import_key == e.key)).retired = True
        db.commit()


def _version(author: str, law: str, findings: dict | None, decision: str = "approve") -> int:
    """一条在审的公开资料解读：合规关记为平台通过，Agent 意见按 findings 记（None = 还没出）。"""
    head = {"key": f"t-{uuid.uuid4().hex[:8]}", "title": "示范同意法第二条解读", "layer": "L4", "domain": "CMP",
            "product": "GEN", "doc_type": "REF", "stage": "通用", "capabilities": "[管理]", "source_type": "public",
            "source_detail": "公开资料：示范", "ref_document": law, "ref_version": "2029", "ref_status": "current",
            "summary": "第二条要求每年评估", "applicability": "适用于示范行业运营者"}
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == author))
        e = parse_entry("---\n" + "\n".join(f"{k}: {v}" for k, v in head.items()) + f"\n---\n\n{BODY}\n")
        v = db.get(KbVersion, importer.import_entry(db, user, e).version_id)
        rv.submit(db, user, v)
        if not any(r.review_role == "compliance" for r in v.reviews):
            v.reviews.append(KbReview(reviewer=compliance_auto.REVIEWER, review_role="compliance", decision="approve"))
        if findings is not None:
            v.reviews.append(KbReview(reviewer=ar.REVIEWER, review_role=ar.ROLE, decision=decision,
                                      comment="知识审核 Agent", findings=findings))
        db.commit()
        return v.id


def _post(client, ids, **extra):
    return client.post(URL, json={"version_ids": ids, **extra})


def test_agree_pass_and_reject_with_agent_reason(lib):
    (author, expert, *_), law = lib
    ok, bad = _version(author[0], law, PASS), _version(author[0], law, FAIL, "flag")
    from app.main import app
    c = logged_in_client(app, expert)
    try:
        r = _post(c, [ok, bad])
        assert r.status_code == 200, r.text
        assert r.json() == {"done": [ok, bad], "skipped": []}
    finally:
        c.close()
    with SessionLocal() as db:
        v1, v2 = db.get(KbVersion, ok), db.get(KbVersion, bad)
        assert v1.status == "published" and v1.single_review is False
        assert v2.status == "rejected"
        rej = next(x for x in v2.reviews if x.review_role == "content")
        assert rej.decision == "reject" and "按知识审核 Agent 意见退回" in rej.comment and "频次与原文不符" in rej.comment
        log = db.scalar(select(AuditLog).where(AuditLog.action == "kb.agree_agent").order_by(AuditLog.id.desc()))
        detail = json.loads(log.detail)
        assert detail["done"] == 2 and detail["skipped"] == 0 and detail["version_ids"] == [ok, bad]
        assert "风险评估" not in log.detail and "频次" not in log.detail          # 审计不记正文与意见


def test_unsure_conflict_missing_and_self_review_skipped(lib, monkeypatch):
    monkeypatch.setattr(get_settings(), "kb_single_reviewer_public", False)
    (author, expert, *_), law = lib
    unsure, conflict = _version(author[0], law, UNSURE, "flag"), _version(author[0], law, CONFLICT, "flag")
    none, own = _version(author[0], law, None), _version(author[0], law, PASS)
    from app.main import app
    c, a = logged_in_client(app, expert), logged_in_client(app, author)
    try:
        r = _post(c, [unsure, conflict, none, 99999999]).json()
        assert r["done"] == []
        why = {x["id"]: x["reason"] for x in r["skipped"]}
        assert "拿不准" in why[unsure] and "冲突" in why[conflict] and "还没出意见" in why[none]
        assert "没有这个版本" in why[99999999]
        r = _post(a, [own]).json()
        assert r["done"] == [] and "不能审核自己" in r["skipped"][0]["reason"]
    finally:
        c.close()
        a.close()
    with SessionLocal() as db:
        assert {db.get(KbVersion, i).status for i in (unsure, conflict, none, own)} == {"in_review"}


def test_single_reviewer_rule_same_as_one_by_one(lib, monkeypatch):
    """作者本人在单人发布开关打开时可审：批量与逐条的结果、single_review 标记一致；没有 Agent 意见的不进批量。"""
    monkeypatch.setattr(get_settings(), "kb_single_reviewer_public", True)
    (author, *_), law = lib
    batch, single, plain = (_version(author[0], law, PASS), _version(author[0], law, PASS),
                            _version(author[0], law, None))
    from app.main import app
    a = logged_in_client(app, author)
    try:
        assert _post(a, [batch]).json()["done"] == [batch]
        assert a.post(f"/api/kb/versions/{single}/review", json={"role": "content", "decision": "approve"}).status_code == 200
        assert a.post(f"/api/kb/versions/{plain}/review", json={"role": "content", "decision": "approve"}).status_code == 200
    finally:
        a.close()
    with SessionLocal() as db:
        vb, vs, vp = (db.get(KbVersion, i) for i in (batch, single, plain))
        assert vb.status == vs.status == vp.status == "published"
        assert vb.single_review == vs.single_review
        assert vp.single_review is True                    # 只有作者本人通过 = 单人发布


def test_sample_pending_agree_passes_sample(lib):
    (author, expert, other, _), law = lib
    vid = _version(author[0], law, PASS)
    from app.main import app
    c, o = logged_in_client(app, expert), logged_in_client(app, other)
    try:
        assert _post(c, [vid]).json()["done"] == [vid]
        with SessionLocal() as db:
            v = db.get(KbVersion, vid)
            v.auto_review, v.sample_state = ar.KIND, "pending"
            db.commit()
        assert _post(o, [vid], comment="对照原件无误").json()["done"] == [vid]
    finally:
        c.close()
        o.close()
    with SessionLocal() as db:
        v = db.get(KbVersion, vid)
        assert v.sample_state == "passed"
        assert any(r.review_role == "sample" and r.reviewer == other[0] for r in v.reviews)


def test_limit_and_roles():
    from app.main import app
    c = logged_in_client(app, create_user(("knowledge_expert",)))
    u = logged_in_client(app, create_user(("consultant",)))
    try:
        assert _post(c, list(range(1, 52))).status_code == 422
        assert _post(c, []).status_code == 422
        assert _post(u, [1]).status_code == 403
    finally:
        c.close()
        u.close()
