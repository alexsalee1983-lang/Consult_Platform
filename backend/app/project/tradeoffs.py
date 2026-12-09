"""⑭ 方案取舍（六期 A114，`docs/项目交付整体框架.md` v0.3 ⑭、联动第 22 行）：问答型，利旧 A74 判断台的确认卡。

无新表、不迁移：
- 已知约束（现算）：已确认的客户会议回流（A103，④ 启动会 / ⑬ 中期汇报）里周期与“期望与约束”两类的最终值，待定项照列
  并标待定；已生效的项目定制项（A30）；已处理的非取舍类确认卡（决定记录，含访谈后补充 A110 定下的事）。
- 逐题选项（后台任务）：方案与制度设计 Agent 经 agents/call.py 读约束和 D4 不符合 / 部分符合发现，每题给 2～3 个选项，
  每个选项写利、弊和对 D5 测算、D6 制度清单、D7 项目包的影响，标推荐；平台过机密级检测后发成“方案取舍”确认卡
  （关联 D5），选项的利弊与影响存在卡的 options 里。同题未处理时不重复发。不足 2 个选项或命中检测的整题丢弃。
- 影响预览（preview）：按所选选项列出 D5 / D6 / D7 的影响，不落库。
- 人选（choose）：选一个选项并可写一句理由（不选推荐须写理由，规则同确认卡），经 confirmations.resolve 处理。
- 消费方 A115、A116 读 decided()：每题选了什么、理由、对 D5 / D6 / D7 的影响。
六期 A129（示意 47 / 54-v4 n4-plan 目标方案页签）：关键方向条与抽屉，仍不建表、不迁移。
- 每道取舍题即一个关键方向（directions，按卡号编号 1、2、3…）：已定 / 自定义 / 待定；待定的自动列入方案评审
  “待您决定的取舍点”（review_points，评审 PPT 读）。
- 自定义：都不合适时不选选项、写一句自定义方案（choice 为空、resolution 即方案，过机密级检测），decided() 里记为“自”。
- 改选（change）：已定方向可改选或改成自定义，规则同首次选定（推翻推荐须写理由）；改选时间晚于 D5 / D7 最近一次写入的，
  该方向标目标方案 / 路线图“需更新”（stale），A115 工作页列为待处理，合成 Word 带“关键方向取舍”一节。
只写差距分析、符合性初判、整改建议，不出具或暗示测评、认证结论。审计只记卡号、选项字母、计数和长度，不记原文。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agents import call
from ..core import audit
from ..core.db import SessionLocal, utcnow
from ..core.permissions import membership
from ..models import Confirmation, Job, Meeting, MeetingItem, Project, User
from ..services import gateway, guard, jobs
from . import card_model, confirmations, customizations, findings, meetings

KIND = "方案取舍"
AGENT = "solution-policy-designer"
AGENT_NAME = "方案与制度设计 Agent"
DCODE = "D5"
TARGETS = ("D5", "D6", "D7")
TARGET_NAMES = {"D5": "D5 测算", "D6": "D6 制度清单", "D7": "D7 项目包"}
CONSTRAINT_CATEGORIES = ("B", "F")          # 周期、期望与约束
MEETING_SOURCES = {"kickoff": "启动会回流", "midterm": "中期汇报回流", "review": "方案评审回流"}
MIN_OPTIONS, MAX_OPTIONS, MAX_QUESTIONS = 2, 3, 8
MAX_FIELD, MAX_REASON, MAX_DECISIONS = 300, 200, 30
JOB_KIND = "project.tradeoffs"
ACTION = "tradeoff.generate"
CHANGE_ACTION = "tradeoff.change"
CUSTOM = "自"                                # decided() 里自定义方案的选项记号
PLAN_CODES = ("D5", "D7")                   # 方向改选后可能需更新的：目标方案、实施路线图


class TradeoffError(Exception):
    def __init__(self, status: int, detail: object) -> None:
        super().__init__(str(detail))
        self.status, self.detail = status, detail


# ---- 已知约束 ----

def constraints(db: Session, project: Project) -> list[dict]:
    out: list[dict] = []
    q = (select(MeetingItem, Meeting).join(Meeting, Meeting.id == MeetingItem.meeting_id)
         .where(Meeting.project_id == project.id, Meeting.status == "confirmed",
                MeetingItem.category.in_(CONSTRAINT_CATEGORIES)).order_by(Meeting.id, MeetingItem.id))
    for i, m in db.execute(q):
        pending = i.result == "pending"
        value = "待定" if pending else meetings._final(i).strip()
        if value:
            out.append({"source": MEETING_SOURCES.get(m.kind, "会议回流"), "label": i.label, "value": value,
                        "pending": pending})
    for c in customizations.list_items(db, project):
        if c.status in customizations.EFFECTIVE:
            out.append({"source": "定制项", "label": customizations.KIND_NAMES.get(c.kind, c.kind), "value": c.text,
                        "pending": False})
    cards = db.scalars(select(Confirmation).where(Confirmation.project_id == project.id,
                                                  Confirmation.status == "resolved", Confirmation.kind != KIND)
                       .order_by(Confirmation.id.desc()).limit(MAX_DECISIONS))
    for c in cards:
        out.append({"source": "决定记录", "label": c.title, "value": c.resolution, "pending": False})
    return out


# ---- 题目（方案取舍卡） ----

def _cards(db: Session, project: Project) -> list[Confirmation]:
    return list(db.scalars(select(Confirmation).where(Confirmation.project_id == project.id,
                                                      Confirmation.kind == KIND).order_by(Confirmation.id)))


def _impact(o: dict) -> dict[str, str]:
    imp = o.get("impact") if isinstance(o.get("impact"), dict) else {}
    return {t: str(imp.get(t) or "") for t in TARGETS}


def question_out(c: Confirmation) -> dict:
    return {"id": c.id, "title": c.title, "status": c.status, "recommendation": c.recommendation, "reason": c.reason,
            "choice": c.choice, "resolution": c.resolution,
            "options": [{"key": o.get("key"), "text": o.get("text"), "pros": o.get("pros", ""),
                         "cons": o.get("cons", ""), "impact": _impact(o)} for o in (c.options or [])]}


def decided(db: Session, project: Project) -> list[dict]:
    """已定的取舍（A115 D5 / D7、A116 D6 消费）；A129 自定义方案记为“自”，影响为空。"""
    out = []
    for c in _cards(db, project):
        if c.status != "resolved":
            continue
        o = next((o for o in (c.options or []) if o.get("key") == c.choice), None)
        if o is not None:
            reason = "" if c.resolution.startswith(f"选 {c.choice}：") else c.resolution
            out.append({"id": c.id, "title": c.title, "choice": c.choice, "option": o.get("text", ""),
                        "reason": reason, "impact": _impact(o)})
        elif not c.choice and c.resolution:
            out.append({"id": c.id, "title": c.title, "choice": CUSTOM, "option": c.resolution, "reason": "",
                        "impact": {t: "" for t in TARGETS}})
    return out


# ---- A129 关键方向条 ----

def _utc(t: datetime | None) -> datetime | None:
    return t.replace(tzinfo=timezone.utc) if t is not None and t.tzinfo is None else t


def directions(db: Session, project: Project) -> list[dict]:
    """每道取舍题一个关键方向：状态、所选、候选、需更新的计划件（改选晚于 D5 / D7 最近写入）。"""
    written = {d.code: _utc(d.updated_at) for d in project.deliverables if d.code in PLAN_CODES}
    out = []
    for no, c in enumerate(_cards(db, project), 1):
        o = next((o for o in (c.options or []) if o.get("key") == c.choice), None)
        state = "pending" if c.status != "resolved" else "decided" if o is not None else "custom"
        at = _utc(c.resolved_at)
        stale = [k for k in PLAN_CODES if state != "pending" and at is not None and (w := written.get(k)) is not None
                 and at > w]
        out.append({"no": no, "id": c.id, "title": c.title, "state": state, "choice": c.choice if o else "",
                    "option": o.get("text", "") if o else "", "custom": c.resolution if state == "custom" else "",
                    "candidates": [x.get("text", "") for x in (c.options or [])], "recommendation": c.recommendation,
                    "stale": stale})
    return out


def summary(dirs: list[dict]) -> dict:
    return {"total": len(dirs), "decided": sum(d["state"] != "pending" for d in dirs),
            "pending": sum(d["state"] == "pending" for d in dirs), "stale": sum(bool(d["stale"]) for d in dirs)}


def review_points(dirs: list[dict]) -> list[dict]:
    """未定方向自动列入方案评审材料“待您决定的取舍点”。"""
    return [{"no": d["no"], "id": d["id"], "title": d["title"], "candidates": d["candidates"]}
            for d in dirs if d["state"] == "pending"]


def direction_line(d: dict) -> str:
    """合成 Word“关键方向取舍”一行。"""
    if d["state"] == "decided":
        return f"{d['title']}：{d['option']}"
    if d["state"] == "custom":
        return f"{d['title']}：自定义——{d['custom']}"
    return f"{d['title']}：待客户决定（候选：{' / '.join(d['candidates'])}）"


def job_state(db: Session, project: Project) -> dict:
    job = db.scalars(select(Job).where(Job.kind == JOB_KIND, Job.project_code == project.code)
                     .order_by(Job.id.desc())).first()
    return {"status": job.status, "error": job.last_error} if job else {"status": "", "error": ""}


def view(db: Session, project: Project) -> dict:
    dirs = directions(db, project)
    return {"constraints": constraints(db, project), "questions": [question_out(c) for c in _cards(db, project)],
            "decided": decided(db, project), "job": job_state(db, project), "directions": dirs,
            "summary": summary(dirs), "review_points": review_points(dirs)}


def _card(db: Session, project: Project, cid: int) -> Confirmation:
    c = db.get(Confirmation, cid)
    if c is None or c.project_id != project.id or c.kind != KIND:
        raise TradeoffError(404, "没有这道取舍题")
    return c


def preview(db: Session, project: Project, cid: int, choice: str) -> dict:
    c = _card(db, project, cid)
    o = next((o for o in (c.options or []) if o.get("key") == (choice or "").strip().upper()), None)
    if o is None:
        raise TradeoffError(422, "所选选项不在这道题里")
    imp = _impact(o)
    return {"id": c.id, "choice": o["key"], "option": o.get("text", ""), "impact": imp,
            "lines": [f"{TARGET_NAMES[t]}：{imp[t]}" for t in TARGETS if imp[t]]}


def choose(db: Session, user: User, project: Project, cid: int, choice: str, reason: str = "",
           change: bool = False) -> Confirmation:
    """选定；choice 为空、reason 写方案即自定义（A129）；change=True 为已定方向改选。"""
    c = _card(db, project, cid)
    reason = (reason or "").strip()
    if len(reason) > MAX_REASON:
        raise TradeoffError(422, f"理由写一句，不超过 {MAX_REASON} 字")
    if change:
        return _change(db, user, project, c, (choice or "").strip().upper(), reason)
    try:
        return confirmations.resolve(db, user, c, choice, reason)
    except confirmations.ConfirmationError as e:
        raise TradeoffError(e.status, e.detail) from e


def _change(db: Session, user: User, project: Project, c: Confirmation, choice: str, reason: str) -> Confirmation:
    """改选已定方向：校验同首次选定，记改选时间（用于目标方案 / 路线图“需更新”），审计只记字母与长度。"""
    if c.status != "resolved":
        raise TradeoffError(409, "这个方向还没定，直接选定即可")
    if choice and choice not in {o.get("key") for o in (c.options or [])}:
        raise TradeoffError(422, "所选选项不在这道题里")
    if not choice and not reason:
        raise TradeoffError(422, "请选一个候选，或写下自定义方案")
    if card_model.needs_reason(c, choice) and not reason:
        raise TradeoffError(422, f"没有选推荐的 {c.recommendation}，请写下理由")
    if reason:
        try:
            confirmations._guard(db, user, project, CHANGE_ACTION, reason, confirmation_id=c.id)
        except confirmations.ConfirmationError as e:
            db.commit()
            raise TradeoffError(e.status, e.detail) from e
    before = c.choice or CUSTOM
    c.choice = choice
    c.resolution = reason or next(f"选 {o['key']}：{o['text']}" for o in c.options if o.get("key") == choice)
    c.resolved_by, c.resolved_at = user.username, utcnow()
    audit.record(db, actor=user.username, action=CHANGE_ACTION, result="allowed", project_code=project.code,
                 confirmation_id=c.id, before=before, after=choice or CUSTOM, length=len(reason))
    db.commit()
    db.refresh(c)
    return c


# ---- Agent 逐题给选项（后台任务） ----

TASK = """

