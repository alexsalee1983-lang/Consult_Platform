"""六期 B48②：立项预检读健康度（⛔ 取舍卡，不拦立项）与顾问对话检索落空 / 命中 ⛔ 槽位自动进缺口池（同槽去重）。
只用虚拟客户与打桩的对账结果；缺口池（KbGap）走真实知识区表。"""
import json
import secrets
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core import clock
from app.agents import chat_tools, tools
from app.core.db import SessionLocal
from app.kb import chat_gaps
from app.main import app
from app.models import AuditLog, KbGap, Project, User
from app.project import kb_writable

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project


def _result(tag: str) -> dict:
    """D4 第 1 章 ⛔（依据条款缺 + 实践槽位“异议应答”缺）、第 2 章勉强（方法槽位“访谈提纲”勉强）、第 3 章可写。"""
    basis = {"slot": f"{tag}-basis", "layer": "依据", "state": "missing", "reasons": ["none"], "checkpoint": "X.1",
             "title": "依据", "clauses": [{"fw": f"FW-{tag}", "clause": "8.1", "state": "missing"}]}
    pit = {"slot": f"{tag}-pit", "layer": "实践", "state": "missing", "reasons": ["none"], "checkpoint": "X.2",
           "title": "客户异议应答经验"}
    mtd = {"slot": f"{tag}-mtd", "layer": "方法", "state": "weak", "reasons": ["untrusted"], "checkpoint": "X.3",
           "title": "现场访谈提纲"}
    ok = {"slot": f"{tag}-ok", "layer": "方法", "state": "ok", "reasons": [], "checkpoint": "X.4", "title": "可用模板"}

    def ch(key: str, status: str, title: str, slots: list[dict]) -> dict:
        return {"chapter": f"SOC.{key}", "title": title, "status": status, "slots": slots}
    return {"industry": "银行", "jurisdiction": "CN", "rate": 33, "chapter_list": [
        ch("D4.ch1", "blocked", "差距分析", [basis, pit, ok]), ch("D4.ch2", "weak", "调研安排", [mtd]),
        ch("D4.ch3", "writable", "总结", [ok])]}


@pytest.fixture
def stub(monkeypatch):
    tag = "b48" + secrets.token_hex(4)
    monkeypatch.setattr(kb_writable, "_run", lambda db, p, eng=None: ("SOC", _result(tag)))
    return tag


def _project(weeks: int = 8) -> str:
    code = _new_project()
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        p.total_weeks = weeks
        db.commit()
    return code


def _proj(db, code: str) -> Project:
    return db.scalar(select(Project).where(Project.code == code))


# ---------- ① 立项预检：近期可写率与 ⛔ 取舍卡 ----------

def test_tradeoff_card_when_blocked_with_expected_date(stub):
    code = _project(weeks=8)
    late = clock.today() + timedelta(weeks=12)
    with SessionLocal() as db:            # 缺口池里已有排期：⛔ 章的实践缺口预计 12 周后补齐（比本项目需要日期晚）
        db.add(KbGap(gap_key=f"slot:SOC:{stub}-pit", kinds={"business": 1}, events=["rec-x"], need_by=late))
        db.commit()
    with logged_in_client(app, create_user(("consultant",), {code: "member"})) as c:
        j = c.get(f"/api/projects/{code}/kb-precheck").json()
    assert j["writable_rate"] == 33
    t = j["tradeoff"]
    assert t["blocked"] == 1 and t["chapters"] == ["SOC.D4.ch1"]
    assert t["expected_by"] == late.isoformat()          # 复用缺口池已排的日期，取 ⛔ 章相关缺口里最晚的
    assert t["undated"] == 1                             # 依据缺口还没排期
    assert t["late"] is True                             # 预计补齐晚于本项目需要日期
    assert [o["key"] for o in t["options"]] == ["wait", "go"]
    assert "不拦立项" in t["note"] and (t["to"], t["cc"]) == ("业务负责人", "项目经理")   # B78：抄送项目经理
    assert "⛔" not in json.dumps(t, ensure_ascii=False)
    assert not any(w in json.dumps(t, ensure_ascii=False) for w in ("测评结论", "认证结论", "密评结论"))


