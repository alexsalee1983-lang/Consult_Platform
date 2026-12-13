"""六期 B59：依据换版 / 废止当天降级并自动复审（docs/知识中心整体架构.md v3.2 第 5.5 节，负责人 12-03 晚同意、12-04“ok”）。

触发：依据（L4）现行状态切成已被替代或已废止并发布的那一刻——B26 法规生命周期（worker 每日、采集批次回传入库后
kb.basis_sweep 当天再跑一次）、B5 依据变更登记 --apply。它们只排后台任务 kb.basis_downgrade（编号和状态，不带正文）。

kb.basis_downgrade（downgrade）：
- 引用该依据的条目（同 B26 受影响清单：正文或依据字段写了该文件名称或文号的其他条目）现行版本标待复查
  （recheck_state=pending，原因以“依据已变：”开头，复用 B13 队列）：B70 对账即按“过时”算（新鲜度不合格），
  检索结果标“依据已变”（search.Hit.basis_changed），在办未签署章节按 9.3 标需更新（kb_impact，章节在降级之后改写即消失），
  复审任务进“我的任务”并派给条目负责人（my_tasks.recheck_assignee）。已在复查队列里的不重复标。
- 解读、映射（REF / MAP）另排 kb.basis_redraft：知识建设与萃取 Agent 经 agents/call.py 按新版起草修订稿，
  建待审版本走双人审核；专家认可发布后新现行版本没有待复查标记，等级随之恢复。
- 有替代文件而库里没有的，当天进缺口池排取新版（复用 B41 外部变化信号 gap_loop._basis_signals）。
- 当天知识健康快照按 B70 对账重算（health_snapshot.take(refresh=True)）；依据废止且无替代的，
  对账里该条款只剩“过时”供给，按章节规则进“⛔不能写”。
审计 kb.basis_downgrade / kb.basis_redraft 只记编号、计数、模型和长度，不记文件名称和正文。不新增依赖、不改表结构。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agents import call
from ..core import audit
from ..core.db import utcnow
from ..models import KbItem, KbVersion
from ..services import gateway, guard, jobs
from . import meta
from .recheck import OPEN_STATES

KIND = "kb.basis_downgrade"
REDRAFT_KIND = "kb.basis_redraft"
SWEEP_KIND = "kb.basis_sweep"
REASON = "依据已变："
OFF = ("repealed", "superseded")
REDRAFT_TYPES = ("REF", "MAP")             # 解读、映射：Agent 先起草修订稿
AGENT = "kb-builder"
AGENT_ACTOR = "agent:kb-builder"
MAX_BODY = 6000
REDRAFT_RULES = """

---

# 平台调用说明：依据换版后修订知识条目（本次只起草修订稿，专家认可后才发布）

输入是一条已发布的解读或映射条目，以及它引用的依据的变化（已被替代或已废止，有新版时附新版原文）。
请按新版改写这条条目的正文：
1. 条款号、标准编号、文件名、版本号只能取自输入里给出的原文；新版原文没给的不要凭记忆补写，写“待按新版核对”。
2. 依据已废止且没有替代的，删去据此提出的要求，或写明“原依据已废止，待专家确认是否保留”。
3. 不写任何客户、项目、人员信息；不出具测评、认证结论，只写差距分析、符合性初判、整改建议的口径。
4. 只输出修订后的正文（Markdown，以“## ”小节标题开头），不要输出元数据和其他说明。"""


@dataclass
class Result:
    basis: list[str] = field(default_factory=list)
    marked: list[str] = field(default_factory=list)
    already: list[str] = field(default_factory=list)
    redraft: list[str] = field(default_factory=list)
    acquire: int = 0


def flagged(v: KbVersion | None) -> bool:
    """现行版本因依据换版 / 废止降级、复审还没处理完。"""
    return bool(v is not None and v.recheck_state in OPEN_STATES and (v.recheck_reason or "").startswith(REASON))


def enqueue(db: Session, changes: list[dict], day: date, *, actor: str) -> int | None:
    """依据状态切换的发布方调用：只放编号与状态。没有作废类变化时不排。"""
    rows = [{"doc_id": c["doc_id"], "status": c["status"], "replaced_by": (c.get("replaced_by") or "")[:200]}
            for c in changes if c.get("status") in OFF]
    if not rows:
        return None
    return jobs.enqueue(db, KIND, {"changes": rows, "day": day.isoformat()}, created_by=actor, max_attempts=3)


