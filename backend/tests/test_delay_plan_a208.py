"""A208（issue #1495）：延期调整计划“整体顺延 / 压缩后续”两方案由程序计算，不调模型。

虚拟项目 BANK-A；日期均为 2026～2027 年，节假日由调用方传入日历。
"""
from __future__ import annotations

import ast
from datetime import date
from pathlib import Path

from app.project import delay_plan as dp

D = date

SEGS = [
    dp.Segment("survey", "调研", D(2026, 12, 7), D(2026, 12, 18)),          # 10 个工作日
    dp.Segment("analysis", "分析", D(2026, 12, 21), D(2027, 1, 1)),         # 10 个工作日
    dp.Segment("review", "评审", D(2027, 1, 4), D(2027, 1, 8), gate=True),  # 5 个工作日，关口
    dp.Segment("delivery", "交付", D(2027, 1, 11), D(2027, 1, 22)),         # 10 个工作日
]
ITEMS = [
    dp.Item("m1", "meeting", "survey", D(2026, 12, 10), name="启动会", preread_days=2, staff=("张工",)),
    dp.Item("m2", "meeting", "analysis", D(2026, 12, 30), name="分析碰头会", preread_days=3, staff=("张工",)),
    dp.Item("m3", "meeting", "delivery", D(2027, 1, 14), name="汇报会", preread_days=3, staff=("李工",)),
    dp.Item("d1", "deliverable", "analysis", D(2027, 1, 1), name="差距分析报告"),
    dp.Item("g1", "milestone", "review", D(2027, 1, 8), name="方案验收"),
    dp.Item("p1", "payment", "delivery", D(2027, 1, 22), name="尾款节点"),
    dp.Item("l1", "ledger", "survey", D(2026, 12, 16), name="资料台账截止"),
    dp.Item("t1", "task", "analysis", D(2026, 12, 23), name="访谈纪要整理"),
]
CAL = dp.Calendar()


def _seg(plan: dict, key: str) -> dict:
    return next(s for s in plan["segments"] if s["key"] == key)


def _item(plan: dict, key: str) -> dict:
    return next(i for i in plan["items"] if i["key"] == key)


def test_workday_helpers_respect_holidays_and_makeup_days() -> None:
    cal = dp.Calendar(holidays=frozenset({D(2026, 10, 1), D(2026, 10, 2)}), workdays=frozenset({D(2026, 10, 10)}))
    assert not cal.is_workday(D(2026, 10, 1))
    assert cal.is_workday(D(2026, 10, 10))          # 周六调休上班
    assert not cal.is_workday(D(2026, 10, 11))      # 周日
    assert cal.add(D(2026, 9, 30), 1) == D(2026, 10, 5)
    assert cal.count(D(2026, 10, 5), D(2026, 10, 11)) == 6


def test_postpone_shifts_everything_from_origin_by_workdays() -> None:
    plans = dp.compute(SEGS, ITEMS, origin=D(2026, 12, 14), days=3, contract_end=D(2027, 1, 22), calendar=CAL)
    p = plans["postpone"]
    assert p["label"] == "整体顺延"
    assert _seg(p, "survey")["new_start"] == "2026-12-07"          # 起点前不动
    assert _seg(p, "survey")["new_end"] == "2026-12-23"
    assert _seg(p, "delivery")["new_end"] == "2027-01-27"          # 跨周末顺延 3 个工作日
    assert _item(p, "m1")["moved"] is False
    assert _item(p, "l1")["new"] == "2026-12-21"
    m2 = _item(p, "m2")
    assert m2["new"] == "2027-01-04" and m2["material_cutoff"] == "2026-12-30"
    assert p["end"] == "2027-01-27"
    assert p["over_contract"] is True and p["contract_slip_workdays"] == 3
    assert {x["key"] for x in p["milestones"]} == {"g1", "p1"}
    assert {x["key"] for x in p["deliverables"]} == {"d1"}
    assert p["counts"] == {"meeting": 2, "material": 2, "ledger": 1, "task": 1}


def test_postpone_across_holidays() -> None:
    cal = dp.Calendar(holidays=frozenset({D(2027, 1, 1), D(2027, 1, 25), D(2027, 1, 26)}))
    plans = dp.compute(SEGS, ITEMS, origin=D(2027, 1, 18), days=2, contract_end=D(2027, 2, 26), calendar=cal)
    p = plans["postpone"]
    assert _seg(p, "delivery")["new_end"] == "2027-01-28"         # 25、26 日放假，顺延跳过
    assert _item(p, "p1")["new"] == "2027-01-28"
    assert p["over_contract"] is False and p["contract_slip_workdays"] == 0


