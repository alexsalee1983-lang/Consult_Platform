"""四期 F4③：经验萃取触发引擎，四期开前 3 类信号，五期 C18 补齐其余 5 类（总体规划第三节 7、第八节）。

流程：信号 → 先查后问三道过滤 → 打分 → 每人每周 ≤ WEEKLY_CAP 题 → 超时与跳过收尾。只由事件触发，不按日历出题。

三类信号（全部按“主题”跨项目聚合，不存正文、不存项目代号）：
- knowledge_gap 知识不足卡：runs 发的“知识不足”卡（三期 A12），标题里列着缺的必需槽位，主题 = 槽位键。
- revision_cluster 改稿聚类：F4② 特征表 revision_features 的改稿特征（source=revision），按章节键聚合，
  计数按“删除 + 改写”算（专家改掉 Agent 写的），涉及项目数 ≥ MIN_PROJECTS 才成簇。
- review_waiver 评审驳回：特征表里项目经理驳回评审阻断问题的特征（source=review_waiver），按章节键聚合。
五期 C18 其余五类（同样按主题跨项目聚合，沿用三道过滤、打分、派题和跳过率）：
- quality_incident 质量事件：F3 台账 quality_incidents 按类别聚合（只计属于范围内项目的事件）。
- feedback_wrong 经验被标不对：顾问标“过时 / 不对”（A17 knowledge_feedback）的公司做法、黄金样例条目，主题 = 知识编号；
  公开知识的同类反馈已进缺口池（A17），这里不重复出题。
- practice_reject 候选被驳回：B17 确认队列驳回（kb_practice_decisions）按槽位聚合，涉及候选条目数 ≥ MIN_PROJECTS 才成簇；
  这一类在知识区，不涉项目，“项目数”一栏记条目数。
- card_override 确认卡不按推荐：静默记录（judgment_events，kind=card，选了但没按推荐）按卡片类别聚合，≥ MIN_PROJECTS 成簇；
  依赖 JUDGMENT_CAPTURE，开关关时自然无信号。
- survey_conflict 调研答案冲突：survey_answers.conflict 按题号聚合，≥ MIN_PROJECTS 成簇。
项目范围：开关 settings.f4_revision_mining 开（生产不开）、非严格保护、客户同意回流（与 F4② 一致）。

三道过滤（先查后问）：
1. known 知识库已有：主题对应槽位已有已发布的公司做法或黄金样例（与 B17 就绪度同一口径），记 filtered。
2. recent 近期问过：同信号同主题 RECENT_DAYS 天内已有问题（任何状态），不再落新行，只计数。
3. low 低置信：分数 < MIN_SCORE，记 filtered。
打分：score = 0.5 × min(1, 项目数 / 3) + 0.5 × min(1, 计数 / 5)，两位小数；同分按信号优先（知识不足 > 驳回 > 改稿）。

派题：分数从高到低，派给本周（周一起，UTC）已派题数最少、且 < WEEKLY_CAP 的在职知识专家；都满了留 pending 等下周。
已派题 ANSWER_DAYS 天未答 → skipped（timeout）；专家也可主动跳过（expert）。跳过率 = 跳过 /（已答 + 跳过）。
回答：经机密级检测后以 Markdown 投料（知识投料箱，不带来源项目），照常走解析、去标识、起草、
公司做法确认队列（B17）和专家拍板，不绕过任何一道；正文不落本表。审计只记编号、信号、计数、长度，不记正文。
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..core.permissions import KNOWLEDGE_EXPERT
from ..kb import intake
from ..models import (Confirmation, ExtractionQuestion, JudgmentEvent, KbItem, KbPracticeDecision, KbVersion,
                      KnowledgeFeedback, Project, QualityIncident, RevisionFeature, SurveyAnswer, User, UserRole)
from ..services import guard, jobs
from .revision_mining import enabled

SIGNALS = ("knowledge_gap", "revision_cluster", "review_waiver",
           "quality_incident", "feedback_wrong", "practice_reject", "card_override", "survey_conflict")
SIGNAL_NAMES = {"knowledge_gap": "知识不足", "revision_cluster": "改稿聚类", "review_waiver": "评审驳回",
                "quality_incident": "质量事件", "feedback_wrong": "经验被标不对", "practice_reject": "候选被驳回",
                "card_override": "确认卡不按推荐", "survey_conflict": "调研答案冲突"}
PRIORITY = {"knowledge_gap": 0, "review_waiver": 1, "revision_cluster": 2, "quality_incident": 3,
            "feedback_wrong": 4, "practice_reject": 5, "card_override": 6, "survey_conflict": 7}
CLUSTERED = ("revision_cluster", "practice_reject", "card_override", "survey_conflict")   # 涉及数 < MIN_PROJECTS 不成簇
WRONG_RATINGS = ("outdated", "wrong")
GAP_KIND = "知识不足"
GAP_MARK = "缺少必需知识："
READY_KINDS = ("practice", "golden")
MIN_PROJECTS = 2
MIN_SCORE = 0.4
RECENT_DAYS = 30
WEEKLY_CAP = 3
ANSWER_DAYS = 7
ANSWER_MAX = 8000
JOB_KIND = "f4.extraction_week"


class ExtractionError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status


@dataclass
class Signal:
    signal: str
    topic: str
    projects: int
    count: int

    @property
    def score(self) -> float:
        return round(0.5 * min(1.0, self.projects / 3) + 0.5 * min(1.0, self.count / 5), 2)


def _aware(dt: datetime) -> datetime:
    """SQLite 读回的时间不带时区（按 UTC 存），统一补成 UTC 再比较，免得随机器时区变。"""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _gap_slots(title: str) -> list[str]:
    if GAP_MARK not in title:
        return []
    return [s.strip()[:64] for s in title.split(GAP_MARK, 1)[1].split("、") if s.strip()]


def collect(db: Session) -> list[Signal]:
    """从八类来源聚合信号（只读）。开关关或生产环境返回空。"""
    if not enabled():
        return []
    ids = list(db.scalars(select(Project.id).where(Project.tier != "strict", Project.flowback_allowed.is_(True))))
    if not ids:
        return []
    acc: dict[tuple[str, str], tuple[set[int], int]] = defaultdict(lambda: (set(), 0))

    def add(signal: str, topic: str, pid: int, n: int) -> None:
        ps, c = acc[(signal, topic)]
        ps.add(pid)
        acc[(signal, topic)] = (ps, c + n)

    for pid, title in db.execute(select(Confirmation.project_id, Confirmation.title)
                                 .where(Confirmation.kind == GAP_KIND, Confirmation.project_id.in_(ids))):
        for slot in _gap_slots(title):
            add("knowledge_gap", slot, pid, 1)
    q = (select(RevisionFeature.source, RevisionFeature.section_key, RevisionFeature.project_id,
                func.sum(RevisionFeature.count))
         .where(RevisionFeature.project_id.in_(ids),
                ((RevisionFeature.source == "revision") & RevisionFeature.kind.in_(("delete", "rewrite")))
                | (RevisionFeature.source == "review_waiver"))
         .group_by(RevisionFeature.source, RevisionFeature.section_key, RevisionFeature.project_id))
    for source, key, pid, n in db.execute(q):
        add("revision_cluster" if source == "revision" else "review_waiver", key, pid, int(n or 0))
    _collect_c18(db, ids, add)
    out = []
    for (signal, topic), (ps, c) in sorted(acc.items()):
        if signal in CLUSTERED and len(ps) < MIN_PROJECTS:
            continue
        out.append(Signal(signal, topic, len(ps), c))
    return out


def _collect_c18(db: Session, ids: list[int], add) -> None:  # noqa: ANN001 - add 是 collect 里的闭包
    """五期 C18 其余五类。主库与知识区可能分库，跨库的不写联表，分两次查。"""
    codes = dict(db.execute(select(Project.code, Project.id).where(Project.id.in_(ids))).all())
    for code, cat in db.execute(select(QualityIncident.project_code, QualityIncident.category)
                                .where(QualityIncident.project_code.in_(list(codes)))):
        add("quality_incident", cat[:64], codes[code], 1)
    fb = list(db.execute(select(KnowledgeFeedback.project_id, KnowledgeFeedback.doc_id)
                         .where(KnowledgeFeedback.project_id.in_(ids), KnowledgeFeedback.rating.in_(WRONG_RATINGS))))
    if fb:
        exp = set(db.scalars(select(KbItem.doc_id).where(KbItem.doc_id.in_({d for _, d in fb}),
                                                         KbItem.knowledge_kind.in_(READY_KINDS))))
        for pid, doc in fb:
            if doc in exp:
                add("feedback_wrong", doc, pid, 1)
    for item_id, slot in db.execute(select(KbVersion.item_id, KbItem.slot).select_from(KbPracticeDecision)
                                    .join(KbVersion, KbVersion.id == KbPracticeDecision.version_id)
                                    .join(KbItem, KbItem.id == KbVersion.item_id)
                                    .where(KbPracticeDecision.decision == "reject", KbItem.slot != "")):
        add("practice_reject", slot, item_id, 1)
    for pid, cat, attrs in db.execute(select(JudgmentEvent.project_id, JudgmentEvent.category, JudgmentEvent.attrs)
                                      .where(JudgmentEvent.kind == "card", JudgmentEvent.project_id.in_(ids),
                                             JudgmentEvent.category != "")):
        if (attrs or {}).get("chose") and not (attrs or {}).get("followed"):
            add("card_override", cat, pid, 1)
    for pid, qid in db.execute(select(SurveyAnswer.project_id, SurveyAnswer.qid)
                               .where(SurveyAnswer.project_id.in_(ids), SurveyAnswer.conflict.is_(True))):
        add("survey_conflict", qid, pid, 1)


def _known(db: Session) -> set[str]:
    rows = db.scalars(select(KbItem.slot).join(KbVersion, KbVersion.id == KbItem.current_version_id)
                      .where(KbItem.knowledge_kind.in_(READY_KINDS), KbItem.slot != "",
                             KbVersion.status == "published"))
    return set(rows)


def _recent(db: Session, now: datetime) -> set[tuple[str, str]]:
    since = now - timedelta(days=RECENT_DAYS)
    rows = db.execute(select(ExtractionQuestion.signal, ExtractionQuestion.topic, ExtractionQuestion.created_at))
    return {(s, t) for s, t, at in rows if _aware(at) >= since}


def _experts(db: Session) -> list[int]:
    rows = db.scalars(select(UserRole.user_id).join(User, User.id == UserRole.user_id)
                      .where(UserRole.role_code == KNOWLEDGE_EXPERT, User.is_active.is_(True))
                      .order_by(UserRole.user_id))
    return list(dict.fromkeys(rows))


def _week_start(now: datetime) -> datetime:
    d = now.astimezone(timezone.utc).date() - timedelta(days=now.astimezone(timezone.utc).weekday())
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def expire(db: Session, now: datetime) -> int:
    """已派题过期未答 → skipped（timeout）。不提交。"""
    n = 0
    for q in db.scalars(select(ExtractionQuestion).where(ExtractionQuestion.status == "asked")):
        if q.due_at is not None and _aware(q.due_at) <= now:
            q.status, q.skip_reason, q.closed_at = "skipped", "timeout", now
            n += 1
    db.flush()
    return n


def assign(db: Session, now: datetime) -> int:
    """把 pending 题按分数派给本周未满的知识专家（每人每周 ≤ WEEKLY_CAP）。不提交。"""
    experts = _experts(db)
    if not experts:
        return 0
    start = _week_start(now)
    load = dict.fromkeys(experts, 0)
    for uid, at in db.execute(select(ExtractionQuestion.assignee_id, ExtractionQuestion.asked_at)
                              .where(ExtractionQuestion.assignee_id.in_(experts))):
        if at is not None and _aware(at) >= start:
            load[uid] += 1
    pending = sorted(db.scalars(select(ExtractionQuestion).where(ExtractionQuestion.status == "pending")),
                     key=lambda q: (-q.score, PRIORITY.get(q.signal, 9), q.id))
    n = 0
    for q in pending:
        uid = min(experts, key=lambda u: (load[u], u))
        if load[uid] >= WEEKLY_CAP:
            break
        q.status, q.assignee_id, q.asked_at, q.due_at = "asked", uid, now, now + timedelta(days=ANSWER_DAYS)
        load[uid] += 1
        n += 1
    db.flush()
    return n


def run_week(db: Session, now: datetime | None = None, *, actor: str = "platform") -> dict[str, int]:
    """一轮：收尾超时 → 收信号 → 三道过滤 → 落库 → 派题。提交并审计（只记计数）。"""
    now = now or utcnow()
    result = {"expired": expire(db, now), "signals": 0, "known": 0, "recent": 0, "low": 0, "new": 0, "assigned": 0}
    if enabled():
        known, recent = _known(db), _recent(db, now)
        for s in collect(db):
            result["signals"] += 1
            if (s.signal, s.topic) in recent:
                result["recent"] += 1
                continue
            reason = "known" if s.topic in known else ("low" if s.score < MIN_SCORE else "")
            db.add(ExtractionQuestion(signal=s.signal, topic=s.topic, projects=s.projects, count=s.count,
                                      score=s.score, status="filtered" if reason else "pending",
                                      filter_reason=reason, created_at=now))
            result[reason or "new"] += 1
            recent.add((s.signal, s.topic))
        db.flush()
        result["assigned"] = assign(db, now)
    db.commit()
    audit.record(db, actor=actor, action="f4.extraction.run", result="allowed", counts=result)
    return result


def question_text(q: ExtractionQuestion) -> str:
    if _has_candidate(q.signal):
        from . import silent_mining
        return silent_mining.question_text(q)
    if q.signal == "knowledge_gap":
        return (f"知识槽位“{q.topic}”在 {q.projects} 个项目里因缺少已发布的公司做法发了知识不足卡，"
                "请写出这一项的公司做法或经验。")
    if q.signal == "review_waiver":
        return (f"章节 {q.topic} 的评审阻断问题在 {q.projects} 个项目里被项目经理驳回 {q.count} 次，"
                "评审规则是否该改？请写出公司口径。")
    if q.signal == "revision_cluster":
        return (f"章节 {q.topic} 的 Agent 初稿在 {q.projects} 个项目里被专家删改 {q.count} 处，"
                "请写出这一章的常见坑或正确写法。")
    if q.signal == "quality_incident":
        return (f"质量事件“{q.topic}”在 {q.projects} 个项目里登记了 {q.count} 起，"
                "请写出公司防范这类问题的做法或检查要点。")
    if q.signal == "feedback_wrong":
        return (f"公司经验条目 {q.topic} 在 {q.projects} 个项目里被顾问标为过时或不对 {q.count} 次，"
                "请写出现行的公司做法，或说明该条目哪里要改。")
    if q.signal == "practice_reject":
        return (f"知识槽位“{q.topic}”的公司做法候选已有 {q.projects} 条被驳回（共 {q.count} 次），"
                "请直接写出这一项公认的公司做法。")
    if q.signal == "card_override":
        return (f"“{q.topic}”类确认卡在 {q.projects} 个项目里有 {q.count} 次没按 Agent 推荐选，"
                "请写出公司在这类选择上的判断口径。")
    return (f"调研题 {q.topic} 在 {q.projects} 个项目里出现 {q.count} 次答案不一致，"
            "请写出这道题的追问方式或判断口径。")


def _view(q: ExtractionQuestion) -> dict:
    return {"id": q.id, "signal": q.signal, "signal_name": _signal_name(q.signal), "topic": q.topic,
            "projects": q.projects, "count": q.count, "score": q.score, "status": q.status,
            "question": question_text(q), "asked_at": q.asked_at, "due_at": q.due_at,
            "candidate": _candidate(q)}


def _signal_name(signal: str) -> str:
    if _has_candidate(signal):                       # 五期 B46 静默萃取五类、六期 B49 当下一问（silent_mining）
        from . import silent_mining
        return silent_mining.name(signal)
    return SIGNAL_NAMES.get(signal, signal)


def _has_candidate(signal: str) -> bool:
    return signal.startswith("silent_") or signal == "ask_now"


def _candidate(q: ExtractionQuestion) -> str:
    """五期 B46：静默萃取题带候选做法（专家可一键认可），其他题为空。"""
    if not _has_candidate(q.signal):
        return ""
    from . import silent_mining
    return silent_mining.candidate(q)


def mine(db: Session, user: User) -> list[dict]:
    rows = db.scalars(select(ExtractionQuestion).where(ExtractionQuestion.assignee_id == user.id,
                                                       ExtractionQuestion.status == "asked")
                      .order_by(ExtractionQuestion.id))
    return [_view(q) for q in rows]


def _own(db: Session, user: User, qid: int) -> ExtractionQuestion:
    q = db.get(ExtractionQuestion, qid)
    if q is None or q.assignee_id != user.id:
        raise ExtractionError(404, "问题不存在")
    if q.status != "asked":
        raise ExtractionError(409, "这道题已收尾")
    return q


def skip(db: Session, user: User, qid: int) -> dict:
    q = _own(db, user, qid)
    q.status, q.skip_reason, q.closed_at = "skipped", "expert", utcnow()
    db.commit()
    audit.record(db, actor=user.username, action="f4.extraction.skip", result="allowed", question=q.id,
                 signal=q.signal)
    return _view(q)


def answer(db: Session, user: User, qid: int, body: str, *, label: str = "经验萃取") -> dict:
    """专家回答：过机密级检测后投料，进 B17 确认队列。命中机密级 422，正文不落本表。"""
    q = _own(db, user, qid)
    body = (body or "").strip()
    if not body:
        raise ExtractionError(422, "回答不能为空")
    if len(body) > ANSWER_MAX:
        raise ExtractionError(422, f"回答不超过 {ANSWER_MAX} 字")
    hit = guard.check(body)
    if hit.blocked:
        audit.record(db, actor=user.username, action="f4.extraction.answer", result="blocked", question=q.id,
                     categories=sorted({f.label for f in hit.findings}), length=len(body))
        raise ExtractionError(422, hit.summary())
    md = f"# {label}回答：{q.topic}\n\n> {question_text(q)}\n\n{body}\n"
    try:
        res = intake.submit(db, user, f"{label}-{q.signal}-{q.id}.md", md.encode("utf-8"), "text/markdown")
    except intake.IntakeError as e:
        raise ExtractionError(e.status, str(e)) from e
    db.refresh(q)
    q.status, q.closed_at, q.upload_id = "answered", utcnow(), res.upload.id
    db.commit()
    audit.record(db, actor=user.username, action="f4.extraction.answer", result="allowed", question=q.id,
                 signal=q.signal, upload=res.upload.id, length=len(body))
    return {**_view(q), "upload_id": res.upload.id, "job_id": res.job_id}


def stats(db: Session) -> dict:
    by = dict(db.execute(select(ExtractionQuestion.status, func.count()).group_by(ExtractionQuestion.status)).all())
    counts = {k: int(by.get(k, 0)) for k in ("filtered", "pending", "asked", "answered", "skipped")}
    done = counts["answered"] + counts["skipped"]
    return {**counts, "skip_rate": round(counts["skipped"] / done, 4) if done else 0.0}


@jobs.handler(JOB_KIND)
def _job(payload: dict, ctx: jobs.JobContext | None) -> None:
    from ..core.db import SessionLocal

    with SessionLocal() as db:
        run_week(db)
