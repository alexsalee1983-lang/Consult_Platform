"""账号与角色管理：只有系统管理员能调用；系统管理员的每个操作（含被拒绝的）都写审计。

三权分立：
- 安全审计员由单独任命，只能在服务器命令行授予或撤销，本接口一律拒绝；
- 审计员账号不能在这里修改（角色、停用、解锁都不行）；
- 系统管理员不能修改自己的角色，也不能停用自己。

建账号、重置口令、重置动态码：初始口令由平台生成，动态码密钥随机生成，只在本次响应里返回一次
（响应不缓存，审计不记），由管理员线下转交本人。初始口令登录后必须先修改（must_change_password）。
命令行 create-user 仍可用（口令由本人当场输入，不要求修改）。
"""
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit, metrics, sessions
from ..services import config_registry, eval_gate, gateway, jobs, ops, owner_gate, runtime_config, usage
from ..core.auth import current_user, password_expired
from ..core.config import get_settings
from ..core.db import aware, get_db, utcnow
from ..core.permissions import (
    EXCLUSIVE_ROLES,
    ROLE_NAMES,
    SECURITY_AUDITOR,
    RoleRuleError,
    check_role_set,
    require_sys_admin,
    roles_of,
    set_roles,
)
from ..core.security import generate_initial_password, hash_password, new_totp_secret, totp_uri
from ..models import User

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_sys_admin)])


class UserOut(BaseModel):
    username: str
    display_name: str
    is_active: bool
    locked: bool
    roles: list[str]
    must_change_password: bool
    last_login_at: datetime | None
    created_at: datetime | None
    password_expired: bool = False
    inactive: bool = False   # 超过 INACTIVE_ACCOUNT_DAYS 天没登录（从没登录过按建号时间算），供管理员决定是否停用
    pending_roles: list[str] | None = None   # #1238：待业务负责人审批的角色卡批准后的角色；None = 没有待审批的卡
    pending_approval: int | None = None      # 该审批卡编号


class RolesIn(BaseModel):
    roles: list[str]


USERNAME_PATTERN = r"^[A-Za-z][A-Za-z0-9_.-]{1,63}$"


class CreateUserIn(BaseModel):
    username: str = Field(pattern=USERNAME_PATTERN)
    display_name: str = Field(default="", max_length=64)
    roles: list[str] = []


class Credentials(BaseModel):
    """只返回一次的初始凭据；没有的项为空。"""
    user: UserOut
    initial_password: str = ""
    totp_secret: str = ""
    totp_uri: str = ""


def _out(db: Session, u: User, pending: dict[str, dict[str, Any]] | None = None) -> UserOut:
    lu = aware(u.locked_until)
    locked = bool(lu and lu > utcnow())
    seen = ops.last_seen(u)
    days = get_settings().inactive_account_days
    inactive = bool(u.is_active and days > 0 and seen and utcnow() - seen > timedelta(days=days))
    p = (owner_gate.pending_roles(db) if pending is None else pending).get(u.username)
    return UserOut(username=u.username, display_name=u.display_name or u.username, is_active=u.is_active,
                   locked=locked, roles=sorted(roles_of(db, u.id)), must_change_password=u.must_change_password,
                   last_login_at=u.last_login_at, created_at=u.created_at,
                   password_expired=password_expired(u), inactive=inactive,
                   pending_roles=p["roles"] if p else None, pending_approval=p["id"] if p else None)


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def _deny(db: Session, admin: User, action: str, target: str, reason: str, status: int, message: str):
    audit.record(db, actor=admin.username, action=action, result="blocked", target=target, reason=reason)
    raise HTTPException(status, message)


def _target(db: Session, admin: User, username: str, action: str) -> User:
    """取被操作的账号，并执行三权分立的通用限制。"""
    target = db.scalar(select(User).where(User.username == username))
    if target is None:
        raise HTTPException(404, "用户不存在")
    if target.id == admin.id:
        _deny(db, admin, action, username, "self", 403, "不能对自己的账号执行此操作")
    if SECURITY_AUDITOR in roles_of(db, target.id):
        _deny(db, admin, action, username, "auditor_account", 403, "安全审计员账号只能在服务器命令行管理")
    return target


@router.get("/roles")
def list_roles() -> dict[str, str]:
    return ROLE_NAMES


