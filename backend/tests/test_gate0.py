"""六期 工序 v2 4.6 / 5.7 / 6.1（#1502）：关口 0——缺口三去向、A/B/C 预分类、知识准备度红格、放行锁定合同要点基线。
只用虚拟客户；知识预检打桩（不跑对账）。"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, ContractCard, Project, ProjectFact
from app.project import depth, facts, gate0, kb_precheck

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project

LATE = {"blocked": 2, "chapters": ["SOC.D4.ch1", "SOC.D4.ch2"], "gaps": 2, "expected_by": "2027-09-01", "undated": 0,
        "late": True}


def _pre(tradeoff: dict | None):
    return lambda db, p, pre=None: {"tradeoff": tradeoff, "need_by": "2027-03-01", "chapters": [], "gaps": []}


@pytest.fixture()
def gate(monkeypatch):
    monkeypatch.setattr(kb_precheck, "view", _pre(None))
    code = _new_project()
    pm = create_user(("consultant",), {code: "manager"})
    member = create_user(("consultant",), {code: "member"})
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add(ContractCard(project_id=p.id, version=1, basis_kind="contract", status="checked", created_by="pm",
                            fields={"scope": {"value": "总行数据中心", "state": "verified", "source": "合同第 3 条"},
                                    "payments": {"value": "", "state": "clarify"}}))
        db.commit()
    with logged_in_client(app, pm) as c, logged_in_client(app, member) as m:
        yield code, c, m


def _choose_all(c, code: str) -> None:
    """把所有还没选去向的缺口都选“我来补”（只读维度合同没写明的也能选去向）。"""
    for x in c.get(f"/api/projects/{code}/gate0").json()["items"]:
        if x["kind"] == "gap" and not x["disposition"]:
            r = c.put(f"/api/projects/{code}/facts/{x['key']}", json={"status": "gap_self"}, headers={"If-Match": "0"})
            assert r.status_code == 200, (x["key"], r.text)


def test_gaps_need_disposition_and_na_needs_reason(gate):
    code, c, _ = gate
    g = c.get(f"/api/projects/{code}/gate0").json()
    assert g["ready"] is False and g["checks"][0]["met"] is False and g["checks"][1]["met"] is True
    gaps = {x["key"]: x for x in g["items"] if x["kind"] == "gap"}
    assert gaps["risks.risks"]["disposition"] == "" and gaps["risks.risks"]["class"] == "A"
    assert gaps["client.overview"]["class"] == "C"                     # 客户侧事实维度
    assert gaps["constraints.payments"]["disposition"] == "gap_client"  # 合同要点卡标“待澄清” = 问客户
    assert "release" not in g["allowed_actions"] and g["blocked_reason"]
    r = c.post(f"/api/projects/{code}/gate0/release")
    assert r.status_code == 422 and [u["key"] for u in r.json()["detail"]["unmet"]] == ["gaps"]
    # “不需要”必填理由；理由过机密级检测
    url = f"/api/projects/{code}/facts/risks.risks"
    assert c.put(url, json={"status": "gap_na"}, headers={"If-Match": "0"}).status_code == 422
    r = c.put(url, json={"status": "gap_na", "reason": "本项目不涉及"}, headers={"If-Match": "0"})
    assert r.status_code == 200 and r.json()["reason"] == "本项目不涉及" and r.json()["group"] == "confirmed"
    # 切回“问客户”：理由清掉，进启动材料待确认事项，C 类
    r = c.put(url, json={"status": "gap_client"}, headers={"If-Match": "1"})
    assert r.status_code == 200 and r.json()["reason"] == "" and r.json()["group"] == "gap"
    g = c.get(f"/api/projects/{code}/gate0").json()
    assert "risks.risks" in [x["key"] for x in g["asks"]]
    assert "risks.risks" in [x["key"] for x in g["kickoff"]["confirm"]]
    # 只读维度：合同写明的不能选去向，没写明的可以
    assert c.put(f"/api/projects/{code}/facts/scope.scope", json={"status": "gap_self"},
                 headers={"If-Match": "0"}).status_code == 422
    assert c.put(f"/api/projects/{code}/facts/scope.exclusions", json={"status": "gap_self"},
                 headers={"If-Match": "0"}).status_code == 200


def test_classify_rules():
    assert gate0.classify({"value": "x", "source_type": "contract", "status": "pending"}, True) == "B"
    assert gate0.classify({"value": "", "source_type": "", "status": "gap"}, True) == "C"
    assert gate0.classify({"value": "", "source_type": "", "status": "gap_client"}, False) == "C"
    assert gate0.classify({"value": "", "source_type": "consultant", "status": "gap"}, False) == "A"


def test_knowledge_red_cells_block_unless_lead_decided(gate, monkeypatch):
    code, c, _ = gate
    _choose_all(c, code)
    monkeypatch.setattr(kb_precheck, "view", _pre(LATE))
    g = c.get(f"/api/projects/{code}/gate0").json()
    assert g["checks"][0]["met"] is True and g["checks"][1]["met"] is False and "晚于" in g["checks"][1]["detail"]
    r = c.post(f"/api/projects/{code}/gate0/release")
    assert r.status_code == 422 and [u["key"] for u in r.json()["detail"]["unmet"]] == ["knowledge"]
    # 补齐日期未排也算来不及
    monkeypatch.setattr(kb_precheck, "view", _pre({**LATE, "late": False, "expected_by": None}))
    assert c.get(f"/api/projects/{code}/gate0").json()["checks"][1]["met"] is False
    # 业务负责人已在取舍卡上拍板 → 满足
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        depth._save(db, depth._row(db, p), "kb_tradeoff", {**depth.tradeoff_state(db, p), "state": "decided",
                                                            "choice": "go", "by": "lead"})
        db.commit()
    g = c.get(f"/api/projects/{code}/gate0").json()
    assert g["ready"] is True and "拍板" in g["checks"][1]["detail"] and g["allowed_actions"] == ["release"]


def test_release_locks_baseline_snapshot(gate):
    code, c, m = gate
    _choose_all(c, code)
    # 只有项目经理能放行
    assert "release" not in m.get(f"/api/projects/{code}/gate0").json()["allowed_actions"]
    assert m.post(f"/api/projects/{code}/gate0/release").status_code == 403
    r = c.post(f"/api/projects/{code}/gate0/release")
    assert r.status_code == 200, r.text
    rel = r.json()["released"]
    base = {x["key"]: x for x in rel["baseline"]}
    assert rel["baseline_version"] == 1 and set(base) == {
        "scope.scope", "scope.exclusions", "scope.scale", "delivery.deliverables", "delivery.acceptance",
        "delivery.consult_tier", "schedule.period", "schedule.milestones"}       # 会议计划日期可填，不进基线
    assert base["scope.scope"]["value"] == "总行数据中心"
    assert c.post(f"/api/projects/{code}/gate0/release").status_code == 409
    # 放行后基线字段在全景里不能再改（连选去向也不行），改动走变更
    r = c.put(f"/api/projects/{code}/facts/scope.exclusions", json={"status": "gap_client"}, headers={"If-Match": "1"})
    assert r.status_code == 422 and "变更" in json.dumps(r.json(), ensure_ascii=False)
    # 快照不可变：即使全景行被（变更登记册）改写，快照仍按修订号取回放行时的值
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        row = db.scalar(select(ProjectFact).where(ProjectFact.project_id == p.id, ProjectFact.key == "scope.scope"))
        f = facts.field_of(p, "scope.scope")
        facts._write(db, db.merge(_actor()), p, f, row, "总行与分行", "confirmed", "change", "变更单 1")
        db.commit()
    base = {x["key"]: x for x in c.get(f"/api/projects/{code}/gate0").json()["released"]["baseline"]}
    assert base["scope.scope"]["value"] == "总行数据中心"
    with SessionLocal() as db:
        a = db.scalar(select(AuditLog).where(AuditLog.project_code == code, AuditLog.action == "project.gate0.release",
                                             AuditLog.result == "allowed"))
        assert a is not None and "总行" not in (a.detail or "")


def _actor():
    from app.models import User
    with SessionLocal() as db:
        return db.scalars(select(User)).first()


def test_non_member_404(gate):
    code, _, _ = gate
    with logged_in_client(app, create_user(("consultant",))) as o:
        assert o.get(f"/api/projects/{code}/gate0").status_code == 404
        assert o.post(f"/api/projects/{code}/gate0/release").status_code == 404
