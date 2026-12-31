"""模型网关：重试、流式、可用性检查、假名化、用量计量。模型服务用 httpx.MockTransport 模拟（OpenAI 兼容）。"""
import json

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, LlmUsage
from app.services import gateway
from app.services.gateway import BlockedError, Completion, GatewayError
from app.services.pseudonym import Pseudonymizer

from .conftest import ask, create_user, logged_in_client, sse

MODEL = "deepseek-v4.1-flash"
REPLY = "建议采用 5×8 + 远程值守的一期人力模型。"


class FakeModel:
    """可编排的模拟模型服务：fail 列表依次决定每次请求的结果（状态码或异常），用完后正常返回。"""

    def __init__(self):
        self.fail: list = []
        self.calls: list[httpx.Request] = []
        self.models = [MODEL]
        self.reply = REPLY
        self.break_stream = False
        self.headers: dict = {}

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": m} for m in self.models]})
        if self.fail:
            f = self.fail.pop(0)
            if isinstance(f, Exception):
                raise f
            return httpx.Response(f, json={"error": "x"}, headers=self.headers)
        body = json.loads(request.content)
        usage = {"prompt_tokens": 120, "completion_tokens": 30}
        if not body.get("stream"):
            return httpx.Response(200, json={"model": body["model"], "usage": usage,
                                             "choices": [{"message": {"content": self._answer(body)}}]})
        text = self._answer(body)
        lines = []
        for i in range(0, len(text), 5):
            lines.append("data: " + json.dumps({"model": body["model"],
                                                "choices": [{"delta": {"content": text[i:i + 5]}}]}, ensure_ascii=False))
        lines.append("data: " + json.dumps({"model": body["model"], "choices": [], "usage": usage}))
        lines.append("data: [DONE]")
        payload = "\n\n".join(lines).encode()
        if self.break_stream:  # 输出两段后断开
            cut = payload.index(b"\n\n", payload.index(b"\n\n") + 2) + 2
            return httpx.Response(200, stream=_BrokenStream(payload[:cut]))
        return httpx.Response(200, content=payload, headers={"content-type": "text/event-stream"})

    def _answer(self, body) -> str:
        return self.reply

    def last_user_message(self) -> str:
        body = json.loads(self.calls[-1].content)
        return body["messages"][-1]["content"]


class _BrokenStream(httpx.SyncByteStream):
    def __init__(self, head: bytes):
        self.head = head

    def __iter__(self):
        yield self.head
        raise httpx.ReadError("connection reset")


@pytest.fixture()
def fake(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "llm_base_url", "http://model.internal/v1")
    monkeypatch.setattr(s, "llm_max_retries", 2)
    monkeypatch.setattr(s, "llm_retry_backoff_seconds", 1.0)
    sleeps: list[float] = []
    monkeypatch.setattr(gateway, "_sleep", sleeps.append)
    m = FakeModel()
    m.sleeps = sleeps
    gateway.set_transport(httpx.MockTransport(m.handler))
    yield m
    gateway.set_transport(None)


def _call(**kw):
    return gateway.complete("一期人力模型怎么选？", tier="standard", project_code="BANK-A", **kw)


# ---- 一次返回 ----

def test_complete_returns_text_and_usage(fake):
    out = _call()
    assert out.text == REPLY and out.model == MODEL and not out.demo
    assert (out.prompt_tokens, out.completion_tokens, out.attempts) == (120, 30, 1)
    assert fake.calls[0].url.path == "/v1/chat/completions"


