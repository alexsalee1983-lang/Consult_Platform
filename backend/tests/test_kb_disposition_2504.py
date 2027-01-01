"""#2504：知识审核 Agent 已审存疑的不再停在人工卡——按原因类别程序退回起草端（资质边界留人工），
每轮有上限、按批次可撤回；到期重排真的重审；在审超 7 天未流出的看门狗计数。"""
import secrets
from datetime import timedelta

from sqlalchemy import select

from app.core import audit
from app.core.db import SessionLocal, utcnow
from app.kb import agent_review as ar
from app.kb import disposition as dp
from app.kb import source_fill
from app.models import AuditLog, Job, KbItem, KbReview, KbVersion

_OK = {k: {"pass": True, "reason": "虚拟"} for k in ar.CHECKS}


def _v(doc_type: str = "REF", **kw) -> KbVersion:
    item = KbItem(doc_id=f"L1-TST-FR-{secrets.token_hex(3)}", layer="L1", domain="TST", product="SOC",
                  doc_type=doc_type, stage="通用", import_key=f"fr-{secrets.token_hex(3)}")
    v = KbVersion(version=1, status="in_review", title="虚拟条目", body="第一条 虚拟条款", source_type="public",
                  ref_document="虚拟办法", **kw)
    v.item = item
    return v


def _flag(**kw) -> dict:
    checks = {**_OK, "faithful": {"pass": False, "reason": "存疑：漏字"}}
    return {"agent": "ok", "conclusion": "存疑", "checks": checks, "issues": [{"severity": "重要", "problem": "漏字"}],
            "rules_failed": [], "verdict": {"verdict": "include"}, **kw}


def _quiet(monkeypatch):
    monkeypatch.setattr(ar, "eligible", lambda v: v.item.doc_type == "REF")
    monkeypatch.setattr(source_fill, "enqueue_daily", lambda db: 0)


def test_flagged_returns_with_category_not_manual(monkeypatch):
    monkeypatch.setattr(ar, "eligible", lambda v: True)
    d = dp.classify(_v(), [], [ar.REVIEWER], agent_rows=[_flag(rules_failed=["citations"])])
    assert d.kind == dp.REJECT and d.reason == dp.FLAG_RETURN
    assert set(d.sub.split("+")) == {"citations", "faithful"} and "忠于原文" in d.why


def test_flagged_on_boundary_stays_human(monkeypatch):
    monkeypatch.setattr(ar, "eligible", lambda v: True)
    f = _flag(checks={**_OK, "boundary": {"pass": False, "reason": "存疑"}})
    d = dp.classify(_v(), [], [ar.REVIEWER], agent_rows=[f])
    assert d.kind == dp.MANUAL and d.reason == dp.BOUNDARY and d.reason in dp.HUMAN_REASONS


def test_dual_conflict_and_precedence_keep_manual_path(monkeypatch):
    monkeypatch.setattr(ar, "eligible", lambda v: True)
    for f in (_flag(dual={"conflict": True, "second": {"status": "ok"}}), _flag(precedence={"primary": "x"})):
        d = dp.classify(_v(), [], [ar.REVIEWER], agent_rows=[f])
        assert d.kind == dp.MANUAL and d.reason == "agent_flagged"


def test_undone_return_stays_manual(monkeypatch):
    monkeypatch.setattr(ar, "eligible", lambda v: True)
    d = dp.classify(_v(), [], [ar.REVIEWER], {"kind": dp.MANUAL, "since": utcnow().isoformat(), "undone": 1},
                    agent_rows=[_flag()])
    assert d.kind == dp.MANUAL and d.reason == "agent_flagged"


def _make(db, v: KbVersion, f: dict | None = None) -> int:
    db.add(v.item)
    db.flush()
    v.item_id = v.item.id
    db.add(v)
    db.flush()
    if f is not None:
        db.add(KbReview(version_id=v.id, reviewer=ar.REVIEWER, review_role=ar.ROLE, decision="flag", comment="虚拟",
                        findings=f))
    db.commit()
    return v.id


def _clear(db) -> None:
    for vid in db.scalars(select(KbVersion.id).where(KbVersion.status == "in_review")):
        db.get(KbVersion, vid).status = "rejected"
    db.commit()


