"""三期 C6-P：Agent 名册按 9 个（迁移 0045）、旧名兼容、采集机区硬规则。

旧名兼容的切换方式：C6 合并步骤停用旧代号后，调用方仍用旧代号的自动转到新代号；旧代号启用时照旧。
这里临时停用 consultant-lead 验证切换，测完恢复。
"""
import json
from contextlib import contextmanager

import pytest
from sqlalchemy import select

from app.agents import registry, roster, runtime, tools
from app.core.db import SessionLocal
from app.main import app
from app.models import Agent, AuditLog, Conversation, User

from .conftest import create_user, logged_in_client


@contextmanager
def _enabled(code: str, value: bool):
    """临时改启用状态，退出时恢复原值（C6① 起旧代号默认已停用）。"""
    with SessionLocal() as db:
        before = db.get(Agent, code).enabled
        db.get(Agent, code).enabled = value
        db.commit()
    try:
        yield
    finally:
        with SessionLocal() as db:
            db.get(Agent, code).enabled = before
            db.commit()


def _disabled(code: str):
    return _enabled(code, False)


def _member():
    cred = create_user(("consultant",), {"BANK-A": "member"})
    with SessionLocal() as db:
        return cred, db.scalar(select(User).where(User.username == cred[0]))


def test_nine_agents_registered_with_md_and_zone():
    assert len(roster.NINE) == 9 and len(set(roster.NINE_CODES)) == 9
    with SessionLocal() as db:
        for code, _name, side in roster.NINE:
            a = db.get(Agent, code)
            assert a is not None and a.enabled, code
            assert a.side == side, (code, a.side)
            assert registry.load(code) is not None, f"{code} 缺 md 或 name 不一致"


def test_aliases_point_into_nine_and_match_md_replaces():
    assert set(roster.ALIASES.values()) <= set(roster.NINE_CODES)
    assert not set(roster.ALIASES) & set(roster.NINE_CODES)
    with SessionLocal() as db:
        assert all(db.get(Agent, old) is not None for old in roster.ALIASES)   # 旧代号仍登记，已有对话可追溯
    for code in roster.NINE_CODES:
        for old in registry.load(code).replaces:
            assert roster.ALIASES.get(old) == code, f"{code}.md 写了 replaces {old}，名册里没有对应别名"
    assert set(registry.load("consult-coordinator").replaces) == {"consultant-lead", "delivery-pm"}
    assert not set(roster.TOOL_LAYER) & set(roster.ALIASES) and not set(roster.RESERVED) & set(roster.ALIASES)


def test_resolve_keeps_old_code_while_enabled():
    with SessionLocal() as db:
        assert roster.resolve(db, "policy-drafter") == "solution-policy-designer"    # C6② 收尾（0079）已停用
        assert roster.resolve(db, "solution-designer") == "solution-policy-designer"
        assert roster.resolve(db, "research-interview") == "research-interview"
        assert roster.resolve(db, "nope") == "nope"
    with _enabled("consultant-lead", True), SessionLocal() as db:
        assert roster.resolve(db, "consultant-lead") == "consultant-lead"      # 旧代号启用时不转
        assert roster.resolve(db, "delivery-pm") == "consult-coordinator"      # 只启用了一个旧代号
    with _disabled("consult-coordinator"), SessionLocal() as db:
        assert roster.resolve(db, "consultant-lead") == "consultant-lead"      # 新代号也不可用时不转，照旧报不可用


