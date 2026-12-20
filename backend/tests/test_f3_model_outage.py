"""总成附录 F.3：模型 / 网关不可用降级——网关判定（连续 3 次超时、健康检查）、排队重试退避（1/2/4/8/16 分钟、之后每 30 分钟）、
满 24 小时转失败并给发起人例外卡、系统管理员每次故障只一张卡、恢复后先进先出、只读状态接口。"""
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select, update

from app.core.config import get_settings
from app.core.db import SessionLocal, utcnow
from app.main import app
from app.models import AuditLog, Job, User
from app.project import my_tasks as mt
from app.services import gateway, jobs

from .conftest import create_user, logged_in_client

RUNS: list[int] = []


@jobs.handler("test.f3_model", model=True)
def _model_job(payload, ctx):
    gateway.complete("起草一节", tier="standard", project_code="BANK-A")
    RUNS.append(payload["n"])


@pytest.fixture()
def model(monkeypatch):
    """可切换的模拟模型：state["mode"] = ok / timeout；/models 健康检查按 state["health"]。"""
    s = get_settings()
    monkeypatch.setattr(s, "llm_base_url", "http://model.internal/v1")
    monkeypatch.setattr(s, "llm_max_retries", 0)
    monkeypatch.setattr(gateway, "_sleep", lambda _s: None)
    state = {"mode": "ok", "health": 200, "calls": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/models"):
            return httpx.Response(state["health"], json={"data": [{"id": gateway.model_for(lv)}
                                                                  for lv in ("reasoning", "standard", "light")]})
        state["calls"] += 1
        if state["mode"] == "timeout":
            raise httpx.ReadTimeout("slow")
        return httpx.Response(200, json={"choices": [{"message": {"content": "好"}, "finish_reason": "stop"}],
                                         "model": "m"})

    gateway.set_transport(httpx.MockTransport(handler))
    with SessionLocal() as db:
        db.execute(update(Job).where(Job.status == jobs.QUEUED).values(status="done"))
        db.commit()
    RUNS.clear()
    yield state
    gateway.set_transport(None)


def _call():
    return gateway.complete("问一句", tier="standard", project_code="BANK-A")


# ---- 判定 ----

def test_three_consecutive_timeouts_trip_and_success_clears(model):
    model["mode"] = "timeout"
    for _ in range(2):
        with pytest.raises(gateway.GatewayError) as e:
            _call()
        assert e.value.timeout and not isinstance(e.value, gateway.ModelUnavailable)
    assert not gateway.unavailable()
    with pytest.raises(gateway.GatewayError):
        _call()
    assert gateway.unavailable()
    sent = model["calls"]
    with pytest.raises(gateway.ModelUnavailable):      # 已判不可用：不再发出，直接排队
        _call()
    assert model["calls"] == sent
    # 过了试探间隔放一次试探，成功即解除
    gateway._outage["generate"][1] -= get_settings().llm_health_ttl_seconds + 1
    model["mode"] = "ok"
    assert _call().text == "好"
    assert not gateway.unavailable()


def test_non_timeout_failure_does_not_count(model):
    model["mode"] = "timeout"
    for _ in range(2):
        with pytest.raises(gateway.GatewayError):
            _call()
    model["mode"] = "ok"
    _call()                                             # 成功一次连续计数清零
    model["mode"] = "timeout"
    for _ in range(2):
        with pytest.raises(gateway.GatewayError):
            _call()
    assert not gateway.unavailable()


def test_health_check_failure_is_unavailable_and_recovers(model):
    model["health"] = 503
    assert gateway.unavailable()                        # 健康检查失败（worker 每分钟检查一次）
    assert gateway.unavailable()
    model["health"] = 200
    gateway._health_cache.clear()
    assert not gateway.unavailable()


def test_demo_mode_is_not_unavailable(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_base_url", "")
    assert not gateway.unavailable()


# ---- 退避序列 ----

def test_outage_backoff_sequence():
    assert [jobs.outage_delay(n) for n in range(1, 9)] == [60, 120, 240, 480, 960, 1800, 1800, 1800]
    assert jobs.outage_next(0) == 60
    assert jobs.outage_next(60) == 120          # 第 2 次落在 3 分钟
    assert jobs.outage_next(30 * 60) == 60      # 31 分钟
    assert jobs.outage_next(31 * 60) == 1800    # 之后每 30 分钟


# ---- 排队、24 小时转失败、例外卡 ----

def _enqueue(n: int, user: str = "f3_owner") -> int:
    with SessionLocal() as db:
        return jobs.enqueue(db, "test.f3_model", {"n": n}, created_by=user, project_code="BANK-A", max_attempts=2)


def _run() -> str | None:
    with SessionLocal() as db:
        return jobs.run_once(db, "w1", kinds=["test.f3_model"])


def _job(jid: int) -> Job:
    with SessionLocal() as db:
        return db.get(Job, jid)


def _user(name: str) -> User:
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == name))
        db.expunge(u)
        return u


