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
六期 A244（总成 v3.5 5.14.1、附录 B #24）：取舍决策卡与选定联动，仍不建表、不迁移。
- 每个选项五项：做法（text）、成本量级、周期、风险、对路线图的影响；同业做法引知识中心实践层条目编号（peer，最多 3 个）。
- 建议项 + 理由（recommend）、“须客户高层定 / 顾问可定”（decider，只项目经理切换，存在卡的 subject）、
  选项五项行内改（edit_option，卡未表决才可改，选项 ver +1）。
- 选定：顾问可定的卡在方案材料内选定即联动；须客户高层定的卡只项目经理（方案会记录人）可记选定。
- 联动（link）：目标方案对应章（卡的 section_seq，没有则全部已写章）与路线图已写章标“需更新”，评审 PPT 随之需更新；
  后台任务由方案与制度设计 Agent 重写目标方案对应章，每章一张“取舍重写”卡给顾问确认（采用写成新版本 / 保留原文），
  不静默替换；路线图任务按选定项重排由排程程序做（A245，读 decided()）；未选项进目标方案附录留痕（appendix）。
只写差距分析、符合性初判、整改建议，不出具或暗示测评、认证结论。审计只记卡号、选项字母、计数和长度，不记原文。
"""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agents import call
from ..core import audit
from ..core.db import SessionLocal, aware, utcnow
from ..core.permissions import is_manager, membership
from ..models import Confirmation, Deliverable, DeliverableSection, Job, Meeting, MeetingItem, Project, User
from ..services import gateway, guard, jobs
from . import card_model, confirmations, customizations, findings, loops, meetings, structured
from ..core.errors import ServiceError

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
# ---- A244 ----
FIELDS = ("text", "cost", "period", "risk", "roadmap")   # 做法、成本量级、周期、风险、对路线图的影响
FIELD_NAMES = {"text": "做法", "cost": "成本量级", "period": "周期", "risk": "风险", "roadmap": "对路线图的影响"}
DECIDER_PREFIX = "decider:"
DECIDERS = {"exec": "须客户高层定", "consultant": "顾问可定"}
MAX_PEER = 3
PEER_RE = re.compile(r"^[A-Za-z]{1,6}-[0-9A-Za-z]{1,12}$")
EDIT_ACTION, RECOMMEND_ACTION, DECIDER_ACTION = "tradeoff.option_edit", "tradeoff.recommend", "tradeoff.decider"
LINK_ACTION, REWRITE_ACTION = "tradeoff.link", "tradeoff.rewrite"
REWRITE_KIND = "取舍重写"
REWRITE_JOB = "project.tradeoff_rewrite"
REWRITE_PREFIX = "rewrite:"
STALE_REASON = "取舍决策卡选定"
BADGES = ("目标方案", "整改建议路线图", "评审 PPT")
MAX_SECTION = 50


class TradeoffError(ServiceError):
    pass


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


def decider(c: Confirmation) -> str:
    v = (c.subject or "").removeprefix(DECIDER_PREFIX) if (c.subject or "").startswith(DECIDER_PREFIX) else ""
    return v if v in DECIDERS else ""


def question_out(c: Confirmation) -> dict:
    who = decider(c)
    return {"id": c.id, "title": c.title, "status": c.status, "recommendation": c.recommendation, "reason": c.reason,
            "choice": c.choice, "resolution": c.resolution, "decider": who, "decider_name": DECIDERS.get(who, ""),
            "section": c.section_seq,
            "options": [{"key": o.get("key"), "text": o.get("text"), "pros": o.get("pros", ""),
                         "cons": o.get("cons", ""), "impact": _impact(o),
                         **{f: str(o.get(f) or "") for f in FIELDS[1:]},
                         "peer": [str(x) for x in (o.get("peer") or [])], "ver": int(o.get("ver") or 1)}
                        for o in (c.options or [])]}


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

def directions(db: Session, project: Project) -> list[dict]:
    """每道取舍题一个关键方向：状态、所选、候选、需更新的计划件（改选晚于 D5 / D7 最近写入）。"""
    written = {d.code: aware(d.updated_at) for d in project.deliverables if d.code in PLAN_CODES}
    out = []
    for no, c in enumerate(_cards(db, project), 1):
        o = next((o for o in (c.options or []) if o.get("key") == c.choice), None)
        state = "pending" if c.status != "resolved" else "decided" if o is not None else "custom"
        at = aware(c.resolved_at)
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
            "summary": summary(dirs), "review_points": review_points(dirs),
            "badges": badges(db, project), "rewrites": rewrites(db, project), "appendix": appendix(db, project)}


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
    secs = _targets(project, c, written=False)
    return {"id": c.id, "choice": o["key"], "option": o.get("text", ""), "impact": imp,
            "lines": [f"{TARGET_NAMES[t]}：{imp[t]}" for t in TARGETS if imp[t]],
            "sections": [{"seq": s.seq, "title": s.title} for s in secs], "roadmap_tasks": roadmap_tasks(db, project, c),
            "roadmap": str(o.get("roadmap") or ""), "appendix": [x.get("key") for x in c.options if x is not o],
            "badges": list(BADGES), "decider": decider(c)}


def choose(db: Session, user: User, project: Project, cid: int, choice: str, reason: str = "",
           change: bool = False) -> Confirmation:
    """选定；choice 为空、reason 写方案即自定义（A129）；change=True 为已定方向改选。"""
    c = _card(db, project, cid)
    reason = (reason or "").strip()
    if len(reason) > MAX_REASON:
        raise TradeoffError(422, f"理由写一句，不超过 {MAX_REASON} 字")
    check_can_resolve(db, user, c)
    if change:
        c = _change(db, user, project, c, (choice or "").strip().upper(), reason)
    else:
        try:
            c = confirmations.resolve(db, user, c, choice, reason)
        except confirmations.ConfirmationError as e:
            raise TradeoffError(e.status, e.detail) from e
    link(db, user, project, c)
    return c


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
{"questions": [{"title": "一句话问题", "options": [{"text": "做法", "cost": "成本量级（高 / 中 / 低）",
  "period": "周期", "risk": "风险", "roadmap": "对路线图的影响", "peer": ["同业做法的知识条目编号"],
  "pros": "利", "cons": "弊",
  "impact": {"D5": "对 D5 测算的影响", "D6": "对 D6 制度清单的影响", "D7": "对 D7 项目包的影响"}}],
  "recommendation": "A", "reason": "建议理由（引用约束和发现编号）", "decider": "exec 或 consultant",
  "section": 目标方案对应章号}]}
每个选项按五项写：做法、成本量级、周期、风险、对路线图的影响；同业做法只引知识中心实践层条目编号，没有就留空。
decider：涉及组织、预算、全行推进方式的写 exec（须客户高层定），技术选型等顾问能定的写 consultant（顾问可定）。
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
            peer = [str(x).strip() for x in (o.get("peer") or []) if PEER_RE.match(str(x).strip())][:MAX_PEER] \
                if isinstance(o.get("peer"), list) else []
            opts.append({"key": "ABC"[len(opts)], "text": text, "pros": _clip(o.get("pros")),
                         "cons": _clip(o.get("cons")), "impact": {t: _clip(imp.get(t)) for t in TARGETS},
                         **{f: _clip(o.get(f)) for f in FIELDS[1:]}, "peer": peer})
    if not title or len(opts) < MIN_OPTIONS:
        return None
    rec = str(q.get("recommendation") or "").strip().upper()[:1]
    rec = rec if rec in {o["key"] for o in opts} else ""
    reason = " ".join(str(q.get("reason") or "").split())[:confirmations.MAX_TEXT]
    texts = [title, reason] + [v for o in opts for v in (o["text"], o["pros"], o["cons"], *o["impact"].values(),
                                                         *(o[f] for f in FIELDS[1:]))]
    if guard.check("\n".join(texts)).blocked:
        return None
    impact = "；".join(f"选 {o['key']}：" + "，".join(f"{TARGET_NAMES[t]} {o['impact'][t]}" for t in TARGETS
                                                     if o["impact"][t]) for o in opts)
    who = str(q.get("decider") or "").strip()
    sec = q.get("section")
    return {"title": title, "options": opts, "recommendation": rec, "reason": reason,
            "impact": impact[:confirmations.MAX_TEXT], "decider": who if who in DECIDERS else "",
            "section": sec if isinstance(sec, int) and not isinstance(sec, bool) and 1 <= sec <= MAX_SECTION else None}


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
                            impact=p["impact"], deliverable_code=DCODE, created_by=user.username,
                            subject=DECIDER_PREFIX + p["decider"] if p["decider"] else "", section_seq=p["section"]))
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



# ---- A244 决策卡编辑：五项行内改、建议项与理由、须谁定 ----

def _open_card(db: Session, project: Project, cid: int) -> Confirmation:
    c = _card(db, project, cid)
    if c.status != "open":
        raise TradeoffError(409, "这张决策卡已经表决，不能再改")
    return c


def _check(db: Session, user: User, project: Project, action: str, text: str, cid: int) -> None:
    try:
        confirmations._guard(db, user, project, action, text, confirmation_id=cid)
    except confirmations.ConfirmationError as e:
        db.commit()
        raise TradeoffError(e.status, e.detail) from e


def edit_option(db: Session, user: User, project: Project, cid: int, key: str, values: dict[str, str | None]) -> Confirmation:
    """选项五项行内改（卡未表决）；只改给了值的字段，做法不能为空；选项 ver +1，审计只记卡号、字段名、版本。"""
    c = _open_card(db, project, cid)
    key = (key or "").strip().upper()
    idx = next((i for i, o in enumerate(c.options or []) if o.get("key") == key), None)
    if idx is None:
        raise TradeoffError(422, "所选选项不在这张卡里")
    changed = {f: " ".join(str(v).split()) for f in FIELDS if (v := values.get(f)) is not None}
    if not changed:
        raise TradeoffError(422, "没有要改的内容")
    if "text" in changed and not changed["text"]:
        raise TradeoffError(422, "做法不能为空")
    if any(len(v) > MAX_FIELD for v in changed.values()):
        raise TradeoffError(422, f"每项不超过 {MAX_FIELD} 字")
    _check(db, user, project, EDIT_ACTION, "\n".join(changed.values()), c.id)
    opts = [dict(o) for o in c.options]
    ver = int(opts[idx].get("ver") or 1) + 1
    opts[idx].update(changed, ver=ver)
    c.options = opts
    audit.record(db, actor=user.username, action=EDIT_ACTION, result="allowed", project_code=project.code,
                 confirmation_id=c.id, option=key, fields=list(changed), version=ver)
    db.commit()
    db.refresh(c)
    return c


def recommend(db: Session, user: User, project: Project, cid: int, key: str, reason: str) -> Confirmation:
    """设为建议项并写理由（理由必填）。"""
    c = _open_card(db, project, cid)
    key, reason = (key or "").strip().upper(), " ".join((reason or "").split())
    if key not in {o.get("key") for o in (c.options or [])}:
        raise TradeoffError(422, "所选选项不在这张卡里")
    if not reason:
        raise TradeoffError(422, "请写下建议理由")
    if len(reason) > confirmations.MAX_TEXT:
        raise TradeoffError(422, f"理由不超过 {confirmations.MAX_TEXT} 字")
    _check(db, user, project, RECOMMEND_ACTION, reason, c.id)
    c.recommendation, c.reason = key, reason
    audit.record(db, actor=user.username, action=RECOMMEND_ACTION, result="allowed", project_code=project.code,
                 confirmation_id=c.id, option=key, length=len(reason))
    db.commit()
    db.refresh(c)
    return c


def set_decider(db: Session, user: User, project: Project, cid: int, who: str) -> Confirmation:
    """标“须客户高层定 / 顾问可定”：只项目经理。"""
    c = _card(db, project, cid)
    if not is_manager(db, project, user):
        raise TradeoffError(403, "只有项目经理能标这一项由谁定")
    if who not in DECIDERS:
        raise TradeoffError(422, "只能是“须客户高层定”或“顾问可定”")
    c.subject = DECIDER_PREFIX + who
    audit.record(db, actor=user.username, action=DECIDER_ACTION, result="allowed", project_code=project.code,
                 confirmation_id=c.id, decider=who)
    db.commit()
    db.refresh(c)
    return c


def check_can_resolve(db: Session, user: User, c: Confirmation) -> None:
    """须客户高层定的卡：方案会上表决后由项目经理（记录人）记选定，顾问不能在方案材料里直接选。"""
    if c.kind == KIND and decider(c) == "exec" and not is_manager(db, c.project, user):
        raise TradeoffError(403, "这一项须客户高层定：方案会上表决后由项目经理记录选定")


# ---- A244 选定联动 ----

def _d(project: Project, code: str) -> Deliverable | None:
    return next((d for d in project.deliverables if d.code == code), None)


def _targets(project: Project, c: Confirmation, written: bool = True) -> list[DeliverableSection]:
    """目标方案对应章：卡关联的章；没有关联则全部已写章。"""
    d = _d(project, "D5")
    if d is None:
        return []
    secs = [s for s in d.sections if not written or s.current_version > 0]
    if c.section_seq is not None:
        return [s for s in secs if s.seq == c.section_seq]
    return [s for s in secs if s.current_version > 0]


def roadmap_tasks(db: Session, project: Project, c: Confirmation) -> int:
    """受影响的路线图任务数：标了来源决策卡（tradeoff）的措施；都没标时按全部措施重排。"""
    ms = [m for m in ((structured.load(db, project.id, "D7") or {}).get("measures") or []) if isinstance(m, dict)]
    tagged = [m for m in ms if str(m.get("tradeoff") or "") == str(c.id)]   # A245：真源里存字符串
    return len(tagged) if tagged else len(ms)


def _stale(project: Project, code: str) -> bool:
    d = _d(project, code)
    return d is not None and any(s.stale_reason == STALE_REASON for s in d.sections)


def _rewrite_cards(db: Session, project: Project) -> list[Confirmation]:
    return list(db.scalars(select(Confirmation).where(Confirmation.project_id == project.id,
                                                      Confirmation.kind == REWRITE_KIND,
                                                      Confirmation.status == "open").order_by(Confirmation.id)))


def badges(db: Session, project: Project) -> dict[str, bool]:
    """“需更新”角标：目标方案、路线图按本原因标过的章；评审 PPT 从两者汇总，任一需更新或有待确认的重写稿即需更新。"""
    d5, d7 = _stale(project, "D5"), _stale(project, "D7")
    return {"D5": d5, "D7": d7, "review_ppt": d5 or d7 or bool(_rewrite_cards(db, project))}


def _body(s: DeliverableSection) -> str:
    v = next((v for v in s.versions if v.version == s.current_version), None)
    return v.body if v is not None else ""


def rewrites(db: Session, project: Project) -> list[dict]:
    """待顾问逐段确认的重写稿：原文与重写稿并列。"""
    d = _d(project, "D5")
    by_seq = {s.seq: s for s in (d.sections if d is not None else [])}
    out = []
    for c in _rewrite_cards(db, project):
        s = by_seq.get(c.section_seq or 0)
        out.append({"id": c.id, "card": _rewrite_ref(c)[0], "seq": c.section_seq, "title": s.title if s else "",
                    "body": c.impact, "original": _body(s) if s else "", "reason": c.reason})
    return out


def appendix(db: Session, project: Project) -> list[dict]:
    """未选项进目标方案附录留痕：每张已定卡的未选选项、选定项、选定日期、须谁定。"""
    out = []
    for c in _cards(db, project):
        if c.status != "resolved":
            continue
        at = aware(c.resolved_at)
        for o in c.options or []:
            if o.get("key") != c.choice:
                out.append({"id": c.id, "title": c.title, "key": o.get("key"), "text": o.get("text", ""),
                            "chosen": c.choice or CUSTOM, "date": at.date().isoformat() if at else "",
                            "decider": DECIDERS.get(decider(c), "")})
    return out


def appendix_line(x: dict) -> str:
    return f"{x['title']}：未选 {x['key']} {x['text']}（选定 {x['chosen']}，{x['date']}）"


def link(db: Session, user: User, project: Project, c: Confirmation) -> dict:
    """选定后联动：目标方案对应章、路线图已写章标“需更新”；有已写的目标方案章则排后台重写。"""
    if c.kind != KIND or c.status != "resolved":
        return {}
    secs = _targets(project, c)
    marked = loops.on_upstream_change(db, project, STALE_REASON,
                                      [("D5", s.seq) for s in secs] + [("D7", None)])
    job = 0
    if secs:
        job = jobs.enqueue(db, REWRITE_JOB, {"project": project.code, "user": user.username, "card": c.id},
                           created_by=user.username, project_code=project.code, max_attempts=2)
    audit.record(db, actor=user.username, action=LINK_ACTION, result="allowed", project_code=project.code,
                 confirmation_id=c.id, choice=c.choice or CUSTOM, sections=len(secs), marked=marked,
                 tasks=roadmap_tasks(db, project, c), job=job or None)
    db.commit()
    return {"sections": len(secs), "marked": marked, "job": job}


REWRITE_TASK = """

