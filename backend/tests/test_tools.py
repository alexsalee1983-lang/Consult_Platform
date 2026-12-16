"""Agent × 工具授权。对应 M1 验收“知识侧 Agent 读不到项目区”。

EXPECTED 是《架构设计》第五节授权表的独立抄写（不从迁移导入），迁移写错时这里会失败。
调整授权时：新迁移 + 改这里 + PR 里写明依据。
"""
import json
import uuid

import pytest
from sqlalchemy import delete, select

from app.agents import roster, tools
from app.core.db import SessionLocal
from app.main import app
from app.models import Agent, AgentToolGrant, AuditLog, Conversation, KbVersion, Project, Tool, User

from .conftest import create_user, logged_in_client

ALL_TOOLS = ["kb.search", "basis.lookup", "project.read", "doc.generate", "quality.check", "kb.stage_write",
             "project.evidence", "confirm.create", "agent.handoff", "kb.mapping", "deid.check",
             "help.why_blocked", "help.my_tasks", "help.guide", "help.gaps",
             "project.facts", "reflow.suggest", "import.match", "baseline.propose"]
#                      知识检索 依据查询 读项目区 文档生成 质量检查 写待入库区 查证据 发确认卡 转交 映射查询 去标识检查
# 查证据（M3，迁移 0017）与读项目区同列；发确认卡（M3，迁移 0019）授权全部 8 个交付侧 Agent（决策记录 2026-11-10）
# 转交（二期 C2，迁移 0033）只授权咨询师 Agent（决策记录 2026-11-14）
# 控制映射查询（二期 B3，迁移 0035）授权依据与差距分析、方案设计、制度起草和咨询师（docs/接口约定.md 第六节）
# 去标识检查（三期 C7，迁移 0048）只授权知识库建设 kb-builder（负责人 2026-11-23，#342）
# 咨询协调（三期 C6-P，迁移 0045）= 咨询师 + 项目交付管理的并集；知识采集在采集机区，不授权任何平台工具
# 为什么被拦、我的待办（六期 A85，迁移 0080）、查缺口（六期 A87，迁移 0082）：顾问对话只读工具，授权现役交付侧 Agent，已停用旧代号不另授权
# 平台帮助（六期 A86，迁移 0081）：与我的待办同授权
# 写升版候选（六期 #1485，迁移 0106）：配置区，只授权知识建设与萃取 kb-builder
# 方案与制度设计（五期 C6②，迁移 0066）= 方案设计 + 制度起草的并集，不新增写入类工具
# 读项目全景、建议回流去向、导入归类（六期 A206 #1492，迁移 0107）：只读 / 只出建议；全景授权现役 6 个交付侧 Agent，
# 回流去向授权咨询协调、调研访谈、报告与客户沟通，导入归类授权咨询协调、调研访谈（运行时再按件型分，见 test_import_match_*）
EXPECTED = {
    "consultant-lead":    (1, 0, 1, 0, 0, 0, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0),
    "delivery-pm":        (1, 0, 1, 1, 0, 0, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
    "research-interview": (1, 0, 1, 1, 0, 0, 1, 1, 0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 0),
    "compliance-basis":   (1, 1, 1, 0, 0, 0, 1, 1, 0, 1, 0, 1, 1, 1, 1, 1, 0, 0, 0),
    "solution-designer":  (1, 1, 1, 0, 0, 0, 1, 1, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0),
    "policy-drafter":     (1, 1, 1, 1, 0, 0, 1, 1, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0),
    "report-writer":      (1, 0, 1, 1, 0, 0, 1, 1, 0, 0, 0, 1, 1, 1, 1, 1, 1, 0, 0),
    "qa-reviewer":        (1, 1, 1, 0, 1, 0, 1, 1, 0, 0, 0, 1, 1, 1, 1, 1, 0, 0, 0),
    "kb-builder":         (1, 1, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 1),
    "sanitizer":          (0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),   # 六期 #1490（迁移 0108）：去标识工具内的模型复查，只经 call.call，收回 kb.stage_write
    "kb-reviewer":        (0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),   # 二期 B11（迁移 0036）：平台直接交材料，不授权工具
    "consult-coordinator": (1, 0, 1, 1, 0, 0, 1, 1, 1, 1, 0, 1, 1, 1, 1, 1, 1, 1, 0),
    "solution-policy-designer": (1, 1, 1, 1, 0, 0, 1, 1, 0, 1, 0, 1, 1, 1, 1, 1, 0, 0, 0),
    "kb-collector":       (0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
}
# 授权矩阵测试里每个工具的调用参数；发确认卡发到严格档 GRID-B（避免改变 BANK-A 演示数据的待确认数）
MATRIX_CALLS = {"kb.mapping": ("BANK-A", {"source": "ISO 27001"}),
                "confirm.create": ("GRID-B", {"kind": "证据不足", "title": "授权矩阵测试卡"}),
                "agent.handoff": ("GRID-B", lambda user, agent: {"from_conversation": _lead_conversation(user, "GRID-B", agent),
                                                          "target": "research-interview",
                                                          "brief": "【交接】目标 Agent：调研访谈 ｜ 任务：授权矩阵测试"}),
                "import.match": ("BANK-A", lambda user, agent: {
                    "kind": "访谈" if roster.canonical(agent) == "research-interview" else "会议记录",
                    "text": "授权矩阵测试：启动会纪要"})}
KNOWLEDGE_SIDE = {"kb-builder", "sanitizer", "kb-reviewer", "kb-collector"}   # 含采集机区，同样读不到项目区


@pytest.fixture(scope="module")
def member():
    """顾问，BANK-A（标准档）和 GRID-B（严格档）的成员。"""
    name, *_ = create_user(("consultant",), {"BANK-A": "member", "GRID-B": "member"})
    with SessionLocal() as db:
        return db.scalar(select(User).where(User.username == name))


def _lead_conversation(user, project: str, agent: str = "consultant-lead") -> int:
    """用户在项目里与有转交授权的 Agent（咨询师、咨询协调）的一个对话（转交的来源）。"""
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == project))
        c = Conversation(project_id=p.id, user_id=user.id, agent_code=agent, title="", prompt_version="t")
        db.add(c)
        db.commit()
        return c.id


