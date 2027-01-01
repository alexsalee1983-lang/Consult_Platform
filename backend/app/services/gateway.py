"""模型网关：所有大模型调用的唯一出口（数据保护红线第 2 条）。

1. 机密级拦截：发往模型前再检查一次，命中即拒绝。
2. 按能力等级路由到公司白名单模型（推理 / 标准 / 轻量）。OpenAI 兼容接口（/chat/completions、/models）。
3. 按项目档位加系统提示：严格保护一律用占位符，不补充摘要卡以外的客户事实。
4. 超时与重试：连接失败、超时、429、5xx 按指数退避重试；流式只在开始输出前重试，已输出的内容不重发。
5. 流式输出：stream() 逐段产出文本，最后产出用量。
6. 可用性检查：GET /models，结果缓存一段时间，供健康检查和界面状态使用。
7. 自动假名化：开关默认关闭（模型为公司私有化部署），见 services/pseudonym.py。
8. 未配置模型地址时返回演示回复，便于先在本地跑通流程。
9. 模型目录（三期 G2，services/model_catalog.py）：配置了 LLM_MODEL_CATALOG 时按角色（role：generate / review /
   arbitrate）取首选和有序备选，首选调用失败（重试后仍失败）自动换下一个；评审、仲裁排除生成方家族
   （exclude_families），目录里没有别的家族时同家族降级运行并在结果里标 degraded。未配置时与原来完全一致。
10. 联网搜索两步法（六期 #2497）：web_search() 第一步只带公开问题开搜索；带项目内容的调用恒关，见 docs/模块约定.md 网关约定。

用量（tokens、耗时、重试次数）随结果返回，由调用方写入 llm_usage 表；网关本身不记提问和回复内容。
"""
from __future__ import annotations

import contextvars
import hashlib
import json
import re
import threading
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field

import httpx

from ..core import metrics
from ..core.config import get_settings
from . import model_catalog
from .guard import GuardResult, check
from .pseudonym import Pseudonymizer

SYSTEM_BASE = (
    "你是本公司安全咨询团队的内部助手，服务对象是公司顾问，不直接面对客户。"
    "你产出的对客内容都是草稿，须由顾问审核署名。"
    "不得出具等保测评、密评或认证结论，统一使用“差距分析、符合性初判、整改建议”。"
    "法规标准条款只能引用依据库条目，查不到时标注【依据待核实】，不得凭记忆补写条款号。"
    "整改建议必须写明优先级、责任部门、周期、验收标准。"
)
SYSTEM_STRICT = (
    "本项目为严格保护：只能使用客户画像和去标识摘要卡，输出一律用占位符"
    "（如【客户】【信息科技部负责人】【系统 A】），缺少的事实写“待现场补充”。"
)
DEMO_TEXT = ("【演示回复】模型地址尚未配置（.env 中的 LLM_BASE_URL）。"
             "你的问题已通过机密级检查，配置公司白名单大模型后这里会返回正式答复。")
CONTINUE_NOTE = "（平台说明：上一段输出因长度上限被截断。请从中断处直接接着写，不要重复已输出的内容，不要加开场白。）"
RETRY_STATUS = frozenset({429, 500, 502, 503, 504})


class BlockedError(Exception):
    def __init__(self, result: GuardResult):
        super().__init__(result.summary())
        self.result = result


class ExternalModelForbidden(Exception):
    """当前接的是外部模型，而这次调用不允许发给外部（严格保护项目）。"""


class GatewayError(Exception):
    """模型服务不可用（重试后仍失败）或返回了无法解析的结果。"""

    def __init__(self, message: str, attempts: int = 1, timeout: bool = False):
        super().__init__(message)
        self.attempts = attempts
        self.timeout = timeout          # 总成附录 F.3：连接或等待回复超时（计入“连续超时”判定）


class RateLimited(GatewayError):
    """#2517：模型服务限流（429 重试后仍是 429，或知识后台的冷却期长过本次调用剩余的整体截止）。
    调用方不当作“模型调用失败”记重判次数，停下本批、下轮再排。"""


class ModelUnavailable(GatewayError):
    """总成附录 F.3：网关已判“模型不可用”（健康检查失败或同类调用连续超时），本次调用不发出；调用方排队等恢复。"""


@dataclass
class Completion:
    text: str
    model: str
    demo: bool
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
    attempts: int = 1
    pseudonymized: bool = False
    external: bool = False      # 是否发给了公司外部的模型服务
    tool_calls: int = 0         # 本次答复中模型发起的工具调用次数（A7）
    family: str = ""            # 模型家族（只在配置了模型目录时填，G2）
    degraded: bool = False      # 评审 / 仲裁找不到不同家族，同家族降级运行（调用方提高抽检）
    fallbacks: int = 0          # 首选不可用、换了几次备选


@dataclass
class ToolUse:
    """stream() 在执行一次工具调用前产出，name 为函数名（调用方据此提示“正在调用…”）。"""
    name: str


@dataclass
class _Prepared:
    model: str
    payload: dict
    pseudo: Pseudonymizer | None = None
    started: float = field(default_factory=time.monotonic)
    call_id: str = ""            # #2497 补充 6：LLM_WEB_SEARCH 打开后每次调用带编号，供对照出口记录


# ---- 测试钩子：注入模拟的传输层和睡眠函数 ----
_transport: httpx.BaseTransport | None = None
_sleep = time.sleep


def set_transport(transport: httpx.BaseTransport | None) -> None:
    """测试用：让网关请求发到 httpx.MockTransport，而不是真实地址。"""
    global _transport
    _transport = transport
    _health_cache.clear()
    _rerank_last.clear()
    _model_down.clear()
    _outage.clear()


def _client() -> httpx.Client:
    s = get_settings()
    timeout = httpx.Timeout(s.llm_timeout_seconds, connect=s.llm_connect_timeout_seconds)
    return httpx.Client(timeout=timeout, transport=_transport)


def _headers() -> dict:
    key = get_settings().llm_api_key
    return {"Authorization": f"Bearer {key}"} if key else {}


def _url(path: str) -> str:
    return get_settings().llm_base_url.rstrip("/") + path


def _endpoint(entry: model_catalog.ModelEntry | None) -> tuple[str | None, dict | None]:
    """目录里自带接口地址 / 密钥的模型（另一家模型平台）发到自己的地址；其余 (None, None) 照旧。"""
    if entry is None or not (entry.base_url or entry.api_key_env):
        return None, None
    url = (entry.base_url.rstrip("/") + "/chat/completions") if entry.base_url else None
    key = entry.api_key()
    return url, (_headers() if key is None else ({"Authorization": f"Bearer {key}"} if key else {}))


_model_down: dict[str, float] = {}   # 目录里最近调用失败的模型 → 失败时刻；LLM_HEALTH_TTL_SECONDS 内排到最后再试
ROLES = ("generate", "review", "arbitrate")


def _plan(role: str, level: str, exclude_families: Iterable[str]) -> model_catalog.Plan | None:
    """未配置模型目录（或目录里没有一个已评测的模型）返回 None：照旧按等级用单个模型。"""
    if role not in ROLES:
        raise ValueError(f"unknown role {role}")
    try:
        cat = model_catalog.load()
    except model_catalog.CatalogError as e:
        raise GatewayError(f"模型目录配置有误：{e}") from e
    if cat is None:
        return None
    plan = model_catalog.plan(cat, role, level, exclude_families)
    return plan if plan.models else None


