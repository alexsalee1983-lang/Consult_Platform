"""六期 A239（issue 1596）：现场调研 › 场次 › 会前 ① 部门问卷汇总切片与场次回收台账切片（总成 v3.5 5.13.3、5.13.5）。

场次即 #1585 的现场调研场次（/research/sessions/{mid}），部门取场次登记的 dept；答卷、自评包、资料按 source_map.role_matches 归部门，只读、现算、不调模型、不加表、不写审计：
- 切片 brief：自评雷达（按控制域，本部门 vs 其他部门均值，等级 / 选项数归一到 0～1）、
  矛盾（同题本部门与其他部门自评等级不一致）、不清楚（答 X 或自评包记下的不清楚题）、
  有证据缺资料（题有可预填资料来源却没收到预填资料，或事实状态为待补证）、陪填（本部门自评包未答题数）。
- 台账 ledger：资料台账（materials.ledger）中提供方属本部门的条目 + 本部门的自评包回收状态。
#1585 的要点表、取证矩阵不在这里；回收台账只有一份，这里只按部门过滤，不另存。
只返回角色、题号、编号，不带受访人姓名（场次主持、记录人不回）。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.errors import ServiceError
from ..models import Project
from ..models.survey import SelfEvalPack, SurveyAnswer, SurveyQuestion
from . import materials, research, source_map, survey

SELF = "self_assess"
SKIP = ("superseded",)


def _session(db: Session, project: Project, mid: int) -> tuple[dict[str, Any], str, list[str]]:
    """场次就是 #1585 的现场调研场次（Meeting），部门取场次自带的 dept。"""
    m = research.get_session(db, project, mid)
    dept = (m.dept or "").strip()
    if not dept:
        raise ServiceError(422, "本场没有登记部门，先在场次上填部门")
    names = source_map._names(db, project)
    if dept not in names:
        names = [*names, dept]
    view = {"id": m.id, "seq": m.seq, "kind": m.kind, "role_layer": m.role_layer or "",
            "day": m.day.isoformat() if getattr(m, "day", None) else ""}
    return view, dept, names


def _dept_of(role: str, names: list[str]) -> str:
    return next((n for n in names if source_map.role_matches(role, n, names)), "")


def _level(q: SurveyQuestion | None, value: str) -> float | None:
    """选项序号 / 选项数，归一到 0～1；不清楚、空答、认不出的选项不算。"""
    if not value or value == survey.UNCLEAR:
        return None
    keys = [str(o.get("key")) for o in (q.options if q else []) or [] if isinstance(o, dict)]
    if keys:
        return (keys.index(value) + 1) / len(keys) if value in keys else None
    return (ord(value) - ord("A") + 1) / 5 if len(value) == 1 and "A" <= value <= "E" else None


def _rank(q: SurveyQuestion | None, value: str) -> int | None:
    lv = _level(q, value)
    n = len((q.options if q else []) or []) or 5
    return round(lv * n) if lv is not None else None


def _avg(xs: list[float]) -> float | None:
    return round(sum(xs) / len(xs), 2) if xs else None


def _domain(q: SurveyQuestion | None, control: str) -> str:
    dom = str(survey.question_meta(q).get("domain") or "") if q else ""
    return dom or (control.split(".")[1] if "." in control else control)


def _packs(db: Session, project: Project, dept: str, names: list[str]) -> list[SelfEvalPack]:
    rows = db.scalars(select(SelfEvalPack).where(SelfEvalPack.project_id == project.id).order_by(SelfEvalPack.id))
    return [p for p in rows if p.status not in SKIP and source_map.role_matches(p.respondent_role or "", dept, names)]


def brief(db: Session, project: Project, mid: int) -> dict[str, Any]:
    view, dept, names = _session(db, project, mid)
    rows = [a for a in db.scalars(select(SurveyAnswer).where(SurveyAnswer.project_id == project.id)
                                  .order_by(SurveyAnswer.id)) if a.fact_status not in SKIP]
    qs = {q.qid: q for q in db.scalars(select(SurveyQuestion).where(SurveyQuestion.qid.in_({a.qid for a in rows})))}
    by_dept = [(a, _dept_of(a.respondent_role or "", names)) for a in rows]
    mine = [a for a, d in by_dept if d == dept]
    selfs = [(a, d) for a, d in by_dept if d and a.channel == SELF]

    radar: dict[str, tuple[list[float], list[float]]] = {}
    for a, d in selfs:
        lv = _level(qs.get(a.qid), a.value)
        if lv is not None:
            radar.setdefault(_domain(qs.get(a.qid), a.control), ([], []))[d != dept].append(lv)

    contradictions = []
    for qid in dict.fromkeys(a.qid for a in mine if a.channel == SELF):
        own = [r for a, d in selfs if d == dept and a.qid == qid if (r := _rank(qs.get(qid), a.value)) is not None]
        others: dict[str, list[int]] = {}
        for a, d in selfs:
            r = _rank(qs.get(qid), a.value) if d != dept and a.qid == qid else None
            if r is not None:
                others.setdefault(d, []).append(r)
        if own and any(set(v) != set(own) for v in others.values()):
            q = qs.get(qid)
            contradictions.append({"qid": qid, "control": q.control if q else "", "mine": own,
                                   "others": [{"dept": d, "levels": v} for d, v in others.items()]})

    packs = _packs(db, project, dept, names)
    unclear_ids = list(dict.fromkeys([*(a.qid for a in mine if a.value == survey.UNCLEAR),
                                      *(q for p in packs for q in p.unclear_qids or [])]))
    prefilled = {a.qid for a in rows if a.channel == "prefill" or a.source == "document"}
    missing = []
    for a in mine:
        if a.value == survey.UNCLEAR or a.channel == "prefill" or any(m["qid"] == a.qid for m in missing):
            continue
        sources = [str(s) for s in survey.question_meta(qs.get(a.qid)).get("prefill") or []] if qs.get(a.qid) else []
        if a.fact_status == "evidence" or (sources and a.qid not in prefilled):
            missing.append({"qid": a.qid, "control": a.control, "sources": sources})
    answered = {a.qid for a in mine}
    unanswered = {q for p in packs for q in p.qids or []} - answered - set(unclear_ids)

    def item(qid: str) -> dict[str, Any]:
        q = qs.get(qid)
        return {"qid": qid, "control": q.control if q else ""}

    return {
        "session": view, "dept": dept,
        "radar": [{"axis": k, "mine": _avg(v[0]), "others": _avg(v[1])} for k, v in sorted(radar.items())],
        "contradictions": contradictions,
        "unclear": [item(q) for q in unclear_ids],
        "evidence_missing": missing,
        "fill_in": {"unanswered": len(unanswered), "packs": [p.code for p in packs]},
        "counts": {"answered": len(mine), "contradictions": len(contradictions), "unclear": len(unclear_ids),
                   "evidence_missing": len(missing)},
    }


def ledger(db: Session, project: Project, mid: int) -> dict[str, Any]:
    view, dept, names = _session(db, project, mid)
    mats = [m for m in materials.ledger(db, project)["items"] if source_map.role_matches(m["provider"], dept, names)]
    today = date.today()
    surveys = [{"code": p.code, "role": p.respondent_role, "status": p.status, "due": p.due_date.isoformat(),
                "overdue": p.status != "imported" and p.due_date < today}
               for p in _packs(db, project, dept, names)]
    return {"session": view, "dept": dept, "materials": mats, "surveys": surveys,
            "counts": {"materials": len(mats), "surveys": len(surveys),
                       "overdue": sum(1 for x in [*mats, *surveys] if x["overdue"])}}
