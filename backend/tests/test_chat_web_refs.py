"""六期 #2512：对话回答随附“网络参考”web_refs（接网关联网搜索两步法 #2497，前端 #2510）。

开关 LLM_WEB_SEARCH 关（默认）：不发搜索、done 里没有 web_refs；开：第一步只带顾问提问开搜索（不带项目代号、
项目卡、知识条目），结果作 web_refs（标题、网址、摘要）返回并拼进第二步（关搜索）；审计不记网址和摘要原文。
模型服务用 httpx.MockTransport 模拟，只用虚拟内容。
"""
import json

import httpx
import pytest
from sqlalchemy import select

from app.api import conversations
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog
from app.services import gateway

from .conftest import create_user, logged_in_client

Q = "等保 2.0 第三级对安全审计日志留存时长有什么要求？"
HITS = [{"url": "https://www.gov.cn/zhengce/mock-1.html", "title": "（模拟）公开法规", "snippet": "日志留存不少于六个月"},
        {"url": "https://www.gov.cn/zhengce/mock-1.html", "title": "重复"},
        {"url": "ftp://example.com/x", "title": "非网页"}]


class _Model:
    def __init__(self):
        self.bodies: list[dict] = []
        self.leak = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "deepseek-v4.1-flash"}]})
        body = json.loads(request.content)
        self.bodies.append(body)
        if (body.get("web_search") or {}).get("enabled"):
            return httpx.Response(200, json={"model": body["model"], "choices": [{"message": {
                "content": "检索要点：留存六个月", "search_results": HITS, "search_queries": ["等保 日志 留存"] + (["BANK-A 审计日志"] if self.leak else [])}}]})
        lines = ['data: {"choices": [{"delta": {"content": "回答"}}]}', "data: [DONE]"]
        return httpx.Response(200, content="\n\n".join(lines).encode(), headers={"content-type": "text/event-stream"})

    @property
    def searches(self) -> list[dict]:
        return [b for b in self.bodies if (b.get("web_search") or {}).get("enabled")]


@pytest.fixture()
def model(monkeypatch):
    m = _Model()
    monkeypatch.setattr(get_settings(), "llm_base_url", "http://model.internal/v1")
    gateway.set_transport(httpx.MockTransport(m.handler))
    yield m
    gateway.set_transport(None)


@pytest.fixture()
def client():
    c = logged_in_client(app, create_user(("consultant",), {"BANK-A": "member"}))
    yield c
    c.__exit__(None, None, None)


def _ask(client, message):
    conv = client.post("/api/projects/BANK-A/conversations", json={"agent_code": "consultant-lead"}).json()
    r = client.post(f"/api/conversations/{conv['id']}/messages", json={"message": message})
    assert r.status_code == 200, r.text
    block = next(b for b in r.text.split("\n\n") if b.startswith("event: done"))
    return json.loads(block.split("data: ", 1)[1])


def test_switch_off_no_search_no_web_refs(model, client):
    assert get_settings().llm_web_search is False
    done = _ask(client, Q)
    assert "web_refs" not in done
    assert model.searches == [] and all("web_search" not in b for b in model.bodies)


def test_switch_on_returns_web_refs_two_steps(model, client, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_web_search", True)
    done = _ask(client, Q)
    assert done["web_refs"] == [{"kind": "web", "title": "（模拟）公开法规",
                                 "url": "https://www.gov.cn/zhengce/mock-1.html", "summary": "日志留存不少于六个月"}]
    search, answer = model.searches[-1], model.bodies[-1]
    # 第一步只带公开问题：系统提示是检索说明，用户消息就是提问本身，不带项目代号和项目卡
    assert [m["content"] for m in search["messages"]] == [gateway.WEB_SEARCH_SYSTEM, Q]
    assert "BANK-A" not in json.dumps(search, ensure_ascii=False)
    # 第二步关搜索，检索要点作网络参考拼进输入
    assert answer["web_search"] == {"enabled": False}
    assert "网络参考" in answer["messages"][-1]["content"] and "检索要点" in answer["messages"][-1]["content"]
    with SessionLocal() as db:
        details = [a.detail for a in db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(10))]
    assert not any("mock-1.html" in d or "日志留存不少于" in d or "检索要点" in d for d in details)
    ws = next(json.loads(d) for d in details if '"caller": "delivery_step1"' in d)
    assert ws["domains"] == ["example.com", "www.gov.cn"] and ws["q_len"] == len(Q)


def test_switch_on_leaky_search_term_dropped_answer_still_ok(model, client, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_web_search", True)
    model.leak = True                                    # 模型拼出的搜索词带客户代号（虚拟）：结果整体丢弃
    done = _ask(client, Q)
    assert done["web_refs"] == []
    assert "网络参考" not in model.bodies[-1]["messages"][-1]["content"]


def test_switch_on_strict_identifiable_question_not_searched(model, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_web_search", True)
    with SessionLocal() as db:
        refs, block = conversations._web_step1(db, "zhangsan", "strict", "BANK-A 核心系统的日志留存怎么做？")
    assert refs == [] and block == "" and model.searches == []