def _ordered(models: tuple[model_catalog.ModelEntry, ...]) -> list[model_catalog.ModelEntry]:
    ttl, now = get_settings().llm_health_ttl_seconds, time.monotonic()
    return sorted(models, key=lambda m: m.id in _model_down and now - _model_down[m.id] < ttl)


def _send_planned(client: httpx.Client, p: _Prepared, plan: model_catalog.Plan | None,
                  stream: bool) -> tuple[httpx.Response, int, model_catalog.ModelEntry | None, int]:
    """按目录的顺序发请求：一个模型重试后仍失败就换下一个。返回 (响应, 总尝试次数, 用上的模型, 换了几次)。"""
    if plan is None:
        resp, attempts = _send(client, p.payload, stream=stream)
        return resp, attempts, None, 0
    total, last = 0, None
    for i, entry in enumerate(_ordered(plan.models)):
        p.model = p.payload["model"] = entry.id
        url, headers = _endpoint(entry)
        try:
            resp, attempts = _send(client, p.payload, stream=stream, url=url, headers=headers)
        except GatewayError as e:
            total, last = total + e.attempts, e
            _model_down[entry.id] = time.monotonic()
            continue
        _model_down.pop(entry.id, None)
        return resp, total + attempts, entry, i
    assert last is not None
    last.attempts = total
    raise last


def model_for(level: str) -> str:
    s = get_settings()
    return {"reasoning": s.llm_model_reasoning, "light": s.llm_model_light}.get(level, s.llm_model_standard)


def build_messages(message: str, tier: str, project_code: str, system: str | None = None,
                   history: list[dict] | None = None) -> list[dict]:
    """system 为 Agent 运行时组装的系统提示（公共规范 + 角色 md + 项目卡）；不传时用平台默认提示。
    严格保护的占位符要求无论用哪种系统提示都追加一次。history 为之前的 user / assistant 消息。"""
    base = system if system is not None else SYSTEM_BASE + f"当前项目代号：{project_code}。"
    if tier == "strict":
        base += "\n\n" + SYSTEM_STRICT
    msgs = [{"role": "system", "content": base}]
    msgs += [{"role": m["role"], "content": m["content"]} for m in (history or [])]
    msgs.append({"role": "user", "content": message})
    return msgs


def uses_external_model() -> bool:
    """当前是否会把请求发给公司外部的模型服务（配置了地址且 LLM_EXTERNAL=true）。"""
    s = get_settings()
    return bool(s.llm_external and s.llm_base_url)


def _prepare(message: str, tier: str, project_code: str, level: str, terms: dict[str, str] | None,
             stream: bool, system: str | None = None, history: list[dict] | None = None) -> _Prepared:
    s = get_settings()
    if tier == "strict" and uses_external_model():
        # 严格保护承诺“不发送给任何外部人工智能服务”（客户告知模板），在发出任何请求前拒绝
        raise ExternalModelForbidden("严格保护项目不得使用外部模型；当前平台接的是外部测试模型")
    result = check(message)
    if result.blocked:
        raise BlockedError(result)
    # 外部模型强制假名化（决策记录：接入云端模型时标准保护必须开启）
    pseudonymize = s.llm_pseudonymize or uses_external_model()
    pseudo = Pseudonymizer.from_terms(terms) if pseudonymize and terms else None
    text = pseudo.apply(message) if pseudo else message
    if pseudo:
        history = [{**m, "content": pseudo.apply(m["content"])} for m in (history or [])]
        system = pseudo.apply(system) if system else system
    model = model_for(level)
    payload = {"model": model, "messages": build_messages(text, tier, project_code, system, history),
               "temperature": 0.3}
    call_id = ""
    if s.llm_web_search:   # #2497 两步法：带项目内容的调用恒关搜索，显式告诉模型方；带调用编号供出口核实
        call_id = uuid.uuid4().hex
        payload["web_search"] = {"enabled": False}
        payload["metadata"] = {"call_id": call_id}
    if stream:
        payload["stream"] = True
        payload["stream_options"] = {"include_usage": True}
    return _Prepared(model=model, payload=payload, pseudo=pseudo, call_id=call_id)


# #2517：429 后全进程共享的冷却截止时刻（monotonic）。知识后台（lane=kb）的调用先等到冷却期过去再发，
# 不让十几个补全 / 抽检线程同时撞限流；对话、交付链不等（只按自己的重试退避）。
_rate_until = 0.0
RATE_COOL_MAX = 300.0      # Retry-After 再长，冷却也不超过 5 分钟


def _retry_after(resp: httpx.Response) -> float:
    try:
        return float(resp.headers.get("retry-after", 0))
    except ValueError:
        return 0.0


def _note_rate_limited(resp: httpx.Response) -> None:
    global _rate_until
    cool = get_settings().llm_rate_limit_cooldown_seconds
    if cool <= 0:
        return
    _rate_until = max(_rate_until, time.monotonic() + min(max(cool, _retry_after(resp)), RATE_COOL_MAX))


def rate_cool_left() -> float:
    """#2517：共享冷却还剩多少秒（0 = 不在冷却期），jobs 据此给撞限流的任务排下次领取时间。"""
    return max(_rate_until - time.monotonic(), 0.0)


_cool_wait: ContextVar[bool] = ContextVar("gateway_cool_wait", default=False)


@contextmanager
def cool_wait(on: bool = True) -> Iterator[None]:
    """#2517 复核：只有 worker 的批量道 / 长任务道 / 补全道允许睡在冷却期上（jobs.run_once 设）；
    日常道和 API 请求遇冷却期直接抛 RateLimited，不占住 worker 主循环、下轮再做。"""
    token = _cool_wait.set(on)
    try:
        yield
    finally:
        _cool_wait.reset(token)


def _wait_rate_cool(attempt: int) -> None:
    """知识后台：冷却期内先等（仅允许等待的道）；日常道或剩余整体截止等不到冷却结束就不发请求，抛 RateLimited。"""
    if _lane.get() != "kb" or get_settings().llm_rate_limit_cooldown_seconds <= 0:
        return
    wait = _rate_until - time.monotonic()
    if wait <= 0:
        return
    left = _remaining()
    if not _cool_wait.get() or (left is not None and wait > left):
        raise RateLimited("模型服务限流冷却中，本次不发送", max(attempt - 1, 0))
    _sleep(wait)


def _backoff(attempt: int, resp: httpx.Response | None = None) -> None:
    delay = get_settings().llm_retry_backoff_seconds * (2 ** (attempt - 1))
    if resp is not None:  # 服务端给了 Retry-After 时照办，但不超过 30 秒
        delay = min(max(delay, _retry_after(resp)), 30.0)
    _sleep(delay)


def _send(client: httpx.Client, payload: dict, stream: bool, url: str | None = None,
          headers: dict | None = None) -> tuple[httpx.Response, int]:
    """发请求，可重试的错误按指数退避重试。返回 (响应, 尝试次数)；stream=True 时响应未读取，调用方负责关闭。
    url / headers 不传时发到大模型的 /chat/completions；向量化传向量服务的地址。"""
    target = url or _url("/chat/completions")
    service = metrics.upstream_service(target)
    start = time.perf_counter()
    outcome = "error"
    try:
        resp, attempts = _send_with_retry(client, payload, stream, target, headers)
        outcome = "ok"
        return resp, attempts
    finally:
        metrics.UPSTREAM_REQUESTS.labels(service, outcome).inc()
        metrics.UPSTREAM_LATENCY.labels(service).observe(time.perf_counter() - start)


