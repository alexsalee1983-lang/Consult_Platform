"""六期 #1485：写升版候选 baseline.propose（配置区 config）。

- 只写候选、不生效：调用后出一张待业务负责人审批的卡，模板 / 产品基线不变；批准也只记“采纳”，不自动改模板。
- 硬规则：交付侧 Agent 不能写配置区（改授权表也绕不过）；知识侧可写；越区调用被拒并审计，审计不含原文。
- 调用人须是知识专家或知识管理员；草稿过机密级检测；同一目标、同一草稿重复提交不重复出卡。
"""
import json
import uuid

import pytest
from sqlalchemy import delete, select

from app.agents import tools
from app.core.db import SessionLocal
from app.models import AgentToolGrant, AuditLog, User
from app.services import owner_gate, rule_set

from .conftest import create_user


def _user(*roles: str) -> User:
    name, *_ = create_user(roles)
    with SessionLocal() as db:
        return db.scalar(select(User).where(User.username == name))


def _invoke(user: User, agent: str, args: dict) -> dict:
    with SessionLocal() as db:
        return tools.invoke(db, db.merge(user), agent, "baseline.propose", args, None)


def _args(**kw: str) -> dict:
    return {"target": "SOC-BASE", "trigger": "依据变了", "kind": "报告段落",
            "draft": f"［客户名称］应建立值守交接记录〔KB-900301 v2〕{uuid.uuid4().hex[:6]}", **kw}


def test_hard_rule_config_zone():
    assert tools.violates_hard_rule("knowledge", "config", "write") is None
    assert "配置区" in (tools.violates_hard_rule("delivery", "config", "write") or "")


def test_propose_creates_pending_candidate_only():
    expert, lead = _user("knowledge_expert"), _user("project_lead")
    r = _invoke(expert, "kb-builder", _args())
    assert r["proposed"] is True and r["status"] == "pending" and r["effective"] is False
    with SessionLocal() as db:
        cards = [c for c in rule_set.pending_cards(db) if c["id"] == r["candidate_id"]]
        assert cards and cards[0]["kind"] == "template" and cards[0]["requested_by"] == expert.username
        with pytest.raises(owner_gate.GateError) as e:                 # 发起人不能批自己的
            owner_gate.decide(db, expert.username, r["candidate_id"], True)
        assert e.value.status == 403
        v = owner_gate.decide(db, lead.username, r["candidate_id"], True)
        assert v.status == "applied"
        row = db.scalar(select(AuditLog).where(AuditLog.action == "template.candidate_accept")
                        .order_by(AuditLog.id.desc()).limit(1))
        assert row is not None and "值守交接" not in row.detail


def test_same_draft_not_duplicated():
    expert = _user("knowledge_admin")
    a = _args()
    first = _invoke(expert, "kb-builder", a)
    again = _invoke(expert, "kb-builder", a)
    assert again["proposed"] is False and again["candidate_id"] == first["candidate_id"]


@pytest.mark.parametrize("bad", [
    {"trigger": "项目里改过"},          # 程序汇集的类别不由 Agent 起草
    {"kind": "随便"},
    {"target": ""},
    {"draft": ""},
    {"draft": "管理口令 Abc@12345"},    # 机密级
])
def test_bad_args_rejected(bad):
    expert = _user("knowledge_expert")
    with pytest.raises(tools.ToolError) as e:
        _invoke(expert, "kb-builder", _args(**bad))
    assert e.value.status == 422


def test_non_knowledge_user_403():
    with pytest.raises(tools.ToolError) as e:
        _invoke(_user("consultant"), "kb-builder", _args())
    assert e.value.status == 403 and not isinstance(e.value, tools.ToolDenied)


def test_delivery_agent_denied_even_if_grant_tampered_and_audit_has_no_content():
    expert = _user("knowledge_expert")
    secret = "绝不进审计的升版草稿"
    with SessionLocal() as db:
        db.add(AgentToolGrant(agent_code="consult-coordinator", tool_code="baseline.propose", granted_by="tamper"))
        db.commit()
    try:
        with pytest.raises(tools.ToolDenied, match="配置区"):
            _invoke(expert, "consult-coordinator", _args(draft=secret))
    finally:
        with SessionLocal() as db:
            db.execute(delete(AgentToolGrant).where(AgentToolGrant.granted_by == "tamper"))
            db.commit()
    with SessionLocal() as db:
        row = db.scalar(select(AuditLog).where(AuditLog.action == "tool.call").order_by(AuditLog.id.desc()).limit(1))
    d = json.loads(row.detail)
    assert row.result == "blocked" and d["reason"] == "hard_rule" and d["tool"] == "baseline.propose"
    assert secret not in row.detail