---

## 本次任务：方案取舍题（问答型）

下面给你本项目的已知约束（客户会议回流、定制项、决定记录）和差距分析里不符合 / 部分符合的发现。
找出设计目标方案前必须由顾问拍板的取舍点（最多 8 题），每题给 2～3 个选项：
{"questions": [{"title": "一句话问题", "options": [{"text": "选项", "pros": "利", "cons": "弊",
  "impact": {"D5": "对 D5 测算的影响", "D6": "对 D6 制度清单的影响", "D7": "对 D7 项目包的影响"}}],
  "recommendation": "A", "reason": "推荐理由（引用约束和发现编号）"}]}
选项按顺序记为 A、B、C。只输出一个 JSON 对象；不写口令、密钥、IP、个人联系方式，人员只写岗位；
只写差距分析、符合性初判、整改建议，不出具或暗示测评、认证结论。
"""


def _message(db: Session, project: Project) -> str:
    cons = "\n".join(f"- [{x['source']}] {x['label']}：{x['value']}" for x in constraints(db, project)) or "（暂无）"
    gaps = "\n".join(f"- {f.fid} {f.control_code} {f.item}（{_label(f)}，优先级 {f.priority or '未定'}）"
                     for f in findings.list_for_project(db, project) if f.conclusion in ("unmet", "partial"))
    return f"已知约束：\n{cons}\n\n差距分析发现：\n{gaps or '（暂无）'}"


def _label(f: Any) -> str:
    return {"unmet": "不符合", "partial": "部分符合"}.get(f.conclusion, str(f.conclusion))


def _clip(v: Any) -> str:
    return " ".join(str(v or "").split())[:MAX_FIELD]


def _parse_question(q: Any) -> dict | None:
    if not isinstance(q, dict):
        return None
    title = _clip(q.get("title"))[:confirmations.MAX_TITLE]
    opts = []
    for o in [o for o in (q.get("options") or []) if isinstance(o, dict)][:MAX_OPTIONS]:
        text = _clip(o.get("text"))
        if text:
            imp = o.get("impact") if isinstance(o.get("impact"), dict) else {}
            opts.append({"key": "ABC"[len(opts)], "text": text, "pros": _clip(o.get("pros")),
                         "cons": _clip(o.get("cons")), "impact": {t: _clip(imp.get(t)) for t in TARGETS}})
    if not title or len(opts) < MIN_OPTIONS:
        return None
    rec = str(q.get("recommendation") or "").strip().upper()[:1]
    rec = rec if rec in {o["key"] for o in opts} else ""
    reason = " ".join(str(q.get("reason") or "").split())[:confirmations.MAX_TEXT]
    texts = [title, reason] + [v for o in opts for v in (o["text"], o["pros"], o["cons"], *o["impact"].values())]
    if guard.check("\n".join(texts)).blocked:
        return None
    impact = "；".join(f"选 {o['key']}：" + "，".join(f"{TARGET_NAMES[t]} {o['impact'][t]}" for t in TARGETS
                                                     if o["impact"][t]) for o in opts)
    return {"title": title, "options": opts, "recommendation": rec, "reason": reason,
            "impact": impact[:confirmations.MAX_TEXT]}


def start(db: Session, user: User, project: Project) -> int:
    job_id = jobs.enqueue(db, JOB_KIND, {"project": project.code, "user": user.username}, created_by=user.username,
                          project_code=project.code, max_attempts=2)
    audit.record(db, actor=user.username, action=ACTION, result="queued", project_code=project.code, job=job_id)
    db.commit()
    return job_id


def run(db: Session, user: User, project: Project) -> dict:
    res = call.call(db, AGENT, _message(db, project), actor=user.username, extra=TASK, project=project,
                    parse=call.json_object)
    data = res.data if isinstance(res.data, dict) else {}
    raw = data.get("questions") if isinstance(data.get("questions"), list) else []
    created = skipped = 0
    for q in raw[:MAX_QUESTIONS]:
        p = _parse_question(q)
        if p is None:
            skipped += 1
            continue
        dup = db.scalar(select(Confirmation.id).where(Confirmation.project_id == project.id, Confirmation.kind == KIND,
                                                      Confirmation.status == "open", Confirmation.title == p["title"]))
        if dup is not None:
            skipped += 1
            continue
        db.add(Confirmation(project_id=project.id, kind=KIND, title=p["title"], agent=AGENT_NAME, agent_code=AGENT,
                            options=p["options"], recommendation=p["recommendation"], reason=p["reason"],
                            impact=p["impact"], deliverable_code=DCODE, created_by=user.username))
        created += 1
    return {"created": created, "skipped": skipped + max(0, len(raw) - MAX_QUESTIONS),
            "demo": bool(res.completion.demo)}


@jobs.handler(JOB_KIND)
def _job(payload: dict, ctx: jobs.JobContext) -> None:
    with SessionLocal() as db:
        project = db.scalar(select(Project).where(Project.code == payload.get("project", "")))
        user = db.scalar(select(User).where(User.username == payload.get("user", "")))
        if project is None or user is None or not user.is_active or membership(db, project.id, user.id) is None:
            raise jobs.JobError("发起人已不是项目成员或项目不存在", retry=False)
        try:
            out = run(db, user, project)
        except (gateway.GatewayError, call.OutputInvalid, call.AgentUnavailable, call.QualificationBlocked) as e:
            db.rollback()
            audit.record(db, actor=user.username, action=ACTION, result="error", project_code=project.code,
                         reason=type(e).__name__)
            db.commit()
            raise jobs.JobError(f"生成取舍题失败（{type(e).__name__}），可重新生成", retry=False) from e
        audit.record(db, actor=user.username, action=ACTION, result="allowed", project_code=project.code, **out)
        db.commit()