def _send_within_deadline(client: httpx.Client, req: httpx.Request, stream: bool) -> httpx.Response:
    """#2142：单次请求的墙钟总时限 LLM_CALL_DEADLINE_SECONDS（0 = 关）。httpx 的读超时只管单次读，模型持续慢速吐字不会触发；
    这里在子线程里发送，主线程最多等这么久，到点抛 httpx.ReadTimeout 走现有重试、超时判定路径。
    被放弃的子线程照样收尾，晚到的响应直接关掉（不再交回调用方）。"""
    limit = float(get_settings().llm_call_deadline_seconds)
    left = _remaining()
    if left is not None:                         # #2343：不超过整体截止
        limit = min(limit, left) if limit > 0 else left
        if limit <= 0:
            raise httpx.ReadTimeout("模型调用超过整体截止时间", request=req)
    if limit <= 0:
        return client.send(req, stream=stream)
    box: dict = {}
    done = threading.Event()
    lock = threading.Lock()

    def run() -> None:
        try:
            box["resp"] = client.send(req, stream=stream)
        except BaseException as e:  # noqa: BLE001  交回主线程原样抛出
            box["error"] = e
        with lock:
            done.set()
            late = box.get("abandoned") and box.get("resp")
        if late:
            late.close()

    ctx = contextvars.copy_context()
    threading.Thread(target=ctx.run, args=(run,), daemon=True, name="llm-call").start()
    if not done.wait(limit):
        with lock:
            if not done.is_set():
                box["abandoned"] = True
                raise httpx.ReadTimeout(f"模型调用超过墙钟时限 {limit:g} 秒", request=req)
    if "error" in box:
        raise box["error"]
    return box["resp"]


def _send_with_retry(client: httpx.Client, payload: dict, stream: bool, target: str,
                     headers: dict | None) -> tuple[httpx.Response, int]:
    max_attempts = get_settings().llm_max_retries + 1
    last_error = "unknown"
    for attempt in range(1, max_attempts + 1):
        _wait_rate_cool(attempt)
        try:
            req = client.build_request("POST", target, json=payload, headers=_headers() if headers is None else headers)
            resp = _send_within_deadline(client, req, stream)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout, httpx.RemoteProtocolError) as e:
            last_error = type(e).__name__
            left = _remaining()
            if attempt < max_attempts and (left is None or left > 0):   # #2343：整体截止到了不再重试
                _backoff(attempt)
                continue
            raise GatewayError(f"模型服务连接失败：{last_error}", attempt,
                               timeout=isinstance(e, httpx.TimeoutException)) from e
        if resp.status_code in RETRY_STATUS:
            last_error = f"HTTP {resp.status_code}"
            resp.close()
            if resp.status_code == 429:
                _note_rate_limited(resp)
            if attempt < max_attempts:
                _backoff(attempt, resp)
                continue
            if resp.status_code == 429:
                raise RateLimited(f"模型服务限流：{last_error}", attempt)
            raise GatewayError(f"模型服务暂时不可用：{last_error}", attempt)
        if resp.status_code >= 400:
            resp.close()
            raise GatewayError(f"模型服务拒绝请求：HTTP {resp.status_code}", attempt)
        return resp, attempt
    raise GatewayError(f"模型服务暂时不可用：{last_error}", max_attempts)  # pragma: no cover


def _usage(data: dict) -> tuple[int, int]:
    u = data.get("usage") or {}
    return int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)


def _elapsed_ms(p: _Prepared) -> int:
    return int((time.monotonic() - p.started) * 1000)


# 三期 G2：本上下文（请求 / 后台任务线程）最近一次生成调用用的 (模型, 家族)。Agent 随后写章节时记进章节版本；
# 评审、仲裁调用不改写。
# 四期 A31⑪：网关优先级 对话 > 交付链 > 知识后台。LLM_MAX_CONCURRENCY 限定同时在途的模型调用数（0 = 不限），
# 并发位满时空出的位先给优先级高的等待者；同级先到先得。对话走 stream()，其余按调用方所在区（agents/call.py 设 lane）。
LANES = {"chat": 0, "delivery": 1, "kb": 2}
_lane: ContextVar[str] = ContextVar("gateway_lane", default="delivery")


class PriorityGate:
    def __init__(self, limit: int) -> None:
        self.limit, self.busy, self._seq = limit, 0, 0
        self._waiting: list[tuple[int, int]] = []
        self._since: dict[tuple[int, int], float] = {}   # 六期 #922：每个等待者开始排队的时刻，算最久等了多久
        self._cv = threading.Condition()

    def acquire(self, lane: str) -> None:
        with self._cv:
            if self.limit <= 0:
                return
            self._seq += 1
            me = (LANES.get(lane, 1), self._seq)
            self._waiting.append(me)
            self._since[me] = time.monotonic()
            try:
                while self.busy >= self.limit or min(self._waiting) != me:
                    self._cv.wait()
            except BaseException:            # #2343：等位时被注入超时等，出队并唤醒后来者，否则同级永远轮不到
                self._waiting.remove(me)
                self._since.pop(me, None)
                self._cv.notify_all()
                raise
            self._waiting.remove(me)
            self._since.pop(me, None)
            self.busy += 1
            self._cv.notify_all()

    def release(self) -> None:
        with self._cv:
            if self.limit <= 0:
                return
            self.busy -= 1
            self._cv.notify_all()

    def stats(self) -> tuple[int, float]:
        """(排队中的调用数, 最久的已等秒数)；不限并发时恒为 (0, 0)。"""
        with self._cv:
            if not self._since:
                return 0, 0.0
            return len(self._since), time.monotonic() - min(self._since.values())


_gate: PriorityGate | None = None
_gate_lock = threading.Lock()


def _the_gate() -> PriorityGate:
    global _gate
    limit = get_settings().llm_max_concurrency
    with _gate_lock:
        if _gate is None or _gate.limit != limit:
            _gate = PriorityGate(limit)
        return _gate


def queue_state() -> tuple[int, float]:
    """六期 #922：本进程网关排队状况 (排队数, 最久已等秒数)，给系统管理员的“网关排队超过阈值”卡用。"""
    return _the_gate().stats()


def current_lane() -> str:
    return _lane.get()


@contextmanager
def lane(name: str) -> Iterator[None]:
    token = _lane.set(name)
    try:
        yield
    finally:
        _lane.reset(token)


_deadline: ContextVar[float] = ContextVar("gateway_deadline", default=0.0)   # #2343 整体截止时刻（monotonic，0 = 不限）


@contextmanager
def _deadline_scope() -> Iterator[float]:
    """#2343：一次 complete()/stream() 的整体截止 LLM_TOTAL_DEADLINE_SECONDS，含排队、重试、备选、续写与流式输出，
    不让每次请求的墙钟时限 × 重试叠到任务限时（900 秒）那么长。交出截止时刻（0 = 不限）。
    流式生成器可能在别的 Context 里恢复执行（StreamingResponse 逐块迭代），所以不用 Token.reset，而是写回原值。"""
    total = float(get_settings().llm_total_deadline_seconds)
    end = time.monotonic() + total if total > 0 else 0.0
    prev = _deadline.get()
    _deadline.set(end)
    try:
        yield end
    finally:
        _deadline.set(prev)


