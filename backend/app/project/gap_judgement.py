"""差距判定清单（六期 A112，框架 v0.3 ⑪）：程序按事实与依据对全部评估项初判打分，默认只看“需你看”。

视图层，不建表、不迁移：评估项即发现表 findings 的行（D4 差距分析同步而来），事实取调研答案池 survey_answers。
- 初判分：结论 → 分数（符合 1、部分符合 0.5、不符合 0；不适用、证据不足不打分）；理由由程序按事实、依据、结论拼出，
  未经人判（草稿）一律标“待核对”。#818：“需你看”各项的理由由依据与差距分析 Agent（compliance-basis）经 agents/call.py
  在后台任务里补（结果存对象存储项目区，不建表），仍标待核对；Agent 没给或未补时用程序理由兜底。
- 需你看（任一）：high_risk 不符合 / 部分符合且风险等级高；single_source 该控制项只有一个受访角色、还没有确认的事实；
  weak_basis 没有依据条款或版本（知识勉强）；conflict 该控制项事实相互矛盾。已签署的不进清单，人判过（已确认）的离开默认视图。
- 动作：judge 人点选判定（met / partial / unmet / na）→ 改结论并确认；evidence 再补证 → 结论改证据不足，
  开一张“证据不足”确认卡（D3），分析页判断台照常处理。
- 发现卡：每个不符合 / 部分符合的发现一张（现状、差距、依据、影响、风险等级、整改方向），从发现表直接出，与 D4 发现表条数一致。
只写“差距分析、符合性初判”，不出具任何测评、认证结论。审计只记动作、F 编号、结论代码，不记原文。
"""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agents import call
from ..core import audit
from ..core.db import SessionLocal
from ..core.permissions import membership
from ..models import Confirmation, Finding, Job, Project, SurveyAnswer, User
from ..services import gateway, guard, jobs, storage
from . import findings
from .analysis_desk import rule_priority

SCORES = {"met": 1.0, "partial": 0.5, "unmet": 0.0}
LABELS = {"met": "符合", "partial": "部分符合", "unmet": "不符合", "insufficient": "证据不足", "na": "不适用", "": "未判"}
JUDGE = ("met", "partial", "unmet", "na")
CARD = ("unmet", "partial")
REASONS = {"high_risk": "高风险", "single_source": "单一来源低置信", "weak_basis": "知识勉强", "conflict": "有冲突"}
ACTIONS = ("judge", "evidence")
EVIDENCE_KIND = "证据不足"
AGENT = "差距判定清单"
REASON_AGENT = "compliance-basis"     # 依据与差距分析
REASON_JOB = "project.gap_reasons"
REASON_ACTION = "gap.reasons"
REASON_MAX = 200
TASK = """

## 本次任务：差距判定清单补理由
下面是需要顾问复核的评估项（程序已初判）。逐项用一两句话写出初判理由：现状与依据条款的差距在哪、为什么是这个初判、
顾问复核时该看什么。只写差距分析、符合性初判，不出具任何测评、认证结论，不要编造资料里没有的事实。
只输出 JSON：{"reasons": [{"fid": "F-01", "reason": "……"}]}，每条不超过 120 字。
"""


class GapJudgementError(ValueError):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def rule_score(conclusion: str) -> float | None:
    return SCORES.get(conclusion)


def _risk_level(f: Finding) -> str:
    return f.priority or rule_priority(f.impact, f.likelihood)


def _facts(db: Session, project: Project) -> dict[str, list[SurveyAnswer]]:
    out: dict[str, list[SurveyAnswer]] = {}
    for a in db.scalars(select(SurveyAnswer).where(SurveyAnswer.project_id == project.id,
                                                   SurveyAnswer.kind == "closed")):
        out.setdefault(a.control, []).append(a)
    return out


def reasons(f: Finding, facts: list[SurveyAnswer]) -> list[str]:
    out = []
    if f.conclusion in CARD and _risk_level(f) == "高":
        out.append("high_risk")
    settled = any(a.fact_status in ("confirmed", "auto") for a in facts)
    if facts and not settled and len({a.respondent_role for a in facts}) <= 1:
        out.append("single_source")
    if not (f.basis_clause and f.basis_version):
        out.append("weak_basis")
    if any(a.conflict for a in facts):
        out.append("conflict")
    return out


