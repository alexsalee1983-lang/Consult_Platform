"""启动检查与初始账号。

- check_settings：生产环境不允许内存会话、不允许配置测试账号，否则拒绝启动。
- 第一个管理员：库里没有任何用户、且 .env 配置了 BOOTSTRAP_ADMIN_* 时创建一次；
  之后再启动不会重复创建或修改。也可以用命令行：python -m app.cli create-user。
  系统管理员角色在“角色与项目隔离”合入后授予（见 docs/开发计划.md S1）。
- 测试账号：只在 APP_ENV=dev / test 时按 TEST_ACCOUNT_* 创建或同步，供冒烟测试使用。
- 角色测试种子账号（#1855）：同样只在 dev / test，按 TEST_KB_ADMIN_*、TEST_LEAD_*、TEST_LEAD2_* 建知识管理员、业务负责人，角色直接种好
  （TEST_LEAD2_* 是第二位业务负责人，#1934：处置终确认须由发起人以外的业务负责人确认）。
代码里没有任何默认账号或默认口令。
"""
from __future__ import annotations

import logging
from urllib.parse import urlsplit

from sqlalchemy import Engine, func, make_url, select, text
from sqlalchemy.orm import Session

from ..models import Project, ProjectMember, User
from ..services import model_catalog
from . import audit, secretbox
from .auth import password_expired
from .db import utcnow
from .config import Settings
from .permissions import (CONSULTANT, KNOWLEDGE_ADMIN, PROJECT_LEAD, PROJECT_MANAGER, PROJECT_MEMBER, SYS_ADMIN,
                          roles_of, set_roles)
from .security import check_password_policy, hash_password, is_valid_totp_secret, verify_password

log = logging.getLogger(__name__)


class BootstrapError(RuntimeError):
    pass


def _url_host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def check_settings(s: Settings) -> None:
    if s.app_env not in {"dev", "test", "prod"}:
        raise BootstrapError(f"APP_ENV 只能是 dev / test / prod，当前为 {s.app_env!r}")
    if s.is_prod and s.session_backend != "redis":
        raise BootstrapError("生产环境会话必须存 Redis（SESSION_BACKEND=redis）")
    if s.is_prod and (s.test_account_username or s.test_account_password):
        raise BootstrapError("生产环境不得配置测试账号（TEST_ACCOUNT_*），请从 .env 删除")
    if s.is_prod and any((s.test_kb_admin_username, s.test_kb_admin_password, s.test_lead_username,
                          s.test_lead_password, s.test_lead2_username, s.test_lead2_password)):
        raise BootstrapError("生产环境不得配置测试账号（TEST_KB_ADMIN_*、TEST_LEAD_*、TEST_LEAD2_*），请从 .env 删除")
    if s.is_prod and not s.cookie_secure:
        raise BootstrapError("生产环境必须开启 COOKIE_SECURE（只经 HTTPS 发送会话 Cookie）")
    if s.is_prod and not s.minio_endpoint:
        raise BootstrapError("生产环境必须配置对象存储（MINIO_ENDPOINT）")
    if s.minio_endpoint and (not s.minio_access_key or len(s.minio_secret_key) < 20):
        raise BootstrapError("对象存储的访问密钥未配置或过短（MINIO_ACCESS_KEY、MINIO_SECRET_KEY 至少 20 位）")
    if s.is_prod and s.minio_endpoint and not s.minio_root_user:
        raise BootstrapError("生产环境要配置 MINIO_ROOT_USER（对象存储根账号名），用于核对后端没有用根账号连接")
    if s.is_prod and s.minio_endpoint and s.minio_access_key == s.minio_root_user:
        raise BootstrapError("生产环境后端不能用对象存储根账号连接：先执行 storage-provision 建应用账号，"
                             "MINIO_ACCESS_KEY 改为应用账号（见 docs/部署手册.md）")
    try:
        if not secretbox.parse_keys(s.totp_keys) and s.is_prod:
            raise BootstrapError("生产环境必须配置 TOTP_KEYS（账号 TOTP 密钥加密存储，生成方法见 .env.example）")
    except secretbox.SecretBoxError as e:
        raise BootstrapError(str(e)) from e
    if s.is_prod and (not s.kb_database_url or s.kb_database_url == s.database_url):
        raise BootstrapError("生产环境知识区必须单独建库（KB_DATABASE_URL，账号与主库不同，见 docs/知识区分库.md）")
    if s.kb_database_url and not s.kb_database_url.startswith("sqlite"):
        main, kb = make_url(s.database_url), make_url(s.kb_database_url)
        # 库必须不同；账号不同只在生产强制（CI、本地测试的两个测试库用同一个账号）
        if (kb.host, kb.port, kb.database) == (main.host, main.port, main.database) \
                or (s.is_prod and kb.username == main.username):
            raise BootstrapError("知识区要用单独的数据库和单独的账号（KB_DATABASE_URL 的库名、用户名都要与主库不同）")
    try:
        model_catalog.load(s.llm_model_catalog)
    except model_catalog.CatalogError as e:
        raise BootstrapError(f"模型目录配置有误（LLM_MODEL_CATALOG）：{e}") from e
    if s.is_prod and s.llm_external:
        raise BootstrapError("生产环境不得使用外部模型（LLM_EXTERNAL=true 只允许开发和测试环境，决策记录 2026-11-08）")
    if s.is_prod and s.login_totp_disabled:
        raise BootstrapError("生产环境不得关闭登录动态码（LOGIN_TOTP_DISABLED=true 只允许试用机，决策记录 2026-12-03）")
    if s.is_prod and s.rerank_external:
        raise BootstrapError("生产环境不得使用外部重排服务（RERANK_EXTERNAL=true 只允许开发和测试环境，决策记录 2026-11-14）")
    if s.kb_candidate_days < 0:
        raise BootstrapError(f"候选观察期天数不能为负数（KB_CANDIDATE_DAYS={s.kb_candidate_days}）")
    if s.kb_candidate_days_basis < 0:
        raise BootstrapError(f"依据层候选观察期天数不能为负数（KB_CANDIDATE_DAYS_BASIS={s.kb_candidate_days_basis}）")
    if s.is_prod and s.kb_candidate_days == 0 and not (s.kb_ingest_dir and s.kb_ingest_user):
        # 生产不设观察期时靠入库流水线评测退化整批撤回兜底（部署手册上线前检查第 15 项，#1228 Q1），两者缺一不可（A196）
        raise BootstrapError("生产环境 KB_CANDIDATE_DAYS=0 时必须启用知识入库流水线（KB_INGEST_DIR、KB_INGEST_USER），"
                             "否则候选不经观察也无整批撤回兜底")
    if s.is_prod and s.seed_demo_data:
        raise BootstrapError("生产环境不得写入演示数据（SEED_DEMO_DATA 要设为 false，见 docs/部署手册.md）")
    if s.is_prod:
        for name, url in (("LLM_BASE_URL", s.llm_base_url), ("EMBED_BASE_URL", s.embed_base_url),
                          ("RERANK_BASE_URL", s.rerank_base_url)):
            if url and _url_host(url) == "mock-llm":
                raise BootstrapError(f"生产环境不得接模拟模型（{name} 指向 mock-llm，只用于测试机）")


