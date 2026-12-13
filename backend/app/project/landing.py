"""五期 A63：顾问对话 v2 的落地卡（docs/交付链人机分工与页面.md 第八节 3～5）。

对话只做“问、办、查”；会改变东西的事不在对话里直接改，先出“要你确认才落地”卡，顾问确认后进归属地：
- objection 客户异议应答 → 存为项目材料（本表 status=landed 即项目材料，GET /api/projects/{code}/landings?kind=objection）；
- customization 客户要求 → A30 定制项队列（customizations.from_chat），仍须项目经理确认才生效；
- revision 改稿 → 交付件“对话改稿建议”卡（kind=SUGGEST_KIND），在交付件页评审意见里逐条接受或退回，
  对话本身不改交付件、人工定稿段落不动；
- progress 进度（查项目卡在哪）→ 只给“去处理”跳转，不落库、不需确认。
识别用程序规则（不调模型）：同一条提问最多一张卡，按异议 → 改稿 → 客户要求 → 进度的顺序取第一个。
审计只记卡号、类别和长度，不记原文。
严格保护（红线 5）：落地卡不存对话原文（text 留空）；顾问确认时须填去标识摘要（用【客户】【系统A】等占位符），
过机密级检测和摘要卡规则检查（真名、IP、系统名、原话）后，以摘要落地到归属地；不通过 422，不保存。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..models import ChatLanding, Confirmation, Conversation, Project, User
from ..services import guard
from . import cards, comments, confirmations, customizations, deliverables

KINDS = {"objection": "客户异议应答", "customization": "定制项", "revision": "交付件改稿建议", "progress": "进度"}
DEST = {"objection": "进项目材料，后续写稿时可引用", "customization": "项目经理确认后生效",
        "revision": "在交付件页逐条接受或退回；人工定稿段落不动"}
SUGGEST_KIND = comments.SUGGEST_KIND   # 不在 confirmations.KINDS 里：Agent 不能发，只由顾问在对话里确认落地时生成
SUGGEST_AGENT = "顾问对话"
SUGGEST_OPTIONS = [{"key": "A", "text": "接受，按建议改稿"}, {"key": "B", "text": "退回，保留原文"}]
PENDING, LANDED, DISMISSED = "pending", "landed", "dismissed"
SUMMARY_MAX = 1000

_OBJECTION = re.compile(r"客户.{0,6}(说|认为|觉得|质疑|不同意|反对|嫌|问).{0,80}(怎么|如何|该怎样|怎样)(回应|回复|解释|应答|说服|答)")
_REVISION = re.compile(r"(把|将).{1,60}(改成|改为|改得|改短|精简|压缩|重写|调整为)|改稿")
_CUSTOM = re.compile(r"(客户|甲方).{0,12}(要求|希望|说|提出|交代).{0,60}(不要|不出现|不能出现|都要|必须|统一|一律|改为|换成|只要)"
                     r"|(所有|全部).{0,4}(报告|交付件).{0,30}(不要|不出现|都要|必须|统一|一律)")
_PROGRESS = re.compile(r"卡在哪|进度|到哪了|还差什么|还缺什么|在等谁")
_DCODE = re.compile(r"(?<![A-Za-z0-9])(D[1-9])(?![0-9])", re.I)
_PAGE_DCODE = re.compile(r"/\s*(D[1-9])\b", re.I)
_SEQ = re.compile(r"第\s*(\d{1,3})\s*章")


class LandingError(Exception):
    def __init__(self, status: int, detail: object) -> None:
        super().__init__(str(detail))
        self.status, self.detail = status, detail


@dataclass
class Detected:
    kind: str
    deliverable_code: str = ""
    section_seq: int | None = None


def detect(text: str, page: str | None = None) -> Detected | None:
    """纯规则识别一条提问要不要出落地卡。改稿须能定到交付件（提问里写了 D4，或在交付件页打开）。"""
    t = (text or "").strip()
    if not t:
        return None
    if _OBJECTION.search(t):
        return Detected("objection")
    if _REVISION.search(t):
        m = _DCODE.search(t) or _PAGE_DCODE.search(page or "")
        if m:
            s = _SEQ.search(t)
            return Detected("revision", m.group(1).upper(), int(s.group(1)) if s else None)
    if _CUSTOM.search(t):
        return Detected("customization")
    if _PROGRESS.search(t):
        return Detected("progress")
    return None


def out(x: ChatLanding) -> dict:
    return {"id": x.id, "kind": x.kind, "kind_name": KINDS[x.kind], "dest": DEST.get(x.kind, ""),
            "text": x.text, "deliverable": x.deliverable_code, "section": x.section_seq, "status": x.status,
            "message_id": x.message_id, "target_ref": x.target_ref, "conversation_id": x.conversation_id,
            "needs_summary": x.status == PENDING and not x.text}


def _strict_summary(summary: str | None) -> str:
    """严格保护落地前的去标识摘要检查：机密级、真名、IP、系统名、原话一律不收。只在内存里看，不保存不记日志。"""
    s = (summary or "").strip()
    if not s:
        raise LandingError(422, "严格保护项目：请先填写去标识摘要（用【客户】【系统A】等占位符）再落地，对话原文不保存")
    if len(s) > SUMMARY_MAX:
        raise LandingError(422, f"摘要不超过 {SUMMARY_MAX} 字")
    g = guard.check(s)
    if g.blocked:
        raise LandingError(422, {"blocked": True, "summary": g.summary() + "，没有保存"})
    bad = cards.placeholder_problems(s)
    if bad:
        raise LandingError(422, "摘要里还有需要去标识的内容：" + "、".join(bad) + "；请改用占位符后再落地")
    return s


def progress_card(project: Project) -> dict:
    return {"id": None, "kind": "progress", "kind_name": KINDS["progress"], "dest": "", "text": "",
            "status": "", "link": "/my-tasks", "label": "去看待我处理的事"}


def propose(db: Session, conv: Conversation, project: Project, text: str, page: str | None,
            reply_id: int | None) -> list[dict]:
    """Agent 回复存好后调用：识别出要落地的事就记一张待确认卡（进度类只给跳转）。"""
    d = detect(text, page)
    if d is None:
        return []
    if d.kind == "progress":
        return [progress_card(project)]
    if d.kind == "revision" and deliverables.get_deliverable(db, project, d.deliverable_code) is None:
        return []
    keep = "" if project.tier == "strict" else text.strip()[:confirmations.MAX_TEXT]   # 严格保护不存原文
    x = ChatLanding(project_id=project.id, conversation_id=conv.id, message_id=reply_id, kind=d.kind,
                    text=keep, deliverable_code=d.deliverable_code,
                    section_seq=d.section_seq)
    db.add(x)
    db.commit()
    return [out(x)]


def for_conversation(db: Session, conv_id: int) -> list[ChatLanding]:
    return list(db.scalars(select(ChatLanding).where(ChatLanding.conversation_id == conv_id).order_by(ChatLanding.id)))


def for_project(db: Session, project: Project, kind: str = "") -> list[ChatLanding]:
    stmt = select(ChatLanding).where(ChatLanding.project_id == project.id)
    if kind:
        stmt = stmt.where(ChatLanding.kind == kind)
    return list(db.scalars(stmt.order_by(ChatLanding.id.desc()).limit(200)))


def _suggest_card(db: Session, user: User, project: Project, x: ChatLanding) -> Confirmation:
    d = deliverables.get_deliverable(db, project, x.deliverable_code)
    if d is None:
        raise LandingError(422, f"本项目没有交付件 {x.deliverable_code}")
    seq = x.section_seq if x.section_seq is not None and deliverables.get_section(d, x.section_seq) else None
    c = Confirmation(project_id=project.id, kind=SUGGEST_KIND,
                     title=f"对话改稿建议 · {d.code}" + (f" 第 {seq} 章" if seq is not None else " 全文"),
                     agent=SUGGEST_AGENT, agent_code="", options=SUGGEST_OPTIONS, recommendation="A",
                     reason=x.text, impact="接受后按建议改稿；人工定稿段落不动；退回保留原文",
                     deliverable_code=d.code, section_seq=seq, created_by=user.username)
    db.add(c)
    db.flush()
    return c


def decide(db: Session, user: User, project: Project, x: ChatLanding, decision: str,
           summary: str | None = None) -> ChatLanding:
    """confirm 确认落地 / dismiss 不用。只有待确认的能处理。严格保护确认须带去标识摘要（summary）。"""
    if decision not in ("confirm", "dismiss"):
        raise LandingError(422, "只能确认或不用")
    if x.status != PENDING:
        raise LandingError(409, "这张落地卡已经处理过了")
    if decision == "dismiss":
        x.status = DISMISSED
    else:
        if project.tier == "strict" or not x.text:
            x.text = _strict_summary(summary)
        if x.kind == "customization":
            try:
                items = customizations.from_chat(db, user, project, x.text)
            except customizations.CustomizationError as e:
                raise LandingError(e.status, e.detail) from e
            x.target_ref = ("customization:" + ",".join(str(i.id) for i in items))[:64]
        elif x.kind == "revision":
            x.target_ref = f"confirmation:{_suggest_card(db, user, project, x).id}"
        x.status = LANDED
    x.resolved_by, x.resolved_at = user.username, utcnow()
    audit.record(db, actor=user.username, action="chat.landing", result="allowed", project_code=project.code,
                 landing_id=x.id, kind=x.kind, decision=decision, length=len(x.text))
    db.commit()
    db.refresh(x)
    return x
