from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit, metrics, sessions
from ..core.auth import current_user, password_change_required, password_expired
from ..core.config import get_settings
from ..core.db import aware, get_db, utcnow
from ..core.permissions import (
    BUSINESS_ROLES,
    CONSULTANT,
    PROJECT_LEAD,
    PROJECT_MANAGER,
    roles_of,
)
from ..core.security import (
    PasswordPolicyError,
    check_password_policy,
    hash_password,
    match_totp_step,
    verify_password,
)
from ..models import ProjectMember, User

router = APIRouter(prefix="/api/auth", tags=["auth"])

LOGIN_FAILED = "用户名、口令或动态码错误"
LOCKED = "登录失败次数过多，账号已临时锁定，请稍后再试或联系系统管理员"


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)
    totp: str = Field(default="", max_length=6)   # 只有 LOGIN_TOTP_DISABLED（试用机）时可空


# 六期 C3 个人设置（#918）：默认首页只能选本人角色能进的页（与左栏同一口径）；系统管理员、安全审计员按角色固定首页
HOME_PAGES: dict[str, tuple[str, frozenset[str]]] = {
    "my-tasks": ("我的任务", BUSINESS_ROLES),
    "projects": ("我的项目", frozenset({CONSULTANT, PROJECT_LEAD})),
    "kb-health": ("健康总览", BUSINESS_ROLES),   # 六期 A170：全体业务角色只读
    "kb-intake": ("投料箱", BUSINESS_ROLES),
}
HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"
NOTIFY_MODES = {"urgent": "只推“今天必须”和超时升级", "all": "每张卡都推送"}


class HomeOption(BaseModel):
    key: str
    label: str


class PrefsOut(BaseModel):
    notify_mode: str
    notify_digest: bool
    home_page: str
    home_options: list[HomeOption]
    quiet_from: str = "20:00"        # 六期 #1822（总成附录 F.6）：通知勿扰时段（北京时间），起止相同 = 不设时段
    quiet_to: str = "08:00"
    quiet_weekend: bool = True


class PrefsIn(BaseModel):
    notify_mode: str | None = Field(default=None, max_length=16)
    notify_digest: bool | None = None
    home_page: str | None = Field(default=None, max_length=32)
    quiet_from: str | None = Field(default=None, pattern=HHMM)
    quiet_to: str | None = Field(default=None, pattern=HHMM)
    quiet_weekend: bool | None = None


class MeOut(BaseModel):
    username: str
    display_name: str
    roles: list[str]
    prefs: PrefsOut | None = None
    csrf_token: str
    must_change_password: bool = False   # 初始口令未改或口令已过有效期：前端转到改口令页
    password_expired: bool = False
    manages_projects: bool = False       # 六期 A170：是任一项目的项目经理（规则与阈值对项目经理只读）


class PasswordIn(BaseModel):
    old_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


def _set_cookie(response: Response, token: str) -> None:
    s = get_settings()
    response.set_cookie(
        sessions.COOKIE_NAME, token, httponly=True, secure=s.cookie_secure, samesite="strict", path="/",
        max_age=s.session_absolute_hours * 3600,
    )


def _home_options(roles: set[str]) -> list[HomeOption]:
    return [HomeOption(key=k, label=label) for k, (label, allowed) in HOME_PAGES.items() if roles & allowed]


def _prefs(user: User, roles: set[str]) -> PrefsOut:
    return PrefsOut(notify_mode=user.notify_mode or "urgent", notify_digest=user.notify_digest is not False,
                    home_page=user.home_page or "my-tasks", home_options=_home_options(roles),
                    quiet_from=user.quiet_from or "20:00", quiet_to=user.quiet_to or "08:00",
                    quiet_weekend=user.quiet_weekend is not False)


def _me(db: Session, user: User, csrf: str) -> MeOut:
    roles = roles_of(db, user.id)
    return MeOut(username=user.username, display_name=user.display_name or user.username,
                 roles=sorted(roles), csrf_token=csrf, prefs=_prefs(user, roles),
                 must_change_password=password_change_required(user),
                 password_expired=password_expired(user) and not user.must_change_password,
                 manages_projects=_manages_projects(db, user.id))


def _manages_projects(db: Session, user_id: int) -> bool:
    return db.scalar(select(ProjectMember.project_id).where(
        ProjectMember.user_id == user_id, ProjectMember.project_role == PROJECT_MANAGER).limit(1)) is not None


