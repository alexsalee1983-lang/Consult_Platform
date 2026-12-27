"""非 SRC 在审条目依据为空先交知识审核 Agent 补全（issue 2055，接 #1986 / #2030；负责人 12-22：“知识审核Agent要干活，别把事情都扔给人工”）。

- 触发（needs）：知识审核 Agent 审完，收录标准“有依据或证据”没过、引用待核（程序规则 citations），或类型问题里用途、输入、
  步骤没答；只限第二级自动发布范围（agent_review.eligible），GLD / TPL / POL 仍由知识专家拍板，SRC 走 source_fill。
  程序规则里有机密级、资质用语，或收录判定为“不收 / 合并为印证”的不补（补依据救不了）。
- 补全（attempt）：平台按条目的依据文件、标题、摘要检索已发布的依据原文和解读（SRC / REF，只取已发布现行版本），把候选连同
  条目交 kb-reviewer（经 agents/call.py → gateway，role="review"，不授权工具），Agent 只返回 JSON：挑哪几条候选、各摘一句原文，
  没答的问题按条目原文逐字摘出。程序再核：挑的必须在候选里、摘句在候选原文里逐字出现、补的答案在条目正文里逐字出现。
  核过的追加到正文（“要点（按条目原文整理）”“依据”两节），依据文件为空时补上，候选来源里的白名单网址补进来源说明。
- 补完重走（agent_review.run(refill=...)）：程序规则、两家模型七项检查和收录判定再来一遍，过了照常自动发布或抽检
  （auto_review / sample_state）；自动发布暂停期间补全通过的也转人工，并写明原因。没过、或补不出来的才转人工，
  审核意见里写 Agent 做了什么、卡在哪一步（findings.evidence_fill）。
- 来源网址：补完仍没有白名单网址的，记 findings.evidence_fill.source_url="missing"，例外清单单列“补依据后缺白名单来源网址”。
- 积压回扫（backlog / backfill，CLI kb-evidence-fill-backfill）：在审、已有 Agent 审核记录、还没补过的版本，按上面口径各排一个
  kb.evidence_fill；已有排队中或执行中的同版本任务的不再排（#2110，单列“已在队列”）；--dry-run 按原因计数。
- 吞吐（#2110）：kb.evidence_fill 默认走批量道（JOB_BULK_KINDS），worker 按 JOB_BULK_WORKERS 开几个线程并发领取，
  不占日常道；重复排队用 CLI jobs-dedup 清理。
- 审计 kb.evidence_fill / kb.evidence_fill_backfill 只记编号、版本、要补的键、计数、卡住的步骤，不记原文和标题。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..agents import call
from ..core import audit
from ..core.db import utcnow
from ..models import AuditLog, KbItem, KbReview, KbVersion, User
from ..services import gateway, guard, jobs
from . import compliance_auto, meta, source_fill
from . import intake_criteria as ic

JOB = "kb.evidence_fill"
EXPERT_TYPES = ("GLD", "TPL", "POL")          # 专家类：按代码口径由知识专家拍板，不补
BASIS_TYPES = ("SRC", "REF")
FILLABLE_RULES = ("citations", "metadata")    # 补依据能补上的程序规则；机密级、资质用语不补
ANSWER_KEYS = ("purpose", "inputs", "structure", "steps")   # 用途、输入、步骤（方法模板 structure、公司做法 steps）
MAX_CANDIDATES = 6
MAX_SOURCE = 1_500
MAX_BODY = 8_000
MAX_QUOTE = 200
NEED_LABELS = {"evidence": "依据或证据", "purpose": "用途", "inputs": "输入", "structure": "步骤或结构", "steps": "步骤"}
STUCK = {"agent": "Agent 不可用或拿不准", "no_basis": "已发布依据里检索不到相近依据",
         "quote": "Agent 挑的依据或摘句在依据原文里核对不上", "answers": "没答的问题在条目原文里找不到",
         "confidential": "材料含机密级内容，未发送给模型", "review": "补全后复审仍未通过",
         "paused": "补全后复审通过，因自动发布暂停转人工"}
OUTPUT_RULES = """
---
# 平台调用说明（补依据、补齐没答的问题）
本次不是条目审核：待审条目缺依据，或类型问题没答。请**只根据给出的材料**，**只输出一个 JSON 对象**：
{"basis": [{"doc_id": "候选依据的 KB 编号", "quote": "从该候选原文逐字摘的一句，不超过 80 字"}],
 "answers": {"没答的问题的键": "从待补条目正文里逐字摘出的句子"}, "sure": true, "note": "一句话说明"}