def test_unavailable_queues_without_consuming_attempts_then_expires_to_card(model):
    acct = create_user(("consultant",))
    owner = acct[0]
    model["health"] = 503
    assert gateway.unavailable()                        # 健康检查失败（worker 每分钟检查一次）
    jid = _enqueue(1, owner)
    for _ in range(4):                                  # 超过 max_attempts 次也不转失败
        assert _run() == jobs.QUEUED
        j = _job(jid)
        assert j.last_error == jobs.OUTAGE_WAIT and j.attempts == 0
        with SessionLocal() as db:
            db.execute(update(Job).where(Job.id == jid).values(run_after=utcnow() - timedelta(seconds=1)))
            db.commit()
    assert model["calls"] == 0                          # 不可用时不发模型调用
    with SessionLocal() as db:
        assert jobs.queued_for(db, owner) == 1
        db.execute(update(Job).where(Job.id == jid).values(created_at=utcnow() - timedelta(hours=24, seconds=1)))
        db.commit()
    assert _run() == jobs.FAILED
    assert _job(jid).last_error == jobs.OUTAGE_EXPIRED
    with SessionLocal() as db:
        cards = [t for t in mt.collect(db, _user(owner)) if t.kind == "model_expired"]
    assert [c.ref_id for c in cards] == [jid] and cards[0].act == "重新提交 / 改为手写"

    c = logged_in_client(app, acct)
    other = logged_in_client(app, create_user(("consultant",)))
    with c, other:
        assert other.post(f"/api/model-status/jobs/{jid}/resubmit").status_code == 404   # 不是本人
        r = c.post(f"/api/model-status/jobs/{jid}/resubmit")
        assert r.status_code == 200 and r.json()["status"] == jobs.QUEUED and r.json()["job_id"] != jid
        assert c.post(f"/api/model-status/jobs/{jid}/handwrite").status_code == 404      # 已处理
    with SessionLocal() as db:
        assert not [t for t in mt.collect(db, _user(owner)) if t.kind == "model_expired"]
        rows = db.scalars(select(AuditLog).where(AuditLog.action == "job.outage_resolve")).all()
        assert rows and "起草" not in (rows[-1].detail or "")


def test_handwrite_clears_card(model):
    owner, *rest = create_user(("consultant",))
    jid = _enqueue(1, owner)
    with SessionLocal() as db:
        db.execute(update(Job).where(Job.id == jid).values(status=jobs.FAILED, last_error=jobs.OUTAGE_EXPIRED))
        db.commit()
    with logged_in_client(app, (owner, *rest)) as c:
        assert c.post(f"/api/model-status/jobs/{jid}/handwrite").json()["status"] == jobs.FAILED
    assert _job(jid).last_error == jobs.OUTAGE_HANDWRITE


def test_timeout_inside_job_queues_instead_of_failing(model):
    model["mode"] = "timeout"
    jid = _enqueue(1)
    assert _run() == jobs.QUEUED
    assert _job(jid).last_error == jobs.OUTAGE_WAIT


# ---- 管理员单张卡、恢复先进先出 ----

def test_admin_gets_one_card_per_outage_and_fifo_on_recovery(model):
    admin = _user(create_user(("sys_admin",))[0])
    model["health"] = 503
    assert gateway.unavailable()                        # 健康检查失败（worker 每分钟检查一次）
    ids = [_enqueue(n) for n in (1, 2, 3)]
    for _ in ids:
        assert _run() == jobs.QUEUED
    # 让后入队的先到期，验证恢复后仍按入队先后
    with SessionLocal() as db:
        for k, jid in enumerate(ids):
            db.execute(update(Job).where(Job.id == jid).values(run_after=utcnow() + timedelta(minutes=30 - k)))
        db.commit()
        cards = [t for t in mt.collect(db, admin) if t.kind == "model_down"]
        assert len(cards) == 1 and "已排队 3 项" in cards[0].situation
        assert jobs.release_waiting(db) == 0            # 仍不可用，不放
    model["health"] = 200
    gateway._health_cache.clear()
    with SessionLocal() as db:
        assert jobs.release_waiting(db) == 3
    while _run():
        pass
    assert RUNS == [1, 2, 3]
    with SessionLocal() as db:
        assert not [t for t in mt.collect(db, admin) if t.kind == "model_down"]


# ---- 只读状态接口 ----

def test_status_endpoint_counts_only_own_jobs(model):
    owner = create_user(("consultant",))
    model["health"] = 503
    assert gateway.unavailable()                        # 健康检查失败（worker 每分钟检查一次）
    _enqueue(1, owner[0])
    _enqueue(2, "someone_else")
    _run(), _run()
    with logged_in_client(app, owner) as c:
        assert c.get("/api/model-status").json() == {"unavailable": True, "queued": 1}
    model["health"] = 200
    gateway._health_cache.clear()
    with SessionLocal() as db:
        jobs.release_waiting(db)
    with logged_in_client(app, owner) as c:
        assert c.get("/api/model-status").json() == {"unavailable": False, "queued": 0}


# ---- 覆盖范围：Agent 起草/重写、notes.anchor、notes.points 等用模型的任务都按 F.3 排队 ----

def test_model_job_kinds_registered():
    from app.project import multifile, research, revise, rework, runs, tradeoffs
    import app.worker  # noqa: F401  注册全部处理器

    want = {runs.JOB_KIND, research.ANCHOR_JOB, research.JOB_KIND, multifile.JOB_DRAFT, revise.JOB_KIND,
            rework.JOB_KIND, tradeoffs.REWRITE_JOB, "kb.agent_review", "kb.intake_draft"}
    assert want <= jobs.MODEL_KINDS
