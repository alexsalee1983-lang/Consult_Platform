"""六期 #1888（#1883 第 4 项，总成 6.8 第 5 条）：深度交付签署前知识专家审阅，严格保护项目只看摘要卡版本——
审阅视图标明依据是摘要卡，正文是占位符版本，专家拿不到任何客户原文入口（证据清单空、不能上传原文、确认卡不给原文片段）。
只用虚拟客户。"""
from __future__ import annotations

import io

from app.core.permissions import KNOWLEDGE_EXPERT
from app.main import app

from .conftest import create_user, logged_in_client
from .test_a26_deliv import _review, _url, model  # noqa: F401
from .test_d08_expert_review import _deep
from .test_deliverables import _new_project
from .test_strict_draft import GOOD, _with_cards


def _strict_submitted():
    code = _new_project("strict")
    users = [create_user(("consultant",), {code: r}) for r in ("member", "manager")]
    expert = create_user((KNOWLEDGE_EXPERT,), {code: "member"})
    member, mgr, ec = (logged_in_client(app, u) for u in (*users, expert))
    _with_cards(mgr, code)
    _deep(mgr, code)
    assert member.put(_url(code, "D4", "outline"), json={"titles": ["现状概述"]}).status_code == 200
    assert member.put(_url(code, "D4", "sections/1"), json={"body": GOOD}).status_code == 201
    _review(member, code)
    r = member.post(_url(code, "D4", "signoff/submit"), json={})
    assert r.status_code == 200, r.text
    return code, (member, mgr, ec)


def test_strict_expert_reviews_summary_card_version_only(model):  # noqa: F811
    code, clients = _strict_submitted()
    _, mgr, ec = clients
    try:
        st = ec.get(_url(code, "D4", "signoff")).json()
        assert st["expert_required"] is True and st["can_expert_review"] is True
        assert st["review_basis"] == "summary_cards"                         # 审阅视图只看摘要卡版本
        # 正文是占位符版本，来源只认摘要卡 [S-xx]
        sec = ec.get(_url(code, "D4", "sections/1")).json()
        assert "【客户】" in sec["body"] and "[S-01]" in sec["body"]
        cards = ec.get(f"/api/projects/{code}/summary-cards").json()
        assert [c["code"] for c in cards] == ["S-01", "S-02"]
        # 没有原文入口：证据清单空、不能上传原文、确认卡不给原文片段
        assert ec.get(f"/api/projects/{code}/evidences").json() == []
        r = ec.post(f"/api/projects/{code}/documents", files={"file": ("访谈.txt", io.BytesIO("访谈记录".encode()), "text/plain")})
        assert r.status_code == 422
        ev = ec.get(f"/api/projects/{code}/confirmations/evidence").json()
        assert all(items == [] for items in ev["evidence"].values())
        # 审阅通过后项目经理照常签署
        assert ec.post(_url(code, "D4", "signoff/expert"), json={"decision": "approve", "comment": "占位符与摘要卡一致"}).status_code == 200
        assert mgr.post(_url(code, "D4", "signoff/sign"), json={}).json()["status"] == "signed"
    finally:
        for c in clients:
            c.__exit__(None, None, None)


def test_standard_review_basis_is_evidence():
    code = _new_project()
    u = create_user(("consultant",), {code: "manager"})
    with logged_in_client(app, u) as c:
        assert c.get(_url(code, "D4", "signoff")).json()["review_basis"] == "evidence"
