"""六期 B81：有效期到期自动续期（X24，docs/知识健康口径v3.4.md 第四节、docs/知识中心规划定稿.md 第十一节）。

替换“到期直接判过时”：复审日已过的现行条目先比对本周期的两类信号，再定续期还是降为过时。
- 信号（只取计数，知识侧 Agent 不读项目区）：
  签字改动 = 二期 B13 / 五期 B47 同一口径（app/kb/recheck.usage）——Agent 引用它的章节里，顾问随后删掉引用或中改、大改；
  顾问反馈 = 三期 B29 标“过时 / 不对”的条数。
  本周期 = 上一个复审日起算一个复审周期内、且晚于现行版本发布和上一次复查处理（recheck_at）。
- 没有信号：程序规则直接续期（复审日从今天起顺延一个周期），审计 outcome=renewed、by=rule。
- 有信号：经 agents/call.py 请知识审核 Agent 比对（只给条目元数据、正文和信号计数），Agent 判无异常 → 续期（by=agent）；
  判有异常、Agent 不可用、未接模型或返回无法解析 → 保守降为过时：现行版本标待复查（recheck_state=pending，
  原因以“到期复核：”开头，复用 B13 队列 = 给知识专家的复核卡），B70 对账按“过时”算。
- 二期 K7 范围内的（agent_review.eligible：公开 REF / MAP / MTD 等）照旧先由 reconfirm_agent 复查：本周期还没查完的不动，
  已顺延的自然不再到期，查出存疑（flag）的按异常处理（标待复查，B70 算过时）。
- 已在待复查队列里（pending / failed）、已下线、不是现行版本的不处理；可重复执行。
- 有异常按层分流（总成 v3.5 6.7“谁处理”，#1586）：依据层进知识管理员例外清单（ingest_run.exceptions“到期异常”），
  知识管理员可在卡内了结；方法层、实践层等仍是知识专家的复核卡（my_tasks 复审队列不含依据层到期异常）。
- 审计 kb.auto_renew 只记条目编号、版本、结论、信号计数、新复审日，不记正文、附言和项目信息。
worker 每天扫描一次（app/worker.py），也可 python -m app.cli kb-auto-renew。
资质边界：只判断知识条目是否仍可支撑差距分析与整改建议，不涉及测评或认证结论。
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ..agents import call
from ..core import audit
from ..core.db import aware, utcnow
from ..models import AuditLog, KbItem, KbVersion, KnowledgeFeedback
from ..services import gateway
from . import agent_review as ar
from . import meta, recheck, reconfirm_agent

ACTION = "kb.auto_renew"
REASON = "到期复核："
BAD_RATINGS = ("outdated", "wrong")
OUTPUT_RULES = """
本次任务（六期 B81 到期续期）：条目复审日已到，平台给出本周期的信号计数。请判断条目内容是否仍可继续使用：
签字改动多、顾问反馈“过时 / 不对”集中、或正文本身已明显不合时宜的，判有异常。
只输出一个 JSON 对象：{"renew": true 或 false, "reason": "一句话理由，不超过 80 字"}，不要输出其他内容。
"""


@dataclass(frozen=True)
class Signals:
    removed: int = 0        # 顾问删掉 Agent 引用的章节数
    rewritten: int = 0      # 顾问保留引用但中改、大改的章节数
    feedback: int = 0       # 顾问反馈“过时 / 不对”条数

    @property
    def any(self) -> bool:
        return bool(self.removed or self.rewritten or self.feedback)

    def text(self) -> str:
        return f"签字改动 {self.removed + self.rewritten} 处（删引用 {self.removed}、改写 {self.rewritten}），顾问反馈“过时 / 不对” {self.feedback} 条"


def basis_expiry(v: KbVersion) -> bool:
    """依据层的到期异常（待复查且原因以“到期复核：”开头）：归知识管理员例外清单，不给知识专家出复核卡。"""
    return (v.recheck_state in recheck.OPEN_STATES and (v.recheck_reason or "").startswith(REASON)
            and meta.layer_of(v.item.doc_type, v.item.knowledge_kind) == "依据")


def cycle_start(v: KbVersion) -> datetime:
    """本周期起点：上一个复审日往前一个周期，且不早于现行版本发布、上一次复查处理。"""
    rd = v.review_date or date.today()
    start = meta.add_months(rd, -meta.review_months(v.item.layer, v.item.doc_type))
    cands = [datetime.combine(start, time.min, tzinfo=UTC), aware(v.published_at), aware(v.recheck_at)]
    return max(t for t in cands if t is not None)


def signals(db: Session, v: KbVersion) -> Signals:
    since = cycle_start(v)
    doc_id = v.item.doc_id
    u = recheck.usage(db, since, {doc_id: since}).get(doc_id)
    fb = db.scalar(select(func.count()).select_from(KnowledgeFeedback)
                   .where(KnowledgeFeedback.doc_id == doc_id, KnowledgeFeedback.rating.in_(BAD_RATINGS),
                          KnowledgeFeedback.updated_at >= since)) or 0
    return Signals(len(u.removed) if u else 0, len(u.rewritten) if u else 0, int(fb))


def due(db: Session, today: date | None = None) -> list[KbVersion]:
    today = today or date.today()
    return list(db.scalars(
        select(KbVersion).join(KbItem, KbItem.current_version_id == KbVersion.id)
        .where(KbVersion.status == "published", KbItem.retired.is_(False), KbVersion.review_date < today,
               KbVersion.recheck_state.not_in(recheck.OPEN_STATES))
        .options(selectinload(KbVersion.item), selectinload(KbVersion.reviews))
        .order_by(KbVersion.review_date, KbVersion.id)))


def _message(v: KbVersion, s: Signals) -> str:
    i = v.item
    head = [f"条目：{i.doc_id} v{v.version}《{v.title}》", f"层级：{i.layer}　类型：{i.doc_type}",
            f"复审日：{v.review_date.isoformat() if v.review_date else '未设'}"]
    if v.ref_document:
        head.append(f"依据：{v.ref_document} {v.ref_version}（状态 {v.ref_status or '未标'}）")
    return "\n".join([*head, f"本周期信号：{s.text()}", "", "正文：", v.body or ""])


def _agent(db: Session, v: KbVersion, s: Signals) -> tuple[bool | None, str, str, str]:
    """返回 (续期 True / 异常 False / 判不了 None, 理由, 提示词版本, 模型)。"""
    try:
        doc = call.load(db, ar.AGENT)
    except call.AgentUnavailable:
        return None, "知识审核 Agent 未登记、已停用或 md 缺失", "", ""
    try:
        r = call.call(db, ar.AGENT, _message(v, s), actor=ar.AGENT, doc=doc, extra=OUTPUT_RULES, level=ar.LEVEL,
                      parse=call.json_object, role="review")
    except gateway.BlockedError:
        return None, "条目含机密级内容，未发送给模型", doc.version, ""
    except (gateway.GatewayError, call.OutputInvalid):
        return None, "模型调用失败或返回无法解析", doc.version, ""
    if r.completion.demo or not isinstance(r.data, dict) or not isinstance(r.data.get("renew"), bool):
        return None, "未接入模型或未给出结论", doc.version, r.completion.model
    return r.data["renew"], str(r.data.get("reason") or "")[:80], doc.version, r.completion.model


def run(db: Session, v: KbVersion, today: date | None = None) -> str:
    """处理一个到期版本，返回 renewed（已续期）/ flagged（降为过时、出复核卡）/ waiting（等 K7 复查）/ skipped。"""
    today = today or date.today()
    item = v.item
    if (v.status != "published" or item.retired or item.current_version_id != v.id or v.review_date is None
            or v.review_date >= today or v.recheck_state in recheck.OPEN_STATES):
        return "skipped"
    s = signals(db, v)
    renew: bool | None
    by, note, prompt_version, model = "rule", "", "", ""
    rec = reconfirm_agent._record(db, v) if ar.eligible(v) else None
    if ar.eligible(v) and (rec is None or rec.decision == "queued" or not reconfirm_agent._checked_this_cycle(db, v)):
        return "waiting"                                   # K7 范围：等知识审核 Agent 本周期复查
    if rec is not None and rec.decision == "flag":
        by, renew, note = "reconfirm", False, "知识审核 Agent 复查存疑"
    elif not s.any:
        renew = True
    else:
        by = "agent"
        renew, note, prompt_version, model = _agent(db, v, s)
    old = v.review_date
    if renew:
        v.review_date = meta.default_review_date(item.layer, today, item.doc_type)
        outcome = "renewed"
    else:
        tail = note or ("知识审核 Agent 判有异常" if renew is False else "需人工复核")
        v.recheck_state, v.recheck_at = "pending", utcnow()
        v.recheck_reason = f"{REASON}{s.text()}；{tail}"[:200]
        outcome = "flagged"
    db.commit()
    audit.record(db, actor="platform", action=ACTION, result="allowed", doc_id=item.doc_id, version=v.version,
                 outcome=outcome, by=by, removed=s.removed, rewritten=s.rewritten, feedback=s.feedback,
                 old_review_date=old.isoformat(), review_date=v.review_date.isoformat() if v.review_date else "",
                 prompt_version=prompt_version, model=model)
    return outcome


def summary(db: Session, days: int = 30, now: datetime | None = None) -> dict[str, int]:
    """#1188 D27：知识运营 › 运营指标“保鲜 · 到期续期”——近 days 天自动续期与转复核计数（读 kb.auto_renew 审计，
    只出数字）；pending = 当前已到期、还没处理（含等知识审核 Agent 复查）的条目数。"""
    now = now or utcnow()
    since = now - timedelta(days=days)
    out = {"days": days, "handled": 0, "renewed": 0, "flagged": 0, "by_rule": 0, "by_agent": 0}
    for text in db.scalars(select(AuditLog.detail).where(AuditLog.action == ACTION, AuditLog.at >= since,
                                                         AuditLog.at <= now)):
        d = json.loads(text or "{}")
        if d.get("outcome") not in ("renewed", "flagged"):
            continue
        out["handled"] += 1
        out[d["outcome"]] += 1
        if d["outcome"] == "renewed":
            out["by_rule" if d.get("by") == "rule" else "by_agent"] += 1
    out["pending"] = len(due(db, now.date()))
    return out


def scan(db: Session, today: date | None = None) -> dict[str, list[str]]:
    """扫描到期条目（可重复执行），按结论返回条目编号。"""
    out: dict[str, list[str]] = {"renewed": [], "flagged": [], "waiting": []}
    for v in due(db, today):
        res = run(db, v, today)
        if res in out:
            out[res].append(v.item.doc_id)
    return out