@router.get("/agent-grants")
def agent_grants(db: Session = Depends(get_db)) -> list[dict]:
    """Agent × 工具授权矩阵（只读；改授权走迁移和代码审阅），附 md 就绪情况和 md 与授权表的差异提示。"""
    from ..agents import runtime
    from ..models import Agent

    out = []
    for a in db.scalars(select(Agent).order_by(Agent.side, Agent.code)):
        i = runtime.agent_info(db, a)
        out.append({"agent": a.code, "name": a.name, "side": a.side, "phase": a.phase, "enabled": a.enabled,
                    "tools": i.tools, "ready": i.ready, "reason": i.reason, "prompt_version": i.prompt_version,
                    "md_notes": i.notes})
    return out


@router.get("/usage")
def usage_report(days: int = Query(30, ge=1, le=366), db: Session = Depends(get_db)) -> list[dict]:
    """大模型用量，按人、模型汇总。三权分立：系统管理员看不到项目维度（项目维度用命令行 usage-report）。"""
    return usage.summary(db, days, ("username", "model"))


def _endpoint(url: str) -> str:
    """只显示协议、主机、端口和路径：去掉地址里可能带的账号口令和查询参数。"""
    if not url:
        return ""
    u = urlsplit(url)
    host = u.hostname or ""
    return f"{u.scheme}://{host}{f':{u.port}' if u.port else ''}{u.path}"


@router.get("/config-registry")
def config_registry_view() -> dict:
    """统一配置登记（四期 G3①）：锁定层、方法层、运行层的只读视图和各层哈希；不返回密钥。"""
    return config_registry.build()


class RuntimeChangeIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    values: dict[str, Any] = Field(min_length=1, max_length=40)


class RuntimeRollbackIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    to_version: int = Field(ge=0)


def _runtime_call(fn, *args) -> dict:
    try:
        v = fn(*args)
    except runtime_config.ConfigError as e:
        raise HTTPException(e.status, e.message) from None
    return {"id": v.id, "status": v.status, "needs_confirm": v.needs_confirm,
            "config_registry_sha": config_registry.effective_sha()}


@router.get("/config-registry/eval-gate")
def eval_gate_view(db: Session = Depends(get_db)) -> dict:
    """五期 F7 回归评测门：是否开启、上一基线和最近 10 次结论（只有指标、题号与理由，不含答案原文）。"""
    return eval_gate.status(db)


@router.get("/config-registry/runtime/versions")
def runtime_versions(db: Session = Depends(get_db)) -> dict:
    """运行层改动历史（四期 G3②），新的在前；含待负责人审批的改动。"""
    runtime_config.sync(db)
    return {"versions": runtime_config.history(db)}