---

## 本次任务：取舍决策卡选定后重写目标方案对应章

客户（或顾问）已在取舍决策卡上选定了一个选项。按选定项重写下面列出的目标方案章节，未涉及取舍的内容保持原意。
只输出一个 JSON 对象：{"sections": [{"seq": 章号, "body": "重写后的本章正文"}]}
不写口令、密钥、IP、个人联系方式，人员只写岗位；只写差距分析、符合性初判、整改建议，不出具或暗示测评、认证结论。
"""


def _decision_text(c: Confirmation) -> str:
    o = next((o for o in (c.options or []) if o.get("key") == c.choice), None)
    if o is None:
        return f"自定义方案：{c.resolution}"
    return f"选定 {o['key']}：" + "；".join(f"{FIELD_NAMES[f]} {o.get(f) or '—'}" for f in FIELDS)


def run_rewrite(db: Session, user: User, project: Project, c: Confirmation) -> dict:
    secs = _targets(project, c)
    if not secs:
        return {"created": 0, "skipped": 0}
    msg = f"取舍决策卡：{c.title}\n{_decision_text(c)}\n\n" + "\n\n".join(
        f"第 {s.seq} 章 {s.title}：\n{_body(s)}" for s in secs)
    res = call.call(db, AGENT, msg, actor=user.username, extra=REWRITE_TASK, project=project, parse=call.json_object)
    data = res.data if isinstance(res.data, dict) else {}
    raw = data.get("sections") if isinstance(data.get("sections"), list) else []
    by_seq = {s.seq: s for s in secs}
    created = skipped = 0
    from .deliverables import MAX_BODY_CHARS
    for x in raw:
        seq = x.get("seq") if isinstance(x, dict) else None
        body = str(x.get("body") or "").strip() if isinstance(x, dict) else ""
        if seq not in by_seq or not body or len(body) > MAX_BODY_CHARS or guard.check(body).blocked:
            skipped += 1
            continue
        s = by_seq[seq]
        card, new = loops.platform_card(
            db, project, REWRITE_KIND, f"{REWRITE_PREFIX}{c.id}:{seq}", f"目标方案第 {seq} 章按取舍决策卡重写，请确认",
            ["采用重写稿（写成新版本）", "保留原文（我自己改）"], "",
            f"“{c.title}”选定 {c.choice or CUSTOM} 后，{AGENT_NAME}重写了第 {seq} 章“{s.title}”；"
            "采用后写成新版本，原版本可回看。", body, user.username, deliverable="D5", section=seq)
        if not new:
            card.impact = body
        created += 1
    return {"created": created, "skipped": skipped}


@jobs.handler(REWRITE_JOB, model=True)
def _rewrite_job(payload: dict, ctx: jobs.JobContext) -> None:
    with SessionLocal() as db:
        project = db.scalar(select(Project).where(Project.code == payload.get("project", "")))
        user = db.scalar(select(User).where(User.username == payload.get("user", "")))
        if project is None or user is None or not user.is_active or membership(db, project.id, user.id) is None:
            raise jobs.JobError("发起人已不是项目成员或项目不存在", retry=False)
        c = db.get(Confirmation, int(payload.get("card") or 0))
        if c is None or c.project_id != project.id or c.kind != KIND or c.status != "resolved":
            raise jobs.JobError("决策卡不存在或未选定", retry=False)
        try:
            out = run_rewrite(db, user, project, c)
        except (gateway.GatewayError, call.OutputInvalid, call.AgentUnavailable, call.QualificationBlocked) as e:
            db.rollback()
            if isinstance(e, gateway.ModelUnavailable) or (isinstance(e, gateway.GatewayError) and e.timeout):
                raise                                    # 总成附录 F.3：排队等模型恢复，不转失败
            audit.record(db, actor=user.username, action=REWRITE_ACTION, result="error", project_code=project.code,
                         confirmation_id=c.id, reason=type(e).__name__)
            db.commit()
            raise jobs.JobError(f"重写目标方案失败（{type(e).__name__}），章节仍标需更新，可手工改", retry=False) from e
        audit.record(db, actor=user.username, action=REWRITE_ACTION, result="allowed", project_code=project.code,
                     confirmation_id=c.id, **out)
        db.commit()


def _rewrite_ref(c: Confirmation) -> tuple[int, int]:
    card, _, seq = (c.subject or "").removeprefix(REWRITE_PREFIX).partition(":")
    return (int(card) if card.isdigit() else 0, int(seq) if seq.isdigit() else 0)


def on_card_resolved(db: Session, user: User, c: Confirmation) -> None:
    """通用确认卡入口处理后：方案取舍卡走联动；重写卡选 A 写成新版本，选 B 保留原文，本章都算复核过。"""
    if c.kind == KIND:
        link(db, user, c.project, c)
        return
    if c.kind != REWRITE_KIND or c.status != "resolved":
        return
    from . import deliverables as dsvc
    project, (_, seq) = c.project, _rewrite_ref(c)
    d = _d(project, "D5")
    s = next((s for s in (d.sections if d is not None else []) if s.seq == seq), None)
    if d is None or s is None:
        return
    if c.choice == "A":
        try:
            dsvc.write_section(db, user, project, d, seq, c.impact, note=f"按取舍决策卡重写（卡 {c.id}）",
                               agent_code=AGENT)
            return
        except dsvc.DeliverableError as e:
            db.rollback()
            audit.record(db, actor=user.username, action=REWRITE_ACTION, result="error", project_code=project.code,
                         confirmation_id=c.id, section=seq, reason=str(e.status))
            db.commit()
            return
    if s.stale_reason == STALE_REASON:
        s.stale_reason, s.stale_at = "", None
    audit.record(db, actor=user.username, action=REWRITE_ACTION, result="allowed", project_code=project.code,
                 confirmation_id=c.id, section=seq, kept=True)
    db.commit()


# ---- issue 1273（54-v4 MD.custom）：客户自定义方案 Agent 初评 ----
# 提交自定义方案前，方案与制度设计 Agent 对照合同范围基线（已核对的合同要点卡）与现状（本题候选、已知约束）评估
# 可行性、人日增减、工期影响、是否超出范围基线；超出的带“记为变更”预填。同步调用（单次短输出、不落库，同顾问对话），
# 不建表、不迁移；审计只记卡号、长度、可行性、人日与是否超范围，不记方案原文。

ASSESS_ACTION = "tradeoff.custom_assess"
FEASIBLE = {"yes": "可行", "conditional": "有条件可行", "no": "不可行"}
SCOPE_KEYS = (("scope", "范围"), ("exclusions", "不包含项"), ("deliverables", "交付件清单"), ("period", "周期"),
              ("consult_tier", "咨询档位"))
MAX_DAYS = 365

ASSESS_TASK = """

