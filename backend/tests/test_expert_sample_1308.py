"""六期 #1308（决策记录 2026-12-11 D08 收窄后另记）：标准深度交付件签署后按比例抽检，由知识专家事后审阅，
发现问题登记进质量事件台账。比例放规则集（delivery.expert_sample.rate_pct，默认 10%）。只用虚拟客户。"""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.permissions import KNOWLEDGE_EXPERT
from app.main import app
from app.models import QualityIncident, User
from app.project import expert_sample as es
from app.project import my_tasks as mt
from app.services import rule_set

from .conftest import create_user, logged_in_client
from .test_a26_deliv import _audit, _draft, _review, _url, model, team  # noqa: F401
from .test_d08_expert_review import _deep, expert  # noqa: F401


def _signed(team, deep: bool = False) -> str:  # noqa: F811
    code, _, member, mgr_a, mgr_b = team
    if deep:
        _deep(mgr_a, code)
    _draft(member, code)
    _review(member, code)
    assert member.post(_url(code, "D4", "signoff/submit"), json={}).status_code == 200
    return code


def _sample(c, code: str, result: str, comment: str = "", category: str = ""):
    return c.post(_url(code, "D4", "signoff/sample"), json={"result": result, "comment": comment, "category": category})


def _tasks(name: str) -> list:
    with SessionLocal() as db:
        u = db.query(User).filter(User.username == name).one()
        return [t for t in mt.collect_items(db, u) if t.kind == "deliv_sample"]


@pytest.fixture()
def always(monkeypatch):
    monkeypatch.setattr(es, "rate_pct", lambda db=None: 100)


def test_rate_in_rule_set_default_10():
    assert es.RATE_KEY in rule_set.KEYS and es.RATE_KEY in rule_set.DELIVERY_KEYS
    assert rule_set.delivery_value(es.RATE_KEY) == 10


def test_pick_is_deterministic_and_proportional():
    assert not any(es.picked(f"P{i}", "D4", 1, 0) for i in range(200))
    assert all(es.picked(f"P{i}", "D4", 1, 100) for i in range(200))
    n = sum(es.picked(f"BANK-A-{i}", "D4", 1, 10) for i in range(2000))
    assert 140 < n < 260, n
    assert es.picked("GRID-B", "D5", 2, 10) == es.picked("GRID-B", "D5", 2, 10)


def test_not_picked_when_rate_zero(team, model, expert, monkeypatch):  # noqa: F811
    monkeypatch.setattr(es, "rate_pct", lambda db=None: 0)
    code = _signed(team)
    assert team[4].post(_url(code, "D4", "signoff/sign"), json={}).status_code == 200
    assert team[4].get(_url(code, "D4", "signoff")).json()["sample_pending"] is False
    assert _tasks(expert[0]) == []
    assert _sample(expert[1], code, "pass").status_code == 409


def test_deep_not_sampled(team, model, expert, always):  # noqa: F811
    code = _signed(team, deep=True)
    assert _sample(expert[1], code, "pass").status_code == 409     # 未签：不在抽检中
    from .test_d08_expert_review import _expert
    assert _expert(expert[1], code, "approve").status_code == 200
    assert team[4].post(_url(code, "D4", "signoff/sign"), json={}).status_code == 200
    assert team[4].get(_url(code, "D4", "signoff")).json()["sample_pending"] is False


def test_sampled_pass(team, model, expert, always):  # noqa: F811
    code = _signed(team)
    _, _, member, mgr_a, mgr_b = team
    name, ec = expert
    r = mgr_b.post(_url(code, "D4", "signoff/sign"), json={})
    assert r.status_code == 200 and r.json()["status"] == "signed" and r.json()["sample_pending"] is True
    assert [x["action"] for x in r.json()["history"]] == ["submit", "sign"]  # 抽检不混进签署历史
    assert _audit(code, "deliverable.expert_sample.pick")
    cards = _tasks(name)
    assert [t.project_code for t in cards] == [code] and cards[0].link.endswith("/docs?d=D4")
    assert mt.ACTION["deliv_sample"] == "去抽检" and mt.GROUP_OF["deliv_sample"] == "approve"
    assert _sample(member, code, "pass").status_code == 403                    # 顾问、项目经理不能代专家
    assert _sample(mgr_b, code, "pass").status_code == 403
    assert _sample(ec, code, "maybe").status_code == 422
    r = _sample(ec, code, "pass", "依据与建议可落地")
    assert r.status_code == 200 and r.json() == {"result": "pass", "incident": None}
    assert _tasks(name) == []
    assert _sample(ec, code, "pass").status_code == 409                        # 一次抽检只审一次
    a = [x for x in _audit(code, "deliverable.expert_sample.review") if "result_kind" in x][-1]
    assert a["result_kind"] == "pass" and a["comment_length"] == len("依据与建议可落地") and "comment" not in a
    with SessionLocal() as db:
        assert db.scalars(select(QualityIncident).where(QualityIncident.project_code == code)).all() == []


def test_sampled_issue_goes_to_incident_ledger(team, model, expert, always):  # noqa: F811
    code = _signed(team)
    name, ec = expert
    assert team[4].post(_url(code, "D4", "signoff/sign"), json={}).status_code == 200
    assert _sample(ec, code, "issue").status_code == 422                       # 要写说明
    assert _sample(ec, code, "issue", "第 2 章引用条款编号对不上").status_code == 422   # 要选类别
    assert _sample(ec, code, "issue", "第 2 章引用条款编号对不上", "nope").status_code == 422
    r = _sample(ec, code, "issue", "第 2 章引用条款编号对不上", "fabricated_citation")
    assert r.status_code == 200 and r.json()["result"] == "issue" and r.json()["incident"]
    with SessionLocal() as db:
        inc = db.get(QualityIncident, r.json()["incident"])
        assert (inc.project_code, inc.ref_kind, inc.ref_id, inc.category) == (code, "deliverable", "D4",
                                                                              "fabricated_citation")
        assert inc.reported_by == "system:expert_sample"
        assert inc.description_len == len("第 2 章引用条款编号对不上")
    assert _tasks(name) == []


def test_writer_expert_cannot_sample(team, model, always):  # noqa: F811
    code, _, member, mgr_a, mgr_b = team
    u = create_user((KNOWLEDGE_EXPERT,), {code: "member"})
    with logged_in_client(app, u) as ec:
        _draft(ec, code)
        _review(member, code)
        assert member.post(_url(code, "D4", "signoff/submit"), json={}).status_code == 200
        assert mgr_b.post(_url(code, "D4", "signoff/sign"), json={}).status_code == 200
        assert _sample(ec, code, "pass").status_code == 403
        assert _tasks(u[0]) == []


def test_non_member_expert_404(team, model, always):  # noqa: F811
    code = _signed(team)
    assert team[4].post(_url(code, "D4", "signoff/sign"), json={}).status_code == 200
    u = create_user((KNOWLEDGE_EXPERT,), {})
    with logged_in_client(app, u) as ec:
        assert _sample(ec, code, "pass").status_code == 404
