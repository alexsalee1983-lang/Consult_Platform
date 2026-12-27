"""六期 工序 v2 E4（#1505）：回收与汇总后端——现场调研 › 回收页签的程序拼装视图（审阅分级“免”，不调模型）。

1. 四类回收进度（资料、问卷、访谈记录、观察记录）：
   - 资料 = 资料台账（materials.ledger）全部行，未提供 / 被拦截退回之外都算回收（替代、不适用、已收未传、已入库）；
   - 问卷 = 自评包（未作废的），已导入或该角色在该调研包下已有答案（陪填）算回收；
   - 访谈记录 = 访谈场次，观察记录 = 观察 + 技术验证场次（不含已取消），已收尾（要点待确认 / 已确认）算回收。
2. 累积到货曲线按日：与上面同一口径（资料取台账行状态与回执更新时间，问卷取导入时间，场次取收尾时间）；
   回收页签顶部另给资料台账的计划 / 实际 / 逾期三线（arrival，按提供部门各一份，#1647）。
3. 回收完成关口六条（总成 v3.5 5.3 / 5.15.4），各自给满足与否和差什么：
   资料收齐（必需项剩余标“替代 / 不适用”即视为处置）；问卷全部回收或已陪填；场次记录全部同步（已收尾且要点无待确认）；
   追问清单无未闭合（可标放弃 / 转后补）；无未处置的“有冲突”检查点；取证覆盖率（research.gate_missing）。
   每条带 go（未满足时“去处理 →”的页签，#1647）。
4. 问卷规则追问（refresh_survey_asks，《调研与数据同步优化方案》3.5 五类中的四类程序规则；
   “与资料不一致”由调研访谈 Agent 判，不在本模块）：自评低（成熟度 ≤ 1）、高分无证据（≥ 4 且该检查点无资料类答案）、
   部门间矛盾（同题不同受访角色相差 ≥ 2）、不清楚 / 未答（自评包里答“不清楚”或没答）。
   写进现场调研的追问清单（research_asks，origin=survey，origin_ref=规则:题号），派发规则同 research._new_ask；
   可重复执行：同一规则同一题已有的不再新建，不再触发的未闭合追问自动闭合。问卷导入后自动跑。
5. 三类汇总（只读）：问卷汇总（各检查点平均分即雷达、矛盾项、未答项）、访谈汇总（要点按检查点聚合）、观察汇总（观察项四态）。
成熟度分值：答案值是数字取数字；否则取选项在题目选项表中的序号（选项按成熟度由低到高排）；取不到的不参与规则。
审计只记条数，不记答案和要点原文（红线 4）。
"""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import allowed, audit
from ..core.errors import ServiceError
from ..core.permissions import is_manager
from ..core.db import utcnow
from ..models import (MaterialReceipt, MeetingItem, Project, ResearchAsk, ResearchPoint, SelfEvalPack,
                      SurveyAnswer, SurveyQuestion, User)
from . import materials, research

LOW, HIGH, GAP = 1, 4, 2
RULES = {"low": ("ask", "自评成熟度偏低（≤1），请确认现状和已有安排"),
         "noev": ("evidence", "自评成熟度较高（≥4）但未见证据，请提供证明材料"),
         "gap": ("confirm", "不同部门自评相差 ≥2，请当面确认实际做法"),
         "unclear": ("ask", "主责题答“不清楚”或未答，请找对的人确认")}
RULE_NAMES = {"low": "自评低", "noev": "高分无证据", "gap": "部门间矛盾", "unclear": "不清楚 / 未答"}
RINGS = {"materials": "资料", "survey": "问卷", "interview": "访谈记录", "observe": "观察记录"}
WRAPPED = ("points_pending", "confirmed")
_FINAL = {"cancelled"}


def _day(dt: datetime | date | None) -> date | None:
    return dt.date() if isinstance(dt, datetime) else dt


def score(value: str, options: list | None) -> int | None:
    v = (value or "").strip()
    if not v or v.upper() == "X":
        return None
    if v.isdigit():
        return int(v)
    keys = [str(o.get("key", "")) for o in (options or []) if isinstance(o, dict)]
    return keys.index(v) if v in keys else None


# ---- 四类进度与到货曲线 ----

def _material_events(db: Session, project: Project) -> tuple[int, list[date | None]]:
    rows = materials.ledger(db, project)["items"]
    recs = {r.item_code: r for r in db.scalars(select(MaterialReceipt).where(MaterialReceipt.project_id == project.id))}
    got = [_day(recs[x["code"]].updated_at) if x["code"] in recs else None
           for x in rows if x["status"] not in materials.CHASE_OPEN]
    return len(rows), got


