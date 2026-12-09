"""需求页后端（五期 A73）：变更单落库与项目经理确认、决定记录、修订指令四路汇总。

- 变更单：四期 A40 会上勾选 / 会议纪要回填起草的合同外需求落库（同一条未处理的不重复落库），只有本项目项目经理能处理：
  confirm 确认（涉及费用或合同条款的先到“待补充协议”，否则直接转定制项）/ agreement_signed 补充协议已签（转定制项）/
  reject 不通过。转成的定制项 source=change，经项目经理确认即生效（结构类同样），并按上游变更标下游章“需更新”。
  五期 A81：变更单带工期周数的，转生效时累加到项目总周数并调 stages.plan_writeback（D1 周期 + 已生效变更单周数）。
- 决定记录（只读汇总，不另建表）：交付件签署、已处理的确认卡（平台运维类卡除外）、项目经理处理过的变更单；
  每条标是否项目经理所定。
- 修订指令（只读汇总）：签署人退回（SignOff return，之后重新提交或签署即关闭）、客户意见卡、上游变更（章标“需更新”）、
  顾问对话改稿建议卡，四路一张清单；勘误卡（已签署件引用条目下线）按“上游变更”归类，带来源卡编号。
- 结项核对（closeout.checklist 调 closeout_blockers）：未处理的变更单（待确认、待补充协议）与未落实的修订指令未清不能结项。
审计只记编号、状态、计数和长度，不记需求、意见原文。
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import allowed, audit
from ..core.db import utcnow
from ..core.permissions import PROJECT_MANAGER, membership
from ..models import ChangeOrder, Confirmation, Customization, Deliverable, Project, SignOff, User
from ..services import guard
from . import comments, confirmations, customizations, loops

STATUS_NAMES = {"draft": "待项目经理确认", "agreement": "已确认，待补充协议", "effective": "已转定制项",
                "rejected": "未通过"}
OPEN = ("draft", "agreement")
DECISIONS = ("confirm", "agreement_signed", "reject")
MAX_COMMENT = 500
ROUTES = {"return": "签署人退回", "feedback": "客户意见", "upstream": "上游变更", "chat": "顾问对话"}


class RequirementError(Exception):
    def __init__(self, status: int, detail: object) -> None:
        super().__init__(str(detail))
        self.status, self.detail = status, detail


# ---- 变更单 ----

def save_change_orders(db: Session, user: User, project: Project, orders: list[dict], source: str) -> None:
    """把回填起草的变更单落库，给每条补上 id 与状态。同一需求未处理的已在库里则复用。不提交。"""
    existing = {o.request: o for o in db.scalars(select(ChangeOrder).where(
        ChangeOrder.project_id == project.id, ChangeOrder.status.in_(OPEN)))}
    for o in orders:
        row = existing.get(o["request"])
        if row is None:
            row = ChangeOrder(project_id=project.id, request=o["request"], affects=list(o["affects"]), weeks=o["weeks"],
                              commercial=bool(o["commercial"]), source=source, status="draft",
                              created_by=user.username)
            db.add(row)
            db.flush()
            existing[row.request] = row
            audit.record(db, actor=user.username, action="change_order.create", result="allowed",
                         project_code=project.code, change_order=row.id, affects=row.affects,
                         commercial=row.commercial, length=len(row.request))
        o["id"], o["status"] = row.id, row.status


def list_change_orders(db: Session, project: Project) -> list[ChangeOrder]:
    return list(db.scalars(select(ChangeOrder).where(ChangeOrder.project_id == project.id)
                           .order_by(ChangeOrder.id.desc())))


def get_change_order(db: Session, project: Project, oid: int) -> ChangeOrder | None:
    o = db.get(ChangeOrder, oid)
    return o if o is not None and o.project_id == project.id else None


def _is_manager(db: Session, project: Project, user: User) -> bool:
    m = membership(db, project.id, user.id)
    return m is not None and m.project_role == PROJECT_MANAGER


DECIDE_STATES = {"confirm": ("draft",), "agreement_signed": ("agreement",), "reject": OPEN}
NOT_MANAGER = "变更单只有本项目项目经理能确认"


def decide_blocked(db: Session, project: Project, user: User) -> str | None:
    """六期 F1：处理变更单的角色校验，decide 与 allowed_actions 共用。"""
    return allowed.not_manager(db, project, user, NOT_MANAGER)


def change_order_actions(o: ChangeOrder, blocked: str | None) -> dict:
    return allowed.pack({a: blocked for a, states in DECIDE_STATES.items() if o.status in states})


def _to_customization(db: Session, user: User, project: Project, o: ChangeOrder) -> Customization:
    codes = {d.code for d in project.deliverables}
    p = customizations.classify(o.request, codes)
    if not p.deliverable and len(o.affects) == 1:
        p = replace(p, deliverable=o.affects[0])
    item = customizations._new(db, user, project, p, "change")
    if item.status == "proposed":                    # 项目经理已确认，直接生效
        customizations._activate(item, user.username)
        customizations._upstream(db, project, item)
    customizations._record(db, user, project, "customization.create", item)
    return item


def decide(db: Session, user: User, project: Project, o: ChangeOrder, decision: str, comment: str = "") -> ChangeOrder:
    action = "change_order.decide"
    comment = (comment or "").strip()
    if decision not in DECISIONS:
        raise RequirementError(422, "处理方式只能是确认、补充协议已签或不通过")
    if len(comment) > MAX_COMMENT:
        raise RequirementError(422, f"意见不超过 {MAX_COMMENT} 字")
    if why := decide_blocked(db, project, user):
        audit.record(db, actor=user.username, action=action, result="denied", project_code=project.code,
                     change_order=o.id, reason="not_manager")
        db.commit()
        raise RequirementError(403, why)
    if o.status not in DECIDE_STATES[decision]:
        raise RequirementError(409, f"这张变更单{STATUS_NAMES[o.status]}，不能这样处理")
    if comment and guard.check(comment).blocked:
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=project.code,
                     change_order=o.id, reason="guard")
        db.commit()
        raise RequirementError(422, "意见命中机密级检测，没有保存")
    if decision == "reject":
        o.status = "rejected"
    elif decision == "confirm" and o.commercial:
        o.status = "agreement"
    else:
        o.customization_id = _to_customization(db, user, project, o).id
        o.status = "effective"
        if o.weeks:                                  # 五期 A81：加了工期的变更生效，累加总周数并按 D1 回写计划
            project.total_weeks = (project.total_weeks or 0) + o.weeks
    o.comment = comment or o.comment
    o.decided_by, o.decided_at = user.username, utcnow()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 change_order=o.id, decision=decision, status=o.status, customization=o.customization_id,
                 comment_length=len(comment))
    db.commit()
    if o.status == "effective" and o.weeks:
        from . import stages                         # stages 依赖链长，延迟导入
        stages.plan_writeback(db, project, user.username)
    db.refresh(o)
    return o


def change_order_out(o: ChangeOrder) -> dict:
    return {"id": o.id, "code": f"CO-{o.id}", "request": o.request, "affects": o.affects, "weeks": o.weeks,
            "commercial": o.commercial, "source": o.source, "status": o.status, "status_name": STATUS_NAMES[o.status],
            "comment": o.comment, "customization_id": o.customization_id, "created_by": o.created_by,
            "created_at": o.created_at, "decided_by": o.decided_by, "decided_at": o.decided_at}


def delete_for_project(db: Session, project_id: int) -> int:
    from sqlalchemy import delete
    return db.execute(delete(ChangeOrder).where(ChangeOrder.project_id == project_id)).rowcount or 0


# ---- 决定记录 ----

_NOT_DECISIONS = (*loops.PLATFORM_KINDS, confirmations.FEEDBACK_KIND, comments.SUGGEST_KIND, comments.OFFLINE_KIND)


def decisions(db: Session, project: Project) -> list[dict]:
    pms = set(loops.managers(db, project))
    codes = {d.id: d.code for d in project.deliverables}
    out: list[dict] = []
    for s in db.scalars(select(SignOff).where(SignOff.project_id == project.id, SignOff.action == "sign")):
        code = codes.get(s.deliverable_id, "")
        out.append({"source": "sign", "ref": f"sign:{s.id}", "title": f"签署 {code}（v{s.revision}）",
                    "result": "范围固定（D1 范围确认单已签）" if code == "D1" else "已签署", "deliverable": code,
                    "section": None, "decided_by": s.actor, "decided_at": s.created_at, "by_manager": s.actor in pms})
    for c in db.scalars(select(Confirmation).where(Confirmation.project_id == project.id,
                                                   Confirmation.status == "resolved",
                                                   Confirmation.kind.not_in(_NOT_DECISIONS))):
        out.append({"source": "card", "ref": f"confirmation:{c.id}", "title": c.title, "result": c.resolution,
                    "deliverable": c.deliverable_code, "section": c.section_seq, "decided_by": c.resolved_by,
                    "decided_at": c.resolved_at or c.created_at, "by_manager": c.resolved_by in pms})
    for o in db.scalars(select(ChangeOrder).where(ChangeOrder.project_id == project.id,
                                                  ChangeOrder.status != "draft")):
        result = "项目经理不通过" if o.status == "rejected" else f"项目经理确认：{STATUS_NAMES[o.status]}"
        out.append({"source": "change_order", "ref": f"change_order:{o.id}", "title": f"变更单 CO-{o.id}：{o.request}",
                    "result": result, "deliverable": "、".join(o.affects), "section": None, "decided_by": o.decided_by,
                    "decided_at": o.decided_at or o.created_at, "by_manager": o.decided_by in pms})
    out.sort(key=lambda i: _ts(i["decided_at"]), reverse=True)
    return out


def _ts(t: datetime) -> float:
    return t.timestamp() if t.tzinfo else t.replace(tzinfo=utcnow().tzinfo).timestamp()


# ---- 修订指令 ----

def revision_instructions(db: Session, project: Project) -> dict:
    by_id: dict[int, Deliverable] = {d.id: d for d in project.deliverables}
    items: list[dict] = []
    later: dict[int, list[SignOff]] = {}
    signoffs = list(db.scalars(select(SignOff).where(SignOff.project_id == project.id).order_by(SignOff.id)))
    for s in signoffs:
        later.setdefault(s.deliverable_id, []).append(s)
    for s in signoffs:
        if s.action != "return":
            continue
        closed = any(x.id > s.id and x.action in ("submit", "sign") for x in later[s.deliverable_id])
        d = by_id.get(s.deliverable_id)
        items.append(_item("return", f"sign_off:{s.id}", d.code if d else "", None, s.comment, not closed,
                           s.actor, s.created_at))
    for kind, route in ((confirmations.FEEDBACK_KIND, "feedback"), (comments.SUGGEST_KIND, "chat")):
        for c in db.scalars(select(Confirmation).where(Confirmation.project_id == project.id, Confirmation.kind == kind)):
            items.append(_item(route, f"confirmation:{c.id}", c.deliverable_code, c.section_seq, c.reason,
                               c.status == "open", c.created_by, c.created_at, result=c.resolution))
    for c in db.scalars(select(Confirmation).where(Confirmation.project_id == project.id,
                                                   Confirmation.kind == loops.ERRATA)):
        items.append(_item("upstream", f"confirmation:{c.id}", c.deliverable_code, c.section_seq, c.reason,
                           c.status == "open", c.created_by, c.created_at, result=c.resolution, title=c.title,
                           source_card=c.id))
    for d in project.deliverables:
        for sec in d.sections:
            if sec.stale_reason:
                items.append(_item("upstream", f"section:{sec.id}", d.code, sec.seq, sec.stale_reason, True,
                                   "platform", sec.stale_at or sec.updated_at, title=sec.title))
    items.sort(key=lambda i: (not i["open"], -_ts(i["created_at"])))
    counts = {r: sum(1 for i in items if i["route"] == r and i["open"]) for r in ROUTES}
    return {"items": items, "counts": counts, "open": sum(counts.values())}


def _item(route: str, ref: str, dcode: str, seq: int | None, text: str, is_open: bool, by: str, at: datetime,
          result: str = "", title: str = "", source_card: int | None = None) -> dict:
    return {"source_card": source_card, "route": route, "route_name": ROUTES[route], "ref": ref, "deliverable": dcode, "section": seq,
            "section_title": title, "text": text, "open": is_open, "result": result, "created_by": by,
            "created_at": at}


# ---- 结项核对 ----

def closeout_blockers(db: Session, project: Project) -> dict:
    """结项前须清的需求侧事项：未处理的变更单、未落实的修订指令（清单）。"""
    orders = [change_order_out(o) for o in list_change_orders(db, project) if o.status in OPEN]
    revisions = [i for i in revision_instructions(db, project)["items"] if i["open"]]
    return {"open_change_orders": orders, "open_revisions": revisions}