basis 只能从“候选依据”里挑真正支撑本条的，候选里没有就给 []；answers 只能摘条目正文里已有的话，正文没有就留空串。
不要编造编号、原文或做法，平台会逐字核对；拿不准 sure 写 false。"""


@dataclass
class Record:
    need: list[str]
    done: list[str] = field(default_factory=list)
    stuck: list[str] = field(default_factory=list)
    basis: list[str] = field(default_factory=list)          # 挂上的依据 KB 编号
    answers: list[str] = field(default_factory=list)        # 补齐的问题键
    source_url: str = ""                                    # ok / missing
    model: str = ""
    guard: dict[str, int] = field(default_factory=dict)    # #2143：机密级卡点的命中类别 → 次数（不记原文）
    at: str = ""                                            # #2117：补依据的时间（UTC ISO），no_basis 遇新依据重排用

    @property
    def ok(self) -> bool:
        return not self.stuck

    def to_json(self) -> dict:
        return {"need": self.need, "done": self.done, "stuck": self.stuck, "basis": self.basis,
                "answers": self.answers, "source_url": self.source_url, "model": self.model,
                "at": self.at, **({"guard": self.guard} if self.guard else {})}

    def card(self) -> str:
        """人工卡上的一句：Agent 做了什么、卡在哪一步。"""
        head = "知识审核 Agent 补依据：" + ("；".join(self.done) or "未完成")
        return head + ("；卡在：" + "、".join(STUCK[k] for k in self.stuck) if self.stuck else "")


def needs(v: KbVersion, findings: dict, failed: list[str]) -> list[str]:
    """要补的键（evidence / purpose / inputs / structure / steps）；不适用返回空。"""
    from . import agent_review

    item = v.item
    if item.doc_type in EXPERT_TYPES or item.doc_type == "SRC" or not agent_review.eligible(v):
        return []
    if findings.get("agent", "ok") != "ok" or set(failed) - set(FILLABLE_RULES):
        return []
    if (findings.get("verdict") or {}).get("verdict") in ("reject", "merge"):
        return []
    intake = findings.get("intake") or {}
    ev = (intake.get("criteria") or {}).get("evidenced")
    answers = intake.get("answers") or {}
    out = []
    if (isinstance(ev, dict) and not ev.get("pass")) or answers.get("evidence") is False or "citations" in failed:
        out.append("evidence")
    return out + [k for k in ANSWER_KEYS if answers.get(k) is False]


def _searcher() -> User:
    """检索用的身份：不是知识角色（只看已发布、未下线、不受限的现行版本），不入库。"""
    from . import agent_review

    return User(username=agent_review.REVIEWER)


def candidates(db: Session, v: KbVersion) -> list[dict]:
    """平台检索已发布的依据原文、解读（SRC / REF）作为候选；检索出错按没有候选处理。"""
    from . import search

    query = " ".join(x for x in (v.title, v.summary) if x and x.strip())[:300]
    ref = (v.ref_document or "").strip()
    if not (query.strip() or ref):
        return []
    try:   # 条目写了所解读的文件：该文件加权并优先取它的条款（库里别的文件同名条款多时不被挤出候选）
        hits = search.basis(db, _searcher(), query or ref, ref_document=ref, boost_refs=(ref,) if ref else (),
                            limit=MAX_CANDIDATES * 2)["items"]
    except (search.SearchError, gateway.GatewayError):
        return []
    out: list[dict] = []
    for h in hits:
        item = db.scalar(select(KbItem).where(KbItem.doc_id == h["doc_id"]))
        cur = db.get(KbVersion, item.current_version_id) if item is not None and item.current_version_id else None
        if (item is None or cur is None or item.retired or item.doc_type not in BASIS_TYPES or cur.status != "published"
                or item.id == v.item_id or any(c["doc_id"] == item.doc_id for c in out)):
            continue
        out.append({"doc_id": item.doc_id, "doc_type": item.doc_type, "title": cur.title,
                    "citation": h.get("citation") or cur.title, "ref_document": cur.ref_document or "",
                    "body": cur.body[:MAX_SOURCE], "urls": compliance_auto.URL_RE.findall(cur.source_detail or "")})
        if len(out) >= MAX_CANDIDATES:
            break
    return out


def _message(v: KbVersion, need: list[str], cands: list[dict]) -> str:
    kind = ic.kind_of(v.item.doc_type, v.item.knowledge_kind)
    qs = dict(ic.QUESTIONS[kind][1]) if kind else {}
    asks = [f"- {k}：{qs.get(k, NEED_LABELS[k])}" for k in need if k != "evidence"]
    blocks = "\n\n".join(f"## [{c['doc_id']}] {c['citation']}\n{c['body']}" for c in cands) or "（没有候选）"
    return (f"# 待补条目\n交付物类型：{v.item.doc_type}　标题：{v.title}\n摘要：{v.summary}\n适用条件：{v.applicability}\n"
            f"依据文件：{v.ref_document}\n\n## 正文\n{v.body[:MAX_BODY]}\n\n# 要补的\n"
            + ("- 依据：从候选依据里挑出支撑本条的，各摘一句原文\n" if "evidence" in need else "")
            + "\n".join(asks) + f"\n\n# 候选依据（平台从已发布的依据原文、解读里检索）\n{blocks}")


def _ask(db: Session, v: KbVersion, need: list[str], cands: list[dict]) -> tuple[str, dict, str]:
    from . import agent_review

    try:
        doc = call.load(db, agent_review.AGENT)
        r = call.call(db, agent_review.AGENT, _message(v, need, cands), actor=agent_review.AGENT, doc=doc,
                      extra=OUTPUT_RULES, parse=call.json_object, role="review",
                      exclude_families=[d] if (d := agent_review.draft_family(v)) else ())
    except call.AgentUnavailable:
        return "agent", {"note": "知识审核 Agent 未登记、已停用或 md 缺失"}, ""
    except gateway.BlockedError:
        return "confidential", {}, ""
    except gateway.GatewayError:
        return "agent", {"note": "模型调用失败"}, ""
    except call.OutputInvalid as e:
        return "agent", {"note": "Agent 返回格式无法解析"}, e.completion.model
    if r.completion.demo:
        return "agent", {"note": "未接入模型（演示模式）"}, r.completion.model
    return "ok", r.data, r.completion.model


def check(v: KbVersion, need: list[str], reply: dict, cands: list[dict]) -> tuple[list[tuple[dict, str]], dict, list[str]]:
    """程序复核：返回 (挂上的 (候选, 摘句), 补齐的 {键: 句子}, 卡住的步骤)。"""
    by_id = {c["doc_id"]: c for c in cands}
    basis: list[tuple[dict, str]] = []
    for b in reply.get("basis") or []:
        if not isinstance(b, dict):
            continue
        c, quote = by_id.get(str(b.get("doc_id") or "")), str(b.get("quote") or "").strip()
        if c is not None and quote and len(quote) <= MAX_QUOTE and source_fill.in_text(quote, c["body"]) \
                and all(x[0] is not c for x in basis):
            basis.append((c, quote))
    raw = reply.get("answers")
    if not isinstance(raw, dict):
        raw = {}
    answers = {k: str(raw.get(k) or "").strip() for k in need if k != "evidence"}
    answers = {k: s for k, s in answers.items() if s and len(s) <= MAX_QUOTE * 2 and source_fill.in_text(s, v.body)}
    stuck = []
    if reply.get("sure") is not True:
        stuck.append("agent")
    if "evidence" in need and not basis:
        stuck.append("quote")
    if any(k != "evidence" and k not in answers for k in need):
        stuck.append("answers")
    return basis, answers, stuck


def apply(db: Session, v: KbVersion, basis: list[tuple[dict, str]], answers: dict) -> list[str]:
    """把核过的补全写进待审版本（不提交）；返回补进来源说明的网址。"""
    kind = ic.kind_of(v.item.doc_type, v.item.knowledge_kind)
    qs = dict(ic.QUESTIONS[kind][1]) if kind else {}
    parts = [v.body.rstrip()]
    if answers:
        parts.append("## 要点（按条目原文整理）\n" + "\n".join(
            f"- {qs.get(k, NEED_LABELS[k]).split('：')[0].split('（')[0]}：{s}" for k, s in answers.items()))
    if basis:
        parts.append("## 依据\n" + "\n".join(f"- {c['citation']}：“{q}”" for c, q in basis))
    v.body = "\n\n".join(parts)
    if basis and not (v.ref_document or "").strip():
        v.ref_document = next((c["ref_document"] for c, _ in basis if c["ref_document"]), "")[:200]
    added = []
    for c, _ in basis:
        for u in c["urls"]:
            u = u.rstrip(".,")
            if u not in (v.source_detail or "") and compliance_auto.whitelisted(db, u):
                new = f"{(v.source_detail or '').strip()} {u}".strip()
                if len(new) <= 300:
                    v.source_detail = new
                    added.append(u)
    return added


def source_url_ok(db: Session, v: KbVersion) -> bool:
    urls = compliance_auto._urls(db, v)
    return bool(urls) and all(compliance_auto.whitelisted(db, u) for u in urls)


def attempt(db: Session, v: KbVersion, need: list[str]) -> Record:
    """检索候选 → 交 Agent → 程序复核 → 写入（提交）。返回记录；ok 时调用方重走 agent_review.run(refill=...)。"""
    rec = Record(need=need, at=utcnow().isoformat())
    text = f"{v.title}\n{v.summary}\n{v.applicability}\n{v.body}"
    g = guard.check(text)
    if g.blocked:
        rec.stuck = ["confidential"]
        rec.guard = g.counts()
    else:
        cands = candidates(db, v) if "evidence" in need else []
        if "evidence" in need and not cands:
            rec.stuck = ["no_basis"]
            rec.done.append("检索已发布依据原文与解读，没有候选")
        else:
            if cands:
                rec.done.append(f"检索到 {len(cands)} 条候选依据")
            status, reply, rec.model = _ask(db, v, need, cands)
            if status != "ok":
                rec.stuck = [status]
                if reply.get("note"):
                    rec.done.append(str(reply["note"])[:100])
            else:
                basis, answers, rec.stuck = check(v, need, reply, cands)
                if not rec.stuck:
                    added = apply(db, v, basis, answers)
                    rec.basis = [c["doc_id"] for c, _ in basis]
                    rec.answers = list(answers)
                    if basis:
                        rec.done.append(f"挂上依据 {len(basis)} 条（{'、'.join(rec.basis)}）")
                    if answers:
                        rec.done.append("按条目原文补齐：" + "、".join(NEED_LABELS[k] for k in answers))
                    if added:
                        rec.done.append(f"补来源网址 {len(added)} 个")
                    db.commit()
    rec.source_url = "ok" if source_url_ok(db, v) else "missing"
    if rec.source_url == "missing":
        rec.done.append("来源仍缺白名单网址，已列入例外清单")
    audit.record(db, actor="agent:kb-reviewer", action="kb.evidence_fill", result="allowed", doc_id=v.item.doc_id,
                 version=v.version, need=need, basis=len(rec.basis), answers=rec.answers, stuck=rec.stuck,
                 source_url=rec.source_url, model=rec.model)
    return rec


def _agent_review(v: KbVersion):
    from . import agent_review

    return next((r for r in v.reviews if r.review_role == agent_review.ROLE and r.reviewer == agent_review.REVIEWER),
                None)


def _naive(x: datetime) -> datetime:
    return x.replace(tzinfo=None) if x.tzinfo is not None else x


def latest_basis(db: Session) -> datetime | None:
    """#2117：最近一次发布依据（SRC / REF）的时间。"""
    return db.scalar(select(func.max(KbVersion.published_at)).join(KbItem, KbItem.id == KbVersion.item_id)
                     .where(KbItem.doc_type.in_(BASIS_TYPES), KbVersion.status == "published"))


