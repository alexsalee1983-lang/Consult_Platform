"""六期 G3（#1239，总成第六节第 7 步“程序 + 两家模型审核，冲突出裁决卡”）：知识审核从单 Agent 改为两家模型各审一遍。

- 两家都通过才自动发布；第二家避开第一家的模型家族（经网关 role=review、exclude_families）。
- 一家通过、一家存疑 = 冲突：不发布，审核记录标 dual.conflict，知识专家“我的任务”里这张内容审核卡归“裁决冲突”。
- 第二家没给出结论（模型出错等）：不自动发布，转人工，不出裁决卡。
- 审计只记两家的模型和是否冲突，不记意见原文。
"""
import json

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.kb import agent_review
from app.models import AuditLog, User
from app.project import my_tasks
from app.services import gateway

from .test_kb_agent_review import BODY, PASS, _submitted, lib  # noqa: F401  (lib 是 fixture)

DOUBT = {**PASS, "checks": {**PASS["checks"], "no_addition": {"pass": False, "reason": "存疑：年度检查是添加"}},
         "issues": [{"severity": "重要", "location": "第二条", "problem": "加入了原文没有的做法", "suggestion": "删去"}],
         "conclusion": "存疑"}
CATALOG = json.dumps({"models": [{"id": "ds-s", "family": "deepseek", "tier": "standard"},
                                 {"id": "glm-s", "family": "glm", "tier": "standard"}]})


class _Models:
    """按请求顺序给不同回复；None = 模型出错（500）。"""

    def __init__(self, *replies: dict | None):
        self.replies, self.requests = list(replies), []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "ds-s"}, {"id": "glm-s"}]})
        body = json.loads(request.content)
        self.requests.append(body)
        reply = self.replies[min(len(self.requests), len(self.replies)) - 1]
        if reply is None:
            return httpx.Response(500, json={"error": "down"})
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(reply, ensure_ascii=False)}}],
                                         "usage": {}})


@pytest.fixture()
def models(monkeypatch):
    monkeypatch.setattr(get_settings(), "kb_sample_fail_max", 1.0)
    monkeypatch.setattr(get_settings(), "kb_sample_rate_agent", 0.0)
    monkeypatch.setattr(get_settings(), "llm_max_retries", 0)
    monkeypatch.setattr(get_settings(), "llm_model_catalog", CATALOG)

    def use(*replies: dict | None) -> _Models:
        m = _Models(*replies)
        monkeypatch.setattr(get_settings(), "llm_base_url", "http://model.internal/v1")
        gateway.set_transport(httpx.MockTransport(m.handler))
        return m
    yield use
    gateway.set_transport(None)
    gateway._model_down.clear()                      # 出错用例标的“模型不可用”不留给别的用例


def _agent_review(v):
    return next(x for x in v.reviews if x.review_role == "agent")


def test_two_models_agree_publishes(lib, models):  # noqa: F811
    (author, _expert, _admin), law = lib
    m = models(PASS, PASS)
    with SessionLocal() as db:
        v = _submitted(db, db.merge(author), law, BODY)
        out = agent_review.run(db, v)
        assert out.status == "published"
        assert len(m.requests) == 2 and {m.requests[0]["model"], m.requests[1]["model"]} == {"ds-s", "glm-s"}
        dual = _agent_review(v).findings["dual"]
        assert dual["conflict"] is False and dual["independent"] is True
        assert {dual["first"]["model"], dual["second"]["model"]} == {"ds-s", "glm-s"}
        log = db.scalar(select(AuditLog).where(AuditLog.action == "kb.agent_review").order_by(AuditLog.id.desc()))
        detail = json.loads(log.detail)
        assert detail["dual_conflict"] is False and detail["second_model"] in ("ds-s", "glm-s")


def test_conflict_holds_and_makes_arbitration_card(lib, models):  # noqa: F811
    (author, expert, _admin), law = lib
    models(PASS, DOUBT)
    with SessionLocal() as db:
        v = _submitted(db, db.merge(author), law, BODY)
        out = agent_review.run(db, v)
        assert out.status == "manual" and v.status == "in_review" and v.auto_review == ""
        r = _agent_review(v)
        assert r.decision == "flag" and "两家模型结论冲突" in r.comment
        f = r.findings
        assert f["dual"]["conflict"] is True and f["dual"]["checks_diff"] == ["no_addition"]
        assert (f["dual"]["first"]["passed"], f["dual"]["second"]["passed"]) == (True, False)
        assert not f["checks"]["no_addition"]["pass"]                       # 合并意见：任一家没过即没过
        assert any(i.get("by") == "second" for i in f["issues"])
        log = db.scalar(select(AuditLog).where(AuditLog.action == "kb.agent_review").order_by(AuditLog.id.desc()))
        assert json.loads(log.detail)["dual_conflict"] is True and "年度检查" not in log.detail
        vid = v.id
        tasks = my_tasks.collect(db, db.scalar(select(User).where(User.username == expert.username)))
    card = next(t for t in tasks if t.ref_id == vid and t.kind == "kb_content")
    assert card.know_type == "裁决冲突" and card.action == "去裁决" and "两家模型" in card.situation
    assert card.link == f"/kb/card/arbitrate?ref={vid}"           # 总成 6.0 第 5 条：裁决视图（两方意见并排）在卡内完成


def test_both_doubt_is_not_conflict(lib, models):  # noqa: F811
    (author, _expert, _admin), law = lib
    models(DOUBT, DOUBT)
    with SessionLocal() as db:
        v = _submitted(db, db.merge(author), law, BODY)
        assert agent_review.run(db, v).status == "manual"
        assert _agent_review(v).findings["dual"]["conflict"] is False


def test_second_model_failure_goes_manual(lib, models):  # noqa: F811
    (author, _expert, _admin), law = lib
    m = models(PASS, None)
    with SessionLocal() as db:
        v = _submitted(db, db.merge(author), law, BODY)
        out = agent_review.run(db, v)
        assert [r["model"] for r in m.requests] == ["glm-s", "ds-s"]
        assert out.status == "manual" and v.status == "in_review"
        f = _agent_review(v).findings
        assert f["dual"]["second"]["status"] == "failed" and f["dual"]["conflict"] is False
        assert "第二家模型" in f["note"]


def test_dual_review_switch_off_keeps_single(lib, models, monkeypatch):  # noqa: F811
    (author, _expert, _admin), law = lib
    monkeypatch.setattr(get_settings(), "kb_dual_review", False)
    m = models(PASS)
    with SessionLocal() as db:
        v = _submitted(db, db.merge(author), law, BODY)
        assert agent_review.run(db, v).status == "published"
        assert len(m.requests) == 1 and "dual" not in _agent_review(v).findings