def _packs(db: Session, project: Project) -> list[SelfEvalPack]:
    return list(db.scalars(select(SelfEvalPack).where(SelfEvalPack.project_id == project.id,
                                                      SelfEvalPack.status != "superseded").order_by(SelfEvalPack.id)))


def _survey_events(db: Session, project: Project) -> tuple[int, list[date | None], list[str]]:
    packs = _packs(db, project)
    answered = {(a.pack_id, a.respondent_role): _day(a.created_at) for a in db.scalars(
        select(SurveyAnswer).where(SurveyAnswer.project_id == project.id).order_by(SurveyAnswer.id.desc()))}
    got: list[date | None] = []
    missing: list[str] = []
    for p in packs:
        if p.status == "imported":
            got.append(_day(p.imported_at))
        elif (p.pack_id, p.respondent_role) in answered:       # 陪填
            got.append(answered[(p.pack_id, p.respondent_role)])
        elif p.status == "issued":                             # issue 1802：只生成未发出（未导出）的不算应收
            continue
        else:
            missing.append(p.respondent_role)
    return len(got) + len(missing), got, missing


def _session_events(db: Session, project: Project, kinds: tuple[str, ...]) -> tuple[int, list[date | None]]:
    ms = [m for m in research._sessions(db, project) if m.kind in kinds and m.status not in _FINAL]
    return len(ms), [_day(m.wrapped_at) or m.day for m in ms if m.status in WRAPPED]


def _ring(key: str, total: int, got: list) -> dict[str, Any]:
    return {"key": key, "name": RINGS[key], "total": total, "done": len(got),
            "ratio": round(len(got) / total, 4) if total else 0.0}


def _curve(events: dict[str, list[date | None]], today: date) -> list[dict[str, Any]]:
    """按日累计到货；没有时间的记到今天。"""
    days: dict[date, dict[str, int]] = defaultdict(lambda: dict.fromkeys(RINGS, 0))
    for k, ds in events.items():
        for d in ds:
            days[d or today][k] += 1
    run = dict.fromkeys(RINGS, 0)
    out = []
    for d in sorted(days):
        for k in RINGS:
            run[k] += days[d][k]
        out.append({"day": d.isoformat(), **run, "total": sum(run.values())})
    return out


def _arrival_rows(db: Session, project: Project, today: date) -> list[dict[str, Any]]:
    """资料台账逐项：提供部门、约定日期、到货日、是否逾期（与四环“资料”同一口径）。"""
    recs = {r.item_code: r for r in db.scalars(select(MaterialReceipt).where(MaterialReceipt.project_id == project.id))}
    out = []
    for x in materials.ledger(db, project, today)["items"]:
        r = recs.get(x["code"])
        got = None if x["status"] in materials.CHASE_OPEN else (_day(r.updated_at) if r is not None else None) or today
        out.append({"dept": x["provider"], "due": date.fromisoformat(x["due_on"]) if x["due_on"] else None,
                    "got": got, "overdue": x["overdue"]})
    return out


def _cum(ds: list[date]) -> list[dict[str, Any]]:
    run, out = 0, []
    for d in sorted(set(ds)):
        run += ds.count(d)
        out.append({"day": d.isoformat(), "n": run})
    return out


def arrival(rows: list[dict[str, Any]], today: date) -> dict[str, Any]:
    """累积到货曲线（演示 v10 p59-onsite 回收页签）：计划 = 按约定日期累计应到，实际 = 按到货日累计，逾期 = 约定已过仍未到；
    全部与按提供部门各一份，前端按部门筛选只换数据不重算（2.12 唯一数据源）。纯函数。"""
    def one(rs: list[dict[str, Any]]) -> dict[str, Any]:
        return {"total": len(rs), "got": sum(1 for r in rs if r["got"]), "overdue": sum(1 for r in rs if r["overdue"]),
                "plan": _cum([r["due"] for r in rs if r["due"]]), "actual": _cum([r["got"] for r in rs if r["got"]])}
    depts = list(dict.fromkeys(r["dept"] for r in rows if r["dept"]))
    return {"today": today.isoformat(), "depts": depts, "all": one(rows),
            "by_dept": {d: one([r for r in rows if r["dept"] == d]) for d in depts}}


# ---- 关口六条 ----

