"""运行指标（M5 ⑤，docs/监控.md）：Prometheus 格式，供内网自建的 Prometheus 抓取。

只记计数、耗时和状态，不记任何业务内容：标签只有接口路由模板（如 /api/projects/{code}，不是实际路径）、
请求方法、状态码、任务种类、上游服务种类和结果。不带项目代号、用户名、文件名。

指标单独开一个端口（METRICS_PORT，容器里 9100），只在 docker 内部网络上，不映射到宿主机；
业务端口上没有 /metrics，登录检查和权限矩阵不受影响。METRICS_PORT=0（默认，单元测试）不开端口。

多进程（G11 #1423）：后端 uvicorn 开多个 worker 时（compose 设 WEB_CONCURRENCY），同时设 PROMETHEUS_MULTIPROC_DIR，
各进程把计数写到该目录（容器里在 /tmp 内存盘，容器重建即清空），指标端口由先抢到端口的那个进程开，
输出时按目录汇总所有进程；进程级指标（CPU、内存）多进程下不输出。worker 容器是单进程，不设该变量。
"""
from __future__ import annotations

import logging
import math
import os
import time
from collections import deque
from collections.abc import Iterator

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, PlatformCollector, ProcessCollector
from prometheus_client.multiprocess import MultiProcessCollector
from prometheus_client import start_http_server as _start
from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector

log = logging.getLogger(__name__)

_MULTIPROC_DIR = os.environ.get("PROMETHEUS_MULTIPROC_DIR", "")
if _MULTIPROC_DIR:
    os.makedirs(_MULTIPROC_DIR, exist_ok=True)  # 指标对象创建时就要写文件，目录须先在

REGISTRY = CollectorRegistry()
ProcessCollector(registry=REGISTRY)
PlatformCollector(registry=REGISTRY)

_LATENCY_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60, 120)

HTTP_REQUESTS = Counter("cp_http_requests_total", "接口请求数", ["method", "route", "status"], registry=REGISTRY)
HTTP_LATENCY = Histogram("cp_http_request_duration_seconds", "接口耗时（流式接口含整个输出过程）",
                         ["method", "route"], buckets=_LATENCY_BUCKETS, registry=REGISTRY)
UPSTREAM_REQUESTS = Counter("cp_upstream_requests_total", "经网关的模型、向量、重排调用（含重试后的最终结果）",
                            ["service", "outcome"], registry=REGISTRY)
UPSTREAM_LATENCY = Histogram("cp_upstream_request_duration_seconds", "经网关的上游调用耗时（到响应头，含重试）",
                             ["service"], buckets=_LATENCY_BUCKETS, registry=REGISTRY)
JOBS = Counter("cp_jobs_total", "后台任务执行次数", ["kind", "status"], registry=REGISTRY)
JOB_LATENCY = Histogram("cp_job_duration_seconds", "后台任务执行耗时", ["kind"],
                        buckets=(0.1, 0.5, 1, 5, 15, 30, 60, 120, 300, 600, 1800), registry=REGISTRY)
JOB_ORPHANS = Gauge("cp_jobs_orphan_threads", "worker 里超时后仍未结束的处理器线程数（#2343 僵死线程，达到 JOB_ORPHAN_MAX 自退出）",
                    registry=REGISTRY)
AUDIT_WRITE_FAILURES = Counter("cp_audit_write_failures_total", "写审计失败次数（业务改动已生效、审计没写上）",
                               registry=REGISTRY)
WEB_SEARCH_ALERTS = Counter("cp_web_search_alerts_total", "联网搜索告警（#2497：leak 关搜索仍搜索 / search_term 搜索词命中），不含原文",
                            ["kind"], registry=REGISTRY)
GUARD_BLOCKS = Counter("cp_guard_blocks_total", "机密级检测命中次数（按规则编号，不含命中内容）", ["kind"],
                       registry=REGISTRY)
AUDIT_CHAIN_OK = Gauge("cp_audit_chain_ok", "worker 最近一次校验审计哈希链的结果（1 完整，0 有问题）",
                       registry=REGISTRY)
AUDIT_CHAIN_VERIFIED = Gauge("cp_audit_chain_verified_timestamp_seconds", "worker 最近一次校验审计哈希链的时间",
                             registry=REGISTRY)