def _remaining() -> float | None:
    """离整体截止还剩的秒数；没设截止为 None。"""
    end = _deadline.get()
    return end - time.monotonic() if end else None


@contextmanager
def _slot(name: str) -> Iterator[float]:
    g = _the_gate()
    with _deadline_scope() as end:
        g.acquire(name)
        try:
            yield end
        finally:
            g.release()


_generation: ContextVar[tuple[str, str]] = ContextVar("gateway_generation", default=("", ""))


def generation_model() -> tuple[str, str]:
    """最近一次生成调用的 (模型 ID, 家族)；没配目录时家族按模型 ID 推断，推断不出为空。"""
    model, family = _generation.get()
    return model, family or (model_catalog.family_of(model) if model else "")


def _note_generation(role: str, model: str, family: str) -> None:
    if role == "generate" and model:
        _generation.set((model, family))


# ---- 总成附录 F.3：模型不可用判定（只在网关判，不切换到任何外部服务，红线 2） ----
# 同类调用（生成 / 评审 / 仲裁 / 对话）连续 OUTAGE_TRIP 次超时（单次 OUTAGE_CALL_SECONDS 秒）判不可用；此后本类调用
# 直接抛 ModelUnavailable，每 LLM_HEALTH_TTL_SECONDS 放一次试探，试探成功即解除。健康检查失败同样判不可用，检查恢复即解除。
OUTAGE_TRIP = 3
OUTAGE_CALL_SECONDS = 30.0
_outage: dict[str, list[float]] = {}     # 调用类别 → [连续超时次数, 最近一次超时或试探的时刻]


def _outage_gate(kind: str) -> None:
    st = _outage.get(kind)
    if not st or st[0] < OUTAGE_TRIP:
        return
    now = time.monotonic()
    if now - st[1] < get_settings().llm_health_ttl_seconds:
        raise ModelUnavailable("模型暂不可用，已排队等恢复")
    st[1] = now                          # 放这一次试探


def _outage_note(kind: str, ok: bool, *, timed_out: bool = False) -> None:
    if ok:
        _outage.pop(kind, None)
    elif timed_out:
        st = _outage.setdefault(kind, [0, 0.0])
        st[0], st[1] = st[0] + 1, time.monotonic()
    # 其他失败（拒绝请求、无法解析）不算超时，也不打断连续计数


def _timed_out(e: GatewayError, started: float) -> bool:
    return e.timeout or time.monotonic() - started >= OUTAGE_CALL_SECONDS


def unavailable(probe: bool = True) -> bool:
    """当前是否判“模型不可用”：某类调用连续超时达到阈值，或网关健康检查失败。未配置模型地址（演示）不算不可用。
    probe=False 只看已有结果（连续超时计数、未过期的健康检查缓存），不发健康检查。"""
    if any(st[0] >= OUTAGE_TRIP for st in _outage.values()):
        return True
    if not probe:
        s = get_settings()
        cached = _health_cache.get(s.llm_base_url)
        return bool(s.llm_base_url and cached and time.monotonic() - cached[0] < s.llm_health_ttl_seconds
                    and cached[1].startswith("down"))
    return availability().startswith("down")


def _planned_guarded(client: httpx.Client, p: _Prepared, plan: model_catalog.Plan | None, stream: bool,
                     kind: str) -> tuple[httpx.Response, int, model_catalog.ModelEntry | None, int]:
    _outage_gate(kind)
    started = time.monotonic()
    try:
        out = _send_planned(client, p, plan, stream=stream)
    except GatewayError as e:
        _outage_note(kind, False, timed_out=_timed_out(e, started))
        raise
    _outage_note(kind, True)
    return out


def complete(message: str, *, tier: str, project_code: str, level: str = "standard",
             terms: dict[str, str] | None = None, system: str | None = None,
             history: list[dict] | None = None, role: str = "generate",
             exclude_families: Iterable[str] = ()) -> Completion:
    """role：generate（生成，默认）/ review（评审、知识审核）/ arbitrate（仲裁）；exclude_families 为生成方
    （仲裁时为生成方和评审方）的模型家族。只在配置了模型目录时起作用。"""
    p = _prepare(message, tier, project_code, level, terms, stream=False, system=system, history=history)
    plan = _plan(role, level, exclude_families)
    if plan is not None:
        p.model = p.payload["model"] = plan.models[0].id
    if not get_settings().llm_base_url:
        return Completion(text=DEMO_TEXT, model=p.model, demo=True, family=plan.models[0].family if plan else "",
                          degraded=plan.degraded if plan else False)
    text = ""
    prompt_tokens = completion_tokens = 0
    attempts = 0
    entry: model_catalog.ModelEntry | None = None
    fallbacks = 0
    payload = p.payload
    with _slot(current_lane()), _client() as client:
        for rounds in range(get_settings().llm_max_continuations + 1):
            if rounds == 0:      # 首轮按模型目录选型，失败换备选（G2）；续写沿用选中的模型
                resp, n, entry, fallbacks = _planned_guarded(client, p, plan, False, role)
            else:
                url, headers = _endpoint(entry)
                resp, n = _send(client, payload, stream=False, url=url, headers=headers)
            attempts += n
            try:
                data = resp.json()
                choice = data["choices"][0]
                part = choice["message"]["content"] or ""
            except (ValueError, KeyError, IndexError, TypeError) as e:
                raise GatewayError("模型返回的结果无法解析", attempts) from e
            if p.call_id and _search_domains(data, any_hit=True):
                _search_leak(p.call_id, "response")
                raise GatewayError("关搜索的调用返回了搜索结果，已告警并丢弃（#2497 出口核实）", attempts)
            text += part
            pt, ct = _usage(data)
            prompt_tokens += pt
            completion_tokens += ct
            if choice.get("finish_reason") != "length":
                break
            # 输出撞到模型的输出上限被截断：带上已输出的部分请模型接着写，写完为止
            payload = {**p.payload, "messages": [*p.payload["messages"],
                                                {"role": "assistant", "content": text},
                                                {"role": "user", "content": CONTINUE_NOTE}]}
        else:
            raise GatewayError(f"模型输出被截断：达到输出上限，续写 {get_settings().llm_max_continuations} 次后仍未完成", attempts)
    _note_generation(role, entry.id if entry else data.get("model", p.model), entry.family if entry else "")
    return Completion(text=p.pseudo.restore(text) if p.pseudo else text, model=data.get("model", p.model),
                      demo=False, prompt_tokens=prompt_tokens, completion_tokens=completion_tokens,
                      latency_ms=_elapsed_ms(p), attempts=attempts, pseudonymized=p.pseudo is not None,
                      external=uses_external_model(), family=entry.family if entry else "",
                      degraded=bool(plan and plan.degraded), fallbacks=fallbacks)


