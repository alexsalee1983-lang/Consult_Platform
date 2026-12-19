"""issue 1688（A232 v10 走查后续）：会前分工与议题落库（演示 v10 第 3339、3340 行）。

- 分工：主讲 / 记录台 / 计时与异议登记，只能选本项目成员（我方人员，存用户名）；中期会等正式会都可用。
- 议题（月度例会轻量会）：未保存时按台账拼草稿——计划进展、我的任务逾期、回收台账、变更登记册未关的条目、风险；
  项目经理或成员确认、排序后保存，保存后以保存的为准（可再改）。议题文字过机密级检测。
- 存放：项目配置快照 meeting_prep 键（{kind: {roles, agenda, by, at}}），不改表结构、无迁移（同 gate0 / depth 先例）；
  随项目删除。审计只记会议类型、条数与长度，不记议题原文。
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..core.errors import ServiceError
from ..models import ChangeOrder, Project, ProjectMember, User
from ..services import guard
from . import depth

KEY = "meeting_prep"
KINDS = {"kickoff": "启动会", "midterm": "中期汇报会", "review": "方案评审会", "closing": "结项汇报会", "monthly": "月度例会"}
ROLES = {"lead": "主讲", "scribe": "记录台", "timer": "计时与异议登记"}
MAX_ITEMS, MAX_TEXT, MAX_SOURCE = 20, 200, 20
DRAFT_FIXED = [("本月进展：按主计划对照，按计划 / 延期几天、为什么", "计划"), ("逾期任务：先说影响，再定新期限和责任人", "我的任务"),
               ("回收逾期：资料、问卷、签回件", "回收台账"), ("风险：本月新增与升级的风险", "风险")]


class MeetingPrepError(ServiceError):
    pass


def _kind(kind: str) -> str:
    if kind not in KINDS:
        raise MeetingPrepError(404, "没有这类会议")
    return kind


def _all(db: Session, p: Project) -> dict[str, Any]:
    v = depth._snap(db, p).get(KEY)
    return v if isinstance(v, dict) else {}


def members(db: Session, p: Project) -> list[dict[str, str]]:
    rows = db.execute(select(User.username, User.display_name, ProjectMember.project_role)
                      .join(ProjectMember, ProjectMember.user_id == User.id)
                      .where(ProjectMember.project_id == p.id)
                      .order_by(ProjectMember.project_role, User.username)).all()
    return [{"username": u, "name": n or u, "role": r} for u, n, r in rows]


def draft_agenda(db: Session, p: Project) -> list[dict[str, str]]:
    """未保存时的草稿：固定议题 + 变更登记册里未关的条目（待判定 / 待客户签认），按会上先后排。"""
    from .requirements import OPEN, STATUS_NAMES
    rows = db.scalars(select(ChangeOrder).where(ChangeOrder.project_id == p.id, ChangeOrder.status.in_(OPEN))
                      .order_by(ChangeOrder.id)).all()
    out = [{"text": t, "source": s} for t, s in DRAFT_FIXED[:3]]
    out += [{"text": f"变更 BG-{o.id:02d}（{STATUS_NAMES[o.status]}）：{o.request[:80]}", "source": "变更登记册"}
            for o in rows]
    out.append({"text": DRAFT_FIXED[3][0], "source": DRAFT_FIXED[3][1]})
    return out[:MAX_ITEMS]


def get(db: Session, p: Project, kind: str) -> dict[str, Any]:
    kind = _kind(kind)
    cur = _all(db, p).get(kind) or {}
    saved = cur.get("agenda")
    return {"kind": kind, "name": KINDS[kind], "roles": {k: (cur.get("roles") or {}).get(k, "") for k in ROLES},
            "role_names": ROLES, "members": members(db, p),
            "agenda": saved if isinstance(saved, list) else draft_agenda(db, p), "agenda_saved": isinstance(saved, list),
            "by": cur.get("by", ""), "at": cur.get("at", "")}


def _put(db: Session, user: User, p: Project, kind: str, **values: Any) -> None:
    allp = _all(db, p)
    allp[kind] = {**(allp.get(kind) or {}), **values, "by": user.username, "at": utcnow().isoformat()}
    depth._save(db, depth._row(db, p), KEY, allp)


def save_roles(db: Session, user: User, p: Project, kind: str, roles: dict[str, str]) -> dict[str, Any]:
    kind = _kind(kind)
    names = {m["username"] for m in members(db, p)}
    clean = {k: (roles.get(k) or "").strip() for k in ROLES}
    if bad := [ROLES[k] for k, v in clean.items() if v and v not in names]:
        raise MeetingPrepError(422, "、".join(bad) + "只能选本项目成员")
    _put(db, user, p, kind, roles=clean)
    audit.record(db, actor=user.username, action="meeting.prep_roles", result="allowed", project_code=p.code,
                 kind=kind, filled=sum(1 for v in clean.values() if v))
    db.commit()
    return get(db, p, kind)


def save_agenda(db: Session, user: User, p: Project, kind: str, items: list[dict[str, str]]) -> dict[str, Any]:
    kind = _kind(kind)
    clean = [{"text": (x.get("text") or "").strip(), "source": (x.get("source") or "").strip()[:MAX_SOURCE]}
             for x in items]
    clean = [x for x in clean if x["text"]]
    if len(clean) > MAX_ITEMS or any(len(x["text"]) > MAX_TEXT for x in clean):
        raise MeetingPrepError(422, f"议题不超过 {MAX_ITEMS} 条、每条不超过 {MAX_TEXT} 字")
    if guard.check("\n".join(f"{x['text']}\n{x['source']}" for x in clean)).blocked:
        audit.record(db, actor=user.username, action="meeting.prep_agenda", result="blocked", project_code=p.code,
                     kind=kind, reason="guard", count=len(clean))
        db.commit()
        raise MeetingPrepError(422, "议题命中机密级检测，没有保存")
    _put(db, user, p, kind, agenda=clean)
    audit.record(db, actor=user.username, action="meeting.prep_agenda", result="allowed", project_code=p.code,
                 kind=kind, count=len(clean), length=sum(len(x["text"]) for x in clean))
    db.commit()
    return get(db, p, kind)