def _reason_text(f: Finding, facts: list[SurveyAnswer]) -> str:
    ok = sum(a.fact_status in ("confirmed", "auto") for a in facts)
    basis = f"依据 {f.basis_clause}（{f.basis_version}）" if f.basis_clause and f.basis_version else "依据未挂"
    return (f"符合性初判：{LABELS.get(f.conclusion, f.conclusion)}；{basis}；事实 {len(facts)} 条、已确认 {ok} 条；"
            f"证据 {len(f.evidence_refs or [])} 份")


def _reasons_key(project: Project) -> str:
    return f"{project.code}/gap_judgement/reasons.json"


def _agent_reasons(project: Project) -> dict[str, str]:
    if not storage.enabled():
        return {}
    from minio.error import S3Error

    try:
        data = json.loads(storage.get("project", _reasons_key(project)))
    except (storage.StorageError, S3Error, KeyError, ValueError):  # 尚未生成说明（NoSuchKey）按无说明处理
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(data, dict) else {}


def _item(f: Finding, facts: list[SurveyAnswer], agent_text: str = "") -> dict[str, Any]:
    rs = reasons(f, facts)
    return {"fid": f.fid, "control": f.control_code, "domain": f.domain, "item": f.item,
            "conclusion": f.conclusion, "conclusion_label": LABELS.get(f.conclusion, f.conclusion),
            "agent_conclusion": f.agent_conclusion, "score": rule_score(f.conclusion), "status": f.status,
            "pending_check": f.status == "draft", "risk_level": _risk_level(f), "reasons": rs,
            "reason_labels": [REASONS[r] for r in rs], "reason_text": agent_text or _reason_text(f, facts),
            "reason_source": "agent" if agent_text else "rule"}


def card(f: Finding) -> dict[str, Any]:
    basis = " ".join(x for x in (f.basis_clause, f.basis_version and f"（{f.basis_version}）") if x)
    return {"fid": f.fid, "control": f.control_code, "domain": f.domain, "conclusion": f.conclusion,
            "conclusion_label": LABELS[f.conclusion], "current": f.current, "gap": f.item, "basis": basis,
            "impact": f.risk or f.impact, "risk_level": _risk_level(f), "direction": f.recommendation,
            "status": f.status}


def view(db: Session, project: Project, show_all: bool = False) -> dict[str, Any]:
    rows = findings.list_for_project(db, project)
    facts = _facts(db, project)
    agent = _agent_reasons(project)
    items = [_item(f, facts.get(f.control_code, []), agent.get(f.fid, "") if f.status == "draft" else "")
             for f in rows if f.status in findings.EDITABLE]
    need = [x for x in items if x["reasons"] and x["pending_check"]]
    return {"total": len(items), "needs_review": len(need), "items": items if show_all else need,
            "cards": [card(f) for f in rows if f.conclusion in CARD],
            "judged": sum(not x["pending_check"] for x in items), "reasons_job": reasons_state(db, project)}


def _need(db: Session, project: Project) -> list[Finding]:
    facts = _facts(db, project)
    return [f for f in findings.list_for_project(db, project)
            if f.status == "draft" and reasons(f, facts.get(f.control_code, []))]


def _message(db: Session, project: Project, rows: list[Finding]) -> str:
    facts = _facts(db, project)
    lines = []
    for f in rows:
        fs = facts.get(f.control_code, [])
        rs = "、".join(REASONS[r] for r in reasons(f, fs))
        lines.append(f"- {f.fid}｜{f.domain}｜要求：{f.item}｜现状：{f.current}｜程序初判：{LABELS.get(f.conclusion, f.conclusion)}"
                     f"｜{_reason_text(f, fs)}｜需复核原因：{rs}")
    return "评估项：\n" + "\n".join(lines)


def start_reasons(db: Session, user: User, project: Project) -> int:
    if not _need(db, project):
        raise GapJudgementError(422, "没有需要你看的评估项，不用补理由")
    if not storage.enabled():
        raise GapJudgementError(503, "对象存储未启用，暂时不能补理由")
    job_id = jobs.enqueue(db, REASON_JOB, {"project": project.code, "user": user.username},
                          created_by=user.username, project_code=project.code, max_attempts=2)
    audit.record(db, actor=user.username, action=REASON_ACTION, result="queued", project_code=project.code, job=job_id)
    db.commit()
    return job_id