def stream(message: str, *, tier: str, project_code: str, level: str = "standard",
           terms: dict[str, str] | None = None, system: str | None = None,
           history: list[dict] | None = None, tools: list[dict] | None = None,
           run_tool: Callable[[str, str], dict] | None = None) -> Iterator[str | ToolUse | Completion]:
    """逐段产出回复文本（str），最后产出一个 Completion（text 为完整回复，带用量）。

    机密级拦截在第一次迭代时就会抛出 BlockedError；开始输出前的连接问题抛出 GatewayError。
    传 tools（function calling 的函数定义）和 run_tool(函数名, 参数 JSON) → 结果时（二期 A7）：模型返回
    tool_calls 就先产出 ToolUse、执行、把结果作为 tool 消息交回模型，再请求下一轮；用满 LLM_TOOL_MAX_ROUNDS 轮或
    LLM_TOOL_MAX_CALLS 次后，最后一轮不带工具定义，把工具结果整理成一段文字要求直接答复（外部 deepseek-flash 在
    tool_choice=none 时仍只输出调用标记，#179 测试）；最后仍没有答复时给一句提示，不留空回复。工具结果先过机密级检测（命中的只回错误说明）、截断、假名化；
    参数先把占位符换回真名再交给 run_tool。各轮文本连成一条答复，用量相加。
    """
    p = _prepare(message, tier, project_code, level, terms, stream=True, system=system, history=history)
    use_tools = bool(tools and run_tool)
    s = get_settings()
    plan = _plan("generate", level, ())
    if plan is not None:
        p.model = p.payload["model"] = plan.models[0].id
    if use_tools:
        p.payload["tools"] = tools
        p.payload["tool_choice"] = "auto"
        if s.llm_model_tools:                       # 对话带工具时指定的模型优先于目录
            p.model = p.payload["model"] = s.llm_model_tools
            plan = None
    if not get_settings().llm_base_url:
        for i in range(0, len(DEMO_TEXT), 12):
            yield DEMO_TEXT[i:i + 12]
        yield Completion(text=DEMO_TEXT, model=p.model, demo=True, family=plan.models[0].family if plan else "")
        return

    restorer = p.pseudo.stream_restorer() if p.pseudo else None
    parts: list[str] = []
    model, prompt_tokens, completion_tokens = p.model, 0, 0
    calls, rounds, final = 0, 0, False
    entry: model_catalog.ModelEntry | None = None
    fallbacks, first = 0, True

    def emit(text: str) -> Iterator[str]:
        out = restorer.feed(text) if restorer else text
        if out:
            parts.append(out)
            yield out

    with _slot("chat") as end, _client() as client:
        while True:
            _deadline.set(end)                   # #2343：生成器换了 Context 恢复时，续写请求仍受整体截止约束
            if first:                            # 只在开始输出前换备选模型；之后各轮沿用同一个模型
                resp, attempts, entry, fallbacks = _planned_guarded(client, p, plan, True, "chat")
                model, first = p.model, False
                _note_generation("generate", entry.id if entry else model, entry.family if entry else "")  # 本轮工具写章节时用
            else:
                url, headers = _endpoint(entry)
                resp, attempts = _send(client, p.payload, stream=True, url=url, headers=headers)
            raw: list[str] = []                  # 本轮模型原样输出（假名化状态），交回模型时用
            pending: dict[int, dict] = {}        # 流式下发的工具调用，按 index 拼接
            markup = _MarkupFilter() if use_tools else None
            try:
                for line in resp.iter_lines():
                    if end and time.monotonic() >= end:   # #2343：慢速吐字也受整体截止约束
                        raise httpx.ReadTimeout("模型输出超过整体截止时间", request=resp.request)
                    if not line.startswith("data:"):
                        continue
                    body = line[5:].strip()
                    if body == "[DONE]":
                        break
                    try:
                        chunk = json.loads(body)
                    except ValueError:
                        continue
                    model = chunk.get("model") or model
                    if chunk.get("usage"):
                        pt, ct = _usage(chunk)
                        prompt_tokens, completion_tokens = prompt_tokens + pt, completion_tokens + ct
                    for choice in chunk.get("choices") or []:
                        d = choice.get("delta") or {}
                        delta = d.get("content") or ""
                        if delta:
                            text = markup.feed(delta) if markup else delta
                            raw.append(text)
                            yield from emit(text)
                        for tc in d.get("tool_calls") or []:
                            slot = pending.setdefault(tc.get("index", 0), {"id": "", "name": "", "arguments": ""})
                            fn = tc.get("function") or {}
                            slot["id"] = tc.get("id") or slot["id"]
                            slot["name"] += fn.get("name") or ""
                            slot["arguments"] += fn.get("arguments") or ""
            except httpx.HTTPError as e:
                raise GatewayError(f"模型输出中断：{type(e).__name__}", attempts) from e
            finally:
                resp.close()
            garbled = False
            if markup:
                text, found, garbled = markup.finish()
                raw.append(text)
                yield from emit(text)
                for c in found:            # 写在正文里的调用标记还原成工具调用（外部 DeepSeek 多轮后会这样）
                    pending[len(pending) + 1000] = c
            if restorer:
                tail = restorer.flush()
                if tail:
                    parts.append(tail)
                    yield tail
            if final:
                break
            if garbled and not pending and not "".join(raw).strip():
                # 只有解析不出来的调用标记、没有答复：最后一轮，要求直接答复
                final = True
                p.payload = _final_payload(p.payload)
                continue
            if not (use_tools and pending):
                break
            rounds += 1
            todo = [pending[k] for k in sorted(pending)]
            for i, c in enumerate(todo):
                c["id"] = c["id"] or f"call_{rounds}_{i}"
            p.payload["messages"].append({"role": "assistant", "content": "".join(raw), "tool_calls": [
                {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}}
                for c in todo]})
            for c in todo:
                calls += 1
                if calls > s.llm_tool_max_calls:
                    result: object = {"error": f"本次提问的工具调用已达上限（{s.llm_tool_max_calls} 次），请根据已有结果直接答复"}
                else:
                    yield ToolUse(c["name"])
                    args = p.pseudo.restore(c["arguments"]) if p.pseudo else c["arguments"]
                    result = run_tool(c["name"], args)
                p.payload["messages"].append({"role": "tool", "tool_call_id": c["id"],
                                              "content": _tool_content(result, p.pseudo)})
            if rounds >= s.llm_tool_max_rounds or calls >= s.llm_tool_max_calls:
                final = True
                p.payload = _final_payload(p.payload)
    if use_tools and not "".join(parts).strip():
        parts.append(NO_ANSWER)
        yield NO_ANSWER
    yield Completion(text="".join(parts), model=model, demo=False, prompt_tokens=prompt_tokens,
                     completion_tokens=completion_tokens, latency_ms=_elapsed_ms(p), attempts=attempts,
                     pseudonymized=p.pseudo is not None, external=uses_external_model(), tool_calls=calls,
                     family=entry.family if entry else "", fallbacks=fallbacks)


TOOL_RESULT_CHARS = 8000
FINAL_PROMPT = ("（平台提示：本次提问的工具调用已结束。以下是你调用工具得到的结果，请据此直接用中文答复上面的问题；"
                "不要再调用工具，也不要输出任何调用标记。结果里没有的依据按公共规范标注【依据待核实】。）")
NO_ANSWER = "（模型没有给出答复，请重试或换个问法。）"
FINAL_RESULTS_CHARS = 24000


