"""六期 #1173 分层抽检：依据原文（auto_review=platform）的抽检交知识审核 Agent，拿不准转人工，校准不达标退回全人工。"""
import hashlib
import json
import uuid

import httpx
import pytest
from sqlalchemy import delete, select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.kb import agent_sample, autopublish
from app.models import AuditLog, Job, KbReview, KbVersion, User
from app.services import gateway

from .conftest import create_user

LAW = "示范条例\n第一条 为了规范示范抽检，制定本条例。\n第二条 运营者应当建立抽检制度。\n第三条 本条例自公布之日起施行。\n"
HEAD = "文件名,名称,文号/标准号,现行状态,原网址,获取方式,sha256\n"
OK = {"checks": {k: {"pass": True, "reason": "一致"} for k in agent_sample.CHECKS}, "verdict": "passed", "problem": ""}
BAD = {"checks": {**OK["checks"], "single": {"pass": False, "reason": "含下一条内容"}}, "verdict": "failed",
       "problem": "第二条末尾串入了第三条的文字"}
UNSURE = {"checks": OK["checks"], "verdict": "unsure", "problem": ""}
TWO_FAMILIES = json.dumps({"models": [{"id": "ds-s", "family": "deepseek", "tier": "standard"},
                                      {"id": "glm-s", "family": "glm", "tier": "standard"}]})


class _Model:
    def __init__(self, reply: dict):
        self.reply, self.requests = json.dumps(reply, ensure_ascii=False), []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "glm-s"}]})
        self.requests.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": self.reply}}], "usage": {}})


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    s = get_settings()
    for k, v in {"kb_sample_fail_max": 1.0, "kb_sample_rate_src": 1.0, "kb_sample_agent_src": True,
                 "kb_sample_agent_calibrate_rate": 0.0, "kb_sample_agent_accuracy_min": 0.0,
                 "llm_base_url": "http://model.internal/v1", "llm_model_catalog": TWO_FAMILIES}.items():
        monkeypatch.setattr(s, k, v)
    yield
    gateway.set_transport(None)


def _model(reply: dict) -> _Model:
    m = _Model(reply)
    gateway.set_transport(httpx.MockTransport(m.handler))
    return m


def _published(tmp_path, db) -> tuple[list[KbVersion], User]:
    """跑一批依据原文自动发布（全部抽中），返回版本和一位不是导入人的知识专家。"""
    op, checker = (create_user(("knowledge_expert",))[0] for _ in range(2))
    title = f"示范抽检条例{uuid.uuid4().hex[:6]}"
    data = LAW.replace("第一条 ", f"第一条 （{title}）", 1).encode()
    src = tmp_path / "src"
    src.mkdir(parents=True)
    (src / "a.txt").write_bytes(data)
    manifest = tmp_path / "list.csv"
    manifest.write_text(HEAD + f"a.txt,{title},示范令第2号,现行,https://www.example.gov.cn/2,已下载,"
                        f"{hashlib.sha256(data).hexdigest()}\n", encoding="utf-8")
    r = autopublish.run(db, db.scalar(select(User).where(User.username == op)), manifest, src)
    assert r.docs[0].published == 3 and len(r.sampled) == 3
    vs = list(db.scalars(select(KbVersion).where(KbVersion.ref_document == title).order_by(KbVersion.id)))
    return vs, db.scalar(select(User).where(User.username == checker))


