"""#2055（#1722 K，负责人 12-22 #1986“知识审核Agent要干活”）：非 SRC 在审条目依据为空先交 Agent 补，补完复审过了自动发布 / 抽检；
双审第二家与第一家同家族或家族缺失不算独立复核，转人工。"""
import json
import re

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.kb import agent_review, basis_fill
from app.kb import intake_criteria as ic
from app.models import AuditLog, Job, KbItem, KbVersion

from .test_kb_agent_review import PASS, _submitted, lib  # noqa: F401  (lib 是 fixture)
from app.services import gateway

CATALOG = json.dumps({"models": [{"id": "ds-s", "family": "deepseek", "tier": "standard"},
                                 {"id": "glm-s", "family": "glm", "tier": "standard"},
                                 {"id": "qw-s", "family": "qwen", "tier": "standard"}]})   # 补写、第一审、第二审三家各不同
SAME = json.dumps({"models": [{"id": "ds-flash", "family": "deepseek", "tier": "standard"},
                              {"id": "ds-pro", "family": "deepseek", "tier": "standard"}]})
KEYS = ic.question_keys("template")
CRIT_OK = {k: {"pass": True, "reason": "有"} for k in ic.CRITERIA}
INCLUDE = {**PASS, "criteria": CRIT_OK, "answers": dict.fromkeys(KEYS, True), "verdict": "收录", "merge_with": ""}
NO_BASIS = {**PASS, "criteria": {**CRIT_OK, "evidenced": {"pass": False, "reason": "依据为空"}},
            "answers": {**dict.fromkeys(KEYS, True), "purpose": False}, "verdict": "退回补充", "merge_with": ""}
BODY = "## 步骤\n\n第一步收集资产清单；第二步逐项评估风险；第三步形成整改清单。\n\n## 注意事项\n\n资产清单要先核对。"


class _Models:
    """reply 是 dict 或 callable(请求正文) → dict。"""

    def __init__(self, ids: list[str], *replies):
        self.ids, self.replies, self.requests = ids, list(replies), []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": i} for i in self.ids]})
        body = json.loads(request.content)
        self.requests.append(body)
        reply = self.replies[min(len(self.requests), len(self.replies)) - 1]
        if callable(reply):
            reply = reply(body["messages"][-1]["content"])
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(reply, ensure_ascii=False)}}],
                                         "usage": {}})


@pytest.fixture()
def models(monkeypatch):
    monkeypatch.setattr(get_settings(), "kb_sample_fail_max", 1.0)
    monkeypatch.setattr(get_settings(), "kb_sample_rate_agent", 1.0)
    monkeypatch.setattr(get_settings(), "llm_max_retries", 0)

    def use(catalog: str, ids: list[str], *replies) -> _Models:
        m = _Models(ids, *replies)
        monkeypatch.setattr(get_settings(), "llm_model_catalog", catalog)
        monkeypatch.setattr(get_settings(), "llm_base_url", "http://model.internal/v1")
        gateway.set_transport(httpx.MockTransport(m.handler))
        return m
    yield use
    gateway.set_transport(None)
    gateway._model_down.clear()


def _mtd(db, author, law):
    return _submitted(db, author, law, BODY, doc_type="MTD", layer="L2", title="示范风险评估方法", ref_document="", ref_version="", ref_status="",
                      summary="风险评估三步法", applicability="适用于示范行业年度评估")


def _src_ids(db, law: str) -> list[str]:
    return list(db.scalars(select(KbItem.doc_id).join(KbVersion, KbVersion.item_id == KbItem.id)
                           .where(KbItem.doc_type == "SRC", KbVersion.ref_document == law)))


def _pick_first(text: str) -> dict:
    ids = re.findall(r"^- ([A-Z]+-[^：\s]+)：", text, re.M)
    return {"basis": ids[:1], "answers": {"purpose": "用于年度风险评估，形成整改清单"}, "unsure": ""}