def _final_payload(payload: dict) -> dict:
    """最后一轮：去掉工具定义和工具消息，把各次工具结果（已过检测、假名化）整理成一条用户消息。"""
    names = {c["id"]: c["function"]["name"] for m in payload["messages"] for c in m.get("tool_calls") or []}
    labels = {"kb_search": "知识检索", "basis_lookup": "依据查询", "kb_mapping": "控制映射查询",
              "project_read": "读项目区", "project_evidence": "查证据", "quality_check": "质量检查"}
    msgs, notes = [], []
    for m in payload["messages"]:
        if m["role"] == "tool":
            name = names.get(m.get("tool_call_id"), "")
            notes.append(f"【{labels.get(name, name or '工具')}】{m['content']}")
        elif m["role"] == "assistant" and m.get("tool_calls"):
            if (m.get("content") or "").strip():
                msgs.append({"role": "assistant", "content": m["content"]})
        else:
            msgs.append(m)
    results = "\n\n".join(notes)[:FINAL_RESULTS_CHARS] or "（没有可用的工具结果）"
    msgs.append({"role": "user", "content": f"{FINAL_PROMPT}\n\n{results}"})
    return {k: v for k, v in payload.items() if k not in ("tools", "tool_choice")} | {"messages": msgs}
_MARK = "<\uff5c"                                    # “<｜”：DeepSeek 内部调用标记的开头，正常答复里几乎不会出现
_INVOKE = re.compile(r'invoke\s+name="([\w.]+)"\s*>(.*?)(?=<[^>]*invoke|$)', re.S)
_PARAM = re.compile(r'parameter\s+name="(\w+)"([^>]*)>(.*?)</', re.S)


class _MarkupFilter:
    """从流式正文里截下模型写成文本的工具调用标记（DeepSeek 的 DSML），不外发、不存。

    看到“<｜”起截留到本轮结束；本轮结束时，含 DSML 的解析成工具调用，解析不出来的整段丢弃（garbled），
    不含 DSML 的原样补发。末尾单独的“<”先留着，看下一段再定。"""

    def __init__(self) -> None:
        self.held, self.capturing = "", False

    def feed(self, delta: str) -> str:
        if self.capturing:
            self.held += delta
            return ""
        s, self.held = self.held + delta, ""
        i = s.find(_MARK)
        if i >= 0:
            self.capturing, self.held = True, s[i:]
            return s[:i]
        if s.endswith("<"):
            self.held = "<"
            return s[:-1]
        return s

    def finish(self) -> tuple[str, list[dict], bool]:
        """返回 (要补发的正文, 解析出的调用 [{id, name, arguments}], 是否丢弃了解析不出的标记)。"""
        held, self.held, self.capturing = self.held, "", False
        if "DSML" not in held:
            return held, [], False
        calls = []
        for name, body in _INVOKE.findall(held):
            args: dict = {}
            for key, attrs, value in _PARAM.findall(body):
                value = value.strip()
                if 'string="false"' in attrs:
                    try:
                        value = json.loads(value)
                    except ValueError:
                        pass
                args[key] = value
            calls.append({"id": "", "name": name, "arguments": json.dumps(args, ensure_ascii=False)})
        return "", calls, not calls


def _tool_content(result: object, pseudo: Pseudonymizer | None) -> str:
    """工具结果 → 交回模型的 tool 消息正文：命中机密级的只回错误说明（类别），过长的截断，再假名化。"""
    text = json.dumps(result, ensure_ascii=False, default=str)
    hit = check(text)
    if hit.blocked:
        cats = "、".join(sorted({f.label for f in hit.findings}))
        return json.dumps({"error": f"工具结果含机密级内容（{cats}），未发给模型"}, ensure_ascii=False)
    if len(text) > TOOL_RESULT_CHARS:
        text = text[:TOOL_RESULT_CHARS] + "…（结果过长已截断，请缩小范围或用 limit、offset 分次读取）"
    return pseudo.apply(text) if pseudo else text


# ---- 可用性检查 ----
_health_cache: dict[str, tuple[float, str]] = {}
# 最近一次真实重排调用的结果（地址 -> 失败原因，成功为 None）：欠费（402）、密钥失效时
# 模型列表照样能取到，只有实际调用才看得出来；健康检查据此报异常。
_rerank_last: dict[str, str | None] = {}


# ---- 向量化 ----

EMBED_DIM = 512   # 与数据库向量列一致（迁移 0014_kb_embedding）；换模型时连同迁移一起改


# ---------------------------------------------------------------- 联网搜索（#2497 两步法）

WEB_SEARCH_CALLERS = frozenset({"knowledge", "delivery_step1"})   # 只有网关认的调用方能开，Agent 不能自行打开
WEB_SEARCH_SYSTEM = ("你在为安全咨询团队检索公开资料（法规、标准、监管通知等）。只回答公开问题，"
                     "列出要点并注明来源网址；检索结果只作“网络参考”，不作依据。")
_PROJECT_CODE_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2,}-[A-Z0-9]{1,4}(?![A-Za-z0-9])")   # 项目代号形如 BANK-A


class WebSearchRefused(Exception):
    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason       # project_context / caller / identifiable


@dataclass
class SearchResult:
    enabled: bool                  # False：开关关着（空实现）或未配模型地址，没有发出搜索
    text: str = ""
    domains: list[str] = field(default_factory=list)
    model: str = ""
    refs: list[dict] = field(default_factory=list)   # #2512 网络参考：标题、网址、摘要（只随回答返回，不进审计和日志）


def _message(data: dict) -> dict:
    try:
        msg = data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        return {}
    return msg if isinstance(msg, dict) else {}


def _search_domains(data: dict, any_hit: bool = False) -> list[str]:
    msg = _message(data)
    hits = msg.get("search_results") or data.get("search_results") or []
    if any_hit:   # 只问有没有搜索痕迹（结果或搜索词），出口核实用
        return ["*"] if hits or msg.get("search_queries") else []
    hosts = {httpx.URL(h["url"]).host for h in hits if isinstance(h, dict) and h.get("url")}
    return sorted(h for h in hosts if h)


def _search_refs(data: dict) -> list[dict]:
    """搜索结果整理成“网络参考”：只收 http(s) 网址，按网址去重；摘要截 300 字。"""
    out: dict[str, dict] = {}
    for h in _message(data).get("search_results") or data.get("search_results") or []:
        url = h.get("url") if isinstance(h, dict) else None
        if not isinstance(url, str) or not url.startswith(("https://", "http://")) or url in out:
            continue
        summary = next((h[k] for k in ("summary", "snippet", "content") if isinstance(h.get(k), str)), "")
        out[url] = {"kind": "web", "title": str(h.get("title") or "")[:200], "url": url[:500],
                    "summary": summary[:300]}
    return list(out.values())


def _search_leak(call_id: str, source: str, db=None, actor: str = "gateway") -> None:
    """关搜索的调用却有搜索（模型返回了搜索结果 / 出口记录对不上）：计告警指标并写审计，只记调用编号。"""
    from ..core import audit
    from ..core.db import SessionLocal

    metrics.WEB_SEARCH_ALERTS.labels("leak").inc()
    if db is not None:
        audit.record(db, actor=actor, action="gateway.web_search_leak", result="blocked", call_id=call_id, source=source)
        return
    with SessionLocal() as own:
        audit.record(own, actor=actor, action="gateway.web_search_leak", result="blocked", call_id=call_id,
                     source=source)


