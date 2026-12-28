"""六期 A217（issue #1504）：驾驶舱 › 进度泳道 › 调整计划四步向导。

《调研与数据同步优化方案》第五节：计划层延期唯一入口，四步——选原因和起点 → 两个方案 → 影响预览 → 确认。
1. 两方案（整体顺延 / 压缩后续）由 app/project/delay_plan.compute 算（A208，#1495），不调模型。
   段取主计划（pm_line.plan）各阶段里程碑的计划日；节点取客户会议（client_meetings）、
   主计划里的验收 / 付款 / 交付件里程碑、资料台账承诺日（material_receipts.due_on）、客户侧任务（client_side_tasks）。
2. 影响预览：会议 n 场、材料截止 n 项、台账截止 n 项、任务 n 项、验收与付款节点是否移动、是否超合同工期。
3. 确认（项目经理）：两种情况都改当前计划并级联——会议改期（client_meeting_plans）、台账承诺日随段顺延
   （已逾期的不动，保留逾期记录）、客户侧任务周随动；基线（主计划计划日）不动，泳道显示基线虚影。
   超合同工期另自动登记一条“时间”类变更并出客户确认文本，客户确认后在变更登记册升基线版本。
   已改期的会议出新版通知文本（只出文本，不发送）。
4. 计划版本：每次确认记一个 plan_versions（summary 为固定格式，可回放出当前各段起止）；同一调整重复确认幂等。
审计 plan.adjust 只记方案、原因类别、天数、计数，不记原文。
"""
from __future__ import annotations

import math
import re
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import clock
from ..core import audit
from ..core.db import utcnow
from ..core.permissions import PROJECT_MANAGER, membership
from ..models import ClientMeetingPlan, ClientSideTask, MaterialReceipt, PlanVersion, Project, User
from . import client_meetings, delay_plan, materials, plan_mandays
from .plan_mandays import PlanError

REASONS = {"client": "客户原因", "ours": "我方原因", "scope": "范围变化", "force": "不可抗力"}
CHOICES = delay_plan.LABELS
PREREAD_WORKDAYS = 5          # 会前材料截止 = 会议日 − 5 个工作日（预读一周）
MAX_DAYS = 60                 # 一次最多顺延 60 个工作日
OVERDUE_WARN = 3              # 关键资料逾期 3 天以上出“可能延期”预警
ACTION = "plan.adjust"
_SUMMARY = re.compile(r"^(整体顺延|压缩后续)｜(\S+)｜起点 (\d{4}-\d{2}-\d{2})｜顺延 (\d+) 个工作日$")
CAL = delay_plan.Calendar()


def _kind(what: str) -> str:
    if "付款" in what or "开票" in what:
        return "payment"
    if "验收" in what or "签回" in what or "客户确认" in what:
        return "milestone"
    return "deliverable"


def baseline(db: Session, p: Project) -> list[delay_plan.Segment]:
    """主计划各阶段的计划起止（基线）：阶段结束 = 该阶段最后一个里程碑的计划日，开始 = 上一段结束次日。"""
    from . import pm_line

    pl = pm_line.plan(db, p)
    ms = [m for m in pl["milestones"] if m["planned"]]
    if not ms:
        return []
    ends: dict[str, date] = {}
    for m in ms:
        st = m["stage"] or "计划"
        d = date.fromisoformat(m["planned"])
        ends[st] = max(ends.get(st, d), d)
    first = date.fromisoformat(pl["start"]) if pl["start"] else min(ends.values())
    segs: list[delay_plan.Segment] = []
    for st, end in ends.items():
        if segs and end <= segs[-1].end:
            continue
        start = segs[-1].end + timedelta(days=1) if segs else min(first, end)
        segs.append(delay_plan.Segment(f"s{len(segs) + 1}", st, start, end))
    return segs


def _wizard_versions(db: Session, p: Project) -> list[tuple[PlanVersion, re.Match[str]]]:
    rows = db.scalars(select(PlanVersion).where(PlanVersion.project_id == p.id).order_by(PlanVersion.version)).all()
    return [(v, m) for v in rows if (m := _SUMMARY.match(v.summary or ""))]