def test_compress_keeps_end_date_and_gate_duration() -> None:
    plans = dp.compute(SEGS, ITEMS, origin=D(2026, 12, 14), days=3, contract_end=D(2027, 1, 22), calendar=CAL)
    c = plans["compress"]
    assert c["label"] == "压缩后续"
    assert _seg(c, "survey")["new_end"] == "2026-12-23"
    assert c["end"] == "2027-01-22" and c["over_contract"] is False and c["remaining_slip_workdays"] == 0
    review = _seg(c, "review")
    assert review["new_workdays"] == review["old_workdays"] == 5   # 关口不可压缩
    assert review["compressed"] is False
    cut = sum(s["old_workdays"] - s["new_workdays"] for s in c["segments"] if s["key"] in {"analysis", "delivery"})
    assert cut == 3
    assert _seg(c, "delivery")["new_end"] == "2027-01-22"
    assert _item(c, "p1")["new"] == "2027-01-22"                   # 段末节点仍在段末
    assert _item(c, "g1")["new"] == _seg(c, "review")["new_end"]
    for s in c["segments"]:                                         # 段与段不重叠
        assert s["new_start"] <= s["new_end"]
    order = [_seg(c, k) for k in ("survey", "analysis", "review", "delivery")]
    assert all(a["new_end"] < b["new_start"] for a, b in zip(order, order[1:]))


def test_compress_flags_short_preread() -> None:
    items = [*ITEMS, dp.Item("m4", "meeting", "delivery", D(2027, 1, 15), name="周例会", preread_days=4, staff=("王工",))]
    plans = dp.compute(SEGS, items, origin=D(2026, 12, 14), days=6, contract_end=D(2027, 1, 22), calendar=CAL)
    c = plans["compress"]
    assert "m4" in {w["key"] for w in c["preread_short"]}
    assert all(w["available"] < w["rule"] for w in c["preread_short"])
    assert plans["postpone"]["preread_short"] == []                # 顺延只平移，不压预读期


def test_compress_cannot_cut_gates_so_end_slips() -> None:
    segs = [
        dp.Segment("survey", "调研", D(2026, 12, 7), D(2026, 12, 18)),
        dp.Segment("review", "评审", D(2026, 12, 21), D(2026, 12, 25), gate=True),
        dp.Segment("accept", "验收", D(2026, 12, 28), D(2027, 1, 1), gate=True),
    ]
    plans = dp.compute(segs, [], origin=D(2026, 12, 14), days=2, contract_end=D(2027, 1, 1), calendar=CAL)
    c = plans["compress"]
    assert c["remaining_slip_workdays"] == 2
    assert c["end"] == "2027-01-05" and c["over_contract"] is True
    assert all(s["new_workdays"] == s["old_workdays"] for s in c["segments"] if s["key"] != "survey")


def test_compress_respects_min_ratio() -> None:
    plans = dp.compute(SEGS, ITEMS, origin=D(2026, 12, 14), days=15, contract_end=D(2027, 1, 22), calendar=CAL)
    c = plans["compress"]
    for k in ("analysis", "delivery"):                              # 压缩后不少于原工期一半
        assert _seg(c, k)["new_workdays"] >= 5
    assert c["remaining_slip_workdays"] == 5


def test_staff_conflict_reported() -> None:
    items = [
        dp.Item("a", "meeting", "survey", D(2026, 12, 15), name="访谈甲", staff=("张工",)),
        dp.Item("b", "meeting", "survey", D(2026, 12, 18), name="访谈乙", staff=("张工",)),
    ]
    # 起点 12-16 顺延 1 个工作日：甲（15 日）不动，乙 18 日 → 21 日，丙 21 日 → 22 日，互不冲突；
    # 张工 21 日不可用时，挪过去的乙报人员冲突。
    items.append(dp.Item("c", "meeting", "analysis", D(2026, 12, 21), name="分析会", staff=("张工", "李工")))
    plans = dp.compute(SEGS, items, origin=D(2026, 12, 16), days=1, contract_end=D(2027, 3, 1), calendar=CAL)
    p = plans["postpone"]
    assert p["staff_conflicts"] == []                               # 乙→21 日，丙→22 日
    busy = {"张工": frozenset({D(2026, 12, 21)})}
    plans = dp.compute(SEGS, items, origin=D(2026, 12, 16), days=1, contract_end=D(2027, 3, 1), calendar=CAL, busy=busy)
    conflicts = plans["postpone"]["staff_conflicts"]
    assert conflicts == [{"staff": "张工", "date": "2026-12-21", "items": ["b"], "unavailable": True}]


def test_invalid_input_rejected() -> None:
    for kwargs in ({"days": 0}, {"days": -1}):
        try:
            dp.compute(SEGS, ITEMS, origin=D(2026, 12, 14), contract_end=D(2027, 1, 22), calendar=CAL, **kwargs)
        except ValueError:
            continue
        raise AssertionError("应拒绝")
    try:
        dp.compute(SEGS, [dp.Item("x", "task", "nope", D(2026, 12, 8))], origin=D(2026, 12, 14), days=1,
                   contract_end=D(2027, 1, 22), calendar=CAL)
    except ValueError:
        pass
    else:
        raise AssertionError("未知段应拒绝")


def test_no_model_call() -> None:
    src = Path(dp.__file__).read_text(encoding="utf-8")
    mods = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.ImportFrom):
            mods.add(node.module or "")
            mods.update(a.name for a in node.names)
        elif isinstance(node, ast.Import):
            mods.update(a.name for a in node.names)
    assert not mods & {"gateway", "call", "runtime", "agents", "services", "jobs"}
