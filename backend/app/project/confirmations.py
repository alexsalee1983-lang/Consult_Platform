"""确认卡（M3 第 ③ 个 PR）。

Agent 遇到需要顾问判断的事（方案取舍、来源冲突、证据不足、范围确认、入库确认）不自己拍板，经工具 confirm.create
发一张确认卡：标题、选项、推荐和理由、影响，可关联到某份交付件的某一章。顾问在“待我确认”里选一个选项或写自己的意见；
处理后 Agent 再继续（暂停和继续由第 ④ 个 PR 的编排负责）。格式与 agents/roles/solution-designer.md “确认卡”一节一致。

规则：
1. 卡片所有文字过机密级检测，命中不保存。两档项目都可以发卡（严格保护的卡同样只能用占位符，由 Agent 遵守公共规范）。
2. 同一个 Agent 在同一项目里重复发同一标题、仍未处理的卡，不新建，返回已有的卡（Agent 重试或重复输出时不刷屏）。
3. 处理：选项卡可以只选选项（choice），也可以选了再补充意见；没有选项或不选时必须写意见。已处理的卡不能再处理。
4. 审计只记项目、卡片编号、类型、Agent、处理方式，不记标题、选项和意见原文。
"""
from __future__ import annotations

import re
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..models import Agent, Confirmation, Project, User
from ..services import guard
from . import card_cap, card_model, deliverables, judgment
from . import cards as summary_cards

KINDS = ("方案取舍", "来源冲突", "证据不足", "范围确认", "入库确认", "知识不足",   # 知识不足：三期 A12，平台按槽位发
         "发现表确认")                                                     # 四期 D4：差距分析后平台发（runs）
MAX_OPTIONS = 6
MAX_OPTION_CHARS = 500
MAX_TEXT = 4000
MAX_TITLE = 256
MAX_RESOLUTION = 2000
_KEY_PREFIX = re.compile(r"^\s*([A-Fa-f])(?:\s*[.．、:：)）]\s*|\s+)")   # “A ”“B．”“C）”这类选项字母前缀


class ConfirmationError(ValueError):
    def __init__(self, status: int, detail):
        super().__init__(detail if isinstance(detail, str) else "被拒绝")
        self.status = status
        self.detail = detail


def _guard(db: Session, user: User, project: Project, action: str, text: str, **meta) -> None:
    result = guard.check(text)
    if result.blocked:
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=project.code,
                     reason="guard", categories=sorted({f.kind for f in result.findings}), **meta)
        raise ConfirmationError(422, {"blocked": True, "summary": f"{result.summary()}，没有保存",
                                      "findings": [{"kind": f.kind, "label": f.label, "excerpt": f.excerpt}
                                                   for f in result.findings[:10]]})


def normalize_options(raw) -> list[dict]:
    """选项可以写成 ["A 6 人白班", "B 扩编"]、["6 人白班", "扩编"] 或 [{"key": "A", "text": "…"}]，统一成 A、B、C…。"""
    if raw in (None, ""):
        return []
    if not isinstance(raw, list):
        raise ConfirmationError(422, "options 应是选项列表")
    if len(raw) > MAX_OPTIONS:
        raise ConfirmationError(422, f"选项最多 {MAX_OPTIONS} 个")
    out = []
    for i, o in enumerate(raw):
        text = str(o.get("text", "")) if isinstance(o, dict) else str(o)
        m = _KEY_PREFIX.match(text)
        if m and not isinstance(o, dict):
            text = text[m.end():]
        text = text.strip()
        if not text or len(text) > MAX_OPTION_CHARS:
            raise ConfirmationError(422, f"选项不能为空，且不超过 {MAX_OPTION_CHARS} 字")
        out.append({"key": "ABCDEF"[i], "text": text})
    return out


