"""六期 A227（#1526）：变更登记册去人日——影响只记工期（天）与交付件增减；对照关口 0 锁定的合同要点基线看差异；
接受（范围内调整 / 正式变更签回）单事务回写全景对应字段、升范围基线版本、留修订；拒绝不动全景。

只用虚拟客户；知识预检打桩（不跑对账）。规则在 app/project/change_ledger.py。
"""
from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, ChangeOrder, ContractCard, Project, ProjectFact, ProjectFactRevision
from app.project import kb_precheck

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project
from .test_gate0 import _choose_all, _pre

PERIOD = "2027-01-04 至 2027-04-30"
DELIVS = "D1 范围确认单、D2 现状调研报告、D6 制度文件包"
ASK = "风险部提出增加数据安全考核办法"


@pytest.fixture()
def ledger(monkeypatch):
    monkeypatch.setattr(kb_precheck, "view", _pre(None))
    code = _new_project()
    pm = create_user(("consultant",), {code: "manager"})
    member = create_user(("consultant",), {code: "member"})
    outsider = create_user(("consultant",), {})
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add(ContractCard(project_id=p.id, version=1, basis_kind="contract", status="checked", created_by="pm",
                            fields={"scope": {"value": "总行数据中心", "state": "verified", "source": "合同第 3 条"},
                                    "period": {"value": PERIOD, "state": "verified", "source": "合同第 5 条"},
                                    "deliverables": {"value": DELIVS, "state": "verified", "source": "合同附件 1"}}))
        db.commit()
    with (logged_in_client(app, pm) as c, logged_in_client(app, member) as m,
          logged_in_client(app, outsider) as o):
        _choose_all(c, code)
        assert c.post(f"/api/projects/{code}/gate0/release").status_code == 200
        yield code, c, m, o


def _reg(c, code: str, **kw) -> Any:
    body = {"request": ASK, "kind": "extra", "origin": "方案取舍", "duration_days": 10, "commercial": True,
            "deliverables_add": ["数据安全考核办法"], "deliverables_remove": ["D2"], **kw}
    return c.post(f"/api/projects/{code}/change-orders", json=body)


def _decide(c, code: str, oid: int, decision: str) -> Any:
    return c.post(f"/api/projects/{code}/change-orders/{oid}/decide", json={"decision": decision})


def _fact(code: str, key: str) -> tuple[str, int]:
    with SessionLocal() as db:
        pid = db.scalar(select(Project.id).where(Project.code == code))
        row = db.scalar(select(ProjectFact).where(ProjectFact.project_id == pid, ProjectFact.key == key))
        return (row.value, row.revision) if row is not None else ("", 0)


def test_impact_only_duration_and_deliverables_no_mandays(ledger):
    code, _, m, _ = ledger
    r = _reg(m, code, days=6)                                          # 人日不再收：忽略
    assert r.status_code == 200, r.text
    o = r.json()
    assert o["impact"] == {"duration_days": 10, "deliverables": {"add": ["数据安全考核办法"], "remove": ["D2"]}}
    assert "days" not in o and "人日" not in o["baseline_check"]
    with SessionLocal() as db:
        row = db.get(ChangeOrder, o["id"])
        assert row.days is None and row.duration_days == 10
    assert _reg(m, code, kind="days", request="加 2 人日").status_code == 422       # 人日类型下线
    assert _reg(m, code, request="x", duration_days=1000).status_code == 422
    assert _reg(m, code, request="y", deliverables_add=["客户给了口令 password=Abc12345!"]).status_code == 422
    lst = m.get(f"/api/projects/{code}/change-orders").json()
    s = lst["summary"]
    assert s["duration_pending"] == 10 and s["contract_duration"] == 116 and "人日" not in s["conclusion"]
    assert "days_pending" not in s and "contract_days" not in s


def test_impact_compares_with_gate0_baseline(ledger):
    code, _, m, _ = ledger
    o = _reg(m, code).json()
    r = m.get(f"/api/projects/{code}/changes/{o['id']}/impact")
    assert r.status_code == 200, r.text
    imp = r.json()
    assert imp["locked"] is True and imp["baseline_version"] == 1
    rows = {x["key"]: x for x in imp["rows"]}
    assert set(rows) == {"schedule.period", "delivery.deliverables"}
    assert rows["schedule.period"]["baseline"] == PERIOD
    assert rows["schedule.period"]["after"] == "2027-01-04 至 2027-05-10" and rows["schedule.period"]["changed"]
    d = rows["delivery.deliverables"]
    assert d["baseline"] == DELIVS and d["after"] == "D1 范围确认单、D6 制度文件包、数据安全考核办法"
    assert d["add"] == ["数据安全考核办法"] and d["remove"] == ["D2 现状调研报告"]
    # 没有影响的条目：不动合同工期与交付件
    o2 = _reg(m, code, request="中期汇报改在周四", kind="time", duration_days=None, deliverables_add=[],
              deliverables_remove=[], commercial=False).json()
    imp2 = m.get(f"/api/projects/{code}/changes/{o2['id']}/impact").json()
    assert imp2["rows"] == [] and "不影响" in imp2["conclusion"]
    assert m.get(f"/api/projects/{code}/changes/999999/impact").status_code == 404