def test_routes_by_level(fake, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_model_reasoning", "reasoner-x")
    fake.models.append("reasoner-x")
    _call(level="reasoning")
    assert json.loads(fake.calls[0].content)["model"] == "reasoner-x"


def test_retries_transient_errors_with_backoff(fake):
    fake.fail = [503, httpx.ConnectError("refused")]
    out = _call()
    assert out.text == REPLY and out.attempts == 3
    assert fake.sleeps == [1.0, 2.0]


def test_respects_retry_after(fake):
    fake.fail = [429]
    fake.headers = {"retry-after": "7"}
    _call()
    assert fake.sleeps == [7.0]


def test_gives_up_after_max_retries(fake):
    fake.fail = [503, 503, 503]
    with pytest.raises(GatewayError) as e:
        _call()
    assert e.value.attempts == 3 and len(fake.calls) == 3


def test_client_errors_are_not_retried(fake):
    fake.fail = [400]
    with pytest.raises(GatewayError) as e:
        _call()
    assert e.value.attempts == 1 and fake.sleeps == []


def test_blocked_before_any_network_call(fake):
    with pytest.raises(BlockedError):
        gateway.complete("核心交换机 10.1.20.1 密码：Abc@12345", tier="standard", project_code="BANK-A")
    assert fake.calls == []


# ---- 流式 ----

def _stream(**kw):
    return list(gateway.stream("一期人力模型怎么选？", tier="standard", project_code="BANK-A", **kw))


def test_stream_yields_deltas_then_completion(fake):
    items = _stream()
    *deltas, done = items
    assert len(deltas) > 1 and "".join(deltas) == REPLY
    assert isinstance(done, Completion) and done.text == REPLY and done.completion_tokens == 30
    sent = json.loads(fake.calls[0].content)
    assert sent["stream"] is True and sent["stream_options"] == {"include_usage": True}


def test_stream_retries_before_first_byte(fake):
    fake.fail = [502]
    *_, done = _stream()
    assert done.attempts == 2


def test_stream_break_mid_output_raises(fake):
    fake.break_stream = True
    gen = gateway.stream("一期人力模型怎么选？", tier="standard", project_code="BANK-A")
    got = []
    with pytest.raises(GatewayError, match="中断"):
        for item in gen:
            got.append(item)
    assert got  # 中断前已经输出了一部分


def test_demo_mode_streams_without_network(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_base_url", "")
    *deltas, done = _stream()
    assert done.demo and "".join(deltas) == done.text


# ---- 可用性检查 ----

def test_availability_ok_and_cached(fake):
    gateway._health_cache.clear()
    assert gateway.availability() == "ok"
    assert gateway.availability() == "ok"
    assert sum(c.url.path.endswith("/models") for c in fake.calls) == 1


def test_availability_reports_missing_model(fake):
    gateway._health_cache.clear()
    fake.models = ["other-model"]
    assert gateway.availability().startswith("down") and MODEL in gateway.availability()


def test_availability_down(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_base_url", "http://model.internal/v1")

    def boom(request):
        raise httpx.ConnectError("refused")

    gateway.set_transport(httpx.MockTransport(boom))
    try:
        assert gateway.availability() == "down: ConnectError"
    finally:
        gateway.set_transport(None)


# ---- 假名化 ----

TERMS = {"某某城商行": "客户", "张三": "人员", "核心账务系统": "系统"}


def test_pseudonymize_off_by_default(fake):
    gateway.complete("某某城商行的值班情况", tier="standard", project_code="BANK-A", terms=TERMS)
    assert "某某城商行" in fake.last_user_message()


def test_pseudonymize_replaces_and_restores(fake, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_pseudonymize", True)
    p = Pseudonymizer.from_terms(TERMS)
    fake.reply = f"{p.terms['某某城商行']}应由{p.terms['张三']}牵头，先梳理{p.terms['核心账务系统']}的告警。"
    out = gateway.complete("某某城商行的张三问核心账务系统告警怎么梳理", tier="standard", project_code="BANK-A",
                           terms=TERMS)
    sent = fake.last_user_message()
    assert all(t not in sent for t in TERMS) and "【客户1】" in sent
    assert out.text == "某某城商行应由张三牵头，先梳理核心账务系统的告警。" and out.pseudonymized


def test_pseudonymize_restores_placeholders_split_across_stream_chunks(fake, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_pseudonymize", True)
    fake.reply = "请【客户1】的【人员1】确认"   # 每 5 个字一段，占位符会被拆开
    *deltas, done = list(gateway.stream("x", tier="standard", project_code="BANK-A", terms=TERMS))
    assert "".join(deltas) == done.text == "请某某城商行的张三确认"
    assert all("【" not in d for d in deltas)


def test_longer_terms_replaced_first():
    p = Pseudonymizer.from_terms({"某某银行": "客户", "某某银行信息科技部": "部门"})
    assert p.apply("某某银行信息科技部和某某银行") == "【部门1】和【客户1】"


# ---- 接口：审计与用量 ----

@pytest.fixture()
def member():
    c = logged_in_client(app, create_user(("consultant",), {"BANK-A": "member"}))
    yield c
    c.__exit__(None, None, None)


def _latest_usage(username):
    with SessionLocal() as db:
        return db.scalars(select(LlmUsage).where(LlmUsage.username == username).order_by(LlmUsage.id.desc())).first()


def _me(client):
    return client.get("/api/auth/me").json()["username"]


def test_chat_records_usage_and_audit(fake, member):
    r = ask(member, "BANK-A", "一期人力模型怎么选？")
    assert r.status_code == 200 and sse(r)[-1][1]["demo"] is False
    u = _latest_usage(_me(member))
    assert (u.status, u.project_code, u.model, u.completion_tokens, u.stream) == ("ok", "BANK-A", MODEL, 30, True)
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "llm.chat").order_by(AuditLog.id.desc())).first()
    assert a.result == "allowed" and "一期人力模型" not in a.detail


def test_chat_model_down_returns_502_and_records_error(fake, member):
    fake.fail = [503, 503, 503]
    r = ask(member, "BANK-A", "问题")
    assert r.status_code == 502
    u = _latest_usage(_me(member))
    assert u.status == "error" and u.attempts == 3


def test_chat_stream_sse(fake, member):
    r = ask(member, "BANK-A", "一期人力模型怎么选？")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = sse(r)
    assert "".join(d["text"] for e, d in events if e == "delta") == REPLY
    assert events[-1][0] == "done" and events[-1][1]["completion_tokens"] == 30
    u = _latest_usage(_me(member))
    assert u.stream and u.status == "ok" and u.completion_tokens == 30


def test_chat_stream_blocked_is_422_not_stream(fake, member):
    r = ask(member, "BANK-A", "密码：Abc@12345 主机 10.1.1.1")
    assert r.status_code == 422
    assert _latest_usage(_me(member)).status == "blocked"
    assert fake.calls == []


def test_chat_stream_break_reports_error_event(fake, member):
    fake.break_stream = True
    r = ask(member, "BANK-A", "问题")
    assert r.status_code == 200 and "event: error" in r.text
    assert _latest_usage(_me(member)).status == "error"


def test_admin_usage_report_has_no_project_dimension(fake, member):
    ask(member, "BANK-A", "问题")
    admin = logged_in_client(app, create_user(("sys_admin",)))
    try:
        rows = admin.get("/api/admin/usage").json()
    finally:
        admin.__exit__(None, None, None)
    assert rows and all("project_code" not in r for r in rows)
    assert any(r["username"] == _me(member) and r["calls"] >= 1 for r in rows)


def test_health_reports_model_availability(fake, member):
    gateway._health_cache.clear()
    assert member.get("/api/health").json()["checks"]["llm"] == "ok"


def test_admin_model_status_hides_keys(monkeypatch):
    """模型配置状态页：显示地址、模型名、连通状态，不返回密钥和地址里带的账号口令。"""
    s = get_settings()
    monkeypatch.setattr(s, "llm_base_url", "http://user:Secret-pw@llm.internal:8000/v1?token=abc")
    monkeypatch.setattr(s, "llm_api_key", "sk-model-key-0001")
    monkeypatch.setattr(s, "rerank_base_url", "http://rerank.internal/v1")
    monkeypatch.setattr(s, "rerank_api_key", "sk-rerank-key-0002")
    ids = [s.llm_model_reasoning, s.llm_model_standard, s.llm_model_light]
    gateway.set_transport(httpx.MockTransport(lambda req: httpx.Response(200, json={"data": [{"id": i} for i in ids]})))
    admin = logged_in_client(app, create_user(("sys_admin",)))
    try:
        r = admin.get("/api/admin/models")
    finally:
        admin.__exit__(None, None, None)
        gateway.set_transport(None)
    assert r.status_code == 200
    body = r.json()
    assert body["llm"]["endpoint"] == "http://llm.internal:8000/v1"
    assert body["llm"]["key_configured"] is True and body["llm"]["status"] == "ok"
    assert body["embedding"]["status"] == "not enabled" and body["embedding"]["key_configured"] is False
    assert body["rerank"]["status"].startswith("down")        # 重排服务上没有配置的模型
    for secret in ("Secret-pw", "sk-model-key-0001", "sk-rerank-key-0002", "token=abc", "user:"):
        assert secret not in r.text


def _length_model(parts: list[tuple[str, str]], seen: list):
    """依次返回 (内容, finish_reason)，并记下每次请求的 messages。"""
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body["messages"])
        text, reason = parts.pop(0)
        return httpx.Response(200, json={"model": body["model"], "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                                         "choices": [{"message": {"content": text}, "finish_reason": reason}]})
    return handler


def test_complete_continues_when_truncated_by_length(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "http://llm.test/v1")
    get_settings.cache_clear()
    seen: list = []
    gateway.set_transport(httpx.MockTransport(_length_model([("第一章……", "length"), ("第二章。", "stop")], seen)))
    try:
        c = gateway.complete("写章节", tier="standard", project_code="")
    finally:
        gateway.set_transport(None)
        get_settings.cache_clear()
    assert c.text == "第一章……第二章。"
    assert c.completion_tokens == 10
    assert seen[1][-2] == {"role": "assistant", "content": "第一章……"}


def test_complete_raises_when_still_truncated(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "http://llm.test/v1")
    monkeypatch.setenv("LLM_MAX_CONTINUATIONS", "1")
    get_settings.cache_clear()
    seen: list = []
    gateway.set_transport(httpx.MockTransport(_length_model([("甲", "length"), ("乙", "length")], seen)))
    try:
        with pytest.raises(GatewayError, match="输出被截断"):
            gateway.complete("写章节", tier="standard", project_code="")
    finally:
        gateway.set_transport(None)
        get_settings.cache_clear()


class _SlowStream(httpx.SyncByteStream):
    """#2142：模型持续慢速吐字——每段都在读超时内到达，单次读超时永远不触发。"""

    def __init__(self, payload: bytes, delay: float):
        self.payload, self.delay = payload, delay

    def __iter__(self):
        import time
        for i in range(0, len(self.payload), 4):
            time.sleep(self.delay)
            yield self.payload[i:i + 4]


def test_wall_clock_deadline_cuts_slow_trickle(fake, monkeypatch):
    """#2142 第 1 条：单次模型调用墙钟总时限 LLM_CALL_DEADLINE_SECONDS，超时按读超时走重试，用完判超时失败。"""
    import time
    body = json.dumps({"model": MODEL, "choices": [{"message": {"content": REPLY}}]}).encode()
    gateway.set_transport(httpx.MockTransport(lambda r: httpx.Response(200, stream=_SlowStream(body, 0.05))))
    monkeypatch.setattr(get_settings(), "llm_max_retries", 1)
    monkeypatch.setattr(get_settings(), "llm_call_deadline_seconds", 0.3)
    started = time.monotonic()
    with pytest.raises(GatewayError) as e:
        _call()
    assert e.value.timeout and e.value.attempts == 2
    assert time.monotonic() - started < 2.0          # 完整吐完要几秒；两次各 0.3 秒即被截断
    assert fake.sleeps == [1.0]                      # 走现有退避重试


def test_wall_clock_deadline_off_or_fast_reply_unaffected(fake, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_call_deadline_seconds", 5)
    assert _call().text == REPLY
    monkeypatch.setattr(get_settings(), "llm_call_deadline_seconds", 0)
    assert _call().text == REPLY


def test_wall_clock_deadline_default_300():
    assert get_settings().llm_call_deadline_seconds == 300


# ---- #2517：429 限流退避，知识后台不被 429 整体卡死 ----

@pytest.fixture()
def cool(fake, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_rate_limit_cooldown_seconds", 30.0)
    return fake


def test_429_exhausted_raises_rate_limited(cool):
    cool.fail = [429, 429, 429]
    with pytest.raises(gateway.RateLimited) as e:
        _call()
    assert isinstance(e.value, GatewayError) and e.value.attempts == 3


def test_429_cools_kb_lane_only(cool):
    """一次 429 之后，知识后台的调用先等冷却期过去再发（全进程共享），对话、交付链不等。"""
    cool.fail = [429]
    _call()                                   # 交付链：退避 1 秒后重试成功
    assert cool.sleeps == [1.0]
    n = len(cool.calls)
    with gateway.lane("kb"), gateway.cool_wait():
        out = _call()
    assert out.text == REPLY and len(cool.calls) == n + 1
    assert cool.sleeps[1] > 25.0              # 等到冷却期结束才发
    cool.sleeps.clear()
    _call()                                   # 交付链不等冷却
    assert cool.sleeps == []


def test_kb_lane_cooldown_past_deadline_fails_fast(cool, monkeypatch):
    """冷却期长于本次调用剩余的整体截止：不发请求，直接抛 RateLimited（调用方不记重判次数，下轮再排）。"""
    monkeypatch.setattr(get_settings(), "llm_total_deadline_seconds", 10.0)
    cool.fail = [429]
    cool.headers = {"retry-after": "120"}
    _call()
    n = len(cool.calls)
    with gateway.lane("kb"), gateway.cool_wait(), pytest.raises(gateway.RateLimited):
        _call()
    assert len(cool.calls) == n


def test_cooldown_off(cool, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_rate_limit_cooldown_seconds", 0.0)
    cool.fail = [429]
    _call()
    cool.sleeps.clear()
    with gateway.lane("kb"):
        _call()
    assert cool.sleeps == []


def test_kb_lane_short_lane_does_not_sleep_on_cooldown(cool):
    """统筹复核：日常道（含 API 请求）里的知识侧调用遇冷却期不睡，直接抛 RateLimited，不占住 worker 主循环。"""
    cool.fail = [429]
    _call()
    cool.sleeps.clear()
    n = len(cool.calls)
    with gateway.lane("kb"), pytest.raises(gateway.RateLimited):
        _call()
    assert cool.sleeps == [] and len(cool.calls) == n


def test_short_lane_job_not_blocked_by_cooldown(cool, monkeypatch):
    """日常道任务里的 kb 调用遇冷却期立即失败，同道下一条任务照常领到；批量道才等冷却。"""
    from app.services import jobs

    cool.fail = [429]
    _call()
    cool.sleeps.clear()
    seen: list[str] = []

    def fake_run(db, job):
        with gateway.lane("kb"):
            try:
                _call()
                seen.append("ok")
            except gateway.RateLimited:
                seen.append("rate_limited")
        return "done"

    monkeypatch.setattr(jobs, "claim", lambda *a, **k: object())
    monkeypatch.setattr(jobs, "run", fake_run)
    jobs.run_once(None, "w", lane=jobs.LANE_SHORT)
    jobs.run_once(None, "w", lane=jobs.LANE_SHORT)
    assert seen == ["rate_limited", "rate_limited"] and cool.sleeps == []
    jobs.run_once(None, "w", lane=jobs.LANE_BULK)
    assert seen[-1] == "ok" and cool.sleeps and cool.sleeps[0] > 25.0


def test_cool_wait_reaches_job_handler_thread():
    """处理器在执行线程里跑（_call_with_timeout），批量道设的“可等冷却”要带进去。"""
    from app.services import jobs

    seen: list[bool] = []
    ctx = jobs.JobContext.__new__(jobs.JobContext)
    ctx.job_id = 1
    with gateway.cool_wait():
        jobs._call_with_timeout(lambda p, c: seen.append(gateway._cool_wait.get()), {}, ctx, 5)
    jobs._call_with_timeout(lambda p, c: seen.append(gateway._cool_wait.get()), {}, ctx, 5)
    assert seen == [True, False]
