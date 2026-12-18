"""六期 A245：路线图 A + C（总成 v3.5 第 5.14.3 节、动作表·方案材料、附录 B #23）。

不建表、不迁移：D7 结构化真源（structured.load）仍是唯一数据源，本模块只按季度呈现与改写它。
- 表格（table）：一行一项整改建议，列为 阶段、起止季度、前置依赖、牵头部门（owner）、对应差距（gaps）、
  来源决策卡（tradeoff）、优先级；季度 = 月份按 3 个月折算（第 1～12 季度，36 个月）。
- 行内改与批量平移（save；平移在界面上对勾选行起始季度 ±1，随表格一起保存）：改写后整份过 structured.check（依赖不晚于本措施开始、
  阶段与起始月一致、不超过第 36 个月），不通过 422、不落库；通过写 D7 新版本（版本只追加）。
  改起始季度时阶段按起始月自动归段；改阶段时起始季度移到该阶段第一个季度。
- 排程（schedule）：程序按节奏模板 + 约束（预算年度、客户人力上限即每季度并行项数、法规截止季度）排，
  同样的输入同样的结果（可复现）：依赖按完成后开始、优先级高的先排、按季度吸附；排不下的进“例外”，
  由顾问只调例外。accept=false 只出原 / 新对照不落库；accept=true 写回 D7。
  报告与客户沟通 Agent 只写排程说明和例外建议（本模块给程序说明文本，Agent 改写另起工作项）。
- 恢复 Agent 起草版（restore）：取 D7 最近一份由 Agent 写入的结构化真源，作新版本写回。
审计只记计数、编号、约束哈希，不记正文。只写整改建议，不出具任何测评、认证结论。
"""
from __future__ import annotations

import copy
import hashlib
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.errors import ServiceError
from ..models import Deliverable, DeliverableSection, Project, SectionVersion, User
from . import deliverables as dsvc
from . import structured, tradeoffs

