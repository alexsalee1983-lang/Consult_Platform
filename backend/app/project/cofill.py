"""六期 A240（v3.5 5.13.4，#1597）：全屏陪填——程序，不调模型。

- 入口：现场调研 › 场次会前“陪填问卷（N 题未答）”，会上也能开；只有访谈场次、未开始或进行中的场次能陪填。
- 题目：项目最近一份调研包里的封闭题（行业题面按 survey.question_json），带建议填写角色（题库 _meta.respondent_roles）
  和跳题条件（_meta.skip：{选项键: [被跳过的题号]}，程序按选项自动跳）；N = 本部门还没答过的题数
  （本部门答过 = 答案池里受访角色以部门名开头的答案，或本部门任一场次陪填记过的题，含“不清楚 / 不适用”）。
- 提交：闭合选项与“不清楚”（X）经 survey.import_results 进问卷汇总（channel=onsite、source=oral，
  受访角色记“部门·陪填·第 N 场”）；“不适用”不进答案池，只在场次陪填记录里记；
  勾“有证据”的只记“会后收”：回收台账加一条应收（R-场次-序号，来源 = 本场，截止 = 场次日 + 3 个工作日）；
  每题在场次条目里记一条 kind=cofill（同题再提交覆盖），提交后重算矩阵缺口追问（本场提纲四类继承随之刷新）。
- 断网：前端本地草稿（components/CoFill.jsx），联网提交成功后清除；后端不存草稿。
审计只记场次编号、题数、计数，不记题面与答案（红线 4）；严格保护项目由 import_results 查客户书面同意（红线 5）。
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core import audit
from ..models import MaterialReceipt, Meeting, MeetingItem, Project, SurveyAnswer, SurveyPack, SurveyQuestion, User
from . import research, survey

KIND = "cofill"
UNCLEAR = survey.UNCLEAR             # X = 不清楚
NA = "NA"                            # 不适用：不进答案池
OPEN_STATUS = ("planned", "live")
MAX_ANSWERS = 200


def _pack(db: Session, project: Project) -> SurveyPack | None:
    return db.scalar(select(SurveyPack).where(SurveyPack.project_id == project.id).order_by(SurveyPack.id.desc()))


def _questions(db: Session, pack: SurveyPack | None) -> list[SurveyQuestion]:
    if pack is None or not pack.qids:
        return []
    qs = {q.qid: q for q in db.scalars(select(SurveyQuestion).where(SurveyQuestion.qid.in_(pack.qids),
                                                                  SurveyQuestion.kind == "closed"))}
    return [qs[q] for q in pack.qids if q in qs]


def _dept_meetings(db: Session, project: Project, dept: str) -> list[int]:
    return list(db.scalars(select(Meeting.id).where(Meeting.project_id == project.id, Meeting.dept == dept,
                                                    Meeting.kind.in_(research.SESSION_KINDS))))


def _done(db: Session, project: Project, m: Meeting) -> dict[str, str]:
    """本部门已答过的题 → 显示值（选项键 / X / NA）。"""
    out: dict[str, str] = {}
    if m.dept:
        for a in db.scalars(select(SurveyAnswer).where(SurveyAnswer.project_id == project.id,
                                                       SurveyAnswer.respondent_role.startswith(f"{m.dept}·", autoescape=True),
                                                       SurveyAnswer.fact_status != "superseded")):
            out[a.qid] = a.value
    mids = _dept_meetings(db, project, m.dept) if m.dept else [m.id]
    for i in db.scalars(select(MeetingItem).where(MeetingItem.meeting_id.in_(mids), MeetingItem.kind == KIND)):
        out.setdefault(i.key, i.result)
    return out


def _check(m: Meeting) -> None:
    if m.kind != "interview":
        raise research.ResearchError(422, "只有访谈场次能陪填问卷")
    if m.status not in OPEN_STATUS:
        raise research.ResearchError(409, f"场次{research.STATUS.get(m.status, m.status)}，不能陪填")


def role_of(m: Meeting) -> str:
    return f"{m.dept or '受访部门'}·陪填·第{m.seq}场"[:32]


def view(db: Session, project: Project, m: Meeting) -> dict[str, Any]:
    """陪填层数据：题目、已答、未答数。不写库。"""
    pack = _pack(db, project)
    done = _done(db, project, m)
    qs = []
    for q in _questions(db, pack):
        meta = survey.question_meta(q)
        j = survey.question_json(q, project.industry)
        roles = meta.get("respondent_roles") or []
        raw = meta.get("skip")
        skip: dict = raw if isinstance(raw, dict) else {}
        qs.append({"qid": q.qid, "checkpoint": q.control, "text": j["text"],
                   "options": [o for o in q.options if o.get("key") != UNCLEAR],
                   "roles": [str(r) for r in roles][:3], "skip": {str(k): [str(x) for x in v] for k, v in skip.items()},
                   "answered": done.get(q.qid, "")})
    unanswered = sum(1 for q in qs if not q["answered"])
    return {"session": m.id, "seq": m.seq, "dept": m.dept, "pack": pack.code if pack is not None else "",
            "questions": qs, "unanswered": unanswered, "open": m.kind == "interview" and m.status in OPEN_STATUS}


def submit(db: Session, user: User, project: Project, m: Meeting, answers: list[dict]) -> dict[str, Any]:
    """answers：[{qid, value: 选项键 / X / NA, evidence: bool}]。一次提交一份；返回计数与新未答数。"""
    _check(m)
    pack = _pack(db, project)
    if pack is None:
        raise research.ResearchError(409, "项目还没有调研包，没有可陪填的问卷")
    qs = {q.qid: q for q in _questions(db, pack)}
    if not answers or len(answers) > MAX_ANSWERS:
        raise research.ResearchError(422, f"一次提交 1～{MAX_ANSWERS} 题")
    picked: dict[str, dict] = {}
    for a in answers:
        qid, value = str(a.get("qid") or ""), str(a.get("value") or "")
        q = qs.get(qid)
        if q is None:
            raise research.ResearchError(422, f"{qid[:32]} 不在本问卷里")
        if value not in {o.get("key") for o in q.options} | {UNCLEAR, NA}:
            raise research.ResearchError(422, f"{qid} 的选项 {value[:8]} 不存在")
        picked[qid] = {"value": value, "evidence": bool(a.get("evidence"))}
    to_pool = [survey.AnswerIn(qid=k, value=v["value"], source="oral") for k, v in picked.items() if v["value"] != NA]
    out: dict[str, Any] = {"facts": 0, "unclear": 0}
    if to_pool:
        res = survey.import_results(db, user, project, pack.code, pack.pack_hash,
                                    [survey.ResponseIn(respondent_role=role_of(m), answers=to_pool)], channel="onsite")
        out = {"facts": res["facts"], "unclear": res["unclear"]}
    due = research.add_workdays(m.day or research.bj_today(), research.DUE_WORKDAYS)
    prefix = research.receivable_prefix(m)
    n_recv = db.scalar(select(func.count(MaterialReceipt.id)).where(
        MaterialReceipt.project_id == project.id, MaterialReceipt.item_code.like(f"{prefix}%"))) or 0
    have = {i.key: i for i in db.scalars(select(MeetingItem).where(MeetingItem.meeting_id == m.id,
                                                                   MeetingItem.kind == KIND))}
    seq = (db.scalar(select(func.max(MeetingItem.seq)).where(MeetingItem.meeting_id == m.id)) or 0)
    recv = 0
    for qid, v in picked.items():
        q = qs[qid]
        it = have.get(qid)
        if it is None:
            seq += 1
            it = MeetingItem(meeting_id=m.id, category=research.CATEGORY, key=qid, label=qid[:64], kind=KIND,
                             checkpoint=q.control[:64], seq=seq, recorded_by=user.username)
            db.add(it)
        new_ev = v["evidence"] and it.tag != "evidence"
        it.result, it.tag = v["value"], "evidence" if v["evidence"] or it.tag == "evidence" else ""
        if new_ev:
            n_recv += 1
            recv += 1
            db.add(MaterialReceipt(project_id=project.id, item_code=f"{prefix}{n_recv:02d}", status="missing",
                                   note=f"会后收：{q.control} 证据（陪填 {qid}）"[:200], due_on=due, blocked_count=0,
                                   updated_by=user.username))
    db.commit()
    asks = research.refresh_gap_asks(db, user, project)
    na = sum(1 for v in picked.values() if v["value"] == NA)
    audit.record(db, actor=user.username, action="research.cofill", result="ok", project_code=project.code,
                 session=m.id, pack=pack.code, answered=len(picked), not_applicable=na, receivables=recv, **out)
    return {**out, "not_applicable": na, "receivables": recv, "asks": asks,
            "unanswered": view(db, project, m)["unanswered"]}