def test_no_tradeoff_without_blocked(monkeypatch):
    r = _result("b48none")
    r["chapter_list"] = r["chapter_list"][1:]
    monkeypatch.setattr(kb_writable, "_run", lambda db, p, eng=None: ("SOC", r))
    code = _project()
    with logged_in_client(app, create_user(("consultant",), {code: "member"})) as c:
        j = c.get(f"/api/projects/{code}/kb-precheck").json()
    assert j["tradeoff"] is None and j["writable_rate"] == 33


# ---------- ② 顾问对话：检索落空 / 命中 ⛔ 槽位进缺口池 ----------

def test_search_miss_records_matching_slot_once(stub):
    code = _project()
    key = f"slot:SOC:{stub}-pit"
    with SessionLocal() as db:
        p = _proj(db, code)
        n = chat_gaps.note(db, p, "kb.search", {"query": "客户提出异议怎么应答"}, {"items": []}, actor="u1")
        assert n == 1
        again = chat_gaps.note(db, p, "kb.search", {"query": "异议应答有什么经验"}, {"items": []}, actor="u1")
        assert again == 0                                   # 同项目同槽只算一次
        hit = chat_gaps.note(db, p, "kb.search", {"query": "异议应答"}, {"items": [{"doc_id": "KB-1"}]}, actor="u1")
        assert hit == 0                                     # 检索到了不记
        none = chat_gaps.note(db, p, "kb.search", {"query": "天气"}, {"items": []}, actor="u1")
        assert none == 0                                    # 对不上槽位的不记（不存原文，没有键可记）
    with SessionLocal() as db:
        g = db.scalar(select(KbGap).where(KbGap.gap_key == key))
        assert g is not None and g.status == "open" and g.kinds == {"chat": 1} and g.need == "实践"
        assert len(g.events) == 1 and g.events[0].startswith("chat-") and code not in g.events[0]
        logs = list(db.scalars(select(AuditLog).where(AuditLog.action == "kb.chat_gap").order_by(AuditLog.id)))
        assert logs and json.loads(logs[-1].detail).get("gaps") is not None
        assert all("异议" not in (x.detail or "") for x in logs)      # 审计不记原文


def test_basis_miss_records_framework(stub):
    code = _project()
    with SessionLocal() as db:
        n = chat_gaps.note(db, _proj(db, code), "basis.lookup", {"query": "第 8.1 条", "ref_document": f"FW-{stub}"},
                           {"items": []}, actor="u1")
        assert n == 1
    with SessionLocal() as db:
        g = db.scalar(select(KbGap).where(KbGap.gap_key == f"FW-{stub}"))
        assert g is not None and "chat" in g.kinds


def test_help_gaps_records_blocked_chapter_slots_only(stub):
    code = _project()
    with SessionLocal() as db:
        n = chat_gaps.note(db, _proj(db, code), "help.gaps", {}, {"consultant": {"items": [{}]}}, actor="u1")
        assert n == 1                      # 只记 ⛔ 章的方法、实践槽位；勉强章、依据层不在这里记
    with SessionLocal() as db:
        assert db.scalar(select(KbGap).where(KbGap.gap_key == f"slot:SOC:{stub}-pit")) is not None
        assert db.scalar(select(KbGap).where(KbGap.gap_key == f"slot:SOC:{stub}-mtd")) is None


def test_runner_hooks_note_and_never_breaks_chat(stub, monkeypatch):
    code = _project()
    calls = []
    monkeypatch.setattr(tools, "invoke", lambda *a, **k: {"items": []})
    monkeypatch.setattr(chat_gaps, "note", lambda db, p, tool, args, result, actor="": calls.append((p.code, tool)) or 1)
    uname = create_user(("consultant",), {code: "member"})[0]
    with SessionLocal() as db:
        user_id = db.scalar(select(User.id).where(User.username == uname))
    run = chat_tools.runner(user_id, "consultant", code, [], [])
    assert run("kb_search", json.dumps({"query": "异议应答"})) == {"items": []}
    assert calls == [(code, "kb.search")]

    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(chat_gaps, "note", boom)
    assert run("kb_search", json.dumps({"query": "异议应答"})) == {"items": []}     # 记缺口出错不影响对话
