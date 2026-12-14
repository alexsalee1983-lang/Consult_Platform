from functools import cache
from pathlib import Path

import redis
from fastapi import APIRouter
from sqlalchemy import Engine, text

from ..core.config import get_settings
from ..core.db import KB_SPLIT, engine, kb_engine
from ..services import storage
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


@router.get("/api/health")
def health() -> dict:
    checks = {
        "database": _db(engine),
        "redis": _redis(),
        "object_storage": storage.health(),   # 两个区的桶都在且开启了服务端加密才是 ok
        "worker": _worker(),                    # 后台任务（解析、向量化、删除），看 worker 心跳
        "llm": availability(),
        "embedding": embed_availability(),       # 向量服务（知识检索的向量部分）；未启用时只用全文检索
        "rerank": rerank_availability(),         # 重排服务；未启用或不可用时检索只用 RRF 排序
    }
    if KB_SPLIT:   # 知识区单独的库（M5 ③）
        checks["kb_database"] = _db(kb_engine)
    db_ok = checks["database"] == "ok" and checks.get("kb_database", "ok") == "ok"
    # llm_external：界面据此提示“当前为外部测试模型，勿输入真实客户信息”
    return {"status": "ok" if db_ok else "degraded", "checks": checks,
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
