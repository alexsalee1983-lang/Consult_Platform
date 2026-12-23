"""非 SRC 在审条目依据为空先交 Agent 补（#2055，#1722 K；负责人 12-22 #1986：“知识审核Agent要干活，别把事情都扔给人工”）。

- 触发：知识审核 Agent 初审（agent_review.run）收录判定“退回补充”，且没过的只是“有依据或证据”一条标准、和 / 或
  按类型必须回答的问题没答（如方法模板的用途、输入、步骤），其余标准、资质边界、机密级都没问题时，不直接转人工，
  排后台任务 kb.basis_fill。GLD / TPL / POL 等专家类按代码口径由知识专家拍板，不补（agent_review.eligible 外的都不进）。
- 补法：知识建设 Agent（kb-builder）经 tools.invoke 调 basis.lookup 检索已发布的依据原文（SRC / REF，只读知识区），
  候选连同条目原文交给 Agent（经 agents/call.py → 网关），返回 JSON：挂哪几条依据（只能从候选里选）、没答的问题按条目
  原文怎么补。程序再核：依据编号必须在候选里、补写的文字过机密级检测和资质用语检查；依据的引用写进正文“依据”一节，
  依据原文条目来源网址里在白名单的一并写进来源（合规初筛缺白名单网址的例外随之消除），补不上的在 findings.basis_fill.url 标出。
- 补完重跑一遍知识审核（intake 与七项检查，双审照旧），过了即自动发布 / 进抽检（auto_review、sample_state 由 agent_review
  写）；补不出来或复审仍没过的才转人工，人工卡上写明 Agent 已经做了什么、卡在哪一步（审核记录 review_role=agent_basis、
  decision=flag，findings.basis_fill）。每个版本只补一次。
- 审计 kb.basis_fill 只记编号、版本、补了哪些键、卡在哪、候选数，不记原文。
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agents import call, tools
from ..core import audit
from ..models import KbReview, KbVersion, User
from ..services import gateway, guard, jobs
from . import compliance_auto
from . import intake_criteria as ic

AGENT = "kb-builder"                   # 知识建设与萃取：有 basis.lookup 授权（迁移 0006），知识侧，不写项目区
REVIEWER = f"agent:{AGENT}"
ROLE = "agent_basis"
JOB = "kb.basis_fill"
FIXABLE_CRITERIA = ("evidenced", "actionable")        # 补依据、补齐问题能解决的标准；其余没过不补
BLOCKING_CHECKS = ("boundary", "confidential", "no_conflict")
BLOCKING_RULES = ("boundary", "confidential")
MAX_CANDIDATES = 5
MAX_ANSWER = 800
STUCK = {"no_user": "提交人账号不在，无法以其身份检索", "lookup": "依据检索失败", "no_basis": "已发布依据原文里检索不到相关条款",
         "agent": "Agent 不可用或返回无法解析", "confidential": "材料含机密级内容，未发送给模型",
         "unsure": "Agent 拿不准该挂哪条依据", "fabricated": "Agent 选的依据不在检索结果里",
         "answer": "补写的问题回答没过机密级 / 资质用语检查或为空", "review": "补完复审仍未通过"}

OUTPUT_RULES = """

---

# 平台调用说明（#2055 补依据）

