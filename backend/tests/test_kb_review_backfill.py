"""四期 A45：知识待审积压补跑自动审核（kb-review-backfill，只用虚拟数据）。"""
import argparse
import json
import re

from sqlalchemy import delete, select

from app import cli
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.kb import compliance_auto
from app.models import AuditLog, Job, KbReview, KbVersion

from . import test_kb_agent_review as ar
from .test_kb_agent_review import BODY, _submitted

OFFICIAL = "公开资料：https://law.example.gov.cn/a45/1"
lib, model = ar.lib, ar.model


def _backlog(db, author, law, **extra) -> int:
    """模拟 B43 上线前提交的积压：提交时既不交 Agent，也没有合规自动关。"""
    v = _submitted(db, db.merge(author), law, BODY, **extra)
    assert v.status == "in_review" and not v.reviews
    return v.id


def _run(dry: bool = False, limit: int | None = None) -> int:
    return cli.kb_review_backfill(argparse.Namespace(dry_run=dry, limit=limit))


def _agent_jobs(db, vid: int) -> int:
    return sum(1 for j in db.scalars(select(Job).where(Job.kind == "kb.agent_review"))
               if json.loads(j.payload).get("version_id") == vid)


def test_backfill_compliance_auto_and_exceptions(lib, model, monkeypatch, capsys):
    (author, _, _), law = lib
    monkeypatch.setattr(cli.kb, "SessionLocal", SessionLocal)
    monkeypatch.setattr(get_settings(), "kb_agent_auto_publish", False)
    monkeypatch.setattr(get_settings(), "kb_compliance_auto", False)
    with SessionLocal() as db:
        ok = _backlog(db, author, law, source_detail=OFFICIAL)
        bad = _backlog(db, author, law, source_detail="公开资料：https://blog.example.org/a45")
    monkeypatch.setattr(get_settings(), "kb_compliance_auto", True)

    assert _run(dry=True) == 0                                        # dry-run 只打印，不写库
    assert "合规自动关" in capsys.readouterr().out
    with SessionLocal() as db:
        assert not db.get(KbVersion, ok).reviews and not db.get(KbVersion, bad).reviews

    assert _run() == 0
    with SessionLocal() as db:
        assert compliance_auto.auto_passed(db.get(KbVersion, ok))       # 合规待办消失
        b = db.get(KbVersion, bad)
        assert not compliance_auto.auto_passed(b)                       # 例外仍留给知识管理员
        assert any(r.review_role == compliance_auto.FLAG_ROLE for r in b.reviews)
        n = db.scalar(select(KbReview.id).order_by(KbReview.id.desc()))
        log = db.scalar(select(AuditLog).where(AuditLog.action == "kb.review_backfill").order_by(AuditLog.id.desc()))
        assert log is not None and "blog.example" not in log.detail and BODY[:10] not in log.detail

    assert _run() == 0                                                  # 重复跑不重复写
    with SessionLocal() as db:
        assert db.scalar(select(KbReview.id).order_by(KbReview.id.desc())) == n


def test_backfill_enqueues_agent_once(lib, model, monkeypatch):
    (author, _, _), law = lib
    monkeypatch.setattr(cli.kb, "SessionLocal", SessionLocal)
    monkeypatch.setattr(get_settings(), "kb_agent_auto_publish", False)
    monkeypatch.setattr(get_settings(), "kb_compliance_auto", False)
    with SessionLocal() as db:
        vid = _backlog(db, author, law, source_detail=OFFICIAL)
    monkeypatch.setattr(get_settings(), "kb_agent_auto_publish", True)
    monkeypatch.setattr(get_settings(), "kb_compliance_auto", True)

    assert _run(dry=True) == 0
    with SessionLocal() as db:
        assert _agent_jobs(db, vid) == 0
    assert _run() == 0
    assert _run() == 0                                                  # 已在队列里的不重复排
    with SessionLocal() as db:
        assert _agent_jobs(db, vid) == 1
        assert not db.get(KbVersion, vid).reviews                       # 命令里不调模型，不直接判合规