def egress_reconcile(db, searched_call_ids: Iterable[str], *, actor: str) -> list[str]:
    """#2497 补充 6：拿公司代理出口记录里“发出了搜索”的调用编号对照审计，不是 web_search() 放行（ok）的
    一律判“关搜索仍搜索”，逐条告警并审计。返回对不上的编号。出口记录格式待 #2500 运维答复后接入。"""
    from sqlalchemy import select

    from ..models import AuditLog

    approved: set[str] = set()
    for detail in db.scalars(select(AuditLog.detail).where(AuditLog.action == "gateway.web_search",
                                                           AuditLog.result == "ok")):
        try:
            approved.add(json.loads(detail or "{}").get("call_id", ""))
        except ValueError:
            continue
    bad = [c for c in dict.fromkeys(searched_call_ids) if c and c not in approved]
    for c in bad:
        _search_leak(c, "egress", db=db, actor=actor)
    return bad


def _identifiable(text: str) -> bool:
    """严格档口径的可识别信息：去标识规则（客户名、地名、系统名、IP 等）或项目代号。"""
    from ..kb.deid import deidentify

    return bool(deidentify([("", text)], "q").total or _PROJECT_CODE_RE.search(text))


def web_search(db, question: str, *, caller: str, actor: str, tier: str = "standard", project_code: str = "",
               context: str = "", level: str = "standard") -> SearchResult:
    """两步法第一步（决策记录 2026-12-30）：只带公开问题、开搜索，返回“网络参考”供第二步（关搜索）作输入。
    带项目上下文（project_code 或项目区内容）一律拒绝；问题先过 guard，严格档再查可识别信息。
    每次都写审计 gateway.web_search：次数、问题长度、问题哈希、访问域名，不记问题和结果原文。"""
    from ..core import audit

    s = get_settings()
    call_id = uuid.uuid4().hex
    q_hash = hashlib.sha256(question.encode("utf-8")).hexdigest()[:16]

    def note(result: str, **extra) -> None:
        audit.record(db, actor=actor, action="gateway.web_search", result=result, caller=caller, tier=tier,
                     count=1, q_len=len(question), q_hash=q_hash, call_id=call_id, **extra)

    if project_code or context:
        note("refused", reason="project_context")
        raise WebSearchRefused("project_context", "带项目上下文的调用不能开联网搜索（两步法：第一步只带公开问题）")
    if caller not in WEB_SEARCH_CALLERS:
        note("refused", reason="caller")
        raise WebSearchRefused("caller", "联网搜索只由网关按调用方（知识侧 / 交付侧第一步）打开")
    result = check(question)
    if result.blocked:
        note("blocked", categories=sorted({f.kind for f in result.findings}))
        raise BlockedError(result)
    if tier == "strict" and _identifiable(question):
        note("refused", reason="identifiable")
        raise WebSearchRefused("identifiable", "严格保护：搜索问题含可识别信息，请改写成公开问题")
    if not s.llm_web_search or not s.llm_base_url:
        note("disabled")
        return SearchResult(enabled=False)
    ws: dict = {"enabled": True}
    if caller == "knowledge" and s.llm_web_search_domains.strip():
        ws["domains"] = [d.strip() for d in s.llm_web_search_domains.split(",") if d.strip()]
    model = model_for(level)
    payload = {"model": model, "temperature": 0.3, "web_search": ws,
               "metadata": {"call_id": call_id},
               "messages": [{"role": "system", "content": WEB_SEARCH_SYSTEM}, {"role": "user", "content": question}]}
    with _slot(current_lane()), _client() as client:
        resp, attempts = _send(client, payload, stream=False)
    try:
        data = resp.json()
        text = data["choices"][0]["message"]["content"] or ""
    except (ValueError, KeyError, IndexError, TypeError) as e:
        raise GatewayError("模型返回的结果无法解析", attempts) from e
    # 补充 7：模型最终拼出的搜索词再过 guard + 可识别信息检测（各档都查），命中即拦截、丢弃结果
    terms = [t for t in _message(data).get("search_queries") or [] if isinstance(t, str)]
    hit = sum(1 for t in terms if check(t).blocked or _identifiable(t))
    if hit:
        metrics.WEB_SEARCH_ALERTS.labels("search_term").inc()
        note("blocked", reason="search_term", terms=len(terms), hit_terms=hit,
             term_hashes=[hashlib.sha256(t.encode("utf-8")).hexdigest()[:16] for t in terms])
        raise WebSearchRefused("search_term", "模型拼出的搜索词含机密级或可识别信息，已拦截")
    domains = _search_domains(data)
    allowed = ws.get("domains") or []
    off = [d for d in domains if allowed and not any(d == a or d.endswith("." + a) for a in allowed)]
    note("ok", domains=domains, off_whitelist=len(off), terms=len(terms))
    return SearchResult(enabled=True, text=text, domains=domains, model=data.get("model", model),
                        refs=_search_refs(data))


class EmbeddingDisabled(GatewayError):
    pass


@dataclass
class Embedding:
    vectors: list[list[float]]
    model: str
    attempts: int = 1


def embedding_enabled() -> bool:
    return bool(get_settings().embed_base_url)


def _embed_headers() -> dict:
    key = get_settings().embed_api_key
    return {"Authorization": f"Bearer {key}"} if key else {}


def embed(texts: list[str], *, base_url: str = "", model: str = "", dim: int = 0, api_key: str = "") -> Embedding:
    """把文本转成向量。每条先过机密级检测（命中抛 BlockedError，不发出）；返回维度必须是 EMBED_DIM。
    base_url / model / dim / api_key 只给向量模型对比评测（app/kb/embed_compare.py）换候选模型用，不传照旧按配置。"""
    s = get_settings()
    url = base_url or s.embed_base_url
    if not url:
        raise EmbeddingDisabled("向量服务未配置（EMBED_BASE_URL）")
    model, want = model or s.embed_model, dim or EMBED_DIM
    headers = ({"Authorization": f"Bearer {api_key}"} if api_key else {}) if base_url else _embed_headers()
    for t in texts:
        result = check(t)
        if result.blocked:
            raise BlockedError(result)
    payload = {"model": model, "input": texts}
    with _client() as client:
        resp, attempts = _send(client, payload, stream=False, url=url.rstrip("/") + "/embeddings", headers=headers)
        try:
            data = sorted(resp.json()["data"], key=lambda d: d["index"])
            vectors = [[float(x) for x in d["embedding"]] for d in data]
        except (ValueError, KeyError, TypeError) as e:
            raise GatewayError("向量服务返回的结果无法解析", attempts) from e
    if len(vectors) != len(texts) or any(len(v) != want for v in vectors):
        raise GatewayError(f"向量维度或条数不对（期望 {want} 维），需检查 EMBED_MODEL 或做迁移", attempts)
    return Embedding(vectors=vectors, model=model, attempts=attempts)


def embed_availability() -> str:
    s = get_settings()
    if not s.embed_base_url:
        return "not enabled"
    try:
        with httpx.Client(timeout=httpx.Timeout(3.0, connect=2.0), transport=_transport) as client:
            resp = client.get(s.embed_base_url.rstrip("/") + "/models", headers=_embed_headers())
        if resp.status_code != 200:
            return f"down: HTTP {resp.status_code}"
        ids = {m.get("id") for m in (resp.json().get("data") or [])}
        return "ok" if s.embed_model in ids else f"down: 向量服务上没有 {s.embed_model}"
    except (httpx.HTTPError, ValueError) as e:
        return f"down: {type(e).__name__}"