def test_platform_sample_by_agent_passes_and_fails(tmp_path):
    m = _model(OK)
    with SessionLocal() as db:
        vs, _ = _published(tmp_path, db)
        job = db.scalar(select(Job).where(Job.kind == agent_sample.JOB).order_by(Job.id.desc()))
        assert sorted(json.loads(job.payload)["version_ids"]) == [v.id for v in vs]      # 开启时每批自动排队
        assert agent_sample.check(db, vs[0]) == "passed" and vs[0].sample_state == "passed"
        assert m.requests[0]["model"] == "glm-s"                                     # 审核家族
        sent = m.requests[0]["messages"][-1]["content"]
        assert "建立抽检制度" in sent and "上一条" in sent and "下一条" in sent
        r = next(x for x in vs[0].reviews if x.review_role == agent_sample.ROLE)
        assert (r.reviewer, r.decision, r.findings["model_family"]) == ("agent:kb-reviewer", "approve", "glm")
        assert agent_sample.check(db, vs[0]) == "skipped"                             # 不重复抽检
        _model(BAD)
        before = autopublish.sample_stats(db)["failed"]
        assert agent_sample.check(db, vs[1]) == "failed" and vs[1].sample_state == "failed"
        assert autopublish.sample_stats(db)["failed"] == before + 1                   # 计入不通过率与暂停
        log = db.scalar(select(AuditLog).where(AuditLog.action == "kb.sample", AuditLog.actor == "agent:kb-reviewer")
                        .order_by(AuditLog.id.desc()))
        detail = json.loads(log.detail)
        assert detail["decision"] == "fail" and detail["model_family"] == "glm"
        assert "串入" not in log.detail and "抽检制度" not in log.detail               # 不记原文和理由


def test_unsure_and_same_family_go_to_humans(tmp_path, monkeypatch):
    _model(UNSURE)
    with SessionLocal() as db:
        vs, checker = _published(tmp_path, db)
        assert agent_sample.check(db, vs[0]) == "unsure" and vs[0].sample_state == "pending"
        assert vs[0] in autopublish.sample_queue(db) and not agent_sample.eligible(vs[0])
        assert autopublish.sample_check(db, checker, vs[0], "pass").sample_state == "passed"   # 人工照常抽检
        # 同家族：版本记的起草家族是 glm，目录里只有 glm 时降级 → 不下结论
        monkeypatch.setattr(get_settings(), "llm_model_catalog",
                            json.dumps({"models": [{"id": "glm-s", "family": "glm", "tier": "standard"}]}))
        vs[1].model_family = "glm"
        db.commit()
        _model(OK)
        assert agent_sample.check(db, vs[1]) == "unsure" and vs[1].sample_state == "pending"
        r = next(x for x in vs[1].reviews if x.review_role == agent_sample.ROLE)
        assert r.decision == "flag" and "同家族" in r.comment


def test_agent_reviewed_basis_by_agent_other_layers_manual(tmp_path):
    """#2308（负责人 12-28）：依据层 auto_review=agent 的候选也由 Agent 抽检；方法层、经验层仍人工抽检。"""
    m = _model(OK)
    with SessionLocal() as db:
        vs, _ = _published(tmp_path, db)
        vs[0].auto_review = "agent"                     # 依据层（SRC）、知识审核 Agent 自动发布的
        vs[1].auto_review = "agent"
        vs[1].item.doc_type = "MTD"                     # 方法层：仍人工
        db.commit()
        assert agent_sample.eligible(vs[0]) and vs[0] in agent_sample.due(db)
        assert not agent_sample.eligible(vs[1]) and vs[1] not in agent_sample.due(db)
        assert agent_sample.check(db, vs[1]) == "skipped" and vs[1].sample_state == "pending"
        assert agent_sample.check(db, vs[0]) == "passed" and vs[0].sample_state == "passed"
        assert m.requests[-1]["model"] == "glm-s"


def test_agent_reviewed_basis_avoids_review_families(tmp_path, monkeypatch):
    """#2308：抽检模型须避开起草家族和知识审核 Agent 审过的家族；没有不同家族的模型仍转人工。"""
    m = _model(OK)
    with SessionLocal() as db:
        vs, _ = _published(tmp_path, db)
        for v in vs[:2]:
            v.auto_review = "agent"
        vs[0].reviews.append(KbReview(reviewer="agent:kb-reviewer", review_role="agent", decision="approve",
                                      comment="知识审核 Agent", findings={"model_family": "deepseek"}))
        vs[1].model_family = "deepseek"
        vs[1].reviews.append(KbReview(reviewer="agent:kb-reviewer", review_role="agent", decision="approve",
                                      comment="知识审核 Agent", findings={"model_family": "deepseek",
                                                                      "dual": {"second": {"family": "glm"}}}))
        db.commit()
        assert agent_sample.avoid_families(vs[0]) == {"deepseek"}
        assert agent_sample.avoid_families(vs[1]) == {"deepseek", "glm"}
        assert agent_sample.check(db, vs[0]) == "passed" and m.requests[-1]["model"] == "glm-s"
        assert agent_sample.check(db, vs[1]) == "unsure" and vs[1].sample_state == "pending"   # 两家都审过：转人工
        r = next(x for x in vs[1].reviews if x.review_role == agent_sample.ROLE)
        assert r.decision == "flag" and "同家族" in r.comment and not agent_sample.eligible(vs[1])


