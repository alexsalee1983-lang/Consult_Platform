"""issue 2055：非 SRC 在审依据为空先交知识审核 Agent 补全、两家审核须异族。

- 依据为空 → 平台检索已发布依据原文作候选 → Agent 挑依据、摘原文 → 程序逐字核过写入 → 重走两家审核 → 自动发布 / 抽检；
- 补不出来才转人工，审核意见写 Agent 做了什么、卡在哪一步；暂停期间补全通过的也转人工并写明；
- 第二审与第一审或起草同家族、家族认不出 → 不算独立，转人工；
- 回扫命令：--dry-run 按原因计数、--limit，排 kb.evidence_fill；缺白名单来源网址的进例外清单单列。
"""
import json

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.kb import agent_review, evidence_fill, ingest_run
from app.models import AuditLog, Job, KbItem, KbVersion
from app.services import gateway, jobs

from .test_kb_agent_review import PASS, _submitted, lib  # noqa: F401  (lib 是 fixture)

CATALOG = json.dumps({"models": [{"id": "ds-s", "family": "deepseek", "tier": "standard"},
                                 {"id": "glm-s", "family": "glm", "tier": "standard"}]})
CRIT = {k: {"pass": True, "reason": "符合"} for k in ("reusable", "actionable", "evidenced", "correct", "novel", "compliant")}
FULL = {**PASS, "criteria": CRIT, "answers": {}, "verdict": "收录", "merge_with": ""}
NO_BASIS = {**FULL, "criteria": {**CRIT, "evidenced": {"pass": False, "reason": "没有依据"}}, "verdict": "退回补充"}
QUOTE = "运营者应当每年开展一次风险评估"
BODY = "## 风险评估\n\n运营者每年做一次风险评估，结合年度检查一并进行。"


class _Models:
    """只有对话补全按顺序取回复（检索的向量、重排请求一律 500，按没有向量处理）。"""

    def __init__(self, *replies: dict):
        self.replies, self.requests = list(replies), []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "ds-s"}, {"id": "glm-s"}]})
        if not request.url.path.endswith("/chat/completions"):
            return httpx.Response(500, json={"error": "no"})
        self.requests.append(json.loads(request.content))
        reply = self.replies[min(len(self.requests), len(self.replies)) - 1]
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(reply, ensure_ascii=False)}}],
                                         "usage": {}})


@pytest.fixture()
def models(monkeypatch):
    s = get_settings()
    for k, v in {"kb_sample_fail_max": 1.0, "kb_sample_rate_agent": 1.0, "llm_max_retries": 0,
                 "llm_model_catalog": CATALOG, "llm_base_url": "http://model.internal/v1"}.items():
        monkeypatch.setattr(s, k, v)

    def use(*replies: dict) -> _Models:
        m = _Models(*replies)
        gateway.set_transport(httpx.MockTransport(m.handler))
        return m
    yield use
    gateway.set_transport(None)
    gateway._model_down.clear()


def _clause(db, law: str) -> KbItem:
    """示范法第二条（已发布的 SRC）。"""
    for item in db.scalars(select(KbItem).where(KbItem.doc_type == "SRC", KbItem.retired.is_(False))):
        cur = db.get(KbVersion, item.current_version_id) if item.current_version_id else None
        if cur is not None and cur.ref_document == law and QUOTE in cur.body:
            return item
    raise AssertionError("示范法第二条没有发布")


def _fill(doc_id: str, sure: bool = True) -> dict:
    return {"basis": [{"doc_id": doc_id, "quote": QUOTE}], "answers": {}, "sure": sure, "note": "第二条支撑本条"}


def _new(db, author, law: str) -> KbVersion:
    """依据为空的解读：正文没有引用依据条款原文（Agent 判 evidenced 不过）。"""
    return _submitted(db, author, law, BODY, title=f"{law}风险评估解读",
                      summary=f"{law}要求运营者每年开展一次风险评估")


def _ar(v):
    return next(x for x in v.reviews if x.review_role == "agent")