RETIRED = ("consultant-lead", "delivery-pm",   # 五期 C6① 收尾（迁移 0065）已停用，调用按咨询协调的授权运行
           "solution-designer", "policy-drafter")   # C6② 收尾（迁移 0079）已停用，按方案与制度设计的授权运行


def _invoke(user, agent, tool, project="BANK-A", args=None):
    with SessionLocal() as db:
        return tools.invoke(db, db.merge(user), agent, tool, args or {"text": "问题", "query": "问题"}, project)


@pytest.mark.parametrize("agent", list(EXPECTED))
def test_grant_matrix(member, agent):
    flags = EXPECTED[roster.canonical(agent) if agent in RETIRED else agent]   # 授权行仍按原表登记（下一个测试核对）
    for tool, allowed in zip(ALL_TOOLS, flags):
        project, args = MATRIX_CALLS.get(tool, ("BANK-A", None))
        args = args(member, agent) if callable(args) else args
        if allowed and tool == "baseline.propose":   # #1485：授权放行后由业务规则拦顾问（非知识用户 403）
            with pytest.raises(tools.ToolError) as e:
                _invoke(member, agent, tool, None, {"target": "SOC-BASE", "trigger": "依据变了", "kind": "报告段落",
                                                   "draft": "通用段落"})
            assert not isinstance(e.value, tools.ToolDenied) and e.value.status == 403, f"{agent} 应能用 {tool}"
        elif allowed and tool == "kb.stage_write":   # G3：授权放行后由业务规则拦顾问（非知识用户 403，但不是 ToolDenied）
            with pytest.raises(tools.ToolError) as e:
                _invoke(member, agent, tool, project, {"entry": STAGE_ENTRY.format(key="st-matrix", src="public")})
            assert not isinstance(e.value, tools.ToolDenied), f"{agent} 应能用 {tool}"
        elif allowed:
            assert isinstance(_invoke(member, agent, tool, project, args), dict), f"{agent} 应能用 {tool}"
        else:
            with pytest.raises(tools.ToolDenied):
                _invoke(member, agent, tool, project, args)