def test_retired_old_code_runs_as_new_agent_in_tools_and_conversation():
    cred, user = _member()
    with _disabled("consultant-lead"):
        with SessionLocal() as db:
            r = tools.invoke(db, db.merge(user), "consultant-lead", "project.read", {}, "BANK-A")
            assert r["project"]["code"] == "BANK-A"
            log = db.scalars(select(AuditLog).where(AuditLog.action == "tool.call", AuditLog.actor == user.username)
                             .order_by(AuditLog.id.desc())).first()
            detail = json.loads(log.detail)
            assert detail["agent"] == "consult-coordinator" and detail["alias_of"] == "consultant-lead"
            assert runtime.ready_doc(db, "consultant-lead").md_version == runtime.ready_doc(db, "consult-coordinator").md_version
        c = logged_in_client(app, cred)
        try:
            r = c.post("/api/projects/BANK-A/conversations", json={"agent_code": "consultant-lead"})
            assert r.status_code == 201 and r.json()["agent_code"] == "consult-coordinator"
            agents = {a["code"]: a for a in c.get("/api/agents").json()}
            assert "consultant-lead" not in agents and agents["consult-coordinator"]["ready"]
        finally:
            c.__exit__(None, None, None)
        with SessionLocal() as db:
            assert db.get(Conversation, r.json()["id"]).agent_code == "consult-coordinator"


def test_api_marks_old_codes_replaced_by():
    cred, _ = _member()
    c = logged_in_client(app, cred)
    try:
        agents = {a["code"]: a for a in c.get("/api/agents").json()}
    finally:
        c.__exit__(None, None, None)
    assert "consultant-lead" not in agents and "delivery-pm" not in agents      # C6① 旧代号已停用，不再列出
    assert "policy-drafter" not in agents and "solution-designer" not in agents   # C6② 收尾（0079）同样不再列出
    with _enabled("policy-drafter", True):
        c = logged_in_client(app, cred)
        try:
            old = {a["code"]: a for a in c.get("/api/agents").json()}["policy-drafter"]
        finally:
            c.__exit__(None, None, None)
    assert old["replaced_by"] == "solution-policy-designer"                       # 旧代号启用时标出由谁取代
    assert agents["consult-coordinator"]["replaced_by"] is None and agents["consult-coordinator"]["ready"]
    assert agents["kb-collector"]["side"] == "collector" and not agents["kb-collector"]["ready"]
    assert agents["kb-collector"]["tools"] == []


def test_collector_zone_reason_and_hard_rule():
    with SessionLocal() as db:
        info = {i.code: i for i in runtime.list_agents(db)}["kb-collector"]
    assert not info.ready and "采集机区" in info.reason
    for zone, access in (("none", "read"), ("knowledge", "read"), ("project", "read"), ("staging", "write")):
        assert tools.violates_hard_rule("collector", zone, access) == "采集机区 Agent 不能使用平台工具"
    assert tools.violates_hard_rule("something", "none", "read") == "Agent 所在区未登记"


def test_collector_blocked_even_if_grant_table_is_edited():
    from sqlalchemy import delete

    from app.models import AgentToolGrant

    _, user = _member()
    with SessionLocal() as db:
        db.add(AgentToolGrant(agent_code="kb-collector", tool_code="kb.search", granted_by="tamper"))
        db.commit()
    try:
        with SessionLocal() as db, pytest.raises(tools.ToolDenied, match="采集机区"):
            tools.invoke(db, db.merge(user), "kb-collector", "kb.search", {"query": "值班"})
    finally:
        with SessionLocal() as db:
            db.execute(delete(AgentToolGrant).where(AgentToolGrant.granted_by == "tamper"))
            db.commit()


def test_c6_first_step_old_codes_retired_by_migration():
    """C6① 收尾（负责人 2026-12-01 “现在做”）：迁移 0065 停用 consultant-lead、delivery-pm，调用自动转咨询协调；
    C6② 未登记 solution-policy-designer 前 policy-drafter 不停用。平台写死的项目经理调用直接用新代号。"""
    from app.project import contract_checks, form_import, intake
    with SessionLocal() as db:
        for old in ("consultant-lead", "delivery-pm"):
            assert db.get(Agent, old) is not None and not db.get(Agent, old).enabled, old
            assert roster.resolve(db, old) == "consult-coordinator"
        assert not db.get(Agent, "policy-drafter").enabled                        # C6② 收尾（0079）也已停用
    assert intake.AGENT == form_import.AGENT == contract_checks.AGENT == "consult-coordinator"