@router.post("/config-registry/runtime", status_code=201)
def runtime_change(body: RuntimeChangeIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """改运行层配置（G3②）：必须填理由；含切模型、开自动发布等敏感项时进待审批，生成负责人审批卡（六期 C2，/api/settings/approvals）。"""
    return _runtime_call(runtime_config.propose, db, user.username, body.reason, body.values)


@router.post("/config-registry/runtime/rollback", status_code=201)
def runtime_rollback(body: RuntimeRollbackIn, user: User = Depends(current_user),
                     db: Session = Depends(get_db)) -> dict:
    """回滚到某个已生效版本之后的状态（0 = 全部恢复 .env）；规则同改动。"""
    return _runtime_call(runtime_config.rollback, db, user.username, body.reason, body.to_version)


@router.get("/models")
def model_status() -> dict:
    """模型配置状态（二期一期待办）：大模型、向量、重排三个服务的地址、模型名、是否外部、密钥是否已配和连通状态。
    只读，不返回密钥；改配置仍在部署机 .env 里改、重启生效。连通状态与 /api/health 同源（带缓存）。"""
    s = get_settings()
    waiting, oldest = gateway.queue_state()
    return {
        "app_env": s.app_env,
        "llm": {"endpoint": _endpoint(s.llm_base_url), "key_configured": bool(s.llm_api_key),
                "models": {"reasoning": s.llm_model_reasoning, "standard": s.llm_model_standard,
                           "light": s.llm_model_light},
                "external": gateway.uses_external_model(), "pseudonymize": s.llm_pseudonymize,
                "timeout_seconds": s.llm_timeout_seconds, "max_retries": s.llm_max_retries,
                "status": gateway.availability()},
        "embedding": {"endpoint": _endpoint(s.embed_base_url), "key_configured": bool(s.embed_api_key),
                      "model": s.embed_model, "dim": gateway.EMBED_DIM, "status": gateway.embed_availability()},
        "rerank": {"endpoint": _endpoint(s.rerank_base_url), "key_configured": bool(s.rerank_api_key),
                   "model": s.rerank_model, "external": s.rerank_external,
                   "candidates": s.kb_rerank_candidates, "max_chars": s.kb_rerank_max_chars,
                   "basis_min": s.kb_basis_min_rerank, "search_min": s.kb_search_min_rerank,
                   "status": gateway.rerank_availability()},
        # #968（54-v4 P20）：平台管理 · 运行状况看网关排队；超阈值时另出“我的任务”例外卡
        "queue": {"waiting": waiting, "oldest_seconds": oldest,
                  "alert": s.llm_queue_alert, "alert_seconds": s.llm_queue_alert_seconds},
    }


class JobOut(BaseModel):
    """不含任务参数和项目代号：系统管理员看不到业务数据，只看运行状态。"""
    id: int
    kind: str
    status: str
    attempts: int
    max_attempts: int
    last_error: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


# 六期 G12（BS29）：运行状况页显示 Prometheus 正在触发的告警。只读内部网络的 Prometheus（不接外部服务），
# 只取告警名、级别、说明、路由模板标签和开始时间（指标标签本来就不含客户内容，docs/监控.md）；连不上不报错，页面显示原因。
ALERT_LABELS = ("route", "service", "kind", "source")


def prometheus_alerts(url: str) -> list[dict]:
    from ..services.gateway import prometheus_alerts_json

    out = []
    for a in prometheus_alerts_json(url).get("data", {}).get("alerts", []):
        if a.get("state") != "firing":
            continue
        lb, an = a.get("labels", {}), a.get("annotations", {})
        out.append({"name": lb.get("alertname", ""), "severity": lb.get("severity", ""),
                    "summary": an.get("summary", ""), "active_at": a.get("activeAt", ""),
                    "labels": {k: lb[k] for k in ALERT_LABELS if k in lb}})
    out.sort(key=lambda x: (x["severity"] != "critical", x["name"]))
    return out


@router.get("/alerts")
def firing_alerts() -> dict:
    url = get_settings().prometheus_url
    if not url:
        return {"configured": False, "available": False, "alerts": []}
    try:
        return {"configured": True, "available": True, "alerts": prometheus_alerts(url)}
    except Exception as e:  # noqa: BLE001
        return {"configured": True, "available": False, "error": type(e).__name__, "alerts": []}


@router.get("/jobs")
def list_jobs(db: Session = Depends(get_db)) -> dict:
    from ..models import Job

    recent = db.scalars(select(Job).order_by(Job.id.desc()).limit(50))
    return {"summary": jobs.summary(db),
            "recent": [JobOut.model_validate(j, from_attributes=True).model_dump(mode="json") for j in recent]}


# 六期 A192（#1435，54-v4 平台管理 › 运行状况）：计数与近 7 天小趋势（北京时间按天）。
# 每项一条条件聚合查询，不取明细、不含业务原文；机密级拦截 = 审计里被 guard 拦下的（带命中类别或 reason=guard）。
BJ = timedelta(hours=8)


def _daily(db: Session, col, starts: list[datetime], *where) -> list[int]:
    from sqlalchemy import case, func

    ends = starts[1:] + [starts[-1] + timedelta(days=1)]
    cols = [func.coalesce(func.sum(case(((col >= a) & (col < b), 1), else_=0)), 0) for a, b in zip(starts, ends)]
    row = db.execute(select(*cols).where(col >= starts[0], *where)).one()
    return [int(x) for x in row]


def guard_hit():
    """审计里被 guard 判定的记录（带命中类别或 reason=guard）；配 result == "blocked" 即机密级拦截。"""
    from sqlalchemy import or_

    from ..models import AuditLog

    return or_(AuditLog.action == "guard.check", AuditLog.detail.like('%"kinds"%'),
               AuditLog.detail.like('%"reason": "guard"%'))


def bj_week() -> list[datetime]:
    """北京时间近 7 天（含今天）每天 0 点，UTC 存储口径。"""
    today = (utcnow() + BJ).replace(hour=0, minute=0, second=0, microsecond=0) - BJ
    return [today - timedelta(days=6 - i) for i in range(7)]


@router.get("/status-trend")
def status_trend(db: Session = Depends(get_db)) -> dict:
    from ..models import AuditLog, Job
    from ..models.usage import LlmUsage

    starts = bj_week()
    s = get_settings()
    waiting, _ = gateway.queue_state()
    guard = guard_hit()
    return {
        "days": [(d + BJ).strftime("%m-%d") for d in starts],
        "queue": {"waiting": waiting, "alert": s.llm_queue_alert},
        "llm_calls": _daily(db, LlmUsage.at, starts),
        "guard_blocks": _daily(db, AuditLog.at, starts, AuditLog.result == "blocked", guard),
        "job_failed": _daily(db, Job.finished_at, starts, Job.status == "failed"),
        "job_finished": _daily(db, Job.finished_at, starts),   # #2431：每天跑完的后台任务（完成 + 失败）
        "requests_today": metrics.api_requests_today(),      # #2431：今日接口请求数（本进程，只有计数）
        "api_p95": metrics.api_p95(),               # #2043：近 24 小时逐时接口 p95（本进程，只有毫秒数）
        "api_p95_tasks": metrics.api_p95_tasks(),   # #2449：第二系列“我的任务 p95”（/api/my-tasks 路由模板）
        "p95_alert_ms": s.api_p95_alert_ms,
    }


@router.post("/jobs/selfcheck", status_code=202)
def enqueue_selfcheck(db: Session = Depends(get_db), admin: User = Depends(current_user)) -> dict:
    """排一个 worker 自检任务（连数据库、在项目区写读删一个测试对象），用于部署后确认后台任务链路。"""
    job_id = jobs.enqueue(db, "system.selfcheck", created_by=admin.username, max_attempts=1)
    audit.record(db, actor=admin.username, action="job.enqueue", result="allowed", job_id=job_id,
                 kind="system.selfcheck")
    return {"job_id": job_id}


@router.post("/jobs/{job_id}/retry", response_model=JobOut)
def retry_job(job_id: int, db: Session = Depends(get_db), admin: User = Depends(current_user)):
    job = jobs.retry(db, job_id)
    if job is None:
        raise HTTPException(404, "任务不存在或不是失败状态")
    audit.record(db, actor=admin.username, action="job.retry", result="allowed", job_id=job_id, kind=job.kind)
    return JobOut.model_validate(job, from_attributes=True)


@router.get("/storage")
def storage_status(db: Session = Depends(get_db)) -> dict:
    """#1152 D39 平台管理 › 模板文件：系统管理员只管模板文件的存储与备份，界面上不经手模板（上传、审批在规则与阈值）。
    只给版本号、状态、大小、摘要和对象是否在存储里；不给修订说明。备份只给最近成功时间与是否超时。"""
    from ..project import doc_templates
    from ..services import storage

    t = doc_templates.list_company()
    files = [{"id": v["id"], "label": v["label"], "kind": v.get("kind", "word"), "status_name": v["status_name"],
              "size": v["size"], "sha": v["sha"], "uploaded_at": v["uploaded_at"],
              "stored": storage.stat(doc_templates.COMPANY_AREA, f"{doc_templates.COMPANY_PREFIX}{v['id']}.docx") is not None}
             for v in t["versions"]]
    b = ops.backup_state(db)
    last = b["last_success"]
    return {"templates": {"storage": t["storage"], "files": files},
            "backup": {**b, "last_success": last.isoformat() if last else None}}


@router.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db)):
    pending = owner_gate.pending_roles(db)
    return [_out(db, u, pending) for u in db.scalars(select(User).order_by(User.username))]