def current(db: Session, p: Project) -> list[delay_plan.Segment]:
    """当前计划：基线按历次向导确认的方案依次回放。"""
    segs = baseline(db, p)
    for _, m in _wizard_versions(db, p):
        name = next(k for k, v in CHOICES.items() if v == m.group(1))
        plan = delay_plan.compute(segs, [], origin=date.fromisoformat(m.group(3)), days=int(m.group(4)),
                                  contract_end=segs[-1].end, calendar=CAL)[name]
        segs = [delay_plan.Segment(s.key, s.name, date.fromisoformat(r["new_start"]), date.fromisoformat(r["new_end"]),
                                   s.gate) for s, r in zip(segs, plan["segments"])]
    return segs


def _seg_of(segs: list[delay_plan.Segment], d: date) -> str:
    key = segs[0].key
    for s in segs:
        if s.start <= d:
            key = s.key
    return key


def _items(db: Session, p: Project, segs: list[delay_plan.Segment], today: date
           ) -> tuple[list[delay_plan.Item], list[dict[str, Any]]]:
    """(参与计算的节点, 已逾期保留的台账项)。"""
    from . import pm_line

    out: list[delay_plan.Item] = []
    for m in client_meetings.live(db, p):
        if m["date"]:
            d = date.fromisoformat(m["date"])
            out.append(delay_plan.Item(f"meeting:{m['name']}", "meeting", _seg_of(segs, d), d, name=m["name"],
                                       preread_days=PREREAD_WORKDAYS))
    for i, m in enumerate(pm_line.plan(db, p)["milestones"]):
        if m["planned"] and not pm_line.meeting_name(m["what"]):
            d = date.fromisoformat(m["predicted"] or m["planned"])
            out.append(delay_plan.Item(f"ms:{i}", _kind(m["what"]), _seg_of(segs, d), d, name=m["what"][:40]))
    kept: list[dict[str, Any]] = []
    for x in materials.ledger(db, p, today)["items"]:
        if not x["due_on"] or x["status"] not in materials.CHASE_OPEN:
            continue
        d = date.fromisoformat(x["due_on"])
        if x["overdue"]:
            kept.append({"key": f"ledger:{x['code']}", "name": x["name"], "due_on": x["due_on"],
                         "overdue_days": (today - d).days})
            continue
        out.append(delay_plan.Item(f"ledger:{x['code']}", "ledger", _seg_of(segs, d), d, name=x["name"]))
    for t in db.scalars(select(ClientSideTask).where(ClientSideTask.project_id == p.id)):
        out.append(delay_plan.Item(f"task:{t.id}", "task", _seg_of(segs, t.week), t.week, name=t.label))
    return out, kept


def _contract_end(db: Session, p: Project, segs: list[delay_plan.Segment]) -> date:
    return plan_mandays._contract_end(db, p) or max(s.end for s in segs)


def _check(reason: str, days: int) -> None:
    if reason not in REASONS:
        raise PlanError(422, "原因只能是" + "、".join(REASONS.values()))
    if not 1 <= days <= MAX_DAYS:
        raise PlanError(422, f"顺延天数为 1～{MAX_DAYS} 个工作日")


def _impact(plan: dict[str, Any]) -> dict[str, Any]:
    c = plan["counts"]
    return {"meetings": c["meeting"], "materials": c["material"], "ledger": c["ledger"], "tasks": c["task"],
            "acceptance_moved": any(r["kind"] == "milestone" for r in plan["milestones"]),
            "payment_moved": any(r["kind"] == "payment" for r in plan["milestones"]),
            "over_contract": plan["over_contract"], "contract_slip_workdays": plan["contract_slip_workdays"],
            "preread_short": len(plan["preread_short"]), "end": plan["end"]}


