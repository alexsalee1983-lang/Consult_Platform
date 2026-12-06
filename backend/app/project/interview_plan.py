"""六期 A106：调研准备 · 访谈提纲（一角色一卡）与日程自动排（docs/项目交付整体框架.md v0.3 ⑥，联动第 7 条）。无新表、现算。

- 提纲：按受访角色一角色一张卡（目的、主问题、追问、现场要看、重点深挖）。角色来自产品 inputs.personas（C21）
  加现场议程（agenda.build）里出现的角色；题目分段直接取现场议程：议程段 → 主问题，快速确认段 → 追问，补问段 → 现场要看，
  关键控制项和跨角色矛盾 → 重点深挖。启动会新增的角色（A103 回流的受访名单）按最相近的模板角色派生（标 derived_from）。
- 日程：受访名单 × 现场窗口 × 不可用时段 × 先管理后执行，纯程序贪心排：工作日上午 / 下午两段，每场时长取角色模板 minutes
  （缺省 60）加 15 分钟间隔；排不下的列 unscheduled 并写原因。顾问可改，改动作为 B73 候选另行记录（A103 合并后接入）。
不调模型；不落库；审计只记人数、场数，不记姓名和题面。
"""
from __future__ import annotations

import difflib
from datetime import date, datetime, time, timedelta
from pathlib import Path

import yaml

from ..agents.knowledge import product_code
from ..models import Project
from ..products.config import catalog_dir

DEFAULT_MINUTES = 60
GAP_MINUTES = 15
HALF_DAYS = ((time(9, 0), time(12, 0)), (time(14, 0), time(17, 30)))
MANAGER_WORDS = ("负责人", "管理层", "主管", "经理", "总监", "领导", "主任", "CISO", "CIO")
MAX_MAIN = 8


class PlanError(ValueError):
    pass


def _persona_rows(project: Project) -> list[dict]:
    code = product_code(project.service)
    path = catalog_dir() / "products" / f"{code.lower()}.yaml"
    if not code or not path.is_file():
        return []
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    raw = (data.get("inputs") or {}).get("personas") if isinstance(data, dict) else None
    return [{"role": str(p["role"]).strip(), "focus": [str(f) for f in p.get("focus") or []],
             "minutes": int(p.get("minutes") or DEFAULT_MINUTES)}
            for p in raw or [] if isinstance(p, dict) and str(p.get("role", "")).strip()]


def is_manager(role: str) -> bool:
    return any(w in role for w in MANAGER_WORDS)


def nearest(role: str, templates: list[str]) -> str | None:
    """启动会新增角色找最相近的模板角色：同为管理 / 执行优先，再按字面相似度。"""
    if not templates:
        return None
    same = [t for t in templates if is_manager(t) == is_manager(role)] or templates
    return max(same, key=lambda t: difflib.SequenceMatcher(None, role, t).ratio())


def _texts(items: list[dict]) -> list[dict]:
    return [{"qid": i["qid"], "text": i["text"], "key_control": bool(i.get("key_control"))} for i in items]


def outline(db, project: Project, extra_roles: list[str] | None = None) -> dict:
    from . import agenda             # 延迟导入：agenda 依赖 survey，测试里可单独用本模块的纯函数
    plan = agenda.build(db, project)
    rows = {p["role"]: p for p in _persona_rows(project)}
    by_role = {r["role"]: r for r in plan["roles"]}
    roles = list(dict.fromkeys([*rows, *(r for r in by_role if r != agenda.UNASSIGNED)]))
    cards: list[dict] = []
    for role in roles:
        cards.append(_card(role, rows.get(role), by_role.get(role)))
    for role in dict.fromkeys(r.strip() for r in extra_roles or [] if r and r.strip()):
        if role in roles:
            continue
        base = nearest(role, roles)
        card = _card(role, rows.get(base or ""), by_role.get(base or ""))
        card["derived_from"] = base
        cards.append(card)
    cards.sort(key=lambda c: (not c["manager"],))
    return {"cards": cards, "counts": {"roles": len(cards), "derived": sum(1 for c in cards if c.get("derived_from"))}}


