"""#2468：抽检选样死锁——待抽检（sample_state=pending）按去向归类、来源为空按规则归人工，
坏条目不拖垮整批，租期已过的执行中任务不再占着版本。"""
import json
from datetime import timedelta

from sqlalchemy import delete, select

from app.core.db import SessionLocal, utcnow
from app.kb import agent_sample
from app.models import Job, KbReview
from app.services import jobs

from .test_kb_agent_sample import OK, _env, _model, _published  # noqa: F401  _env：同一套开关（自动使用）


def _clear_jobs(db) -> None:
    db.execute(delete(Job).where(Job.kind == agent_sample.JOB))
    db.commit()


def test_pending_platform_selected_and_empty_source_classified(tmp_path):
    """平台核验待抽检的能被选中并入队；来源为空（人审版本被合规关 / 认可类抽中）的归人工抽检，不入 Agent 队列。"""
    with SessionLocal() as db:
        vs, _ = _published(tmp_path, db)
        _clear_jobs(db)
        vs[2].auto_review = ""
        vs[1].reviews.append(KbReview(reviewer=agent_sample.REVIEWER, review_role=agent_sample.ROLE, decision="flag",
                                      comment="Agent 抽检：拿不准", findings={"verdict": "unsure",
                                                                         "note": "拿不准，转人工抽检"}))
        db.commit()
        due = {v.id for v in agent_sample.due(db)}
        assert vs[0].id in due and vs[1].id not in due and vs[2].id not in due
        assert agent_sample.reason(vs[0], set()) == "due"
        assert agent_sample.reason(vs[1], set()) == "agent_unsure"
        assert agent_sample.reason(vs[2], set()) == "human_rule"
        agent_sample.enqueue(db, "platform")
        assert vs[0].id in agent_sample.active_ids(db)
        assert agent_sample.reason(vs[0], agent_sample.active_ids(db)) == "busy"
        got = agent_sample.breakdown(db)
        assert set(got) <= set(agent_sample.REASONS) and sum(got.values()) >= 3


def test_off_queue_and_retired_pending_classified(tmp_path):
    """不是现行也不是候选的（被新版取代、退回在审）、已下线的待抽检分开归类，不算 Agent 可跑。"""
    with SessionLocal() as db:
        vs, _ = _published(tmp_path, db)
        vs[0].item.current_version_id = None
        vs[1].item.retired = True
        db.commit()
        assert agent_sample.reason(vs[0], set()) == "off_queue"
        assert agent_sample.reason(vs[1], set()) == "retired"


def test_expired_running_job_does_not_hold_versions(tmp_path):
    """防卡死：执行中但租期已过（worker 挂了）的任务不再算占着版本，每日补排能重新排上。"""
    with SessionLocal() as db:
        vs, _ = _published(tmp_path, db)
        ids = {v.id for v in vs}
        for j in db.scalars(select(Job).where(Job.kind == agent_sample.JOB)):
            j.status, j.locked_until = jobs.RUNNING, utcnow() - timedelta(minutes=5)
        db.commit()
        assert not ids & agent_sample.active_ids(db)
        for j in db.scalars(select(Job).where(Job.kind == agent_sample.JOB)):
            j.locked_until = utcnow() + timedelta(minutes=5)
        db.commit()
        assert ids <= agent_sample.active_ids(db)
        _clear_jobs(db)


def test_one_bad_version_does_not_fail_batch(tmp_path, monkeypatch):
    """防卡死：一条抽检抛异常不拖垮整批（否则每天补排同一批、同一条又失败），其余照常判。"""
    _model(OK)
    with SessionLocal() as db:
        vs, _ = _published(tmp_path, db)
        real = agent_sample.check

        def flaky(db_, v):
            if v.id == vs[0].id:
                raise RuntimeError("示范异常")
            return real(db_, v)

        monkeypatch.setattr(agent_sample, "check", flaky)
        got = agent_sample.run_batch(db, [v.id for v in vs])
        assert got == {"error": 1, "passed": 2}
        db.refresh(vs[0])
        assert vs[0].sample_state == "pending" and agent_sample.reason(vs[0], set()) == "due"


def test_cli_why_prints_counts_only(tmp_path, capsys):
    """kb-sample-agent --why：只读、只输出各去向条数（JSON），不排任务、不带条目内容。"""
    import argparse

    from app import cli

    with SessionLocal() as db:
        _published(tmp_path, db)
        _clear_jobs(db)
    assert cli.kb_sample_agent(argparse.Namespace(dry_run=False, why=True)) == 0
    out = json.loads(capsys.readouterr().out)
    assert set(out["by_reason"]) <= set(agent_sample.REASONS) and out["total"] == sum(out["by_reason"].values())
    with SessionLocal() as db:
        assert db.scalar(select(Job).where(Job.kind == agent_sample.JOB)) is None