def basis_retry(r: KbReview, findings: dict, latest: datetime | None) -> bool:
    """#2117：上次补依据只卡在“检索不到相近依据”（no_basis），且之后有新发布的 SRC / REF，就重新补一次。
    卡点时间取 evidence_fill.at，旧记录没有就取审核意见时间。"""
    ef = findings.get("evidence_fill") or {}
    if list(ef.get("stuck") or []) != ["no_basis"] or latest is None:
        return False
    try:
        at = datetime.fromisoformat(str(ef["at"])) if ef.get("at") else r.created_at
    except ValueError:
        at = r.created_at
    return at is None or _naive(latest) > _naive(at)


SKIPPED = {"not_in_review": "不在待审", "no_review": "没有 Agent 审核记录", "done": "已补过",
           "no_need": "无须补"}


def run(db: Session, v: KbVersion) -> str:
    """积压回扫的一条：按已有 Agent 审核意见判断要补什么，补上就重走审核，补不上在原审核意见上写明。返回结果。"""
    return _run(db, v)[0]


def _run(db: Session, v: KbVersion) -> tuple[str, str]:
    """返回 (去向, 空跑原因 SKIPPED 的键；没空跑为空串)。"""
    from . import agent_review

    if v.status != "in_review":
        return "skipped", "not_in_review"
    r = _agent_review(v)
    findings = dict(r.findings or {}) if r is not None else {}
    if r is None:
        return "skipped", "no_review"
    if "evidence_fill" in findings and not basis_retry(r, findings, latest_basis(db)):
        return "skipped", "done"
    need = needs(v, findings, list(findings.get("rules_failed") or []))
    if not need:
        return "skipped", "no_need"
    rec = attempt(db, v, need)
    if rec.ok:
        out = agent_review.run(db, v, refill=rec)
        if out.status == "published":
            return ("sampled" if out.sampled else "published"), ""
        return ("paused" if out.status == "manual" and rec.stuck == ["paused"] else out.status), ""
    r.findings = {**findings, "evidence_fill": rec.to_json()}
    r.comment = f"{(r.comment or '')[:600]}；{rec.card()}，转人工审核"[:1000]
    db.commit()
    return "stuck", ""


