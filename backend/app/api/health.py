import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import cache
from pathlib import Path

import redis
from fastapi import APIRouter
from sqlalchemy import Engine, text

from ..core.config import get_settings
from ..core.db import KB_SPLIT, engine, kb_engine, utcnow
from ..services import model_catalog, storage
from ..services.gateway import availability, embed_availability, rerank_availability, uses_external_model

router = APIRouter(tags=["health"])


def _db(eng: Engine) -> str:
    try:
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
        return "ok"
    except Exception as e:  # noqa: BLE001
        return f"down: {type(e).__name__}"


def _redis() -> str:
    try:
        r = redis.Redis.from_url(get_settings().redis_url, socket_connect_timeout=1, socket_timeout=1)
        r.ping()
        return "ok"
    except Exception as e:  # noqa: BLE001
        return f"down: {type(e).__name__}"


def _worker() -> str:
    try:
        from ..worker import online_workers

        n = online_workers()
    except Exception as e:  # noqa: BLE001
        return f"down: {type(e).__name__}"
    return "ok" if n else "down: 没有在线的 worker"


HEALTH_TTL = 10.0   # 秒；探测结果进程内缓存（#1422 走查 R8），各探测并行
_lock = threading.Lock()
_memo: tuple[float, dict[str, str]] | None = None
# #2620（总成 2.13 第 3 条悬停“各组件最近失败时间”）：组件 → 最近一次探测为 down 的时间（UTC ISO，本进程内记，重启清空）
_last_failed: dict[str, str] = {}


def _probes() -> dict[str, Callable[[], str]]:
    probes: dict[str, Callable[[], str]] = {
        "database": lambda: _db(engine),
        "redis": _redis,
        "object_storage": storage.health,   # 两个区的桶都在且开启了服务端加密才是 ok
        "worker": _worker,                  # 后台任务（解析、向量化、删除），看 worker 心跳
        "llm": availability,
        "embedding": embed_availability,    # 向量服务（知识检索的向量部分）；未启用时只用全文检索
        "rerank": rerank_availability,      # 重排服务；未启用或不可用时检索只用 RRF 排序
        "review_family": model_catalog.review_family_status,   # issue 2055：缺第二家族告警（不影响 status）
    }
    if KB_SPLIT:   # 知识区单独的库（M5 ③）
        probes["kb_database"] = lambda: _db(kb_engine)
    return probes


def _checks() -> dict[str, str]:
    global _memo
    now = time.monotonic()
    memo = _memo
    if HEALTH_TTL > 0 and memo is not None and now - memo[0] < HEALTH_TTL:
        return dict(memo[1])
    probes = _probes()
    with ThreadPoolExecutor(max_workers=len(probes)) as pool:
        futures = {k: pool.submit(f) for k, f in probes.items()}
        checks = {k: fut.result() for k, fut in futures.items()}
    stamp = utcnow().isoformat(timespec="seconds")
    with _lock:
        _memo = (now, checks)
        _last_failed.update({k: stamp for k, v in checks.items() if v.startswith("down")})
    return dict(checks)


# #2565（总成 v3.7 附录 H.2）：异常原因类别，界面据此写“密钥被拒 / 欠费 / 超时 / 连不上 / 未启用”，不带地址与密钥
REASON_LABELS = {"auth_rejected": "密钥被拒", "billing": "欠费", "timeout": "超时", "unreachable": "连不上",
                 "not_enabled": "未启用", "other": "其他"}
_REASON_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("not_enabled", ("not enabled", "demo")),
    ("auth_rejected", ("HTTP 401", "HTTP 403", "密钥")),
    ("billing", ("HTTP 402", "欠费", "余额")),
    ("timeout", ("Timeout", "超时", "截止时间", "时限")),
    ("unreachable", ("ConnectError", "连接失败", "RemoteProtocolError", "OperationalError", "ConnectionError",
                     "没有在线", "HTTP 502", "HTTP 503", "HTTP 504")),
)


def reason_of(status: str) -> str | None:
    """探测结果 → 原因类别；ok 返回 None。按字符串里的 HTTP 码、异常类名判断，原文不外露到类别里。"""
    if status == "ok":
        return None
    for code, marks in _REASON_RULES:
        if any(m in status for m in marks):
            return code
    return "other"


@router.get("/api/health")
def health() -> dict:
    checks = _checks()
    reasons = {k: r for k, v in checks.items() if (r := reason_of(v))}
    db_ok = checks["database"] == "ok" and checks.get("kb_database", "ok") == "ok"
    # llm_external：界面据此提示“当前为外部测试模型，勿输入真实客户信息”
    return {"status": "ok" if db_ok else "degraded", "checks": checks, "reasons": reasons, "reason_labels": REASON_LABELS,
            "last_failed": {k: t for k, t in dict(_last_failed).items() if k in checks},
            "llm_external": uses_external_model(),
            # 试用机免动态码（决策记录 2026-12-03）：登录页据此隐藏动态码输入框
            "login_totp_disabled": get_settings().login_totp_disabled and not get_settings().is_prod}


# 六期 G12（BS28）：版本自证。镜像构建时写入 /srv/VERSION（第一行提交号、第二行构建时间，见 backend/Dockerfile 的 GIT_SHA），
# 本机开发和测试没有这个文件，返回 dev。要登录（不在 PUBLIC_PATHS），账号菜单显示并与前端构建号比对。
VERSION_FILE = Path(__file__).resolve().parents[2] / "VERSION"


@cache
def build_version() -> dict:
    try:
        lines = VERSION_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {"sha": "dev", "built_at": ""}
    return {"sha": lines[0].strip() or "unknown", "built_at": (lines[1].strip() if len(lines) > 1 else "")}


@router.get("/api/version")
def version() -> dict:
    return build_version()
