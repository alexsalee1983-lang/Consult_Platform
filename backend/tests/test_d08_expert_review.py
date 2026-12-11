"""六期 #1133（决策记录 2026-12-10 D08）：深度档签署链 起草 → 项目经理复核 → 知识专家审阅 → 签署；
专家驳回回到起草；标准档维持项目经理签署后定稿；写签分离不变。只用虚拟客户。"""
from __future__ import annotations

import pytest

from app.core.db import SessionLocal
from app.core.permissions import KNOWLEDGE_EXPERT
from app.main import app
from app.models import User
from app.project import my_tasks as mt

from .conftest import create_user, logged_in_client
from .test_a26_deliv import _audit, _draft, _review, _url, model, team  # noqa: F401


def _deep(c, code: str) -> None:
    r = c.post(f"/api/projects/{code}/depth", json={"depth": "deep", "reason": "客户要求整改验证"})
    assert r.status_code == 200, r.text


@pytest.fixture()
def expert(team):  # noqa: F811
    code = team[0]
    u = create_user((KNOWLEDGE_EXPERT,), {code: "member"})
    with logged_in_client(app, u) as c:
        yield u[0], c


def _submitted(team, deep: bool = True) -> str:  # noqa: F811
    code, _, member, mgr_a, _ = team
    if deep:
        _deep(mgr_a, code)
    _draft(member, code)
    _review(member, code)
    assert member.post(_url(code, "D4", "signoff/submit"), json={}).status_code == 200
    return code


def _expert(c, code: str, decision: str, comment: str = ""):
    return c.post(_url(code, "D4", "signoff/expert"), json={"decision": decision, "comment": comment})


def _tasks(name: str) -> list:
    with SessionLocal() as db:
        u = db.query(User).filter(User.username == name).one()
        return [t for t in mt.collect_items(db, u) if t.kind == "expert_review"]


def test_standard_signs_without_expert(team, model):  # noqa: F811
    code = _submitted(team, deep=False)
    st = team[4].get(_url(code, "D4", "signoff")).json()
    assert st["expert_required"] is False and st["expert_block"] == ""
    assert team[4].post(_url(code, "D4", "signoff/sign"), json={}).status_code == 200


def test_deep_needs_expert_then_signs(team, model, expert):  # noqa: F811
    code = _submitted(team)
    _, _, member, mgr_a, mgr_b = team
    name, ec = expert
    st = mgr_b.get(_url(code, "D4", "signoff")).json()
    assert st["expert_required"] is True and "知识专家审阅" in st["expert_block"]
    r = mgr_b.post(_url(code, "D4", "signoff/sign"), json={})
    assert r.status_code == 409 and "知识专家审阅" in r.json()["detail"]
    assert _audit(code, "deliverable.sign")[-1]["reason"] == "expert_pending"
    # 专家收到任务卡；顾问、项目经理不能代专家审阅
    cards = _tasks(name)
    assert [t.project_code for t in cards] == [code]
    assert not cards[0].title.startswith("D4"), cards[0].title    # 六期 #1199 #15：卡标题用交付件名称，不以 D4 代号开头
    assert cards[0].link.endswith("/deliverables/D4")
    assert _expert(member, code, "approve").status_code == 403
    assert _expert(mgr_a, code, "approve").status_code == 403
    assert _expert(ec, code, "maybe").status_code == 422
    r = _expert(ec, code, "approve", "依据与建议可落地")
    assert r.status_code == 200 and r.json()["status"] == "review" and r.json()["expert_block"] == ""
    assert _tasks(name) == []
    assert _expert(ec, code, "approve").status_code == 409                       # 已审阅过，不重复记
    a = [x for x in _audit(code, "deliverable.expert_review") if "decision" in x][-1]
    assert a["decision"] == "approve" and a["comment_length"] == len("依据与建议可落地") and "comment" not in a
    r = mgr_b.post(_url(code, "D4", "signoff/sign"), json={})
    assert r.status_code == 200 and r.json()["status"] == "signed"
    assert _expert(ec, code, "approve").status_code == 409                       # 已签署


def test_expert_return_goes_back_to_drafting(team, model, expert):  # noqa: F811
    code = _submitted(team)
    _, _, member, _, mgr_b = team
    name, ec = expert
    assert _expert(ec, code, "return").status_code == 422                        # 驳回要写理由
    r = _expert(ec, code, "return", "第 2 章整改建议缺少依据")
    assert r.status_code == 200 and r.json()["status"] == "drafting"
    assert [h["action"] for h in r.json()["history"]][-1] == "expert_return"
    assert _tasks(name) == []
    # 重新提交后旧的审阅不算，要专家再审
    _review(member, code)
    assert member.post(_url(code, "D4", "signoff/submit"), json={}).status_code == 200
    assert mgr_b.post(_url(code, "D4", "signoff/sign"), json={}).status_code == 409
    assert len(_tasks(name)) == 1


def test_approval_voided_by_resubmit(team, model, expert):  # noqa: F811
    code = _submitted(team)
    _, _, member, _, mgr_b = team
    _, ec = expert
    assert _expert(ec, code, "approve").status_code == 200
    assert mgr_b.post(_url(code, "D4", "signoff/return"), json={"comment": "补一句"}).status_code == 200
    _review(member, code)
    assert member.post(_url(code, "D4", "signoff/submit"), json={}).status_code == 200
    assert "知识专家审阅" in mgr_b.get(_url(code, "D4", "signoff")).json()["expert_block"]


def test_expert_who_wrote_cannot_review(team, model):  # noqa: F811
    code, _, member, mgr_a, _ = team
    u = create_user((KNOWLEDGE_EXPERT,), {code: "member"})
    _deep(mgr_a, code)
    with logged_in_client(app, u) as ec:
        _draft(ec, code)
        _review(member, code)
        assert member.post(_url(code, "D4", "signoff/submit"), json={}).status_code == 200
        r = _expert(ec, code, "approve")
        assert r.status_code == 403 and "写签分离" in r.json()["detail"]
    assert _tasks(u[0]) == []


def test_non_member_expert_gets_404(team, model):  # noqa: F811
    code = _submitted(team)
    u = create_user((KNOWLEDGE_EXPERT,))
    with logged_in_client(app, u) as ec:
        assert _expert(ec, code, "approve").status_code == 404
    assert _tasks(u[0]) == []