@router.post("/users", response_model=Credentials, status_code=201)
def create_user(body: CreateUserIn, response: Response, db: Session = Depends(get_db),
                admin: User = Depends(current_user)):
    if SECURITY_AUDITOR in body.roles:
        _deny(db, admin, "user.create", body.username, "grant_auditor", 403,
              "安全审计员由单独任命，只能在服务器命令行授予")
    try:
        check_role_set(body.roles)
    except RoleRuleError as e:
        _deny(db, admin, "user.create", body.username, "role_rule", 422, str(e))
    if db.scalar(select(User).where(User.username == body.username)):
        raise HTTPException(409, "用户名已存在")
    password, secret = generate_initial_password(), new_totp_secret()
    user = User(username=body.username, display_name=body.display_name.strip() or body.username,
                password_hash=hash_password(password), totp_secret=secret, must_change_password=True)
    db.add(user)
    db.commit()
    audit.record(db, actor=admin.username, action="user.create", result="allowed", target=body.username,
                 roles=sorted(body.roles))
    if body.roles:                     # #1238：建号带的角色同样是授予，出业务负责人审批卡，批准后才生效
        owner_gate.propose_roles(db, admin.username, user.username, set(), set(body.roles))
    _no_store(response)
    return Credentials(user=_out(db, user), initial_password=password, totp_secret=secret,
                       totp_uri=totp_uri(secret, user.username))


