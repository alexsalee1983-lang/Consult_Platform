"""#2156：核验已全过的在审版本要有人发布；每日回扫带 retry_code；空转不反复排；发布量按 published_at / candidate_since 看。"""
import json
from datetime import timedelta

from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal, utcnow
from app.kb import source_fill, sources
from app.models import AuditLog, Job, KbReview
from app.services import jobs

from .test_kb_source_fill import (  # noqa: F401  _env 是 autouse 夹具
    GOOD,
    _env,
    _fill,
    _fill_jobs,
    _ingest_backlog,
    _job_payload,
    _manual_backlog,
    _model,
    _run_backfill_jobs,
    _versions,
)

CODE = "示范令第9号"


def _add_code(manifest, title):
    """清单补齐文号（或程序规则后来抽到了）：核验全过，不再需要 Agent 补全。"""
    manifest.write_text(manifest.read_text(encoding="utf-8").replace(f"{title},,", f"{title},{CODE},"), encoding="utf-8")


def _finish_fill_jobs(db, title):
    """用例里直接调 run()，任务还挂在排队中；标成做完，免得回扫按“已在补全队列里”不排。"""
    for j in db.scalars(select(Job).where(Job.kind == source_fill.JOB, Job.payload.contains(title))):
        j.status = jobs.DONE
    db.commit()


def test_passed_in_review_versions_are_queued_and_published_without_agent(tmp_path, monkeypatch):
    """方向 b：回扫核到“核验已全过”的在审版本，以前只记原因 passed、不排也不发布，永远留在审。"""
    m = _model(GOOD)
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch)
    _add_code(manifest, title)
    with SessionLocal() as db:
        r = source_fill.src_backfill(db, manifest, src, operator="cli")
        assert [(d.title, failed, n) for d, _, failed, n in r.queue] == [(title, [], 3)] and "passed" not in r.reasons
        log = db.scalar(select(AuditLog).where(AuditLog.action == "kb.source_fill_backfill").order_by(AuditLog.id.desc()))
        assert json.loads(log.detail)["passed"] == 1
        counts = source_fill.run(db, _job_payload(db))
        assert counts == {"published": 3, "manual": 0, "sampled": 3, "skipped": 0}
        assert not m.requests                                   # 不交 Agent、不调模型
        vs = _versions(db, title)
        assert {(v.status, v.auto_review, v.ref_code, v.sample_state) for v in vs} == {("published", "agent", CODE, "pending")}
        f = _fill(db, vs[0])
        assert f.decision == "approve" and f.findings["source_fill"]["code_check"] == "passed"
        assert f.findings["source_fill"]["stuck"] == [] and "核验已全过" in f.comment
        again = source_fill.src_backlog(db, manifest, src)
        assert not again.queue and again.reasons == {"no_review": 1}


def test_partly_published_doc_rest_published_via_prior(tmp_path, monkeypatch):
    """方向 b 的来路之一：补全发布到一半任务被判超时，剩下的在审版本下次回扫经 prior 回填后核验全过。"""
    _model(GOOD)
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch)
    with SessionLocal() as db:
        source_fill.src_backfill(db, manifest, src, operator="cli")
        payload = _job_payload(db)
        assert source_fill.run(db, payload)["published"] == 3
        vs = _versions(db, title)
        for v in vs[1:]:                                        # 后两条当作没来得及处理：仍在审、没有补全记录
            v.status, v.auto_review, v.sample_state, v.published_at = "in_review", "", "", None
            v.item.current_version_id = None
            db.delete(_fill(db, v))
        db.commit()
        _finish_fill_jobs(db, title)
        r = source_fill.src_backfill(db, manifest, src, operator="cli")
        assert [(failed, n) for d, _, failed, n in r.queue if d.title == title] == [([], 2)]
        assert source_fill.run(db, _job_payload(db))["published"] == 2
        assert {v.status for v in _versions(db, title)} == {"published"}
        docs, _ = sources.read_manifest(manifest.read_bytes())    # 新记录照记沿用的补全字段：prior 仍接得上，不会再交 Agent
        assert docs[0].code == "" and source_fill.prior(db, docs[0]).code == CODE


def test_passed_but_returned_or_human_touched_or_paused_stays_with_human(tmp_path, monkeypatch):
    """核验全过也不能绕过人：抽检不通过退回人工的、已有人工审核意见的不排不发布；平台核验自动发布暂停时转人工。"""
    m = _model(GOOD)
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch)
    _add_code(manifest, title)
    with SessionLocal() as db:
        vs = _versions(db, title)
        vs[0].candidate_result = "returned"
        db.add(KbReview(version_id=vs[1].id, reviewer="expert-a", review_role="content", decision="flag", comment="待核"))
        db.commit()
        r = source_fill.src_backfill(db, manifest, src, operator="cli")
        assert [(failed, n) for d, _, failed, n in r.queue if d.title == title] == [([], 1)]
        assert source_fill.run(db, _job_payload(db)) == {"published": 1, "manual": 0, "sampled": 1, "skipped": 0}
        assert [v.status for v in _versions(db, title)] == ["in_review", "in_review", "published"]
        _finish_fill_jobs(db, title)
        again = source_fill.src_backfill(db, manifest, src, operator="cli")
        assert not again.queue and again.reasons == {"passed": 1}
        payload = _job_payload(db)                               # 即使旧任务重跑，也不碰留给人的两条
        assert source_fill.run(db, payload)["reason"] == "no_target"
        assert [v.status for v in _versions(db, title)] == ["in_review", "in_review", "published"]
    (tmp_path / "b").mkdir()
    manifest2, src2, title2 = _manual_backlog(tmp_path / "b", monkeypatch)
    _add_code(manifest2, title2)
    with SessionLocal() as db:
        source_fill.src_backfill(db, manifest2, src2, operator="cli")
        monkeypatch.setattr(get_settings(), "kb_src_auto_publish", False)
        counts = source_fill.run(db, _job_payload(db))
        assert counts["published"] == 0 and counts["manual"] == 3
        assert _fill(db, _versions(db, title2)[0]).findings["source_fill"]["stuck"] == ["paused"]
    assert not m.requests


