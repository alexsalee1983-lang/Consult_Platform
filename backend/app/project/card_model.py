"""统一卡片模型（五期 A65，docs/交付链人机分工与页面.md 第七节 3）：视图层统一，不建表、不迁移。

事实确认、确认卡、方案取舍卡、定制项确认、客户批注卡并成一种卡片，字段：
类型 type、影响 impact、选项 options、推荐 recommendation、推翻须写理由 override_reason、是否卡门禁 gate、
卡在谁 owner（consultant 顾问 / manager 项目经理 / client 客户）。

- 来源两张表：`confirmations`（除事实外的四类，kind → 类型见 TYPE_OF）与答案池 `survey_answers`
  （封闭题事实按题号合成一张“事实确认”卡，归 D3；pending 待确认、有冲突 → 顾问，evidence 待补证（A60）→ 客户；
  auto 自动确认计入统计、不出卡）。
- 推翻须写理由：卡有推荐时，选了别的选项必须写理由（confirmations.resolve 据此 422）。
- 是否卡门禁：影响正文的卡（事实、发现、定制项、方案取舍、客户批注、来源冲突、修订冲突、跨文件冲突）为 True，
  其余（补资料、范围、入库、系统卡住等）只提醒。真正拦提交签署由 A54 接这里的 gate。
- 全景“卡在谁”（panorama）与健康看板卡片统计（stats，/api/indicators 的 cards）只经这里判，口径一致。

只读：不写审计；统计只出数字，不出标题与正文。
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Confirmation, Project
from ..models.survey import SurveyAnswer

FACT, CARD, TRADE, CUSTOM, CLIENT = "事实确认", "确认卡", "方案取舍", "定制项确认", "客户批注"
TYPES = (FACT, CARD, TRADE, CUSTOM, CLIENT)
TYPE_OF = {"方案取舍": TRADE, "定制项确认": CUSTOM, "定制项审批": CUSTOM, "客户意见": CLIENT, "意见处理": CLIENT}
GATE_KINDS = frozenset({"方案取舍", "定制项确认", "定制项审批", "客户意见", "意见处理", "发现表确认", "来源冲突",
                        "修订冲突", "跨文件冲突", "影响卡"})   # 影响卡：五期 A66 冻结点
OWNER_OF = {"定制项审批": "manager"}          # 结构类定制项只有项目经理能处理（customizations.check_can_resolve）
FACT_DELIVERABLE = "D3"
FACT_OPEN = {"pending": "consultant", "evidence": "client"}   # evidence：A60 待补证，等客户补证
AUTO_BY = "platform"                         # 五期 A67：超上限按推荐自动处理的卡（card_cap.AUTO_BY）


def type_of(kind: str) -> str:
    return TYPE_OF.get(kind, CARD)


def gate_of(kind: str) -> bool:
    return kind in GATE_KINDS


def owner_of(kind: str) -> str:
    return OWNER_OF.get(kind, "consultant")


def needs_reason(c: Confirmation, choice: str) -> bool:
    """推翻须写理由：卡有推荐、选了别的选项。"""
    return bool(c.recommendation) and bool(choice) and choice != c.recommendation


def from_confirmation(c: Confirmation) -> dict[str, Any]:
    return {"key": f"c:{c.id}", "source": "confirmation", "id": c.id, "type": type_of(c.kind), "kind": c.kind,
            "title": c.title, "agent": c.agent, "impact": c.impact, "options": c.options or [],
            "recommendation": c.recommendation, "reason": c.reason, "override_reason": bool(c.recommendation),
            "gate": gate_of(c.kind), "owner": owner_of(c.kind), "status": c.status,
            "deliverable": c.deliverable_code, "section": c.section_seq, "choice": c.choice,
            "auto": c.status == "resolved" and c.resolved_by == AUTO_BY, "spot_check": c.spot_check or "",
            "created_at": c.created_at.isoformat() if c.created_at else None}


def _facts(db: Session, project_ids: list[int]) -> dict[tuple[int, str], list[SurveyAnswer]]:
    by_q: dict[tuple[int, str], list[SurveyAnswer]] = {}
    for a in db.scalars(select(SurveyAnswer).where(SurveyAnswer.project_id.in_(project_ids),
                                                   SurveyAnswer.kind == "closed").order_by(SurveyAnswer.id)):
        by_q.setdefault((a.project_id, a.qid), []).append(a)
    return by_q


def _fact_state(group: list[SurveyAnswer]) -> str:
    """题的状态：confirmed / auto 已定；否则有待补证且无待确认 → evidence；有待确认或冲突 → pending。"""
    st = {a.fact_status for a in group}
    if "confirmed" in st:
        return "confirmed"
    if any(a.conflict for a in group) or "pending" in st:
        return "pending"
    if "evidence" in st:
        return "evidence"
    return "auto" if "auto" in st else ""


def fact_cards(db: Session, project: Project, status: str = "open") -> list[dict[str, Any]]:
    out = []
    for (_, qid), group in _facts(db, [project.id]).items():
        state = _fact_state(group)
        is_open = state in FACT_OPEN
        if not state or (status == "open" and not is_open) or (status == "resolved" and is_open):
            continue
        first = group[0]
        out.append({"key": f"f:{first.id}", "source": "fact", "id": first.id, "type": FACT, "kind": FACT,
                    "title": f"{qid} {first.control}", "agent": "", "impact": f"{FACT_DELIVERABLE} 事实表与引用它的发现",
                    "options": [], "recommendation": "", "reason": "", "override_reason": False, "gate": True,
                    "owner": FACT_OPEN.get(state, "consultant"), "status": "open" if is_open else "resolved",
                    "deliverable": FACT_DELIVERABLE, "section": None, "choice": "", "auto": state == "auto",
                    "spot_check": next((a.spot_check for a in group if a.spot_check), ""),
                    "conflict": any(a.conflict for a in group),          # 五期 A74：判断台把矛盾单列
                    "created_at": first.created_at.isoformat() if first.created_at else None})
    return out


def list_cards(db: Session, project: Project, status: str = "open") -> list[dict[str, Any]]:
    """status：open 待处理 / resolved 已处理 / all。确认卡在前（按编号），事实卡在后（按题号）。"""
    q = select(Confirmation).where(Confirmation.project_id == project.id)
    if status != "all":
        q = q.where(Confirmation.status == status)
    return [from_confirmation(c) for c in db.scalars(q.order_by(Confirmation.id))] + fact_cards(db, project, status)


def stats(db: Session, project_ids: list[int]) -> list[dict[str, Any]]:
    """健康看板卡片统计（每类一行）：待处理、其中卡门禁、已处理、推翻推荐、自动确认、抽检数、抽检不通过。"""
    rows = {t: {"type": t, "open": 0, "gate_open": 0, "resolved": 0, "overridden": 0, "auto": 0,
                "spot_checked": 0, "spot_failed": 0} for t in TYPES}
    if not project_ids:
        return list(rows.values())
    for c in db.scalars(select(Confirmation).where(Confirmation.project_id.in_(project_ids))):
        r = rows[type_of(c.kind)]
        if c.status == "open":
            r["open"] += 1
            r["gate_open"] += gate_of(c.kind)
        else:
            r["resolved"] += 1
            r["overridden"] += bool(c.recommendation) and c.choice != c.recommendation
            r["auto"] += c.resolved_by == AUTO_BY                     # 五期 A67：超上限按推荐自动处理
        r["spot_checked"] += c.spot_check in ("passed", "failed")
        r["spot_failed"] += c.spot_check == "failed"
    f = rows[FACT]
    for group in _facts(db, project_ids).values():
        state = _fact_state(group)
        if state in FACT_OPEN:
            f["open"] += 1
            f["gate_open"] += 1
        elif state:
            f["resolved"] += 1
        f["auto"] += state == "auto"
        checks = [a.spot_check for a in group if a.spot_check in ("passed", "failed")]
        f["spot_checked"] += len(checks)
        f["spot_failed"] += checks.count("failed")
    return list(rows.values())