def test_disabled_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "kb_sample_agent_src", False)
    with SessionLocal() as db:
        vs, _ = _published(tmp_path, db)
        assert agent_sample.enqueue(db, "t") is None and agent_sample.check(db, vs[0]) == "skipped"


def test_calibration_falls_back_to_manual(tmp_path, monkeypatch):
    """校准抽中：#2332 方案 B 先按 Agent 结论生效，知识专家事后复核比对；不一致撤回生效；一致率低于下限自动退回全人工。"""
    monkeypatch.setattr(get_settings(), "kb_sample_agent_calibrate_rate", 1.0)
    _model(OK)
    with SessionLocal() as db:
        picked = []
        while len(picked) < agent_sample.CALIB_MIN:
            vs, checker = _published(tmp_path / uuid.uuid4().hex[:6], db)
            for v in vs:
                assert agent_sample.check(db, v) == "calibration" and v.sample_state == "passed"   # 先生效
                picked.append((v, checker))
        for v, checker in picked[:agent_sample.CALIB_MIN]:
            autopublish.sample_check(db, checker, v, "fail", "条文与原件不一致")    # 专家与 Agent 结论不一致
            assert v.sample_state == "failed"                                         # 撤回 Agent 的生效
        monkeypatch.setattr(get_settings(), "kb_sample_agent_accuracy_min", 0.9)
        acc = agent_sample.accuracy(db)
        assert acc["fallback"] and acc["checked"] >= agent_sample.CALIB_MIN
        on, why = agent_sample.enabled(db)
        assert not on and "退回全人工" in why
        rest = [v for v, _ in picked[agent_sample.CALIB_MIN:]] or _published(tmp_path / "x", db)[0]
        db.execute(delete(KbReview).where(KbReview.version_id == rest[0].id,
                                                     KbReview.review_role == agent_sample.ROLE))
        rest[0].sample_state = "pending"                                          # 方案 B 下已先生效，还原成待抽检
        db.commit()
        db.refresh(rest[0])
        assert agent_sample.check(db, rest[0]) == "skipped" and rest[0].sample_state == "pending"
        assert agent_sample.enqueue(db, "t") is None


def test_cli_kb_sample_agent(tmp_path, monkeypatch, capsys):
    """运维命令 kb-sample-agent：关闭时报原因返回 1；--dry-run 只报数；开启时排一次批量任务。"""
    import argparse

    from app import cli

    _model(OK)
    with SessionLocal() as db:
        vs, _ = _published(tmp_path, db)
        db.execute(delete(Job).where(Job.kind == agent_sample.JOB))
        db.commit()
    monkeypatch.setattr(get_settings(), "kb_sample_agent_src", False)
    assert cli.kb_sample_agent(argparse.Namespace(dry_run=False)) == 1
    assert "未排队：KB_SAMPLE_AGENT_SRC=false" in capsys.readouterr().out
    monkeypatch.setattr(get_settings(), "kb_sample_agent_src", True)
    assert cli.kb_sample_agent(argparse.Namespace(dry_run=True)) == 0
    with SessionLocal() as db:
        assert db.scalar(select(Job).where(Job.kind == agent_sample.JOB)) is None
    assert cli.kb_sample_agent(argparse.Namespace(dry_run=False)) == 0
    assert "已排队" in capsys.readouterr().out
    with SessionLocal() as db:
        job = db.scalar(select(Job).where(Job.kind == agent_sample.JOB))
        assert set(json.loads(job.payload)["version_ids"]) >= {v.id for v in vs}


