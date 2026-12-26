"""issue 1273（54-v4 MD.custom，#1232 延后项）：客户自定义方案提交前的 Agent 初评。只用虚拟客户。

- 方案与制度设计 Agent 经 agents/call.py 对照合同范围基线（已核对的合同要点卡）与现状，给出可行性、人日增减、
  工期影响、是否超出范围基线 / 需变更单和一句理由；不落库、不建表、不迁移。
- 方案先过机密级检测，命中拒收且不调 Agent；Agent 输出命中检测或不成形的，按“初评不可用”返回。
- 超出范围基线的结果带“记为变更”预填（变更说明、类型、工期、超合同），前端一键转变更登记。
- 审计只记卡号、长度、可行性、人日和是否超范围，不记方案原文。
"""
import pytest
from sqlalchemy import select

from app.agents import call
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, ContractCard, Project
from app.project import kb_writable
from app.project import tradeoffs as tr
from app.services import gateway

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project
from .test_gap_judgement import _seed
from .test_plan_a115 import _kb_result
from .test_tradeoffs_a129 import _cards, _url

PLAN = "集中管控，两家分行保留本地审批，过渡期 6 个月"


@pytest.fixture()
def proj(monkeypatch):
    monkeypatch.setattr(kb_writable, "_run", lambda db, p, eng=None: ("SOC", _kb_result()))
    code = _new_project()
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    _seed(code)
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add(ContractCard(project_id=p.id, version=1, basis_kind="contract", status="checked", created_by="pm",
                            fields={"scope": {"value": "总行及两家分行数据安全治理咨询（虚拟）", "state": "verified"},
                                    "exclusions": {"value": "不含技术平台建设", "state": "verified"},
                                    "deliverables": {"value": "D1～D8", "state": "verified"}}))
        db.commit()
    return code, member


def _fake(monkeypatch, out: dict | None, seen: list | None = None, fail: Exception | None = None) -> None:
    def fake(db, agent, message, **kw):
        assert agent == tr.AGENT and kw["project"] is not None and kw["parse"] is call.json_object
        assert "初评" in kw["extra"]
        if seen is not None:
            seen.append(message)
        if fail is not None:
            raise fail
        return call.Result(gateway.Completion(text="{}", model="m", demo=False), out, "v", "standard")
    monkeypatch.setattr(tr.call, "call", fake)


def _audits(code: str) -> list[AuditLog]:
    with SessionLocal() as db:
        return list(db.scalars(select(AuditLog).where(AuditLog.action == tr.ASSESS_ACTION,
                                                      AuditLog.project_code == code)))


def test_assess_in_scope(proj, monkeypatch):
    code, member = proj
    _, b, _ = _cards(code)
    seen: list[str] = []
    _fake(monkeypatch, {"feasible": "yes", "effort_days": 3, "duration_days": 0, "in_scope": True,
                        "reason": "分行审批沿用现有流程，过渡期在合同周期内"}, seen)
    r = member.post(_url(code, f"/{b}/custom-assess"), json={"text": PLAN})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["feasible"] == "yes" and v["effort_days"] == 3 and v["in_scope"] is True and v["need_change"] is False
    assert v["line"] == "可行；人日 +3，在合同范围内，不需变更单。"
    assert v["change"] is None
    msg = seen[0]                                     # 对照合同范围基线、现状（候选、约束）与方案本身
    assert "总行及两家分行数据安全治理咨询" in msg and "不含技术平台建设" in msg
    assert "分级与访问控制联动" in msg and "先管住三级以上" in msg and PLAN in msg
    logs = _audits(code)
    assert len(logs) == 1 and logs[0].result == "allowed"
    assert PLAN not in str(logs[0].detail) and "分行" not in str(logs[0].detail)


def test_assess_out_of_scope_prefills_change(proj, monkeypatch):
    code, member = proj
    _, b, _ = _cards(code)
    _fake(monkeypatch, {"feasible": "conditional", "effort_days": 12, "duration_days": 20, "in_scope": False,
                        "reason": "分行本地审批需另建流程，超出合同范围"})
    v = member.post(_url(code, f"/{b}/custom-assess"), json={"text": PLAN}).json()
    assert v["need_change"] is True and v["in_scope"] is False
    assert v["line"] == "有条件可行；人日 +12，超出合同范围基线，需记为变更（变更单）。"
    assert v["change"] == {"request": f"方向 2 自定义方案：{PLAN}", "kind": "scope", "duration_days": 20,
                           "commercial": True}


def test_assess_rejects_blank_long_and_secret(proj, monkeypatch):
    code, member = proj
    _, b, _ = _cards(code)
    seen: list[str] = []
    _fake(monkeypatch, {"feasible": "yes", "in_scope": True}, seen)
    assert member.post(_url(code, f"/{b}/custom-assess"), json={"text": "  "}).status_code == 422
    assert member.post(_url(code, f"/{b}/custom-assess"), json={"text": "x" * 201}).status_code == 422
    r = member.post(_url(code, f"/{b}/custom-assess"), json={"text": "管理口令 password=Abc12345!"})
    assert r.status_code == 422 and r.json()["detail"]["blocked"] is True
    assert seen == []                                  # 拒收的不调 Agent
    assert member.post(_url(code, "/999999/custom-assess"), json={"text": PLAN}).status_code == 404


def test_assess_unavailable(proj, monkeypatch):
    code, member = proj
    _, b, _ = _cards(code)
    _fake(monkeypatch, None, fail=call.OutputInvalid(gateway.Completion(text="x", model="m", demo=False)))
    r = member.post(_url(code, f"/{b}/custom-assess"), json={"text": PLAN})
    assert r.status_code == 503 and "初评暂时不可用" in r.json()["detail"]
    _fake(monkeypatch, {"feasible": "maybe", "in_scope": True})          # 不成形
    assert member.post(_url(code, f"/{b}/custom-assess"), json={"text": PLAN}).status_code == 503
    _fake(monkeypatch, {"feasible": "yes", "in_scope": True, "reason": "核心交换机 IP 10.1.2.3 口令 password=Abc12345!"})
    assert member.post(_url(code, f"/{b}/custom-assess"), json={"text": PLAN}).status_code == 503


def test_assess_non_member_404(proj, monkeypatch):
    code, _ = proj
    _, b, _ = _cards(code)
    _fake(monkeypatch, {"feasible": "yes", "in_scope": True})
    other = logged_in_client(app, create_user(("consultant",)))
    assert other.post(_url(code, f"/{b}/custom-assess"), json={"text": PLAN}).status_code == 404