def test_accept_writes_back_facts_bumps_baseline_and_keeps_revisions(ledger):
    code, c, m, _ = ledger
    before_period = _fact(code, "schedule.period")
    o = _reg(m, code).json()
    assert _decide(c, code, o["id"], "formal").json()["status"] == "agreement"
    assert _fact(code, "schedule.period") == before_period                # 待客户签认：还不动全景
    r = _decide(c, code, o["id"], "agreement_signed")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "effective" and r.json()["baseline"] == 2
    value, rev = _fact(code, "schedule.period")
    assert value == "2027-01-04 至 2027-05-10" and rev == before_period[1] + 1
    assert _fact(code, "delivery.deliverables")[0] == "D1 范围确认单、D6 制度文件包、数据安全考核办法"
    revs = c.get(f"/api/projects/{code}/facts/schedule.period/revisions").json()
    assert revs[0]["value"] == "2027-01-04 至 2027-05-10" and revs[0]["source_type"] == "change"
    assert revs[0]["source_ref"] == o["reg_code"] and revs[1]["value"] == PERIOD
    lst = c.get(f"/api/projects/{code}/change-orders").json()
    assert lst["summary"]["baseline"] == 2 and lst["summary"]["duration_effective"] == 10
    # 关口 0 快照不变，仍可按修订号取回合同原值；对照接口显示基线版本已升
    base = {x["key"]: x for x in c.get(f"/api/projects/{code}/gate0").json()["released"]["baseline"]}
    assert base["schedule.period"]["value"] == PERIOD
    imp = c.get(f"/api/projects/{code}/changes/{o['id']}/impact").json()
    rows = {x["key"]: x for x in imp["rows"]}
    assert imp["baseline_version"] == 2 and rows["schedule.period"]["current"] == "2027-01-04 至 2027-05-10"
    # 范围内调整（不超合同）同样回写并升版
    o2 = _reg(m, code, request="中期汇报后移 3 天", kind="time", duration_days=3, deliverables_add=[],
              deliverables_remove=[], commercial=False).json()
    assert _decide(c, code, o2["id"], "adjust").json()["baseline"] == 3
    assert _fact(code, "schedule.period")[0] == "2027-01-04 至 2027-05-13"


def test_reject_has_no_side_effects(ledger):
    code, c, m, _ = ledger
    o = _reg(m, code).json()
    with SessionLocal() as db:
        pid = db.scalar(select(Project.id).where(Project.code == code))
        n_rev = len(db.scalars(select(ProjectFactRevision).where(ProjectFactRevision.project_id == pid)).all())
    facts_before = (_fact(code, "schedule.period"), _fact(code, "delivery.deliverables"))
    r = _decide(c, code, o["id"], "reject")
    assert r.status_code == 200 and r.json()["status"] == "rejected" and r.json()["baseline"] is None
    assert (_fact(code, "schedule.period"), _fact(code, "delivery.deliverables")) == facts_before
    with SessionLocal() as db:
        assert len(db.scalars(select(ProjectFactRevision).where(ProjectFactRevision.project_id == pid)).all()) == n_rev
    assert c.get(f"/api/projects/{code}/change-orders").json()["summary"]["baseline"] == 1


def test_non_member_404(ledger):
    code, _, m, outsider = ledger
    o = _reg(m, code).json()
    assert outsider.get(f"/api/projects/{code}/changes/{o['id']}/impact").status_code == 404
    assert outsider.post(f"/api/projects/{code}/change-orders/{o['id']}/decide",
                         json={"decision": "reject"}).status_code == 404


def test_audit_has_no_raw_text(ledger):
    code, c, m, _ = ledger
    o = _reg(m, code).json()
    _decide(c, code, o["id"], "formal")
    _decide(c, code, o["id"], "agreement_signed")
    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                 AuditLog.action.like("change_order.%"))).all()
        assert {a.action for a in logs} >= {"change_order.create", "change_order.decide", "change_order.writeback"}
        for a in logs:
            d = a.detail or ""
            for raw in ("考核", "方案取舍", "2027-05-10", "制度文件包", "现状调研"):
                assert raw not in d, (a.action, raw)