def test_enqueue_splits_large_batch_under_payload_limit():
    """#1694：全量待抽检（试用机 1299 条）超过任务载荷上限，按批排多个任务，不丢 id。"""
    from app.services import jobs

    ids = list(range(100000, 101299))
    with SessionLocal() as db:
        db.execute(delete(Job).where(Job.kind == agent_sample.JOB))
        db.commit()
        assert agent_sample.enqueue(db, "t", ids) is not None
        got = [json.loads(j.payload)["version_ids"] for j in db.scalars(select(Job).where(Job.kind == agent_sample.JOB))]
        db.execute(delete(Job).where(Job.kind == agent_sample.JOB))
        db.commit()
    assert len(got) >= 2 and sorted(i for b in got for i in b) == ids
    assert all(len(json.dumps({"version_ids": b}).encode()) <= jobs.MAX_PAYLOAD for b in got)


def test_model_failure_flag_can_be_rejudged_but_unsure_stays_manual(tmp_path, monkeypatch):
    """#2117 B86：模型失败没下结论的可重判（最多 RETRY 次），Agent 真拿不准的仍留人工。"""
    monkeypatch.setattr(get_settings(), "llm_max_retries", 0)
    gateway.set_transport(httpx.MockTransport(lambda r: httpx.Response(500, json={})))
    with SessionLocal() as db:
        vs, _ = _published(tmp_path, db)
        assert agent_sample.check(db, vs[0]) == "unsure" and agent_sample.eligible(vs[0])
        _model(OK)
        assert agent_sample.check(db, vs[0]) == "passed" and vs[0].sample_state == "passed"
        _model(UNSURE)
        assert agent_sample.check(db, vs[1]) == "unsure" and not agent_sample.eligible(vs[1])
        gateway.set_transport(httpx.MockTransport(lambda r: httpx.Response(500, json={})))
        for _ in range(agent_sample.RETRY + 1):
            agent_sample.check(db, vs[2])
        assert not agent_sample.eligible(vs[2])                      # 重判满 RETRY 次，留人工


def test_daily_enqueue_backfills_pending_without_duplicates(tmp_path):
    """#2117 B86：每日补排平台核验抽检积压；已在排队任务里的版本不重复排。"""
    from app.services import jobs

    with SessionLocal() as db:
        vs, _ = _published(tmp_path, db)
        ids = {v.id for v in vs}
        assert ids <= agent_sample.active_ids(db)
        before = db.scalar(select(Job.id).order_by(Job.id.desc()).limit(1))
        agent_sample.enqueue(db, "platform")
        new = [json.loads(j.payload)["version_ids"] for j in db.scalars(select(Job).where(Job.kind == agent_sample.JOB,
                                                                                          Job.id > before))]
        assert not ids & {x for p in new for x in p}
        for j in db.scalars(select(Job).where(Job.kind == agent_sample.JOB, Job.status == jobs.QUEUED)):
            j.status = jobs.DONE                                     # 模拟排过的任务跑完了却没判（如 worker 挂了）
        db.commit()
        agent_sample.enqueue(db, "platform")
        assert ids <= agent_sample.active_ids(db)


def test_existing_agent_verdict_written_back_to_pending(tmp_path):
    """#2117 B86：已有 Agent 抽检结论（approve / reject）但 sample_state 仍 pending 的，按结论回写；校准抽中的仍留人工。"""
    with SessionLocal() as db:
        vs, _ = _published(tmp_path, db)
        for v, decision, calib in ((vs[0], "approve", False), (vs[1], "reject", False), (vs[2], "approve", True)):
            v.reviews.append(KbReview(reviewer=agent_sample.REVIEWER, review_role=agent_sample.ROLE, decision=decision,
                                      comment="Agent 抽检", findings={"verdict": "passed" if decision == "approve"
                                                                      else "failed", "calibration": calib,
                                                                      "note": "示范问题描述" if decision == "reject" else ""}))
        db.commit()
        assert [v.sample_state for v in vs] == ["pending"] * 3
        got = agent_sample.reconcile(db, [v.id for v in vs])
        assert got == {"passed": 1, "failed": 1}
        assert [v.sample_state for v in vs] == ["passed", "failed", "pending"]
        assert agent_sample.reconcile(db, [v.id for v in vs]) == {}              # 不重复回写


