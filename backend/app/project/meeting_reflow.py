"""六期 A222（#1520）：会议条目速记标签与回流一键分发底座（总成 v3.2 5.6；工序 v2 5.4、九节、13.5 第 2、3、9 条）。

1. 速记标签（TAGS，可多选，与 A～G 类别正交）：客户意见 / 决定 / 行动项 / 风险 / 敏感措辞；会开着或会后、回流提交前都能改。
2. 回流预览：每条打了标签或去向的条目给出默认去向（default_dest，程序规则）；顾问在预览里可改去向（dest）。
   reflow.suggest 只作建议（#1492 合并后由前端另取，这里不调用）。去向 DESTS（收发键或中文名，A228 前端用中文名）：项目全景（dest_ref = 字段键）/
   回收台账（dest_ref = 资料清单编号）/ 我的任务（行动项，owner、due_on）/ 变更登记册 / 项目口径 / 离线确认表；
   只记入纪要（minutes，预览里显式改的）；空 = 未定、按规则。“记为变更”（as_change）与去向并存，另登记一条变更。
3. 一键提交：单事务分发（任一条失败整体回滚，返回原因）；提交后只能追加更正（meetings.correct）。
   会上已确认（确认 / 改为…）的条目进全景记“已确认”，会上记录进全景记“待核”。
   全景字段改了的，按段落溯源 sources["facts"] 把引用它的已写段落标“需更新”（REASON），
   “我的任务”按受影响文件给文件负责人一张汇总卡（reflow_stale，app/project/my_tasks.py），不逐段建。
4. 严格保护项目：条目只收占位符写法（cards.placeholder_problems），打标、提交时都查；两档都过机密级检测。
权限：项目成员（非成员 404，接口层）；审计只记会议编号、条数、去向计数、长度，不记条目原文（红线 4）。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..core.errors import ServiceError
from ..models import (ChangeOrder, Deliverable, DeliverableSection, MaterialReceipt, Meeting, MeetingItem, Project,
                      ProjectMember, ProjectTerm, SectionVersion, User)
from ..services import guard

TAGS = {"opinion": "客户意见", "decision": "决定", "action": "行动项", "risk": "风险", "sensitive": "敏感措辞"}
DESTS = {"facts": "项目全景", "ledger": "回收台账", "task": "我的任务", "change": "变更登记册", "voice": "项目口径",
         "offline": "离线确认表", "minutes": "只记入纪要"}
MINUTES = "minutes"                       # 顾问在预览里改成“只记入纪要”：显式不分发（空 = 还没定，按规则给默认）
DISP = {"confirm": "确认", "change": "改为", "pending": "待定"}     # A228 前端“记为”列；记为变更优先
RISK_FACT = "risks.risks"                 # 风险默认进全景“风险假设 · 已知风险”
REASON = "会议回流"                        # 段落“需更新”原因（stale_reason），我的任务汇总卡按它取
ACTION = "meeting.reflow"


class ReflowError(ServiceError):
    pass


def tags_of(i: MeetingItem) -> list[str]:
    return [t for t in (i.tag or "").split(",") if t]


def norm_tags(tags: list[str]) -> list[str]:
    """标签收键或中文名（A228 前端按中文名发），统一成键；未知的 422。"""
    names = {v: k for k, v in TAGS.items()}
    out = [names.get(t, t) for t in tags]
    if bad := [t for t in out if t not in TAGS]:
        raise ReflowError(422, f"速记标签只能是{'、'.join(TAGS.values())}（收到 {len(bad)} 个未知标签）")
    return list(dict.fromkeys(out))


def norm_dest(dest: str | None) -> str:
    """去向收键或中文名，统一成键；空 = 未定。"""
    d = (dest or "").strip()
    return {v: k for k, v in DESTS.items()}.get(d, d)


def text_of(i: MeetingItem) -> str:
    from .meetings import CORRECTION, NOTE, _final

    return (i.value if i.category in (NOTE, CORRECTION) else _final(i)) or ""


def default_dest(i: MeetingItem) -> str:
    """程序规则：显式去向优先；会上待定的进离线确认表；再按标签（行动项 > 敏感措辞 / 客户意见 > 风险 > 决定）。"""
    if i.dest:
        return i.dest
    tags = set(tags_of(i))
    if i.result == "pending" and tags:
        return "offline"
    if "action" in tags:
        return "task"
    if tags & {"sensitive", "opinion"}:
        return "voice"
    if "risk" in tags:
        return "facts"
    return "facts" if "decision" in tags and i.dest_ref else ""


def _ref(i: MeetingItem, dest: str) -> str:
    return i.dest_ref or (RISK_FACT if dest == "facts" and "risk" in tags_of(i) else "")


def _in_scope(i: MeetingItem) -> bool:
    from .meetings import CORRECTION

    return i.category != CORRECTION and bool(i.tag or i.dest or i.as_change)


def check_text(project: Project, text: str) -> None:
    """严格保护项目只收占位符写法；两档都不收机密级（红线 3、5）。"""
    from . import cards

    if text and guard.check(text).blocked:
        raise ReflowError(422, "条目命中机密级检测（勿填口令、密钥、IP 规划、个人信息样本）")
    if text and project.tier == "strict" and (bad := cards.placeholder_problems(text)):
        raise ReflowError(422, f"严格保护项目的会议条目只能用占位符写法（命中：{'、'.join(bad)}）")


def _is_member(db: Session, project: Project, username: str) -> bool:
    return db.scalar(select(ProjectMember.user_id).join(User, User.id == ProjectMember.user_id).where(
        ProjectMember.project_id == project.id, User.username == username)) is not None


def item_extra(i: MeetingItem) -> dict[str, Any]:
    """tags / dest 给中文名（A228 前端直接显示与比较），tag_keys / dest_key 给键。"""
    return {"tags": [TAGS[t] for t in tags_of(i) if t in TAGS], "tag_keys": tags_of(i),
            "dest": DESTS.get(i.dest, ""), "dest_key": i.dest, "dest_ref": i.dest_ref, "as_change": bool(i.as_change),
            "owner": i.owner, "due_on": i.due_on.isoformat() if i.due_on else None,
            "done_at": i.done_at.isoformat() if i.done_at else None}


def _validate_dest(project: Project, i: MeetingItem, dest: str, ref: str) -> None:
    from . import facts, materials, meetings

    if dest and dest not in DESTS:
        raise ReflowError(422, "去向只能是" + "、".join(DESTS.values()))
    if dest == "facts":
        f = facts.field_of(project, ref or RISK_FACT)
        if f is None:
            raise ReflowError(422, "全景里没有这个字段")
        if f.readonly:
            raise ReflowError(422, facts.READONLY + "（请勾“记为变更”）")
    if dest == "ledger" and ref not in {x.code for x in materials.items(project)}:
        raise ReflowError(422, "资料清单里没有这一项")
    if dest == "offline" and i.category in (meetings.NOTE, meetings.CORRECTION):
        raise ReflowError(422, "会上记录不进离线确认表，请改为其他去向")


def set_tag(db: Session, user: User, project: Project, m: Meeting, iid: int, changes: dict[str, Any]) -> MeetingItem:
    """改速记标签、去向、记为变更、行动项负责人与截止；changes 里没给的键保持原值（A228 只发 as_change 不清标签）。"""
    from .meetings import CORRECTION

    i = db.get(MeetingItem, iid)
    if i is None or i.meeting_id != m.id or i.category == CORRECTION:
        raise ReflowError(404, "条目不存在")
    if m.reflowed_at is not None:
        raise ReflowError(409, "这次会议已回流，只能追加更正")
    tags = norm_tags(changes["tags"] or []) if "tags" in changes else tags_of(i)
    dest = norm_dest(changes["dest"]) if "dest" in changes else i.dest
    dest_ref = (changes.get("dest_ref") or "").strip() if "dest_ref" in changes else i.dest_ref
    as_change = bool(changes["as_change"]) if "as_change" in changes else bool(i.as_change)
    owner = (changes.get("owner") or "").strip() if "owner" in changes else i.owner
    due_on: date | None = changes["due_on"] if "due_on" in changes else i.due_on
    _validate_dest(project, i, dest, dest_ref)
    if dest_ref and not dest:
        _validate_dest(project, i, "facts", dest_ref)          # 只给了字段键：按全景字段核对
    if owner and "owner" in changes and not _is_member(db, project, owner):
        raise ReflowError(422, "行动项负责人须是项目成员")
    if tags or dest or as_change:
        check_text(project, text_of(i))
    i.tag = ",".join(dict.fromkeys(tags))
    i.dest, i.dest_ref, i.as_change, i.owner, i.due_on = dest, dest_ref[:60], bool(as_change), owner, due_on
    audit.record(db, actor=user.username, action="meeting.tag", result="allowed", project_code=project.code,
                 meeting=m.id, item=i.id, category=i.category, tags=tags_of(i), dest=dest, as_change=bool(as_change))
    db.commit()
    db.refresh(i)
    return i


def preview(db: Session, project: Project, m: Meeting) -> dict[str, Any]:
    from .meetings import CATEGORIES, items

    from .meetings import NOTE

    rows, ui = [], []
    for i in items(db, m):
        if not _in_scope(i):
            continue
        dest = default_dest(i)
        note = i.category == NOTE
        ui.append({"id": i.id, "text": i.value if note else i.label,
                   "value": "" if note or i.result == "confirm" else (i.value or ""),
                   "category": "" if note else i.category, "category_name": "" if note else CATEGORIES.get(i.category, ""),
                   "disp": "记为变更" if i.as_change else ("" if note else DISP.get(i.result, "")),
                   "tags": [TAGS[t] for t in tags_of(i) if t in TAGS], "dest": DESTS.get(dest, DESTS[MINUTES])})
        rows.append({"id": i.id, "category": i.category, "category_name": CATEGORIES.get(i.category, "会上记录"),
                     "label": i.label, "text": text_of(i), "result": i.result, "tags": tags_of(i),
                     "tag_names": [TAGS[t] for t in tags_of(i)], "dest": dest, "dest_name": DESTS.get(dest, "只进纪要"),
                     "dest_ref": _ref(i, dest), "as_change": bool(i.as_change), "owner": i.owner,
                     "due_on": i.due_on.isoformat() if i.due_on else None, "suggested_dest": None})
    return {"meeting": m.id, "committed": m.reflowed_at is not None, "reflowed_by": m.reflowed_by,
            "reflowed_at": m.reflowed_at.isoformat() if m.reflowed_at else None, "items": rows,
            "rows": ui, "submitted_at": m.reflowed_at.isoformat() if m.reflowed_at else "",   # A228 前端回流预览
            "tags": TAGS, "dests": DESTS}


# ---- 分发（单事务，不提交；commit() 统一提交或回滚） ----

def _to_facts(db: Session, user: User, project: Project, m: Meeting, i: MeetingItem, key: str, text: str) -> str:
    from . import facts
    from .meetings import KINDS

    f = facts.field_of(project, key)
    if f is None or f.readonly:
        raise ReflowError(422, "全景字段不存在或只读（请勾“记为变更”）")
    row = facts.rows(db, project).get(key)
    old = (row.value or "") if row is not None and row.active else ""
    value = f"{old}\n{text}" if old and f.dimension == "risks" and text not in old else (old if text in old else text)
    if len(value) > facts.MAX_VALUE:
        raise ReflowError(422, f"全景字段每项不超过 {facts.MAX_VALUE} 字")
    status = "confirmed" if i.result in ("confirm", "change") else "pending"
    facts._write(db, user, project, f, row, value, status, "meeting", f"{KINDS.get(m.kind, '会议')}条目 #{i.id}")
    return key


def _to_ledger(db: Session, user: User, project: Project, i: MeetingItem) -> None:
    from . import materials

    if i.dest_ref not in {x.code for x in materials.items(project)}:
        raise ReflowError(422, "资料清单里没有这一项")
    rec = db.scalar(select(MaterialReceipt).where(MaterialReceipt.project_id == project.id,
                                                  MaterialReceipt.item_code == i.dest_ref))
    if rec is None:
        rec = MaterialReceipt(project_id=project.id, item_code=i.dest_ref, status="missing")
        db.add(rec)
    if i.due_on is not None:
        rec.due_on = i.due_on
    rec.updated_by = user.username


def _to_change(db: Session, user: User, project: Project, m: Meeting, text: str) -> None:
    from . import requirements
    from .meetings import KINDS

    text = text.strip()[:requirements.MAX_REQUEST]
    if not text:
        raise ReflowError(422, "记为变更的条目内容为空")
    if db.scalars(select(ChangeOrder.id).where(ChangeOrder.project_id == project.id, ChangeOrder.request == text,
                                               ChangeOrder.status.in_(requirements.OPEN))).first() is not None:
        return
    db.add(ChangeOrder(project_id=project.id, request=text, affects=[], weeks=None, commercial=False,
                       source=requirements.REGISTER_SOURCE, status="draft", created_by=user.username, kind="scope",
                       origin=f"{KINDS.get(m.kind, '会议')}回流"[:requirements.MAX_ORIGIN], days=None, verdict=""))


def _to_voice(db: Session, user: User, project: Project, i: MeetingItem, text: str) -> None:
    from . import voice

    kind = "avoid" if "sensitive" in tags_of(i) else "opinion"
    if db.scalar(select(ProjectTerm.id).where(ProjectTerm.project_id == project.id, ProjectTerm.kind == kind,
                                              ProjectTerm.name == text.strip())) is not None:
        return
    try:
        voice.add(db, user, project, kind, text, source="会议")
    except voice.VoiceError as e:
        raise ReflowError(e.status, f"项目口径：{e.message}") from e


def _mark_stale(db: Session, project: Project, keys: set[str]) -> int:
    from . import loops

    if not keys:
        return 0
    targets: list[tuple[str | None, int | None]] = []
    q = (select(Deliverable.code, DeliverableSection.seq, SectionVersion.sources)
         .join(DeliverableSection, DeliverableSection.deliverable_id == Deliverable.id)
         .join(SectionVersion, (SectionVersion.section_id == DeliverableSection.id)
               & (SectionVersion.version == DeliverableSection.current_version))
         .where(Deliverable.project_id == project.id, DeliverableSection.current_version > 0))
    for dcode, seq, sources in db.execute(q):
        used = (sources or {}).get("facts") if isinstance(sources, dict) else None
        if isinstance(used, dict) and keys & set(used):
            targets.append((dcode, seq))
    return loops.on_upstream_change(db, project, REASON, targets) if targets else 0


def _apply_overrides(rows: list[MeetingItem], overrides: list[dict[str, Any]] | None) -> None:
    """预览里改过的去向（键或中文名）；只认本场在回流范围内的条目，其余忽略；未知去向 422。"""
    by_id = {i.id: i for i in rows}
    for o in overrides or []:
        i = by_id.get(o.get("id"))                                     # type: ignore[arg-type]
        if i is None or "dest" not in o:
            continue
        dest = norm_dest(o["dest"]) or MINUTES
        if dest not in DESTS:
            raise ReflowError(422, "去向只能是" + "、".join(DESTS.values()))
        if dest != default_dest(i):
            i.dest = dest


def commit(db: Session, user: User, project: Project, m: Meeting,
           overrides: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    from .meetings import items

    if m.reflowed_at is not None:
        raise ReflowError(409, "这次会议已回流，只能追加更正")
    rows = [i for i in items(db, m) if _in_scope(i)]
    if drafts := sum(1 for i in rows if i.draft):
        raise ReflowError(409, f"还有 {drafts} 项是纪要预填、待核对，逐项核对后再提交回流")
    counts = {k: 0 for k in DESTS}
    changed: set[str] = set()
    try:
        _apply_overrides(rows, overrides)
        for i in rows:
            text = text_of(i).strip()
            check_text(project, text)
            dest = default_dest(i)
            _validate_dest(project, i, dest, _ref(i, dest))
            if not text and (i.as_change or dest not in ("", "offline", MINUTES)):
                raise ReflowError(422, f"条目“{i.label}”内容为空，补上或改去向后再提交")
            if dest == "facts":
                changed.add(_to_facts(db, user, project, m, i, _ref(i, dest), text))
            elif dest == "ledger":
                _to_ledger(db, user, project, i)
            elif dest == "task":
                i.owner = i.owner or user.username
            elif dest == "change":
                _to_change(db, user, project, m, text)
            elif dest == "voice":
                _to_voice(db, user, project, i, text)
            elif dest == "offline" and not i.result:
                i.result = "pending"
            if dest:
                counts[dest] += 1
            if i.as_change and dest != "change":
                _to_change(db, user, project, m, text)
                counts["change"] += 1
            i.dest = dest
        db.flush()
        stale = _mark_stale(db, project, changed)
        m.reflowed_by, m.reflowed_at = user.username, utcnow()
        audit.record(db, actor=user.username, action=ACTION, result="allowed", project_code=project.code,
                     meeting=m.id, items=len(rows), counts={k: v for k, v in counts.items() if v},
                     facts=sorted(changed), stale_sections=stale, length=sum(len(text_of(i)) for i in rows))
        db.commit()
    except ReflowError as e:
        db.rollback()
        audit.record(db, actor=user.username, action=ACTION, result="denied", project_code=project.code,
                     meeting=m.id, reason=f"http_{e.status}")
        db.commit()
        raise
    db.refresh(m)
    return {**preview(db, project, m), "counts": counts, "stale_sections": stale}


def done(db: Session, user: User, project: Project, m: Meeting, iid: int, on: bool = True) -> MeetingItem:
    """行动项标完成（项目成员；我的任务卡随之收起）。"""
    i = db.get(MeetingItem, iid)
    if i is None or i.meeting_id != m.id or default_dest(i) != "task":
        raise ReflowError(404, "行动项不存在")
    i.done_at = utcnow() if on else None
    audit.record(db, actor=user.username, action="meeting.action_done", result="allowed", project_code=project.code,
                 meeting=m.id, item=i.id, done=on)
    db.commit()
    db.refresh(i)
    return i


# ---- 我的任务（app/project/my_tasks.py 的来源注册表调用） ----

def open_actions(db: Session, pids: set[int]) -> list[tuple[Meeting, MeetingItem]]:
    """已回流的会里未完成的行动项。"""
    if not pids:
        return []
    return [(m, i) for m, i in db.execute(
        select(Meeting, MeetingItem).join(MeetingItem, MeetingItem.meeting_id == Meeting.id)
        .where(Meeting.project_id.in_(pids), Meeting.reflowed_at.is_not(None), MeetingItem.dest == "task",
               MeetingItem.done_at.is_(None)).order_by(MeetingItem.id)).tuples()]


def unreflowed(db: Session, pids: set[int]) -> list[Meeting]:
    """已确认、有打标条目、还没提交回流的会。"""
    if not pids:
        return []
    from .meetings import CORRECTION

    has = (select(MeetingItem.id).where(MeetingItem.meeting_id == Meeting.id, MeetingItem.category != CORRECTION,
                                        (MeetingItem.tag != "") | (MeetingItem.dest != "")
                                        | MeetingItem.as_change.is_(True)).exists())
    return list(db.scalars(select(Meeting).where(Meeting.project_id.in_(pids), Meeting.status == "confirmed",
                                                 Meeting.reflowed_at.is_(None), has).order_by(Meeting.id)))


def stale_files(db: Session, pids: set[int]) -> list[tuple[Deliverable, int]]:
    """会议回流后有段落“需更新”的文件（一件一行，带段数）。"""
    if not pids:
        return []
    got: dict[int, tuple[Deliverable, int]] = {}
    for d, _s in db.execute(select(Deliverable, DeliverableSection)
                           .join(DeliverableSection, DeliverableSection.deliverable_id == Deliverable.id)
                           .where(Deliverable.project_id.in_(pids), DeliverableSection.stale_reason == REASON)).tuples():
        got[d.id] = (d, got[d.id][1] + 1 if d.id in got else 1)
    return list(got.values())


def file_owner(db: Session, d: Deliverable) -> str:
    """文件负责人：最近写这份文件的项目成员；没有则空（由项目经理接）。"""
    if d.updated_by and db.scalar(select(ProjectMember.user_id).join(User, User.id == ProjectMember.user_id).where(
            ProjectMember.project_id == d.project_id, User.username == d.updated_by)) is not None:
        return d.updated_by
    return ""
