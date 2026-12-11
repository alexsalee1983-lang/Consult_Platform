"""五期 A22：写稿助手 v3——评审意见挂原文（docs/总体规划.md 第八节）。

不建表、不加迁移，全部从已有数据推出：
- 三类意见：review 异构评审（最近一次完成的质量评审里评审 Agent 提的问题）、expert 专家驳回（最近一次签署之后
  的“退回修改”意见）、client 客户批注（A42 导入或 A26 录入的客户意见卡）。
- 挂到段落：章节取问题“位置”指向的章（review_issues.sections_of）或卡上的章；段落按正文空行切分，依次看
  引号里的原文片段、“第 N 段”、与各段的字面重合度，定不下来的挂在章上（para 为空），全文意见两者都空。
- 逐条处理：采纳 / 不采纳（不采纳必须写理由，理由先过机密级检测）；客户批注另可部分采纳（六期 issue 1231，选 C，须写采纳哪部分）。客户意见卡直接按原卡处理
  （confirmations.resolve，选 A 采纳 / B 不采纳，之后照常走 A26 自动修订）；评审意见和专家驳回的处理结果
  记成一张已处理的“意见处理”卡（kind=PROCESS_KIND，subject=comment:<意见键>，同一条只能处理一次）。
- 处理结果进 F4 特征（revision_features.record_comment：source=comment，kind=来源_adopt / 来源_decline，
  只存章节键、计数和摘录哈希）。
审计只记意见键、来源、结果和理由长度，不记意见和理由原文。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..models import Confirmation, Deliverable, Project, ReviewWaiver, User
from ..services import guard
from . import confirmations, deliverables, quality, review_issues, revise, revision_features

SUGGEST_KIND = "改稿建议"            # 五期 A63：顾问对话确认落地的改稿建议卡（app/project/landing.py 生成）
PROCESS_KIND = "意见处理"            # 不在 confirmations.KINDS 里：Agent 不能发，只由写稿页处理时生成，生成即已处理
PROCESS_AGENT = "写稿助手"
SOURCE_NAMES = {"review": "异构评审", "expert": "专家驳回", "client": "客户批注", "chat": "对话改稿建议",   # chat：五期 A63
                "offline": "离线删引用"}                                                           # 六期 #1090 C11
OFFLINE_KIND = "离线删引用"          # C11：Word 回传删掉的事实引用转批注（app/project/word_return.py 生成），不在 KINDS 里
OFFLINE_SUBJECT = "offline-refs:"    # 卡的 subject：offline-refs:<空格分隔的引用编号>
OFFLINE_OPTIONS = [{"key": "A", "text": "按离线稿删去这些引用"}, {"key": "B", "text": "不采纳，保留引用"}]
ADOPT, DECLINE, PARTIAL = "adopt", "decline", "partial"   # partial：六期 issue 1231 只给客户批注
MAX_REASON = 500
SUBJECT = "comment:"                 # 意见处理卡的 subject：comment:<意见键>
_KEY = re.compile(r"^(R\d+-\d+|S\d+|C\d+|A\d+|W\d+)$")
_QUOTE = re.compile(r"[“「『\"‘]([^”」』\"’]{4,80})[”」』\"’]")
_PARA_NO = re.compile(r"第\s*(\d{1,3})\s*段")
MIN_SHARED = 3                       # 字面重合：至少共有 3 个相邻二字组才算指到这一段


class CommentError(Exception):
    def __init__(self, status: int, detail: object) -> None:
        super().__init__(str(detail))
        self.status, self.detail = status, detail


@dataclass
class Item:
    key: str
    source: str
    seq: int | None
    text: str
    severity: str = ""
    by: str = ""
    status: str = "open"               # open / adopted / declined
    reason: str = ""
    para: int | None = None


# ---- 段落定位 ----

def paragraphs(body: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", body or "") if p.strip()]


def _bigrams(text: str) -> set[str]:
    t = re.sub(r"\s+", "", text)
    return {t[i:i + 2] for i in range(len(t) - 1)}


def anchor(text: str, paras: list[str]) -> int | None:
    """意见指向本章的第几段（0 起）；指不出返回 None。"""
    if not paras:
        return None
    for frag in _QUOTE.findall(text or ""):
        hits = [i for i, p in enumerate(paras) if frag.strip() in p]
        if hits:
            return hits[0]
    m = _PARA_NO.search(text or "")
    if m and 1 <= int(m.group(1)) <= len(paras):
        return int(m.group(1)) - 1
    grams = _bigrams(text or "")
    scores = [len(grams & _bigrams(p)) for p in paras]
    best = max(scores)
    if best >= MIN_SHARED and scores.count(best) == 1:
        return scores.index(best)
    return None


# ---- 汇集 ----

def _processed(db: Session, p: Project, d: Deliverable) -> dict[str, Confirmation]:
    rows = db.scalars(select(Confirmation).where(Confirmation.project_id == p.id, Confirmation.kind == PROCESS_KIND,
                                                 Confirmation.deliverable_code == d.code))
    return {c.subject.removeprefix(SUBJECT): c for c in rows}


def _apply(item: Item, c: Confirmation | None) -> None:
    if c is not None and c.status == "resolved":
        item.status = {"B": "declined", confirmations.FEEDBACK_PARTIAL: "partial"}.get(c.choice or "", "adopted")
        item.reason = c.resolution if item.status != "adopted" else ""


def collect(db: Session, p: Project, d: Deliverable) -> list[Item]:
    titles = {str(s.seq): s.title for s in d.sections}
    done = _processed(db, p, d)
    items: list[Item] = []
    r = quality.latest_done_review(db, d)
    if r is not None:
        waivers = {w.issue_index: w for w in db.scalars(select(ReviewWaiver).where(ReviewWaiver.review_id == r.id))}
        for i, issue in enumerate(r.issues or []):
            if issue.get("by") != "agent":
                continue
            secs = sorted(review_issues.sections_of(issue.get("location", ""), titles), key=int)
            text = "；".join(x for x in (issue.get("location", ""), issue.get("problem", ""),
                                         issue.get("suggestion", "")) if x)
            it = Item(f"R{r.id}-{i}", "review", int(secs[0]) if secs else None, text,
                      severity=issue.get("severity", ""), by=r.model or r.agent_code)
            if i in waivers:
                it.status, it.reason = "declined", waivers[i].reason
            else:
                _apply(it, done.get(it.key))
            items.append(it)
    offs = quality.list_signoffs(db, d)
    last_sign = max((s.id for s in offs if s.action == "sign"), default=0)
    for s in offs:
        if s.action == "return" and s.id > last_sign and (s.comment or "").strip():
            secs = sorted(review_issues.sections_of(s.comment, titles), key=int)
            it = Item(f"S{s.id}", "expert", int(secs[0]) if secs else None, s.comment.strip(), by=s.actor)
            _apply(it, done.get(it.key))
            items.append(it)
    cards = db.scalars(select(Confirmation).where(Confirmation.project_id == p.id,
                                                  Confirmation.kind == confirmations.FEEDBACK_KIND,
                                                  Confirmation.deliverable_code == d.code).order_by(Confirmation.id))
    for c in cards:
        it = Item(f"C{c.id}", "client", c.section_seq, c.reason, by="客户")
        _apply(it, c)
        items.append(it)
    # 五期 A63：顾问在对话里确认落地的改稿建议（app/project/landing.py），对话不改稿，在这里逐条接受或退回
    for c in db.scalars(select(Confirmation).where(Confirmation.project_id == p.id, Confirmation.kind == SUGGEST_KIND,
                                                   Confirmation.deliverable_code == d.code).order_by(Confirmation.id)):
        it = Item(f"A{c.id}", "chat", c.section_seq, c.reason, by=c.created_by)
        _apply(it, c)
        items.append(it)
    for c in db.scalars(select(Confirmation).where(Confirmation.project_id == p.id, Confirmation.kind == OFFLINE_KIND,
                                                   Confirmation.deliverable_code == d.code).order_by(Confirmation.id)):
        it = Item(f"W{c.id}", "offline", c.section_seq, c.reason, by=c.created_by)
        _apply(it, c)
        items.append(it)
    bodies = {s.seq: paragraphs(v.body if (v := deliverables.get_version(s)) else "") for s in d.sections}
    for it in items:
        if it.seq is not None:
            it.para = anchor(it.text, bodies.get(it.seq, []))
    return items


def out(it: Item, paras: dict[int, list[str]]) -> dict:
    excerpt = ""
    if it.seq is not None and it.para is not None:
        excerpt = paras.get(it.seq, [""])[it.para][:40]
    return {"key": it.key, "source": it.source, "source_name": SOURCE_NAMES[it.source], "seq": it.seq,
            "para": it.para, "para_excerpt": excerpt, "text": it.text, "severity": it.severity, "by": it.by,
            "status": it.status, "reason": it.reason}


def listing(db: Session, p: Project, d: Deliverable, seq: int | None = None) -> dict:
    items = collect(db, p, d)
    if seq is not None:
        items = [i for i in items if i.seq == seq]
    paras = {s.seq: paragraphs(v.body if (v := deliverables.get_version(s)) else "") for s in d.sections}
    rows = [out(i, paras) for i in items]
    rows.sort(key=lambda x: (x["seq"] is None, x["seq"] or 0, x["para"] is None, x["para"] or 0, x["key"]))
    return {"items": rows, "open": sum(1 for i in items if i.status == "open"), "sources": SOURCE_NAMES}


# ---- 六期 #1090 C11：离线删引用批注 ----

def offline_ref_cards(db: Session, user: User, p: Project, d: Deliverable, export_id: str,
                      kept: dict[str, list[str]]) -> list[Confirmation]:
    """Word 回传时离线删掉、平台保留的事实引用，每章一张批注卡（只有引用编号，不含正文）。调用方提交。"""
    out: list[Confirmation] = []
    for seq, refs in sorted(kept.items(), key=lambda x: int(x[0])):
        c = Confirmation(project_id=p.id, kind=OFFLINE_KIND, title=f"离线删引用 · {d.code} 第 {seq} 章",
                         subject=OFFLINE_SUBJECT + " ".join(refs), agent="Word 回传", agent_code="",
                         options=OFFLINE_OPTIONS, recommendation="",
                         reason=f"离线稿（导出编号 {export_id}）删除了事实引用 {'、'.join(refs)}；平台先保留，"
                                "确认要删再采纳",
                         impact="采纳后平台删去这些引用并新建版本；不采纳保留原引用",
                         deliverable_code=d.code, section_seq=int(seq), created_by=user.username)
        db.add(c)
        out.append(c)
    db.flush()
    return out


def _drop_refs(db: Session, user: User, p: Project, d: Deliverable, card: Confirmation) -> None:
    refs = (card.subject or "").removeprefix(OFFLINE_SUBJECT).split()
    s = deliverables.get_section(d, card.section_seq) if card.section_seq is not None else None
    v = deliverables.get_version(s) if s is not None else None
    if s is None or v is None or not refs:
        return
    body = v.body
    for r in refs:
        body = re.sub(r"[ \t]?" + re.escape(r), "", body)
    if body == v.body:
        return
    try:
        deliverables.write_section(db, user, p, d, s.seq, body, note=f"离线删引用采纳：删去 {len(refs)} 处事实引用",
                                   base_version=s.current_version)
    except deliverables.DeliverableError as e:
        raise CommentError(e.status, e.detail) from e


# ---- 处理 ----

def dispose(db: Session, user: User, p: Project, d: Deliverable, key: str, decision: str, reason: str = "") -> dict:
    action = "deliverable.comment_dispose"
    reason = (reason or "").strip()
    if not _KEY.match(key or ""):
        raise CommentError(404, "意见不存在")
    if decision not in (ADOPT, DECLINE, PARTIAL):
        raise CommentError(422, "处理结果只能是采纳、部分采纳或不采纳")
    if decision == DECLINE and not reason:
        raise CommentError(422, "不采纳请写明理由")
    if decision == PARTIAL and not reason:
        raise CommentError(422, "部分采纳请写明采纳哪部分、怎么改")
    if len(reason) > MAX_REASON:
        raise CommentError(422, f"理由不超过 {MAX_REASON} 字")
    item = next((i for i in collect(db, p, d) if i.key == key), None)
    if item is None:
        raise CommentError(404, "意见不存在")
    if item.status != "open":
        raise CommentError(409, "这条意见已经处理过了")
    if decision == PARTIAL and item.source != "client":
        raise CommentError(422, "部分采纳只用于客户批注；其他意见请选采纳或不采纳")
    if reason:
        g = guard.check(reason)
        if g.blocked:
            audit.record(db, actor=user.username, action=action, result="blocked", project_code=p.code,
                         deliverable=d.code, key=key, categories=sorted({f.kind for f in g.findings}))
            db.commit()
            raise CommentError(422, g.summary() + "，理由没有保存")
    choice = {ADOPT: "A", DECLINE: "B", PARTIAL: confirmations.FEEDBACK_PARTIAL}[decision]
    if item.source in ("client", "chat", "offline"):
        card = db.get(Confirmation, int(key[1:]))
        assert card is not None              # collect() 刚从库里读到
        if item.source == "offline" and decision == ADOPT:
            _drop_refs(db, user, p, d, card)
        if choice not in {o.get("key") for o in (card.options or [])}:   # 1231 之前导入的客户意见卡只有 A / B
            card.options = confirmations.FEEDBACK_OPTIONS
        try:
            confirmations.resolve(db, user, card, choice, reason)
        except confirmations.ConfirmationError as e:
            raise CommentError(e.status, e.detail) from e
        revise.on_card_resolved(db, user, card)
    else:
        db.add(Confirmation(project_id=p.id, kind=PROCESS_KIND, title=f"{SOURCE_NAMES[item.source]}意见已处理 · {d.code}"
                            + (f" 第 {item.seq} 章" if item.seq is not None else " 全文"), subject=SUBJECT + key,
                            agent=PROCESS_AGENT, agent_code="", status="resolved", choice=choice,
                            options=confirmations.FEEDBACK_OPTIONS, recommendation="",
                            resolution=reason or "采纳", deliverable_code=d.code, section_seq=item.seq,
                            created_by=user.username, resolved_by=user.username, resolved_at=utcnow()))
    revision_features.record_comment(db, p, d, item.seq, item.source, decision, item.text)
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, deliverable=d.code,
                 key=key, source=item.source, decision=decision, reason_length=len(reason))
    db.commit()
    item.status, item.reason = {DECLINE: ("declined", reason), PARTIAL: ("partial", reason)}.get(decision, ("adopted", ""))
    paras = {s.seq: paragraphs(v.body if (v := deliverables.get_version(s)) else "") for s in d.sections}
    return out(item, paras)