KB_FLOW_STALLED = Gauge("cp_kb_flow_stalled", "worker 每小时看知识流水线各环节近 6 小时是否零流出（1 停滞，#2272）",
                        ["stage"], registry=REGISTRY)
SELFCHECK_OK = Gauge("cp_selfcheck_ok", "worker 最近一次每日自检的结果（1 通过，0 失败）", registry=REGISTRY)
SELFCHECK_DONE = Gauge("cp_selfcheck_timestamp_seconds", "worker 最近一次完成每日自检的时间（通过或失败）",
                       registry=REGISTRY)
CLIENT_ERRORS = Counter("cp_client_errors_total", "前端出错次数（六期 A184：渲染错误、未捕获异常、未处理的 Promise 拒绝；不含原文）",
                        ["kind"], registry=REGISTRY)
LOGINS = Counter("cp_auth_logins_total", "登录结果（allowed 成功 / blocked 失败 / locked 失败并锁定）",
                 ["result"], registry=REGISTRY)


def upstream_service(url: str) -> str:
    """按地址末段判断上游服务种类，不把地址写进标签。"""
    tail = url.rstrip("/").rsplit("/", 1)[-1]
    return {"completions": "llm", "embeddings": "embed", "rerank": "rerank"}.get(tail, "other")


class _StateCollector(Collector):
    """抓取时才查的状态量：任务队列积压、删除申请逾期、最近一次备份、在线 worker 数。只在后端进程注册。"""

    def collect(self) -> Iterator[GaugeMetricFamily]:
        from ..services import jobs, ops
        from ..worker import online_workers
        from .db import SessionLocal

        queue = GaugeMetricFamily("cp_jobs_by_status", "各状态的后台任务数", labels=["kind", "status"])
        up = GaugeMetricFamily("cp_state_up", "状态量查询是否成功（1 成功）", labels=["source"])
        dels = GaugeMetricFamily("cp_deletions_open", "未完成的项目删除申请数")
        overdue = GaugeMetricFamily("cp_deletions_overdue", "未完成且已过应完成日期的项目删除申请数")
        backup = GaugeMetricFamily("cp_backup_last_success_timestamp_seconds",
                                   "最近一次备份成功的时间（backup.create 审计；从没备份过为 0）")
        try:
            with SessionLocal() as db:
                for kind, by_status in jobs.summary(db).items():
                    for status, n in by_status.items():
                        queue.add_metric([kind, status], n)
                n_open, n_overdue = ops.deletion_counts(db)
                last = ops.last_backup(db)
                kb_sync = ops.kb_sync_last(db)
                kb_snap = ops.kb_snapshot_last(db)
            dels.add_metric([], n_open)
            overdue.add_metric([], n_overdue)
            backup.add_metric([], last.timestamp() if last else 0)
            sync = GaugeMetricFamily("cp_kb_sync_last_timestamp_seconds",
                                     "资料仓同步各状态最近一次的时间（kb.sync.* 审计；ok 恢复 / realign 分叉自动对齐 / fail 失败；没有为 0）",
                                     labels=["state"])
            for st, t in kb_sync.items():
                sync.add_metric([st], t.timestamp() if t else 0)
            snap = GaugeMetricFamily("cp_kb_snapshot_last_timestamp_seconds",
                                     "知识快照各状态最近一次的时间（kb.snapshot.* 审计，scripts/kb_snapshot.sh；没有为 0）",
                                     labels=["state"])
            for st, t in kb_snap.items():
                snap.add_metric([st], t.timestamp() if t else 0)
            up.add_metric(["database"], 1)
            yield dels
            yield overdue
            yield backup
            yield sync
            yield snap
        except Exception as e:  # noqa: BLE001  数据库不可用时照样输出其他指标
            log.warning("指标查询数据库状态失败：%s", type(e).__name__)
            up.add_metric(["database"], 0)
        yield queue
        workers = GaugeMetricFamily("cp_workers_online", "心跳未过期的 worker 数")
        try:
            workers.add_metric([], online_workers())
            up.add_metric(["redis"], 1)
            yield workers
        except Exception as e:  # noqa: BLE001
            log.warning("指标查询 worker 心跳失败：%s", type(e).__name__)
            up.add_metric(["redis"], 0)
        yield up