# 每条未满足时“去处理 →”的去处（相对 /project/<code>/）
GO = {"materials": "n2-run?tab=collect&v=ledger", "survey": "n2-prep?tab=survey", "sessions": "n2-run?tab=sess",
      "asks": "n2-run?tab=collect&v=asks", "conflicts": "n2-run?tab=ov", "coverage": "n2-run?tab=ov"}


def _cond(key: str, label: str, missing: list[str]) -> dict[str, Any]:
    return {"key": key, "label": label, "ok": not missing, "missing": missing, "go": GO[key]}


def gate(db: Session, project: Project, survey_missing: list[str] | None = None) -> list[dict[str, Any]]:
    if survey_missing is None:
        survey_missing = _survey_events(db, project)[2]
    n = materials.required_open(db, project)
    sessions = [m for m in research._sessions(db, project) if m.status not in _FINAL]
    unsynced = [m for m in sessions if m.status != "confirmed"]
    open_asks = sum(1 for _ in db.scalars(select(ResearchAsk.id).where(ResearchAsk.project_id == project.id,
                                                                       ResearchAsk.status == "open")))
    rows = research.matrix(db, project)["rows"]
    conflicts = [r["checkpoint"] for r in rows if r["state"] == "conflict" and not r["waived"]]
    return [
        _cond("materials", "资料收齐（剩余项标替代 / 不适用）", [f"必需资料还有 {n} 项未回收"] if n else []),
        _cond("survey", "问卷全部回收或已陪填",
              [f"还有 {len(survey_missing)} 份问卷未回：{'、'.join(survey_missing[:5])}"] if survey_missing else []),
        _cond("sessions", "场次记录全部同步（已收尾、要点无待确认）",
              [f"还有 {len(unsynced)} 场未同步"] if unsynced else []),
        _cond("asks", "追问清单无未闭合（可标放弃 / 转后补）", [f"还有 {open_asks} 条追问未闭合"] if open_asks else []),
        _cond("conflicts", "无未处置的“有冲突”检查点",
              [f"还有 {len(conflicts)} 个检查点有冲突"] if conflicts else []),
        _cond("coverage", "取证覆盖率达标", research.gate_missing(db, project)),
    ]


# ---- 放行（回收完成，issue 1816 / AC-p59-onsite-collect-08；总成 5.13.5 动作表）----
# 只给本项目项目经理、六条全满足；放行 = 项目配置快照 collect_gate 键记放行人、时间、条件清单与哈希（同关口 0，不加迁移），
# 项目进分析段（中期材料解锁；research.set_cell 同以 phase > 调研 判已放行）。已放行后条件被推翻，快照保留（2.12 ②）。
RELEASE_KEY = "collect_gate"
GATE_NAME = "回收完成"
NOT_MANAGER = "只有本项目的项目经理能放行回收完成关口"
UNMET = "六条全部满足才能放行"


class CollectError(ServiceError):
    pass


def cond_hash(conds: list[dict[str, Any]]) -> str:
    """条件清单哈希：每条 键 + 满足与否 + 差什么，排序后 sha256 取前 16 位（审计只记它，不记原文）。"""
    raw = json.dumps(sorted((c["key"], c["ok"], c["missing"]) for c in conds), ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def released(db: Session, project: Project) -> dict[str, Any] | None:
    from . import depth
    g = depth._snap(db, project).get(RELEASE_KEY)
    return g if isinstance(g, dict) else None


def _gate_out(db: Session, project: Project, conds: list[dict[str, Any]], user: User | None) -> dict[str, Any]:
    ok = all(c["ok"] for c in conds)
    rel = released(db, project)
    acts: dict[str, str | None] = {}
    if rel is None and user is not None:
        acts["release"] = allowed.not_manager(db, project, user, NOT_MANAGER) or (None if ok else UNMET)
    return {"name": GATE_NAME, "ok": ok, "conditions": conds, "released": rel, **allowed.pack(acts)}


def release(db: Session, user: User, project: Project) -> dict[str, Any]:
    """POST /api/projects/{code}/collect/release。"""
    action = "project.collect.release"
    if not is_manager(db, project, user):
        audit.record(db, actor=user.username, action=action, result="denied", project_code=project.code,
                     gate=GATE_NAME, reason="not_manager")
        db.commit()
        raise CollectError(403, NOT_MANAGER)
    if released(db, project) is not None:
        raise CollectError(409, "回收完成关口已放行")
    conds = gate(db, project)
    h = cond_hash(conds)
    unmet = [c for c in conds if not c["ok"]]
    if unmet:
        audit.record(db, actor=user.username, action=action, result="denied", project_code=project.code,
                     gate=GATE_NAME, conditions=h, reason="unmet", unmet=[c["key"] for c in unmet])
        db.commit()
        raise CollectError(422, {"message": "清单还有未满足项，不能放行", "unmet": unmet})
    from . import depth, stages
    snap = {"at": utcnow().isoformat(timespec="seconds"), "by": user.username, "hash": h,
            "conditions": [{"key": c["key"], "label": c["label"]} for c in conds]}
    depth._save(db, depth._row(db, project), RELEASE_KEY, snap)
    if project.phase < stages.ANALYSIS:
        project.phase = stages.ANALYSIS
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 gate=GATE_NAME, conditions=h, checks=len(conds))
    db.commit()
    from ..services import jobs
    from . import runs                       # issue 2150：放行后平台排一次只生成 D3 的运行（已有正文的不动，可重复执行）
    jobs.enqueue(db, runs.FACTS_JOB, {"project": project.code, "by": user.username, "trigger": "collect_release"},
                 created_by=user.username, project_code=project.code, max_attempts=3)
    return summary(db, project, user=user)