def check_db_accounts(s: Settings, engines: list[Engine]) -> None:
    """生产环境数据库账号不能是超级用户（M5 ⑧）：主库用 consult_app，知识区用 consult_kb。
    在迁移之前检查，迁移也不以超级用户身份执行。"""
    if not s.is_prod:
        return
    for eng in engines:
        if eng.dialect.name != "postgresql":
            continue
        with eng.connect() as conn:
            user, su = conn.execute(text("SELECT current_user, rolsuper FROM pg_roles WHERE rolname = current_user")).one()
        if su:
            raise BootstrapError(f"生产环境后端不能用数据库超级用户（{user}）连库：主库改用应用账号 consult_app，"
                                 "见 docs/部署手册.md")


def _validate(s: Settings, label: str, username: str, password: str, totp_secret: str) -> None:
    if not (username and password and totp_secret):
        raise BootstrapError(f"{label} 的用户名、口令、TOTP 密钥必须同时配置")
    try:
        check_password_policy(password, s.password_min_length)
    except ValueError as e:
        raise BootstrapError(f"{label} 的口令不符合要求：{e}") from e
    if not is_valid_totp_secret(totp_secret):
        raise BootstrapError(f"{label} 的 TOTP 密钥不是有效的 Base32（至少 16 位）")


def ensure_initial_users(db: Session, s: Settings) -> None:
    if (s.bootstrap_admin_username or s.bootstrap_admin_password) and db.scalar(select(func.count(User.id))) == 0:
        _validate(s, "BOOTSTRAP_ADMIN", s.bootstrap_admin_username, s.bootstrap_admin_password,
                  s.bootstrap_admin_totp_secret)
        admin = User(username=s.bootstrap_admin_username, display_name=s.bootstrap_admin_username,
                     password_hash=hash_password(s.bootstrap_admin_password),
                     totp_secret=s.bootstrap_admin_totp_secret)
        db.add(admin)
        db.commit()
        set_roles(db, admin, {SYS_ADMIN}, granted_by="system")
        audit.record(db, actor="system", action="user.bootstrap", result="allowed",
                     username=s.bootstrap_admin_username, role=SYS_ADMIN)
        log.warning("已创建第一个管理员 %s，请从 .env 删除 BOOTSTRAP_ADMIN_PASSWORD", s.bootstrap_admin_username)

    if s.test_account_username or s.test_account_password:
        if s.is_prod:  # check_settings 已拦截，这里再防一次
            raise BootstrapError("生产环境不得配置测试账号")
        _validate(s, "TEST_ACCOUNT", s.test_account_username, s.test_account_password, s.test_account_totp_secret)
        user = db.scalar(select(User).where(User.username == s.test_account_username))
        if user is None:
            user = User(username=s.test_account_username, display_name="测试账号",
                        password_hash=hash_password(s.test_account_password),
                        totp_secret=s.test_account_totp_secret)
            db.add(user)
            db.commit()
            set_roles(db, user, {CONSULTANT}, granted_by="system")
            audit.record(db, actor="system", action="user.test_account", result="allowed",
                         username=s.test_account_username, role=CONSULTANT)
        elif not verify_password(user.password_hash, s.test_account_password) or \
                user.totp_secret != s.test_account_totp_secret:
            # 测试机改了 .env 里的测试账号口令或密钥时同步过来
            user.set_password_hash(hash_password(s.test_account_password))
            user.totp_secret = s.test_account_totp_secret
            user.totp_last_step = 0
            db.commit()
        if password_expired(user):  # 测试账号口令由 .env 管，不让有效期卡住冒烟测试
            user.password_changed_at = utcnow()
            db.commit()
        if not roles_of(db, user.id):  # 登录 PR 时期建的测试账号还没有角色
            set_roles(db, user, {CONSULTANT}, granted_by="system")

    for label, username, password, totp, role, display in (
            ("TEST_KB_ADMIN", s.test_kb_admin_username, s.test_kb_admin_password, s.test_kb_admin_totp_secret,
             KNOWLEDGE_ADMIN, "测试知识管理员"),
            ("TEST_LEAD", s.test_lead_username, s.test_lead_password, s.test_lead_totp_secret,
             PROJECT_LEAD, "测试业务负责人"),
            ("TEST_LEAD2", s.test_lead2_username, s.test_lead2_password, s.test_lead2_totp_secret,
             PROJECT_LEAD, "测试业务负责人二")):
        if username or password:
            _seed_role_account(db, s, label, username, password, totp, role, display)