def test_registered_grants_equal_expected():
    with SessionLocal() as db:
        got = {(g.agent_code, g.tool_code) for g in db.scalars(select(AgentToolGrant))}
    want = {(a, t) for a, flags in EXPECTED.items() for t, f in zip(ALL_TOOLS, flags) if f}
    assert got == want


@pytest.mark.parametrize("agent", sorted(KNOWLEDGE_SIDE))
def test_knowledge_agents_cannot_read_project_area(member, agent):
    for tool in ("project.read", "project.evidence", "help.why_blocked", "help.my_tasks", "help.guide", "help.gaps",
                 "project.facts", "reflow.suggest", "import.match"):
        with pytest.raises(tools.ToolDenied):
            _invoke(member, agent, tool)


def test_hard_rule_holds_even_if_grant_table_is_edited(member):
    """有人直接往授权表里加了“知识库建设 → 读项目区”“咨询师 → 写待入库区”，调用仍被拒绝。"""
    with SessionLocal() as db:
        db.add_all([AgentToolGrant(agent_code="kb-builder", tool_code="project.read", granted_by="tamper"),
                    AgentToolGrant(agent_code="consult-coordinator", tool_code="kb.stage_write", granted_by="tamper")])
        db.commit()
    try:
        with pytest.raises(tools.ToolDenied, match="项目区"):
            _invoke(member, "kb-builder", "project.read")
        with pytest.raises(tools.ToolDenied, match="知识区"):
            _invoke(member, "consult-coordinator", "kb.stage_write")
    finally:
        with SessionLocal() as db:
            db.execute(delete(AgentToolGrant).where(AgentToolGrant.granted_by == "tamper"))
            db.commit()


def test_seeded_registry_respects_hard_rules():
    with SessionLocal() as db:
        for g in db.scalars(select(AgentToolGrant)):
            a, t = db.get(Agent, g.agent_code), db.get(Tool, g.tool_code)
            assert tools.violates_hard_rule(a.side, t.zone, t.access) is None, (a.code, t.code)


def test_reserved_agents_are_disabled(member):
    for agent in ("coach", "presales"):
        with pytest.raises(tools.ToolNotFound):
            _invoke(member, agent, "kb.search")


def test_unknown_agent_and_tool(member):
    with pytest.raises(tools.ToolNotFound):
        _invoke(member, "nobody", "kb.search")
    with pytest.raises(tools.ToolNotFound):
        _invoke(member, "consultant-lead", "db.drop")


def test_project_tools_follow_project_membership(member):
    with pytest.raises(tools.ToolNotFound):
        _invoke(member, "consultant-lead", "project.read", project="MFG-C")   # 不是成员
    with pytest.raises(tools.ToolNotFound):
        _invoke(member, "consultant-lead", "project.read", project="NOPE")
    with pytest.raises(tools.ToolError):
        _invoke(member, "consultant-lead", "project.read", project=None)


def test_project_read_standard_vs_strict(member):
    std = _invoke(member, "consultant-lead", "project.read", project="BANK-A")
    assert std["project"]["code"] == "BANK-A" and len(std["deliverables"]) == 8
    strict = _invoke(member, "consultant-lead", "project.read", project="GRID-B")
    assert strict["project"]["tier"] == "strict" and "deliverables" not in strict and "摘要卡" in strict["note"]


def test_quality_check_tool(member):
    r = _invoke(member, "qa-reviewer", "quality.check", args={"text": "交付件里写了管理口令：Abc@12345"})
    assert r["blocked"] and any(f["kind"] == "credential" for f in r["findings"])