def test_empty_basis_agent_fills_then_publishes_and_samples(lib, models):  # noqa: F811
    (author, _expert, _admin), law = lib
    with SessionLocal() as db:
        src = _clause(db, law)
        m = models(NO_BASIS, NO_BASIS, _fill(src.doc_id), FULL, FULL)
        v = _new(db, db.merge(author), law)
        out = agent_review.run(db, v)
        assert len(m.requests) == 5                                   # 两家初审 + 补依据 + 两家复审
        assert "候选依据" in m.requests[2]["messages"][-1]["content"] and src.doc_id in m.requests[2]["messages"][-1]["content"]
        assert out.status == "published" and out.sampled
        assert (v.status, v.auto_review, v.sample_state) == ("published", "agent", "pending")
        assert "## 依据" in v.body and QUOTE in v.body and src.doc_id not in BODY
        r = _ar(v)
        ef = r.findings["evidence_fill"]
        assert r.decision == "approve" and ef["need"] == ["evidence"] and ef["basis"] == [src.doc_id] and not ef["stuck"]
        assert r.findings["dual"]["independent"] is True
        log = db.scalar(select(AuditLog).where(AuditLog.action == "kb.evidence_fill").order_by(AuditLog.id.desc()))
        detail = json.loads(log.detail)
        assert detail["basis"] == 1 and detail["stuck"] == [] and law not in log.detail and QUOTE not in log.detail
        log = db.scalar(select(AuditLog).where(AuditLog.action == "kb.agent_review").order_by(AuditLog.id.desc()))
        assert json.loads(log.detail)["evidence_fill"] is True


def test_quote_not_in_source_goes_manual_with_reason(lib, models):  # noqa: F811
    (author, _expert, _admin), law = lib
    with SessionLocal() as db:
        src = _clause(db, law)
        bad = {"basis": [{"doc_id": src.doc_id, "quote": "运营者应当每月开展渗透测试"}], "answers": {}, "sure": True}
        m = models(NO_BASIS, NO_BASIS, bad)
        v = _new(db, db.merge(author), law)
        body = v.body
        out = agent_review.run(db, v)
        assert len(m.requests) == 3 and out.status == "manual" and v.status == "in_review"
        assert v.body == body                                          # 核不过不写入
        r = _ar(v)
        assert r.decision == "flag" and r.findings["evidence_fill"]["stuck"] == ["quote"]
        assert "知识审核 Agent 补依据" in r.comment and "卡在" in r.comment and "核对不上" in r.comment


def test_paused_fill_passes_but_goes_manual(lib, models, monkeypatch):  # noqa: F811
    (author, _expert, _admin), law = lib
    monkeypatch.setattr(get_settings(), "kb_agent_auto_publish", False)
    with SessionLocal() as db:
        src = _clause(db, law)
        models(NO_BASIS, NO_BASIS, _fill(src.doc_id), FULL, FULL)
        v = _new(db, db.merge(author), law)
        out = agent_review.run(db, v)
        assert out.status == "manual" and v.status == "in_review" and v.auto_review == ""
        r = _ar(v)
        assert r.findings["evidence_fill"]["stuck"] == ["paused"] and "Agent 已补全依据并复审通过" in r.comment
        assert "暂停" in r.comment


def test_same_family_is_not_independent(lib, models, monkeypatch):  # noqa: F811
    """两家都是 deepseek（试用机现状：都用 deepseek-flash，网关没记家族）→ 按模型 ID 认出同家族，不算独立；
    负责人 12-23 最终版：不转人工，G2 降级照常发布、必抽检（抽检率 0 也抽），审计记 dual_independent=false。"""
    (author, _expert, _admin), law = lib
    monkeypatch.setattr(get_settings(), "llm_model_catalog", "")
    monkeypatch.setattr(get_settings(), "kb_sample_rate_agent", 0.0)
    models(FULL, FULL)
    with SessionLocal() as db:
        v = _submitted(db, db.merge(author), law, "## 第二条 风险评估\n\n依据第二条，运营者应当每年开展一次风险评估。")
        out = agent_review.run(db, v)
        assert out.status == "published" and out.sampled
        assert (v.status, v.auto_review, v.sample_state) == ("published", "agent", "pending")
        r = _ar(v)
        dual = r.findings["dual"]
        assert dual["independent"] is False and dual["family_issue"] == "same"
        assert dual["first"]["family"] == dual["second"]["family"] == "deepseek" and dual["draft_family_missing"] is True
        assert "不算独立" in r.comment and "必抽检" in r.comment and r.findings["degraded"] is True
        detail = json.loads(db.scalar(select(AuditLog.detail).where(AuditLog.action == "kb.agent_review")
                                      .order_by(AuditLog.id.desc())))
        assert detail["dual_independent"] is False and detail["family_issue"] == "same"


