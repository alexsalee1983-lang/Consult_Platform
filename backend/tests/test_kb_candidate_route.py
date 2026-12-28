"""#2248：候选每小时扫描、抽检待判的候选补排 Agent 抽检、每条候选都有去向（各去向之和 == 候选总数，无去向 == 0）。"""
import hashlib
import json
import uuid
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal, utcnow
from app.kb import agent_sample, autopublish, candidate
from app.models import AuditLog, Job, KbVersion, User
from app.services import gateway, jobs

from .conftest import create_user

LAW = "示范条例\n第一条 为了规范示范候选，制定本条例。\n第二条 运营者应当建立候选制度。\n第三条 本条例自公布之日起施行。\n"
HEAD = "文件名,名称,文号/标准号,现行状态,原网址,获取方式,sha256\n"
OK = {"checks": {k: {"pass": True, "reason": "一致"} for k in agent_sample.CHECKS}, "verdict": "passed", "problem": ""}
FAMILIES = json.dumps({"models": [{"id": "ds-s", "family": "deepseek", "tier": "standard"},
                                  {"id": "glm-s", "family": "glm", "tier": "standard"}]})
LATER = timedelta(days=8)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    s = get_settings()
    for k, v in {"kb_sample_fail_max": 1.0, "kb_sample_rate_src": 1.0, "kb_sample_agent_src": True,
                 "kb_sample_agent_calibrate_rate": 0.0, "kb_sample_agent_accuracy_min": 0.0,
                 "kb_candidate_shadow": True, "kb_candidate_days": 7,
                 "llm_base_url": "http://model.internal/v1", "llm_model_catalog": FAMILIES}.items():
        monkeypatch.setattr(s, k, v)
    reply = json.dumps(OK, ensure_ascii=False)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "glm-s"}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": reply}}], "usage": {}})

    gateway.set_transport(httpx.MockTransport(handler))
    yield
    gateway.set_transport(None)


def _candidates(tmp_path, db) -> list[KbVersion]:
    op = create_user(("knowledge_expert",))[0]
    title = f"示范候选条例{uuid.uuid4().hex[:6]}"
    data = LAW.replace("第一条 ", f"第一条 （{title}）", 1).encode()
    src = tmp_path / "src"
    src.mkdir(parents=True)
    (src / "a.txt").write_bytes(data)
    manifest = tmp_path / "list.csv"
    manifest.write_text(HEAD + f"a.txt,{title},示范令第3号,现行,https://www.example.gov.cn/3,已下载,"
                        f"{hashlib.sha256(data).hexdigest()}\n", encoding="utf-8")
    autopublish.run(db, db.scalar(select(User).where(User.username == op)), manifest, src)
    vs = list(db.scalars(select(KbVersion).where(KbVersion.ref_document == title).order_by(KbVersion.id)))
    assert {(v.status, v.sample_state) for v in vs} == {("candidate", "pending")}
    return vs


def _drop_sample_jobs(db) -> None:
    """模拟排过的 Agent 抽检任务没判就结束了（worker 重启、超时等）。"""
    for j in db.scalars(select(Job).where(Job.kind == agent_sample.JOB, Job.status.in_((jobs.QUEUED, jobs.RUNNING)))):
        j.status = jobs.DONE
    db.commit()


def test_scan_requeues_pending_candidates_then_promotes(tmp_path):
    """抽检待判的平台核验候选：扫描时补排 Agent 抽检，判通过后满期晋级发布。"""
    with SessionLocal() as db:
        vs = _candidates(tmp_path, db)
        ids = {v.id for v in vs}
        _drop_sample_jobs(db)
        assert not ids & agent_sample.active_ids(db)
        candidate.promote_due(db, now=utcnow())
        assert ids <= agent_sample.active_ids(db)                       # 扫描补排，不等每日
        scan = db.scalar(select(AuditLog).where(AuditLog.action == "kb.candidate_scan").order_by(AuditLog.id.desc()))
        detail = json.loads(scan.detail)
        assert detail["sample_enqueued"] >= len(ids) and detail["routes"]["agent_sample"] >= len(ids)
        candidate.promote_due(db, now=utcnow())                          # 再扫一次不重复排
        payloads = [json.loads(j.payload)["version_ids"] for j in db.scalars(
            select(Job).where(Job.kind == agent_sample.JOB, Job.status == jobs.QUEUED))]
        assert sum(x in ids for p in payloads for x in p) == len(ids)
        assert agent_sample.run_batch(db, sorted(ids)) == {"passed": len(ids)}
        r = candidate.promote_due(db, now=utcnow() + LATER)
        assert {f"{v.item.doc_id} v{v.version}" for v in vs} <= set(r.promoted)
        db.expire_all()
        assert {v.status for v in db.scalars(select(KbVersion).where(KbVersion.id.in_(ids)))} == {"published"}


def test_every_candidate_has_a_route(tmp_path):
    """每条候选只算一个去向：空 sample_state 满期晋级、平台核验待判排 Agent 抽检、
    依据层 Agent 审核待判也排不同家族 Agent 抽检（#2308）、方法层等 Agent 起草待判进知识专家抽检卡。"""
    with SessionLocal() as db:
        vs = _candidates(tmp_path, db)
        vs[0].sample_state = ""                     # 没被抽中
        vs[1].auto_review = autopublish.AGENT       # 依据层 Agent 审核的：#2308 起不同家族 Agent 抽检
        db.commit()
        assert candidate.route_all(db, now=utcnow())[vs[1].id] == "agent_sample"
        vs[1].item.doc_type = "MTD"                 # 方法层 Agent 起草的：仍人工抽检
        db.commit()
        got = candidate.routes(db, now=utcnow())
        assert got["none"] == 0 and sum(got["by_route"].values()) == got["total"] == len(candidate.candidates(db))
        assert set(got["by_route"]) == set(candidate.ROUTES)
        each = candidate.route_all(db, now=utcnow())
        assert each[vs[0].id] == "wait_days" and each[vs[1].id] == "manual_sample" and each[vs[2].id] == "agent_sample"
        later = candidate.route_all(db, now=utcnow() + LATER)
        assert later[vs[0].id] == "promote" and later[vs[1].id] == "manual_sample"
        vs[2].sample_state = "failed"
        db.commit()
        assert candidate.route_all(db, now=utcnow())[vs[2].id] == "return"


def test_scan_skips_when_another_run_holds_lock(tmp_path):
    """重复运行加锁：另一轮扫描在跑时本轮不动、记 locked。"""
    with SessionLocal() as db:
        vs = _candidates(tmp_path, db)
        for v in vs:
            v.sample_state = ""
        db.commit()
        with candidate.scan_lock(db) as got:
            assert got
            r = candidate.promote_due(db, now=utcnow() + LATER)
            assert r.locked and not r.promoted
        db.expire_all()
        assert {v.status for v in db.scalars(select(KbVersion).where(KbVersion.id.in_([v.id for v in vs])))} == {
            "candidate"}
        assert not candidate.promote_due(db, now=utcnow() + LATER).locked


def test_worker_scans_candidates_hourly():
    from app import worker

    with SessionLocal() as db:
        for j in db.scalars(select(Job).where(Job.kind == candidate.JOB, Job.status.in_((jobs.QUEUED, jobs.RUNNING)))):
            j.status = jobs.DONE
        db.commit()
    worker._candidate_scan()
    with SessionLocal() as db:
        assert db.scalar(select(Job.id).where(Job.kind == candidate.JOB, Job.status == jobs.QUEUED)) is not None
