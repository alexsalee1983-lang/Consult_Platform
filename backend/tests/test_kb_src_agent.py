"""六期 #2506（拆自 #2504）：依据原文 SRC 补知识审核 Agent 准入；已审核通过却没流出的按依据层影子期流出（只用虚拟数据、模拟模型）。

- 公开、来源在官方白名单内的 SRC 交知识审核 Agent：先跑依据原文程序规则（prereview.src_failures），全过才调模型，
  通过即进候选（依据层影子期 KB_CANDIDATE_DAYS_BASIS 天），不再等人工。
- 程序规则没过的不调模型、记 Agent 存疑；来源不在白名单、机密级、投毒、资质用语、国标版权属“须人担责”，标 human_required 并计数。
- 平台初审（platform:prereview，同记 review_role=agent）不算 Agent 已审：A2 的 101 条“初审未见问题”由积压回扫补排。
"""
import argparse
import json

from sqlalchemy import select

from app import cli
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.kb import agent_review, prereview, source_fill
from app.models import Job, KbVersion

from . import test_kb_agent_review as ar
from .test_kb_agent_review import PASS
from .test_kb_prereview import _src

lib, model = ar.lib, ar.model
URL = "https://law.example.gov.cn/a89/src2506"


def _clear_jobs(db, vid: int) -> None:
    for j in db.scalars(select(Job).where(Job.kind == "kb.agent_review")):
        if json.loads(j.payload).get("version_id") == vid:
            db.delete(j)
    db.commit()


def test_src_public_is_eligible_and_queued_on_submit(lib):
    (author, *_), _ = lib
    with SessionLocal() as db:
        v = _src(db, author, url=URL)
        assert agent_review.eligible(v) and agent_review.admission(v) == "agent"
        assert any(json.loads(j.payload).get("version_id") == v.id
                   for j in db.scalars(select(Job).where(Job.kind == "kb.agent_review")))
        v.item.retired = True
        db.commit()


def test_src_switch_off_keeps_prereview(lib, monkeypatch):
    monkeypatch.setattr(get_settings(), "kb_src_agent_review", False)
    (author, *_), _ = lib
    with SessionLocal() as db:
        v = _src(db, author, url=URL)
        assert not agent_review.eligible(v)
        assert any(r.reviewer == prereview.REVIEWER for r in v.reviews)


def test_src_pass_goes_candidate(lib, model, monkeypatch):
    (author, *_), _ = lib
    m = model(PASS)
    monkeypatch.setattr(get_settings(), "kb_candidate_shadow", True)
    monkeypatch.setattr(get_settings(), "kb_sample_rate_agent", 0.0)
    with SessionLocal() as db:
        v = _src(db, author, url=URL)
        out = agent_review.run(db, v)
        assert out.status == "published" and m.requests
        assert v.auto_review == "agent" and v.candidate_since is not None
        r = next(x for x in v.reviews if x.reviewer == agent_review.REVIEWER and x.review_role == agent_review.ROLE)
        assert r.decision == "approve"
        v.item.retired = True
        db.commit()


def test_src_rule_fail_no_model_and_human_required(lib, model):
    (author, *_), _ = lib
    m = model(PASS)
    with SessionLocal() as db:
        v = _src(db, author, code="")                     # 没有文号、来源没有网址（不在白名单）
        out = agent_review.run(db, v)
        assert out.status == "manual" and not m.requests  # 程序规则没过不调模型
        r = next(x for x in v.reviews if x.reviewer == agent_review.REVIEWER and x.review_role == agent_review.ROLE)
        assert r.decision == "flag" and set(r.findings["rules_failed"]) >= {"ref_code", "source"}
        assert r.findings["human_required"] == ["source"]
        assert "来源不在白名单" in r.comment and v.status == "in_review"
        assert agent_review.run(db, v).status == "skipped"   # 幂等：已审过


def test_prereview_approved_backlog_requeued(lib, monkeypatch, capsys):
    """A2：初审未见问题、等专家认可的 SRC 不算 Agent 已审，积压回扫补排；dry-run 打印准入分布。"""
    (author, *_), _ = lib
    monkeypatch.setattr(cli.kb, "SessionLocal", SessionLocal)
    monkeypatch.setattr(get_settings(), "kb_src_agent_review", False)
    with SessionLocal() as db:
        v = _src(db, author, url=URL)                     # 模拟准入前提交：只有平台初审 approve
        assert next(r for r in v.reviews if r.review_role == "agent").decision == "approve"
        vid = v.id
    monkeypatch.setattr(get_settings(), "kb_src_agent_review", True)
    with SessionLocal() as db:
        _clear_jobs(db, vid)
        assert vid in {x.id for x in source_fill.backlog(db)}
    assert cli.kb_agent_backfill(argparse.Namespace(dry_run=True)) == 0
    out = capsys.readouterr().out
    assert "在审准入" in out and "交知识审核 Agent" in out and "已审核通过未流出" in out
    assert cli.kb_agent_backfill(argparse.Namespace(dry_run=False)) == 0
    with SessionLocal() as db:
        assert any(json.loads(j.payload).get("version_id") == vid
                   for j in db.scalars(select(Job).where(Job.kind == "kb.agent_review")))
        db.get(KbVersion, vid).item.retired = True
        db.commit()


def test_admission_level3_is_human(lib):
    (author, *_), law = lib
    with SessionLocal() as db:
        v = ar._submitted(db, db.merge(author), law, ar.BODY, level3=True, doc_type="GLD", title="示范黄金样例")
        assert agent_review.admission(v) == "level3"
        assert agent_review.ADMISSION["level3"].startswith("须人担责")


def test_tpl_prereview_advice_approved_flows_when_auto_publish(lib, model, monkeypatch):
    """A2（TPL 1 条）：自动发布打开前只出初审意见且未见问题的模板，打开后不算已审，积压回扫重审即进候选。"""
    (author, *_), law = lib
    model(PASS)
    monkeypatch.setattr(get_settings(), "kb_candidate_shadow", True)
    monkeypatch.setattr(get_settings(), "kb_sample_rate_agent", 0.0)
    monkeypatch.setattr(get_settings(), "kb_prereview_auto_publish", False)
    with SessionLocal() as db:
        v = ar._submitted(db, db.merge(author), law, ar.BODY, doc_type="TPL", title="示范模板2506")
        assert agent_review.prereview(v)
        agent_review.run(db, v)
        r = next(x for x in v.reviews if x.reviewer == agent_review.REVIEWER and x.review_role == agent_review.ROLE)
        assert r.decision == "approve" and r.findings["level"] == "prereview" and v.status == "in_review"
        assert agent_review.reviewed(v)
        monkeypatch.setattr(get_settings(), "kb_prereview_auto_publish", True)
        assert not agent_review.reviewed(v) and v.id in {x.id for x in source_fill.backlog(db)}
        out = agent_review.run(db, v)
        assert out.status == "published" and v.candidate_since is not None
        v.item.retired = True
        db.commit()