_state_registered = False


def register_state_collector() -> None:
    global _state_registered
    if not _state_registered:
        REGISTRY.register(_StateCollector())
        _state_registered = True


def exposition_registry() -> CollectorRegistry:
    """指标端口输出用的登记表：单进程就是 REGISTRY；多进程按目录汇总各进程的计数，再加状态量。"""
    if not _MULTIPROC_DIR:
        return REGISTRY
    reg = CollectorRegistry()
    MultiProcessCollector(reg, path=_MULTIPROC_DIR)
    if _state_registered:
        reg.register(_StateCollector())
    return reg


def start_server(port: int) -> None:
    """开指标端口（0 不开）。端口被占用只记日志，不影响业务。"""
    if port <= 0:
        return
    try:
        _start(port, addr="0.0.0.0", registry=exposition_registry())  # nosec B104  只在 docker 内部网络，compose 不映射此端口
        log.info("指标端口 %s 已开启", port)
    except OSError as e:
        if _MULTIPROC_DIR:  # 多进程：端口已由另一个 worker 进程开，汇总输出含本进程
            log.info("指标端口 %s 由其他进程提供", port)
        else:
            log.warning("指标端口 %s 开启失败：%s", port, type(e).__name__)


class MetricsMiddleware:
    """ASGI 中间件：按路由模板记请求数和耗时。没匹配到路由的统一记 unmatched，避免把任意路径写进标签。"""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        start = time.perf_counter()
        status = 500

        async def _send(message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, _send)
        finally:
            route = getattr(scope.get("route"), "path", None) or "unmatched"
            method = scope.get("method", "")
            HTTP_REQUESTS.labels(method, route, str(status)).inc()
            elapsed = time.perf_counter() - start
            HTTP_LATENCY.labels(method, route).observe(elapsed)
            if route.startswith("/api/"):
                record_api_ms(elapsed * 1000, route=route)


# #2043 平台管理 › 运行状况“接口 p95 · 近 24 小时”：本进程内按整点小时留接口耗时（只有毫秒数，无路径、用户、内容），
# 每小时最多留最近 _HOUR_CAP 个，留 24 小时；多 worker 时各进程各算各的（重启即清空），长期趋势看 Prometheus。
_HOUR_CAP = 5000
_KEEP_HOURS = 24
_hourly: dict[int, deque[float]] = {}
_hour_n: dict[int, int] = {}   # #2431：每小时请求总数（不受 _HOUR_CAP 限制），给“今日请求”
_hourly_tasks: dict[int, deque[float]] = {}   # #2449：“我的任务 p95”第二系列，只算 /api/my-tasks 路由模板
_TASKS_PREFIX = "/api/my-tasks"
_BJ_SECONDS = 8 * 3600


def _bucket(store: dict[int, deque[float]], hour: int) -> deque[float]:
    q = store.get(hour)
    if q is None:
        q = store[hour] = deque(maxlen=_HOUR_CAP)
        for old in [h for h in store if h <= hour - _KEEP_HOURS]:
            del store[old]
            if store is _hourly:
                _hour_n.pop(old, None)
    return q