def run_reasons(db: Session, user: User, project: Project) -> dict[str, Any]:
    rows = _need(db, project)
    res = call.call(db, REASON_AGENT, _message(db, project, rows), actor=user.username, extra=TASK,
                    project=project, parse=call.json_object)
    want = {f.fid for f in rows}
    data = res.data if isinstance(res.data, dict) else {}
    out: dict[str, str] = {}
    for r in data.get("reasons") or ():
        if isinstance(r, dict) and r.get("fid") in want and isinstance(r.get("reason"), str) and r["reason"].strip():
            out[r["fid"]] = r["reason"].strip()[:REASON_MAX]
    dump = json.dumps(out, ensure_ascii=False)
    if guard.check(dump).blocked:
        raise jobs.JobError("理由命中机密级检测，未采用", retry=False)
    storage.put("project", _reasons_key(project), dump.encode(), "application/json")
    return {"reasons": len(out), "demo": bool(res.completion.demo)}


def reasons_state(db: Session, project: Project) -> dict[str, str]:
    job = db.scalars(select(Job).where(Job.kind == REASON_JOB, Job.project_code == project.code)
                     .order_by(Job.id.desc()).limit(1)).first()
    return {"status": job.status, "error": job.last_error} if job else {"status": "", "error": ""}


@jobs.handler(REASON_JOB)
def _job(payload: dict, ctx: jobs.JobContext) -> None:
    with SessionLocal() as db:
        project = db.scalar(select(Project).where(Project.code == payload.get("project", "")))
        user = db.scalar(select(User).where(User.username == payload.get("user", "")))
        if project is None or user is None or not user.is_active or membership(db, project.id, user.id) is None:
            raise jobs.JobError("发起人已不是项目成员或项目不存在", retry=False)
        try:
            out = run_reasons(db, user, project)
        except (gateway.GatewayError, call.OutputInvalid, call.AgentUnavailable, call.QualificationBlocked) as e:
            db.rollback()
            audit.record(db, actor=user.username, action=REASON_ACTION, result="error", project_code=project.code,
                         reason=type(e).__name__)
            db.commit()
            raise jobs.JobError(f"补理由失败（{type(e).__name__}），清单仍用程序理由", retry=False) from e
        audit.record(db, actor=user.username, action=REASON_ACTION, result="allowed", project_code=project.code, **out)
        db.commit()


def request_evidence(db: Session, user: User, project: Project, f: Finding, agent: str = AGENT) -> str:
    """再补证：结论改证据不足，开一张“证据不足”确认卡（D3，同题未处理的不重开）。不提交；A113 中期回流复用。"""
    findings.update(db, f, {"conclusion": "insufficient"})
    title = f"{f.fid} 再补证：{f.item}"[:256]
    exists = db.scalar(select(Confirmation.id).where(
        Confirmation.project_id == project.id, Confirmation.kind == EVIDENCE_KIND,
        Confirmation.status == "open", Confirmation.title == title))
    if exists is None:
        db.add(Confirmation(project_id=project.id, kind=EVIDENCE_KIND, title=title, agent=agent,
                            deliverable_code="D3", created_by=user.username))
    return "insufficient"


def act(db: Session, user: User, project: Project, fid: str, action: str, conclusion: str = "") -> dict[str, Any]:
    if action not in ACTIONS:
        raise GapJudgementError(422, "动作取值不对")
    if action == "judge" and conclusion not in JUDGE:
        raise GapJudgementError(422, "判定应为 符合 / 部分符合 / 不符合 / 不适用")
    f = db.scalar(select(Finding).where(Finding.project_id == project.id, Finding.fid == fid))
    if f is None:
        raise GapJudgementError(404, "没有这条评估项")
    if f.status not in findings.EDITABLE:
        raise GapJudgementError(409, "已签署，不能再判")
    try:
        if action == "judge":
            findings.update(db, f, {"conclusion": conclusion})
            if f.status == "draft":
                findings.advance(db, project, f, "confirmed")
        else:
            conclusion = request_evidence(db, user, project, f)
    except findings.FindingError as e:
        raise GapJudgementError(e.status, str(e)) from e
    db.commit()
    audit.record(db, actor=user.username, action="gap.judgement", result="allowed", project_code=project.code,
                 fid=fid, op=action, conclusion=conclusion)
    return {"fid": fid, "op": action, "conclusion": conclusion}