def preview(db: Session, p: Project, reason: str, origin: date, days: int, today: date | None = None) -> dict[str, Any]:
    _check(reason, days)
    today = today or clock.today()
    segs = current(db, p)
    if not segs:
        raise PlanError(409, "主计划还没有带日期的里程碑，先在交付设置里排好计划")
    items, kept = _items(db, p, segs, today)
    end = _contract_end(db, p, segs)
    plans = delay_plan.compute(segs, items, origin=origin, days=days, contract_end=end, calendar=CAL)
    for v in plans.values():
        v["impact"] = _impact(v)
    rec = "compress" if not plans["compress"]["over_contract"] and plans["postpone"]["over_contract"] else (
        "compress" if plans["compress"]["remaining_slip_workdays"] == 0 else "postpone")
    return {"reason": reason, "reason_label": REASONS[reason], "origin": origin.isoformat(), "days": days,
            "contract_end": end.isoformat(), "plans": plans, "recommend": rec, "overdue_kept": kept,
            "version": plan_mandays.current_version(db, p)}


def _summary(choice: str, reason: str, origin: date, days: int) -> str:
    return f"{CHOICES[choice]}｜{REASONS[reason]}｜起点 {origin.isoformat()}｜顺延 {days} 个工作日"


def _notice(p: Project, row: dict[str, Any], ver: int) -> str:
    cut = f"，会前材料请于 {row['material_cutoff']} 前提供" if row.get("material_cutoff") else ""
    return (f"【日程变更通知 · 计划 v{ver}】{p.code} 项目“{row['name']}”由 {row['old']} 改为 {row['new']}{cut}。"
            "原通知作废，以本版为准。")


def _client_text(p: Project, plan: dict[str, Any], reason: str, contract_end: str) -> str:
    ms = "、".join(f"{r['name']}（{r['old']} → {r['new']}）" for r in plan["milestones"]) or "无"
    return (f"【计划调整客户确认】{p.code} 项目因{REASONS[reason]}需{plan['label']}，"
            f"预计完成日 {plan['end']}，超出合同工期 {contract_end} 共 {plan['contract_slip_workdays']} 个工作日。"
            f"受影响的验收与付款节点：{ms}。请贵方确认；确认后按变更登记更新基线计划。")


def _cascade(db: Session, user: User, p: Project, plan: dict[str, Any]) -> None:
    moved = [r for r in plan["items"] if r["moved"]]
    meets = {r["key"].split(":", 1)[1]: r for r in moved if r["kind"] == "meeting"}
    if meets:
        rows = {m.name: m for m in db.scalars(select(ClientMeetingPlan).where(
            ClientMeetingPlan.project_id == p.id, ClientMeetingPlan.name.in_(list(meets))))}
        for name, r in meets.items():
            row = rows.get(name)
            if row is None:
                row = ClientMeetingPlan(project_id=p.id, name=name, arrangement="", merged_into="",
                                        updated_by=user.username)
                db.add(row)
            row.on_date, row.reason = date.fromisoformat(r["new"]), f"调整计划：{plan['label']}"
            row.updated_by, row.updated_at = user.username, utcnow()
    ledger = {r["key"].split(":", 1)[1]: r for r in moved if r["kind"] == "ledger"}
    if ledger:
        for rec in db.scalars(select(MaterialReceipt).where(MaterialReceipt.project_id == p.id,
                                                            MaterialReceipt.item_code.in_(list(ledger)))):
            rec.due_on, rec.updated_by = date.fromisoformat(ledger[rec.item_code]["new"]), user.username
    tasks = {int(r["key"].split(":", 1)[1]): r for r in moved if r["kind"] == "task"}
    if tasks:
        for t in db.scalars(select(ClientSideTask).where(ClientSideTask.project_id == p.id,
                                                         ClientSideTask.id.in_(list(tasks)))):
            d = date.fromisoformat(tasks[t.id]["new"])
            t.week, t.updated_at = d - timedelta(days=d.weekday()), utcnow()