def test_deid_check_tool(member):
    """三期 C7：去标识检查只检查不改数据；机密级五类命中一律退回，输出不含原文。"""
    from .test_kb_deid_check import FAKE_CLOUD_KEY, GUARD_SAMPLES
    for name, text in GUARD_SAMPLES.items():
        r = _invoke(member, "kb-builder", "deid.check", project=None, args={"text": text})
        assert (r["conclusion"], r["risk_level"]) == ("退回", "高"), name
        dumped = json.dumps(r, ensure_ascii=False)
        for secret in ("Xk9#mP2$vL7q", FAKE_CLOUD_KEY, "11010519491231002X", "13800138000", "MIIEow"):
            assert secret not in dumped
    r = _invoke(member, "kb-builder", "deid.check", project=None, args={"text": "江南农商行的告警分级，请王经理负责。"})
    assert r["conclusion"] == "有条件通过" and r["identifiers"].get("人名") == 1
    assert "江南" not in json.dumps(r, ensure_ascii=False) and "王经理" not in json.dumps(r, ensure_ascii=False)
    r = _invoke(member, "kb-builder", "deid.check", project=None, args={"text": "告警分级按影响范围分三级。"})
    assert r["conclusion"] == "通过"
    with pytest.raises(tools.ToolDenied):
        _invoke(member, "sanitizer", "deid.check", project=None, args={"text": "x"})


STAGE_ENTRY = ("---\nkey: {key}\ntitle: 示范暂存条目\nlayer: L2\ndomain: OPS\nproduct: SOC\ndoc_type: MTD\n"
               "stage: 设计\ncapabilities: [运营]\nsource_type: {src}\nsource_detail: 公开资料：示范\n---\n\n"
               "告警分级按影响范围分三级。\n")


def test_stage_write_writes_draft_only(member):
    """G3（#1239）：kb.stage_write 只写知识暂存区（草稿，不提交、不发布）；只收公开资料；调用人须是知识用户；
    交付侧 Agent 即使被篡改授权也写不了（test_hard_rule_beats_tampered_grant）。"""
    with pytest.raises(tools.ToolError) as e:                       # 顾问不是知识用户：不能代 Agent 写知识区
        _invoke(member, "kb-builder", "kb.stage_write", project=None,
                args={"entry": STAGE_ENTRY.format(key=f"st-{uuid.uuid4().hex[:8]}", src="public")})
    assert e.value.status == 403
    name, *_ = create_user(("knowledge_expert",))
    with SessionLocal() as db:
        expert = db.scalar(select(User).where(User.username == name))
    key = f"st-{uuid.uuid4().hex[:8]}"
    r = _invoke(expert, "kb-builder", "kb.stage_write", project=None,
                args={"entry": STAGE_ENTRY.format(key=key, src="public")})
    assert r["staged"] is True and r["action"] == "created" and r["status"] == "draft" and "placeholder" not in r
    with SessionLocal() as db:
        v = db.get(KbVersion, r["version_id"])
        assert v.status == "draft" and v.created_by == name and v.batch_key.startswith("A-kb-builder-")
    again = _invoke(expert, "kb-builder", "kb.stage_write", project=None,
                    args={"entry": STAGE_ENTRY.format(key=key, src="public")})
    assert again["staged"] is False and again["action"] == "skipped"         # 已有草稿：不覆盖
    for bad, status in (({"entry": STAGE_ENTRY.format(key=f"st-{uuid.uuid4().hex[:8]}", src="expert")}, 422),
                        ({"entry": "没有元数据头"}, 422), ({}, 422),
                        ({"entry": STAGE_ENTRY.format(key=f"st-{uuid.uuid4().hex[:8]}", src="public")
                          + "管理口令 Abc@12345"}, 422)):
        with pytest.raises(tools.ToolError) as e:
            _invoke(expert, "kb-builder", "kb.stage_write", project=None, args=bad)
        assert e.value.status == status