def test_unknown_family_is_not_independent(lib, models, monkeypatch):  # noqa: F811
    (author, _expert, _admin), law = lib
    s = get_settings()
    monkeypatch.setattr(s, "llm_model_catalog", "")
    for k in ("llm_model_reasoning", "llm_model_standard", "llm_model_light"):
        monkeypatch.setattr(s, k, "acme-x")
    models(FULL, FULL)
    with SessionLocal() as db:
        v = _submitted(db, db.merge(author), law, "## 第二条 风险评估\n\n依据第二条，运营者应当每年开展一次风险评估。")
        out = agent_review.run(db, v)
        assert out.status == "published" and out.sampled and v.sample_state == "pending"   # 认不出家族也按 G2 降级
        dual = _ar(v).findings["dual"]
        assert dual["independent"] is False and dual["family_issue"] == "missing"


def test_second_review_same_as_draft_family_is_not_independent(lib, models):  # noqa: F811
    (author, _expert, _admin), law = lib
    models(FULL, FULL)
    with SessionLocal() as db:
        v = _submitted(db, db.merge(author), law, "## 第二条 风险评估\n\n依据第二条，运营者应当每年开展一次风险评估。")
        v.model_family = "glm"                              # 起草 glm：第一审避开 glm 用 deepseek，第二审只剩 glm
        db.commit()
        out = agent_review.run(db, v)
        assert out.status == "published" and out.sampled
        dual = _ar(v).findings["dual"]
        assert dual["independent"] is False and dual["family_issue"] == "same" and dual["draft_family"] == "glm"


def test_cross_family_dual_publishes_without_forced_sample(lib, models, monkeypatch):  # noqa: F811
    """负责人 12-23：两家审核异族（deepseek + glm）都通过 → 独立，直接自动发布；抽检率 0 时不强制抽检。"""
    (author, _expert, _admin), law = lib
    monkeypatch.setattr(get_settings(), "kb_sample_rate_agent", 0.0)
    m = models(FULL, FULL)
    with SessionLocal() as db:
        v = _submitted(db, db.merge(author), law, "## 第二条 风险评估\n\n依据第二条，运营者应当每年开展一次风险评估。")
        out = agent_review.run(db, v)
        assert out.status == "published" and not out.sampled and not v.sample_state
        assert {r["model"] for r in m.requests} == {"ds-s", "glm-s"}
        r = _ar(v)
        assert r.findings["dual"]["independent"] is True and r.findings["dual"]["family_issue"] == ""
        assert not r.findings.get("degraded")
        detail = json.loads(db.scalar(select(AuditLog.detail).where(AuditLog.action == "kb.agent_review")
                                      .order_by(AuditLog.id.desc())))
        assert detail["dual_independent"] is True


def test_backlog_basis_first(lib, models, monkeypatch):  # noqa: F811
    """负责人 12-23（依据类优先）：回扫队列解读（REF）先、挂依据文件的次之、其余最后。"""
    (author, _expert, _admin), law = lib
    models(NO_BASIS, NO_BASIS)
    monkeypatch.setattr(evidence_fill, "needs", lambda *a: [])     # 模拟上线前审过、没补的积压
    with SessionLocal() as db:
        a = db.merge(author)
        plain = _submitted(db, a, law, BODY, title="风险评估做法甲", doc_type="MTD", layer="L3", ref_document="", ref_version="",
                           ref_status="")
        linked = _submitted(db, a, law, BODY, title="风险评估做法乙", doc_type="MTD")
        ref = _new(db, a, law)
        for v in (plain, linked, ref):          # ref 版本号最大，排在最前说明是按依据类排的
            assert agent_review.run(db, v).status == "manual"
        monkeypatch.setattr(evidence_fill, "needs", lambda *a: ["evidence"])
        ids = (plain.id, linked.id, ref.id)
        assert [i for i in evidence_fill.backlog(db).queue if i in ids] == [ref.id, linked.id, plain.id]


