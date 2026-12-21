"""六期 #1846（总成 5.13.5、附录 F.10 AC-p59-onsite-collect-11）：书面追问表——没有后续场次的追问交给客户书面答复。

- 导出（export）：沿用 client_excel 版式（类型 written_ask），一条未闭合的书面追问一行，隐藏编号 = 追问编号（Z-xx），
  隐藏“_编号”表记项目代号；回答列选 已答复 / 后补 / 不适用（也可直接写答复），备注列写答复内容或资料名。
  严格保护项目不导出（资料不出现场）。
- 识别（preview，unified_import.identify 调用）：按隐藏追问编号对位本项目追问，逐条列变更，不写库；
  已闭合的、选“后补”的只读不写回。
- 写回（apply，unified_import.apply 调用）：接受的各条闭合——已答复 / 直接写的答复 → 闭合（方式“书面答复”），
  不适用 → 放弃；答复内容已在 read_back 里整份过机密级检测。
审计只记条数与文件哈希，不记答复原文（红线 4）。不加表：追问编号在导出件里，不需迁移。
"""
from __future__ import annotations

import hashlib
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..models import Project, ResearchAsk, User
from . import client_excel, research
from .client_excel import Item

KIND = "written_ask"
PACK = "W"
CHOICES = ["已答复", "后补", "不适用"]
HINT = "答复了选“已答复”并在备注写答复内容或资料名；暂时答不了选“后补”；不涉及选“不适用”"


class WrittenAskError(research.ResearchError):
    pass


def _asks(db: Session, project: Project, open_only: bool) -> list[ResearchAsk]:
    q = select(ResearchAsk).where(ResearchAsk.project_id == project.id, ResearchAsk.target_meeting_id.is_(None))
    if open_only:
        q = q.where(ResearchAsk.status == "open")
    return list(db.scalars(q.order_by(ResearchAsk.id)))


def _item(a: ResearchAsk) -> Item:
    text = f"{research.ASK_KINDS.get(a.kind, '追问')}：{a.text or a.checkpoint}（{a.checkpoint}）"
    return Item(code=a.code, domain=a.dept or "书面追问", text=text, choices=CHOICES, hint=HINT, required=False)


def export(db: Session, user: User, project: Project) -> tuple[str, bytes]:
    if research._strict(project):
        raise WrittenAskError(422, "严格保护项目资料不出现场，不导出书面追问表")
    asks = _asks(db, project, open_only=True)
    if not asks:
        raise WrittenAskError(409, "没有未闭合的书面追问")
    its = [_item(a) for a in asks]
    data = client_excel.build(KIND, PACK, project.code, its, heading=f"{project.code} 书面追问表",
                              footer=("回填后在 回收 页签统一导入，按隐藏追问编号自动闭合追问。",
                                      "本表用于差距分析与符合性初判，不构成测评或认证结论。"))
    audit.record(db, actor=user.username, action="research.written_export", result="ok", project_code=project.code,
                 items=len(its), items_hash=client_excel.items_hash(its))
    db.commit()
    return f"{project.code}-书面追问表.xlsx", data


def _changes(db: Session, project: Project, data: bytes) -> list[dict[str, Any]]:
    if research._strict(project):
        raise WrittenAskError(422, "严格保护项目不收书面追问表，用现场工具带回摘要卡")
    asks = {a.code: a for a in _asks(db, project, open_only=False)}
    rb = client_excel.read_back(data, [_item(a) for a in asks.values()])   # 整份过机密级检测
    out: list[dict[str, Any]] = []
    for x in rb.answers:
        value, note = x["value"].strip(), x["note"].strip()
        if not value and not note:
            continue
        a = asks[x["code"]]
        reply = note if value in CHOICES else "；".join(t for t in (value, note) if t)
        status, hint, act = "matched", "", "drop" if value == "不适用" else "close"
        if a.status != "open":
            status, hint = "readonly", "追问已闭合，不再写回"
        elif value == "后补":
            status, hint = "readonly", "客户选后补，追问保留"
        new = "不适用（放弃）" if act == "drop" else f"书面答复：{reply}" if reply else "已答复"
        out.append({"id": a.code, "where": f"追问 {a.code} · {a.checkpoint} · {a.dept or '—'}", "old": "未闭合",
                    "new": new[:300], "reply": reply, "act": act, "source": a.code, "status": status, "hint": hint})
    return out


def preview(db: Session, project: Project, data: bytes) -> list[dict[str, Any]]:
    keys = ("id", "where", "old", "new", "source", "status", "hint")
    return [{k: x[k] for k in keys} for x in _changes(db, project, data)]


def apply(db: Session, user: User, project: Project, data: bytes, accept: list[str],
          reject: list[str]) -> dict[str, Any]:
    acc = set(accept) - set(reject)
    todo = [x for x in _changes(db, project, data) if x["id"] in acc and x["status"] == "matched"]
    if not todo:
        raise WrittenAskError(422, "没有接受任何一处，未写回")
    asks = {a.code: a for a in _asks(db, project, open_only=True)}
    closed = dropped = 0
    for x in todo:
        a = asks[x["id"]]
        a.status, a.closed_at = ("dropped" if x["act"] == "drop" else "closed"), utcnow()
        a.reason = ("书面追问表：不适用" if x["act"] == "drop" else f"书面答复：{x['reply']}" if x["reply"]
                    else "书面答复")[:200]
        closed += x["act"] == "close"
        dropped += x["act"] == "drop"
    audit.record(db, actor=user.username, action="research.written_import", result="ok", project_code=project.code,
                 closed=closed, dropped=dropped, file_sha=hashlib.sha256(data).hexdigest()[:16])
    db.commit()
    return {"target": "书面追问表", "closed": closed, "dropped": dropped, "changed": todo, "review": None,
            "review_note": f"已闭合 {closed} 条" + (f"、放弃 {dropped} 条" if dropped else "")}
