"""项目口径：客户意见、敏感措辞（六期 A223，#1522；总成 v3.2 5.5 数据骨架“项目口径”）。

与术语表、关键数字表同存 project_terms（kind 区分，不加迁移）：
- opinion 客户意见：text 意见要点，hint 与该意见冲突的说法（可空，空则只注入不比对）。
- avoid 敏感措辞：text 不宜出现的说法，hint 建议替换说法（可空）。
来源：手工维护，或会议回流“项目口径”去向（A222 调 add(source="会议")）。
起草时经 consistency.prompt_block 注入口径摘要；审阅栏 check() 程序比对段落，不调模型。
严格保护项目只收占位符写法（按摘要卡规则查真名、系统名、原话）；两档都不收机密级。
审计只记类别、长度和来源，不记口径原文。
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..models import Deliverable, Project, ProjectTerm, User
from ..services import guard
from . import cards, deliverables

KINDS = {"opinion": "客户意见", "avoid": "敏感措辞"}
SOURCES = ("手工", "会议")
MAX_LEN = 64
MAX_ROWS = 40


class VoiceError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status, self.message = status, message


def rows(db: Session, project: Project) -> list[ProjectTerm]:
    return list(db.scalars(select(ProjectTerm).where(ProjectTerm.project_id == project.id,
                                                     ProjectTerm.kind.in_(KINDS))
                           .order_by(ProjectTerm.kind, ProjectTerm.id)))


def out(t: ProjectTerm) -> dict:
    return {"id": t.id, "kind": t.kind, "kind_label": KINDS[t.kind], "text": t.name, "hint": t.value,
            "source": t.source, "created_at": t.created_at.isoformat() if t.created_at else None}


def _validate(project: Project, kind: str, text: str, hint: str) -> tuple[str, str]:
    if kind not in KINDS:
        raise VoiceError(422, "口径类别只能是客户意见或敏感措辞")
    text, hint = text.strip(), hint.strip()
    if not text or len(text) > MAX_LEN or len(hint) > MAX_LEN:
        raise VoiceError(422, f"口径内容不能为空，内容和说明各不超过 {MAX_LEN} 字")
    for s in (text, hint):
        if s and guard.check(s).blocked:
            raise VoiceError(422, "口径命中机密级内容，未保存")
        if s and project.tier == "strict" and (bad := cards.placeholder_problems(s)):
            raise VoiceError(422, f"严格保护项目的口径只能用占位符写法（命中：{'、'.join(bad)}）")
    return text, hint


def _record(db: Session, user: User | str, project: Project, action: str, t: ProjectTerm) -> None:
    actor = user if isinstance(user, str) else user.username
    audit.record(db, actor=actor, action=action, result="allowed", project_code=project.code,
                 kind=t.kind, length=len(t.name), hint_length=len(t.value), source=t.source)


def _flush(db: Session) -> None:
    try:
        db.flush()
    except IntegrityError as e:
        db.rollback()
        raise VoiceError(409, "同类口径里已有这一条") from e


def add(db: Session, user: User | str, project: Project, kind: str, text: str, hint: str = "",
        source: str = "手工") -> ProjectTerm:
    """手工新增或会议回流（A222）写入；调用方提交。"""
    text, hint = _validate(project, kind, text, hint)
    t = ProjectTerm(project_id=project.id, kind=kind, category=KINDS[kind][:8], name=text, value=hint,
                    source=source if source in SOURCES else "手工", created_at=utcnow())
    db.add(t)
    _flush(db)
    _record(db, user, project, "project.voice_add", t)
    return t


def _get(db: Session, project: Project, tid: int) -> ProjectTerm:
    t = db.get(ProjectTerm, tid)
    if t is None or t.project_id != project.id or t.kind not in KINDS:
        raise VoiceError(404, "口径不存在")
    return t


def update(db: Session, user: User, project: Project, tid: int, text: str, hint: str) -> ProjectTerm:
    t = _get(db, project, tid)
    t.name, t.value = _validate(project, t.kind, text, hint)
    _flush(db)
    _record(db, user, project, "project.voice_update", t)
    return t


def remove(db: Session, user: User, project: Project, tid: int) -> None:
    t = _get(db, project, tid)
    _record(db, user, project, "project.voice_delete", t)
    db.delete(t)
    db.flush()


def prompt_block(db: Session, project: Project) -> str:
    """交给起草 Agent 的项目口径摘要；没有口径返回空。"""
    items = rows(db, project)[:MAX_ROWS]
    if not items:
        return ""
    lines = ["# 本项目口径（客户意见与敏感措辞，起草时必须遵守）"]
    ops = [t for t in items if t.kind == "opinion"]
    sens = [t for t in items if t.kind == "avoid"]
    if ops:
        lines.append("客户意见（行文不得与之相悖）：" + "；".join(
            t.name + (f"（避免写“{t.value}”）" if t.value else "") for t in ops))
    if sens:
        lines.append("敏感措辞（不要使用，按括号里的说法改写）：" + "；".join(
            f"“{t.name}”" + (f"（改为“{t.value}”）" if t.value else "") for t in sens))
    return "\n".join(lines)


@dataclass
class Hit:
    seq: int
    kind: str
    phrase: str
    pos: int
    length: int
    suggest: str
    message: str


def check(db: Session, project: Project, d: Deliverable) -> list[Hit]:
    """审阅栏：逐章找敏感措辞与客户意见的冲突说法（程序比对，不调模型）。pos 为该章正文中的字符位置。"""
    items = rows(db, project)
    hits: list[Hit] = []
    for s in d.sections:
        v = deliverables.get_version(s)
        if v is None:
            continue
        for t in items:
            phrase = t.name if t.kind == "avoid" else t.value
            if not phrase or (pos := v.body.find(phrase)) < 0:
                continue
            if t.kind == "avoid":
                msg = f"用了敏感措辞“{phrase}”" + (f"，建议替换为“{t.value}”" if t.value else "，建议替换说法")
                hits.append(Hit(s.seq, t.kind, phrase, pos, len(phrase), t.value, msg))
            else:
                hits.append(Hit(s.seq, t.kind, phrase, pos, len(phrase), "",
                                f"与客户意见“{t.name}”可能冲突，请核对"))
    return hits
