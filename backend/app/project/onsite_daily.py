"""六期 A130：会后离线确认表（示意 54 v4 `m1-offline`；总成 v2 第 221 条）。无新表、无迁移。

驻场日报（daily、issue 1345 发项目组）#1647 下线：界面 #1595 已去掉，还缺的资料改看回收台账（GET /materials），
到货进度看 GET /collect/summary 的 arrival；project_notices 旧推送记录只在删项目时清理（delete_for_project）。

会后离线确认表（offline_*）：只含已确认会议里会上标“待定”的项（会前打“会后确认”的项在会上也落为待定）。
- 导出：复用 A107 交给客户的 Excel 版式（client_excel.build，kind=confirm，包号 MT-<会议号>），每项一行、下拉
  “确认 / 按备注修改 / 仍待定”；严格保护建议值不导出，用占位符。
- 导入：client_excel.read_back 按隐藏编号逐项对上、整份过机密级检测；只返回逐项建议（按建议确认 / 按回填 / 仍待定），
  不落库，顾问逐项核对后再应用。严格保护不收客户回填原文：备注一律丢弃，也不能“按回填”。
- 应用：已确认的会议只读（A167），每项经 meetings.correct() 追加一条更正（挂在该项上，过机密级检测）；
  追加过更正的待定项即视为已处理，不再进离线确认表。
审计只记会议号、条数、计数和哈希，不记建议值、回填和备注原文。
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy.orm import Session

from ..core import audit
from ..services import guard
from ..models import Meeting, MeetingItem, Project, ProjectNotice, User
from . import client_excel, template_kinds
from . import meetings as mt
from ..core.errors import ServiceError

CHOICES = {"confirm": "确认", "follow": "按备注修改", "pending": "仍待定"}
CHOICE_OF = {v: k for k, v in CHOICES.items()}
STRICT_HINT = "建议：【严格保护占位符，现场对照工作文件】"
MAX_DECISIONS = 200


class OfflineError(ServiceError, ValueError):
    pass


def _day(v: date | datetime | None) -> date | None:
    if v is None:
        return None
    return v.date() if isinstance(v, datetime) else v


# ---------- 待定项 ----------

def pending_items(db: Session, project: Project) -> list[tuple[Meeting, MeetingItem]]:
    """已确认会议里仍待定、还没追加过更正的项（离线确认表的条目来源）。"""
    ms = [m for m in mt.list_meetings(db, project) if m.kind != "onsite" and m.status == "confirmed"]
    out: list[tuple[Meeting, MeetingItem]] = []
    for m in ms:
        rows = mt.items(db, m)
        fixed = {r.source for r in rows if r.category == mt.CORRECTION}
        out += [(m, r) for r in rows if r.category != mt.CORRECTION and r.result == "pending" and str(r.id) not in fixed]
    return out


def delete_for_project(db: Session, project_id: int) -> int:
    from sqlalchemy import delete

    return db.execute(delete(ProjectNotice).where(ProjectNotice.project_id == project_id)).rowcount or 0


# ---------- 会后离线确认表 ----------

def _confirmed(m: Meeting) -> None:
    if m.kind == "onsite":
        raise OfflineError(409, "现场访谈记录没有离线确认表")
    if m.status != "confirmed":
        raise OfflineError(409, "会议回流确认后才出离线确认表；会上还能直接点选")


def _rows(db: Session, project: Project, m: Meeting) -> list[MeetingItem]:
    _confirmed(m)
    return [r for mm, r in pending_items(db, project) if mm.id == m.id]


def _code(r: MeetingItem) -> str:
    return f"C-{r.id}"


def _strict(project: Project) -> bool:
    return project.tier == "strict"


def excel_items(project: Project, rows: list[MeetingItem]) -> list[client_excel.Item]:
    strict = _strict(project)
    return [client_excel.Item(code=_code(r), domain=mt.CATEGORIES.get(r.category, "其他"), text=r.label,
                              choices=[v for k, v in CHOICES.items() if k != "confirm" or r.suggested],   # 无建议值不给“确认”
                              hint=STRICT_HINT if strict else (f"建议：{r.suggested}" if r.suggested else "建议：（会上未给建议值）"))
            for r in rows]


def _pack(m: Meeting) -> str:
    return f"MT-{m.id}"


def offline_view(db: Session, project: Project, m: Meeting) -> dict:
    rows = _rows(db, project, m)
    strict = _strict(project)
    return {"meeting_id": m.id, "kind_name": mt.KINDS.get(m.kind, m.kind), "strict": strict,
            "items": [{"id": r.id, "code": _code(r), "category": r.category,
                       "category_name": mt.CATEGORIES.get(r.category, ""), "label": r.label,
                       "suggested": "" if strict else r.suggested, "impact": mt.impact(r.category), "ref": mt.ref(m.kind, r.category, r.key)} for r in rows]}


def offline_export(db: Session, user: User, project: Project, m: Meeting) -> tuple[str, bytes]:
    rows = _rows(db, project, m)
    if not rows:
        raise OfflineError(409, "这场会没有待定项，不用出离线确认表")
    its = excel_items(project, rows)
    tpl = template_kinds.render(db, "offline_form", {"客户名": project.code}, project.code, user.username)   # A233
    data = client_excel.build("confirm", _pack(m), project.code, its, heading=tpl["title"],
                              footer=(tpl["level"], tpl["footer"], tpl["revision"]))
    audit.record(db, actor=user.username, action="meeting.offline_export", result="ok", project_code=project.code,
                 meeting=m.id, items=len(its), items_hash=client_excel.items_hash(its), template=tpl.version or 0)
    db.commit()
    return f"{project.code}-{mt.KINDS.get(m.kind, m.kind)}-离线确认表.xlsx", data


def proposal(answer: str, note: str, strict: bool, has_suggestion: bool = True) -> str:
    """客户回填 → 建议处理（纯函数）：选“确认”按建议确认（会上没给建议值的仍待定）；选“按备注修改”且写了备注按回填（严格保护不收回填，留待定）；其余仍待定。"""
    key = CHOICE_OF.get(answer.strip(), "")
    if key == "confirm" and has_suggestion:
        return "confirm"
    if key == "follow" and note.strip() and not strict:
        return "follow"
    return "pending"


def offline_import(db: Session, user: User, project: Project, m: Meeting, data: bytes) -> dict:
    rows = _rows(db, project, m)
    its = excel_items(project, rows)
    try:
        rb = client_excel.read_back(data, its)
    except client_excel.ClientExcelError as e:
        audit.record(db, actor=user.username, action="meeting.offline_import", result="blocked",
                     project_code=project.code, meeting=m.id, reason="guard" if e.status == 422 else "format")
        db.commit()
        raise OfflineError(e.status, e.detail) from e
    if rb.kind != "confirm" or rb.pack != _pack(m):
        raise OfflineError(422, "不是这场会的离线确认表，请导入本页下载的那份")
    strict = _strict(project)
    by_code = {_code(r): r for r in rows}
    out = []
    for a in rb.answers:
        r = by_code[a["code"]]
        note = "" if strict else a["note"]
        out.append({"item_id": r.id, "code": a["code"], "label": r.label, "category_name": mt.CATEGORIES.get(r.category, ""),
                    "suggested": "" if strict else r.suggested, "has_suggestion": bool(r.suggested), "answer": a["value"], "note": note,
                    "proposal": proposal(a["value"], a["note"], strict, bool(r.suggested)), "text_changed": a["text_changed"],
                    "impact": mt.impact(r.category), "ref": mt.ref(m.kind, r.category, r.key)})
    counts = {k: sum(1 for x in out if x["proposal"] == k) for k in CHOICES}
    audit.record(db, actor=user.username, action="meeting.offline_import", result="ok", project_code=project.code,
                 meeting=m.id, items=len(out), missing=len(rb.missing), added=len(rb.added),
                 stale=rb.items_hash != client_excel.items_hash(its), **counts)
    db.commit()
    return {"meeting_id": m.id, "strict": strict, "items": out, "counts": counts,
            "missing": [by_code[c].label for c in rb.missing if c in by_code], "added": len(rb.added)}


def offline_apply(db: Session, user: User, project: Project, m: Meeting, decisions: list[dict]) -> dict:
    rows = {r.id: r for r in _rows(db, project, m)}
    if len(decisions) > MAX_DECISIONS:
        raise OfflineError(422, f"一次最多应用 {MAX_DECISIONS} 项")
    plan: list[tuple[MeetingItem, str]] = []
    seen: set[int] = set()
    for d in decisions:
        iid = int(d.get("item_id") or 0)
        if iid in seen:
            raise OfflineError(422, "同一确认项重复提交，每项只能选一种处理")
        seen.add(iid)
        r = rows.get(iid)
        if r is None:
            raise OfflineError(404, "确认项不存在或已处理")
        choice, value = str(d.get("choice", "")), str(d.get("value") or "").strip()
        if choice not in CHOICES:
            raise OfflineError(422, "只能选：按建议确认 / 按回填 / 仍待定")
        if choice == "follow":
            if _strict(project):
                raise OfflineError(422, "严格保护不收客户回填原文，只能按建议确认或仍待定")
            if not value:
                raise OfflineError(422, f"“{r.label}”按回填须写改后内容")
            plan.append((r, f"离线确认：按客户回填改为 {value}"))
        elif choice == "confirm":
            if not r.suggested:
                raise OfflineError(422, f"“{r.label}”会上没给建议值，不能按建议确认，请按回填或仍待定")
            plan.append((r, "离线确认：按建议确认"))
    for r, text in plan:                       # 全部预检通过再写，避免中途命中导致部分应用
        if len(text) > mt.MAX_VALUE:
            raise OfflineError(422, f"“{r.label}”：更正内容不超过 {mt.MAX_VALUE} 字")
        if guard.check(text).blocked:
            audit.record(db, actor=user.username, action="meeting.offline_apply", result="blocked",
                         project_code=project.code, meeting=m.id, reason="guard")
            db.commit()
            raise OfflineError(422, f"“{r.label}”：更正内容命中机密级检测，本次未应用任何项（勿填口令、密钥、IP 规划、个人信息样本）")
    applied = 0
    for r, text in plan:
        try:
            mt.correct(db, user, project, m, text, r.id)
        except mt.MeetingError as e:
            raise OfflineError(e.status, f"“{r.label}”：{e.detail}") from e
        applied += 1
    audit.record(db, actor=user.username, action="meeting.offline_apply", result="ok", project_code=project.code,
                 meeting=m.id, applied=applied, kept=len(decisions) - applied)
    db.commit()
    return {"applied": applied, "kept": len(decisions) - applied, "left": len(_rows(db, project, m))}