def test_passed_but_body_differs_stalls_instead_of_requeue_forever(tmp_path, monkeypatch):
    """核验全过但在审条目正文与原件重切对不上的：不发布；一条都没发布时按空转（no_target）记，7 天内回扫不再排。"""
    _model(GOOD)
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch)
    _add_code(manifest, title)
    with SessionLocal() as db:
        for v in _versions(db, title):
            v.body = v.body + "\n（库里的旧切法）"
        db.commit()
        assert len(source_fill.src_backfill(db, manifest, src, operator="cli").queue) == 1
        counts = source_fill.run(db, _job_payload(db))
        assert counts["published"] == 0 and counts["skipped"] == 3
        log = db.scalar(select(AuditLog).where(AuditLog.action == "kb.source_fill").order_by(AuditLog.id.desc()))
        assert json.loads(log.detail)["stuck"] == ["no_target"]
        _finish_fill_jobs(db, title)
        r = source_fill.src_backfill(db, manifest, src, operator="cli")
        assert not r.queue and r.reasons == {"stalled": 1}


def _daily(db, monkeypatch, *, ingest: str = "", batch: str = "") -> list[dict]:
    monkeypatch.setattr(get_settings(), "kb_ingest_dir", ingest)
    monkeypatch.setattr(get_settings(), "kb_batch_dir", batch)
    for j in db.scalars(select(Job).where(Job.kind == source_fill.BACKFILL_JOB,
                                          Job.status.in_((jobs.QUEUED, jobs.RUNNING)))):
        j.status = jobs.DONE
    db.commit()
    n = source_fill.enqueue_daily(db)
    return [json.loads(j.payload) for j in db.scalars(select(Job).where(
        Job.kind == source_fill.BACKFILL_JOB, Job.status == jobs.QUEUED).order_by(Job.id.desc()).limit(n))]


def test_daily_scan_carries_retry_code_and_requeues_pre_b87_code_flags(tmp_path, monkeypatch):
    """方向 a / c'：B87 之前的文号卡点（没记 code_rule）要靠 retry_code 重排一次；每日回扫以前不带，
    回传批次来的条目库内回扫又找不到清单（no_manifest），所以一直不重排。"""
    _model({**GOOD, "code": "示范令第99号"})                    # 编的文号 → 卡在 code
    root, title = _ingest_backlog(tmp_path, monkeypatch)
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    with SessionLocal() as db:
        source_fill.ingest_backfill(db, root, operator="cli")
        assert source_fill.run(db, _job_payload(db))["manual"] == 3
        for r in db.scalars(select(KbReview).where(KbReview.review_role == source_fill.ROLE)):
            if r.version.ref_document == title:                  # 改成 B87 之前的记录：有 code_check、没有 code_rule
                f = dict(r.findings["source_fill"])
                assert f["stuck"] == ["code"] and f.pop("code_rule") == source_fill.CODE_RULE
                r.findings = {"source_fill": f}
        db.commit()
        _finish_fill_jobs(db, title)
        # c' 的成因：库内回扫（CLI 不带 --ingest 时的方式）即使带 retry_code，回传批次的条目也找不到清单
        left = source_fill.src_backlog_db(db, downloads, retry_code=True)
        assert not [q for q in left.queue if q[0].title == title] and left.left.get("no_root", 0) >= 3   # #2345：空下载目录整轮不回扫
        assert not left.marks
        before = _fill_jobs(db, title)
        payloads = _daily(db, monkeypatch, ingest=str(root), batch=str(downloads))
        assert sorted(p["mode"] for p in payloads) == ["db", "ingest"] and all(p["retry_code"] is True for p in payloads)
    assert _run_backfill_jobs(str(tmp_path)) >= 2
    with SessionLocal() as db:
        assert _fill_jobs(db, title) == before + 1
        assert _job_payload(db)["retry_code"] is True
        source_fill.run(db, _job_payload(db))                    # 重跑后记了 code_rule：不再重排（自限）
        assert _fill(db, _versions(db, title)[0]).findings["source_fill"]["code_rule"] == source_fill.CODE_RULE
        _finish_fill_jobs(db, title)
        _daily(db, monkeypatch, ingest=str(root))
    _run_backfill_jobs(str(tmp_path))
    with SessionLocal() as db:
        assert _fill_jobs(db, title) == before + 1


def test_progress_counts_by_publish_time_not_created_at(tmp_path, monkeypatch, capsys):
    """方向 c：自动发布是就地改状态，不新增 kb_versions 行；发布量按 published_at / candidate_since 数，created_at 为 0 不代表没发布。"""
    from app.cli import main

    _model(GOOD)
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch)
    with SessionLocal() as db:
        base = source_fill.progress(db, 24)
        for v in _versions(db, title):
            v.created_at = utcnow() - timedelta(days=3)
        db.commit()
        source_fill.src_backfill(db, manifest, src, operator="cli")
        assert source_fill.run(db, _job_payload(db))["published"] == 3
        got = source_fill.progress(db, 24)
        assert got["published"] == base["published"] + 3 and got["created"] == base["created"] - 3
    capsys.readouterr()
    main(["kb-source-fill-stats", "--batches", "100000"])
    out = capsys.readouterr().out
    assert f"发布 {got['published']}" in out and "published_at" in out and title not in out
