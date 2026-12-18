"""六期 A225（#1524）：我方成员事件与每人作业汇总（总成 v3.2 5.9、工序 v2 第七节“团队”、13.5 第 9 条）。

- 事件：加入 join / 离开 leave / 换角色 role / 转交 handover，由成员维护（PUT、DELETE /members）和转交确认写入，
  不另开入口；表 member_events（迁移 0109），属项目区数据，随项目删除（deletion.purge）。
- 动态时间线（timeline.py SOURCES）按时间并入成员事件；同一动作的审计条（project.member、project.member_remove、
  转交确认）不再重复上时间线，审计本身照记。
- 签署人换人：签署人是项目经理（总成：签署人从团队表取）。项目经理被移出或改为成员时，待签署（review）的交付件
  给接任的项目经理各出一张“签署人换人”确认卡，卡没处理前不能签署（quality.sign）；已签署的不动。
- 每人作业汇总（GET /members/{username}/work）从现有表聚合：主问场次 = 该人结束的现场访谈（meetings kind onsite），
  起草章节 = 该人写入过版本的章节数（Agent 写入记发起的顾问），审阅签署 = 该人签署 / 退回的次数。
审计只记人、条数、类别，不记原文。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.permissions import PROJECT_MANAGER, PROJECT_ROLES
from ..models import (Confirmation, Deliverable, DeliverableSection, Meeting, MemberEvent, Project, ProjectMember,
                      SectionVersion, SignOff, User)

JOIN, LEAVE, ROLE, HANDOVER = "join", "leave", "role", "handover"
NAMES = {JOIN: "成员加入", LEAVE: "成员离开", ROLE: "更换角色", HANDOVER: "工作转交"}
MEMBER_AUDIT_ACTIONS = frozenset({"project.member", "project.member_remove"})   # 时间线改由成员事件出，避免重复
SIGNER_KIND = "签署人换人"            # 不在 confirmations.KINDS 里：Agent 不能发，只由平台在换人时发
SIGNER_AGENT = "平台"
SIGNER_OPTIONS = [{"key": "A", "text": "已核对提交稿，由我签署"}]
SIGNER_ACTION = "project.signer_change"


def record(db: Session, p: Project, username: str, kind: str, actor: str, *, from_role: str = "",
           to_role: str = "", to_user: str = "") -> MemberEvent:
    """记一条成员事件；不提交，由调用方提交。"""
    e = MemberEvent(project_id=p.id, username=username, kind=kind, from_role=from_role, to_role=to_role,
                    to_user=to_user, actor=actor)
    db.add(e)
    return e


def _managers(db: Session, p: Project) -> list[str]:
    return list(db.scalars(select(User.username).join(ProjectMember, ProjectMember.user_id == User.id)
                           .where(ProjectMember.project_id == p.id, ProjectMember.project_role == PROJECT_MANAGER)
                           .order_by(ProjectMember.added_at, User.username)))


def on_signer_left(db: Session, actor: str, p: Project, leaving: str) -> int:
    """项目经理 leaving 不再是签署人：待签署交付件的签署确认重置给接任的项目经理并出卡。返回出卡数；不提交。"""
    rest = [u for u in _managers(db, p) if u != leaving]
    if not rest:
        return 0
    signer = actor if actor in rest else rest[0]
    pending = db.scalars(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.status == "review")
                         .order_by(Deliverable.code)).all()
    n = 0
    for d in pending:
        old = db.scalar(select(Confirmation).where(Confirmation.project_id == p.id, Confirmation.kind == SIGNER_KIND,
                                                   Confirmation.deliverable_code == d.code,
                                                   Confirmation.status == "open"))
        if old is not None:                    # 连续换人：卡转给最新的签署人，不重复出
            old.created_by = signer
            continue
        db.add(Confirmation(project_id=p.id, kind=SIGNER_KIND, title=f"签署人已换人 · {d.code} 待你重新确认签署",
                            agent=SIGNER_AGENT, agent_code="", options=SIGNER_OPTIONS, recommendation="A",
                            reason="原签署人已不再担任项目经理，提交稿须由新签署人重新确认后再签署",
                            impact="确认前不能签署；已签署的交付件不受影响",
                            deliverable_code=d.code, created_by=signer))
        n += 1
    if pending:
        audit.record(db, actor=actor, action=SIGNER_ACTION, result="allowed", project_code=p.code,
                     target=leaving, to=signer, cards=n, pending=len(pending))
    return n


def sign_block(db: Session, p: Project, d: Deliverable) -> str | None:
    """签署前检查：签署人换人后的重新确认卡没处理完不能签。"""
    open_card = db.scalar(select(Confirmation.id).where(Confirmation.project_id == p.id,
                                                        Confirmation.kind == SIGNER_KIND,
                                                        Confirmation.deliverable_code == d.code,
                                                        Confirmation.status == "open").limit(1))
    return f"签署人已换人，先处理“{d.code} 待你重新确认签署”的确认卡再签署" if open_card else None


def _role(code: str) -> str:
    return PROJECT_ROLES.get(code, code)


def timeline_items(db: Session, p: Project, lower: datetime | None, upper: datetime | None,
                   names: dict[str, str]) -> list[dict[str, Any]]:
    """时间窗 [lower, upper) 内的成员事件，形状与审计条目一致（id 加前缀 m 区分来源）。"""
    q = select(MemberEvent).where(MemberEvent.project_id == p.id)
    if lower is not None:
        q = q.where(MemberEvent.at >= lower)
    if upper is not None:
        q = q.where(MemberEvent.at < upper)
    rows = list(db.scalars(q.order_by(MemberEvent.at.desc(), MemberEvent.id.desc())))
    users = {u for e in rows for u in (e.username, e.actor, e.to_user) if u} - set(names)
    if users:
        names = {**names, **{u.username: u.display_name for u in db.scalars(select(User).where(User.username.in_(users)))
                             if u.display_name}}
    out = []
    for e in rows:
        detail = {"member": names.get(e.username) or e.username}
        if e.from_role:
            detail["from_role"] = _role(e.from_role)
        if e.to_role:
            detail["to_role"] = _role(e.to_role)
        if e.to_user:
            detail["to_user"] = names.get(e.to_user) or e.to_user
        out.append({"id": f"m{e.id}", "at": e.at, "action": f"member.{e.kind}", "name": NAMES.get(e.kind, e.kind),
                    "actor": names.get(e.actor) or e.actor, "auto": False, "object": "", "detail": detail,
                    "rule": None, "marks": {"source": "human"}, "source": "member"})
    return out


def work(db: Session, p: Project, username: str) -> dict[str, Any] | None:
    """每人作业汇总；该用户既不是成员也没有成员事件（从没在本项目）返回 None。"""
    u = db.scalar(select(User).where(User.username == username))
    if u is None:
        return None
    m = db.get(ProjectMember, (p.id, u.id))
    events = db.scalars(select(MemberEvent).where(MemberEvent.project_id == p.id, MemberEvent.username == username)
                        .order_by(MemberEvent.at, MemberEvent.id)).all()
    if m is None and not events:
        return None
    interviews = db.scalar(select(func.count()).select_from(Meeting).where(
        Meeting.project_id == p.id, Meeting.kind == "onsite", Meeting.created_by == username)) or 0
    sections = db.scalar(select(func.count(func.distinct(SectionVersion.section_id)))
                         .join(DeliverableSection, DeliverableSection.id == SectionVersion.section_id)
                         .join(Deliverable, Deliverable.id == DeliverableSection.deliverable_id)
                         .where(Deliverable.project_id == p.id, SectionVersion.author == username)) or 0
    signs: dict[str, int] = {str(a): int(n) for a, n in db.execute(
        select(SignOff.action, func.count()).where(SignOff.project_id == p.id, SignOff.actor == username,
                                                   SignOff.action.in_(("sign", "return"))).group_by(SignOff.action))}
    return {"username": username, "display_name": u.display_name or username,
            "project_role": _role(m.project_role) if m else "", "active": m is not None,
            "counts": {"interviews": int(interviews), "sections": int(sections),
                       "signed": int(signs.get("sign", 0)), "returned": int(signs.get("return", 0))},
            "events": [{"kind": e.kind, "name": NAMES.get(e.kind, e.kind), "at": e.at, "from_role": _role(e.from_role),
                        "to_role": _role(e.to_role), "to_user": e.to_user, "actor": e.actor} for e in events]}


def team(db: Session, p: Project) -> list[dict[str, Any]]:
    """issue 1531（A231）：团队成员时间线，现有成员按加入先后在前，已离开（只有事件）的在后；since = 首条事件或加入时间。"""
    rows = db.execute(select(User.username, ProjectMember.added_at).join(ProjectMember, ProjectMember.user_id == User.id)
                      .where(ProjectMember.project_id == p.id).order_by(ProjectMember.added_at, User.username)).all()
    added = {str(u): at for u, at in rows}
    names = list(added) + [str(u) for u in db.scalars(
        select(MemberEvent.username).where(MemberEvent.project_id == p.id).group_by(MemberEvent.username)
        .order_by(func.min(MemberEvent.at))) if u not in added]
    out = []
    for u in names:
        w = work(db, p, u)
        if w is None:
            continue
        w["since"] = w["events"][0]["at"] if w["events"] else added.get(u)   # 加入时即记 join；早于 0109 的成员取加入时间
        out.append(w)
    return out


def delete_for_project(db: Session, pid: int) -> int:
    return db.execute(delete(MemberEvent).where(MemberEvent.project_id == pid)).rowcount or 0