# #2110：每条做完的去向。published / sampled 才算“补完发布”；其余留在 in_review 或没动
OUTCOMES = {"published": "已发布", "sampled": "已发布进抽检", "paused": "补全通过但自动发布暂停，转人工",
            "manual": "补全后复审存疑，转人工", "stuck": "补不上，转人工", "rejected": "复审判不收或重复，退回",
            "skipped": "空跑（不在待审、已补过或无须补）", "missing": "版本已不存在"}
DONE_ACTION = "kb.evidence_fill_done"


@jobs.handler(JOB, with_db=True, model=True)
def _job(db: Session, payload: dict, ctx: jobs.JobContext) -> None:
    v = db.get(KbVersion, int(payload["version_id"]))
    outcome, reason = _run(db, v) if v is not None else ("missing", "")
    audit.record(db, actor="agent:kb-reviewer", action=DONE_ACTION, result="allowed", outcome=outcome,
                 version_id=int(payload["version_id"]), job_id=ctx.job_id if ctx is not None else 0,
                 **({"reason": reason} if reason else {}))


def stats(db: Session, hours: int = 24) -> dict[str, int]:
    """近 hours 小时 kb.evidence_fill 各去向条数（读审计，只有去向代码，不含原文）。"""
    since = utcnow() - timedelta(hours=hours)
    out = dict.fromkeys(OUTCOMES, 0)
    for detail in db.scalars(select(AuditLog.detail).where(AuditLog.action == DONE_ACTION, AuditLog.at >= since)):
        try:
            k = str(json.loads(detail or "{}").get("outcome", ""))
        except ValueError:
            continue
        out[k] = out.get(k, 0) + 1
    return out


