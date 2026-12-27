"""#2243：版本被驳回（平台去向、审核 Agent 先判、人工退回）后状态必须落为 rejected，不留在 in_review。"""
import secrets

from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import autopublish, candidate, ingest_run
from app.kb import disposition as dp
from app.models import KbItem, KbReview, KbVersion


def _make(db, status: str = "in_review") -> int:
    item = KbItem(doc_id=f"L1-TST-REJ-{secrets.token_hex(3)}", layer="L1", domain="TST", product="SOC",
                  doc_type="SRC", stage="通用", import_key=f"rej-{secrets.token_hex(3)}")
    db.add(item)
    db.flush()
    v = KbVersion(item_id=item.id, version=1, status=status, title="虚拟办法 第一条", body="第一条 虚拟条款",
                  source_type="public", ref_document="虚拟办法")
    db.add(v)
    db.commit()
    return v.id


def _reject_elsewhere(vid: int, reviewer: str, role: str) -> None:
    """另一个会话（另一个 worker 任务）把版本驳回并提交。"""
    with SessionLocal() as other:
        v = other.get(KbVersion, vid)
        other.add(KbReview(version_id=vid, reviewer=reviewer, review_role=role, decision="reject", comment="虚拟驳回"))
        v.status = "rejected"
        other.commit()


def test_stale_candidate_return_does_not_reopen_rejected_version():
    """会话不在提交后过期（expire_on_commit=False）：抽检任务手里的旧对象仍是候选，不能把已驳回的改回在审。"""
    with SessionLocal() as db:
        vid = _make(db, candidate.STATUS)
        v = db.get(KbVersion, vid)
        assert v.status == candidate.STATUS
        _reject_elsewhere(vid, autopublish.PLATFORM, autopublish.PLATFORM)
        candidate.return_to_review(db, v, "platform:sample", "sample_failed")
    with SessionLocal() as db:
        assert db.get(KbVersion, vid).status == "rejected"


def test_stale_withdraw_does_not_reopen_rejected_version():
    with SessionLocal() as db:
        vid = _make(db, "published")
        v = db.get(KbVersion, vid)
        _reject_elsewhere(vid, "agent:kb-reviewer", "agent")
        assert ingest_run.withdraw(db, v, "platform:sample", ingest_run.WITHDRAWN) is False
    with SessionLocal() as db:
        assert db.get(KbVersion, vid).status == "rejected"


def _inconsistent(db, reviewer: str, role: str) -> int:
    vid = _make(db)
    db.add(KbReview(version_id=vid, reviewer=reviewer, review_role=role, decision="reject", comment="虚拟驳回"))
    db.commit()
    return vid


def test_reconcile_fixes_in_review_with_reject_from_each_entry():
    """存量：平台驳回 / 审核 Agent 先判退回 / 人工退回已记下、状态却仍在审的，运维命令修正；dry-run 不写。"""
    with SessionLocal() as db:
        ids = [_inconsistent(db, autopublish.PLATFORM, autopublish.PLATFORM),
               _inconsistent(db, "agent:kb-reviewer", "agent"),
               _inconsistent(db, "expert1", "content"),
               _inconsistent(db, "admin1", "compliance")]
        sample = _inconsistent(db, "expert1", "sample")          # 候选抽检不通过退回人工是正常在审，不动
        got = dp.reconcile_rejected(db, "cli", apply=False)
        assert set(ids) <= set(got["versions"]) and sample not in got["versions"]
        assert all(db.get(KbVersion, i).status == "in_review" for i in ids)
        dp.reconcile_rejected(db, "cli", apply=True)
    with SessionLocal() as db:
        assert all(db.get(KbVersion, i).status == "rejected" for i in ids)
        assert db.get(KbVersion, sample).status == "in_review"
        assert not set(ids) & set(dp.reconcile_rejected(db, "cli", apply=False)["versions"])


def test_execute_rejects_again_when_state_says_reject_but_still_in_review():
    """去向状态已记“驳回”但版本仍在审（状态没落）：下一轮照样驳回，不因“去向没变”卡住。"""
    with SessionLocal() as db:
        vid = _make(db)
        db.get(KbVersion, vid).body = "管理员口令 password=Abcdef123456!"
        db.add(KbReview(version_id=vid, reviewer=dp.REVIEWER, review_role=dp.ROLE, decision="flag",
                        comment="在审去向：驳回", findings={"disposition": {"kind": dp.REJECT, "why": "机密级"}}))
        db.commit()
        dp.execute(db, "platform")
    with SessionLocal() as db:
        assert db.get(KbVersion, vid).status == "rejected"
        r = db.scalar(select(KbReview).where(KbReview.version_id == vid, KbReview.reviewer == autopublish.PLATFORM))
        assert r is not None and r.decision == "reject"


def test_cli_reject_reconcile_dry_run_then_apply(capsys):
    from app.cli import main

    with SessionLocal() as db:
        vid = _inconsistent(db, autopublish.PLATFORM, autopublish.PLATFORM)
    assert main(["kb-reject-reconcile"]) == 0
    assert "只列出" in capsys.readouterr().out
    with SessionLocal() as db:
        assert db.get(KbVersion, vid).status == "in_review"
    assert main(["kb-reject-reconcile", "--apply"]) == 0
    with SessionLocal() as db:
        assert db.get(KbVersion, vid).status == "rejected"
