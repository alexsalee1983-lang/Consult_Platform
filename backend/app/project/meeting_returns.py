"""issue 1342（#1335 后续，54-v4 m1 / m1-post）：会后固定回流材料状态 + “请您确认”会上 / 会后打标。

1. 固定回流材料：清单与截止天数取产品配置 inputs.meeting_returns.<会议类型>（products/*.yaml，没配按 DEFAULT）。
   会议确认（项目经理确认回流）当天（北京时间）起 days 天为截止；还没确认的会没有截止。
   顾问在回流基线清单点“已回流”登记（可撤销），一行 = 已回流；未回流且过了截止 = 逾期：
   进项目经理“我的任务”（meeting_return，app/project/my_tasks.py），并经项目管理横线催收（pm_line.chase）
   冒泡到驾驶舱“客户”灯与主要问题（health5）。
2. 会上 / 会后打标：启动会“请您确认”清单默认按产品基线（kickoff_pack.AFTER），顾问可在会前改；
   只有改过的才落库（confirm_where）。开会时打“会后”的项自动记“待定”，进本会回收基线与离线确认表，会上不用再点。
   启动会一开就按开会时的打标生成，之后改打标没有意义，返回 409。
权限：项目成员（非成员 404，接口层）；审计只记会议编号、材料键 / 确认项键和结果，不记内容。
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..models import ConfirmWhere, Meeting, MeetingReturn, Project, User
from .export import TZ

WHERE = {"on": "会上", "after": "会后"}
DEFAULT: dict[str, dict[str, Any]] = {"kickoff": {"days": 4, "items": [
    {"key": "minutes_signed", "name": "会议纪要客户签认版", "who": "客户负责人", "chase": "签字", "to": "tab:min", "label": "纪要"},
    {"key": "sign_in", "name": "参会签到表", "who": "顾问", "chase": "资料", "to": "docs", "label": "交付管理"},
    {"key": "confirm_auth", "name": "范围与计划确认单 + 授权书签回", "who": "客户签字人", "chase": "签字",
     "to": "deliverables/D1", "label": "启动包"},
    {"key": "contacts", "name": "客户联系人表", "who": "客户接口人", "chase": "资料", "to": "settings?tab=team", "label": "通讯录"},
]}}


class ReturnError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


def config(project: Project, kind: str) -> tuple[int, list[dict]]:
    """(截止天数, 材料清单)；产品没配这类会议的回流材料时按 DEFAULT（同样没有 = 空）。"""
    from .d2pack import _product_inputs

    raw = (_product_inputs(project).get("meeting_returns") or {}).get(kind) or DEFAULT.get(kind) or {}
    items = [i for i in raw.get("items") or [] if isinstance(i, dict) and i.get("key") and i.get("name")]
    return int(raw.get("days") or 0), items


def due_of(m: Meeting, days: int) -> date | None:
    if m.status != "confirmed" or m.confirmed_at is None:
        return None
    return m.confirmed_at.astimezone(TZ).date() + timedelta(days=days)


def _returned(db: Session, m: Meeting) -> dict[str, MeetingReturn]:
    return {r.key: r for r in db.scalars(select(MeetingReturn).where(MeetingReturn.meeting_id == m.id))}


def rows(db: Session, project: Project, m: Meeting, today: date | None = None,
         done: dict[str, MeetingReturn] | None = None) -> list[dict]:
    today = today or date.today()
    days, items = config(project, m.kind)
    due = due_of(m, days)
    done = _returned(db, m) if done is None else done
    out = []
    for i in items:
        r = done.get(i["key"])
        state = "ok" if r else "late" if due and due < today else "wait"
        out.append({"key": i["key"], "name": i["name"], "who": i.get("who", ""), "to": i.get("to", ""),
                    "label": i.get("label", ""), "chase": i.get("chase", "资料"), "due": due.isoformat() if due else None,
                    "state": state, "returned_by": r.returned_by if r else "",
                    "returned_at": r.returned_at.isoformat() if r else None})
    return out


def set_returned(db: Session, user: User, project: Project, m: Meeting, key: str, returned: bool) -> list[dict]:
    if key not in {i["key"] for i in config(project, m.kind)[1]}:
        raise ReturnError(404, "回流材料不存在")
    row = _returned(db, m).get(key)
    if returned and row is None:
        db.add(MeetingReturn(meeting_id=m.id, key=key, returned_by=user.username, returned_at=utcnow()))
    elif not returned and row is not None:
        db.delete(row)
    audit.record(db, actor=user.username, action="meeting.return", result="allowed", project_code=project.code,
                 meeting=m.id, key=key, returned=returned)
    db.commit()
    return rows(db, project, m)


def _pending_bulk(db: Session, projects: list[Project], today: date) -> list[tuple[Project, dict]]:
    """多个项目一次查完（两条 SQL，my-tasks 不随项目数增长语句）。"""
    by_id = {p.id: p for p in projects}
    if not by_id:
        return []
    ms = list(db.scalars(select(Meeting).where(Meeting.project_id.in_(by_id), Meeting.status == "confirmed")
                         .order_by(Meeting.id)))
    done: dict[int, dict[str, MeetingReturn]] = {}
    if ms:
        for r in db.scalars(select(MeetingReturn).where(MeetingReturn.meeting_id.in_([m.id for m in ms]))):
            done.setdefault(r.meeting_id, {})[r.key] = r
    return [(by_id[m.project_id], {**r, "meeting": m.id, "meeting_kind": m.kind}) for m in ms
            for r in rows(db, by_id[m.project_id], m, today, done.get(m.id, {})) if r["state"] != "ok"]


def pending(db: Session, project: Project, today: date | None = None) -> list[dict]:
    """已确认的会还没回流的固定材料（催收用）；带截止日。列表接口（bulk.scope 内）全部项目一次取齐。"""
    from . import bulk

    today = today or date.today()
    got = bulk.rows(db, "meeting_returns_pending", project.id, lambda ids: bulk.group(_pending_bulk(
        db, list(db.scalars(select(Project).where(Project.id.in_(ids)))), today), lambda x: x[0].id))
    return [r for _, r in (got if got is not None else _pending_bulk(db, [project], today))]


def overdue(db: Session, projects: list[Project], today: date | None = None) -> list[tuple[Project, dict]]:
    return [(p, r) for p, r in _pending_bulk(db, projects, today or date.today()) if r["state"] == "late"]


# ---- 会上 / 会后打标 ----

def where_map(db: Session, project: Project, kind: str) -> dict[str, str]:
    return {w.key: w.where for w in db.scalars(select(ConfirmWhere).where(
        ConfirmWhere.project_id == project.id, ConfirmWhere.kind == kind))}


def set_where(db: Session, user: User, project: Project, kind: str, key: str, where: str, keys: set[str]) -> None:
    if where not in WHERE:
        raise ReturnError(422, "只能选会上或会后")
    if key not in keys:
        raise ReturnError(404, "确认项不存在")
    if db.scalar(select(Meeting.id).where(Meeting.project_id == project.id, Meeting.kind == kind)) is not None:
        raise ReturnError(409, "会议已经开了，会上 / 会后已按开会时的打标生成，请在会议页逐项处理")
    row = db.scalar(select(ConfirmWhere).where(ConfirmWhere.project_id == project.id, ConfirmWhere.kind == kind,
                                               ConfirmWhere.key == key))
    if row is None:
        db.add(ConfirmWhere(project_id=project.id, kind=kind, key=key, where=where, set_by=user.username,
                            set_at=utcnow()))
    else:
        row.where, row.set_by, row.set_at = where, user.username, utcnow()
    audit.record(db, actor=user.username, action="meeting.where", result="allowed", project_code=project.code,
                 kind=kind, key=key, where=where)
    db.commit()


def delete_for_project(db: Session, project_id: int) -> None:
    mids = select(Meeting.id).where(Meeting.project_id == project_id)
    db.execute(delete(MeetingReturn).where(MeetingReturn.meeting_id.in_(mids)))
    db.execute(delete(ConfirmWhere).where(ConfirmWhere.project_id == project_id))