QUARTERS = structured.HORIZON_MONTHS // 3                     # 12 个季度
PHASE_Q = {k: ((lo - 1) // 3 + 1, (hi - 1) // 3 + 1) for k, (lo, hi) in structured.PHASES.items()}
TEMPLATES = ("一步到位", "三阶段", "先核心后推广")
PRIORITY_RANK = {"高": 0, "中": 1, "低": 2}
# 节奏模板：各优先级最早从第几个月开始（一步到位不设下限；三阶段按优先级分三段；先核心后推广只让“高”先做）
FLOOR = {"一步到位": {"高": 1, "中": 1, "低": 1},
         "三阶段": {"高": 1, "中": 7, "低": 19},
         "先核心后推广": {"高": 1, "中": 7, "低": 7}}
EDITABLE = ("phase", "start_q", "quarters", "depends", "owner", "gaps", "tradeoff", "priority")


class RoadmapError(ServiceError):
    pass


def q_of(month: int) -> int:
    return (int(month) - 1) // 3 + 1


def quarters_of(months: int) -> int:
    return max(1, -(-int(months) // 3))


def _phase(start_month: int) -> str:
    return next((k for k, (lo, hi) in structured.PHASES.items() if lo <= start_month <= hi), "长期")


def _d7(project: Project) -> Deliverable:
    d = next((d for d in project.deliverables if d.code == "D7"), None)
    if d is None:
        raise RoadmapError(404, "本项目没有整改建议路线图（D7）")
    return d


def _data(db: Session, project: Project) -> dict[str, Any]:
    data = structured.load(db, project.id, "D7")
    if not data or not data.get("measures"):
        raise RoadmapError(409, "路线图还没有 Agent 起草版，起草后才能按表格编辑")
    return copy.deepcopy(data)


def conflicts(measures: list[dict[str, Any]]) -> dict[str, list[str]]:
    """每项措施的冲突（标红）：依赖不存在、依赖开始得更晚、超出第 36 个月、阶段与起始月不一致。"""
    ids = {str(m["id"]): m for m in measures}
    out: dict[str, list[str]] = {}
    for m in measures:
        bad: list[str] = []
        s, n = int(m["start_month"]), int(m.get("months") or 1)
        for dep in m.get("depends") or []:
            d = ids.get(str(dep))
            if d is None:
                bad.append(f"依赖的 {dep} 不存在")
            elif int(d["start_month"]) > s:
                bad.append(f"依赖的 {dep} 第 {q_of(int(d['start_month']))} 季度才开始，晚于本项")
        if s + n - 1 > structured.HORIZON_MONTHS:
            bad.append(f"结束超出第 {QUARTERS} 季度")
        lo, hi = structured.PHASES.get(str(m.get("phase")), (1, structured.HORIZON_MONTHS))
        if not lo <= s <= hi:
            bad.append(f"标为{m.get('phase')}，起始季度应在第 {q_of(lo)}～{q_of(hi)} 季度")
        if bad:
            out[str(m["id"])] = bad
    return out


def _rows(measures: list[dict[str, Any]]) -> list[dict[str, Any]]:
    bad = conflicts(measures)
    rows = []
    for m in sorted(measures, key=lambda x: (int(x["start_month"]), str(x["id"]))):
        s, n = int(m["start_month"]), int(m.get("months") or 1)
        rows.append({"id": str(m["id"]), "title": str(m.get("title", "")), "phase": str(m.get("phase", "")),
                     "start_q": q_of(s), "end_q": q_of(s + n - 1), "quarters": quarters_of(n),
                     "depends": [str(x) for x in m.get("depends") or []], "owner": str(m.get("owner", "")),
                     "gaps": [str(x) for x in m.get("gaps") or []], "tradeoff": str(m.get("tradeoff", "") or ""),
                     "priority": str(m.get("priority", "")), "conflicts": bad.get(str(m["id"]), [])})
    return rows


def _agent_versions(db: Session, project: Project) -> list[SectionVersion]:
    return [v for v in db.scalars(select(SectionVersion).join(DeliverableSection).join(Deliverable)
                                  .where(Deliverable.project_id == project.id, Deliverable.code == "D7",
                                         SectionVersion.agent_code != "")
                                  .order_by(SectionVersion.id.desc()))
            if isinstance(v.sources, dict) and isinstance(v.sources.get("structured"), dict)]


def default_template(db: Session, project: Project) -> str:
    """默认节奏取决策卡选定项：选定项写了“一步到位”“先核心”的按它，否则三阶段。"""
    for d in tradeoffs.directions(db, project):
        text = f"{d.get('option', '')}{d.get('custom', '')}"
        if "一步到位" in text:
            return "一步到位"
        if "先核心" in text:
            return "先核心后推广"
    return "三阶段"


def table(db: Session, project: Project) -> dict[str, Any]:
    d = _d7(project)
    data = structured.load(db, project.id, "D7") or {}
    measures = [m for m in data.get("measures") or [] if isinstance(m, dict)]
    gaps = [{"id": str(g.get("id", "")), "title": str(g.get("title", ""))}
            for g in data.get("gap_list") or [] if isinstance(g, dict)]
    cards = [{"id": str(x["id"]), "title": x["title"], "state": x["state"]} for x in tradeoffs.directions(db, project)]
    return {"deliverable": d.code, "revision": d.revision, "status": d.status, "quarters": QUARTERS,
            "phases": [{"name": k, "start_q": lo, "end_q": hi} for k, (lo, hi) in PHASE_Q.items()],
            "rows": _rows(measures), "gaps": gaps, "cards": cards, "templates": list(TEMPLATES),
            "default_template": default_template(db, project), "agent_draft": bool(_agent_versions(db, project))}


def _apply(m: dict[str, Any], e: dict[str, Any]) -> None:
    if "start_q" in e:
        q = int(e["start_q"])
        if not 1 <= q <= QUARTERS:
            raise RoadmapError(422, f"{m['id']} 起始季度只能是第 1～{QUARTERS} 季度")
        m["start_month"] = (q - 1) * 3 + 1
        m["phase"] = _phase(m["start_month"])
    if "phase" in e and e["phase"] != m.get("phase"):
        if e["phase"] not in structured.PHASES:
            raise RoadmapError(422, f"{m['id']} 阶段只能是 短期、中期、长期")
        lo, hi = structured.PHASES[e["phase"]]
        m["phase"] = e["phase"]
        if not lo <= int(m["start_month"]) <= hi:
            m["start_month"] = lo
    if "quarters" in e:
        n = int(e["quarters"])
        if not 1 <= n <= QUARTERS:
            raise RoadmapError(422, f"{m['id']} 工期只能是 1～{QUARTERS} 个季度")
        m["months"] = n * 3
    for k in ("depends", "gaps"):
        if k in e:
            m[k] = [str(x).strip() for x in e[k] or [] if str(x).strip()]
    for k in ("owner", "tradeoff", "priority"):
        if k in e:
            m[k] = str(e[k] or "").strip()


def _write(db: Session, user: User, project: Project, data: dict[str, Any], note: str, action: str,
           **extra: Any) -> dict[str, Any]:
    bad = conflicts(data["measures"])
    if bad:
        first = "；".join(f"{k} {v[0]}" for k, v in list(bad.items())[:5])
        raise RoadmapError(422, f"路线图有冲突（标红），改正后再保存：{first}")
    d = _d7(project)
    try:
        r = dsvc.write_structured(db, user, project, d, data, note=note)
    except dsvc.DeliverableError as e:
        raise RoadmapError(e.status, e.detail) from e
    if not r["written"]:
        raise RoadmapError(409, "路线图内容与当前版本相同，没有新建版本")
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 deliverable="D7", measures=len(data["measures"]), sections=len(r["written"]), **extra)
    db.commit()
    return {**table(db, project), "warnings": r["warnings"]}


def save(db: Session, user: User, project: Project, edits: list[dict[str, Any]]) -> dict[str, Any]:
    """行内改：edits 每项 {id, 可改字段…}；只改给出的字段。"""
    data = _data(db, project)
    by = {str(m["id"]): m for m in data["measures"]}
    changed: list[str] = []
    for e in edits:
        m = by.get(str(e.get("id", "")))
        if m is None:
            raise RoadmapError(422, f"路线图没有措施 {e.get('id')}")
        _apply(m, {k: v for k, v in e.items() if k in EDITABLE})
        changed.append(str(m["id"]))
    return _write(db, user, project, data, "路线图表格编辑", "plan.roadmap_edit", ids=changed[:50])


# ---- 程序排程（可复现） ----

def _order(ms: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """依赖在前；同层按优先级、原起始月、编号。依赖成环的按原顺序排在最后（会进例外）。"""
    by = {str(m["id"]): m for m in ms}
    key = lambda m: (PRIORITY_RANK.get(str(m.get("priority")), 3), int(m["start_month"]), str(m["id"]))  # noqa: E731
    done: list[dict[str, Any]] = []
    seen: set[str] = set()
    left = sorted(ms, key=key)
    while left:
        ready = [m for m in left if all(str(d) in seen or str(d) not in by for d in m.get("depends") or [])]
        if not ready:
            done += left
            break
        m = ready[0]
        done.append(m)
        seen.add(str(m["id"]))
        left.remove(m)
    return done


def constraint_hash(template: str, budget_years: int, capacity: int, deadline_q: int) -> str:
    raw = json.dumps([template, budget_years, capacity, deadline_q], ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def plan(measures: list[dict[str, Any]], template: str, budget_years: int = 3, capacity: int = 0,
         deadline_q: int = 0) -> dict[str, Any]:
    """纯函数：同样的措施与约束得到同样的排期。返回新措施表、改期编号、例外与程序说明。"""
    if template not in TEMPLATES:
        raise RoadmapError(422, f"节奏模板只能是 {'、'.join(TEMPLATES)}")
    if not 1 <= budget_years <= 3:
        raise RoadmapError(422, "预算年度只能是 1～3 年")
    if not 0 <= capacity <= 50 or not 0 <= deadline_q <= QUARTERS:
        raise RoadmapError(422, f"人力上限 0～50 项（0 为不限），法规截止 0～{QUARTERS} 季度（0 为不设）")
    limit = budget_years * 12
    ms = [copy.deepcopy(m) for m in measures]
    load = [0] * (QUARTERS + 1)
    placed: dict[str, dict[str, Any]] = {}
    exceptions: list[dict[str, str]] = []
    for m in _order(ms):
        mid, n = str(m["id"]), int(m.get("months") or 1)
        q_len = quarters_of(n)
        floor_q = q_of(FLOOR[template].get(str(m.get("priority")), 1))
        deps = [placed[str(d)] for d in m.get("depends") or [] if str(d) in placed]
        earliest = max([floor_q, *(q_of(int(d["start_month"]) + int(d.get("months") or 1) - 1) + 1 for d in deps)])
        last_ok = q_of(limit) - q_len + 1
        start = next((q for q in range(earliest, last_ok + 1)
                      if capacity == 0 or all(load[x] < capacity for x in range(q, q + q_len))), None)
        if start is None:                     # 排不下：退到依赖的最晚开始季度，标例外
            start = max([1, *(q_of(int(d["start_month"])) for d in deps)])
            start = min(start, max(1, QUARTERS - q_len + 1))
            why = "人力上限内排不下" if earliest <= last_ok else f"完成后开始会超出预算年度（第 {q_of(limit)} 季度）"
            exceptions.append({"id": mid, "kind": "capacity" if earliest <= last_ok else "budget",
                               "text": f"{mid} {m.get('title', '')}：{why}，暂排第 {start} 季度，请顾问调整"})
        m["start_month"] = (start - 1) * 3 + 1
        m["months"] = min(n, structured.HORIZON_MONTHS - m["start_month"] + 1)
        m["phase"] = _phase(m["start_month"])
        for x in range(start, min(QUARTERS, start + q_len - 1) + 1):
            load[x] += 1
        placed[mid] = m
        end_q = q_of(m["start_month"] + m["months"] - 1)
        if deadline_q and m.get("priority") == "高" and end_q > deadline_q:
            exceptions.append({"id": mid, "kind": "deadline",
                               "text": f"{mid} {m.get('title', '')}：第 {end_q} 季度完成，晚于法规截止第 {deadline_q} 季度"})
    before = {str(m["id"]): int(m["start_month"]) for m in measures}
    changed = sorted(k for k, m in placed.items() if int(m["start_month"]) != before.get(k))
    note = (f"按“{template}”节奏排程：共 {len(placed)} 项，改期 {len(changed)} 项；预算 {budget_years} 年"
            f"{f'，每季度并行不超过 {capacity} 项' if capacity else ''}{f'，高优先级第 {deadline_q} 季度前完成' if deadline_q else ''}；"
            f"依赖按完成后开始排，按季度吸附。" + (f"例外 {len(exceptions)} 项，请顾问逐项调整。" if exceptions else "无例外。"))
    return {"measures": [placed.get(str(m["id"]), m) for m in ms], "changed": changed, "exceptions": exceptions,
            "explanation": note, "hash": constraint_hash(template, budget_years, capacity, deadline_q)}


def schedule(db: Session, user: User, project: Project, template: str, budget_years: int, capacity: int,
             deadline_q: int, accept: bool) -> dict[str, Any]:
    data = _data(db, project)
    p = plan(data["measures"], template, budget_years, capacity, deadline_q)
    result = {"template": template, "hash": p["hash"], "changed": p["changed"], "exceptions": p["exceptions"],
              "explanation": p["explanation"], "before": _rows(data["measures"]), "after": _rows(p["measures"])}
    if not accept:
        return result
    if not p["changed"]:
        raise RoadmapError(409, "排程结果与当前排期相同，不需要接受")
    out = _write(db, user, project, {**data, "measures": p["measures"]}, f"程序排程（{template}）",
                 "plan.roadmap_schedule", template=template, constraint=p["hash"], changed=len(p["changed"]),
                 exceptions=len(p["exceptions"]))
    return {**out, "schedule": result}


def restore(db: Session, user: User, project: Project) -> dict[str, Any]:
    vs = _agent_versions(db, project)
    if not vs:
        raise RoadmapError(409, "没有 Agent 起草版可恢复")
    data = copy.deepcopy(vs[0].sources["structured"])
    return _write(db, user, project, data, "恢复 Agent 起草版", "plan.roadmap_restore", version=vs[0].id)
