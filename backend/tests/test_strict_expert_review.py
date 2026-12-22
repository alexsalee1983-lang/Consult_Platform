"""六期 #1888（#1883 第 4 项，总成 6.8 第 5 条）：深度交付签署前知识专家审阅，严格保护项目只看摘要卡版本——
审阅视图标明依据是摘要卡，正文是占位符版本，专家拿不到任何客户原文入口（证据清单空、不能上传原文、确认卡不给原文片段）。
只用虚拟客户。"""
from __future__ import annotations

import io

from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.permissions import KNOWLEDGE_EXPERT
from app.main import app
from app.models import AuditLog, Deliverable, Project

from .conftest import create_user, logged_in_client
from .test_a26_deliv import _audit, _review, _url, model, team  # noqa: F401
from .test_d08_expert_review import _deep, _submitted, _tasks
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


# ---- #1974（#1883-4 收紧）：审阅数据源只给摘要卡版本；非成员 404；审计不记原文；标准档不变 ----


def test_strict_review_history_only_summary_card_versions(model):  # noqa: F811
    """专家在审阅视图翻版本：每一版都是占位符 + [S-xx] 的摘要卡版本；写入非摘要卡版本被拒，不进版本历史。"""
    from app.project import cards

    code, clients = _strict_submitted()
    member, _, ec = clients
    try:
        hist = ec.get(_url(code, "D4", "sections/1/history")).json()
        assert [v["version"] for v in hist["versions"]] == [1]
        # 已提交签署后再改要先撤回；这里直接验证：严格档写客户原文（真名）一律 422，不产生新版本
        r = member.put(_url(code, "D4", "sections/1"), json={"body": "江北农商银行夜间无人值守 [S-01]。"})
        assert r.status_code in (409, 422), r.text
        assert [v["version"] for v in ec.get(_url(code, "D4", "sections/1/history")).json()["versions"]] == [1]
        with SessionLocal() as db:
            d = db.scalars(select(Deliverable).join(Project).where(Project.code == code, Deliverable.code == "D4")).one()
            bodies = [v.body for s in d.sections for v in s.versions]
        assert bodies and all(cards.placeholder_problems(b) == [] and "[S-" in b for b in bodies)
    finally:
        for c in clients:
            c.__exit__(None, None, None)


def test_strict_review_non_member_expert_404(model):  # noqa: F811
    """非项目成员的知识专家：审阅视图、正文、版本、摘要卡、审阅动作一律 404（红线 6），我的任务没有卡。"""
    code, clients = _strict_submitted()
    outsider = create_user((KNOWLEDGE_EXPERT,))
    try:
        with logged_in_client(app, outsider) as oc:
            for path in (_url(code, "D4", "signoff"), _url(code, "D4", "sections/1"),
                         _url(code, "D4", "sections/1/history"), f"/api/projects/{code}/summary-cards"):
                assert oc.get(path).status_code == 404, path
            assert oc.post(_url(code, "D4", "signoff/expert"), json={"decision": "approve"}).status_code == 404
        assert _tasks(outsider[0]) == []
    finally:
        for c in clients:
            c.__exit__(None, None, None)


def test_strict_expert_review_audit_no_original_text(model):  # noqa: F811
    """严格档专家审阅的审计只记结论与理由长度，不记理由原文、正文与摘要卡内容。"""
    code, clients = _strict_submitted()
    _, _, ec = clients
    why = "第一章与摘要卡 S-01 对不上请重写"
    try:
        assert ec.post(_url(code, "D4", "signoff/expert"), json={"decision": "return", "comment": why}).status_code == 200
        a = [x for x in _audit(code, "deliverable.expert_review") if "decision" in x][-1]
        assert a["decision"] == "return" and a["comment_length"] == len(why) and "comment" not in a
        with SessionLocal() as db:
            text = " ".join(x.detail or "" for x in db.scalars(select(AuditLog).where(AuditLog.project_code == code)))
        assert why not in text and "夜间无人值守" not in text and "特权账号未复核" not in text
    finally:
        for c in clients:
            c.__exit__(None, None, None)


def test_standard_expert_review_basis_is_evidence_and_evidence_open(team, model):  # noqa: F811
    """标准保护项目行为不变：专家审阅视图依据是项目证据，证据清单照常可看。"""
    code = _submitted(team)
    expert = create_user((KNOWLEDGE_EXPERT,), {code: "member"})
    with logged_in_client(app, expert) as ec:
        st = ec.get(_url(code, "D4", "signoff")).json()
        assert st["expert_required"] is True and st["can_expert_review"] is True
        assert st["review_basis"] == "evidence"
        assert ec.get(f"/api/projects/{code}/evidences").status_code == 200
