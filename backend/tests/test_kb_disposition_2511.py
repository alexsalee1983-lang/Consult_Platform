"""#2511：整批撤回（#2347，candidate_result=rolled_back）的在审版本，依据原文补全已通过的不再停在“自动发布”——
逐条复核回发布：Agent 抽检已通过的直接回候选，没抽过的 100% 重抽检后回候选（依据层影子期），抽检不通过的驳回回流；
按批次可撤回（撤回的留人工）。"""
import secrets

from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import candidate, source_fill
from app.kb import disposition as dp
from app.models import AuditLog, KbItem, KbReview, KbVersion


def _v(**kw) -> KbVersion:
    item = KbItem(doc_id=f"L1-TST-RB-{secrets.token_hex(3)}", layer="L1", domain="TST", product="SOC",
                  doc_type="SRC", stage="通用", import_key=f"rb-{secrets.token_hex(3)}")
    v = KbVersion(version=1, status="in_review", title="虚拟办法 第一条", body="第一条 虚拟条款", source_type="public",
                  ref_document="虚拟办法", candidate_result="rolled_back", auto_review="agent", **kw)
    v.item = item
    return v


_OK = [{"source_fill": {"stuck": [], "filled": {}}}]


def _make(db, v: KbVersion) -> int:
    db.add(v.item)
    db.flush()
    v.item_id = v.item.id
    db.add(v)
    db.flush()
    db.add(KbReview(version_id=v.id, reviewer=source_fill.REVIEWER, review_role=source_fill.ROLE,
                    decision="approve", comment="虚拟", findings=_OK[0]))
    db.commit()
    return v.id


def _quiet(monkeypatch):
    monkeypatch.setattr(source_fill, "enqueue_daily", lambda db: 0)
    monkeypatch.setattr(candidate, "enabled", lambda: True)


def test_rolled_back_with_fill_approved_goes_republish_not_plain_auto():
    d = dp.classify(_v(), _OK, [source_fill.REVIEWER])
    assert d.kind == dp.AUTO and d.reason == dp.REPUBLISH and d.sub == "resample"
    assert dp.classify(_v(sample_state="passed"), _OK, [source_fill.REVIEWER]).sub == "passed"


def test_rolled_back_sample_failed_rejected_and_human_stays_manual():
    d = dp.classify(_v(sample_state="failed"), _OK, [source_fill.REVIEWER])
    assert d.kind == dp.REJECT and d.reason == dp.RETURNED
    assert dp.classify(_v(), _OK, [source_fill.REVIEWER, "expert1"]).kind == dp.MANUAL


def test_rolled_back_not_escalated_stale_after_two_days():
    st = {"kind": dp.AUTO, "since": "2026-12-01T00:00:00+00:00"}
    assert dp.classify(_v(), _OK, [source_fill.REVIEWER], st).reason == dp.REPUBLISH


def test_republish_dry_run_counts_only(monkeypatch):
    _quiet(monkeypatch)
    with SessionLocal() as db:
        a = _make(db, _v())
        b = _make(db, _v(sample_state="passed"))
        got = dp.republish(db, "cli")
        assert got["total"] >= 2 and not got["applied"]
        assert db.get(KbVersion, a).status == "in_review" and db.get(KbVersion, b).status == "in_review"


def test_execute_republishes_with_full_resample_then_undo_by_batch(monkeypatch):
    _quiet(monkeypatch)
    with SessionLocal() as db:
        a = _make(db, _v())
        b = _make(db, _v(sample_state="passed"))
        c = _make(db, _v(sample_state="failed"))
        out = dp.execute(db, "platform")
        assert out["none"] == 0 and out["republished"] >= 2
        va, vb = db.get(KbVersion, a), db.get(KbVersion, b)
        assert va.status == candidate.STATUS and va.sample_state == "pending" and va.candidate_result == ""
        assert vb.status == candidate.STATUS and vb.sample_state == "passed"
        assert db.get(KbVersion, c).status == "rejected"
        batch = dp.state(db, a)["republish_batch"]
        assert batch.startswith("republish-") and dp.state(db, b)["republish_batch"] == batch
        row = db.scalar(select(AuditLog).where(AuditLog.action == dp.REPUBLISH_ACTION).order_by(AuditLog.id.desc()))
        assert row is not None and "第一条" not in (row.detail or "")
        # 撤回：退回在审、记回 rolled_back，去向留人工，下一轮不再回发布
        assert not dp.undo_returns(db, batch, "cli")["applied"]
        got = dp.undo_returns(db, batch, "cli", apply=True)
        assert got["applied"] and got["total"] >= 2
        va = db.get(KbVersion, a)
        assert va.status == "in_review" and va.candidate_result == "rolled_back"
        dp.execute(db, "platform")
        assert db.get(KbVersion, a).status == "in_review" and dp.state(db, a)["kind"] == dp.MANUAL


def test_cli_republish_dry_run_prints_counts(monkeypatch, capsys):
    import argparse

    from app.cli.kb import kb_disposition_republish

    _quiet(monkeypatch)
    with SessionLocal() as db:
        vid = _make(db, _v())
    assert kb_disposition_republish(argparse.Namespace(apply=False)) == 0
    assert "未写入" in capsys.readouterr().out
    with SessionLocal() as db:
        assert db.get(KbVersion, vid).status == "in_review"