@router.post("/users/{username}/reset-password", response_model=Credentials)
def reset_password(username: str, response: Response, db: Session = Depends(get_db),
                   admin: User = Depends(current_user)):
    """生成新的初始口令（同时解除锁定），结束该用户全部会话；下次登录须先改口令。"""
    target = _target(db, admin, username, "user.reset_password")
    password = generate_initial_password()
    target.set_password_hash(hash_password(password))
    target.must_change_password = True
    target.failed_logins = 0
    target.locked_until = None
    db.commit()
    sessions.destroy_all_for_user(target.id)
    audit.record(db, actor=admin.username, action="user.reset_password", result="allowed", target=username)
    _no_store(response)
    return Credentials(user=_out(db, target), initial_password=password)


@router.post("/users/{username}/reset-totp", response_model=Credentials)
def reset_totp(username: str, response: Response, db: Session = Depends(get_db),
               admin: User = Depends(current_user)):
    """用户换手机或丢失动态码时：生成新的动态码密钥，旧的立即失效，结束该用户全部会话。"""
    target = _target(db, admin, username, "user.reset_totp")
    secret = new_totp_secret()
    target.totp_secret = secret
    target.totp_last_step = 0
    db.commit()
    sessions.destroy_all_for_user(target.id)
    audit.record(db, actor=admin.username, action="user.reset_totp", result="allowed", target=username)
    _no_store(response)
    return Credentials(user=_out(db, target), totp_secret=secret, totp_uri=totp_uri(secret, target.username))


@router.put("/users/{username}/roles", response_model=UserOut)
def put_roles(username: str, body: RolesIn, db: Session = Depends(get_db), admin: User = Depends(current_user)):
    target = _target(db, admin, username, "user.roles")
    if SECURITY_AUDITOR in body.roles:
        _deny(db, admin, "user.roles", username, "grant_auditor", 403,
              "安全审计员由单独任命，只能在服务器命令行授予")
    try:
        check_role_set(body.roles)
    except RoleRuleError as e:
        _deny(db, admin, "user.roles", username, "role_rule", 422, str(e))
    # #1238（总成 7.1）：加角色出业务负责人审批卡，批准后才生效；只减不加的（降权）立即生效
    current, want = roles_of(db, target.id), set(body.roles)
    if want - current and username in owner_gate.pending_roles(db):
        raise HTTPException(409, "该账号已有一张待业务负责人审批的角色卡，请等审批后再改")
    keep = current & want
    if want - current and want & EXCLUSIVE_ROLES:
        keep = current        # 改成系统管理员（互斥角色）整体等审批，批准前原角色不动
    if keep != current:
        _, removed = set_roles(db, target, keep, granted_by=admin.username)
        audit.record(db, actor=admin.username, action="user.roles", result="allowed", target=username,
                     added=[], removed=sorted(removed))
    if want - current:
        owner_gate.propose_roles(db, admin.username, username, keep, want)
    return _out(db, target)


def _set_active(db: Session, admin: User, username: str, active: bool) -> UserOut:
    action = "user.enable" if active else "user.disable"
    target = _target(db, admin, username, action)
    target.is_active = active
    if active:
        target.enabled_at = utcnow()          # 长期未登录自动停用从启用时重新计时（二期 C5 O7）
    db.commit()
    if not active:
        sessions.destroy_all_for_user(target.id)
    audit.record(db, actor=admin.username, action=action, result="allowed", target=username)
    return _out(db, target)


@router.post("/users/{username}/disable", response_model=UserOut)
def disable(username: str, db: Session = Depends(get_db), admin: User = Depends(current_user)):
    return _set_active(db, admin, username, False)


@router.post("/users/{username}/enable", response_model=UserOut)
def enable(username: str, db: Session = Depends(get_db), admin: User = Depends(current_user)):
    return _set_active(db, admin, username, True)


@router.post("/users/{username}/unlock", response_model=UserOut)
def unlock(username: str, db: Session = Depends(get_db), admin: User = Depends(current_user)):
    target = _target(db, admin, username, "user.unlock")
    target.failed_logins = 0
    target.locked_until = None
    db.commit()
    audit.record(db, actor=admin.username, action="user.unlock", result="allowed", target=username)
    return _out(db, target)
