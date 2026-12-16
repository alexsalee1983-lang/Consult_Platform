"""六期 B49④：萃取访谈（docs/交付链人机分工与页面.md 第九节 6 ④；萃取四档第四档）。

每月一轮（运维命令 python -m app.cli interview-plan，或后台任务），每个产品最多 1 次：
1. 选题：知识缺口池里分流为“公司做法 / 经验”（route=extract）、近期需求（demand，在做与即将开工的同类项目数）
   ≥ 1 的未关闭缺口，按需求、排序值从高到低取第一条；近 TOPIC_DAYS 天访谈过的缺口不再选。
2. 受访人：按项目履历，做过该产品项目（在做或已验收）最多的在职成员；近 BURDEN_DAYS 天已受访的不选（单人负担封顶）。
   知识专家：在职知识专家里手上未收尾访谈最少的。两边都选不出来就跳过这个产品，下月再排。
3. 提纲：kb-builder 经 agents/call.py（走网关）备 5～8 题；消息与提纲都过机密级检测，模型不可用、演示模式、
   检测命中时改用模板提纲。消息只有产品和缺口键，不含客户资料。kb-builder 是知识侧 Agent：选题用的需求数、
   项目数等只是平台内的聚合计数，不传项目编号、成员、项目内容（六期 #1490，tests/test_interview.py 逐字锁住消息）。
4. 预约进受访人和知识专家的“我的任务”；访谈后专家（或受访人）上传转写稿（过机密级检测），受访人确认后
   才以 Markdown 投料（知识投料箱），照常解析、去标识、拆候选条目、进公司做法确认队列（B17）；退回则清空转写稿。
贡献：受访人、萃取题作答人看得到自己贡献的条目数（被引用次数暂无统一计数，只展示条目数）。
开关跟 B46 静默萃取（SILENT_MINING），生产一律不生效。审计只记编号、产品、长度，不记转写稿原文。
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..agents import call
from ..core import audit
from ..core.db import aware, utcnow
from ..kb import gap_plan, intake
from ..models import ExtractionInterview, ExtractionQuestion, KbGap, ProjectMember, User
from ..services import gateway, guard, jobs
from . import extraction_trigger as et
from . import silent_mining
from ..core.errors import ServiceError

AGENT = "kb-builder"
TOPIC_DAYS = 180
BURDEN_DAYS = 90
LEAD_DAYS = 7
TRANSCRIPT_MAX = 20000
OPEN = ("scheduled", "transcribed")
JOB_KIND = "b49.interview_month"
TEMPLATE = ("1. 这一项在我们公司通常怎么做？分哪几步？\n"
            "2. 有没有常用的经验数值或判断阈值？分别适用于什么情况？\n"
            "3. 新人最容易在哪一步出错？怎么提前避免？\n"
            "4. 什么情况下不适用这个做法？换成什么做法？\n"
            "5. 有哪些可以沉淀成模板或检查清单的部分？\n"
            "（只谈公司做法和经验，不提客户名称、项目代号和客户原文。）")


class InterviewError(ServiceError):
    pass


def enabled() -> bool:
    return silent_mining.enabled()


def _month(now: datetime) -> str:
    return now.strftime("%Y-%m")


def _since(now: datetime, days: int) -> datetime:
    return now - timedelta(days=days)


def _topic(db: Session, product: str, now: datetime) -> KbGap | None:
    done = {gid for gid, at in db.execute(select(ExtractionInterview.gap_id, ExtractionInterview.created_at))
            if gid is not None and aware(at) >= _since(now, TOPIC_DAYS)}
    gaps = [g for g in db.scalars(select(KbGap).where(KbGap.status == "open", KbGap.route == "extract",
                                                      KbGap.demand >= 1))
            if g.id not in done and product in gap_plan._key_products(g.gap_key)]
    gaps.sort(key=lambda g: (-g.demand, -(g.score or 0), g.id))
    return gaps[0] if gaps else None


def _interviewee(db: Session, product: str, now: datetime) -> str:
    pids = [pid for pid, p in gap_plan._products(db).items() if p == product]
    if not pids:
        return ""
    busy = {u for u, at in db.execute(select(ExtractionInterview.interviewee, ExtractionInterview.created_at))
            if aware(at) >= _since(now, BURDEN_DAYS)}
    history = Counter(db.scalars(select(User.username).join(ProjectMember, ProjectMember.user_id == User.id)
                                 .where(ProjectMember.project_id.in_(pids), User.is_active.is_(True))))
    pool = [u for u in history if u not in busy]
    return min(pool, key=lambda u: (-history[u], u)) if pool else ""


def _expert(db: Session, exclude: str) -> str:
    names = [n for n in db.scalars(select(User.username).where(User.id.in_(et._experts(db)))) if n != exclude]
    if not names:
        return ""
    load = Counter(db.scalars(select(ExtractionInterview.expert).where(ExtractionInterview.status.in_(OPEN))))
    return min(names, key=lambda u: (load[u], u))


def _outline(db: Session, product: str, topic: str, actor: str) -> tuple[str, str]:
    msg = (f"请为一次约 15 分钟的萃取访谈备提纲。产品：{product}；主题：公司做法缺口“{topic}”。"
           "列 5～8 个问题，按做法步骤、经验数值与阈值、常见坑、适用条件、可沉淀的模板排列；"
           "只问公司做法和经验，不要求受访人提供客户名称、项目代号或客户原文。只输出问题列表。")
    if guard.check(msg).blocked:
        return TEMPLATE, "template"
    try:
        res = call.call(db, AGENT, msg, actor=actor)
    except (gateway.GatewayError, call.OutputInvalid):
        return TEMPLATE, "template"
    text = (res.completion.text or "").strip()
    if res.completion.demo or not text or guard.check(text).blocked:
        return TEMPLATE, "template"
    return text[:4000], "agent"


def plan_month(db: Session, now: datetime | None = None, *, actor: str = "platform") -> dict[str, int]:
    """每个产品本月最多排 1 次访谈。提交并审计（只记计数）。"""
    now = now or utcnow()
    result = dict.fromkeys(("products", "existing", "no_topic", "no_one", "scheduled"), 0)
    if not enabled():
        return result
    month = _month(now)
    have = set(db.scalars(select(ExtractionInterview.product).where(ExtractionInterview.month == month)))
    for product in sorted(set(gap_plan._products(db).values())):
        result["products"] += 1
        if product in have:
            result["existing"] += 1
            continue
        g = _topic(db, product, now)
        if g is None:
            result["no_topic"] += 1
            continue
        who = _interviewee(db, product, now)
        expert = _expert(db, who) if who else ""
        if not who or not expert:
            result["no_one"] += 1
            continue
        outline, by = _outline(db, product, g.gap_key, actor)
        db.add(ExtractionInterview(product=product[:16], month=month, gap_id=g.id, topic=g.gap_key[:200],
                                   interviewee=who, expert=expert, outline=outline, outline_by=by,
                                   scheduled_on=now.date() + timedelta(days=LEAD_DAYS), status="scheduled",
                                   created_at=now))
        db.flush()
        result["scheduled"] += 1
    db.commit()
    audit.record(db, actor=actor, action="b49.interview.plan", result="allowed", counts=result)
    return result


def _view(iv: ExtractionInterview, me: str) -> dict:
    role = "expert" if iv.expert == me else "interviewee"
    return {"id": iv.id, "product": iv.product, "topic": iv.topic, "status": iv.status, "role": role,
            "interviewee": iv.interviewee, "expert": iv.expert, "outline": iv.outline, "outline_by": iv.outline_by,
            "scheduled_on": iv.scheduled_on, "transcript": iv.transcript if iv.status == "transcribed" else "",
            "upload_id": iv.upload_id}


def mine(db: Session, user: User) -> list[dict]:
    """本人参与的未收尾访谈。专家在已上传转写稿后等受访人确认，不再出卡；受访人两个阶段都出卡。"""
    rows = db.scalars(select(ExtractionInterview).where(
        ExtractionInterview.status.in_(OPEN),
        (ExtractionInterview.interviewee == user.username) | (ExtractionInterview.expert == user.username))
        .order_by(ExtractionInterview.id))
    return [_view(iv, user.username) for iv in rows
            if not (iv.expert == user.username and iv.status == "transcribed")]


def _get(db: Session, user: User, iid: int) -> ExtractionInterview:
    iv = db.get(ExtractionInterview, iid)
    if iv is None or user.username not in (iv.interviewee, iv.expert):
        raise InterviewError(404, "访谈不存在")
    return iv


def get(db: Session, user: User, iid: int) -> dict:
    return {**_view(_get(db, user, iid), user.username), "contributed": contributed(db, user)}


def transcript(db: Session, user: User, iid: int, text: str) -> dict:
    """上传转写稿（专家或受访人）：过机密级检测后暂存，等受访人确认。"""
    iv = _get(db, user, iid)
    if iv.status != "scheduled":
        raise InterviewError(409, "这次访谈已上传过转写稿或已收尾")
    text = (text or "").strip()
    if not text:
        raise InterviewError(422, "转写稿不能为空")
    if len(text) > TRANSCRIPT_MAX:
        raise InterviewError(422, f"转写稿不超过 {TRANSCRIPT_MAX} 字")
    hit = guard.check(text)
    if hit.blocked:
        audit.record(db, actor=user.username, action="b49.interview.transcript", result="blocked", interview=iv.id,
                     categories=sorted({f.label for f in hit.findings}), length=len(text))
        raise InterviewError(422, hit.summary())
    iv.transcript, iv.status = text, "transcribed"
    db.commit()
    audit.record(db, actor=user.username, action="b49.interview.transcript", result="allowed", interview=iv.id,
                 length=len(text))
    return _view(iv, user.username)


def confirm(db: Session, user: User, iid: int) -> dict:
    """受访人确认转写稿：以 Markdown 投料，照常拆候选条目进审核。"""
    iv = _get(db, user, iid)
    if user.username != iv.interviewee:
        raise InterviewError(403, "只有受访人能确认转写稿")
    if iv.status != "transcribed":
        raise InterviewError(409, "还没有待确认的转写稿")
    md = (f"# 萃取访谈：{iv.topic}\n\n> 产品 {iv.product}；访谈提纲见下，正文为受访人确认后的转写稿。\n\n"
          f"## 提纲\n\n{iv.outline}\n\n## 转写稿\n\n{iv.transcript}\n")
    try:
        res = intake.submit(db, user, f"萃取访谈-{iv.product}-{iv.id}.md", md.encode("utf-8"), "text/markdown")
    except intake.IntakeError as e:
        raise InterviewError(e.status, str(e)) from e
    db.refresh(iv)
    n = len(iv.transcript)
    iv.status, iv.upload_id, iv.transcript, iv.closed_at = "confirmed", res.upload.id, "", utcnow()
    db.commit()
    audit.record(db, actor=user.username, action="b49.interview.confirm", result="allowed", interview=iv.id,
                 upload=res.upload.id, length=n)
    return {**_view(iv, user.username), "job_id": res.job_id}


def send_back(db: Session, user: User, iid: int) -> dict:
    """受访人不认转写稿：清空，回到已预约，等重新上传。"""
    iv = _get(db, user, iid)
    if user.username != iv.interviewee:
        raise InterviewError(403, "只有受访人能退回转写稿")
    if iv.status != "transcribed":
        raise InterviewError(409, "还没有待确认的转写稿")
    iv.transcript, iv.status = "", "scheduled"
    db.commit()
    audit.record(db, actor=user.username, action="b49.interview.return", result="allowed", interview=iv.id)
    return _view(iv, user.username)


def contributed(db: Session, user: User) -> dict:
    """贡献的条目数：确认过的访谈 + 作答过的萃取题（各投料一份）。"""
    iv = db.scalar(select(func.count()).select_from(ExtractionInterview).where(
        ExtractionInterview.interviewee == user.username, ExtractionInterview.status == "confirmed")) or 0
    qs = db.scalar(select(func.count()).select_from(ExtractionQuestion).where(
        ExtractionQuestion.assignee_id == user.id, ExtractionQuestion.status == "answered")) or 0
    return {"interviews": int(iv), "answers": int(qs), "items": int(iv) + int(qs)}


@jobs.handler(JOB_KIND)
def _job(payload: dict, ctx: jobs.JobContext | None) -> None:
    from ..core.db import SessionLocal

    with SessionLocal() as db:
        plan_month(db)