def test_backfill_dry_run_limit_and_job(lib, models, monkeypatch):  # noqa: F811
    (author, _expert, _admin), law = lib
    with SessionLocal() as db:
        src = _clause(db, law)
        models(NO_BASIS, NO_BASIS)
        monkeypatch.setattr(evidence_fill, "needs", lambda *a: [])     # 模拟上线前审过、没补的积压
        v = _new(db, db.merge(author), law)
        assert agent_review.run(db, v).status == "manual"
        monkeypatch.undo()
        for k, val in {"kb_sample_fail_max": 1.0, "kb_sample_rate_agent": 0.0, "llm_max_retries": 0,
                       "llm_model_catalog": CATALOG, "llm_base_url": "http://model.internal/v1"}.items():
            monkeypatch.setattr(get_settings(), k, val)
        before = db.scalar(select(Job.id).order_by(Job.id.desc()).limit(1)) or 0
        r = evidence_fill.backfill(db, "cli", dry_run=True)
        assert v.id in r.queue and r.needs.get("evidence", 0) >= 1
        assert (db.scalar(select(Job.id).order_by(Job.id.desc()).limit(1)) or 0) == before
        assert len(evidence_fill.backfill(db, "cli", limit=1, dry_run=True).queue) == 1
        r = evidence_fill.backfill(db, "cli", limit=len(r.queue))
        job = db.scalar(select(Job).where(Job.kind == "kb.evidence_fill", Job.id > before)
                        .where(Job.payload.contains(f'"version_id": {v.id}')))
        assert job is not None
        log = db.scalar(select(AuditLog).where(AuditLog.action == "kb.evidence_fill_backfill").order_by(AuditLog.id.desc()))
        assert json.loads(log.detail)["queued"] == len(r.queue)
        models(_fill(src.doc_id), FULL, FULL)
        jobs._handlers["kb.evidence_fill"](json.loads(job.payload), None)
        db.refresh(v)
        assert v.status == "published" and _ar(v).findings["evidence_fill"]["basis"] == [src.doc_id]
        assert v.id not in evidence_fill.backlog(db).queue


def test_backfill_twice_does_not_requeue(lib, models, monkeypatch):  # noqa: F811
    """#2110：已排队、执行中的版本还没写 findings，重跑回扫不再排；dry-run 单列“已在队列”。"""
    (author, _expert, _admin), law = lib
    with SessionLocal() as db:
        _clause(db, law)
        models(NO_BASIS, NO_BASIS)
        monkeypatch.setattr(evidence_fill, "needs", lambda *a: [])
        v = _new(db, db.merge(author), law)
        assert agent_review.run(db, v).status == "manual"
        monkeypatch.setattr(evidence_fill, "needs", lambda *a: ["evidence"])

        def count() -> int:
            return sum(1 for j in db.scalars(select(Job).where(Job.kind == "kb.evidence_fill", Job.status == "queued"))
                       if json.loads(j.payload).get("version_id") == v.id)

        assert v.id in evidence_fill.backfill(db, "cli").queue and count() == 1
        r = evidence_fill.backfill(db, "cli")
        assert v.id not in r.queue and count() == 1 and r.reasons.get("queued", 0) >= 1
        dry = evidence_fill.backfill(db, "cli", dry_run=True)
        assert v.id not in dry.queue and dry.reasons.get("queued", 0) >= 1