def test_c6_second_step_registered_by_migration():
    """五期 C6②（迁移 0066）：登记方案与制度设计 solution-policy-designer，授权取方案设计 + 制度起草的并集；
    名册第 4 位改为新代号，两个旧代号作别名。旧代号本迁移不停用（前后对比评测后经负责人确认另写迁移），照旧运行。"""
    from app.models import AgentToolGrant
    new = "solution-policy-designer"
    assert new in roster.NINE_CODES and "solution-designer" not in roster.NINE_CODES
    assert roster.ALIASES["solution-designer"] == roster.ALIASES["policy-drafter"] == new
    assert set(registry.load(new).replaces) == {"solution-designer", "policy-drafter"}
    with SessionLocal() as db:
        a = db.get(Agent, new)
        assert a is not None and a.enabled and a.side == "delivery"
        grants = set(db.scalars(select(AgentToolGrant.tool_code).where(AgentToolGrant.agent_code == new)))
        old = set(db.scalars(select(AgentToolGrant.tool_code).where(
            AgentToolGrant.agent_code.in_(("solution-designer", "policy-drafter")))))
        assert grants - {"help.why_blocked", "help.my_tasks", "help.guide", "help.gaps", "project.facts"} == old == {   # A85（0080）、A206（0107）只授权现役代号
            "kb.search", "basis.lookup", "project.read", "project.evidence", "confirm.create", "kb.mapping",
            "doc.generate"}
        for code in ("solution-designer", "policy-drafter"):
            assert not db.get(Agent, code).enabled and roster.resolve(db, code) == new   # 0079 停用后转新代号
        with _enabled("policy-drafter", True):
            assert roster.resolve(db, "policy-drafter") == "policy-drafter"


def test_c6_second_old_codes_retired_by_default():
    """C6② 收尾（迁移 0079，负责人 12-02 同意、#643 评测未退步）：旧代号停用但仍登记。"""
    with SessionLocal() as db:
        for old in ("solution-designer", "policy-drafter"):
            a = db.get(Agent, old)
            assert a is not None and not a.enabled, old


def test_product_configs_use_new_agent_codes():
    """六期 #1240（总成 G5）：产品配置与新产品脚手架里交付链各步写收敛后的代号，不再靠旧代号别名转过去。"""
    from pathlib import Path

    from app.products import scaffold

    root = Path(__file__).resolve().parents[2] / "products"
    texts = {p.name: p.read_text(encoding="utf-8") for p in root.glob("*.yaml")}
    assert {"dsm.yaml", "ire.yaml", "soc.yaml"} <= set(texts)
    texts["scaffold"] = Path(scaffold.__file__).read_text(encoding="utf-8")
    old = [(name, code) for name, t in texts.items() for code in roster.ALIASES if f"agent: {code}\n" in t]
    assert not old, old


def test_agent_names_match_roster():
    """六期 #1483（Agent 规划审视建议 2）：agents.name 与名册 NINE 一致（迁移 0105 改“报告与客户沟通”“知识建设与萃取”）。"""
    with SessionLocal() as db:
        got = {code: db.get(Agent, code).name for code in roster.NINE_CODES}
    assert got == {code: name for code, name, _ in roster.NINE}


def test_coordinator_dispatch_table_uses_roster_names():
    """咨询协调 md 第 2 步分派表的转交目标都写名册上的名称（handoff._targets 按名称匹配）。"""
    import re
    from pathlib import Path

    md = (Path(__file__).resolve().parents[2] / "agents" / "roles" / "consult-coordinator.md").read_text(encoding="utf-8")
    table = md.split("# 第 2 步", 1)[1].split("**分派规则**", 1)[0]
    targets = [m.group(1).strip() for m in re.finditer(r"^\|[^|]*\|\s*([^|]+?)\s*Agent\s*\|\s*转交\s*\|", table, re.M)]
    assert len(targets) >= 5, targets
    names = {n for _, n, _ in roster.NINE}
    assert set(targets) <= names, set(targets) - names
    rules = md.split("**分派规则**", 1)[1].split("# 第 3 步", 1)[0]
    for m in re.finditer(r"由(\S+?) Agent", rules):
        assert m.group(1) in names, m.group(1)