def create(db: Session, user: User, project: Project, agent: Agent, args: dict) -> tuple[Confirmation, bool]:
    """发卡。返回 (卡片, 是否新建)；重复的未处理卡返回已有的卡。"""
    action = "confirmation.create"
    kind = str(args.get("kind", "")).strip()
    title = str(args.get("title", "")).strip()
    if kind not in KINDS:
        raise ConfirmationError(422, f"kind 只能是：{'、'.join(KINDS)}")
    if not title or len(title) > MAX_TITLE:
        raise ConfirmationError(422, f"标题不能为空，且不超过 {MAX_TITLE} 字")
    options = normalize_options(args.get("options"))
    rec = str(args.get("recommendation", "")).strip().upper()[:1]
    if rec and rec not in {o["key"] for o in options}:
        raise ConfirmationError(422, "recommendation 应是某个选项的字母（A、B……）")
    reason, impact = str(args.get("reason", "")).strip(), str(args.get("impact", "")).strip()
    if len(reason) > MAX_TEXT or len(impact) > MAX_TEXT:
        raise ConfirmationError(422, f"理由和影响各不超过 {MAX_TEXT} 字")
    dcode, seq = str(args.get("deliverable", "")).strip().upper(), args.get("section")
    if dcode:
        d = deliverables.get_deliverable(db, project, dcode)
        if d is None:
            raise ConfirmationError(422, "关联的交付件不存在（D1～D8）")
        if seq not in (None, ""):
            try:
                seq = int(seq)
            except (TypeError, ValueError) as e:
                raise ConfirmationError(422, "section 必须是整数") from e
            if deliverables.get_section(d, seq) is None:
                raise ConfirmationError(422, f"{dcode} 没有第 {seq} 章")
        else:
            seq = None
    else:
        seq = None
    _guard(db, user, project, action, "\n".join([title, reason, impact, *(o["text"] for o in options)]),
           agent=agent.code, kind=kind)

    existing = db.scalar(select(Confirmation).where(
        Confirmation.project_id == project.id, Confirmation.status == "open", Confirmation.title == title,
        Confirmation.agent_code == agent.code))
    if existing is not None:
        return existing, False
    c = Confirmation(project_id=project.id, kind=kind, title=title, agent=f"{agent.name} Agent", agent_code=agent.code,
                     options=options, recommendation=rec, reason=reason, impact=impact, deliverable_code=dcode,
                     section_seq=seq, created_by=user.username)
    db.add(c)
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 confirmation_id=c.id, kind=kind, agent=agent.code, options=len(options),
                 deliverable=dcode or None)
    card_cap.on_created(db, c)                 # 五期 A67：超上限按推荐自动处理并抽检；推翻率高的类照常出
    db.commit()
    db.refresh(c)
    return c, True


# ---- 客户意见（四期 A26 客户意见回路 v1）----
FEEDBACK_KIND = "客户意见"           # 不在 KINDS 里：Agent 不能发这类卡，只由顾问录入
FEEDBACK_AGENT = "客户意见回路"
FEEDBACK_ADOPT = "A"
FEEDBACK_PARTIAL = "C"               # 六期 issue 1231（54-v4 MD.cmt）：部分采纳，须写采纳哪部分，按说明进修订稿
FEEDBACK_OPTIONS = [{"key": "A", "text": "采纳，进入修订稿"}, {"key": "C", "text": "部分采纳，按说明进入修订稿"},
                    {"key": "B", "text": "不采纳，保留原文"}]
MAX_FEEDBACK_ITEMS = 20


def create_feedback(db: Session, user: User, project: Project, d, items: list[tuple[int | None, str]]) -> list[Confirmation]:
    """顾问录入客户意见，每条一张确认卡（关联交付件和章）；正文先过机密级检测，任何一条命中整批不保存。"""
    action = "confirmation.create"
    from .evidence import _require_auth
    _require_auth(db, user, project, action, ConfirmationError)   # 五期 A79 授权不先行
    if not items or len(items) > MAX_FEEDBACK_ITEMS:
        raise ConfirmationError(422, f"客户意见每次 1～{MAX_FEEDBACK_ITEMS} 条")
    clean: list[tuple[int | None, str]] = []
    for seq, text in items:
        text = (text or "").strip()
        if not text or len(text) > MAX_TEXT:
            raise ConfirmationError(422, f"每条客户意见不能为空，且不超过 {MAX_TEXT} 字")
        if seq is not None and deliverables.get_section(d, seq) is None:
            raise ConfirmationError(422, f"{d.code} 没有第 {seq} 章")
        clean.append((seq, text))
    _guard(db, user, project, action, "\n".join(t for _, t in clean), kind=FEEDBACK_KIND)
    if project.tier == "strict":   # 五期 A70：严格保护客户意见也只收占位符版本（红线 5），审计只记命中类别
        problems = sorted({k for _, t in clean for k in summary_cards.placeholder_problems(t)})
        if problems:
            audit.record(db, actor=user.username, action=action, result="blocked", project_code=project.code,
                         reason="placeholder", categories=problems, kind=FEEDBACK_KIND)
            db.commit()
            raise ConfirmationError(422, f"严格保护只收占位符版本（【客户】【系统A】【人员1】），命中：{'、'.join(problems)}；没有保存")
    cards = []
    for seq, text in clean:
        c = Confirmation(project_id=project.id, kind=FEEDBACK_KIND,
                         title=f"客户意见 · {d.code}" + (f" 第 {seq} 章" if seq is not None else " 全文"),
                         agent=FEEDBACK_AGENT, agent_code="", options=FEEDBACK_OPTIONS, recommendation=FEEDBACK_ADOPT,
                         reason=text, impact="采纳的意见在全部客户意见处理完后自动生成修订稿，评审修订后重签；已签版本留存只读",
                         deliverable_code=d.code, section_seq=seq, created_by=user.username)
        db.add(c)
        db.flush()
        audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                     confirmation_id=c.id, kind=FEEDBACK_KIND, deliverable=d.code, length=len(text))
        cards.append(c)
    db.commit()
    return cards