def test_empty_basis_goes_to_agent_then_publishes_and_samples(lib, models, monkeypatch):  # noqa: F811
    (author, _expert, _admin), law = lib
    m = models(CATALOG, ["ds-s", "glm-s", "qw-s"], NO_BASIS, NO_BASIS, _pick_first, INCLUDE, INCLUDE)
    with SessionLocal() as db:
        v = _mtd(db, db.merge(author), law)
        out = agent_review.run(db, v)
        assert out.status == "manual" and out.note == "basis_fill" and v.status == "in_review"   # 不直接转人工
        job = db.scalar(select(Job).where(Job.kind == "kb.basis_fill").order_by(Job.id.desc()))
        assert json.loads(job.payload) == {"version_id": v.id}
        srcs = _src_ids(db, law)
        fill = basis_fill.run(db, v.id)
        db.refresh(v)
        assert fill["outcome"] == "published", fill
        assert fill["basis"] and fill["basis"][0] in srcs and "purpose" in fill["filled"]
        assert (v.status, v.auto_review, v.sample_state) == ("published", "agent", "pending")
        assert "## 依据" in v.body and fill["basis"][0] in v.body and "年度风险评估" in v.body
        assert len(m.requests) == 5
        r = next(x for x in v.reviews if x.review_role == agent_review.ROLE)
        assert r.decision == "approve" and r.findings["dual"]["independent"] is True
        log = db.scalar(select(AuditLog).where(AuditLog.action == "kb.basis_fill").order_by(AuditLog.id.desc()))
        assert json.loads(log.detail)["outcome"] == "published" and "资产清单" not in log.detail
        assert basis_fill.run(db, v.id) == {"outcome": "skipped"}            # 每个版本只补一次


def test_fabricated_basis_goes_manual_with_reason(lib, models):  # noqa: F811
    (author, _expert, _admin), law = lib
    models(CATALOG, ["ds-s", "glm-s", "qw-s"], NO_BASIS, NO_BASIS, {"basis": ["SRC-NOPE-1"], "answers": {}, "unsure": ""})
    with SessionLocal() as db:
        v = _mtd(db, db.merge(author), law)
        assert agent_review.run(db, v).note == "basis_fill"
        fill = basis_fill.run(db, v.id)
        db.refresh(v)
        assert fill["stuck"] == "fabricated" and v.status == "in_review" and v.auto_review == ""
        rec = next(x for x in v.reviews if x.review_role == basis_fill.ROLE)
        assert rec.decision == "flag" and "卡在：" in rec.comment and "不在检索结果里" in rec.comment
        assert "检索已发布依据原文" in rec.comment                       # 写明 Agent 已经做了什么


def test_backfill_counts_and_skips_done(lib, models):  # noqa: F811
    (author, _expert, _admin), law = lib
    models(CATALOG, ["ds-s", "glm-s", "qw-s"], NO_BASIS, NO_BASIS, {"basis": [], "answers": {}, "unsure": "拿不准"})
    with SessionLocal() as db:
        v = _mtd(db, db.merge(author), law)
        agent_review.run(db, v)
        queue, _ = basis_fill.backfill(db, "test", dry_run=True)
        assert v.id in [x.id for x in queue]
        basis_fill.run(db, v.id)
        queue, why = basis_fill.backfill(db, "test", dry_run=True)
        assert v.id not in [x.id for x in queue] and why.get("done", 0) >= 1


def test_same_family_second_review_is_not_independent(lib, models):  # noqa: F811
    (author, _expert, _admin), law = lib
    body = "## 第二条 风险评估\n\n依据第二条，运营者应当每年开展一次风险评估。"
    models(SAME, ["ds-flash", "ds-pro"], INCLUDE, INCLUDE)
    with SessionLocal() as db:
        v = _submitted(db, db.merge(author), law, body)
        out = agent_review.run(db, v)
        assert out.status == "manual" and v.status == "in_review" and v.auto_review == ""
        r = next(x for x in v.reviews if x.review_role == agent_review.ROLE)
        assert r.findings["dual"]["independent"] is False and r.decision == "flag"
        assert "不算独立复核" in r.comment
        log = db.scalar(select(AuditLog).where(AuditLog.action == "kb.agent_review").order_by(AuditLog.id.desc()))
        assert json.loads(log.detail)["dual_independent"] is False


def test_independent_needs_both_families():
    assert agent_review.independent("deepseek", "glm")
    assert not agent_review.independent("deepseek", "deepseek")
    assert not agent_review.independent("", "glm") and not agent_review.independent("deepseek", "")
    assert not agent_review.independent("deepseek", "glm", degraded=True)
