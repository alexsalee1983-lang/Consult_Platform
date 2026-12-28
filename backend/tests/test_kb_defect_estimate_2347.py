"""#2347 处置第 1、3 条：抽检不通过按 原因×来源×类型×批次 计数（只读、不带原文）；已发布依据层随机抽 N 条
估缺陷率，只估不生效（不写 kb_reviews、不改 sample_state、不进暂停窗口）。只用虚拟条目；模型用本地 mock。"""
import argparse
import json

from sqlalchemy import select

from app import cli
from app.core.db import SessionLocal
from app.kb import agent_sample, autopublish, defect_estimate
from app.models import AuditLog, Job, KbReview, KbVersion

from .test_kb_agent_sample import BAD, OK, _model, _published  # noqa: F401  复用 autouse 环境与示范批次
from .test_kb_agent_sample import _env  # noqa: F401


def test_fail_table_counts_reason_source_type_batch_without_text(tmp_path):
    _model(BAD)
    with SessionLocal() as db:
        vs, _ = _published(tmp_path, db)
        for v in vs:
            v.batch_key = "B-P2347A"
        db.commit()
        assert agent_sample.check(db, vs[0]) == "failed"
        vs[1].sample_state = "failed"                       # 人工抽检判的不通过
        db.commit()
        t = defect_estimate.fail_table(db)
    mine = [r for r in t["table"] if r["batch"] == "B-P2347A"]
    assert {(r["reason"], r["source"], r["doc_type"], r["count"]) for r in mine} == {
        (agent_sample.CHECKS["single"], "平台核验", "SRC", 1), (defect_estimate.HUMAN, "平台核验", "SRC", 1)}
    assert {"batch": "B-P2347A", "failed": 2} in t["batches"]
    assert "串入" not in json.dumps(t, ensure_ascii=False)


def test_estimate_judges_published_basis_without_side_effects(tmp_path, capsys):
    _model(BAD)
    with SessionLocal() as db:
        vs, _ = _published(tmp_path, db)
        for v in vs:
            v.sample_state = "passed"
        db.commit()
        ids = {v.id for v in vs}
        assert ids <= set(defect_estimate.population(db))
        before = autopublish.sample_stats(db)
        reviews = db.query(KbReview).count()
    assert cli.kb_sample_analysis(argparse.Namespace(report="", estimate=10_000, seed=7, dry_run=False)) == 0
    run = capsys.readouterr().out.split("轮次 ")[1].split("：")[0]
    with SessionLocal() as db:
        payloads = [json.loads(p) for p in db.scalars(select(Job.payload).where(Job.kind == defect_estimate.JOB))]
        mine = [p for p in payloads if p["run"] == run]
        assert all(len(p["version_ids"]) <= agent_sample.ENQUEUE_BATCH for p in mine)
        assert ids <= {i for p in mine for i in p["version_ids"]}
        assert defect_estimate.run_batch(db, run, sorted(ids))["failed"] == len(ids)
        for v in db.scalars(select(KbVersion).where(KbVersion.id.in_(ids))):
            assert v.sample_state == "passed" and v.status == "published"     # 不生效、不撤回
        assert db.query(KbReview).count() == reviews                          # 不写 kb_reviews
        after = autopublish.sample_stats(db)
        assert (after["checked"], after["failed"]) == (before["checked"], before["failed"])   # 不进暂停窗口
        logs = list(db.scalars(select(AuditLog.detail).where(AuditLog.action == defect_estimate.ACTION)))
        assert logs and not any("串入" in d or "抽检制度" in d for d in logs)                # 不记理由与正文
        r = defect_estimate.report(db, run)
    assert r["failed"] >= len(ids) and r["defect_rate"] > 0 and r["ci95"][0] <= r["defect_rate"] <= r["ci95"][1]
    assert r["by_check"][agent_sample.CHECKS["single"]] >= len(ids) and r["by_type"]["SRC"]["failed"] >= len(ids)


def test_wilson_interval():
    lo, hi = defect_estimate.wilson(15, 300)
    assert 0.03 < lo < 0.05 < hi < 0.09
    assert defect_estimate.wilson(0, 0) == (0.0, 0.0)


def test_cli_fail_table_and_dry_run(capsys):
    assert cli.kb_sample_analysis(argparse.Namespace(report="", estimate=None, seed=None, dry_run=False)) == 0
    assert '"top2_share"' in capsys.readouterr().out
    assert cli.kb_sample_analysis(argparse.Namespace(report="", estimate=300, seed=None, dry_run=True)) == 0
    assert "只统计，未排队" in capsys.readouterr().out
