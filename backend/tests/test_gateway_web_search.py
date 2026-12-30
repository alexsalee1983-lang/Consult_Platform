"""六期 #2497：私有模型联网搜索两步法（决策记录 2026-12-30）。

第一步只带公开问题、开搜索；带项目上下文的调用恒关、传开也拒绝并审计；开关只由网关按调用方决定。
审计只记次数、问题长度、问题哈希、访问域名，不记原文。模型服务用 httpx.MockTransport 模拟，只用虚拟内容。
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import AuditLog
from app.services import gateway

MODEL = "deepseek-v4.1-flash"
Q = "网络安全等级保护 2.0 第三级对安全审计日志留存时长的要求"
ACTION = "gateway.web_search"


class SearchModel:
    def __init__(self) -> None:
        self.bodies: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.bodies.append(body)
        ws = body.get("web_search") or {}
        results = [{"url": "https://www.gov.cn/zhengce/a.html", "title": "公开法规"},
                   {"url": "https://std.samr.gov.cn/b", "title": "国家标准"}] if ws.get("enabled") else []
        return httpx.Response(200, json={"model": body["model"], "usage": {"prompt_tokens": 9, "completion_tokens": 5},
                                         "choices": [{"message": {"content": "检索要点", "search_results": results}}]})


@pytest.fixture
def model(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "http://llm.test/v1")
    monkeypatch.setenv("LLM_WEB_SEARCH", "true")
    monkeypatch.setenv("LLM_WEB_SEARCH_DOMAINS", "gov.cn,samr.gov.cn")
    get_settings.cache_clear()
    m = SearchModel()
    gateway.set_transport(httpx.MockTransport(m.handler))
    yield m
    gateway.set_transport(None)
    get_settings.cache_clear()


def _last_audit(db) -> AuditLog:
    return db.scalars(select(AuditLog).where(AuditLog.action == ACTION).order_by(AuditLog.id.desc())).first()


def test_knowledge_search_opens_switch_with_whitelist_and_audits_hash_only(model):
    with SessionLocal() as db:
        r = gateway.web_search(db, Q, caller="knowledge", actor="kb-agent")
        a = _last_audit(db)
    assert r.enabled and r.text == "检索要点"
    assert r.domains == ["std.samr.gov.cn", "www.gov.cn"]
    body = model.bodies[-1]
    assert body["web_search"] == {"enabled": True, "domains": ["gov.cn", "samr.gov.cn"]}
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert a.result == "ok"
    detail = json.loads(a.detail)
    assert detail["count"] == 1 and detail["q_len"] == len(Q)
    assert detail["q_hash"] == hashlib.sha256(Q.encode()).hexdigest()[:16]
    assert detail["domains"] == ["std.samr.gov.cn", "www.gov.cn"]
    assert Q not in a.detail and "检索要点" not in a.detail


def test_delivery_step1_searches_without_domain_whitelist(model):
    with SessionLocal() as db:
        r = gateway.web_search(db, Q, caller="delivery_step1", actor="zhangsan")
    assert r.enabled
    assert model.bodies[-1]["web_search"] == {"enabled": True}


@pytest.mark.parametrize("kw", [{"project_code": "BANK-A"}, {"context": "项目区访谈纪要：夜间告警次日处理"}])
def test_project_context_is_refused_and_audited(model, kw):
    with SessionLocal() as db:
        with pytest.raises(gateway.WebSearchRefused) as e:
            gateway.web_search(db, Q, caller="delivery_step1", actor="zhangsan", **kw)
        a = _last_audit(db)
    assert e.value.reason == "project_context"
    assert model.bodies == []
    assert a.result == "refused" and json.loads(a.detail)["reason"] == "project_context"
    assert "夜间告警" not in a.detail


@pytest.mark.parametrize("caller", ["agent", "chat", "delivery", ""])
def test_only_gateway_known_callers_may_search(model, caller):
    with SessionLocal() as db:
        with pytest.raises(gateway.WebSearchRefused) as e:
            gateway.web_search(db, Q, caller=caller, actor="x")
    assert e.value.reason == "caller"
    assert model.bodies == []


def test_guard_hit_blocks_before_search(model):
    with SessionLocal() as db:
        with pytest.raises(gateway.BlockedError):
            gateway.web_search(db, "数据库口令 password=Abc123!xyzQ 是否合规", caller="knowledge", actor="kb-agent")
        a = _last_audit(db)
    assert model.bodies == []
    assert a.result == "blocked" and "Abc123" not in a.detail


@pytest.mark.parametrize("q", ["华东某城市商业银行的日志留存要求", "东方测试科技有限公司的等保要求", "BANK-A 的审计要求"])
def test_strict_tier_rejects_identifiable_question(model, q):
    with SessionLocal() as db:
        with pytest.raises(gateway.WebSearchRefused) as e:
            gateway.web_search(db, q, caller="delivery_step1", actor="zhangsan", tier="strict")
        a = _last_audit(db)
    assert e.value.reason == "identifiable"
    assert model.bodies == [] and q not in a.detail


def test_strict_tier_public_question_passes(model):
    with SessionLocal() as db:
        assert gateway.web_search(db, Q, caller="delivery_step1", actor="zhangsan", tier="strict").enabled


def test_switch_off_by_default_is_empty_implementation(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "http://llm.test/v1")
    monkeypatch.delenv("LLM_WEB_SEARCH", raising=False)
    get_settings.cache_clear()
    m = SearchModel()
    gateway.set_transport(httpx.MockTransport(m.handler))
    try:
        assert get_settings().llm_web_search is False
        with SessionLocal() as db:
            r = gateway.web_search(db, Q, caller="knowledge", actor="kb-agent")
            a = _last_audit(db)
            with pytest.raises(gateway.WebSearchRefused):   # 关着也照样拒带项目上下文的调用
                gateway.web_search(db, Q, caller="knowledge", actor="kb-agent", project_code="BANK-A")
    finally:
        gateway.set_transport(None)
        get_settings.cache_clear()
    assert not r.enabled and r.text == "" and r.domains == []
    assert m.bodies == [] and a.result == "disabled"


def test_project_calls_always_send_search_off(model):
    gateway.complete("整改建议怎么写", tier="standard", project_code="BANK-A")
    assert model.bodies[-1]["web_search"] == {"enabled": False}


def test_search_off_field_absent_when_feature_off(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "http://llm.test/v1")
    get_settings.cache_clear()
    m = SearchModel()
    gateway.set_transport(httpx.MockTransport(m.handler))
    try:
        gateway.complete("整改建议怎么写", tier="standard", project_code="BANK-A")
    finally:
        gateway.set_transport(None)
        get_settings.cache_clear()
    assert "web_search" not in m.bodies[-1]


def test_mock_llm_search_stub_respects_domains():
    path = Path(__file__).resolve().parents[2] / "tools" / "mock_llm" / "app.py"
    spec = importlib.util.spec_from_file_location("mock_llm_ws", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    c = TestClient(mod.app)
    base = {"model": next(iter(mod.MODELS)), "messages": [{"role": "user", "content": Q}]}
    on = c.post("/v1/chat/completions", json={**base, "web_search": {"enabled": True, "domains": ["gov.cn"]}}).json()
    hits = on["choices"][0]["message"]["search_results"]
    assert hits and all(httpx.URL(h["url"]).host.endswith("gov.cn") for h in hits)
    off = c.post("/v1/chat/completions", json={**base, "web_search": {"enabled": False}}).json()
    assert not off["choices"][0]["message"].get("search_results")