@router.post("/login", response_model=MeOut)
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    s = get_settings()
    skip_totp = s.login_totp_disabled and not s.is_prod
    if not skip_totp and len(body.totp) != 6:
        raise HTTPException(422, "请输入 6 位动态码")
    user = db.scalar(select(User).where(User.username == body.username))

    # 用户不存在时也做一次口令校验，响应时间与用户存在时一致
    password_ok = verify_password(user.password_hash if user else None, body.password)
    if user is None or not user.is_active:
        # 不记输入的用户名原文：用户有时会把口令误填进用户名框
        metrics.LOGINS.labels("blocked").inc()
        audit.record(db, actor="(unknown)", action="auth.login", result="blocked", reason="unknown_or_inactive",
                     username_sha=audit.digest(body.username))
        raise HTTPException(401, LOGIN_FAILED)

    now = utcnow()
    locked_until = aware(user.locked_until)
    if locked_until and locked_until > now:
        metrics.LOGINS.labels("blocked").inc()
        audit.record(db, actor=user.username, action="auth.login", result="blocked", reason="locked")
        raise HTTPException(401, LOCKED)

    if skip_totp:
        step, replay = (user.totp_last_step if password_ok else None), False
    else:
        step = match_totp_step(user.totp_secret, body.totp) if password_ok else None
        replay = step is not None and step <= user.totp_last_step
    if not password_ok or step is None or replay:
        reason = "bad_password" if not password_ok else ("totp_replay" if replay else "bad_totp")
        user.failed_logins += 1
        if user.failed_logins >= s.login_max_failures:
            user.locked_until = now + timedelta(minutes=s.login_lock_minutes)
            user.failed_logins = 0
            reason += "+locked"
        db.commit()
        metrics.LOGINS.labels("locked" if reason.endswith("+locked") else "blocked").inc()
        audit.record(db, actor=user.username, action="auth.login", result="blocked", reason=reason)
        raise HTTPException(401, LOGIN_FAILED)

    user.failed_logins = 0
    user.locked_until = None
    user.totp_last_step = step
    user.last_login_at = now
    db.commit()

    # 登录成功换新的会话 ID：作废请求里带来的旧会话
    sessions.destroy(request.cookies.get(sessions.COOKIE_NAME))
    token, data = sessions.create(user.id, user.username)
    _set_cookie(response, token)
    metrics.LOGINS.labels("allowed").inc()
    audit.record(db, actor=user.username, action="auth.login", result="allowed",
                 **({"totp_skipped": True} if skip_totp else {}))
    return _me(db, user, data.csrf)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Session = Depends(get_db),
           user: User = Depends(current_user)):
    sessions.destroy(request.cookies.get(sessions.COOKIE_NAME))
    response.delete_cookie(sessions.COOKIE_NAME, path="/", httponly=True, secure=get_settings().cookie_secure,
                           samesite="strict")
    audit.record(db, actor=user.username, action="auth.logout", result="allowed")


@router.get("/me", response_model=MeOut)
def me(request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return _me(db, user, request.state.session.csrf)


@router.put("/prefs", response_model=MeOut)
def update_prefs(body: PrefsIn, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(current_user)):
    """六期 C3 个人设置：通知方式、每日汇总、默认首页、勿扰时段（#1822）。人人可改，只影响自己。"""
    if body.notify_mode is not None:
        if body.notify_mode not in NOTIFY_MODES:
            raise HTTPException(422, "通知方式不在可选项里")
        user.notify_mode = body.notify_mode
    if body.notify_digest is not None:
        user.notify_digest = body.notify_digest
    if body.home_page is not None:
        if body.home_page not in {o.key for o in _home_options(roles_of(db, user.id))}:
            raise HTTPException(422, "默认首页只能选你能进的页面")
        user.home_page = body.home_page
    for f in ("quiet_from", "quiet_to", "quiet_weekend"):
        if (v := getattr(body, f)) is not None:
            setattr(user, f, v)
    db.commit()
    audit.record(db, actor=user.username, action="auth.prefs_update", result="allowed")
    return _me(db, user, request.state.session.csrf)


@router.post("/password", response_model=MeOut)
def change_password(body: PasswordIn, request: Request, response: Response, db: Session = Depends(get_db),
                    user: User = Depends(current_user)):
    """本人修改口令。旧口令输错计入登录失败次数（防止拿到会话的人借此猜口令），达到上限锁定并结束全部会话。
    成功后结束该用户的全部会话，再为当前请求发一个新会话，其他设备需要重新登录。"""
    s = get_settings()
    if not verify_password(user.password_hash, body.old_password):
        user.failed_logins += 1
        reason = "bad_password"
        locked = user.failed_logins >= s.login_max_failures
        if locked:
            user.locked_until = utcnow() + timedelta(minutes=s.login_lock_minutes)
            user.failed_logins = 0
            reason += "+locked"
        db.commit()
        audit.record(db, actor=user.username, action="auth.password_change", result="blocked", reason=reason)
        if locked:
            sessions.destroy_all_for_user(user.id)
            raise HTTPException(401, LOCKED)
        raise HTTPException(400, "当前口令不正确")
    try:
        check_password_policy(body.new_password, s.password_min_length)
    except PasswordPolicyError as e:
        raise HTTPException(422, str(e)) from e
    if verify_password(user.password_hash, body.new_password):
        raise HTTPException(422, "新口令不能与当前口令相同")

    user.set_password_hash(hash_password(body.new_password))
    user.must_change_password = False
    user.failed_logins = 0
    db.commit()
    sessions.destroy_all_for_user(user.id)
    token, data = sessions.create(user.id, user.username)
    _set_cookie(response, token)
    audit.record(db, actor=user.username, action="auth.password_change", result="allowed")
    return _me(db, user, data.csrf)