def test_placeholders_say_so(member):
    r = _invoke(member, "report-writer", "doc.generate")                    # 已是真实实现：不带参数返回交付件清单
    assert "placeholder" not in r and [d["deliverable"] for d in r["deliverables"]][:2] == ["D1", "D2"]


def test_kb_search_tool_is_real(member):
    r = _invoke(member, "consultant-lead", "kb.search", args={"query": "值班交接"})
    assert "placeholder" not in r and isinstance(r["items"], list)
    with pytest.raises(tools.ToolError):
        _invoke(member, "consultant-lead", "kb.search", args={"query": ""})          # 空检索词
    with pytest.raises(tools.ToolError):
        _invoke(member, "consultant-lead", "kb.search", args={"query": "口令 Abc@12345"})   # 机密级
    assert isinstance(_invoke(member, "consultant-lead", "kb.search", args={"query": "值班", "limit": "3"})["items"], list)
    for bad in ("abc", 1.5, True, [3]):                                          # 不是整数：422，不能 500
        with pytest.raises(tools.ToolError) as e:
            _invoke(member, "consultant-lead", "kb.search", args={"query": "值班", "limit": bad})
        assert e.value.status == 422


def test_tool_calls_are_audited_without_content(member):
    secret = "绝不进审计的内容"
    with pytest.raises(tools.ToolDenied):
        _invoke(member, "kb-builder", "project.read", args={"text": secret})
    _invoke(member, "qa-reviewer", "quality.check", args={"text": secret})
    with SessionLocal() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.action == "tool.call").order_by(AuditLog.id.desc())
                          .limit(2)).all()
    allowed, blocked = rows
    assert blocked.result == "blocked" and json.loads(blocked.detail)["reason"] == "not_granted"
    assert allowed.result == "allowed" and json.loads(allowed.detail)["tool"] == "quality.check"
    assert all(secret not in r.detail for r in rows)


# ---- 接口 ----

def test_api_lists_agents_and_calls_tools():
    c = logged_in_client(app, create_user(("consultant",), {"BANK-A": "member"}))
    try:
        agents = {a["code"]: a for a in c.get("/api/agents").json()}
        assert set(agents) == set(EXPECTED) - set(RETIRED)
        assert agents["kb-builder"]["side"] == "knowledge" and "project.read" not in agents["kb-builder"]["tools"]
        ok = c.post("/api/agents/consultant-lead/tools/project.read", json={"project_code": "BANK-A"})
        assert ok.status_code == 200 and ok.json()["project"]["code"] == "BANK-A"
        denied = c.post("/api/agents/kb-builder/tools/project.read", json={"project_code": "BANK-A"})
        assert denied.status_code == 403
        assert c.post("/api/agents/consultant-lead/tools/project.read",
                      json={"project_code": "GRID-B"}).status_code == 404
    finally:
        c.__exit__(None, None, None)


def test_admin_sees_grant_matrix_read_only():
    c = logged_in_client(app, create_user(("sys_admin",)))
    try:
        rows = {r["agent"]: r for r in c.get("/api/admin/agent-grants").json()}
        assert rows["sanitizer"]["tools"] == [] and rows["coach"]["enabled"] is False
        assert c.post("/api/agents/consultant-lead/tools/kb.search", json={}).status_code == 403
    finally:
        c.__exit__(None, None, None)


# ---- 六期 A206（#1492）：读项目全景、建议回流去向、导入归类（只读 / 只出建议，不写库） ----

def test_project_facts_standard_vs_strict(member):
    std = _invoke(member, "consult-coordinator", "project.facts", project="BANK-A", args={})
    assert std["project"] == "BANK-A" and isinstance(std["facts"], list)
    assert all({"dimension", "key", "value", "status", "source"} <= set(f) for f in std["facts"])
    strict = _invoke(member, "consult-coordinator", "project.facts", project="GRID-B", args={})
    assert strict["facts"] == [] and "摘要卡" in strict["note"]


