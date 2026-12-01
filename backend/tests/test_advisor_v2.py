"""五期 A63：顾问对话 v2——不选 Agent（平台按页路由）、落地卡确认后进归属地、对话不改交付件、严格档只用摘要卡与
公司知识库、无项目时公司知识问答（docs/交付链人机分工与页面.md 第八节）。只用虚拟数据。"""
import json

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, ChatLanding, Customization, Project
from app.project import deliverables as dsvc
from app.project import landing
from app.services import gateway

from .conftest import create_user, logged_in_client, sse
from .test_deliverables import _base, _new_project

BODY2 = "差距：缺少事件分级标准。\n\n整改建议：三个月内建立分级标准并组织演练。"


class _Model:
    def __init__(self):
        self.requests = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "deepseek-v4.1-flash"}]})
        body = json.loads(request.content)
        self.requests.append(body)
        if body.get("stream"):
            lines = ['data: {"choices": [{"delta": {"content": "草稿回复"}}]}', "data: [DONE]"]
            return httpx.Response(200, content="\n\n".join(lines).encode(), headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={"model": "m", "choices": [{"message": {"content": "按知识库回答"}}],
                                         "usage": {"prompt_tokens": 1, "completion_tokens": 1}})


@pytest.fixture()
def model(monkeypatch):
    m = _Model()
    monkeypatch.setattr(get_settings(), "llm_base_url", "http://model.internal/v1")
    gateway.set_transport(httpx.MockTransport(m.handler))
    yield m
    gateway.set_transport(None)


def _client(code: str):
    return logged_in_client(app, create_user(("consultant",), {code: "member"}))


@pytest.fixture()
def proj():
    code = _new_project()
    c = _client(code)
    assert c.put(f"{_base(code)}/outline", json={"titles": ["现状概述", "主要差距"]}).status_code == 200
    assert c.put(f"{_base(code)}/sections/2", json={"body": BODY2}).status_code == 201
    yield code, c
    c.__exit__(None, None, None)


def _say(c, code: str, message: str, page: str | None = None) -> tuple[int, dict]:
    conv = c.post(f"/api/projects/{code}/conversations", json={"page": page} if page else {})
    assert conv.status_code == 201, conv.text
    cid = conv.json()["id"]
    r = c.post(f"/api/conversations/{cid}/messages", json={"message": message, **({"page": page} if page else {})})
    assert r.status_code == 200, r.text
    return cid, dict(sse(r))["done"]


def test_detect_rules():
    assert landing.detect("客户说日志留存 6 个月就够了，我们建议 1 年，怎么回应？").kind == "objection"
    assert landing.detect("客户刚才电话说，所有报告里都不要出现外包商的名称").kind == "customization"
    d = landing.detect("把第 2 章的整改建议改成四要素表格", "输出 / D4 差距分析")
    assert (d.kind, d.deliverable_code, d.section_seq) == ("revision", "D4", 2)
    assert landing.detect("把这段改短") is None                       # 定不到交付件不出改稿卡
    assert landing.detect("现在项目卡在哪？").kind == "progress"
    assert landing.detect("夜间值守一般怎么安排？") is None


def test_no_agent_picker_platform_routes_by_page(proj, model):
    code, c = proj
    plain = c.post(f"/api/projects/{code}/conversations", json={}).json()
    assert plain["agent_code"] == "consult-coordinator"
    d4 = c.post(f"/api/projects/{code}/conversations", json={"page": "输出 / D4 差距分析"}).json()
    assert d4["agent_code"] == "compliance-basis"


def test_customization_lands_only_after_confirm_and_needs_pm(proj, model):
    code, c = proj
    cid, done = _say(c, code, "客户刚才电话说，所有报告里都不要出现外包商的名称")
    (card,) = done["landings"]
    assert card["kind"] == "customization" and card["status"] == "pending"
    with SessionLocal() as db:
        pid = db.scalar(select(Project.id).where(Project.code == code))
        assert db.scalar(select(Customization).where(Customization.project_id == pid)) is None   # 未确认不落地
    detail = c.get(f"/api/conversations/{cid}").json()
    assert [x["id"] for x in detail["landings"]] == [card["id"]]
    r = c.post(f"/api/conversations/{cid}/landings/{card['id']}", json={"decision": "confirm"})
    assert r.status_code == 200 and r.json()["status"] == "landed" and r.json()["target_ref"].startswith("customization:")
    with SessionLocal() as db:
        items = list(db.scalars(select(Customization).where(Customization.project_id == pid)))
        assert items and all(i.status in ("proposed", "unacceptable") for i in items)   # 仍待项目经理确认
    assert c.post(f"/api/conversations/{cid}/landings/{card['id']}", json={"decision": "dismiss"}).status_code == 409
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "chat.landing")).all()[-1]
        assert "外包" not in a.detail


