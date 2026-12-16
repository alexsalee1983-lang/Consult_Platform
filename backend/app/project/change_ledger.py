"""六期 A227（#1526，总成 v3.2 5.5 / 5.8、工序 v2 九节“变更”）：变更登记册的影响口径、对照合同基线、接受回写全景。

- 影响只记两样：工期（天，可负）与交付件增减（add 新增的交付件名称、remove 去掉的交付件代号或名称）；不记人日
  （人日列保留不删，#1493 人日下线另行处理）。登记时校验、过机密级检测（requirements.register 调 normalize）。
- 对照合同基线（GET /api/projects/{code}/changes/{id}/impact）：合同基线 = 关口 0 放行时锁定的快照（gate0，按修订号取回，
  不可变）；当前 = 全景当前值（合同基线 + 已接受的变更）；变更后 = 当前值套上本条影响。工期动“起止日”的结束日，
  交付件动“交付件清单”。关口 0 还没放行的，以全景当前值作基线（locked=False）。
- 接受（范围内调整生效 / 正式变更签回生效）在 requirements.decide 的同一事务里调 writeback：按“变更后”回写全景字段
  （来源 = 变更单、指到登记编号，修订表留一行）、范围基线升一版；拒绝、只记录不调。
- 审计只记登记编号、字段键、修订号、基线版本与计数，不记值（红线 4）。
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..models import ChangeOrder, Project, ProjectFactRevision, User
from . import facts

PERIOD_KEY, DELIV_KEY = "schedule.period", "delivery.deliverables"
MAX_DURATION, MAX_ITEMS, MAX_ITEM = 365, 20, 60
_DATE = re.compile(r"(\d{4})([-/.年])(\d{1,2})([-/.月])(\d{1,2})(日?)")
_SPLIT = re.compile(r"[、，,；;\n]+")


class ImpactError(ValueError):
    pass


def normalize(duration_days: int | None, add: list[str] | None, remove: list[str] | None) -> tuple[int | None, dict]:
    """校验登记时填的影响；返回 (工期天数, {"add", "remove"})。机密级检测由调用方连同内容一起做。"""
    if duration_days is not None and abs(duration_days) > MAX_DURATION:
        raise ImpactError(f"工期影响在 ±{MAX_DURATION} 天以内")
    out = {}
    for name, items in (("add", add), ("remove", remove)):
        xs = [x.strip() for x in (items or []) if x and x.strip()]
        if len(xs) > MAX_ITEMS or any(len(x) > MAX_ITEM for x in xs):
            raise ImpactError(f"交付件增减每边不超过 {MAX_ITEMS} 项、每项不超过 {MAX_ITEM} 字")
        out[name] = list(dict.fromkeys(xs))
    return (duration_days or None), out


def text_of(delta: dict) -> str:
    return "\n".join([*delta.get("add", []), *delta.get("remove", [])])


def duration(o: ChangeOrder) -> int:
    """工期影响天数；老条目只有周数的按 7 天折算。"""
    if o.duration_days is not None:
        return o.duration_days
    return (o.weeks or 0) * 7


def delta(o: ChangeOrder) -> dict:
    d = o.deliverables_delta or {}
    return {"add": list(d.get("add") or []), "remove": list(d.get("remove") or [])}


def impact_out(o: ChangeOrder) -> dict:
    return {"duration_days": o.duration_days if o.duration_days is not None else (o.weeks * 7 if o.weeks else None),
            "deliverables": delta(o)}


# ---- 值的推算 ----

def _dates(text: str) -> list[re.Match[str]]:
    return [m for m in _DATE.finditer(text or "") if _valid(m)]


def _valid(m: re.Match[str]) -> bool:
    try:
        date(int(m.group(1)), int(m.group(3)), int(m.group(5)))
    except ValueError:
        return False
    return True


def _as_date(m: re.Match[str]) -> date:
    return date(int(m.group(1)), int(m.group(3)), int(m.group(5)))


def contract_duration(text: str) -> int:
    """起止日之间的天数（取第一个和最后一个日期）；写不出日期的为 0。"""
    ds = _dates(text)
    return (_as_date(ds[-1]) - _as_date(ds[0])).days if len(ds) >= 2 else 0


def shift_end(text: str, days: int) -> str:
    """起止日的结束日（最后一个日期）顺延 days 天，保持原写法；没有可识别日期的在末尾注一句。"""
    if not days:
        return text
    ds = _dates(text)
    if not ds:
        return f"{text}（工期 {days:+d} 天）" if text else f"工期 {days:+d} 天"
    m = ds[-1]
    d = _as_date(m) + timedelta(days=days)
    if m.group(2) == "-":
        new = d.isoformat()
    else:
        new = f"{d.year}{m.group(2)}{d.month:02d}{m.group(4)}{d.day:02d}{m.group(6)}" if m.group(2) in "/." else \
            f"{d.year}年{d.month}月{d.day}日"
    return text[:m.start()] + new + text[m.end():]


def _tokens(text: str) -> list[str]:
    return [t.strip() for t in _SPLIT.split(text or "") if t.strip()]


def _hit(token: str, item: str) -> bool:
    if token == item:
        return True
    if not token.startswith(item):
        return False
    ch = token[len(item)]
    return not (ch.isascii() and ch.isalnum())


def apply_deliverables(text: str, d: dict) -> tuple[str, list[str], list[str], list[str]]:
    """交付件清单套上增减：返回 (变更后文本, 实际新增, 实际去掉的原条目, 没找到的去掉项)。"""
    toks = _tokens(text)
    removed, missing = [], []
    for item in d.get("remove", []):
        hit = [t for t in toks if _hit(t, item)]
        if not hit:
            missing.append(item)
        removed += [t for t in hit if t not in removed]
    keep = [t for t in toks if t not in removed]
    added = [x for x in d.get("add", []) if x not in keep]
    return "、".join([*keep, *added]), added, removed, missing


# ---- 对照合同基线 ----

def _baseline_values(db: Session, p: Project) -> tuple[bool, dict[str, str]]:
    from . import gate0
    g = gate0.state(db, p)
    snap = (g or {}).get("baseline") or {}
    if not snap:
        return False, {}
    out: dict[str, str] = {}
    for key in (PERIOD_KEY, DELIV_KEY):
        rev = snap.get(key)
        if rev is None:
            continue
        r = db.scalar(select(ProjectFactRevision).where(ProjectFactRevision.project_id == p.id,
                                                        ProjectFactRevision.key == key, ProjectFactRevision.revision == rev))
        out[key] = (r.value or "") if r is not None else ""
    return True, out


def _current(db: Session, p: Project, key: str) -> str:
    f = facts.field_of(p, key)
    return facts._current_value(db, p, f) if f is not None else ""


def _plan(db: Session, p: Project, o: ChangeOrder) -> list[dict[str, Any]]:
    """本条影响落到哪些全景字段：[{key, label, current, after, ...}]。"""
    out = []
    days, d = duration(o), delta(o)
    cur = _current(db, p, PERIOD_KEY) if facts.field_of(p, PERIOD_KEY) is not None else ""
    if days and cur:                                # 合同没写起止日的不臆造
        out.append({"key": PERIOD_KEY, "current": cur, "after": shift_end(cur, days), "duration_days": days})
    if (d["add"] or d["remove"]) and facts.field_of(p, DELIV_KEY) is not None:
        cur = _current(db, p, DELIV_KEY)
        after, added, removed, missing = apply_deliverables(cur, d)
        out.append({"key": DELIV_KEY, "current": cur, "after": after, "add": added, "remove": removed,
                    "missing": missing})
    for x in out:
        f = facts.field_of(p, x["key"])
        x["label"] = f.label if f else x["key"]
    return out


def impact(db: Session, p: Project, o: ChangeOrder) -> dict[str, Any]:
    """GET /api/projects/{code}/changes/{id}/impact：对照关口 0 锁定的合同要点基线显示差异。"""
    from . import requirements
    locked, base = _baseline_values(db, p)
    rows = []
    for x in _plan(db, p, o):
        b = base.get(x["key"], x["current"]) if locked else x["current"]
        rows.append({**x, "baseline": b, "changed": x["after"] != b})
    if o.status == "effective":                     # 已接受：全景已是变更后，按回写时的值展示
        for x in rows:
            x["after"] = x["current"]
            x["changed"] = x["after"] != x["baseline"]
    span = contract_duration(base.get(PERIOD_KEY) or _current(db, p, PERIOD_KEY))
    if not rows:
        text = "不影响合同工期与交付件"
    else:
        parts = []
        if duration(o):
            parts.append(f"工期 {duration(o):+d} 天" + (f"（合同 {span} 天）" if span else ""))
        d = delta(o)
        if d["add"]:
            parts.append(f"新增交付件 {len(d['add'])} 项")
        if d["remove"]:
            parts.append(f"去掉交付件 {len(d['remove'])} 项")
        text = "、".join(parts)
    return {"id": o.id, "reg_code": f"BG-{o.id:02d}", "status": o.status, "locked": locked,
            "baseline_version": requirements.baseline(db, p), "contract_duration": span, "rows": rows,
            "conclusion": text}


def writeback(db: Session, user: User, p: Project, o: ChangeOrder) -> list[str]:
    """接受时回写全景（调用方同一事务内提交）；返回改了的字段键。"""
    changed = []
    ref = f"BG-{o.id:02d}"
    got = facts.rows(db, p)
    for x in _plan(db, p, o):
        if x["after"] == x["current"]:
            continue
        f = facts.field_of(p, x["key"])
        row = got.get(x["key"])
        row = facts._write(db, user, p, f, row, x["after"], "confirmed", "change", ref,
                           row.active if row is not None else True)
        changed.append(x["key"])
    return changed


def record(db: Session, user: User, p: Project, o: ChangeOrder, keys: list[str]) -> None:
    revs = facts.current_revisions(db, p)
    audit.record(db, actor=user.username, action="change_order.writeback", result="allowed", project_code=p.code,
                 change_order=o.id, keys=keys, revisions={k: revs.get(k) for k in keys}, baseline=o.baseline)
