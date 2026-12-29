"""六期 工序 v2 5.7 / 6.12～6.13（#1503，A216）：验收 = 统一三关口 + 合同映射（可选关口、手改留修订、
关口 ③ 放行按验收单签字日期起算收尾倒计时）。只用虚拟客户。"""
from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Project, ProjectAuthorization, ProjectFactRevision
from app.project import client_ack, gates, intake, retention

from .conftest import create_user, logged_in_client
from .test_acceptance_check_a119 import _signed_page
from .test_client_docs import _proof
from .test_closeout import _card
from .test_runs import _new_project

ACCEPT = "1. 方案确认书经甲方签字；2. 签署验收单"
PAY = "首付款 30%（合同签订后）；中期款 40%（差距报告确认后）；尾款 30%（验收后）"


@pytest.fixture()
def team():
    code = _new_project()
    pm = create_user(("consultant",), {code: "manager"})
    member = create_user(("consultant",), {code: "member"})
    with logged_in_client(app, pm) as c, logged_in_client(app, member) as m:
        yield code, c, m


def _auth(code: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        for k in intake.required_auths(p):
            db.add(ProjectAuthorization(project_id=p.id, kind=k, status="signed", signed_on=clock.today(),
                                        recorded_by="gates-test"))
        db.commit()


def _url(code: str, tail: str = "") -> str:
    return f"/api/projects/{code}/gates{tail}"


def _gate(body: dict, gid: str) -> dict:
    return next(g for g in body["gates"] if g["id"] == gid)


def test_three_fixed_gates_and_release_rules(team):
    code, c, m = team
    body = c.get(_url(code)).json()
    assert [g["id"] for g in body["gates"]] == ["1", "2", "3"]
    assert all(g["status"] == "open" for g in body["gates"])
    g3 = _gate(body, "3")
    assert [x["label"] for x in g3["checks"]] == ["验收单签回"]          # 关口 ③ 只留一项，旧“结项两项”作废
    assert {x["key"] for x in _gate(body, "1")["checks"]} == {"scope_signed", "auth_signed"}
    r = c.post(_url(code, "/1/release"))
    assert r.status_code == 422 and {u["key"] for u in r.json()["detail"]["unmet"]} == {"scope_signed", "auth_signed"}

    _auth(code)
    assert _proof(c, code, _signed_page(), kind="scope").status_code == 201
    g1 = _gate(m.get(_url(code)).json(), "1")
    assert g1["status"] == "ready" and "release" not in g1["allowed_actions"] and g1["blocked_reason"]
    assert m.post(_url(code, "/1/release")).status_code == 403
    r = c.post(_url(code, "/1/release"))
    assert r.status_code == 200, r.text
    g1 = _gate(r.json(), "1")
    assert g1["status"] == "passed" and g1["released"]["by"]
    assert c.post(_url(code, "/1/release")).status_code == 409
    assert c.post(_url(code, "/opt-n4/release")).status_code == 404     # 没映射就没有可选关口
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                              AuditLog.action == "project.gates.release")).all()
    assert {x.result for x in a} == {"allowed", "denied"}


def test_gate2_needs_gap_report_client_confirmation(team, monkeypatch):
    code, c, _ = team
    assert _gate(c.get(_url(code)).json(), "2")["checks"][0]["met"] is False
    monkeypatch.setattr(client_ack, "confirmed", lambda db, p, d: d.code == "D4")
    g2 = _gate(c.get(_url(code)).json(), "2")
    assert g2["checks"][0]["label"] == "差距分析报告客户确认" and g2["status"] == "ready"
    assert c.post(_url(code, "/2/release")).status_code == 200