def test_revision_becomes_suggestion_on_deliverable_page_not_edit(proj, model):
    code, c = proj
    cid, done = _say(c, code, "把第 2 章的整改建议改成“问题、建议、优先级、依据”四要素表格", page="输出 / D4 差距分析")
    (card,) = done["landings"]
    assert (card["kind"], card["deliverable"], card["section"]) == ("revision", "D4", 2)
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        before = dsvc.get_section(dsvc.require_deliverable(db, p, "D4"), 2).current_version
    assert c.post(f"/api/conversations/{cid}/landings/{card['id']}", json={"decision": "confirm"}).status_code == 200
    items = c.get(f"{_base(code)}/comments").json()["items"]
    (sug,) = [i for i in items if i["source"] == "chat"]
    assert sug["seq"] == 2 and sug["status"] == "open" and sug["source_name"] == "对话改稿建议"
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert dsvc.get_section(dsvc.require_deliverable(db, p, "D4"), 2).current_version == before   # 对话不改稿
    r = c.post(f"{_base(code)}/comments/{sug['key']}", json={"decision": "decline", "reason": "保留原表述"})
    assert r.status_code == 200, r.text


def test_objection_saved_as_project_material(proj, model):
    code, c = proj
    cid, done = _say(c, code, "客户说日志留存 6 个月就够了，我们建议 1 年，怎么回应？")
    (card,) = done["landings"]
    assert c.get(f"/api/projects/{code}/landings?kind=objection").json()["items"] == []
    c.post(f"/api/conversations/{cid}/landings/{card['id']}", json={"decision": "confirm"})
    (m,) = c.get(f"/api/projects/{code}/landings?kind=objection").json()["items"]
    assert m["kind_name"] == "客户异议应答" and m["message_id"] == done["message_id"]


def test_progress_only_links_and_others_cannot_decide(proj, model):
    code, c = proj
    _, done = _say(c, code, "现在项目卡在哪？")
    assert done["landings"][0]["kind"] == "progress" and done["landings"][0]["id"] is None
    cid, done = _say(c, code, "客户刚才电话说，所有报告里都不要出现外包商的名称")
    other = _client(code)
    try:
        r = other.post(f"/api/conversations/{cid}/landings/{done['landings'][0]['id']}", json={"decision": "confirm"})
        assert r.status_code == 404                                          # 只有发起人能处理
    finally:
        other.__exit__(None, None, None)


def test_strict_tier_uses_card_and_kb_only(monkeypatch, model):
    monkeypatch.setattr(get_settings(), "llm_tool_calling", True)
    code = _new_project(tier="strict")
    c = _client(code)
    try:
        _say(c, code, "这一阶段要准备什么？")
        assert "tools" not in model.requests[-1]                          # 严格档不开放读项目资料的工具调用
    finally:
        c.__exit__(None, None, None)


def test_company_kb_ask_without_project(model):
    c = logged_in_client(app, create_user(("consultant",)))
    try:
        r = c.post("/api/kb/ask", json={"question": "夜间值守怎么安排？"})
        assert r.status_code == 200, r.text
        assert r.json()["answer"] == "按知识库回答" and isinstance(r.json()["references"], list)
        sys_prompt = model.requests[-1]["messages"][0]["content"]
        assert "公司知识库" in sys_prompt and "等保测评结论" in sys_prompt
        n = len(model.requests)
        blocked = c.post("/api/kb/ask", json={"question": "口令是 password=Abc123456!"})
        assert blocked.status_code == 422 and len(model.requests) == n     # 机密级拦截：不检索、不发模型
        with SessionLocal() as db:
            logs = db.scalars(select(AuditLog).where(AuditLog.action == "kb.ask")).all()
            assert logs and all("夜间值守" not in a.detail for a in logs)
    finally:
        c.__exit__(None, None, None)



def test_strict_landing_stores_only_deidentified_summary(model):
    """红线 5：严格档落地卡（含客户异议应答）不存对话原文；顾问填去标识摘要（占位符）通过检查后才能落地。"""
    code = _new_project(tier="strict")
    c = _client(code)
    try:
        cid, done = _say(c, code, "客户说日志留存 6 个月就够了，我们建议 1 年，怎么回应？")
        (card,) = done["landings"]
        assert card["kind"] == "objection" and card["text"] == "" and card["needs_summary"] is True
        with SessionLocal() as db:
            assert db.get(ChatLanding, card["id"]).text == ""                         # 原文不落库
        url = f"/api/conversations/{cid}/landings/{card['id']}"
        assert c.post(url, json={"decision": "confirm"}).status_code == 422          # 没填摘要不能落地
        r = c.post(url, json={"decision": "confirm", "summary": "工商银行张伟认为留存 6 个月即可，服务器 10.1.2.3"})
        assert r.status_code == 422                                                    # 真名、IP 不收
        r = c.post(url, json={"decision": "confirm", "summary": "password=Abc123456! 【客户】认为够用"})
        assert r.status_code == 422                                                    # 机密级不收
        ok = "【客户】认为日志留存 6 个月即可；建议按 1 年并说明依据与成本。"
        r = c.post(url, json={"decision": "confirm", "summary": ok})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "landed" and r.json()["text"] == ok and r.json()["needs_summary"] is False
        (m,) = c.get(f"/api/projects/{code}/landings?kind=objection").json()["items"]
        assert m["text"] == ok
        with SessionLocal() as db:
            logs = [a.detail for a in db.scalars(select(AuditLog).where(AuditLog.action == "chat.landing"))]
            assert logs and not any("工商银行" in d or "日志留存" in d for d in logs)
    finally:
        c.__exit__(None, None, None)


def test_standard_landing_ignores_summary(proj, model):
    code, c = proj
    cid, done = _say(c, code, "客户说日志留存 6 个月就够了，我们建议 1 年，怎么回应？")
    (card,) = done["landings"]
    assert card["needs_summary"] is False and "日志留存" in card["text"]