def _meeting(user, project="BANK-A"):
    from app.project import meetings

    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == project))
        m = meetings.open_meeting(db, db.merge(user), p, "kickoff")
        return m.id, {i.id: i for i in meetings.items(db, m)}


def test_reflow_suggest_uses_meeting_rules_and_writes_nothing(member):
    """建议去向与会后确认刷新同一张表（meetings._effects / TARGETS），工具只返回建议、不落事件。"""
    from app.models import MeetingEvent
    from app.project import meetings

    mid, rows = _meeting(member)
    with SessionLocal() as db:
        before = db.query(MeetingEvent).count()
    out = _invoke(member, "report-writer", "reflow.suggest", args={"meeting": mid})
    assert out["meeting"]["id"] == mid and "只出建议" in out["note"]
    by_id = {r["id"]: r for r in out["items"]}
    assert set(by_id) == set(rows)
    b = next(i for i in rows.values() if i.category == "B")
    assert by_id[b.id]["destinations"] == [meetings.TARGET_NAMES[t] for t in meetings.TARGETS["B"]]
    assert set(out["targets"]) == set(meetings.TARGET_NAMES.values())
    with SessionLocal() as db:
        assert db.query(MeetingEvent).count() == before
    # 不传会议号 = 本项目最近一次会议；别的项目的会议号当不存在
    assert _invoke(member, "consult-coordinator", "reflow.suggest", args={})["meeting"]["id"] == mid
    other, _ = _meeting(member, "GRID-B")
    with pytest.raises(tools.ToolNotFound):
        _invoke(member, "consult-coordinator", "reflow.suggest", args={"meeting": other})


def test_import_match_split_by_kind(member):
    """调研记录（问卷回填、访谈、观察）只归调研访谈判，签回件与会议记录只归咨询协调判（#1484 / #1492）。"""
    ok = _invoke(member, "consult-coordinator", "import.match",
                 args={"kind": "会议记录", "text": "启动会纪要：确认里程碑", "date": "2026-12-01"})
    assert ok["kind"] == "会议记录" and ok["target"] == "meeting" and isinstance(ok["candidates"], list)
    assert ok["confidence"] in ("高", "中", "低") and "不写" in ok["note"]
    assert _invoke(member, "research-interview", "import.match", args={"kind": "访谈", "text": "访谈记录"})["target"] \
        == "interview"
    for agent, kind in (("research-interview", "会议记录"), ("research-interview", "签回件"),
                        ("consult-coordinator", "访谈"), ("consult-coordinator", "问卷回填"),
                        ("consult-coordinator", "观察")):
        with pytest.raises(tools.ToolDenied):
            _invoke(member, agent, "import.match", args={"kind": kind, "text": "x"})
    with pytest.raises(tools.ToolError) as e:
        _invoke(member, "consult-coordinator", "import.match", args={"kind": "合同", "text": "x"})
    assert e.value.status == 422


def test_import_match_blocks_secret_and_audits_without_content(member):
    secret = "数据库口令 password=Abc12345!xyz"
    with pytest.raises(tools.ToolError) as e:
        _invoke(member, "consult-coordinator", "import.match", args={"kind": "会议记录", "text": secret})
    assert e.value.status == 422 and "Abc12345" not in json.dumps(e.value.detail, ensure_ascii=False)
    with pytest.raises(tools.ToolDenied):
        _invoke(member, "research-interview", "import.match", args={"kind": "签回件", "text": secret})
    with SessionLocal() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.action == "tool.call").order_by(AuditLog.id.desc())
                          .limit(2)).all()
    assert {json.loads(r.detail)["reason"] for r in rows} == {"kind_not_owned", "guard"}
    assert all("Abc12345" not in r.detail for r in rows)


def test_new_tools_registered_read_only_in_project_zone():
    with SessionLocal() as db:
        for code in ("project.facts", "reflow.suggest", "import.match"):
            t = db.get(Tool, code)
            assert t is not None and (t.zone, t.access) == ("project", "read"), code