def test_execute_returns_in_capped_batches_and_undo(monkeypatch):
    _quiet(monkeypatch)
    monkeypatch.setattr(dp, "FLAG_BATCH", 2)
    with SessionLocal() as db:
        _clear(db)
        vids = [_make(db, _v(), _flag()) for _ in range(3)]
        out = dp.execute(db, "platform")
        rejected = [x for x in vids if db.get(KbVersion, x).status == "rejected"]
        assert len(rejected) == 2 and out["flag_returned"] == 2 and out["return_batch"]
        left = next(x for x in vids if x not in rejected)
        assert dp.state(db, left)["kind"] == dp.MANUAL                     # 超上限的留到下一轮
        rv = db.scalar(select(KbReview).where(KbReview.version_id == rejected[0], KbReview.review_role == "platform"))
        assert rv.decision == "reject" and "忠于原文" in rv.comment
        detail = db.scalar(select(AuditLog.detail).where(AuditLog.action == dp.ACTION).order_by(AuditLog.id.desc()))
        assert '"flag_returned": 2' in detail and "漏字" not in detail and "虚拟条目" not in detail
        dp.execute(db, "platform", now=utcnow() + timedelta(hours=1))      # 下一轮另一个批次号
        assert db.get(KbVersion, left).status == "rejected"
        batch = out["return_batch"]
        dry = dp.undo_returns(db, batch, "cli")
        assert dry["total"] == 2 and not dry["applied"] and db.get(KbVersion, rejected[0]).status == "rejected"
        got = dp.undo_returns(db, batch, "cli", apply=True)
        assert got["applied"] and all(db.get(KbVersion, x).status == "in_review" for x in rejected)
        assert db.scalar(select(KbReview).where(KbReview.version_id == rejected[0],
                                                KbReview.review_role == "platform")) is None
        dp.execute(db, "platform")                                           # 撤回后不再被自动退回
        assert all(db.get(KbVersion, x).status == "in_review" for x in rejected)
        assert dp.state(db, rejected[0])["kind"] == dp.MANUAL


def test_deadline_retry_job_is_a_real_rerun(monkeypatch):
    """到期重排 Agent 一次必须带 retry，否则 run 判“已审过”直接跳过（#2504 发现）。"""
    _quiet(monkeypatch)
    with SessionLocal() as db:
        vid = _make(db, _v(), _flag(dual={"conflict": True, "second": {"status": "ok"}}))
        db.add(KbReview(version_id=vid, reviewer=dp.REVIEWER, review_role=dp.ROLE, decision="flag", comment="虚拟",
                        findings={"disposition": {"kind": dp.MANUAL,
                                                  "since": (utcnow() - timedelta(days=9)).isoformat()}}))
        db.commit()
        d = dp.disposition_all(db)[vid]
        assert d.reason == "deadline_retry"
        dp.execute(db, "platform")
        payloads = [j.payload for j in db.scalars(select(Job).where(Job.kind == "kb.agent_review"))
                    if f'"version_id": {vid}' in (j.payload or "")]
        assert payloads and all('"retry": true' in p for p in payloads)


def test_aged_count_and_check_alerts_only_when_not_draining(monkeypatch):
    _quiet(monkeypatch)
    with SessionLocal() as db:
        _clear(db)
        _make(db, _v(doc_type="SOP", submitted_at=utcnow() - timedelta(days=10)))
        _make(db, _v(doc_type="SOP"))
        s = dp.summary(db)
        assert s["aged"] == 1 and s["aged_by_kind"][dp.MANUAL] == 1
        out = dp.execute(db, "platform")
        assert out["aged"] == 1
        assert any("超 7 天未流出 1 条" in x for x in dp.check(db))         # 第一轮：没有上一轮可比，报
        audit.record(db, actor="platform", action=dp.ACTION, result="allowed", total=1, aged=0, stalled=[])
        assert not any("未流出" in x for x in dp.check(db))
        audit.record(db, actor="platform", action=dp.ACTION, result="allowed", total=5, aged=5, stalled=[])
        audit.record(db, actor="platform", action=dp.ACTION, result="allowed", total=3, aged=3, stalled=[])
        assert not any("未流出" in x for x in dp.check(db))                  # 在下降：不报


def test_cli_undo_dry_run(monkeypatch, capsys):
    import argparse

    from app.cli import kb as cli

    rc = cli.kb_disposition_undo(argparse.Namespace(batch="flag-none", apply=False))
    assert rc == 0 and "0 条" in capsys.readouterr().out
