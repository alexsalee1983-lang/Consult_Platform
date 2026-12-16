"""六期 A206（#1492，工序 v2 5.1 / 5.5、总成 5.5、架构设计第五节）：三个只读 / 只出建议的项目区工具。

- project.facts   读项目全景：已核对的合同要点卡字段（带状态与来源）+ 项目画像值；严格保护只给说明，事实走摘要卡。
                  #1499 建 project_facts 表后改读该表，工具名与返回结构不变。
- reflow.suggest  会议条目建议去向：与会后确认刷新同一套规则（app/project/meetings.py 的 _effects / TARGETS / impact），
                  不另立一张表；只返回建议，不建事件、不改条目。提交回流仍由项目经理在会议页确认（meetings.confirm）。
- import.match    离线导入编号丢失时的归类候选：按件型分授权（调研记录 → 调研访谈；签回件、会议记录 → 咨询协调），
                  先过机密级检测（命中整段拦截），按日期、部门 / 角色、会议类别给候选和把握度；不写回，写回由导入流程逐处确认。

都不写库；审计由 tools.invoke 统一记（不记原文），这里额外拦下的（件型不归本 Agent、机密级命中）只记原因与类别。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..models import InterviewSchedule, Meeting, Project, User
from ..services.guard import check

STRICT_NOTE = "严格保护项目：客户事实只来自去标识摘要卡（经 project.evidence 读取 S-xx），输出一律用占位符"

# 合同要点 → 项目全景维度（工序 v2 5.1 九维）；画像值的维度随 #1499 字段配置给出，这里留空
DIMENSIONS = {"goal": "驱动", "scope": "范围", "exclusions": "范围", "consult_tier": "范围",
              "deliverables": "交付与验收", "acceptance": "交付与验收",
              "period": "周期里程碑", "milestones": "周期里程碑", "payments": "周期里程碑",
              "scale": "客户概况", "roles": "干系人", "requirements": "期望与口径",
              "amount": "约束", "tier": "约束", "retention": "约束", "experience": "约束", "confidentiality": "约束"}


class SuggestError(Exception):
    def __init__(self, status: int, detail: str):
        self.status, self.detail = status, detail
        super().__init__(detail)


# ---- project.facts ----

def facts(db: Session, project: Project, dimension: str = "") -> dict[str, Any]:
    if project.tier == "strict":
        return {"project": project.code, "facts": [], "note": STRICT_NOTE}
    from ..project import intake, profile

    out: list[dict[str, str]] = []
    card = intake._checked(db, project)
    for k, name, _ in intake.FIELDS:
        f = ((card.fields or {}) if card is not None else {}).get(k) or {}
        if v := str(f.get("value", "")).strip():
            out.append({"dimension": DIMENSIONS.get(k, ""), "key": k, "label": name, "value": v,
                        "status": intake.STATES.get(str(f.get("state", "")), "待核对"),
                        "source": str(f.get("source", "")) or "合同要点卡"})
    labels = {a.key: a.label for a in profile.asks(project)}
    for k, row in profile.values(db, project).items():
        if row.value.strip():
            out.append({"dimension": "", "key": k, "label": labels.get(k, k), "value": row.value,
                        "status": "已填", "source": "项目画像"})
    if dimension:
        out = [f for f in out if f["dimension"] == dimension]
    return {"project": project.code, "facts": out,
            "note": "只读；改全景由顾问在页面上改或经回流 / 导入流程确认后由平台写入"}


# ---- reflow.suggest ----

def reflow(db: Session, project: Project, meeting_id: int | None) -> dict[str, Any]:
    from ..project import meetings as mt

    stmt = select(Meeting).where(Meeting.project_id == project.id)
    m = db.scalar(stmt.where(Meeting.id == meeting_id) if meeting_id is not None
                  else stmt.order_by(Meeting.id.desc()).limit(1))
    if m is None and meeting_id is not None:
        raise SuggestError(404, "会议不存在")
    base = {"targets": list(mt.TARGET_NAMES.values()),
            "note": "只出建议：去向由平台规则给出，会上记录、更正等自由条目请按 targets 建议去向；"
                    "提交回流由项目经理在会议页确认，Agent 不写"}
    if m is None:
        return {"meeting": None, "items": [], **base}
    rows = mt.items(db, m)
    effects: dict[str, list[str]] = {}
    for e in mt._effects(db, project, rows):        # 与确认时刷新的去向同一套规则
        for k in ([e["item"]] if "item" in e else e.get("items", [])):
            effects.setdefault(k, []).append(mt.TARGET_NAMES.get(e.get("target", ""), "") or _EFFECT_NAMES[e["kind"]])
    items = []
    for i in rows:
        free = i.category in (mt.NOTE, mt.CORRECTION)
        dest = [] if free else list(dict.fromkeys(effects.get(i.key, [])))
        items.append({"id": i.id, "category": i.category, "category_name": mt.CATEGORIES.get(i.category, ""),
                      "label": i.label, "result": mt.RESULT_NAMES.get(i.result, "未点选"),
                      "destinations": dest, "needs_judgement": free})
    return {"meeting": {"id": m.id, "kind": m.kind, "kind_name": mt.KINDS.get(m.kind, m.kind), "status": m.status},
            "items": items, **base}


_EFFECT_NAMES = {"stale": "范围相关交付件", "acceptance": "验收对照", "change_order": "变更单候选", "event": ""}


# ---- import.match ----

RESEARCH, COORDINATOR = "research-interview", "consult-coordinator"
KIND_OWNER = {"问卷回填": RESEARCH, "访谈": RESEARCH, "观察": RESEARCH,     # 调研记录 → 调研访谈
              "签回件": COORDINATOR, "会议记录": COORDINATOR}               # 签回件、会议记录 → 咨询协调
OWNER_NAMES = {RESEARCH: "调研访谈", COORDINATOR: "咨询协调"}
MAX_TEXT = 4000


def _day(v: Any) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def _date_score(a: date | None, b: date | None) -> float:
    if a is None or b is None:
        return 0.0
    gap = abs((a - b).days)
    return 0.5 if gap == 0 else 0.3 if gap <= 3 else 0.1 if gap <= 7 else 0.0


def _confidence(score: float) -> str:
    return "高" if score >= 0.8 else "中" if score >= 0.4 else "低"


def import_match(db: Session, user: User, project: Project, agent_code: str, args: dict) -> dict[str, Any]:
    kind = str(args.get("kind", "")).strip()
    if kind not in KIND_OWNER:
        raise SuggestError(422, "kind 只能是：" + "、".join(KIND_OWNER))
    meta = {"agent": agent_code, "tool": "import.match", "kind": kind}
    owner = KIND_OWNER[kind]
    if agent_code != owner:
        audit.record(db, actor=user.username, action="tool.call", result="blocked", project_code=project.code,
                     reason="kind_not_owned", **meta)
        raise SuggestError(403, f"“{kind}”由{OWNER_NAMES[owner]} Agent 归类")
    text = str(args.get("text", ""))[:MAX_TEXT]
    g = check(text)
    if g.blocked:                                     # 导入先过机密级检测，命中整段拦截，不给候选
        audit.record(db, actor=user.username, action="tool.call", result="blocked", project_code=project.code,
                     reason="guard", categories=g.labels(), **meta)
        raise SuggestError(422, f"内容含机密级信息（{g.labels()}），整段拦截，请在导入页处理")
    day, dept = _day(args.get("date")), str(args.get("department", "")).strip()
    if owner == RESEARCH:
        target, cands = "interview", _interview_candidates(db, project, text, day, dept)
    else:
        target, cands = "meeting", _meeting_candidates(db, project, text, day)
    cands.sort(key=lambda c: -c["score"])
    cands = cands[:3]
    best = cands[0]["score"] if cands else 0.0
    for c in cands:
        c["confidence"] = _confidence(c.pop("score"))
    return {"kind": kind, "target": target, "candidates": cands, "confidence": _confidence(best),
            "note": "只出归类建议、不写回；把握度低或没有候选的交顾问在导入页人工归类，写回由导入流程逐处确认"}


def _interview_candidates(db: Session, project: Project, text: str, day: date | None, dept: str) -> list[dict]:
    sched = db.scalar(select(InterviewSchedule).where(InterviewSchedule.project_id == project.id))
    out = []
    for n, s in enumerate((sched.sessions or sched.auto or []) if sched is not None else []):
        if not isinstance(s, dict):
            continue
        role = str(s.get("role", "")).strip()
        score = _date_score(day, _day(s.get("date")))
        if role and (role in text or (dept and (dept in role or role in dept))):
            score += 0.4
        out.append({"session": n, "role": role, "date": str(s.get("date", "")), "score": round(score, 2)})
    return out


def _meeting_candidates(db: Session, project: Project, text: str, day: date | None) -> list[dict]:
    from ..project import meetings as mt

    out = []
    for m in db.scalars(select(Meeting).where(Meeting.project_id == project.id)):
        name = mt.KINDS.get(m.kind, m.kind)
        when = (m.confirmed_at or m.created_at)
        score = _date_score(day, when.date() if when else None) + (0.4 if name and name in text else 0.0)
        out.append({"meeting": m.id, "kind_name": name, "date": when.date().isoformat() if when else "",
                    "score": round(score, 2)})
    return out