def _card(role: str, persona: dict | None, items: dict | None) -> dict:
    focus = (persona or {}).get("focus") or []
    items = items or {"agenda": [], "quick_confirm": [], "followup": []}
    main = sorted(items["agenda"], key=lambda i: not i.get("key_control"))
    deep = [i for i in items["agenda"] + items["followup"] if i.get("key_control") or i.get("reason") == "conflict"]
    purpose = f"了解{'、'.join(focus)}的现状与差距" if focus else "了解该角色职责范围内的现状与差距"
    return {"role": role, "manager": is_manager(role), "minutes": (persona or {}).get("minutes", DEFAULT_MINUTES),
            "purpose": purpose, "main": _texts(main[:MAX_MAIN]), "followup": _texts(items["quick_confirm"]),
            "observe": _texts(items["followup"]), "deep_dive": _texts(deep), "derived_from": None}


def _d(v: str | date) -> date:
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v))
    except ValueError as e:
        raise PlanError(f"日期格式不对：{v}") from e


def _blocked(day: date, ranges: list[tuple[date, date]]) -> bool:
    return any(a <= day <= b for a, b in ranges)


def schedule(people: list[dict], window: dict, blackout: list[dict] | None = None,
             unavailable: list[dict] | None = None, minutes: dict[str, int] | None = None) -> dict:
    """纯程序排日程。people: [{name, role}]；window: {start, end}；blackout: [{start, end}]（全员不可用）；
    unavailable: [{name, date}]（个人某天不可用）；minutes: 角色 → 时长。先管理后执行，同级按名单顺序，最早可用时段。"""
    start, end = _d(window.get("start", "")), _d(window.get("end", ""))
    if end < start:
        raise PlanError("现场窗口结束早于开始")
    if (end - start).days > 92:
        raise PlanError("现场窗口超过三个月")
    ranges = [(_d(b["start"]), _d(b.get("end") or b["start"])) for b in blackout or []]
    off: dict[str, set[date]] = {}
    for u in unavailable or []:
        off.setdefault(str(u.get("name", "")), set()).add(_d(u["date"]))
    minutes = minutes or {}
    days = [start + timedelta(n) for n in range((end - start).days + 1)]
    days = [d for d in days if d.weekday() < 5 and not _blocked(d, ranges)]
    cursor = {(d, i): datetime.combine(d, h[0]) for d in days for i, h in enumerate(HALF_DAYS)}
    order = sorted(enumerate(people), key=lambda x: (not is_manager(str(x[1].get("role", ""))), x[0]))
    sessions: list[dict] = []
    unscheduled: list[dict] = []
    for _, p in order:
        name, role = str(p.get("name", "")).strip(), str(p.get("role", "")).strip()
        need = timedelta(minutes=int(minutes.get(role, DEFAULT_MINUTES)))
        placed = False
        for (d, i), at in sorted(cursor.items()):
            if d in off.get(name, set()):
                continue
            if at + need <= datetime.combine(d, HALF_DAYS[i][1]):
                sessions.append({"name": name, "role": role, "date": d.isoformat(),
                                 "start": at.strftime("%H:%M"), "end": (at + need).strftime("%H:%M")})
                cursor[(d, i)] = at + need + timedelta(minutes=GAP_MINUTES)
                placed = True
                break
        if not placed:
            unscheduled.append({"name": name, "role": role,
                                "reason": "现场窗口内没有可用工作日" if not days else "现场窗口内时段已排满或本人都不可用"})
    sessions.sort(key=lambda s: (s["date"], s["start"]))
    return {"sessions": sessions, "unscheduled": unscheduled,
            "counts": {"people": len(people), "sessions": len(sessions), "unscheduled": len(unscheduled),
                       "days": len({s["date"] for s in sessions})}}


def schedule_for(project: Project, body: dict) -> dict:
    """接口用：时长取产品角色模板；新增角色按相近模板。"""
    rows = {p["role"]: p["minutes"] for p in _persona_rows(project)}
    mins = dict(rows)
    for p in body.get("people") or []:
        role = str(p.get("role", "")).strip()
        if role and role not in mins:
            base = nearest(role, list(rows))
            mins[role] = rows.get(base or "", DEFAULT_MINUTES)
    return schedule(body.get("people") or [], body.get("window") or {}, body.get("blackout"),
                    body.get("unavailable"), mins)