def test_reconcile_skips_retired_and_non_platform(tmp_path):
    """#2127：reconcile 与 eligible 一致，不回写已下线条目、非平台核验来源的版本。"""
    with SessionLocal() as db:
        vs, _ = _published(tmp_path, db)
        for v in vs[:2]:
            v.reviews.append(KbReview(reviewer=agent_sample.REVIEWER, review_role=agent_sample.ROLE, decision="approve",
                                      comment="Agent 抽检", findings={"verdict": "passed", "calibration": False}))
        vs[0].item.retired = True
        vs[1].auto_review = "other"
        db.commit()
        assert agent_sample.reconcile(db, [v.id for v in vs]) == {}
        assert [v.sample_state for v in vs[:2]] == ["pending", "pending"]


def test_cli_retry_temp_resets_exhausted_and_keeps_verdicts(tmp_path, monkeypatch, capsys):
    """#2319：mock 期“返回格式无法解析”重判超 RETRY 次的临时记录，--retry-temp 后重新排队；
    approve、reject、校准记录不动；--dry-run 只计数。#2320：--drop 只删指定版本上的临时记录。"""
    import argparse

    from app import cli

    def ns(**kw):
        return argparse.Namespace(**{"dry_run": False, "retry_temp": False, "drop": [], **kw})

    temp = {"verdict": "unsure", "note": "Agent 返回格式无法解析", "calibration": False, "attempt": agent_sample.RETRY + 2}
    with SessionLocal() as db:
        vs, _ = _published(tmp_path, db)
        p = tmp_path / "b"
        p.mkdir()
        vs += _published(p, db)[0]
        rows = [("flag", temp), ("approve", {"verdict": "passed", "calibration": True}),
                ("reject", {"verdict": "failed", "calibration": True}), ("flag", temp), ("flag", temp)]
        for v, (d, f) in zip(vs, rows, strict=False):
            v.reviews.append(KbReview(reviewer=agent_sample.REVIEWER, review_role=agent_sample.ROLE, decision=d,
                                      comment="x", findings=f))
        db.commit()
        ids = [v.id for v in vs]
        db.execute(delete(Job).where(Job.kind == agent_sample.JOB))
        db.commit()
        assert not agent_sample.eligible(vs[0])

    def queued() -> set[int]:
        with SessionLocal() as db:
            return {i for p in db.scalars(select(Job.payload).where(Job.kind == agent_sample.JOB))
                    for i in json.loads(p)["version_ids"]}

    assert cli.kb_sample_agent(ns(dry_run=True, retry_temp=True, drop=[ids[4]])) == 0
    out = capsys.readouterr().out
    assert "误落临时记录 1 条（只统计" in out and "没下结论" in out and out.count("只统计") == 2
    with SessionLocal() as db:
        mine = [r for r in db.get(KbVersion, ids[0]).reviews if r.review_role == agent_sample.ROLE]
        assert mine[0].findings["attempt"] == agent_sample.RETRY + 2
    assert ids[0] not in queued()

    assert cli.kb_sample_agent(ns(drop=[ids[4], ids[1]])) == 0        # 已下结论的不删
    with SessionLocal() as db:
        assert not [r for r in db.get(KbVersion, ids[4]).reviews if r.review_role == agent_sample.ROLE]
        assert [r for r in db.get(KbVersion, ids[1]).reviews if r.review_role == agent_sample.ROLE]
    assert cli.kb_sample_agent(ns(retry_temp=True)) == 0
    got = queued()
    assert {ids[0], ids[3], ids[4]} <= got and not {ids[1], ids[2]} & got
    with SessionLocal() as db:
        keep = {v.id: [(r.decision, r.findings) for r in v.reviews if r.review_role == agent_sample.ROLE]
                for v in (db.get(KbVersion, ids[1]), db.get(KbVersion, ids[2]))}
        assert keep[ids[1]][0][0] == "approve" and keep[ids[2]][0][0] == "reject"
        assert "attempt" not in keep[ids[1]][0][1] and "attempt" not in keep[ids[2]][0][1]
        assert agent_sample.eligible(db.get(KbVersion, ids[0]))
        acts = {a.action: a for a in db.scalars(select(AuditLog).where(
            AuditLog.action.in_(("kb.sample_retry_temp", "kb.sample_drop_temp"))))}
        assert "无法解析" not in acts["kb.sample_retry_temp"].detail and "kb.sample_drop_temp" in acts
        db.execute(delete(Job).where(Job.kind == agent_sample.JOB))
        db.commit()