def _open_draft(db: Session, item_id: int) -> bool:
    return db.scalar(select(KbVersion.id).where(KbVersion.item_id == item_id,
                                                KbVersion.status.in_(("draft", "in_review"))).limit(1)) is not None


def downgrade(db: Session, changes: list[dict], day: date, *, actor: str = "platform",
              recompute: bool = True) -> Result:
    from . import gap_loop, gap_pool
    from . import reg_lifecycle as rl

    out = Result()
    repls: set[str] = set()
    now = utcnow()
    for ch in changes:
        if ch.get("status") not in OFF:
            continue
        basis = db.scalar(select(KbItem).where(KbItem.doc_id == ch["doc_id"]))
        if basis is None or basis.current_version_id is None:
            continue
        bv = db.get(KbVersion, basis.current_version_id)
        if bv is None:
            continue
        out.basis.append(basis.doc_id)
        if ch["status"] == "superseded" and ch.get("replaced_by"):
            repls.add(str(ch["replaced_by"]).strip()[:200])
        note = f"{REASON}{basis.doc_id} {meta.REF_STATUSES[ch['status']]}" + (
            f"，新版 {ch['replaced_by']}" if ch.get("replaced_by") else "，无替代") + "，请按新版复审"
        for doc_id in rl._citing_items(db, bv, basis.id):
            item = db.scalar(select(KbItem).where(KbItem.doc_id == doc_id))
            if item is None or item.retired or item.current_version_id is None:
                continue
            v = db.get(KbVersion, item.current_version_id)
            if v is None or doc_id in out.marked or doc_id in out.already:
                continue
            if v.recheck_state in OPEN_STATES:
                out.already.append(doc_id)
                continue
            v.recheck_state, v.recheck_at, v.recheck_reason = "pending", now, note[:200]
            out.marked.append(doc_id)
            if item.doc_type in REDRAFT_TYPES and not _open_draft(db, item.id):
                db.flush()
                jobs.enqueue(db, REDRAFT_KIND, {"version_id": v.id, "basis": basis.doc_id}, created_by=actor,
                             max_attempts=2)
                out.redraft.append(doc_id)
    db.commit()
    if repls:                                         # 有新版而库里没有：当天进缺口池排取新版（B41 外部变化）
        sigs, need, _ = gap_loop._basis_signals(db, day)
        pick = [s for s in sigs if s.kind == "external" and s.key in repls]
        if pick:
            gap_pool.record(db, pick)
            gap_loop._set_need(db, {s.key: need[s.key] for s in pick if s.key in need})
            out.acquire = len({s.key for s in pick})
    if recompute and out.basis:
        from . import health_snapshot

        health_snapshot.take(db, day, actor=actor, refresh=True)
    if out.basis:
        audit.record(db, actor=actor, action=KIND, result="allowed", day=day.isoformat(),
                     basis=out.basis[:200], marked=out.marked[:200], already=len(out.already),
                     redraft=len(out.redraft), acquire=out.acquire)
    return out


def _new_basis_text(db: Session, replaced_by: str) -> str:
    """库里已有的新版依据原文（公开资料），按文件名或文号找现行条目，最多取几条。"""
    if not replaced_by:
        return ""
    rows = db.scalars(select(KbVersion).join(KbItem, KbItem.current_version_id == KbVersion.id)
                      .where(KbItem.layer == "L4", KbItem.retired.is_(False),
                             (KbVersion.ref_document == replaced_by) | (KbVersion.ref_code == replaced_by))
                      .order_by(KbItem.doc_id).limit(5)).all()
    return "\n\n".join(v.body for v in rows)[:MAX_BODY]


