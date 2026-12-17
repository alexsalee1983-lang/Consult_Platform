"""六期 A243（总成 v3.5 5.13.5、5.15.3；工序 v2 6.8）：中期材料工作台右栏“依据”页签的项目级汇总。

- 汇总不单独成页：问卷 / 访谈 / 观察三类汇总是程序聚合、免审的中间件，项目级的放在中期材料右栏“依据”。
- 按检查点（控制项）列三类来源：问卷题号、访谈纪要 I-、观察 O-、资料 D-（访谈 / 观察 / 资料编号取发现表 evidence_refs）。
- 事实清单每条可追到来源：问卷题号 · 受访角色 · 渠道，加同检查点发现引用的证据编号。
- 只读，不调模型、不落库；不返回访谈与观察正文，只给编号、角色、日期、标题（红线 4）。
"""
from __future__ import annotations

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Evidence, Finding, Project
from ..models.survey import SurveyAnswer, SurveyQuestion
from . import survey

CHANNEL_NAMES = {"prefill": "资料预填", "self_assess": "客户自评", "onsite": "现场题卡", "discussion": "开放讨论",
                 survey.REVISE_CHANNEL: "改事实"}
DEAD = {"superseded", survey.PREFILL_STATUS}
KINDS = (("interview", "i"), ("observation", "o"), ("document", "d"))
REF_NAMES = {"i": "访谈纪要", "o": "现场观察", "d": "资料"}


def _live(a: SurveyAnswer) -> bool:
    return a.fact_status not in DEAD and a.value != survey.UNCLEAR and bool(a.value or a.text)


def build(db: Session, project: Project) -> dict:
    answers = survey.list_answers(db, project)
    qs = {q.qid: q for q in db.scalars(select(SurveyQuestion).where(
        SurveyQuestion.qid.in_({a.qid for a in answers} or {""})))}
    evs = [e for e in db.scalars(select(Evidence).where(Evidence.project_id == project.id).order_by(Evidence.code))
           if e.deleted_at is None and e.excluded_at is None]
    ev_kind = {e.code: e.kind for e in evs}
    findings = list(db.scalars(select(Finding).where(Finding.project_id == project.id).order_by(Finding.fid)))

    refs: dict[str, dict[str, list[str]]] = defaultdict(lambda: {"q": [], "i": [], "o": [], "d": []})
    ev_controls: dict[str, list[str]] = defaultdict(list)
    domains: dict[str, str] = {}
    for f in findings:
        if not f.control_code:
            continue
        domains.setdefault(f.control_code, f.domain)
        for code in f.evidence_refs or []:
            kind = ev_kind.get(code)
            if not kind:
                continue
            key = dict(KINDS)[kind]
            if code not in refs[f.control_code][key]:
                refs[f.control_code][key].append(code)
            if f.control_code not in ev_controls[code]:
                ev_controls[code].append(f.control_code)
    for a in answers:
        if a.fact_status in DEAD:
            continue
        q = qs.get(a.qid)
        if q:
            domains[a.control] = str(survey.question_meta(q).get("domain") or domains.get(a.control) or "")
        if a.qid not in refs[a.control]["q"]:
            refs[a.control]["q"].append(a.qid)

    live = [a for a in answers if _live(a)]
    unclear = [a for a in answers if a.value == survey.UNCLEAR and a.fact_status not in DEAD]
    conflict_q = sorted({a.qid for a in live if a.conflict})
    triggers = [{"control": qs[q].control if q in qs else "", "trigger": "部门间矛盾", "ref": q} for q in conflict_q]
    triggers += [{"control": a.control, "trigger": "不清楚 / 未答", "ref": a.qid} for a in unclear]

    def sources(a: SurveyAnswer) -> list[dict]:
        ch = CHANNEL_NAMES.get(a.channel, a.channel)
        out = [{"kind": "q", "ref": a.qid, "label": f"问卷 {a.qid} · {a.respondent_role} · {ch}"}]
        r = refs[a.control]
        out += [{"kind": k, "ref": c, "label": f"{REF_NAMES[k]} {c}"} for k in ("i", "o", "d") for c in r[k]]
        return out

    def ev_row(e: Evidence) -> dict:
        return {"code": e.code, "role": e.interviewee_role, "date": e.occurred_on.isoformat() if e.occurred_on else "",
                "title": e.title, "controls": ev_controls.get(e.code, [])}

    return {
        "questionnaire": {
            "roles": len({a.respondent_role for a in live if a.channel != "prefill"}),
            "answered": len(live), "conflict": len(conflict_q), "unclear": len(unclear), "triggers": triggers,
        },
        "controls": [{"control": c, "domain": domains.get(c, ""), **refs[c]} for c in sorted(refs)],
        "interviews": [ev_row(e) for e in evs if e.kind == "interview"],
        "observations": [ev_row(e) for e in evs if e.kind == "observation"],
        "documents": [ev_row(e) for e in evs if e.kind == "document"],
        "facts": [{"id": a.id, "qid": a.qid, "control": a.control, "role": a.respondent_role,
                   "label": next((o["label"] for o in (qs[a.qid].options if a.qid in qs else []) if o["key"] == a.value), ""),
                   "status": a.fact_status, "conflict": a.conflict, "sources": sources(a)} for a in live],
    }