def test_calibration_draw_is_ten_percent(monkeypatch):
    """#2331：校准按 KB_SAMPLE_AGENT_CALIBRATE_RATE（默认 10%）抽中，不是一律校准。"""
    from app.core.config import Settings

    assert Settings.model_fields["kb_sample_agent_calibrate_rate"].default == 0.1
    monkeypatch.setattr(get_settings(), "kb_sample_agent_calibrate_rate", 0.1)
    n = sum(agent_sample.calibrate_draw() for _ in range(5000))
    assert 350 < n < 650                                     # 10% ± 3%（五千次抽样，误判概率可忽略）
    monkeypatch.setattr(get_settings(), "kb_sample_agent_calibrate_rate", 0.0)
    assert not any(agent_sample.calibrate_draw() for _ in range(200))


def test_calib_stats_full_vs_pending(tmp_path, monkeypatch, capsys):
    """#2331：校准只读统计——全量口径看比例；只看 pending 会只剩校准的（非校准的已生效、离开 pending）。"""
    import argparse

    from app import cli

    _model(OK)
    draws = iter([True] + [False] * 5)
    monkeypatch.setattr(agent_sample, "calibrate_draw", lambda: next(draws))
    with SessionLocal() as db:
        before = agent_sample.calib_stats(db)
        vs, checker = _published(tmp_path, db)
        p = tmp_path / "b"
        p.mkdir()
        vs += _published(p, db)[0]
        got = [agent_sample.check(db, v) for v in vs]
        assert got == ["calibration"] + ["passed"] * 5
        after = agent_sample.calib_stats(db)
        assert after["decided"] - before["decided"] == 6 and after["calibrated"] - before["calibrated"] == 1
        assert after["pending_decided"] == before["pending_decided"]              # #2332 方案 B：校准的也先生效
        assert after["pending_calibrated"] == before["pending_calibrated"]
        assert after["waiting"] - before["waiting"] == 1 and after["rate"] == 0.0
        autopublish.sample_check(db, checker, vs[0], "pass")                      # 知识专家复核后不再等人工
        assert agent_sample.calib_stats(db)["waiting"] == before["waiting"]
    assert cli.kb_sample_agent(argparse.Namespace(dry_run=True, retry_temp=False, drop=[], calib_stats=True)) == 0
    out = capsys.readouterr().out
    assert "校准统计" in out and "全量" in out and "等知识专家事后复核" in out and "可放行" in out


