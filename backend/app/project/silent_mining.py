"""五期 B46：工作痕迹静默萃取（docs/交付链人机分工与页面.md 第九节 5；复用四期 F4③ 萃取问题表与派题）。

每月归纳五类工作痕迹（六期 B51 加母版推翻），跨项目成簇的生成带证据的候选做法，派给知识专家一键认可 / 改 / 不认，顾问不额外做事：
- silent_card    卡片选择：确认卡选了但没按 Agent 推荐（judgment_events kind=card），主题 = 卡片类别；
- silent_self    “我来定”理由：确认卡没选给出的选项、写了自己的意见，主题 = 卡片类别；
- silent_tradeoff 方案取舍：方案取舍卡上作出选择，主题 = 交付件代号；
- silent_edit    人工定稿改动：顾问中改、大改 Agent 稿（judgment_events kind=edit），主题 = 章节键；
- silent_comment 客户批注处理：客户批注的采纳 / 解释（revision_features source=comment），主题 = 章节键；
- silent_master  母版推翻（六期 B51）：同一项目同一交付件 ≥ MASTER_MIN_SECTIONS 章被大改，算推翻一次母版，主题 = 交付件代号，
  次数 = 被大改的章数。B51 月度汇总（app/kb/revision_monthly.py）复用本模块的收集与派题。
只用计数和类别，不读正文、选项文字和意见；问题表不存项目代号；证据只写项目数和次数（去标识）。
范围与 F4 一致：非严格保护、客户同意回流、近 MONTH_DAYS 天；涉及项目 < MIN_PROJECTS 不成簇；
同主题 30 天内问过（含 F4 同类信号 card_override、revision_cluster）不再出；低于 MIN_SCORE 记 filtered。
候选做法按模板生成（不调模型）；专家“一键认可”= 候选做法原样经知识投料箱进 B17 确认队列，照常去标识、起草、拍板。
开关 SILENT_MINING 默认关，须与 F4_REVISION_MINING 同开，生产一律不生效；运维命令 python -m app.cli silent-mining（每月一次）。
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.config import get_settings
from ..core.db import utcnow
from ..models import ExtractionQuestion, JudgmentEvent, Project, RevisionFeature, User
from ..services import jobs
from . import extraction_trigger as et
from . import revision_mining

SIGNALS = ("silent_card", "silent_self", "silent_tradeoff", "silent_edit", "silent_comment", "silent_master")
NAMES = {"silent_card": "卡片选择", "silent_self": "我来定理由", "silent_tradeoff": "方案取舍",
         "silent_edit": "定稿改动", "silent_comment": "客户批注处理", "silent_master": "母版推翻"}
ASK_NOW = "ask_now"                                    # 六期 B49 当下一问汇总的候选（app/project/ask_now.py）
SAME_AS = {"silent_card": "card_override", "silent_edit": "revision_cluster"}   # F4 已问过同主题的不再出
TRADEOFF = "方案取舍"
EDIT_BUCKETS = ("moderate", "heavy")
MASTER_MIN_SECTIONS = 2     # 六期 B51：同一交付件一个项目里至少几章被大改才算推翻母版
MONTH_DAYS = 31
JOB_KIND = "b46.silent_mining_month"
_TEXT = {
    "silent_card": "“{t}”类确认卡，顾问多次没按 Agent 推荐选。建议把顾问实际常选的口径写成这一类卡的公司判断口径，"
                   "Agent 推荐时先按这一口径给出选项。",
    "silent_self": "“{t}”类确认卡，顾问常不选给出的选项、改为“我来定”并写明理由，说明现有选项不够用。"
                   "建议为这一类卡补充顾问常用的处理方式作为选项，并写明各选项的适用条件。",
    "silent_tradeoff": "交付件 {t} 的方案取舍在多个项目里由顾问作出选择。建议把各项目的取舍依据归纳成公司方案取舍口径"
                       "（适用条件、优先顺序），供后续同类项目参考。",
    "silent_edit": "章节 {t} 的 Agent 初稿在定稿前常被顾问中改、大改。建议把这一章的正确写法和常见坑写成公司做法，"
                   "作为起草这一章的依据。",
    "silent_comment": "章节 {t} 常收到客户批注并据此处理。建议把客户常提的关注点和公司的处理口径写成公司做法，"
                      "起草这一章时提前覆盖。",
    "silent_master": "交付件 {t} 的 Agent 初稿在多个项目里多章被顾问大改，说明这份交付件的公司母版（章节结构与写法）"
                     "可能不合适。建议对照顾问定稿修订这份母版或模板，作为后续起草的依据。",
}


def enabled() -> bool:
    return bool(get_settings().silent_mining) and revision_mining.enabled()


def is_silent(q: ExtractionQuestion) -> bool:
    return is_candidate_signal(q.signal)


def is_candidate_signal(signal: str) -> bool:
    """带候选做法、可一键认可的题：B46 五类静默痕迹 + 六期 B49 当下一问汇总（app/project/ask_now.py）。"""
    return signal in SIGNALS or signal == ASK_NOW


def name(signal: str) -> str:
    return "顾问补经验" if signal == ASK_NOW else NAMES.get(signal, signal)


def candidate(q: ExtractionQuestion) -> str:
    """候选做法正文 + 证据（只有项目数和次数）。"""
    if q.signal == ASK_NOW:
        from . import ask_now
        return ask_now.candidate(q)
    body = _TEXT[q.signal].format(t=q.topic)
    return (f"候选做法：{body}\n\n证据（去标识）：{q.projects} 个项目、{q.count} 次；"
            "只统计计数和类别，不含项目代号、客户名称和原文。")


def question_text(q: ExtractionQuestion) -> str:
    if q.signal == ASK_NOW:
        from . import ask_now
        return ask_now.question_text(q)
    return (f"工作痕迹静默萃取（{NAMES[q.signal]}）归纳出一条候选做法：{_TEXT[q.signal].format(t=q.topic)}"
            f"（{q.projects} 个项目、{q.count} 次）。认可就一键提交；要改就写出修改后的做法；不认就跳过。")


def collect(db: Session, now: datetime) -> list[et.Signal]:
    """近一个月的五类痕迹，按主题跨项目聚合（只读）。"""
    ids = list(db.scalars(select(Project.id).where(Project.tier != "strict", Project.flowback_allowed.is_(True),
                                                    Project.deleted_at.is_(None))))
    if not ids:
        return []
    since = now - timedelta(days=MONTH_DAYS)
    acc: dict[tuple[str, str], tuple[set[int], int]] = defaultdict(lambda: (set(), 0))

    def add(signal: str, topic: str, pid: int, n: int = 1) -> None:
        ps, c = acc[(signal, topic[:64])]
        ps.add(pid)
        acc[(signal, topic[:64])] = (ps, c + n)

    heavy: dict[tuple[int, str], set[int]] = defaultdict(set)

    q = select(JudgmentEvent.project_id, JudgmentEvent.kind, JudgmentEvent.category, JudgmentEvent.deliverable_code,
               JudgmentEvent.section_seq, JudgmentEvent.attrs, JudgmentEvent.created_at).where(
        JudgmentEvent.project_id.in_(ids), JudgmentEvent.kind.in_(("card", "edit")))
    for pid, kind, cat, dcode, seq, attrs, at in db.execute(q):
        if et._aware(at) < since:
            continue
        a = attrs or {}
        if kind == "edit":
            if cat in EDIT_BUCKETS and dcode and seq is not None:
                add("silent_edit", f"{dcode}.{seq}", pid)
                if cat == "heavy":
                    heavy[(pid, dcode)].add(seq)
        elif cat == TRADEOFF:
            if a.get("chose"):
                add("silent_tradeoff", dcode or TRADEOFF, pid)
        elif cat and a.get("chose") and not a.get("followed"):
            add("silent_card", cat, pid)
        elif cat and not a.get("chose") and a.get("commented"):
            add("silent_self", cat, pid)
    for (pid, dcode), seqs in heavy.items():
        if len(seqs) >= MASTER_MIN_SECTIONS:
            add("silent_master", dcode, pid, len(seqs))
    for pid, key, at in db.execute(select(RevisionFeature.project_id, RevisionFeature.section_key,
                                          RevisionFeature.created_at)
                                   .where(RevisionFeature.project_id.in_(ids), RevisionFeature.source == "comment")):
        if key and et._aware(at) >= since:
            add("silent_comment", key, pid)
    return [et.Signal(s, t, len(ps), c) for (s, t), (ps, c) in sorted(acc.items()) if len(ps) >= et.MIN_PROJECTS]


def run_month(db: Session, now: datetime | None = None, *, actor: str = "platform") -> dict[str, int]:
    """一轮：收痕迹 → 近期问过 / 低置信过滤 → 落库 → 与 F4 共用派题（每人每周 ≤ 3 题）。提交并审计（只记计数）。"""
    now = now or utcnow()
    result = dict.fromkeys(("signals", "recent", "low", "new", "assigned"), 0)
    if not enabled():
        return result
    recent = et._recent(db, now)
    for s in collect(db, now):
        result["signals"] += 1
        if (s.signal, s.topic) in recent or (SAME_AS.get(s.signal, ""), s.topic) in recent:
            result["recent"] += 1
            continue
        low = s.score < et.MIN_SCORE
        db.add(ExtractionQuestion(signal=s.signal, topic=s.topic, projects=s.projects, count=s.count, score=s.score,
                                  status="filtered" if low else "pending", filter_reason="low" if low else "",
                                  created_at=now))
        result["low" if low else "new"] += 1
        recent.add((s.signal, s.topic))
    db.flush()
    result["assigned"] = et.assign(db, now)
    db.commit()
    audit.record(db, actor=actor, action="b46.silent_mining.run", result="allowed", counts=result)
    return result


def endorse(db: Session, user: User, qid: int) -> dict:
    """专家一键认可：候选做法原样投料进 B17。不是静默萃取的题 409（请直接回答）。"""
    q = et._own(db, user, qid)
    if not is_silent(q):
        raise et.ExtractionError(409, "这道题没有候选做法，请直接回答")
    text = candidate(q)
    return {**et.answer(db, user, qid, text, label="静默萃取"), "candidate": text}


@jobs.handler(JOB_KIND)
def _job(payload: dict, ctx: jobs.JobContext | None) -> None:
    from ..core.db import SessionLocal

    with SessionLocal() as db:
        run_month(db)