def test_contract_map_optional_gate_and_manual_revision(team):
    code, c, m = team
    _card(code, acceptance=ACCEPT, payments=PAY)
    body = c.get(_url(code)).json()
    assert [g["id"] for g in body["gates"]] == ["1", "2", "3", "opt-n4"]   # 合同另有阶段验收 → 方案评审会后可选关口
    opt = _gate(body, "opt-n4")
    assert opt["optional"] and opt["meeting"] == "n4-meet" and [x["text"] for x in opt["clauses"]] == ["方案确认书经甲方签字"]
    pays = {g["id"]: [x["text"] for x in g["payments"]] for g in body["gates"]}
    assert pays["1"] == ["首付款 30%（合同签订后）"] and pays["2"] == ["中期款 40%（差距报告确认后）"]
    assert pays["3"] == ["尾款 30%（验收后）"]
    assert body["map_revision"] == 0 and not body["unmapped"]
    entry = next(x for x in body["map"] if x["gate"] == "opt-n4")

    assert m.put(_url(code, "/map"), json={"entry": entry["id"], "gate": "3", "revision": 0}).status_code == 403
    assert c.put(_url(code, "/map"), json={"entry": entry["id"], "gate": "9", "revision": 0}).status_code == 422
    assert c.put(_url(code, "/map"), json={"entry": "a-none", "gate": "3", "revision": 0}).status_code == 404
    r = c.put(_url(code, "/map"), json={"entry": entry["id"], "gate": "3", "revision": 0})
    assert r.status_code == 200, r.text
    body = r.json()
    assert [g["id"] for g in body["gates"]] == ["1", "2", "3"]           # 映射改走后可选关口不再出现
    moved = next(x for x in body["map"] if x["id"] == entry["id"])
    assert moved["gate"] == "3" and moved["manual"] and moved["auto_gate"] == "opt-n4"
    assert body["map_revision"] == 1 and len(body["map_revisions"]) == 1
    assert c.put(_url(code, "/map"), json={"entry": entry["id"], "gate": None, "revision": 0}).status_code == 409
    r = c.put(_url(code, "/map"), json={"entry": entry["id"], "gate": None, "revision": 1})   # 恢复程序初值
    assert r.status_code == 200 and "opt-n4" in [g["id"] for g in r.json()["gates"]]
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        revs = db.scalars(select(ProjectFactRevision).where(ProjectFactRevision.project_id == p.id,
                                                            ProjectFactRevision.key == gates.MAP_KEY)).all()
        a = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                              AuditLog.action == "project.gates.map")).all()
    assert len(revs) == 2
    assert a and not any("方案确认" in x.detail or "尾款" in x.detail for x in a)   # 审计不记合同原文
    facts_keys = [f["key"] for d in c.get(f"/api/projects/{code}/facts").json()["dimensions"] for f in d["fields"]]
    assert gates.MAP_KEY not in facts_keys                                 # 全景页不显示映射行


def test_gate3_acceptance_signback_starts_countdown(team):
    code, c, _ = team
    _auth(code)
    signed = clock.today() - timedelta(days=5)
    assert _proof(c, code, _signed_page(), signed_on=signed.isoformat()).status_code == 201
    g3 = _gate(c.get(_url(code)).json(), "3")
    assert g3["status"] == "ready" and g3["checks"][0]["met"]
    r = c.post(_url(code, "/3/release"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert _gate(body, "3")["status"] == "passed" and body["accepted_on"] == signed.isoformat()
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert p.accepted_on == signed
        assert p.deletion_due_on == retention.add_months(signed, p.retention_months)
    t = c.get(f"/api/projects/{code}/acceptance-check").json()
    assert t["gate"]["id"] == "3" and t["gate"]["status"] == "passed" and "disposal_signed" not in t["gate"]


def test_gates_member_only(team):
    code, _, _ = team
    other = logged_in_client(app, create_user(("consultant",), {}))
    try:
        assert other.get(_url(code)).status_code == 404
        assert other.post(_url(code, "/1/release")).status_code == 404
        assert other.put(_url(code, "/map"), json={"entry": "a-0", "revision": 0}).status_code == 404
    finally:
        other.__exit__(None, None, None)


def test_auto_gate_rules():
    assert gates.auto_gate("acceptance", "阶段验收：方案评审通过") == "opt-n4"
    assert gates.auto_gate("payment", "预付款 30%") == "1"
    assert gates.auto_gate("payment", "其他款项") == ""
    assert gates.auto_gate("acceptance", "交付件齐全") == "3"


def test_release_does_not_clobber_snapshot_gate_rules(team):
    """#1963 e2e 全链：放行后快照 gates 不能被放行记录覆盖成 dict（曾致 D4 质量评审 AttributeError）。
    快照 gates 是产品门禁规则列表（products/config.py compose_codes），放行记录另存 gates.released。"""
    from app.project import configs, depth
    code, c, _ = team
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        before = list(configs.snapshot(db, p)["gates"])
        assert before and isinstance(before[0], dict)
        row = depth._row(db, p)
        depth._save(db, row, gates.KEY, {"1": {"at": "2026-01-01T00:00:00+00:00", "by": "t"}})
        db.commit()
        after = configs.snapshot(db, p)["gates"]
        assert isinstance(after, list) and len(after) == len(before) and after[0].get("id") == before[0].get("id")