def test_calibration_takes_effect_then_post_review(tmp_path, monkeypatch):
    """#2332 方案 B：校准抽中即生效并进事后复核待办；复核一致保留、不一致撤回，都计入一致率，审计不记原文。"""
    from app.project import my_tasks

    monkeypatch.setattr(get_settings(), "kb_sample_agent_calibrate_rate", 1.0)
    _model(OK)
    with SessionLocal() as db:
        before = agent_sample.accuracy(db)["checked"]
        vs, checker = _published(tmp_path, db)
        assert [agent_sample.check(db, v) for v in vs] == ["calibration"] * 3
        assert [v.sample_state for v in vs] == ["passed"] * 3                     # 校准抽中即生效
        assert {v.id for v in vs} <= agent_sample.calib_due_ids(db)
        assert {v.id for v in vs} <= {v.id for v in my_tasks.published_queue(db, "sample")}
        autopublish.sample_check(db, checker, vs[0], "pass")                      # 一致：保留
        autopublish.sample_check(db, checker, vs[1], "fail", "第二条与原件不一致")  # 不一致：撤回
        db.refresh(vs[0]), db.refresh(vs[1])
        assert vs[0].sample_state == "passed" and vs[1].sample_state == "failed"
        due = agent_sample.calib_due_ids(db)
        assert vs[0].id not in due and vs[1].id not in due and vs[2].id in due
        acc = agent_sample.accuracy(db)
        assert acc["checked"] - before == 2
        rows = {r.detail for r in db.scalars(select(AuditLog).where(AuditLog.action == "kb.sample",
                                                                    AuditLog.actor == checker.username))}
        assert any('"agree": true' in d for d in rows) and any('"agree": false' in d for d in rows)
        assert all("与原件不一致" not in d for d in rows)


def test_cli_calib_release_only_agent_passed(tmp_path, capsys):
    """#2332：旧口径“暂不生效”挂起的校准记录一次性放行——只放 Agent 判通过的；--dry-run 不写库；幂等。"""
    import argparse

    from app import cli

    with SessionLocal() as db:
        vs, _ = _published(tmp_path, db)
        for v, decision in ((vs[0], "approve"), (vs[1], "reject")):
            v.reviews.append(KbReview(reviewer=agent_sample.REVIEWER, review_role=agent_sample.ROLE, decision=decision,
                                      comment="校准抽中", findings={"verdict": "passed" if decision == "approve"
                                                                     else "failed", "calibration": True}))
        db.commit()
        base = agent_sample.release_calib(db, "t", apply=False)
        assert base >= 1
    ns = dict(dry_run=True, retry_temp=False, drop=[], calib_stats=False, calib_release=True)
    assert cli.kb_sample_agent(argparse.Namespace(**ns)) == 0
    assert "只统计" in capsys.readouterr().out
    with SessionLocal() as db:
        assert db.get(KbVersion, vs[0].id).sample_state == "pending"
    assert cli.kb_sample_agent(argparse.Namespace(**{**ns, "dry_run": False})) == 0
    assert "已按 Agent 结论生效" in capsys.readouterr().out
    with SessionLocal() as db:
        assert db.get(KbVersion, vs[0].id).sample_state == "passed"
        assert db.get(KbVersion, vs[1].id).sample_state == "pending"              # Agent 判不通过的不动
        assert vs[0].id in agent_sample.calib_due_ids(db)                         # 仍等知识专家事后复核
        assert agent_sample.release_calib(db, "t", apply=False) == 0
        assert db.scalar(select(AuditLog).where(AuditLog.action == "kb.sample_calib_release")) is not None


def test_rate_limited_stops_batch_without_burning_retries(tmp_path, monkeypatch):
    """#2517：429 限流不算“模型调用失败”的重判次数，整批停下、版本仍待抽检，下轮补排再判；限流解除后照常判。"""
    monkeypatch.setattr(get_settings(), "llm_max_retries", 0)
    monkeypatch.setattr(get_settings(), "llm_rate_limit_cooldown_seconds", 0.0)
    calls: list[int] = []

    def limited(r: httpx.Request) -> httpx.Response:
        if r.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "glm-s"}]})
        calls.append(1)
        return httpx.Response(429, json={})

    gateway.set_transport(httpx.MockTransport(limited))
    with SessionLocal() as db:
        vs, _ = _published(tmp_path, db)
        ids = [v.id for v in vs]
        got = agent_sample.run_batch(db, ids)
        assert got == {"rate_limited": 3} and len(calls) == 1          # 第一条撞限流即停，不再打后两条
        for v in vs:
            db.refresh(v)
            assert v.sample_state == "pending" and agent_sample.eligible(v)
            assert not [r for r in v.reviews if r.review_role == agent_sample.ROLE]
        _model(OK)
        assert agent_sample.run_batch(db, ids) == {"passed": 3}