上面是一条在审知识条目，初审说它缺依据或证据、或按类型必须回答的问题没答。请只做两件事：
1. 从“候选依据”里挑出真正支撑本条的依据（只能用候选里的编号，不得凭记忆补写条款号或原文）；没有合适的就不挑。
2. 对“没答的问题”，只按条目原文已有的内容整理成回答；原文里没有的不要编，留空。
**只输出一个 JSON 对象**：
{"basis": ["候选编号"], "answers": {"问题键": "按原文整理的回答"}, "unsure": "拿不准时写原因，否则空串"}"""


def _failing(findings: dict, decision: ic.Decision) -> tuple[list[str], list[str]]:
    """返回 (没过的收录标准, 没答的问题键)。"""
    intake = findings.get("intake", {})
    crit = [k for k, c in intake.get("criteria", {}).items() if not c.get("pass")]
    ans = [k for k, a in intake.get("answers", {}).items() if not a]
    return crit, ans


def needed(v: KbVersion, findings: dict, decision: ic.Decision, rules_failed: list[str]) -> bool:
    """初审结论是否该先交 Agent 补依据（而不是直接转人工 / 退回）。"""
    if decision.verdict != "return" or findings.get("agent") != "ok":
        return False
    if any(r.review_role == ROLE for r in v.reviews):
        return False                                   # 每个版本只补一次
    if set(rules_failed) & set(BLOCKING_RULES):
        return False
    checks = findings.get("checks", {})
    if any(not checks.get(k, {}).get("pass", True) for k in BLOCKING_CHECKS):
        return False
    crit, ans = _failing(findings, decision)
    if set(crit) - set(FIXABLE_CRITERIA):
        return False
    return "evidenced" in crit or bool(ans)


def enqueue(db: Session, v: KbVersion, created_by: str) -> int | None:
    return jobs.enqueue(db, JOB, {"version_id": v.id}, created_by=created_by, max_attempts=2)


def _user(db: Session, v: KbVersion) -> User | None:
    name = v.submitted_by or v.created_by
    return db.scalar(select(User).where(User.username == name)) if name else None


def _questions(v: KbVersion, keys: list[str]) -> list[tuple[str, str]]:
    kind = ic.kind_of(v.item.doc_type, v.item.knowledge_kind)
    return [(k, q) for k, q in (ic.QUESTIONS[kind][1] if kind in ic.QUESTIONS else []) if k in keys]


def _message(v: KbVersion, cands: list[dict], questions: list[tuple[str, str]]) -> str:
    lines = [f"- {c['doc_id']}：{c.get('citation') or c['title']}（{c.get('ref_document', '')}）\n  {c.get('snippet', '')[:400]}"
             for c in cands]
    qs = "\n".join(f"- {k}：{q}" for k, q in questions) or "（无）"
    return (f"# 在审条目\n交付物类型：{v.item.doc_type}\n标题：{v.title}\n摘要：{v.summary}\n适用条件：{v.applicability}\n"
            f"依据文件：{v.ref_document} {v.ref_code}\n\n## 正文\n{v.body[:8000]}\n\n# 候选依据\n" + "\n".join(lines)
            + f"\n\n# 没答的问题\n{qs}")


def _source_urls(db: Session, doc_ids: list[str]) -> tuple[list[str], list[str]]:
    """被挂依据条目来源里的网址：(白名单内, 白名单外)。"""
    from ..models import KbItem

    ok, bad = [], []
    for d in doc_ids:
        item = db.scalar(select(KbItem).where(KbItem.doc_id == d))
        cur = db.get(KbVersion, item.current_version_id) if item is not None and item.current_version_id else None
        for u in compliance_auto.URL_RE.findall(cur.source_detail if cur is not None else ""):
            u = u.rstrip(".,")
            (ok if compliance_auto.whitelisted(db, u) else bad).append(u)
    return list(dict.fromkeys(ok)), list(dict.fromkeys(bad))


def _stuck(db: Session, v: KbVersion, key: str, done: list[str], extra: dict | None = None) -> dict:
    """转人工：记一条 agent_basis 的 flag，写明做了什么、卡在哪。"""
    fill = {"filled": [], "stuck": key, "done": done, **(extra or {})}
    comment = ("Agent 补依据未成，转人工：已做" + ("、".join(done) if done else "无") + f"；卡在：{STUCK[key]}")[:1000]
    v.reviews.append(KbReview(reviewer=REVIEWER, review_role=ROLE, decision="flag", comment=comment,
                              findings={"basis_fill": fill}))
    db.commit()
    audit.record(db, actor=AGENT, action=JOB, result="allowed", doc_id=v.item.doc_id, version=v.version,
                 outcome="manual", stuck=key, candidates=len(extra.get("candidates", [])) if extra else 0)
    return fill


def run(db: Session, version_id: int) -> dict:
    """补依据一条；返回 findings.basis_fill（含 outcome）。"""
    from . import agent_review

    v = db.get(KbVersion, version_id)
    if v is None or v.status != "in_review" or any(r.review_role == ROLE for r in v.reviews):
        return {"outcome": "skipped"}
    first = next((r for r in v.reviews if r.review_role == agent_review.ROLE), None)
    findings = (first.findings or {}) if first is not None else {}
    crit, ans = _failing(findings, ic.Decision("return"))
    questions = _questions(v, ans)
    user = _user(db, v)
    if user is None:
        return _stuck(db, v, "no_user", [])
    done = []
    try:
        q = " ".join(x for x in (v.ref_document, v.title, v.summary) if x)[:300]
        hits = tools.invoke(db, user, AGENT, "basis.lookup", {"query": q, "limit": MAX_CANDIDATES}).get("items", [])
    except tools.ToolError:
        return _stuck(db, v, "lookup", [])
    cands = [h for h in hits if h.get("doc_id") and h.get("doc_type") in ("SRC", "REF")][:MAX_CANDIDATES]
    done.append(f"检索已发布依据原文（{len(cands)} 条候选）")
    if not cands and not questions:
        return _stuck(db, v, "no_basis", done)
    try:
        doc = call.load(db, AGENT)
        r = call.call(db, AGENT, _message(v, cands, questions), actor=AGENT, doc=doc, extra=OUTPUT_RULES,
                      parse=call.json_object, role="generate")
    except gateway.BlockedError:
        return _stuck(db, v, "confidential", done)
    except (call.AgentUnavailable, gateway.GatewayError, call.OutputInvalid):
        return _stuck(db, v, "agent", done)
    if r.completion.demo:
        return _stuck(db, v, "agent", done)
    data = r.data if isinstance(r.data, dict) else {}
    by_id = {c["doc_id"]: c for c in cands}
    picked = [str(x) for x in (data.get("basis") or []) if isinstance(x, str | int)][:MAX_CANDIDATES]
    if any(p not in by_id for p in picked):
        return _stuck(db, v, "fabricated", done, {"candidates": list(by_id)})
    from ..project.quality import qualification_hits

    answers = {}
    for k, _q in questions:
        t = str((data.get("answers") or {}).get(k) or "").strip()[:MAX_ANSWER]
        if t and not guard.check(t).blocked and not qualification_hits(t):
            answers[k] = t
    if "evidenced" in crit and not picked:
        key = "unsure" if str(data.get("unsure") or "").strip() or cands else "no_basis"
        return _stuck(db, v, key, done, {"candidates": list(by_id)})
    if questions and not answers and not picked:
        return _stuck(db, v, "answer", done, {"candidates": list(by_id)})
    # 写回在审版本（同 source_fill：补全只改在审版本，不新建版本）
    filled, parts = [], []
    if picked:
        parts.append("## 依据\n\n" + "\n".join(f"- {by_id[p].get('citation') or by_id[p]['title']}（{p}）" for p in picked))
        filled.append("basis")
        top = by_id[picked[0]]
        if not v.ref_document.strip() and top.get("ref_document"):
            v.ref_document, v.ref_version = top["ref_document"], v.ref_version or top.get("ref_version", "")
            filled.append("ref_document")
    for k, q in questions:
        if k in answers:
            parts.append(f"## {q.split('：')[0].split('（')[0]}\n\n{answers[k]}")
            filled.append(k)
    v.body = (v.body.rstrip() + "\n\n" + "\n\n".join(parts)).strip()
    ok_urls, bad_urls = _source_urls(db, picked)
    new_urls = [u for u in ok_urls if u not in (v.source_detail or "")]
    if new_urls:
        v.source_detail = ((v.source_detail or "").rstrip() + "；依据原文网址：" + " ".join(new_urls))[:2000]
        filled.append("source_url")
    if r.completion.family:
        v.model_family = r.completion.family[:32]          # 补写的模型也算起草方，复审要避开它的家族
    done.append("挂依据：" + "、".join(picked) if picked else "未挂依据")
    if answers:
        done.append("按原文补齐：" + "、".join(q.split("：")[0].split("（")[0] for k, q in questions if k in answers))
    url_note = "" if new_urls or not picked else ("依据原文来源网址不在白名单" if bad_urls else "依据原文没有来源网址")
    fill = {"filled": filled, "stuck": "", "done": done, "basis": picked, "candidates": list(by_id),
            "url": url_note, "model_family": r.completion.family}
    v.reviews.append(KbReview(reviewer=REVIEWER, review_role=ROLE, decision="approve",
                              comment=("Agent 补依据：" + "；".join(done))[:1000], findings={"basis_fill": fill}))
    db.commit()
    out = agent_review.run(db, v, refill=True)
    fill["outcome"] = out.status
    if out.status == "manual":
        rec = next(x for x in v.reviews if x.review_role == ROLE)
        rec.decision = "flag"
        rec.comment = (f"Agent 补依据后复审仍未通过，转人工：已做{'；'.join(done)}；卡在：{STUCK['review']}"
                       + (f"（{out.note}）" if out.note else "") + (f"；{url_note}" if url_note else ""))[:1000]
        rec.findings = {"basis_fill": {**fill, "stuck": "review"}}
        db.commit()
    audit.record(db, actor=AGENT, action=JOB, result="allowed", doc_id=v.item.doc_id, version=v.version,
                 outcome=out.status, filled=filled, candidates=len(cands), url=bool(url_note))
    return fill


@jobs.handler(JOB, with_db=True, model=True)
def _job(db: Session, payload: dict, ctx: jobs.JobContext) -> None:
    run(db, int(payload["version_id"]))


# ---- 回扫（#2055 第 3 条）：在审、非 SRC、初审判退回且只缺依据 / 类型问题、还没补过的版本各排一次 ----

def backlog(db: Session) -> tuple[list[KbVersion], dict[str, int]]:
    from . import agent_review

    rows = db.scalars(select(KbVersion).where(KbVersion.status == "in_review")).all()
    out, why = [], {}
    for v in rows:
        if v.item.doc_type == "SRC":
            continue
        key = _skip(v, agent_review)
        if key:
            why[key] = why.get(key, 0) + 1
        else:
            out.append(v)
    return out, why


SKIP = {"not_eligible": "专家类或不适用知识审核 Agent（GLD/TPL/POL 等由知识专家拍板）", "no_review": "还没有 Agent 初审记录",
        "done": "已补过依据", "not_fixable": "退回原因不止缺依据 / 类型问题（或已通过）"}


def _skip(v: KbVersion, agent_review) -> str:
    if not agent_review.eligible(v) or agent_review.advisory(v):
        return "not_eligible"
    if any(r.review_role == ROLE for r in v.reviews):
        return "done"
    first = next((r for r in v.reviews if r.review_role == agent_review.ROLE), None)
    if first is None or not first.findings:
        return "no_review"
    f = first.findings
    decision = ic.Decision(str((f.get("verdict") or {}).get("verdict") or ""))
    if decision.verdict not in ic.VERDICTS or not needed(v, f, decision, list(f.get("rules_failed") or [])):
        return "not_fixable"
    return ""


def backfill(db: Session, operator: str, limit: int | None = None, dry_run: bool = False
             ) -> tuple[list[KbVersion], dict[str, int]]:
    queue, why = backlog(db)
    if limit is not None:
        queue = queue[:max(limit, 0)]
    if not dry_run:
        for v in queue:
            enqueue(db, v, operator)
        audit.record(db, actor=operator, action="kb.basis_fill_backfill", result="allowed", queued=len(queue),
                     reasons=why)
    return queue, why
