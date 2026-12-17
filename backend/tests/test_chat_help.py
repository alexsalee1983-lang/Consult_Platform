"""六期 A85：顾问对话“为什么被拦”“我的待办”只读工具。

原因必须来自平台同一套判断（与 quality.sign / 批量签 / intake 同口径），只附解法与入口；我的待办与“我的任务”同一查询。
"""
import pytest
from sqlalchemy import func, select

from app.agents import chat_help, chat_tools, tools
from app.core.db import SessionLocal
from app.models import AuditLog, Project, User
from app.project import my_tasks as mt
from app.project import quality

from .conftest import create_user
from .test_permissions import _a79_project

AGENT = "consult-coordinator"


def _invoke(username: str, tool: str, project: str | None, args: dict | None = None) -> dict:
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == username))
        return tools.invoke(db, u, AGENT, tool, args or {}, project)


def test_offered_in_chat_as_read_tools():
    with SessionLocal() as db:
        got = chat_tools.available(db, AGENT)
    assert {"help.why_blocked", "help.my_tasks"} <= set(got)
    names = {s["function"]["name"] for s in chat_tools.schemas(got)}
    assert {"help_why_blocked", "help_my_tasks"} <= names
    assert chat_tools.DISPLAY["help.why_blocked"] == "为什么被拦"


def test_why_blocked_uses_platform_checks_and_gives_fix():
    c, username, code, sign_all = _a79_project(True)
    try:
        out = _invoke(username, "help.why_blocked", code, {"deliverable": "d1"})
        assert out["role"] == "项目经理" and [x["deliverable"] for x in out["deliverables"]] == ["D1"]
        item = out["deliverables"][0]
        with SessionLocal() as db:
            p = db.scalar(select(Project).where(Project.code == code))
            u = db.scalar(select(User).where(User.username == username))
            d1 = next(d for d in p.deliverables if d.code == "D1")
            same = quality.sign_checks(db, u, p, d1)
        assert item["blocked"] and [(r["kind"], r["reason"]) for r in item["reasons"]] == same
        assert item["reasons"][0]["kind"] == "gate1_missing" and item["reasons"][0]["fix"]
        assert item["link"] == f"/project/{code}/docs?d=D1"   # 独立交付件页下线，前端转所属工序页工作台
        kinds = {r["kind"] for x in out["other"] for r in x["reasons"]}
        assert {"data_refusal", "gate1_missing"} <= kinds
        sign_all()                                   # 授权登记后资料导入不再被拦（同 intake.data_refusal）
        out = _invoke(username, "help.why_blocked", code)
        assert "data_refusal" not in {r["kind"] for x in out["other"] for r in x["reasons"]}
        assert all(x["status"] != "signed" for x in out["deliverables"])
    finally:
        c.close()


def test_non_manager_told_who_can_sign():
    name, *_ = create_user(("consultant",), {"BANK-A": "member"})
    out = _invoke(name, "help.why_blocked", "BANK-A")
    assert out["role"] == "项目成员"
    for x in out["deliverables"]:
        assert x["reasons"][0]["kind"] == "not_manager" and "项目经理" in x["reasons"][0]["fix"]


def test_non_member_is_404_and_audited_without_content():
    name, *_ = create_user(("consultant",), {"MFG-C": "member"})
    with SessionLocal() as db:
        before = db.scalar(select(func.max(AuditLog.id))) or 0
    with pytest.raises(tools.ToolNotFound):
        _invoke(name, "help.why_blocked", "BANK-A", {"deliverable": "D3"})
    with SessionLocal() as db:
        row = db.scalar(select(AuditLog).where(AuditLog.id > before, AuditLog.action == "tool.call"))
        assert row.result == "blocked" and "D3" not in str(row.detail)


def test_my_tasks_same_query_as_my_tasks_page():
    name, *_ = create_user(("consultant",), {"BANK-A": "manager"})
    out = _invoke(name, "help.my_tasks", None, {"limit": 3})
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == name))
        s = mt.summary(db, u)
    assert out["pending"] == s["pending"] and out["link"] == "/my-tasks"
    assert [t["title"] for t in out["tasks"]] == [t.title for t in s["tasks"][:3]]
    assert out["shown"] == len(out["tasks"]) <= 3


# 结构守卫（A196 #1440 核对）：按源码文本断言是有意的（跨文件/跨语言契约），行为测试替代不了。
def test_fix_covers_every_sign_check_kind():
    import inspect
    import re

    kinds = set(re.findall(r'\("([a-z0-9_]+)", ', inspect.getsource(quality.sign_checks)))
    assert kinds and kinds <= set(chat_help.FIX)


def test_open_deletion_links_to_projects_deletions_tab(monkeypatch):
    """A193：旧 /deletions 地址下线，未结束删除申请的入口改到项目栏删除页签。"""
    from types import SimpleNamespace

    c, username, code, _ = _a79_project(True)
    try:
        from app.project import deletion
        monkeypatch.setattr(deletion, "open_request",
                            lambda db, pid: SimpleNamespace(status="pending", due_by="2026-12-31"))
        out = _invoke(username, "help.why_blocked", code)
        item = next(x for x in out["other"] if x["reasons"][0]["kind"] == "deletion_open")
        assert item["link"] == "/projects?tab=deletions"
        refusal = next(x for x in out["other"] if x["reasons"][0]["kind"] == "data_refusal")
        assert refusal["link"] == f"/project/{code}/n2-run?tab=collect&sub=docs"
    finally:
        c.close()