def idle(s: dict[str, int]) -> bool:
    """空转：做完了条目却一条没发布（全部暂停、转人工、空跑）。"""
    return sum(s.values()) > 0 and s.get("published", 0) + s.get("sampled", 0) == 0


# ---- 积压回扫（issue 2055 第 3 条，照 #2030 kb-source-fill-backfill） ----

SKIP_REASONS = {"expert": "专家类（GLD / TPL / POL）由知识专家拍板", "no_review": "没有 Agent 审核记录（先跑 kb-review-backfill）",
                "done": "已补过", "approved": "Agent 已判通过", "rules": "程序规则未过且补依据补不上（机密级、资质用语）",
                "verdict": "收录判定为不收或合并为印证", "agent": "Agent 当时没给出结论", "other": "存疑原因不是依据或类型问题",
                "not_eligible": "不在第二级自动发布范围", "queued": "已在队列（排队中或执行中，#2110 不重复排）"}


@dataclass
class Backfill:
    queue: list[int] = field(default_factory=list)                # 版本 id
    needs: dict[str, int] = field(default_factory=dict)           # 要补的键 → 条数
    reasons: dict[str, int] = field(default_factory=dict)         # 不交补全的条数，按原因

    def skip(self, key: str) -> None:
        self.reasons[key] = self.reasons.get(key, 0) + 1