def test_compliance_sample_stats_excludes_superseded(lib, model):
    """#1685：合规自动关抽检窗口与平台核验同口径，作废旧版不占窗口，人工驳回照算。"""
    from app.kb import autopublish

    people, law = lib
    with SessionLocal() as db:
        vs = [_submitted(db, db.merge(people[0]), law, BODY + f"\n补充{i}") for i in range(2)]
        for v in vs:
            db.add(KbReview(version_id=v.id, reviewer=compliance_auto.REVIEWER, review_role=compliance_auto.ROLE,
                            decision="approve", comment=""))
            v.sample_state = "failed"
        db.commit()
        base = compliance_auto.sample_stats(db)["failed"]
        assert base >= 2
        v = vs[0]
        v.status = "rejected"
        db.add(KbReview(version_id=v.id, reviewer=autopublish.PLATFORM, review_role=autopublish.PLATFORM,
                        decision="reject", comment=autopublish.SUPERSEDE_REASON))
        db.commit()
        assert compliance_auto.sample_stats(db)["failed"] == base - 1


def test_backfill_retry_temp_requeues_mock_era_failures(lib, model, monkeypatch, capsys):
    """#2319：mock 期知识审核 Agent 返回解析不了（agent=failed）的在审版本，--retry-temp 排一次重审（幂等），
    去向重排次数归零；Agent 已判存疑的不动；--dry-run 只计数。"""
    from app.kb import agent_review, disposition

    (author, _, _), law = lib
    monkeypatch.setattr(cli.kb, "SessionLocal", SessionLocal)
    monkeypatch.setattr(get_settings(), "kb_agent_auto_publish", False)
    monkeypatch.setattr(get_settings(), "kb_compliance_auto", False)

    def run(dry: bool) -> int:
        return cli.kb_review_backfill(argparse.Namespace(dry_run=dry, limit=None, retry_temp=True))

    def pending() -> int:          # 同一 CI 分片里前面的测试可能留下同类在审版本，按增量断言
        assert run(True) == 0
        return int(re.search(r"待重审 (\d+) 条（只统计", capsys.readouterr().out).group(1))

    with SessionLocal() as db:     # 先清队列再取基数：残留版本若已在队列，基数不计它，清队列后会被计入
        db.execute(delete(Job).where(Job.kind == "kb.agent_review"))
        db.commit()
    base = pending()
    with SessionLocal() as db:
        mock, flagged = _backlog(db, author, law, source_detail=OFFICIAL), _backlog(db, author, law, source_detail=OFFICIAL)
        for vid, f in ((mock, {"agent": "failed", "note": "Agent 返回格式无法解析", "rules_failed": []}),
                       (flagged, {"agent": "ok", "note": "", "rules_failed": [], "issues": [{"x": 1}]})):
            db.add(KbReview(version_id=vid, reviewer=agent_review.REVIEWER, review_role=agent_review.ROLE,
                            decision="flag", comment="存疑", findings=f))
        db.add(KbReview(version_id=mock, reviewer=disposition.REVIEWER, review_role=disposition.ROLE, decision="flag",
                        findings={"disposition": {"kind": "manual", "agent_retry": 3, "deadline_retry": 1}}))
        db.execute(delete(Job).where(Job.kind == "kb.agent_review"))
        db.commit()

    assert pending() == base + 1
    with SessionLocal() as db:
        assert _agent_jobs(db, mock) == 0
    assert run(False) == 0 and run(False) == 0                          # 已在队列的不重复排
    with SessionLocal() as db:
        assert _agent_jobs(db, mock) == 1 and _agent_jobs(db, flagged) == 0
        job = next(j for j in db.scalars(select(Job).where(Job.kind == "kb.agent_review"))
                   if json.loads(j.payload).get("version_id") == mock)
        assert json.loads(job.payload).get("retry") is True
        st = disposition.state(db, mock)
        assert st["agent_retry"] == 0 and "deadline_retry" not in st and st["kind"] == "manual"
        a = db.scalar(select(AuditLog).where(AuditLog.action == "kb.agent_review_retry_temp"))
        assert a is not None and "无法解析" not in a.detail
        db.execute(delete(Job).where(Job.kind == "kb.agent_review"))
        db.commit()