def record_api_ms(ms: float, now: float | None = None, route: str = "") -> None:
    """route 是路由模板（不含参数值），只用来判断是否进“我的任务”系列，不留存。"""
    hour = int((time.time() if now is None else now) // 3600)
    _bucket(_hourly, hour).append(ms)
    _hour_n[hour] = _hour_n.get(hour, 0) + 1
    if route == _TASKS_PREFIX or route.startswith(_TASKS_PREFIX + "/"):
        _bucket(_hourly_tasks, hour).append(ms)


def _p95(xs: list[float]) -> int:
    s = sorted(xs)
    return round(s[max(0, math.ceil(len(s) * 0.95) - 1)])


def api_p95(now: float | None = None, store: dict[int, deque[float]] | None = None) -> list[dict]:
    """近 24 小时逐时（旧的在前，北京时间整点“HH:00”）：p95 毫秒与请求数；没有请求的小时 ms 为 0。"""
    store = _hourly if store is None else store
    cur = int((time.time() if now is None else now) // 3600)
    out = []
    for h in range(cur - _KEEP_HOURS + 1, cur + 1):
        q = store.get(h)
        xs = list(q) if q else []  # 先复制：中间件在事件循环里 append，这里在线程池读，直接迭代 deque 会报 mutated
        out.append({"hour": time.strftime("%H:00", time.gmtime(h * 3600 + _BJ_SECONDS)),
                    "ms": _p95(xs) if xs else 0, "count": len(xs) if xs else 0})
    return out


def api_p95_tasks(now: float | None = None) -> list[dict]:
    """#2449：同 api_p95，只算 /api/my-tasks 路由模板。"""
    return api_p95(now, _hourly_tasks)


def api_requests_today(now: float | None = None) -> int:
    """#2431：北京时间今天 0 点起本进程的接口请求数（只有计数）。"""
    t = time.time() if now is None else now
    start = int(((t + _BJ_SECONDS) // 86400 * 86400 - _BJ_SECONDS) // 3600)
    return sum(n for h, n in list(_hour_n.items()) if h >= start)


def reset_api_latency() -> None:
    _hourly.clear()
    _hour_n.clear()
    _hourly_tasks.clear()


# 六期 A251（#1608）：前端交互耗时，只按路由模板计数（app/api/client_perf.py）；慢 = 超过 SLOW_MS
SLOW_MS = 100
_MAX_ROUTES = 200
CLIENT_INTERACTIONS = Counter("cp_client_interactions", "前端交互次数（六期 A251，按页面路由模板）", ["route"],
                              registry=REGISTRY)
CLIENT_SLOW = Counter("cp_client_slow_interactions", "前端交互慢于 100ms 的次数（六期 A251）", ["route"],
                      registry=REGISTRY)
# 六期 F.11（#1844）：每页“进入到主动作完成”的用时（次数与毫秒合计，看板出平均），不算进交互次数
CLIENT_MAIN = Counter("cp_client_main_actions", "页面主动作完成次数（六期 F.11）", ["route"], registry=REGISTRY)
CLIENT_MAIN_MS = Counter("cp_client_main_ms", "进入页面到主动作完成的毫秒合计（六期 F.11）", ["route"],
                         registry=REGISTRY)
_routes: set[str] = set()


def _route(route: str) -> str:
    if route not in _routes:
        if len(_routes) >= _MAX_ROUTES:
            return "other"
        _routes.add(route)
    return route


def record_main(route: str, ms: int) -> None:
    route = _route(route)
    CLIENT_MAIN.labels(route=route).inc()
    CLIENT_MAIN_MS.labels(route=route).inc(ms)


def record_interaction(route: str, ms: int) -> None:
    route = _route(route)
    CLIENT_INTERACTIONS.labels(route=route).inc()
    if ms > SLOW_MS:
        CLIENT_SLOW.labels(route=route).inc()


def speed_summary(top: int = 10) -> dict:
    """指标看板“速度”块：自进程启动以来（多进程时汇总各进程）各页交互次数与慢交互次数，慢的多的排前。"""
    if _MULTIPROC_DIR:
        reg = CollectorRegistry()
        MultiProcessCollector(reg, path=_MULTIPROC_DIR)
        families = list(reg.collect())
    else:
        families = [*CLIENT_INTERACTIONS.collect(), *CLIENT_SLOW.collect(), *CLIENT_MAIN.collect(),
                    *CLIENT_MAIN_MS.collect()]
    rows: dict[str, dict] = {}
    for fam in families:
        key = {"cp_client_interactions": "total", "cp_client_slow_interactions": "slow",
               "cp_client_main_actions": "main", "cp_client_main_ms": "main_ms"}.get(fam.name)
        if not key:
            continue
        for s in fam.samples:
            if s.name.endswith("_total"):
                r = rows.setdefault(s.labels["route"], {"route": s.labels["route"], "total": 0, "slow": 0,
                                                        "main": 0, "main_ms": 0})
                r[key] += int(s.value)
    for r in rows.values():
        r["main_avg_ms"] = round(r["main_ms"] / r["main"]) if r["main"] else None
    pages = sorted(rows.values(), key=lambda r: (-r["slow"], -r["total"], r["route"]))
    return {"threshold_ms": SLOW_MS, "total": sum(r["total"] for r in pages), "slow": sum(r["slow"] for r in pages),
            "pages": pages[:top]}