def _reason(v: KbVersion, findings: dict) -> str:
    from . import agent_review

    if not agent_review.eligible(v):
        return "not_eligible"
    if findings.get("agent", "ok") != "ok":
        return "agent"
    if set(findings.get("rules_failed") or []) - set(FILLABLE_RULES):
        return "rules"
    if (findings.get("verdict") or {}).get("verdict") in ("reject", "merge"):
        return "verdict"
    return "other"


def backlog(db: Session) -> Backfill:
    """只读：在审的非 SRC 版本里，有 Agent 审核记录（flag）、还没补过、按 needs 口径要补的进 queue，依据类优先（basis_first）。"""
    out, priority = Backfill(), {}
    active = jobs.active_values(db, JOB, "version_id")          # #2110：已排队、执行中的版本还没写 findings，不重复排
    latest = latest_basis(db)
    rows = db.scalars(select(KbVersion).join(KbItem, KbItem.id == KbVersion.item_id)
                      .where(KbVersion.status == "in_review", KbItem.doc_type != "SRC", KbItem.retired.is_(False))
                      .order_by(KbVersion.id))
    for v in rows:
        if v.item.doc_type in EXPERT_TYPES:
            out.skip("expert")
            continue
        if v.id in active:
            out.skip("queued")
            continue
        r = _agent_review(v)
        findings = r.findings or {} if r is not None else {}
        if r is None:
            out.skip("no_review")
        elif "evidence_fill" in findings and not basis_retry(r, findings, latest):
            out.skip("done")
        elif r.decision == "approve":
            out.skip("approved")
        elif need := needs(v, findings, list(findings.get("rules_failed") or [])):
            out.queue.append(v.id)
            priority[v.id] = basis_first(v)
            for k in need:
                out.needs[k] = out.needs.get(k, 0) + 1
        else:
            out.skip(_reason(v, findings))
    out.queue.sort(key=lambda vid: priority[vid])
    return out


def basis_first(v: KbVersion) -> tuple[int, int]:
    """负责人 12-23（“依据类知识优先有双模型验证”）：依据层（REF、ENF；SRC 走 source_fill）先、挂了依据文件的次之、其余最后，同档按版本号。"""
    return (0 if v.item.doc_type in meta.KNOWLEDGE_LAYERS["依据"] else 1 if (v.ref_document or "").strip() else 2, v.id)


def backfill(db: Session, operator: str, limit: int | None = None, dry_run: bool = False) -> Backfill:
    """每条排一个 kb.evidence_fill；暂停期间照排，补全通过也转人工（agent_review.run 里写明）。"""
    r = backlog(db)
    if limit is not None:
        r.queue = r.queue[:max(limit, 0)]
    if not dry_run:
        for vid in r.queue:
            jobs.enqueue(db, JOB, {"version_id": vid}, created_by=operator, max_attempts=2)
        audit.record(db, actor=operator, action="kb.evidence_fill_backfill", result="allowed", queued=len(r.queue),
                     needs=r.needs, reasons=r.reasons)
    return r


def missing_source(db: Session, limit: int = 500) -> list[dict]:
    """例外清单单列：补依据后（补上或补不上）仍缺白名单来源网址的在审版本（只取列，不建 ORM 实例）。"""
    from sqlalchemy import String, cast

    from ..models import KbReview
    from . import agent_review

    rows = db.execute(select(KbVersion.id, KbVersion.version, KbVersion.batch_key, KbItem.doc_id, KbReview.findings)
                      .join(KbItem, KbItem.id == KbVersion.item_id)
                      .join(KbReview, KbReview.version_id == KbVersion.id)
                      .where(KbVersion.status == "in_review", KbReview.review_role == agent_review.ROLE,
                             KbReview.reviewer == agent_review.REVIEWER,
                             cast(KbReview.findings, String).like('%"source_url": "missing"%'))
                      .order_by(KbVersion.id.desc()).limit(limit * 4))
    out: list[dict] = []
    for vid, ver, batch, doc_id, f in rows:
        if ((f or {}).get("evidence_fill") or {}).get("source_url") == "missing" and all(x["version_id"] != vid for x in out):
            out.append({"doc_id": doc_id, "version": ver, "version_id": vid, "batch": batch or ""})
        if len(out) >= limit:
            break
    return out
