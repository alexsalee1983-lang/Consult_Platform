"""访谈后补充（六期 A110，框架 v0.3 ⑨，问答型）：只问访谈后才知道的，逐处给证据编号与选项（含“再补证”）。

视图层，不建表、不迁移；题目由程序从现有数据生成：
- conflict 矛盾定案：同一题不同受访角色说法相互矛盾、还待确认（答案池 survey_answers.conflict）。
  选项 = 以某角色说法为准（survey.confirm_fact，其余同题答案作废）/ 再补证（survey.need_evidence）。
  A109 #833 现场访谈冲突、A108 #830 自评冲突合并后同样写进答案池冲突标记，这里自动接上。
- wording 口径敏感点：不符合且优先级高、还没做过口径判断的发现（同 A74 规则）。
  选项 = 保持原文 / 改口径（写改后的现状）/ 再补证（同 A112，结论改证据不足并开证据不足卡）。
- low_conf 低置信确认：只有一个受访角色、同题没有已确认答案的待确认事实。选项 = 确认 / 再补证。
- pending 启动会待定项：A103 回流里点了“待定”、进问题清单（meeting_events target=issues、status=open）的项。
  选项 = 按原建议定 / 改为…（写值，过机密级检测）；定下后回写会议项结果，事件标 done；
  F 类（期望与约束，合同外需求除外）定为“改为…”的同步写 A30 定制项（source=meeting，客户书面要求层，直接生效）。
结果进决定记录：矛盾、低置信、待定项记成已处理确认卡（kind 访谈后补充）；口径照 A74 记“口径敏感”卡。消费方 A111。
“再补证”进 ⑦ 催收：A108 #830 合并后按待补证事实与证据不足卡出催收（本模块不另建催收）。
审计只记题号、选项键与值长度，不记原文。
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..models import Confirmation, Meeting, MeetingEvent, MeetingItem, Project, SurveyAnswer, User
from ..services import guard
from . import analysis_desk, customizations, findings, gap_judgement, meetings
from . import survey as ssvc

KIND = "访谈后补充"
AGENT = "访谈后补充"
KINDS = (("conflict", "矛盾定案"), ("wording", "口径敏感点"), ("low_conf", "低置信确认"), ("pending", "启动会待定项"))
EVIDENCE = {"key": "evidence", "text": "再补证"}
MAX_VALUE = 200
CUSTOM_CATEGORIES = ("F",)   # 期望与约束：定为“改为…”同步成 A30 定制项（合同外需求走变更单，不在此）
MAX_HISTORY = 50


class PostInterviewError(ValueError):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _answers(db: Session, project: Project) -> dict[str, list[SurveyAnswer]]:
    out: dict[str, list[SurveyAnswer]] = {}
    for a in db.scalars(select(SurveyAnswer).where(
            SurveyAnswer.project_id == project.id, SurveyAnswer.kind == "closed",
            SurveyAnswer.fact_status != "superseded").order_by(SurveyAnswer.id)):
        out.setdefault(a.qid, []).append(a)
    return out


def _label(db: Session, a: SurveyAnswer) -> str:
    return ssvc.option_label(db, a.qid, a.value) or a.value


def _q(qid: str, kind: str, title: str, evidence: list[str], options: list[dict], detail: str = "") -> dict[str, Any]:
    return {"id": qid, "kind": kind, "kind_name": dict(KINDS)[kind], "title": title, "detail": detail,
            "evidence": evidence, "options": options}


def _fact_questions(db: Session, project: Project) -> list[dict[str, Any]]:
    out = []
    for qid, rows in _answers(db, project).items():
        if any(a.fact_status in ("confirmed", "auto") for a in rows):
            continue
        pend = [a for a in rows if a.fact_status == "pending"]
        if any(a.conflict for a in pend):
            opts = [{"key": f"a{a.id}", "text": f"以{a.respondent_role}说法为准：{_label(db, a)}"} for a in pend]
            out.append(_q(f"c:{qid}", "conflict", f"{qid}（控制项 {rows[0].control}）各方说法不一，请定案",
                          [f"{qid}·{a.respondent_role}" for a in pend], [*opts, EVIDENCE]))
        elif len(pend) == 1 and len({a.respondent_role for a in rows}) == 1:
            a = pend[0]
            out.append(_q(f"l:{a.id}", "low_conf", f"{qid}（控制项 {a.control}）只有{a.respondent_role}一方说法，"
                          f"是否确认：{_label(db, a)}", [f"{qid}·{a.respondent_role}"],
                          [{"key": "confirm", "text": "确认"}, EVIDENCE]))
    return out


def _settled_wording(db: Session, project: Project) -> set[str]:
    return {t.split(" ", 1)[0] for t in db.scalars(select(Confirmation.title).where(
        Confirmation.project_id == project.id, Confirmation.kind == analysis_desk.WORDING_KIND))}


def _wording_questions(db: Session, project: Project) -> list[dict[str, Any]]:
    done = _settled_wording(db, project)
    out = []
    for f in findings.list_for_project(db, project):
        if f.status not in findings.EDITABLE or f.conclusion != "unmet" or f.fid in done:
            continue
        if (f.priority or analysis_desk.rule_priority(f.impact, f.likelihood)) != "高":
            continue
        out.append(_q(f"w:{f.fid}", "wording", f"{f.fid} {f.item}：不符合且风险高，可能触及客户口径",
                      list(f.evidence_refs or []) or [f.fid],
                      [{"key": "keep", "text": "保持原文"}, {"key": "edit", "text": "改口径（写改后的现状）"}, EVIDENCE],
                      detail=f"现状：{f.current}"))
    return out


def _pending_rows(db: Session, project: Project) -> list[tuple[MeetingEvent, MeetingItem, Meeting]]:
    return list(db.execute(
        select(MeetingEvent, MeetingItem, Meeting).join(MeetingItem, MeetingItem.id == MeetingEvent.item_id)
        .join(Meeting, Meeting.id == MeetingEvent.meeting_id)
        .where(MeetingEvent.project_id == project.id, MeetingEvent.target == "issues", MeetingEvent.status == "open")
        .order_by(MeetingEvent.id)).tuples())


def _pending_questions(db: Session, project: Project) -> list[dict[str, Any]]:
    return [_q(f"p:{e.id}", "pending", f"启动会待定：{i.label}", [f"会议{m.id}·{i.category}·{i.key}"],
               [{"key": "confirm", "text": f"按原建议定：{i.suggested}" if i.suggested else "按原建议定"},
                {"key": "change", "text": "改为…"}], detail=f"会上建议：{i.suggested}")
            for e, i, m in _pending_rows(db, project)]


def _history(db: Session, project: Project) -> list[dict[str, Any]]:
    return [{"id": c.id, "kind": c.kind, "title": c.title, "choice": c.choice, "resolution": c.resolution,
             "by": c.resolved_by, "at": c.resolved_at.isoformat() if c.resolved_at else None}
            for c in db.scalars(select(Confirmation).where(
                Confirmation.project_id == project.id, Confirmation.status == "resolved",
                Confirmation.kind.in_((KIND, analysis_desk.WORDING_KIND))).order_by(Confirmation.id.desc())
                .limit(MAX_HISTORY))]


def questions(db: Session, project: Project) -> list[dict[str, Any]]:
    order = [k for k, _ in KINDS]
    qs = [*_fact_questions(db, project), *_wording_questions(db, project), *_pending_questions(db, project)]
    return sorted(qs, key=lambda q: order.index(q["kind"]))


def view(db: Session, project: Project) -> dict[str, Any]:
    qs = questions(db, project)
    return {"questions": qs, "open": len(qs), "kinds": [{"key": k, "name": n} for k, n in KINDS],
            "history": _history(db, project)}


def _value(raw: Any) -> str:
    v = str(raw or "").strip()
    if not v:
        raise PostInterviewError(422, "改为…须写改后的内容")
    if len(v) > MAX_VALUE:
        raise PostInterviewError(422, f"不超过 {MAX_VALUE} 字")
    if guard.check(v).blocked:
        raise PostInterviewError(422, "内容命中机密级检测，没有保存")
    return v


def _record(db: Session, user: User, project: Project, title: str, choice: str, options: list[dict],
            resolution: str) -> None:
    db.add(Confirmation(project_id=project.id, kind=KIND, title=title[:256], agent=AGENT, status="resolved",
                        resolution=resolution, options=options, choice=choice, deliverable_code="D3",
                        created_by=user.username, resolved_by=user.username, resolved_at=utcnow()))


def answer(db: Session, user: User, project: Project, qid: str, choice: str, value: str = "") -> dict[str, Any]:
    q = next((x for x in questions(db, project) if x["id"] == qid), None)
    if q is None:
        raise PostInterviewError(404, "没有这道题，或已经定过")
    opts = {o["key"]: o["text"] for o in q["options"]}
    if choice not in opts:
        raise PostInterviewError(422, "选项取值不对")
    kind, ref = q["kind"], qid.split(":", 1)[1]
    text = opts[choice]
    try:
        if kind == "wording":
            if choice == "evidence":
                gap_judgement.act(db, user, project, ref, "evidence")
            else:
                payload: dict[str, Any] = {"keep": True} if choice == "keep" else {"fields": {"current": _value(value)}}
                analysis_desk.act(db, user, project, ref, "wording", payload)
        elif kind == "pending":
            e, i, _ = next(r for r in _pending_rows(db, project) if str(r[0].id) == ref)
            v = _value(value) if choice == "change" else ""
            i.result, i.value, i.decided_by, i.decided_at = choice, v, user.username, utcnow()
            e.status, e.consumed_at = "done", utcnow()
            text = f"{i.label}：{v or i.suggested}"
            _record(db, user, project, q["title"], choice, q["options"], text)
            db.commit()
            if choice == "change" and i.category in CUSTOM_CATEGORIES and i.key != meetings.EXTRA_KEY:
                customizations.from_d1(db, user, project, text, source="meeting")   # A30 定制项，自带提交与审计
        else:
            pool = _answers(db, project).get(ref, []) if kind == "conflict" else \
                [a for rows in _answers(db, project).values() for a in rows if str(a.id) == ref]
            if choice == "evidence":
                for a in pool:
                    if a.fact_status == "pending":
                        a.fact_status = "evidence"
                        a.spot_check = "" if a.spot_check == "pending" else a.spot_check
            _record(db, user, project, q["title"], choice, q["options"], text)
            if choice == "evidence":
                db.commit()
            else:
                pick = pool[0] if kind == "low_conf" else next(a for a in pool if f"a{a.id}" == choice)
                ssvc.confirm_fact(db, user, project, pick, pick.respondent_role)   # 自带提交与审计
    except (analysis_desk.DeskError, gap_judgement.GapJudgementError) as e:
        raise PostInterviewError(e.status, e.detail) from e
    except ssvc.SurveyError as e:
        raise PostInterviewError(e.status, str(e.detail)) from e
    audit.record(db, actor=user.username, action="post_interview.answer", result="allowed",
                 project_code=project.code, qid=qid, choice=choice, value_len=len(value or ""))
    return {"id": qid, "kind": kind, "choice": choice}
