"""延期调整计划的两个方案（六期 A208，issue #1495；消费方 A217 调整计划四步向导）。

《调研与数据同步优化方案》第五节第 2 步、`docs/Agent规划审视-2026-12-15.md` 建议 4③：
“整体顺延 / 压缩后续”是确定性计算，由程序算，不调用模型；Agent 只按 #1487 口径写超合同时的说明文本。

纯函数，不读库、不落库、不审计；输入由调用方从计划与日历取好：
- 段（Segment）：沿进度泳道依次排列、互不重叠；gate=True 的关口段不可压缩。
- 节点（Item）：会议、交付件、验收 / 付款节点、台账截止、任务，各属一段。
- 日历（Calendar）：周一至周五为工作日，另扣法定节假日、加调休上班日；天数一律按工作日算。

起点 origin 与顺延工作日数 days：起点当天及以后的日期才动。
- 整体顺延：起点及以后的所有日期顺延 days 个工作日。
- 压缩后续：起点所在段（开始不晚于起点的段）同整体顺延；之后的段保持原有段间空档，
  按可压缩余量（非关口段，压缩后不少于原工期的 min_ratio）按比例压缩，尽量保住原完成日；
  压不下的部分记 remaining_slip_workdays，完成日顺延。段内节点按工作日位置等比例落位，段末节点仍在段末。

两方案都给出：每段新起止、每个节点新日期、受影响的里程碑（验收 / 付款）与交付件、
会议材料截止日（= 会议日 − 预读规则工作日）、预读期被压到规则以下的会议、人员冲突、是否超出合同工期。
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Callable

KINDS = ("meeting", "deliverable", "milestone", "payment", "ledger", "task")
MILESTONE_KINDS = ("milestone", "payment")
LABELS = {"postpone": "整体顺延", "compress": "压缩后续"}


@dataclass(frozen=True)
class Calendar:
    holidays: frozenset[date] = frozenset()
    workdays: frozenset[date] = frozenset()  # 调休上班的周末

    def is_workday(self, d: date) -> bool:
        if d in self.workdays:
            return True
        return d.weekday() < 5 and d not in self.holidays

    def add(self, d: date, n: int) -> date:
        """d 之后第 n 个工作日（n=0 时为 d 当天或之后最近的工作日）。"""
        if n == 0:
            while not self.is_workday(d):
                d += timedelta(days=1)
            return d
        while n > 0:
            d += timedelta(days=1)
            if self.is_workday(d):
                n -= 1
        return d

    def sub(self, d: date, n: int) -> date:
        """d 之前第 n 个工作日。"""
        while n > 0:
            d -= timedelta(days=1)
            if self.is_workday(d):
                n -= 1
        return d

    def count(self, a: date, b: date) -> int:
        """[a, b] 闭区间内的工作日数；a > b 时为 0。"""
        n, d = 0, a
        while d <= b:
            n += self.is_workday(d)
            d += timedelta(days=1)
        return n


@dataclass(frozen=True)
class Segment:
    key: str
    name: str
    start: date
    end: date
    gate: bool = False


@dataclass(frozen=True)
class Item:
    key: str
    kind: str
    segment: str
    on: date
    name: str = ""
    preread_days: int = 0
    staff: tuple[str, ...] = field(default_factory=tuple)


def _check(segments: list[Segment], items: list[Item], days: int) -> list[Segment]:
    if days <= 0:
        raise ValueError("顺延工作日数须大于 0")
    if not segments:
        raise ValueError("计划没有段")
    segs = sorted(segments, key=lambda s: (s.start, s.end))
    keys = {s.key for s in segs}
    if len(keys) != len(segs):
        raise ValueError("段编号重复")
    for s in segs:
        if s.start > s.end:
            raise ValueError(f"段“{s.name}”开始晚于结束")
    for a, b in zip(segs, segs[1:]):
        if b.start <= a.end:
            raise ValueError(f"段“{a.name}”与“{b.name}”时间重叠")
    for i in items:
        if i.segment not in keys:
            raise ValueError(f"节点“{i.name or i.key}”所属段不存在")
        if i.kind not in KINDS:
            raise ValueError(f"节点“{i.name or i.key}”类别不认识")
        if i.preread_days < 0:
            raise ValueError("预读工作日数不能为负")
    return segs


def _distribute(slip: int, caps: list[int]) -> list[int]:
    """把 slip 个工作日按可压缩余量比例分到各段（最大余数法），不超过余量。"""
    total = sum(caps)
    take = min(slip, total)
    if take == 0:
        return [0] * len(caps)
    raw = [take * c / total for c in caps]
    cuts = [math.floor(x) for x in raw]
    rest = take - sum(cuts)
    for i in sorted(range(len(caps)), key=lambda i: (-(raw[i] - cuts[i]), i)):
        if rest == 0:
            break
        if cuts[i] < caps[i]:
            cuts[i] += 1
            rest -= 1
    return cuts


def _postpone_maps(segs: list[Segment], origin: date, days: int, cal: Calendar
                   ) -> tuple[dict[str, tuple[date, date]], Callable[[Item], date]]:
    def shift(d: date) -> date:
        return cal.add(d, days) if d >= origin else d

    new = {s.key: (shift(s.start), shift(s.end)) for s in segs}
    return new, lambda i: shift(i.on)


def _compress_maps(segs: list[Segment], origin: date, days: int, cal: Calendar, min_ratio: float
                   ) -> tuple[dict[str, tuple[date, date]], Callable[[Item], date], int]:
    def shift(d: date) -> date:
        return cal.add(d, days) if d >= origin else d

    head = [s for s in segs if s.start <= origin]
    tail = [s for s in segs if s.start > origin]
    new: dict[str, tuple[date, date]] = {s.key: (shift(s.start), shift(s.end)) for s in head}
    if not tail:
        return new, lambda i: shift(i.on), 0
    durs = [max(cal.count(s.start, s.end), 1) for s in tail]
    prevs = [segs[segs.index(s) - 1] if segs.index(s) > 0 else None for s in tail]
    gaps = [cal.count(p.end + timedelta(days=1), s.start - timedelta(days=1)) if p else 0
            for p, s in zip(prevs, tail)]

    def layout(cuts: list[int]) -> list[tuple[date, date]]:
        out: list[tuple[date, date]] = []
        prev_end = new[prevs[0].key][1] if prevs[0] else None
        for k, s in enumerate(tail):
            start = cal.add(prev_end, gaps[k] + 1) if prev_end else cal.add(s.start, 0)
            end = cal.add(start, durs[k] - cuts[k] - 1)
            out.append((start, end))
            prev_end = end
        return out

    naive = layout([0] * len(tail))
    goal = segs[-1].end
    slip = cal.count(goal + timedelta(days=1), naive[-1][1]) if naive[-1][1] > goal else 0
    caps = [0 if s.gate else max(d - max(1, math.ceil(d * min_ratio)), 0) for s, d in zip(tail, durs)]
    cuts = _distribute(slip, caps)
    for s, span in zip(tail, layout(cuts)):
        new[s.key] = span
    by_key = {s.key: (s, d) for s, d in zip(tail, durs)}

    def place(i: Item) -> date:
        if i.segment not in by_key:
            return shift(i.on)
        s, old = by_key[i.segment]
        start, end = new[s.key]
        if i.on > s.end:  # 段后收尾的节点（如段结束后几天的付款）保持与段末的距离
            return cal.add(end, cal.count(s.end + timedelta(days=1), i.on))
        span = cal.count(start, end)
        off = max(cal.count(s.start, i.on) - 1, 0)
        pos = 0 if old <= 1 else int(off * (span - 1) / (old - 1) + 0.5)
        return cal.add(start, pos)

    return new, place, slip - sum(cuts)


def _plan(name: str, segs: list[Segment], items: list[Item], new_segs: dict[str, tuple[date, date]],
          place: Callable[[Item], date], remaining: int, contract_end: date, cal: Calendar,
          busy: dict[str, frozenset[date]]) -> dict[str, Any]:
    seg_of = {s.key: s for s in segs}
    seg_rows = []
    for s in segs:
        ns, ne = new_segs[s.key]
        old_w, new_w = cal.count(s.start, s.end), cal.count(ns, ne)
        seg_rows.append({"key": s.key, "name": s.name, "gate": s.gate,
                         "old_start": s.start.isoformat(), "old_end": s.end.isoformat(),
                         "new_start": ns.isoformat(), "new_end": ne.isoformat(),
                         "old_workdays": old_w, "new_workdays": new_w,
                         "moved": (ns, ne) != (s.start, s.end), "compressed": new_w < old_w})
    rows: list[dict[str, Any]] = []
    newdate: dict[str, date] = {}
    preread_short: list[dict[str, Any]] = []
    for i in items:
        nd = place(i)
        newdate[i.key] = nd
        row: dict[str, Any] = {"key": i.key, "kind": i.kind, "name": i.name, "segment": i.segment,
                               "old": i.on.isoformat(), "new": nd.isoformat(), "moved": nd != i.on}
        if i.kind == "meeting" and i.preread_days:
            row["material_cutoff"] = cal.sub(nd, i.preread_days).isoformat()
            s = seg_of[i.segment]
            old_avail = cal.count(s.start, i.on - timedelta(days=1))
            new_avail = cal.count(new_segs[s.key][0], nd - timedelta(days=1))
            if new_avail < i.preread_days and new_avail < old_avail:
                preread_short.append({"key": i.key, "name": i.name, "rule": i.preread_days,
                                      "available": new_avail})
        rows.append(row)

    by_staff_day: dict[tuple[str, date], list[Item]] = defaultdict(list)
    for i in items:
        if i.kind == "meeting":
            for p in i.staff:
                by_staff_day[(p, newdate[i.key])].append(i)
    conflicts = []
    for (p, d), its in sorted(by_staff_day.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        moved = [i for i in its if newdate[i.key] != i.on]
        if not moved:
            continue
        off = d in busy.get(p, frozenset())
        if len(its) > 1 or off:
            conflicts.append({"staff": p, "date": d.isoformat(), "items": [i.key for i in its], "unavailable": off})

    end = max(e for _, e in new_segs.values())
    moved_items = [r for r in rows if r["moved"]]
    counts = {
        "meeting": sum(r["kind"] == "meeting" for r in moved_items),
        "material": sum("material_cutoff" in r for r in moved_items),
        "ledger": sum(r["kind"] == "ledger" for r in moved_items),
        "task": sum(r["kind"] == "task" for r in moved_items),
    }
    over = end > contract_end
    return {
        "name": name, "label": LABELS[name],
        "segments": seg_rows, "items": rows,
        "milestones": [r for r in moved_items if r["kind"] in MILESTONE_KINDS],
        "deliverables": [r for r in moved_items if r["kind"] == "deliverable"],
        "counts": counts, "preread_short": preread_short, "staff_conflicts": conflicts,
        "end": end.isoformat(), "remaining_slip_workdays": remaining,
        "over_contract": over,
        "contract_slip_workdays": cal.count(contract_end + timedelta(days=1), end) if over else 0,
    }


def compute(segments: list[Segment], items: list[Item], *, origin: date, days: int, contract_end: date,
            calendar: Calendar | None = None, busy: dict[str, frozenset[date]] | None = None,
            min_ratio: float = 0.5) -> dict[str, dict[str, Any]]:
    """算两个方案：{"postpone": 整体顺延, "compress": 压缩后续}。busy：人员不可用日（可选）。"""
    cal = calendar or Calendar()
    segs = _check(segments, items, days)
    busy = busy or {}
    p_new, p_place = _postpone_maps(segs, origin, days, cal)
    postpone = _plan("postpone", segs, items, p_new, p_place, 0, contract_end, cal, busy)
    postpone["remaining_slip_workdays"] = cal.count(segs[-1].end + timedelta(days=1), max(e for _, e in p_new.values()))
    c_new, c_place, remaining = _compress_maps(segs, origin, days, cal, min_ratio)
    compress = _plan("compress", segs, items, c_new, c_place, remaining, contract_end, cal, busy)
    return {"postpone": postpone, "compress": compress}