def redraft(db: Session, version_id: int, basis_doc_id: str) -> str:
    """Agent 按新版起草修订稿，建待审版本。返回 drafted / skipped（已不在范围或已有草稿）/ demo / blocked / error。"""
    from .items import VersionContent, create_draft

    v = db.get(KbVersion, version_id)
    if v is None or v.item.retired or v.item.current_version_id != v.id or _open_draft(db, v.item_id):
        return "skipped"
    item = v.item
    basis = db.scalar(select(KbItem).where(KbItem.doc_id == basis_doc_id))
    bv = db.get(KbVersion, basis.current_version_id) if basis is not None and basis.current_version_id else None
    if bv is None:
        return "skipped"
    repl = (bv.ref_replaced_by or "").strip()
    new_text = _new_basis_text(db, repl)
    prompt = (f"条目：{item.doc_id} {v.title}\n\n## 现行正文\n\n{v.body[:MAX_BODY]}\n\n"
              f"## 依据变化\n\n《{bv.ref_document}》{bv.ref_code} 现行状态：{meta.REF_STATUSES.get(bv.ref_status, '')}"
              + (f"，替代文件：{repl}" if repl else "，无替代文件")
              + (f"\n\n## 新版原文（节选）\n\n{new_text}" if new_text else ""))
    if guard.check(prompt).blocked:
        audit.record(db, actor=AGENT_ACTOR, action=REDRAFT_KIND, result="blocked", doc_id=item.doc_id,
                     version=v.version, reason="guard")
        return "blocked"
    try:
        out = call.call(db, AGENT, prompt, actor=AGENT_ACTOR, doc=call.load(db, AGENT), extra=REDRAFT_RULES,
                        level="reasoning").completion
    except (gateway.GatewayError, call.AgentUnavailable) as e:
        audit.record(db, actor=AGENT_ACTOR, action=REDRAFT_KIND, result="error", doc_id=item.doc_id,
                     version=v.version, error=type(e).__name__)
        return "error"
    if out.demo:
        return "demo"
    body = re.sub(r"^```\w*\n|\n```$", "", out.text.strip()).strip()
    if not body:
        return "skipped"
    c = VersionContent(title=v.title, body=body, source_type=v.source_type, source_detail=v.source_detail,
                       summary=v.summary, applicability=v.applicability,
                       change_note=f"依据换版：{basis_doc_id} 已{meta.REF_STATUSES.get(bv.ref_status, '变化')}，"
                                   "知识建设与萃取 Agent 按新版起草的修订稿，待专家认可",
                       ref_document=v.ref_document, ref_version=v.ref_version, ref_status=v.ref_status,
                       ref_code=v.ref_code, ref_replaced_by=v.ref_replaced_by, ref_replaces=v.ref_replaces,
                       ref_amends=v.ref_amends, effective_date=v.effective_date, repeal_date=v.repeal_date,
                       review_date=v.review_date, model=out.model)
    nv = create_draft(db, item, c, created_by=AGENT_ACTOR)
    nv.deid_status, nv.deid_report_id, nv.upload_id = v.deid_status, v.deid_report_id, v.upload_id
    nv.status, nv.submitted_by, nv.submitted_at = "in_review", AGENT_ACTOR, utcnow()
    db.commit()
    audit.record(db, actor=AGENT_ACTOR, action=REDRAFT_KIND, result="allowed", doc_id=item.doc_id,
                 version=nv.version, basis=basis_doc_id, model=out.model, length=len(body))
    return "drafted"


@jobs.handler(KIND)
def _job(payload: dict, ctx: jobs.JobContext) -> None:
    from ..core.db import SessionLocal

    with SessionLocal() as db:
        downgrade(db, list(payload.get("changes") or []), date.fromisoformat(payload["day"]), actor=ctx.created_by)


@jobs.handler(REDRAFT_KIND)
def _redraft_job(payload: dict, ctx: jobs.JobContext) -> None:
    from ..core.db import SessionLocal

    with SessionLocal() as db:
        redraft(db, int(payload["version_id"]), str(payload.get("basis") or ""))


@jobs.handler(SWEEP_KIND)
def _sweep_job(payload: dict, ctx: jobs.JobContext) -> None:
    """采集批次回传入库后当天再跑一次 B26：新依据带的替代关系当天生效，作废类变化随即排 kb.basis_downgrade。"""
    from ..core.db import SessionLocal
    from . import reg_lifecycle

    with SessionLocal() as db:
        reg_lifecycle.run(db, date.fromisoformat(payload["day"]) if payload.get("day") else date.today(),
                          actor=ctx.created_by)
