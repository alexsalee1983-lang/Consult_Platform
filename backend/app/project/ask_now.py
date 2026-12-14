"""六期 B49②：当下一问（docs/交付链人机分工与页面.md 第九节 6 ②；萃取四档第二档）。

顾问在三个时刻落一道一句话问题（2～4 个模板选项，末项“跳过”），作为“补经验”任务卡进本人“我的任务”（≤ 15 分钟，
负责人 12-08 定：不在签署 / 结项后弹窗），不阻塞原操作：
- sign      签署交付件后；
- closeout  结项复盘提交后；
- override / self / tradeoff  处理确认卡时选了与 Agent 推荐不同的项、“我来定”（不选选项写意见）、方案取舍卡作出选择。
题面和选项全是模板，主题只是卡片类别、交付件名称或产品（不显示交付件编号），不含客户名、项目代号和原文；只给选项、不收自由文字。
答案按“触发 + 主题”汇进萃取问题（signal=ask_now，复用 F4 派题与 B46 一键认可），证据只写项目数、产品、章节，
由知识专家一键认可 / 改 / 不认。
封顶：每人每周（周一起，UTC）最多 settings.ask_now_weekly_cap 题（规则配置，默认 3），同一人同触发同主题
RECENT_DAYS 天内不重问；严格保护、未同意回流的项目不问。开关跟 B46 静默萃取（SILENT_MINING），生产一律不生效。
审计只记编号、触发、选项序号，不记原文。
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from ..core import audit
from ..core.config import get_settings
from ..core.db import utcnow
from ..models import AskNowQuestion, Confirmation, Deliverable, ExtractionQuestion, Project, ProjectConfig, User
from ..products.config import DEFAULT_PRODUCT
from . import extraction_trigger as et
from . import silent_mining

SIGNAL = "ask_now"
NAME = "补经验"
SKIP = "跳过"
TRADEOFF = "方案取舍"
RECENT_DAYS = 30
DUE_DAYS = 7                     # 任务卡截止：落题后 7 天，过了 RECENT_DAYS 不再列
TRIGGER_NAMES = {"sign": "签署", "closeout": "结项", "override": "没按推荐选", "self": "我来定", "tradeoff": "方案取舍"}
_TEMPLATES: dict[str, tuple[str, tuple[str, ...]]] = {
    "override": ("“{t}”类确认卡你没按 Agent 推荐选，主要原因是？",
                 ("客户实际情况与推荐前提不符", "公司惯例做法不同", "推荐依据过时或不准确")),
    "self": ("“{t}”类确认卡给出的选项你都没选，主要原因是？",
             ("给出的选项不全", "要结合客户现场情况再定", "选项表述不清楚")),
    "tradeoff": ("交付件 {t} 的方案取舍，你这次的主要依据是？",
                 ("客户预算与工期", "合规要求优先", "客户现有架构与运维能力")),
    "sign": ("签署 {t} 前，你手工补改最多的是哪一类？",
             ("建议与措辞", "依据条款引用", "客户现状描述")),
    "closeout": ("这个 {t} 项目回头看，最该提前准备的是？",
                 ("调研问卷与资料清单", "差距分析口径", "整改建议模板")),
}
_PRACTICE = {
    "override": "“{t}”类确认卡，顾问不按 Agent 推荐时的主要考虑",
    "self": "“{t}”类确认卡，给出的选项不够用时顾问的主要考虑",
    "tradeoff": "交付件 {t} 方案取舍的主要依据",
    "sign": "签署 {t} 前顾问手工补改最多的方面",
    "closeout": "{t} 项目最该提前准备的方面",
}


def enabled() -> bool:
    return silent_mining.enabled()


def weekly_cap() -> int:
    return max(0, int(get_settings().ask_now_weekly_cap))


def _product(db: Session, p: Project) -> str:
    return db.scalar(select(ProjectConfig.product).where(ProjectConfig.project_id == p.id)) or DEFAULT_PRODUCT


def view(a: AskNowQuestion) -> dict:
    return {"id": a.id, "trigger": a.trigger, "trigger_name": TRIGGER_NAMES.get(a.trigger, a.trigger),
            "question": a.question, "options": list(a.options or []), "status": a.status, "choice": a.choice,
            "created_at": a.created_at, "due": _due(a.created_at)}


def _due(at: datetime | None) -> date | None:
    return (et._aware(at) + timedelta(days=DUE_DAYS)).date() if at else None


def offer(db: Session, user: User, p: Project, trigger: str, topic: str, section: str = "",
          now: datetime | None = None) -> dict | None:
    """满足条件就落一道待答题并提交，返回题；不问返回 None。不抛错，不影响原操作。"""
    if not enabled() or trigger not in _TEMPLATES or p.tier == "strict" or not p.flowback_allowed:
        return None
    now = now or utcnow()
    topic = (topic or "").strip()[:64]
    if not topic:
        return None
    start = et._week_start(now)
    since = now - timedelta(days=RECENT_DAYS)
    rows = list(db.execute(select(AskNowQuestion.trigger, AskNowQuestion.topic, AskNowQuestion.created_at)
                           .where(AskNowQuestion.user_id == user.id)))
    if sum(1 for _, _, at in rows if et._aware(at) >= start) >= weekly_cap():
        return None
    if any(t == trigger and tp == topic and et._aware(at) >= since for t, tp, at in rows):
        return None
    text, opts = _TEMPLATES[trigger]
    a = AskNowQuestion(user_id=user.id, trigger=trigger, product=_product(db, p)[:16], topic=topic,
                       section=(section or "")[:32], question=text.format(t=topic)[:200], options=[*opts, SKIP],
                       status="asked", created_at=now)
    db.add(a)
    db.commit()
    audit.record(db, actor=user.username, action="b49.ask_now.offer", result="allowed", question=a.id,
                 trigger=trigger)
    return view(a)


def _title(db: Session, p: Project, code: str) -> str:
    """顾问界面不显示交付件编号：题面用交付件名称。"""
    return db.scalar(select(Deliverable.title).where(Deliverable.project_id == p.id, Deliverable.code == code)) or ""


def on_card(db: Session, user: User, c: Confirmation) -> dict | None:
    """确认卡处理后：方案取舍作出选择 / 没按推荐选 / 我来定。"""
    section = f"{c.deliverable_code}.{c.section_seq}" if c.deliverable_code and c.section_seq is not None else ""
    if (c.kind or "") == TRADEOFF:
        if not c.choice:
            return None
        topic = _title(db, c.project, c.deliverable_code) if c.deliverable_code else ""
        return offer(db, user, c.project, "tradeoff", topic or TRADEOFF, section)
    if c.choice and c.recommendation and c.choice != c.recommendation:
        return offer(db, user, c.project, "override", c.kind or "", section)
    if not c.choice and c.options:
        return offer(db, user, c.project, "self", c.kind or "", section)
    return None


def on_sign(db: Session, user: User, p: Project, d: Deliverable) -> dict | None:
    return offer(db, user, p, "sign", d.title or TRIGGER_NAMES["sign"], d.code)


def on_closeout(db: Session, user: User, p: Project) -> dict | None:
    return offer(db, user, p, "closeout", _product(db, p))


def mine(db: Session, user: User, now: datetime | None = None) -> list[dict]:
    """本人待答题（RECENT_DAYS 内），进“我的任务”成补经验卡；开关关时为空。"""
    if not enabled():
        return []
    since = (now or utcnow()) - timedelta(days=RECENT_DAYS)
    rows = db.scalars(select(AskNowQuestion).where(AskNowQuestion.user_id == user.id, AskNowQuestion.status == "asked")
                      .order_by(AskNowQuestion.id.desc()))
    return [view(a) for a in rows if et._aware(a.created_at) >= since]


def get(db: Session, user: User, qid: int) -> dict:
    a = db.get(AskNowQuestion, qid)
    if a is None or a.user_id != user.id:
        raise et.ExtractionError(404, "问题不存在")
    return view(a)


def answer(db: Session, user: User, qid: int, choice: int, now: datetime | None = None) -> dict:
    """选一个选项；末项“跳过”记 skipped。其余汇进萃取问题（按触发 + 主题），派给知识专家一键认可。"""
    a = db.get(AskNowQuestion, qid)
    if a is None or a.user_id != user.id:
        raise et.ExtractionError(404, "问题不存在")
    if a.status != "asked":
        raise et.ExtractionError(409, "这道题已答过")
    opts = list(a.options or [])
    if not 0 <= choice < len(opts):
        raise et.ExtractionError(422, "所选选项不在这道题的选项里")
    now = now or utcnow()
    a.choice, a.answered_at = choice, now
    if opts[choice] == SKIP:
        a.status = "skipped"
    else:
        a.status = "answered"
        a.extraction_id = _merge(db, a, now).id
        et.assign(db, now)
    db.commit()
    audit.record(db, actor=user.username, action="b49.ask_now.answer", result="allowed", question=a.id,
                 trigger=a.trigger, choice=choice, status=a.status)
    return view(a)


def _key(a: AskNowQuestion) -> str:
    return f"{a.trigger}:{a.topic}"[:64]


def _merge(db: Session, a: AskNowQuestion, now: datetime) -> ExtractionQuestion:
    """同触发同主题还没收尾的候选就并进去（项目数、次数加一），否则新开一条 pending。"""
    q = db.scalar(select(ExtractionQuestion).where(ExtractionQuestion.signal == SIGNAL,
                                                   ExtractionQuestion.topic == _key(a),
                                                   ExtractionQuestion.status.in_(("pending", "asked")))
                  .order_by(ExtractionQuestion.id.desc()))
    if q is None:
        q = ExtractionQuestion(signal=SIGNAL, topic=_key(a), projects=0, count=0, status="pending", created_at=now)
        db.add(q)
    q.projects, q.count = (q.projects or 0) + 1, (q.count or 0) + 1
    q.score = et.Signal(SIGNAL, q.topic, q.projects, q.count).score
    db.flush()
    return q


def _answers(q: ExtractionQuestion) -> list[AskNowQuestion]:
    db = object_session(q)
    if db is None:
        return []
    return list(db.scalars(select(AskNowQuestion).where(AskNowQuestion.extraction_id == q.id,
                                                        AskNowQuestion.status == "answered")))


def _summary(q: ExtractionQuestion) -> tuple[str, str]:
    rows = _answers(q)
    trigger, _, topic = q.topic.partition(":")
    tally = Counter(r.options[r.choice] for r in rows if r.choice is not None and r.choice < len(r.options or []))
    top = "；".join(f"“{o}” {n} 次" for o, n in tally.most_common(3)) or "暂无"
    products = "、".join(sorted({r.product for r in rows if r.product})) or "—"
    sections = "、".join(sorted({r.section for r in rows if r.section})[:5]) or "—"
    body = _PRACTICE.get(trigger, "{t}").format(t=topic)
    return f"{body}：{top}", f"{q.projects} 个项目、产品 {products}、章节 {sections}"


def candidate(q: ExtractionQuestion) -> str:
    head, ev = _summary(q)
    return (f"候选做法：{head}。建议把这一考虑写成公司做法，Agent 推荐时先按它给出选项。\n\n"
            f"证据（去标识）：{ev}；只统计选项和计数，不含项目代号、客户名称和原文。")


def question_text(q: ExtractionQuestion) -> str:
    head, ev = _summary(q)
    return f"顾问补经验汇总出一条候选做法：{head}（{ev}）。认可就一键提交；要改就写出修改后的做法；不认就跳过。"