def test_source_url_missing_listed_in_exceptions(lib, models):  # noqa: F811
    """示范法原件没有登记白名单网址：补依据后仍缺，例外清单单列。"""
    (author, _expert, _admin), law = lib
    with SessionLocal() as db:
        models(NO_BASIS, NO_BASIS, {"basis": [], "answers": {}, "sure": False, "note": "候选里没有"})
        v = _new(db, db.merge(author), law)
        assert agent_review.run(db, v).status == "manual"
        ef = _ar(v).findings["evidence_fill"]
        assert ef["source_url"] == "missing" and ef["stuck"]
        rows = [x for x in ingest_run.exceptions(db) if x["kind"] == "source_url"]
        assert any(x["version_id"] == v.id and x["label"] == "补依据后缺白名单来源网址" for x in rows)
        assert ingest_run.exception_kind(db, v) == ""                  # 只列出，到审核页处理，不能在例外清单直接放行


def test_expert_types_not_filled(lib):  # noqa: F811
    with SessionLocal() as db:
        v = db.scalar(select(KbVersion).join(KbItem, KbVersion.item_id == KbItem.id).where(KbItem.doc_type == "REF").limit(1))
        if v is None:
            pytest.skip("库里没有 REF")
        findings = {"agent": "ok", "intake": {"criteria": {"evidenced": {"pass": False}}}}
        orig = v.item.doc_type
        try:
            for t in ("GLD", "TPL", "POL", "SRC"):
                v.item.doc_type = t
                assert evidence_fill.needs(v, findings, []) == []
        finally:
            v.item.doc_type = orig
            db.rollback()


def test_candidates_prefer_cited_document(lib, monkeypatch):  # noqa: F811
    """PG 上库里别的文件的同名条款排在前面时，候选仍取条目所解读文件（ref_document）的条款。"""
    from app.kb import search

    (author, _expert, _admin), law = lib
    with SessionLocal() as db:
        src = _clause(db, law)
        v = _new(db, db.merge(author), law)
        others = [{"doc_id": f"OTHER-{i}", "ref_document": f"别的法{i}", "citation": "第二条"} for i in range(30)]
        seen: list[str] = []

        def fake(_db, _user, q, *, limit, boost_refs=(), **_kw):
            seen.append((q, tuple(boost_refs)))      # 加权的文件排在前面，再按 limit 截断
            mine = [{"doc_id": src.doc_id, "ref_document": law, "citation": "第二条"}]
            return {"items": ((mine + others) if law in boost_refs else (others + mine))[:limit]}

        monkeypatch.setattr(search, "search", fake)
        out = evidence_fill.candidates(db, v)
        assert [c["doc_id"] for c in out] == [src.doc_id] and seen[0][1] == (law,)


def test_job_records_outcome_and_stats_flag_idle(lib, models, monkeypatch, capsys):  # noqa: F811
    """#2110（#1722 P 补充）：每条 kb.evidence_fill 做完记去向（published / sampled / paused / manual / stuck / skipped），
    kb-evidence-fill-stats 按去向计数；做完了却一条没发布（全部暂停、转人工或空跑）判空转，返回 1。"""
    import argparse

    from app.cli import kb as cli_kb

    (author, _expert, _admin), law = lib
    monkeypatch.setattr(get_settings(), "kb_agent_auto_publish", False)
    with SessionLocal() as db:
        src = _clause(db, law)
        models(NO_BASIS, NO_BASIS)
        monkeypatch.setattr(evidence_fill, "needs", lambda *a: [])
        v = _new(db, db.merge(author), law)
        assert agent_review.run(db, v).status == "manual"
        monkeypatch.undo()
        for k, val in {"kb_agent_auto_publish": False, "llm_max_retries": 0,
                       "llm_model_catalog": CATALOG, "llm_base_url": "http://model.internal/v1"}.items():
            monkeypatch.setattr(get_settings(), k, val)
        models(_fill(src.doc_id), FULL, FULL)
        before = evidence_fill.stats(db, hours=24)
        jobs._handlers["kb.evidence_fill"]({"version_id": v.id}, None)
        jobs._handlers["kb.evidence_fill"]({"version_id": v.id}, None)      # 第二遍：已补过，空跑
        log = db.scalars(select(AuditLog).where(AuditLog.action == "kb.evidence_fill_done")
                         .order_by(AuditLog.id.desc()).limit(2)).all()
        assert [json.loads(x.detail)["outcome"] for x in log] == ["skipped", "paused"]
        assert all(v.title not in x.detail for x in log)                   # 不记原文
        after = evidence_fill.stats(db, hours=24)
        delta = {k: after[k] - before.get(k, 0) for k in after}
        assert delta["paused"] == 1 and delta["skipped"] == 1 and delta["published"] == delta["sampled"] == 0
        assert evidence_fill.idle(delta) and not evidence_fill.idle({**delta, "published": 1})
        monkeypatch.setattr(evidence_fill, "stats", lambda db, hours=24: delta)
    assert cli_kb.kb_evidence_fill_stats(argparse.Namespace(hours=24)) == 1
    out = capsys.readouterr().out
    assert "空转" in out and "暂停" in out