def _seed_role_account(db: Session, s: Settings, label: str, username: str, password: str, totp: str,
                       role: str, display: str) -> None:
    """测试环境角色种子账号（六期 #1855）：建或同步账号，角色直接种好、不走授角色审批；生产拒绝；写审计不记口令。"""
    if s.is_prod:  # check_settings 已拦截，这里再防一次
        raise BootstrapError("生产环境不得配置测试账号")
    _validate(s, label, username, password, totp)
    user = db.scalar(select(User).where(User.username == username))
    if user is None:
        user = User(username=username, display_name=display, password_hash=hash_password(password),
                    totp_secret=totp)
        db.add(user)
        db.commit()
    elif not verify_password(user.password_hash, password) or user.totp_secret != totp:
        user.set_password_hash(hash_password(password))
        user.totp_secret = totp
        user.totp_last_step = 0
        db.commit()
    if password_expired(user):
        user.password_changed_at = utcnow()
        db.commit()
    if roles_of(db, user.id) != {role}:
        set_roles(db, user, {role}, granted_by="system")
        db.commit()
        audit.record(db, actor="system", action="user.test_account", result="allowed", username=username,
                     role=role, seed=label)


def encrypt_plaintext_rows(db: Session) -> int:
    """把加密前存的明文 TOTP 密钥加密（启动时执行，可重复执行）；返回处理的账号数，不记密钥。"""
    if not secretbox.keys():
        return 0
    n = 0
    for user in db.scalars(select(User).where(~User.totp_secret_enc.startswith(secretbox.PREFIX + ":"))).all():
        user.totp_secret = user.totp_secret_enc
        n += 1
    if n:
        db.commit()
        audit.record(db, actor="system", action="user.totp_encrypt", result="allowed", count=n)
        log.warning("已加密 %d 个账号的 TOTP 密钥（原为明文）", n)
    return n


# 测试账号在演示项目中的身份：BANK-A 项目经理、MFG-C 项目成员，故意不加入 GRID-B，
# 冒烟测试用它验证“非项目成员访问返回 404”。
TEST_MEMBERSHIPS = {"BANK-A": PROJECT_MANAGER, "MFG-C": PROJECT_MEMBER}


def ensure_test_memberships(db: Session, s: Settings) -> None:
    if s.is_prod or not s.test_account_username:
        return
    user = db.scalar(select(User).where(User.username == s.test_account_username))
    if user is None:
        return
    for code, role in TEST_MEMBERSHIPS.items():
        project = db.scalar(select(Project).where(Project.code == code))
        if project is not None and db.get(ProjectMember, (project.id, user.id)) is None:
            db.add(ProjectMember(project_id=project.id, user_id=user.id, project_role=role, added_by="system"))
    db.commit()
