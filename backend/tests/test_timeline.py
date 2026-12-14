"""六期 A197（#1441）：项目与对象“动态”时间线 + Agent 产出统一标识。

- 自动推进写明规则名、原因、规则版本号；只读动作、被拒绝的、Agent 内部工具调用不上时间线；不外露 ip、哈希等 detail。
- 按交付件过滤、翻页不重不漏；成员可见、非成员 404（矩阵在 test_permissions）。
- 产出标识前后端一份字典：后端只出代码，frontend/src/outputMarks.json 的代码与后端一一对应。
"""
from __future__ import annotations

import json
import secrets
from pathlib import Path

import pytest

from app.core import audit, audit_names
from app.core.db import SessionLocal
from app.core.permissions import CONSULTANT
from app.main import app
from app.project import timeline

from .conftest import create_user, logged_in_client

MARKS_JSON = Path(__file__).resolve().parents[2] / "frontend/src/outputMarks.json"


@pytest.fixture(scope="module")
def client():
    c = logged_in_client(app, create_user(roles=(CONSULTANT,), projects={"BANK-A": "member"}))
    yield c
    c.__exit__(None, None, None)


def _obj() -> str:
    return "TL" + secrets.token_hex(3).upper()


def _rec(actor: str, action: str, result: str = "allowed", **detail) -> None:
    with SessionLocal() as db:
        audit.record(db, actor=actor, action=action, result=result, project_code="BANK-A", **detail)


def _get(client, obj: str, **params) -> dict:
    r = client.get("/api/projects/BANK-A/timeline", params={"deliverable": obj, **params})
    assert r.status_code == 200, r.text
    return r.json()


def test_auto_step_has_rule_reason_and_version(client):
    obj = _obj()
    _rec("platform", "quality.submit", deliverable=obj, trigger="auto:gate-passed", revision=2, body_sha="abc")
    _rec("platform", "project.phase_auto", deliverable=obj, trigger="stage_exit", rule_version="v3",
         from_phase="调研", to_phase="分析")
    newer, older = _get(client, obj)["items"]
    assert newer["auto"] and newer["actor"] == "平台" and newer["marks"] == {"source": "platform"}
    assert newer["rule"]["name"] == "阶段自动推进" and newer["rule"]["version"] == "v3"   # detail 里的版本优先
    assert newer["detail"] == {"deliverable": obj, "from_phase": "调研", "to_phase": "分析"}
    assert older["rule"] == {"code": "auto:gate-passed", **timeline.RULES["auto:gate-passed"]}
    assert older["rule"]["why"] and older["rule"]["version"] == "v1"
    assert older["object"] == obj and "body_sha" not in older["detail"] and "ip" not in older["detail"]


def test_auto_action_without_trigger_uses_action_rule(client):
    obj = _obj()
    _rec("platform", "confirmation.auto_resolve", deliverable=obj, confirmation_id=1, kind="方案取舍", sampled=False)
    (it,) = _get(client, obj)["items"]
    assert it["rule"]["name"] == "确认卡超上限按推荐处理" and it["auto"]


def test_human_and_agent_sources_and_display_name(client):
    obj = _obj()
    user, _, _ = create_user(roles=(CONSULTANT,), projects={"BANK-A": "member"})
    _rec(user, "deliverable.write", deliverable=obj, section=1, version=1, agent="delivery-writer")
    _rec(user, "deliverable.write", deliverable=obj, section=1, version=2, agent=None)
    human, agent = _get(client, obj)["items"]
    assert agent["marks"] == {"source": "agent"} and not agent["auto"] and agent["rule"] is None
    assert human["marks"] == {"source": "human"} and human["actor"] == user   # 测试账号显示名同用户名
    assert human["name"] == audit_names.name("deliverable.write")


def test_read_only_blocked_and_tool_calls_hidden(client):
    obj = _obj()
    _rec("u1", "tool.call", deliverable=obj)
    _rec("u1", "deliverable.export", deliverable=obj)
    _rec("u1", "project.stage_pack", deliverable=obj)
    _rec("u1", "deliverable.write", "blocked", deliverable=obj)
    _rec("u1", "deliverable.write", deliverable=obj)
    items = _get(client, obj)["items"]
    assert [i["action"] for i in items] == ["deliverable.write"]


def test_pages_chain_without_gaps(client):
    obj = _obj()
    for n in range(5):
        _rec("platform", "survey.auto_confirm", "ok", deliverable=obj, n=n)
    seen, before = [], None
    for _ in range(5):
        d = _get(client, obj, limit=2, **({"before": before} if before else {}))
        seen += [i["id"] for i in d["items"]]
        before = d["next_before"]
        if not before:
            break
    assert len(seen) == 5 == len(set(seen)) and seen == sorted(seen, reverse=True)


def test_project_level_and_bad_object(client):
    obj = _obj()
    _rec("platform", "project.phase_auto", deliverable=obj, trigger="stage_exit")
    d = client.get("/api/projects/BANK-A/timeline?limit=5").json()
    assert 0 < len(d["items"]) <= 5
    assert client.get("/api/projects/BANK-A/timeline?deliverable=D1%22x").status_code == 422


def test_budget_sql_and_size(client, count_sql):
    with count_sql() as stmts:
        r = client.get("/api/projects/BANK-A/timeline")
    assert r.status_code == 200
    assert len(r.content) <= 100_000
    print(f"timeline SQL {len(stmts)} 条、{len(r.content)} 字节")
    assert len(stmts) <= 20


def test_rules_registered():
    for key, r in timeline.RULES.items():
        assert {"name", "why", "version", "ref"} <= set(r), key
        if "." in key:   # 按动作名登记的规则，动作得有中文名
            assert key in audit_names.NAMES, key


def test_section_marks():
    full = {"counts": {"evidence": 1, "knowledge": 0, "inferred": 0}, "unresolved": []}
    assert timeline.section_marks("delivery-writer", full, False) == {
        "source": "agent", "basis": "cited", "confirm": "pending"}
    assert timeline.section_marks("delivery-writer", full, True)["confirm"] == "done"
    bad = {"counts": {"evidence": 1, "knowledge": 0, "inferred": 2}, "unresolved": ["I-99"]}
    assert timeline.section_marks("", bad, False) == {"source": "human", "basis": "missing"}
    assert timeline.section_marks("", {"counts": {"inferred": 3}}, False)["basis"] == "missing"


def test_marks_dictionary_matches_frontend():
    marks = json.loads(MARKS_JSON.read_text(encoding="utf-8"))
    assert {k: set(v) for k, v in marks.items()} == timeline.MARK_CODES
    for group in marks.values():
        for code, m in group.items():
            assert m["label"] and m["tone"].startswith("c-"), code