def resolve(db: Session, user: User, c: Confirmation, choice: str = "", resolution: str = "",
            default: bool = False) -> Confirmation:
    """default=True：五期 A54 一键按推荐处理，意见记成“按默认写法：选 X：……”（不算顾问写了意见）。"""
    action = "confirmation.resolve"
    choice, resolution = (choice or "").strip().upper(), (resolution or "").strip()
    if c.status != "open":
        raise ConfirmationError(409, "这张确认卡已经处理过了")
    keys = {o.get("key") for o in (c.options or [])}
    if choice and choice not in keys:
        raise ConfirmationError(422, "所选选项不在这张卡的选项里")
    if not choice and not resolution:
        raise ConfirmationError(422, "请选一个选项，或写下你的意见")
    if card_model.needs_reason(c, choice) and not resolution:   # 五期 A65：推翻推荐须写理由
        raise ConfirmationError(422, f"没有选推荐的 {c.recommendation}，请写下理由" if c.recommendation
                                and choice != c.recommendation else "选不采纳请写下理由")
    if len(resolution) > MAX_RESOLUTION:
        raise ConfirmationError(422, f"意见不超过 {MAX_RESOLUTION} 字")
    commented = bool(resolution)
    if commented:
        _guard(db, user, c.project, action, resolution, confirmation_id=c.id)
    else:
        resolution = next(f"选 {o['key']}：{o['text']}" for o in c.options if o.get("key") == choice)
        if default:
            resolution = f"{card_model.DEFAULT_MARK}：{resolution}"
    c.status, c.choice, c.resolution = "resolved", choice, resolution
    c.resolved_by, c.resolved_at = user.username, utcnow()
    card_cap.on_resolved(c)                    # 五期 A67：照常出的待抽检卡按是否照推荐记结论
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=c.project.code,
                 confirmation_id=c.id, choice=choice or None, with_comment=commented)
    judgment.capture_card(db, c, commented)
    db.commit()
    db.refresh(c)
    if c.deliverable_code == "D2":             # 五期 A58：D2 卡片清完自动提交
        from . import d2pack
        d2pack.after_card(db, c)
        db.refresh(c)
    return c


def accept_recommended(db: Session, user: User, project: Project, dcode: str,
                       can_resolve: Callable[[Confirmation], bool] = lambda c: True) -> tuple[list[Confirmation], int]:
    """五期 A54：某交付件的待处理卡一键全部按推荐处理（resolution 记“按默认写法”）。
    没有推荐的、客户批注类（采纳与否须人判断）、本人无权处理的（can_resolve 为假）跳过，返回（已处理, 跳过数）。"""
    cards = list(db.scalars(select(Confirmation).where(Confirmation.project_id == project.id,
                                                       Confirmation.deliverable_code == dcode,
                                                       Confirmation.status == "open").order_by(Confirmation.id)))
    done: list[Confirmation] = []
    for c in cards:
        if not c.recommendation or card_model.type_of(c.kind) == card_model.CLIENT or not can_resolve(c):
            continue
        try:
            done.append(resolve(db, user, c, c.recommendation, default=True))
        except ConfirmationError:              # 推荐项已不在选项里等：跳过这张，其余照常
            db.rollback()
    return done, len(cards) - len(done)


def card_for_agent(c: Confirmation, created: bool | None = None) -> dict:
    out = {"id": c.id, "kind": c.kind, "title": c.title, "status": c.status, "options": c.options,
           "recommendation": c.recommendation, "deliverable": c.deliverable_code, "section": c.section_seq}
    if created is not None:
        out["created"] = created
        if not created:
            out["note"] = "已有一张相同标题、尚未处理的卡，没有重复发"
    if c.status == "resolved":
        out.update(choice=c.choice, resolution=c.resolution)
    return out
