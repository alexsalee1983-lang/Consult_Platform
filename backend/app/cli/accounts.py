"""运维命令行 · 账号、角色、项目成员、立项、压测账号。"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import sys

from sqlalchemy import select

from ..core import audit, secretbox, sessions
from ..core.config import get_settings
from ..core.db import SessionLocal
from ..core.permissions import (BUSINESS_ROLES, CONSULTANT, EXCLUSIVE_ROLES, PROJECT_ROLES, ROLE_NAMES,
                               RoleRuleError, membership, roles_of, set_roles)
from ..core.security import PasswordPolicyError, check_password_policy, hash_password, new_totp_secret, totp_uri
from ..models import Deliverable, Project, ProjectMember, User


def _ask_password() -> str:
    min_len = get_settings().password_min_length
    while True:
        pw = getpass.getpass(f"口令（至少 {min_len} 位，含大写、小写、数字、符号中的三类）：")
        try:
            check_password_policy(pw, min_len)
        except PasswordPolicyError as e:
            print(e)
            continue
        if getpass.getpass("再输入一次：") != pw:
            print("两次输入不一致")
            continue
        return pw


def _show_totp(secret: str, username: str) -> None:
    print("\n请在认证器（如 Microsoft Authenticator、Google Authenticator）中添加以下密钥，只显示这一次：")
    print(f"  密钥：{secret}")
    print(f"  或导入：{totp_uri(secret, username)}\n")


def create_user(args: argparse.Namespace) -> int:
    with SessionLocal() as db:
        if db.scalar(select(User).where(User.username == args.username)):
            print(f"用户 {args.username} 已存在", file=sys.stderr)
            return 1
        secret = new_totp_secret()
        db.add(User(username=args.username, display_name=args.display_name or args.username,
                    password_hash=hash_password(_ask_password()), totp_secret=secret))
        db.commit()
        audit.record(db, actor="cli", action="user.create", result="allowed", username=args.username)
    _show_totp(secret, args.username)
    print(f"已创建用户 {args.username}")
    return 0


def _get(db, username: str) -> User | None:
    user = db.scalar(select(User).where(User.username == username))
    if user is None:
        print(f"用户 {username} 不存在", file=sys.stderr)
    return user


def unlock(args: argparse.Namespace) -> int:
    with SessionLocal() as db:
        user = _get(db, args.username)
        if user is None:
            return 1
        user.failed_logins = 0
        user.locked_until = None
        db.commit()
        audit.record(db, actor="cli", action="user.unlock", result="allowed", username=args.username)
    print(f"已解锁 {args.username}")
    return 0


def reset_totp(args: argparse.Namespace) -> int:
    with SessionLocal() as db:
        user = _get(db, args.username)
        if user is None:
            return 1
        secret = new_totp_secret()
        user.totp_secret = secret
        user.totp_last_step = 0
        db.commit()
        sessions.destroy_all_for_user(user.id)
        audit.record(db, actor="cli", action="user.reset_totp", result="allowed", username=args.username)
    _show_totp(secret, args.username)
    print(f"已重置 {args.username} 的动态码，该用户的现有会话已全部失效")
    return 0


def totp_rekey(args: argparse.Namespace) -> int:
    """用 TOTP_KEYS 的第一把密钥重新加密全部账号的 TOTP 密钥（含加密前的明文）。不打印密钥。"""
    if not secretbox.keys():
        print("没有配置 TOTP_KEYS，无法加密", file=sys.stderr)
        return 1
    with SessionLocal() as db:
        users = db.scalars(select(User)).all()
        todo = [u for u in users if secretbox.needs_rekey(u.totp_secret_enc)]
        failed = 0
        for user in todo:
            try:
                user.totp_secret = user.totp_secret
            except secretbox.SecretBoxError as e:
                failed += 1
                print(f"{user.username}：{e}", file=sys.stderr)
        db.commit()
        audit.record(db, actor="cli", action="user.totp_rekey", result="allowed" if not failed else "error",
                     count=len(todo) - failed, failed=failed, key_id=secretbox.keys()[0][0])
    print(f"已用密钥 {secretbox.keys()[0][0]} 重新加密 {len(todo) - failed} 个账号（共 {len(users)} 个）"
          + (f"，{failed} 个失败" if failed else ""))
    return 0 if not failed else 2


def _change_role(args: argparse.Namespace, grant: bool) -> int:
    with SessionLocal() as db:
        user = _get(db, args.username)
        if user is None:
            return 1
        current = roles_of(db, user.id)
        target = current | {args.role} if grant else current - {args.role}
        if target == current:
            print(f"{args.username} 的角色未变化：{_names(current)}")
            return 0
        try:
            set_roles(db, user, target, granted_by="cli")
        except RoleRuleError as e:
            print(e, file=sys.stderr)
            return 1
        if args.role in EXCLUSIVE_ROLES:  # 三权分立角色变化后，旧会话作废，重新登录才生效
            sessions.destroy_all_for_user(user.id)
        audit.record(db, actor="cli", action="user.role_grant" if grant else "user.role_revoke", result="allowed",
                     target=args.username, role=args.role)
        print(f"{args.username} 现在的角色：{_names(target)}")
    return 0


def _names(roles) -> str:
    return "、".join(ROLE_NAMES[r] for r in sorted(roles)) or "（无）"


def grant_role(args: argparse.Namespace) -> int:
    return _change_role(args, True)


def revoke_role(args: argparse.Namespace) -> int:
    return _change_role(args, False)


def add_member(args: argparse.Namespace) -> int:
    """把用户加入项目或调整其项目内身份（不能降级唯一的项目经理）。规则与网页成员管理一致。"""
    with SessionLocal() as db:
        project = db.scalar(select(Project).where(Project.code == args.project))
        if project is None:
            print(f"项目 {args.project} 不存在", file=sys.stderr)
            return 1
        if project.deleted_at is not None:
            print(f"项目 {args.project} 的资料已删除，不能再加成员", file=sys.stderr)
            return 1
        user = _get(db, args.username)
        if user is None:
            return 1
        if not user.is_active:
            print(f"用户 {args.username} 已停用", file=sys.stderr)
            return 1
        if not roles_of(db, user.id) & BUSINESS_ROLES:
            print("只有持业务角色（顾问、业务负责人、知识专家、知识管理员）的用户能加入项目", file=sys.stderr)
            return 1
        m = membership(db, project.id, user.id)
        if m is not None and m.project_role == args.role:
            print(f"{args.username} 已是 {args.project} 的{PROJECT_ROLES[args.role]}，未变化")
            return 0
        if m is not None and m.project_role == "manager" and len([
                x for x in db.scalars(select(ProjectMember).where(ProjectMember.project_id == project.id))
                if x.project_role == "manager"]) == 1:
            print("项目至少要保留一名项目经理", file=sys.stderr)
            return 1
        if m is None:
            db.add(ProjectMember(project_id=project.id, user_id=user.id, project_role=args.role, added_by="cli"))
        else:
            m.project_role = args.role
        db.commit()
        audit.record(db, actor="cli", action="project.member", result="allowed", project_code=project.code,
                     target=args.username, project_role=args.role)
    print(f"{args.username} 现在是 {args.project} 的{PROJECT_ROLES[args.role]}")
    return 0


PROJECT_CODE = re.compile(r"^[A-Z]{2,8}-[A-Z0-9]{1,6}$")   # 同 app/project/configs.py
TIERS = {"standard": "标准保护", "strict": "严格保护"}
SYSTEM_ACTORS = frozenset({"cli", "system", "platform", "agent", "worker"})   # 四期 A48：不许代批的系统账号名


def create_project(args: argparse.Namespace) -> int:
    """立项：选产品和模块、定档，按产品配置建交付件、记下配置快照，指定首位项目经理（规则在 app/project/configs.py）。"""
    from ..project import configs

    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == args.manager))
        try:
            p = configs.create(db, actor="cli", code=args.code, tier=args.tier, manager=user, product=args.product,
                               modules=args.module or [], industry=args.industry, weeks=args.weeks, org_type=args.org_type,
                               service=args.service)
        except configs.CreateError as e:
            print(str(e) if user is not None else f"没有用户 {args.manager}", file=sys.stderr)
            return 1
        codes = "、".join(d.code for d in p.deliverables)
        print(f"已立项 {p.code}（{TIERS[p.tier]}，{p.service}），交付件 {codes}，项目经理 {args.manager}；"
              f"其他成员由项目经理在网页上添加")
    return 0


LOADTEST_PREFIX = "lt-"


def loadtest_accounts(args: argparse.Namespace) -> int:
    """压测账号（只在 APP_ENV=dev / test）：建或重置 lt-01… 顾问账号并加入压测项目，凭据写进 --out 文件（权限 600）。

    凭据只在这个文件里，不打印到终端；压测完用 --disable 停用账号、删掉文件。账号和项目都是虚拟的。
    """
    import secrets

    if get_settings().app_env not in ("dev", "test"):
        print("压测账号只能在开发和测试环境（APP_ENV=dev / test）创建", file=sys.stderr)
        return 1
    with SessionLocal() as db:
        users = list(db.scalars(select(User).where(User.username.startswith(LOADTEST_PREFIX))))
        if args.disable:
            for u in users:
                u.is_active = False
            db.commit()
            for u in users:
                sessions.destroy_all_for_user(u.id)
            audit.record(db, actor="cli", action="loadtest.accounts", result="allowed", op="disable",
                         count=len(users))
            print(f"已停用 {len(users)} 个压测账号")
            return 0
        if not 1 <= args.count <= 50:
            print("--count 取 1～50", file=sys.stderr)
            return 1
        if not args.out:
            print("要用 --out 指定凭据文件", file=sys.stderr)
            return 1
        code = args.project.strip().upper()
        if not PROJECT_CODE.match(code):
            print("项目代号格式为“字母-字母或数字”，如 LOAD-A", file=sys.stderr)
            return 1
        creds = []
        for i in range(1, args.count + 1):
            name = f"{LOADTEST_PREFIX}{i:02d}"
            password = secrets.token_urlsafe(18) + "aA1!"
            secret = new_totp_secret()
            u = db.scalar(select(User).where(User.username == name))
            if u is None:
                u = User(username=name, display_name=f"压测{i:02d}", password_hash="", totp_secret=secret)
                db.add(u)
            u.set_password_hash(hash_password(password))
            u.totp_secret = secret
            u.totp_last_step = 0
            u.is_active = True
            u.must_change_password = False
            u.failed_logins = 0
            u.locked_until = None
            db.flush()
            set_roles(db, u, {CONSULTANT}, granted_by="cli")
            creds.append({"username": name, "password": password, "totp_secret": secret})
        db.commit()
        manager = db.scalar(select(User).where(User.username == creds[0]["username"]))
        project = db.scalar(select(Project).where(Project.code == code))
        if project is None:
            from ..seed import DELIVERABLES
            project = Project(code=code, service="压测", industry="制造", tier="standard", total_weeks=8)
            project.deliverables = [Deliverable(code=f"D{i + 1}", title=t, status="not_started")
                                    for i, t in enumerate(DELIVERABLES)]
            db.add(project)
            db.flush()
            db.add(ProjectMember(project_id=project.id, user_id=manager.id, project_role="manager",
                                 added_by="cli"))
        elif project.deleted_at is not None or project.tier != "standard":
            print(f"项目 {code} 已删除或不是标准保护，换一个压测项目代号", file=sys.stderr)
            return 1
        for c in creds[1:]:
            u = db.scalar(select(User).where(User.username == c["username"]))
            if membership(db, project.id, u.id) is None:
                db.add(ProjectMember(project_id=project.id, user_id=u.id, project_role="member", added_by="cli"))
        db.commit()
        # 压测写章节、导出用 D2（交付链不写 D1、D2，互不干扰；二期 A5 起交付链写 D3～D8）：没有大纲时建 n 章的大纲，每个虚拟用户写一章
        from ..project import deliverables as dsvc
        d2 = next(d for d in project.deliverables if d.code == "D2")
        if not d2.sections:
            dsvc.set_outline(db, manager, project, d2, [f"压测章节 {i:02d}" for i in range(1, len(creds) + 1)])
        audit.record(db, actor="cli", action="loadtest.accounts", result="allowed", op="create",
                     count=len(creds), project_code=code)
    fd = os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"project": code, "users": creds}, f, ensure_ascii=False)
    print(f"已准备 {len(creds)} 个压测账号（项目 {code}），凭据写入 {args.out}；压测完执行 --disable 并删除该文件")
    return 0


def list_users(args: argparse.Namespace) -> int:
    with SessionLocal() as db:
        for u in db.scalars(select(User).order_by(User.username)):
            state = "启用" if u.is_active else "停用"
            print(f"{u.username:<20} {u.display_name:<12} {state}  {_names(roles_of(db, u.id))}")
    return 0