def prometheus_alerts_json(url: str) -> dict:
    """六期 G12（BS29）：读内部网络 Prometheus 的 /api/v1/alerts。红线 2 要求 HTTP 客户端只在网关，故放这里；
    只读内部地址、不带凭据、不经代理，返回原始 JSON 由 admin.py 只取告警名、级别、说明等。"""
    r = httpx.get(f"{url.rstrip('/')}/api/v1/alerts", timeout=3, trust_env=False)
    r.raise_for_status()
    return r.json()


# ---- 重排 ----

class RerankDisabled(GatewayError):
    pass


@dataclass
class Rerank:
    scores: list[float]          # 与输入候选一一对应（按输入顺序），0～1，越高越相关
    model: str
    attempts: int = 1


def rerank_enabled() -> bool:
    return bool(get_settings().rerank_base_url)


def _rerank_headers() -> dict:
    key = get_settings().rerank_api_key
    return {"Authorization": f"Bearer {key}"} if key else {}


def rerank(query: str, documents: list[str]) -> Rerank:
    """给“查询 + 候选片段”逐对打分（交叉编码重排）。候选按 KB_RERANK_MAX_CHARS 截断。
    机密级检测：查询命中抛 BlockedError（不发出）；某个候选命中则不发出、该候选记 0 分（视为不相关），其余照常。
    服务不可用或返回不完整时抛 GatewayError，由调用方退回原排序。"""
    s = get_settings()
    if not s.rerank_base_url:
        raise RerankDisabled("重排服务未配置（RERANK_BASE_URL）")
    result = check(query)
    if result.blocked:
        raise BlockedError(result)
    docs = [d[:max(1, s.kb_rerank_max_chars)] for d in documents]
    send = [i for i, d in enumerate(docs) if not check(d).blocked]
    scores = [0.0] * len(docs)
    if not send:
        return Rerank(scores=scores, model=s.rerank_model, attempts=0)
    payload = {"model": s.rerank_model, "query": query, "documents": [docs[i] for i in send]}
    try:
        with _client() as client:
            resp, attempts = _send(client, payload, stream=False, url=s.rerank_base_url.rstrip("/") + "/rerank",
                                   headers=_rerank_headers())
            try:
                by_index = {int(r["index"]): float(r["relevance_score"]) for r in resp.json()["results"]}
            except (ValueError, KeyError, TypeError) as e:
                raise GatewayError("重排服务返回的结果无法解析", attempts) from e
        if sorted(by_index) != list(range(len(send))):
            raise GatewayError("重排服务返回的条数不对", attempts)
    except GatewayError as e:
        _rerank_last[s.rerank_base_url] = str(e)
        _health_cache.pop("rerank-recheck:" + s.rerank_base_url, None)   # 新的失败：下一次健康检查重新复查
        raise
    _rerank_last[s.rerank_base_url] = None
    for j, i in enumerate(send):
        scores[i] = by_index[j]
    return Rerank(scores=scores, model=s.rerank_model, attempts=attempts)


def rerank_availability() -> str:
    """ok / not enabled / down: 原因。最近一次真实重排调用失败（如欠费 HTTP 402）直接报 down；之后健康检查（看门狗、
    侧栏定时拉取）发一次最小重排请求复查，通过即清掉粘滞状态（#2565），下一次真实调用成功也清。复查结果同样缓存。
    外部平台的模型列表可能不列重排模型、欠费时也照样返回，所以外部模式再发一次最小的重排请求探测，
    结果缓存 LLM_HEALTH_TTL_SECONDS 秒，避免健康检查频繁打到收费接口。"""
    s = get_settings()
    if not s.rerank_base_url:
        return "not enabled"
    base = s.rerank_base_url.rstrip("/")
    failed = _rerank_last.get(s.rerank_base_url)
    if failed:
        rk = "rerank-recheck:" + s.rerank_base_url
        hit = _health_cache.get(rk)
        if hit and time.monotonic() - hit[0] < s.llm_health_ttl_seconds:
            return hit[1]
        try:
            with httpx.Client(timeout=httpx.Timeout(3.0, connect=2.0), transport=_transport) as client:
                probe = client.post(base + "/rerank", headers=_rerank_headers(),
                                    json={"model": s.rerank_model, "query": "健康检查", "documents": ["健康检查"]})
            passed = probe.status_code == 200
        except httpx.HTTPError:
            passed = False
        if not passed:
            status = f"down: 最近一次重排失败（{failed}）"
            _health_cache[rk] = (time.monotonic(), status)
            return status
        _rerank_last[s.rerank_base_url] = None
        _health_cache.pop(rk, None)
    key = "rerank:" + s.rerank_base_url
    cached = _health_cache.get(key)
    if cached and time.monotonic() - cached[0] < s.llm_health_ttl_seconds:
        return cached[1]
    try:
        with httpx.Client(timeout=httpx.Timeout(3.0, connect=2.0), transport=_transport) as client:
            resp = client.get(base + "/models", headers=_rerank_headers())
            if resp.status_code != 200:
                status = f"down: HTTP {resp.status_code}"
            elif s.rerank_model in {m.get("id") for m in (resp.json().get("data") or [])}:
                status = "ok"
            elif not s.rerank_external:
                status = f"down: 重排服务上没有 {s.rerank_model}"
            else:
                probe = client.post(base + "/rerank", headers=_rerank_headers(),
                                    json={"model": s.rerank_model, "query": "健康检查", "documents": ["健康检查"]})
                status = "ok" if probe.status_code == 200 else f"down: 重排请求被拒绝 HTTP {probe.status_code}"
    except (httpx.HTTPError, ValueError) as e:
        status = f"down: {type(e).__name__}"
    _health_cache[key] = (time.monotonic(), status)
    return status


def availability() -> str:
    """ok / demo / down: 原因。结果缓存 LLM_HEALTH_TTL_SECONDS 秒，避免健康检查频繁打到模型平台。"""
    s = get_settings()
    if not s.llm_base_url:
        return "demo (LLM_BASE_URL 未配置)"
    cached = _health_cache.get(s.llm_base_url)
    if cached and time.monotonic() - cached[0] < s.llm_health_ttl_seconds:
        return cached[1]
    try:
        with httpx.Client(timeout=httpx.Timeout(3.0, connect=2.0), transport=_transport) as client:
            resp = client.get(_url("/models"), headers=_headers())
        if resp.status_code != 200:
            status = f"down: HTTP {resp.status_code}"
        else:
            ids = {m.get("id") for m in (resp.json().get("data") or [])}
            cat = model_catalog.load()
            if cat is None:
                missing = {model_for(lv) for lv in ("reasoning", "standard", "light")} - ids
            else:   # 目录：每个生成档位至少有一个已评测的模型在平台上
                missing = {c[0].id for c in (model_catalog.candidates(cat, "generate", lv)
                                             for lv in model_catalog.LEVELS)
                           if c and not any(m.id in ids for m in c)}
            status = "ok" if not missing else f"down: 模型平台上没有 {', '.join(sorted(missing))}"
    except model_catalog.CatalogError:
        status = "down: 模型目录配置有误"
    except (httpx.HTTPError, ValueError) as e:
        status = f"down: {type(e).__name__}"
    _health_cache[s.llm_base_url] = (time.monotonic(), status)
    return status
