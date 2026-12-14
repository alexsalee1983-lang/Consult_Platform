"""六期 B61：黄金样例自动提名（docs/平台整体设计总成.md 第五节 P2、第三节入库流程第 4、6、8 步；负责人 12-04“按建议”）。

- **何时提名**：项目经理第一次登记验收（retention.accept，结项须先有客户验收凭证与结项复盘）后，本项目已签署终版的
  交付件逐章提名；更正验收日不重提。严格保护（资料不出现场）、客户不同意经验积累的项目不提名。顾问不用写理由。
- **与同章已有样例比较**：章节键 = 产品.交付件.ch序号（同 kb_writable.chapter_key）；同章（同槽位、同行业或通用）
  已发布的黄金样例加上待认可的提名不足 KEEP_MAX 份直接入选；已满则只有比本章最弱一份分高才入选（认可后由专家决定替换）。
  分数纯程序：篇幅（满 FULL_CHARS 字记满）与结构（标题、列表、表格行满 FULL_LINES 行记满）各占一半；
  短于 MIN_CHARS 字或含机密级内容的不提名。落选不打扰任何人。
- **专家认可卡**：入选的出“黄金样例认可”卡给知识专家（进我的任务“审批与认可”）；卡片只有章节键、分数、比较理由，不带正文。
  认可 accept → 平台取签署稿、换项目代号、过机密级检测，以“黄金样例”投料（不带来源项目），之后照常走解析、去标识、起草、
  审核（认可人即上传者，按两人原则由另一位知识专家审核后发布）；不认可 dismiss 只记审计。项目已删除或撤回同意的 409。
- **投料箱勾选只作参考**：hint_check() 核签章页与终版标记，核不到降为写法参考（B52 投料箱调用）。
审计 kb.golden_nominate / kb.golden_decide 只记编号、章节键、分数、计数，不记正文。资质边界：样例是写法参考，不涉及测评结论。
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..models import Deliverable, KbItem, KbVersion, Project, User
from ..services import guard
from .demand_discovery import DiscoveryError, _details, _ref

ACTION = "kb.golden_nominate"
DECIDE_ACTION = "kb.golden_decide"
DECISIONS = {"accept": "认可", "dismiss": "不认可"}
KEEP_MAX = 3                       # 同章保留 1～3 份
MIN_CHARS = 200                    # 太短不算结构完整
FULL_CHARS = 1500
FULL_LINES = 5
LINK = "/kb/card/golden?ref={ref}"           # 六期 A156：单卡处理页
GENERIC = "通用"
_STRUCT = re.compile(r"^\s*(?:#{1,6}\s|[-*+]\s|\d{1,2}[.、)）]\s*|[（(]\d{1,2}[)）]|[一二三四五六七八九十]{1,2}[、.．]|\|)")
_SIGN = re.compile(r"签字|签章|盖章|签署页|签署栏|(?:甲方|客户|委托方)\s*[（(]?盖章|验收签字")
_FINAL = re.compile(r"终版|定稿|正式版|最终版|发布版")


def score(text: str) -> float:
    """样例分（0～1，两位小数）：篇幅与结构各占一半。"""
    lines = [x for x in (text or "").splitlines() if x.strip()]
    chars = sum(len(x.strip()) for x in lines)
    struct = sum(1 for x in lines if _STRUCT.match(x))
    return round(0.5 * min(1.0, chars / FULL_CHARS) + 0.5 * min(1.0, struct / FULL_LINES), 2)


def hint_check(text: str) -> tuple[str, str]:
    """投料箱“推荐为黄金样例”勾选的核对：有签章页且是终版 → golden，否则降为写法参考 writing_ref。"""
    if not _SIGN.search(text or ""):
        return "writing_ref", "核不到签章页，降为写法参考"
    if not _FINAL.search(text or ""):
        return "writing_ref", "核不到终版标记，降为写法参考"
    return "golden", "已核到签章页与终版标记"


def _existing(db: Session, slot: str, industry: str) -> list[tuple[str, float]]:
    """同章已发布的黄金样例（同行业或通用）：(编号, 分数)。"""
    rows = db.execute(select(KbItem.doc_id, KbItem.industries, KbVersion.body)
                      .join(KbVersion, KbVersion.id == KbItem.current_version_id)
                      .where(KbItem.knowledge_kind == "golden", KbItem.slot == slot, KbItem.retired.is_(False),
                             KbVersion.status == "published"))
    return [(doc, score(body)) for doc, inds, body in rows
            if not inds or industry in inds or GENERIC in inds or not industry]


def _final_body(db: Session, d: Deliverable, seq: int) -> tuple[int, str] | None:
    from ..project import revision_mining as rm

    signed = rm._signed_versions(db, d)
    s = next((x for x in d.sections if x.seq == seq), None)
    if s is None:
        return None
    v = rm._version(s, int(signed.get(str(seq), 0) or 0))
    return (v.version, v.body or "") if v is not None else None


def _eligible(p: Project) -> bool:
    return p.tier != "strict" and bool(p.flowback_allowed) and p.deleted_at is None


def on_accept(db: Session, user: User, p: Project) -> dict[str, int]:
    """验收登记后调用：逐章提名、比较，入选的记审计（result=selected）成为认可卡。返回计数。"""
    from ..project import kb_writable

    out = {"chapters": 0, "selected": 0, "dropped": 0, "skipped": 0}
    if not _eligible(p):
        return out
    product, industry, _ = kb_writable.context(db, p)
    pending = _pending_by_slot(db)
    for d in sorted(p.deliverables, key=lambda x: x.code):
        if d.status != "signed":
            continue
        for s in sorted(d.sections, key=lambda x: x.seq):
            got = _final_body(db, d, s.seq)
            if got is None:
                continue
            version, body = got
            out["chapters"] += 1
            if len(body.strip()) < MIN_CHARS or guard.check(body).blocked:
                out["skipped"] += 1
                continue
            slot = kb_writable.chapter_key(product, d.code, s.seq)
            mine = score(body)
            existing = _existing(db, slot, industry)
            held = len(existing) + pending.get(slot, 0)
            weakest = min(existing, key=lambda x: (x[1], x[0])) if existing else None
            if held < KEEP_MAX:
                result, why, replace = "selected", f"本章已有样例 {held} 份，不足 {KEEP_MAX} 份", ""
            elif weakest is not None and mine > weakest[1]:
                result, why, replace = "selected", f"优于本章最弱样例 {weakest[0]}（{weakest[1]}）", weakest[0]
            else:
                result, why, replace = "dropped", f"本章已满 {KEEP_MAX} 份且不优于现有样例", ""
            ref = _ref("golden", p.code, d.code, str(s.seq), str(version))
            audit.record(db, actor=user.username, action=ACTION, result=result, project_code=p.code,
                         ref_id=ref, project_id=p.id, deliverable_id=d.id, deliverable=d.code, seq=s.seq,
                         version=version, slot=slot, industry=industry, score=mine, held=held, why=why,
                         replace=replace, chars=len(body))
            out[result] += 1
            if result == "selected":
                pending[slot] = pending.get(slot, 0) + 1
    return out


def _decided(db: Session) -> set[int]:
    return {int(x.get("ref_id", -1)) for _, x in _details(db, (DECIDE_ACTION,))}


def _pending_by_slot(db: Session) -> dict[str, int]:
    out: dict[str, int] = {}
    for c in cards(db):
        out[c["slot"]] = out.get(c["slot"], 0) + 1
    return out


def cards(db: Session) -> list[dict[str, Any]]:
    """待认可的黄金样例提名（处理过的、项目已删除或撤回同意的不出）。"""
    done = _decided(db)
    rows: dict[int, tuple[datetime, dict[str, Any]]] = {}
    for at, x in _details(db, (ACTION,), result="selected"):
        ref = int(x.get("ref_id", -1))
        if ref not in done and ref not in rows:
            rows[ref] = (at, x)
    pids = {int(x.get("project_id", 0)) for _, x in rows.values()}
    live = {p.id for p in db.scalars(select(Project).where(Project.id.in_(pids))) if _eligible(p)} if pids else set()
    out = []
    for ref, (at, x) in rows.items():
        if int(x.get("project_id", 0)) not in live:
            continue
        out.append({"ref_id": ref, "slot": str(x.get("slot", "")), "industry": str(x.get("industry", "")),
                    "deliverable": str(x.get("deliverable", "")), "score": x.get("score"), "held": x.get("held"),
                    "why": str(x.get("why", "")), "replace": str(x.get("replace", "")), "created_at": at,
                    "title": f"黄金样例认可：{x.get('slot', '')}（{x.get('why', '')}）"})
    out.sort(key=lambda c: (-(c["score"] or 0), c["slot"], c["ref_id"]))
    return out


def _source(db: Session, ref: int) -> dict[str, Any] | None:
    for _, x in _details(db, (ACTION,), result="selected"):
        if int(x.get("ref_id", -1)) == ref:
            return x
    return None


def decide(db: Session, user: User, ref_id: int, decision: str) -> dict[str, Any]:
    """专家认可或不认可。认可：取签署稿去标识后以黄金样例投料，照常走审核。"""
    from . import intake

    if decision not in DECISIONS:
        raise DiscoveryError(422, "decision 只能是 accept 或 dismiss")
    if ref_id in _decided(db):
        raise DiscoveryError(404, "认可卡不存在或已处理")
    x = _source(db, ref_id)
    if x is None:
        raise DiscoveryError(404, "认可卡不存在或已处理")
    p = db.get(Project, int(x.get("project_id", 0)))
    if p is None or not _eligible(p):
        raise DiscoveryError(409, "来源项目已删除或客户已撤回经验积累同意，不能再收录")
    upload = 0
    if decision == "accept":
        d = db.get(Deliverable, int(x.get("deliverable_id", 0)))
        got = _final_body(db, d, int(x.get("seq", 0))) if d is not None and d.project_id == p.id else None
        if got is None or got[0] != int(x.get("version", 0)):
            raise DiscoveryError(409, "签署稿已变化，等重新提名")
        body = got[1].replace(p.code, "【客户】") if p.code else got[1]
        md = (f"# 黄金样例：{x['slot']}\n\n来源：签署终版且客户验收的交付件（六期 B61 自动提名，知识专家已认可），"
              f"行业：{x.get('industry') or GENERIC}；{x.get('why', '')}。待去标识与知识审核。\n\n{body}\n")
        g = guard.check(md)
        if g.blocked:
            audit.record(db, actor=user.username, action=DECIDE_ACTION, result="blocked", ref_id=ref_id,
                         slot=x["slot"], categories=sorted({f.kind for f in g.findings}))
            raise DiscoveryError(422, g.summary())
        try:
            res = intake.submit(db, user, f"黄金样例-{x['slot']}.md", md.encode("utf-8"), "text/markdown")
        except intake.IntakeError as e:
            raise DiscoveryError(e.status, e.detail if isinstance(e.detail, str) else "投料被拒收") from e
        upload = res.upload.id
    audit.record(db, actor=user.username, action=DECIDE_ACTION, result=decision, ref_id=ref_id, slot=x["slot"],
                 score=x.get("score"), replace=x.get("replace", ""), upload_id=upload)
    return {"ref_id": ref_id, "decision": decision, "upload_id": upload or None}


def tasks(db: Session) -> list[dict[str, Any]]:
    return [{"kind": "golden_nominate", "ref_id": c["ref_id"], "title": c["title"],
             "link": LINK.format(ref=c["ref_id"]), "hits": 0, "created_at": c["created_at"]} for c in cards(db)]


def listing(db: Session) -> dict[str, Any]:
    return {"cards": cards(db), "keep_max": KEEP_MAX}