def test_no_basis_requeued_after_new_basis_published(lib, models, monkeypatch):  # noqa: F811
    """#2117 B86：补依据卡在“检索不到相近依据”的，之后有新发布的 SRC / REF 就重新排；没有新依据时空跑记原因。"""
    from datetime import datetime, timedelta

    from app.core.db import utcnow

    (author, _expert, _admin), law = lib
    with SessionLocal() as db:
        src = _clause(db, law)
        models(NO_BASIS, NO_BASIS)
        monkeypatch.setattr(evidence_fill, "candidates", lambda db, v: [])
        v = _new(db, db.merge(author), law)
        assert agent_review.run(db, v).status == "manual"
        ef = _ar(v).findings["evidence_fill"]
        assert ef["stuck"] == ["no_basis"] and ef["at"]
        cur = db.get(KbVersion, src.current_version_id)
        old = cur.published_at
        cur.published_at = utcnow() - timedelta(days=3650)
        db.commit()
        try:
            latest = evidence_fill.latest_basis(db)
            assert latest is None or evidence_fill._naive(latest) < evidence_fill._naive(datetime.fromisoformat(ef["at"]))
            assert v.id not in evidence_fill.backlog(db).queue
            jobs._handlers["kb.evidence_fill"]({"version_id": v.id}, None)
            log = db.scalar(select(AuditLog).where(AuditLog.action == "kb.evidence_fill_done")
                            .order_by(AuditLog.id.desc()))
            assert json.loads(log.detail)["outcome"] == "skipped" and json.loads(log.detail)["reason"] == "done"
            cur.published_at = utcnow() + timedelta(seconds=30)          # 新发布的依据
            db.commit()
            assert v.id in evidence_fill.backlog(db).queue
            monkeypatch.undo()
            for k, val in {"kb_sample_fail_max": 1.0, "kb_sample_rate_agent": 1.0, "llm_max_retries": 0,
                           "llm_model_catalog": CATALOG, "llm_base_url": "http://model.internal/v1"}.items():
                monkeypatch.setattr(get_settings(), k, val)
            models(_fill(src.doc_id), FULL, FULL)
            assert evidence_fill.run(db, v) in ("published", "sampled")
            assert _ar(v).findings["evidence_fill"]["basis"] == [src.doc_id]
        finally:
            cur.published_at = old
            db.commit()


def test_confidential_record_keeps_guard_counts_only(monkeypatch):
    """#2143：补依据遇机密级只记命中类别与次数，不记原文。"""
    from types import SimpleNamespace

    v = SimpleNamespace(item=SimpleNamespace(doc_id="KB-X"), version=1, title="示范", summary="", applicability="", body="运维主机 10.20.30.40、10.20.30.41")
    monkeypatch.setattr(evidence_fill, "source_url_ok", lambda db, v: True)
    monkeypatch.setattr(evidence_fill.audit, "record", lambda *a, **k: None)
    rec = evidence_fill.attempt(None, v, ["evidence"])
    assert rec.stuck == ["confidential"] and rec.to_json()["guard"] == {"IP 地址": 2}
    assert "10.20.30.40" not in json.dumps(rec.to_json(), ensure_ascii=False)
    assert "guard" not in evidence_fill.Record(need=["evidence"]).to_json()