def summary(db: Session, project: Project, today: date | None = None, user: User | None = None) -> dict[str, Any]:
    today = today or research.bj_today()
    mt, mg = _material_events(db, project)
    st, sg, smiss = _survey_events(db, project)
    it, ig = _session_events(db, project, ("interview",))
    ot, og = _session_events(db, project, ("observe", "tech"))
    conds = gate(db, project, smiss)
    asks = research.list_asks(db, project, "")
    return {"rings": [_ring("materials", mt, mg), _ring("survey", st, sg), _ring("interview", it, ig),
                      _ring("observe", ot, og)],
            "curve": _curve({"materials": mg, "survey": sg, "interview": ig, "observe": og}, today),
            "arrival": arrival(_arrival_rows(db, project, today), today),
            "gate": _gate_out(db, project, conds, user),
            "asks": [a for a in asks if a["status"] == "open"],
            "asks_closed": sum(a["status"] in ("closed", "dropped") for a in asks)}


# ---- 问卷规则追问 ----

def _questions(db: Session, qids: set[str]) -> dict[str, SurveyQuestion]:
    return {q.qid: q for q in db.scalars(select(SurveyQuestion).where(SurveyQuestion.qid.in_(qids)))} if qids else {}


def _answers(db: Session, project: Project) -> list[SurveyAnswer]:
    return list(db.scalars(select(SurveyAnswer).where(SurveyAnswer.project_id == project.id, SurveyAnswer.kind == "closed",
                                                      SurveyAnswer.fact_status != "superseded")))


def triggers(db: Session, project: Project) -> dict[str, dict[str, Any]]:
    """{规则:题号: {rule, qid, control, dept}}，程序规则，可复现。"""
    ans = _answers(db, project)
    packs = _packs(db, project)
    qs = _questions(db, {a.qid for a in ans} | {q for p in packs for q in (p.qids or [])})
    evidenced = {a.control for a in ans if a.source == "document" or a.fact_status == "evidence"}
    by_q: dict[str, dict[str, int]] = defaultdict(dict)
    out: dict[str, dict[str, Any]] = {}

    def put(rule: str, qid: str, control: str, dept: str) -> None:
        out.setdefault(f"{rule}:{qid}"[:32], {"rule": rule, "qid": qid, "control": control, "dept": dept})

    for a in ans:
        if a.channel == "prefill":
            continue
        s = score(a.value, qs[a.qid].options if a.qid in qs else None)
        if s is None:
            continue
        by_q[a.qid][a.respondent_role] = s
        if s <= LOW:
            put("low", a.qid, a.control, a.respondent_role)
        elif s >= HIGH and a.control not in evidenced:
            put("noev", a.qid, a.control, a.respondent_role)
    for qid, roles in by_q.items():
        if len(roles) >= 2 and max(roles.values()) - min(roles.values()) >= GAP:
            put("gap", qid, qs[qid].control if qid in qs else "", "")
    have = {(a.pack_id, a.respondent_role, a.qid) for a in ans}
    for p in packs:
        if p.status != "imported" and not any(k[:2] == (p.pack_id, p.respondent_role) for k in have):
            continue                                                       # 没回的问卷不算未答（算未回收）
        for qid in p.qids or []:
            if qid in (p.unclear_qids or []) or (p.pack_id, p.respondent_role, qid) not in have:
                put("unclear", qid, qs[qid].control if qid in qs else "", p.respondent_role)
    return out