---

## 本次任务：客户自定义方案初评

顾问要把客户提出的自定义方案作为这道取舍题的新选项。请对照下面的合同范围基线（合同要点卡）和现状
（本题已有候选、已知约束），给出初评，只输出一个 JSON 对象：
{"feasible": "yes / conditional / no（可行 / 有条件可行 / 不可行）", "effort_days": 相对推荐候选的咨询人日增减（整数，可负）,
 "duration_days": 对合同工期的影响（天，整数，可负，无影响写 0）, "in_scope": 是否在合同范围基线内（true / false）,
 "reason": "一句理由（引用范围基线的哪一项），不超过 100 字"}
合同要点卡里没写明的，按不在范围内处理并在理由里说明。不写口令、密钥、IP、个人联系方式，人员只写岗位；
只写差距分析、符合性初判、整改建议，不出具或暗示测评、认证结论。
"""


def _scope_lines(db: Session, project: Project) -> str:
    from . import intake, requirements                # intake / requirements 依赖链长，延迟导入
    card = intake._checked(db, project)
    if card is None:
        return "（合同要点卡还没有核对，范围基线未定）"
    fields = card.fields or {}
    rows = [f"- {n}：{v}" for k, n in SCOPE_KEYS
            if (v := str((fields.get(k) or {}).get("value") or "").strip())]
    head = f"范围基线 v{requirements.baseline(db, project)}（合同要点卡第 {card.version} 版）"
    return head + "\n" + ("\n".join(rows) or "- （要点卡未写范围）")


def _assess_message(db: Session, project: Project, c: Confirmation, text: str) -> str:
    opts = "\n".join(f"- {o.get('key')}：{o.get('text', '')}（成本 {o.get('cost') or '未写'}，周期 {o.get('period') or '未写'}）"
                     + ("，推荐" if o.get("key") == c.recommendation else "") for o in (c.options or []))
    cons = "\n".join(f"- [{x['source']}] {x['label']}：{x['value'] or '待定'}" for x in constraints(db, project))
    return (f"合同范围基线：\n{_scope_lines(db, project)}\n\n取舍题：{c.title}\n已有候选：\n{opts or '（无）'}\n\n"
            f"已知约束：\n{cons or '（暂无）'}\n\n客户自定义方案：{text}")


def _days(v: Any) -> int | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return max(-MAX_DAYS, min(MAX_DAYS, int(v)))


def assess_line(feasible: str, effort: int, in_scope: bool) -> str:
    scope = "在合同范围内，不需变更单" if in_scope else "超出合同范围基线，需记为变更（变更单）"
    return f"{FEASIBLE[feasible]}；人日 {effort:+d}，{scope}。"


def assess_custom(db: Session, user: User, project: Project, cid: int, text: str) -> dict:
    c = _card(db, project, cid)
    text = " ".join((text or "").split())
    if not text:
        raise TradeoffError(422, "请先写下自定义方案")
    if len(text) > MAX_REASON:
        raise TradeoffError(422, f"自定义方案写一句，不超过 {MAX_REASON} 字")
    try:
        confirmations._guard(db, user, project, ASSESS_ACTION, text, confirmation_id=c.id)
    except confirmations.ConfirmationError as e:
        db.commit()
        raise TradeoffError(e.status, e.detail) from e
    unavailable = TradeoffError(503, "Agent 初评暂时不可用，请稍后再评")
    try:
        res = call.call(db, AGENT, _assess_message(db, project, c, text), actor=user.username, extra=ASSESS_TASK,
                        project=project, parse=call.json_object)
    except (gateway.GatewayError, gateway.BlockedError, call.OutputInvalid, call.AgentUnavailable) as e:
        audit.record(db, actor=user.username, action=ASSESS_ACTION, result="error", project_code=project.code,
                     confirmation_id=c.id, length=len(text), error=type(e).__name__)
        db.commit()
        raise unavailable from e
    data = res.data if isinstance(res.data, dict) else {}
    feasible = str(data.get("feasible") or "").strip().lower()
    effort, duration = _days(data.get("effort_days")) or 0, _days(data.get("duration_days")) or 0
    in_scope = data.get("in_scope")
    reason = " ".join(str(data.get("reason") or "").split())[:MAX_REASON]
    if feasible not in FEASIBLE or not isinstance(in_scope, bool) or guard.check(reason).blocked:
        audit.record(db, actor=user.username, action=ASSESS_ACTION, result="error", project_code=project.code,
                     confirmation_id=c.id, length=len(text), error="output")
        db.commit()
        raise unavailable
    no = next((i for i, x in enumerate(_cards(db, project), 1) if x.id == c.id), 0)
    change = None if in_scope else {"request": f"方向 {no} 自定义方案：{text}", "kind": "scope",
                                    "duration_days": duration, "commercial": True}
    audit.record(db, actor=user.username, action=ASSESS_ACTION, result="allowed", project_code=project.code,
                 confirmation_id=c.id, length=len(text), feasible=feasible, effort=effort, in_scope=in_scope)
    db.commit()
    return {"id": c.id, "feasible": feasible, "feasible_name": FEASIBLE[feasible], "effort_days": effort,
            "duration_days": duration, "in_scope": in_scope, "need_change": not in_scope, "reason": reason,
            "line": assess_line(feasible, effort, in_scope), "change": change, "demo": bool(res.completion.demo)}