def confirm(db: Session, user: User, p: Project, reason: str, origin: date, days: int, choice: str,
            today: date | None = None) -> dict[str, Any]:
    if choice not in CHOICES:
        raise PlanError(422, "方案只能是整体顺延或压缩后续")
    _check(reason, days)
    plan_mandays._need_manager(db, p, user, ACTION)
    summary = _summary(choice, reason, origin, days)
    last = db.scalars(select(PlanVersion).where(PlanVersion.project_id == p.id).order_by(
        PlanVersion.version.desc())).first()
    if last is not None and last.summary == summary:                       # 重复确认：幂等
        return {"repeat": True, "version": plan_mandays.version_out(last), "notices": [], "client_text": ""}
    pv = preview(db, p, reason, origin, days, today)
    plan = pv["plans"][choice]
    ver = plan_mandays.current_version(db, p) + 1
    old_end = max(date.fromisoformat(s["old_end"]) for s in plan["segments"])
    end_shift = max((date.fromisoformat(plan["end"]) - old_end).days, 0)
    co_id, client_text = None, ""
    if plan["over_contract"]:
        from . import requirements
        co = requirements.register(db, user, p, f"计划调整超合同工期：{plan['label']}，{REASONS[reason]}，"
                                   f"顺延 {days} 个工作日", "time", origin=f"调整计划 v{ver}",
                                   weeks=min(math.ceil(plan["contract_slip_workdays"] / 5), requirements.MAX_WEEKS))
        co_id = co.id
        client_text = _client_text(p, plan, reason, pv["contract_end"])
    _cascade(db, user, p, plan)
    meetings = [r for r in plan["items"] if r["moved"] and r["kind"] == "meeting"]
    v = PlanVersion(project_id=p.id, version=ver, summary=summary, shift_days=days, end_shift_days=end_shift,
                    client_meeting=bool(meetings), over_contract=plan["over_contract"], change_order_id=co_id,
                    created_by=user.username)
    db.add(v)
    db.flush()
    imp = plan["impact"]
    audit.record(db, actor=user.username, action=ACTION, result="allowed", project_code=p.code, version=ver,
                 choice=choice, reason=reason, shift_days=days, end_shift_days=end_shift,
                 over_contract=plan["over_contract"], change_order=co_id, meetings=imp["meetings"],
                 ledger=imp["ledger"], tasks=imp["tasks"])
    db.commit()
    db.refresh(v)
    return {"repeat": False, "version": plan_mandays.version_out(v), "impact": imp,
            "notices": [_notice(p, r, ver) for r in meetings], "client_text": client_text,
            "overdue_kept": pv["overdue_kept"]}


def warning(db: Session, p: Project, today: date) -> dict[str, Any] | None:
    """“可能延期”预警：关键资料逾期 3 天以上（回收曲线落后计划 20% 的口径待回收曲线上线后接入）。"""
    late = [x for x in materials.ledger(db, p, today)["items"]
            if x["overdue"] and x["required"] and (today - date.fromisoformat(x["due_on"])).days >= OVERDUE_WARN]
    if not late:
        return None
    return {"text": f"关键资料逾期 {OVERDUE_WARN} 天以上 {len(late)} 项，可能延期", "reason": "client",
            "origin": today.isoformat()}


def _seg_out(segs: list[delay_plan.Segment]) -> list[dict[str, str]]:
    return [{"key": s.key, "name": s.name, "start": s.start.isoformat(), "end": s.end.isoformat()} for s in segs]


# issue #2001（60-v10 驾驶舱进度泳道）：节点状态（node_states，按当前用户）→ 泳道 5 态
LANE = ("mine", "client", "done", "wait", "draft")
_LANE_OF = {"done": "done", "client": "client", "drafting": "draft", "blocked": "wait", "review": "wait"}
_LANE_WORD = {"mine": "待你处理", "client": "等客户", "draft": "起草中"}


def _sub_state(step: dict[str, Any]) -> str:
    return "mine" if step["mine"] else _LANE_OF.get(step["state"], "wait")