AUTO_CLOSED = "规则不再触发"          # 程序闭合的标记；再次触发时只重开带这个标记的（总成 5.12.11，issue 1680）


def refresh_survey_asks(db: Session, user: User | None, project: Project) -> dict[str, int]:
    """可重复执行：新触发的建追问；不再触发的未闭合追问由程序闭合（reason 记 AUTO_CLOSED）；程序闭合过的再次触发时重开。
    人标“放弃 / 转后补”的、导入或访谈闭合的不重开。"""
    want = triggers(db, project)
    existing = {a.origin_ref: a for a in db.scalars(select(ResearchAsk).where(
        ResearchAsk.project_id == project.id, ResearchAsk.origin == "survey"))}
    actor = user.username if user is not None else "platform"
    made = closed = reopened = 0
    for ref, a in existing.items():
        if ref not in want and a.status == "open":
            a.status, a.closed_at, a.reason = "closed", utcnow(), AUTO_CLOSED
            closed += 1
        elif ref in want and a.status == "closed" and a.reason == AUTO_CLOSED:
            a.status, a.closed_at, a.reason = "open", None, ""
            reopened += 1
    for ref in sorted(set(want) - set(existing)):
        t = want[ref]
        kind, text = RULES[t["rule"]]
        research._new_ask(db, project, kind=kind, origin="survey", origin_ref=ref, checkpoint=t["control"],
                          dept=t["dept"], text=f"{RULE_NAMES[t['rule']]}（{t['qid']}）：{text}", actor=actor)
        made += 1
    db.commit()
    if made or closed or reopened:
        audit.record(db, actor=actor, action="research.survey_asks", result="ok", project_code=project.code,
                     made=made, closed=closed, reopened=reopened)
    return {"made": made, "closed": closed, "reopened": reopened}


# ---- 三类汇总（只读） ----

def survey_digest(db: Session, project: Project) -> dict[str, Any]:
    ans = [a for a in _answers(db, project) if a.channel != "prefill"]
    qs = _questions(db, {a.qid for a in ans})
    per: dict[str, list[int]] = defaultdict(list)
    for a in ans:
        s = score(a.value, qs[a.qid].options if a.qid in qs else None)
        if s is not None:
            per[a.control].append(s)
    trig = triggers(db, project).values()
    return {"radar": [{"control": c, "avg": round(sum(v) / len(v), 2), "n": len(v)} for c, v in sorted(per.items())],
            "conflicts": [{"qid": t["qid"], "control": t["control"]} for t in trig if t["rule"] == "gap"],
            "unanswered": [{"qid": t["qid"], "control": t["control"], "dept": t["dept"]}
                           for t in trig if t["rule"] == "unclear"]}


def interview_digest(db: Session, project: Project) -> list[dict[str, Any]]:
    mids = {m.id for m in research._sessions(db, project) if m.kind == "interview"}
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in db.scalars(select(ResearchPoint).where(ResearchPoint.project_id == project.id,
                                                    ResearchPoint.status.in_(("draft", "confirmed")))
                        .order_by(ResearchPoint.id)):
        if mids & set(p.sessions or []):
            groups[p.checkpoint].append({"code": p.code, "statement": p.statement, "dept": p.dept,
                                         "state": p.evidence_state, "state_name": research.POINT_STATES.get(p.evidence_state, ""),
                                         "status": p.status, "leads": len(p.lead_names or [])})
    return [{"checkpoint": cp, "points": ps} for cp, ps in sorted(groups.items())]


def observe_digest(db: Session, project: Project) -> list[dict[str, Any]]:
    ms = {m.id: m for m in research._sessions(db, project) if m.kind in ("observe", "tech")}
    groups: dict[str, dict[str, int]] = defaultdict(lambda: dict.fromkeys(research.OBS_RESULTS, 0))
    if ms:
        for i in db.scalars(select(MeetingItem).where(MeetingItem.meeting_id.in_(ms), MeetingItem.kind == "obs")):
            if i.result in research.OBS_RESULTS:
                groups[i.checkpoint][i.result] += 1
    return [{"checkpoint": cp, "counts": c} for cp, c in sorted(groups.items())]


def digests(db: Session, project: Project) -> dict[str, Any]:
    return {"survey": survey_digest(db, project), "interview": interview_digest(db, project),
            "observe": observe_digest(db, project), "result_names": research.OBS_RESULTS}