def _seg_state(subs: list[dict[str, Any]], i: int | None, phase: int) -> str:
    """段状态：有要你做的 → mine；否则等客户 → client；全定稿 → done；有起草中 → draft；其余等待。没有子工序按阶段。"""
    sts = {s["state"] for s in subs}
    for k in ("mine", "client"):
        if k in sts:
            return k
    if sts:
        return "done" if sts == {"done"} else "draft" if "draft" in sts else "wait"
    if i is None:
        return "wait"
    return "done" if i < phase else "draft" if i == phase else "wait"


def _lanes(db: Session, user: User, p: Project, segs: list[delay_plan.Segment]
           ) -> tuple[list[dict[str, Any]], str]:
    """当前计划各段补 state 与 subs（子工序：名称、状态、跳转），另出一句泳道结论。

    节点挂段：节点所在阶段（node_states.GATE，立项算启动）落到阶段序号不小于它的第一段，都没有落最后一段；
    段名认不出阶段的不挂节点。子工序没有单独日期，前端画父段区间。只给名称、状态和计数，不含正文。
    """
    from . import node_states, stages

    ns = node_states.build(db, p, user)
    idx = [stages.phase_index(s.name) for s in segs]
    known = [(k, i) for k, i in enumerate(idx) if i is not None]
    subs: list[list[dict[str, Any]]] = [[] for _ in segs]
    counts: list[dict[str, int]] = [{} for _ in segs]
    for n in ns["nodes"]:
        if not known:
            break
        gate = max(node_states.GATE.get(n["id"], 0), 0)
        k = next((k for k, i in known if i >= gate), known[-1][0])
        for st in n["steps"]:
            lane = _sub_state(st)
            subs[k].append({"name": st["label"], "state": lane, "node": n["name"],
                            "to": f"/project/{p.code}/{st['seg']}"})
            c = counts[k]
            c["mine"] = c.get("mine", 0) + st["mine"]
            c["client"] = c.get("client", 0) + st["client"]
    out = []
    for k, s in enumerate(segs):
        out.append({"key": s.key, "name": s.name, "start": s.start.isoformat(), "end": s.end.isoformat(),
                    "state": _seg_state(subs[k], idx[k], p.phase), "subs": subs[k]})
    return out, _chartnote(out, counts)


def _chartnote(lanes: list[dict[str, Any]], counts: list[dict[str, int]]) -> str:
    """泳道结论（程序生成，前端加“结论：”前缀）：要你做的段 → 等客户的段 → 都没有时说明下一段。"""
    parts = []
    for key in ("mine", "client"):
        for ln, c in zip(lanes, counts):
            if ln["state"] == key:
                names = "、".join(s["name"] for s in ln["subs"] if s["state"] == key)
                n = c.get(key, 0)
                parts.append(f"{ln['name']}{names and '（' + names + '）'}{_LANE_WORD[key]}" + (f" {n} 项" if n else ""))
    if parts:
        return "；".join(parts) + "。点泳道进节点。"
    if lanes and all(ln["state"] == "done" for ln in lanes):
        return "各段均已完成。"
    nxt = next((ln for ln in lanes if ln["state"] != "done"), None)
    return f"暂无要你做的段，{nxt['name']}{_LANE_WORD.get(nxt['state'], '等待前置')}。" if nxt else "暂无要你做的段。"


def state(db: Session, user: User, p: Project, today: date | None = None) -> dict[str, Any]:
    """进度泳道：基线（虚影）与当前计划各段（含段状态与子工序）、泳道结论、可能延期预警、能否调整。"""
    today = today or clock.today()
    m = membership(db, p.id, user.id)
    base = baseline(db, p)
    lanes, note = _lanes(db, user, p, current(db, p)) if base else ([], "")
    return {"baseline": _seg_out(base), "current": lanes, "chartnote": note,
            "today": today.isoformat(), "warning": warning(db, p, today) if base else None,
            "version": plan_mandays.current_version(db, p), "reasons": REASONS, "choices": CHOICES,
            "can_edit": m is not None and m.project_role == PROJECT_MANAGER}
