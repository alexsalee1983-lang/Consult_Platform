"""⑰ 方案评审回流（六期 A117，`docs/项目交付整体框架.md` v0.3 第 ⑰ 步、示意 36 ⑰ 屏）。

不建表、不迁移：回流借用 A103 的 meetings / meeting_items（kind review，类别 R 评审意见），生命周期同 A103：
建会 → 逐条录入评审意见 → 逐条处理 → 影响预览 → 项目经理确认 → 程序刷新。
- 评审意见（R）：每条写明涉及（target）：方案或制度的章 D5-2 / D6-3 / D7-1、整件 D5 / D6 / D7，或路线图措施 RM:M-01；
  这些只是内部键，界面按 targets() 下拉显示中文名，target_name 与校验提示不出现内部编号（#1197）。
  意见原文过机密级检测，是项目区内容，不进审计；严格保护不回流原文（只记涉及与处理，原文留在客户现场）。
- 处理三选一：accept 接受（章 / 整件 → 已写的章标“需更新”，顾问按意见改；路线图措施 → 写新的起始月与月数，程序重排）；
  change_order 转变更单候选（A73，项目经理在需求页处理）；rework Agent 回改待审（报告与客户沟通 Agent 按意见改该章，
  经 agents/call.py，写入只经 deliverables.write_section，新版本待人审后再签；严格保护不让 Agent 回改）。
- 路线图调整（reschedule）：程序按客户要的起始月重排甘特——阶段按起始月重算；依赖它的措施顺延到不早于它；
  客户要的措施排到了它所依赖措施之前的，列为依赖冲突，确认前必须改；同一责任部门时间重叠的列为资源冲突提示。
  确认后经 deliverables.write_structured 写回 D7 结构化真源（校验、渲染同结构化输出）。
- 确认前影响预览（preview，不落库）；确认只有本项目项目经理；已签署的方案 / 制度先重开（revise.reopen，签署记录只追加）。
- 评审意见处理表（table_rows）：序号、评审意见、涉及、处理、回改与结果、处理人；作为 D5 + D7 合成 Word 的附件
  （plan_d5d7.export_docx 末尾“附件　评审意见处理表”）。
- 设计 → 验收关口（missing / gate）：评审回流已确认、Agent 回改都已结束、方案与制度（D5、D6、D7）全部定稿签字才变绿；
  stages.target 在“设计”段调用（新流程项目或开过方案评审回流的项目才查）。
只写差距分析、符合性初判、整改建议，不出具任何测评、认证结论。审计只记会议编号、项编号、涉及编号、结果、计数和长度。
"""
from __future__ import annotations

import copy
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agents import call, runtime
from ..core import allowed, audit
from ..core.db import SessionLocal, utcnow
from ..core.permissions import membership
from ..models import Deliverable, Job, Meeting, MeetingItem, Project, User
from ..services import gateway, guard, jobs
from . import contract_checks, loops, plan_d5d7, requirements, revise, structured
from . import deliverables as dsvc
from . import meetings as mt

KIND = "review"
CATEGORY = "R"
CODES = ("D5", "D6", "D7")
NAMES = {"D5": "目标方案", "D6": "制度包", "D7": "实施路线图"}   # 与前端 delivNames 一致
RESULTS = {"accept": "接受", "change_order": "转变更单", "rework": "Agent 回改待审"}
SOURCE = "方案评审回流"                       # 变更单来源（≤16 字）、需更新原因
STRICT_TEXT = "（严格保护不回流原文）"
MAX_TEXT = 1000
MAX_OPINIONS = 200
JOB_KIND = "plan.review_rework"
ACTIVE = ("queued", "running")
REWORK_NOTE = "方案评审回流 Agent 回改，待审"
_TARGET = re.compile(r"^(D[567])(?:-(\d{1,3}))?$")
_MEASURE = re.compile(r"^RM:([A-Za-z0-9._-]{1,16})$")
_MOVE = re.compile(r"^(\d{1,2})\+(\d{1,2})$")


class ReviewError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


# ---- 查询 ----

def current(db: Session, project: Project) -> Meeting | None:
    return db.scalar(select(Meeting).where(Meeting.project_id == project.id, Meeting.kind == KIND)
                     .order_by(Meeting.id.desc()).limit(1))


def _require(db: Session, project: Project) -> Meeting:
    m = current(db, project)
    if m is None:
        raise ReviewError(404, "还没有方案评审回流")
    return m


def _deliverable(project: Project, code: str) -> Deliverable | None:
    return next((d for d in project.deliverables if d.code == code), None)


def _measures(db: Session, project: Project) -> list[dict[str, Any]]:
    data = structured.load(db, project.id, "D7") or {}
    return [m for m in data.get("measures") or [] if isinstance(m, dict)]


def measure_titles(db: Session, project: Project) -> dict[str, str]:
    return {str(x.get("id", "")): str(x.get("title") or "") for x in _measures(db, project)}


def target_name(target: str, titles: dict[str, str] | None = None) -> str:
    """涉及的中文名：界面与附件不出现内部编号（#1197）。"""
    if m := _MEASURE.match(target):
        return f"路线图措施“{t}”" if (t := (titles or {}).get(m.group(1))) else "路线图措施"
    if m := _TARGET.match(target):
        name = NAMES.get(m.group(1), "交付件")
        return f"{name}第 {m.group(2)} 章" if m.group(2) else f"{name}整件"
    return target


def targets(db: Session, project: Project) -> list[dict[str, str]]:
    """“涉及”下拉选项：本项目已有的方案、制度、路线图整件与各章，再加路线图措施。value 是内部键，界面只显示 name。"""
    out: list[dict[str, str]] = []
    for c in CODES:
        if (d := _deliverable(project, c)) is None:
            continue
        out.append({"value": c, "name": f"{NAMES[c]}整件", "group": NAMES[c]})
        out += [{"value": f"{c}-{s.seq}", "name": f"{NAMES[c]}第 {s.seq} 章　{s.title}", "group": NAMES[c]}
                for s in sorted(d.sections, key=lambda x: x.seq)]
    out += [{"value": f"RM:{k}", "name": target_name(f"RM:{k}", {k: t}), "group": "路线图措施"}
            for k, t in measure_titles(db, project).items() if _MEASURE.match(f"RM:{k}")]
    return out


def _move(value: str) -> tuple[int, int] | None:
    m = _MOVE.match(value or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def _result_text(i: MeetingItem, plan: dict[str, Any] | None = None) -> str:
    if i.result == "change_order":
        return "转变更单候选，项目经理在需求页处理"
    if i.result == "rework":
        return "Agent 按意见回改该章，新版本待你审后再签"
    if i.result != "accept":
        return ""
    if mv := _MEASURE.match(i.key):
        new = _move(i.value)
        bar = next((b for b in (plan or {}).get("bars", []) if b["id"] == mv.group(1)), None)
        if bar is not None:
            return f"接受，程序重排：第 {bar['start']}～{bar['end']} 月（原第 {bar['before'][0]}～{bar['before'][1]} 月）"
        return f"接受，调到第 {new[0]} 月起 {new[1]} 个月" if new else "接受"
    return f"接受，{target_name(i.key)}已写的章标“需更新”，顾问按意见改"


def item_out(i: MeetingItem, strict: bool = False, titles: dict[str, str] | None = None) -> dict[str, Any]:
    move = _move(i.value) if _MEASURE.match(i.key) else None
    return {"id": i.id, "category": i.category, "target": i.key, "target_name": target_name(i.key, titles),
            "text": STRICT_TEXT if strict else i.suggested, "result": i.result,
            "result_name": RESULTS.get(i.result, ""), "value": "" if move else i.value,
            "start_month": move[0] if move else None, "months": move[1] if move else None,
            "decided_by": i.decided_by, "decided_at": i.decided_at.isoformat() if i.decided_at else None}


def meeting_out(db: Session, project: Project, m: Meeting) -> dict[str, Any]:
    out = mt.meeting_out(db, m, with_items=False)
    titles = measure_titles(db, project)
    out["items"] = [item_out(i, project.tier == "strict", titles) for i in mt.items(db, m)]
    return out


# ---- 建会与录入意见 ----

def open_return(db: Session, user: User, project: Project) -> Meeting:
    m = current(db, project)
    if m is not None and m.status == "open":
        return m
    if not any((d := _deliverable(project, c)) is not None and d.sections for c in ("D5", "D7")):
        raise ReviewError(409, "D5、D7 都还没有大纲，先出方案与路线图再开评审回流")
    m = Meeting(project_id=project.id, kind=KIND, status="open", created_by=user.username)
    db.add(m)
    db.flush()
    audit.record(db, actor=user.username, action="plan.review_open", result="allowed", project_code=project.code,
                 meeting=m.id)
    db.commit()
    return m



def _check_target(db: Session, project: Project, target: str) -> str:
    target = (target or "").strip()
    if mv := _MEASURE.match(target):
        if mv.group(1) not in {str(x.get("id", "")) for x in _measures(db, project)}:
            raise ReviewError(422, "路线图里没有这项措施，请从“涉及”下拉里重新选")
        return target
    tm = _TARGET.match(target.upper())
    if not tm:
        raise ReviewError(422, "请从“涉及”下拉里选目标方案、制度包、实施路线图的整件、某一章或路线图措施")
    d = _deliverable(project, tm.group(1))
    if d is None:
        raise ReviewError(422, f"本项目没有{NAMES[tm.group(1)]}")
    if tm.group(2) and dsvc.get_section(d, int(tm.group(2))) is None:
        raise ReviewError(422, f"{NAMES[tm.group(1)]}没有第 {tm.group(2)} 章，请从“涉及”下拉里重新选")
    return target.upper()


def _blocked(db: Session, user: User, project: Project, m: Meeting, action: str, text: str, **extra: Any) -> None:
    if text and guard.check(text).blocked:
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=project.code,
                     meeting=m.id, reason="guard", **extra)
        db.commit()
        raise ReviewError(422, "文字命中机密级检测，没有保存（勿填口令、密钥、IP 规划、个人信息样本）")


def add_opinion(db: Session, user: User, project: Project, text: str, target: str) -> MeetingItem:
    action = "plan.review_opinion"
    m = _require(db, project)
    if m.status != "open":
        raise ReviewError(409, "这次方案评审回流已确认，不能再加意见")
    target = _check_target(db, project, target)
    strict = project.tier == "strict"
    text = "" if strict else " ".join((text or "").split())      # 严格保护不回流原文：只记涉及与处理
    if not strict and not text:
        raise ReviewError(422, "评审意见不能为空")
    if len(text) > MAX_TEXT:
        raise ReviewError(422, f"评审意见不超过 {MAX_TEXT} 字")
    rows = mt.items(db, m)
    if len(rows) >= MAX_OPINIONS:
        raise ReviewError(422, f"一次评审最多 {MAX_OPINIONS} 条意见")
    _blocked(db, user, project, m, action, text)
    label = f"意见 {len(rows) + 1}" + (STRICT_TEXT if strict else f"：{text}")
    item = MeetingItem(meeting_id=m.id, category=CATEGORY, key=target, label=label[:64], suggested=text,
                       source=SOURCE)
    db.add(item)
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code, meeting=m.id,
                 item=item.id, target=target, length=len(text), strict=strict)
    db.commit()
    db.refresh(item)
    return item


# ---- 逐条处理 ----

def mark(db: Session, user: User, project: Project, iid: int, result: str, value: str = "",
         start_month: int | None = None, months: int | None = None) -> MeetingItem:
    action = "plan.review_mark"
    m = _require(db, project)
    item = db.get(MeetingItem, iid)
    if item is None or item.meeting_id != m.id:
        raise ReviewError(404, "评审意见不存在")
    if m.status != "open":
        raise ReviewError(409, "这次方案评审回流已确认，不能再改")
    if result not in RESULTS:
        raise ReviewError(422, "处理只能是：" + " / ".join(RESULTS.values()))
    value = " ".join((value or "").split())
    measure = _MEASURE.match(item.key)
    if result == "rework":
        if project.tier == "strict":
            raise ReviewError(422, "严格保护项目不让 Agent 回改：原文留在客户现场，按占位符由顾问改")
        if not _TARGET.match(item.key) or "-" not in item.key:
            raise ReviewError(422, "Agent 回改要落到具体某一章；整件意见选“接受”或“转变更单”，路线图措施选“接受”由程序重排")
    if result == "change_order" and not (value or item.suggested):
        raise ReviewError(422, "严格保护转变更单要写去标识后的变更说明")
    if measure and result == "accept":
        cur = next((x for x in _measures(db, project) if str(x.get("id", "")) == measure.group(1)), {})
        months = months or int(cur.get("months") or 1)
        if not start_month or not 1 <= start_month <= structured.HORIZON_MONTHS \
                or not 1 <= months <= structured.HORIZON_MONTHS \
                or start_month + months - 1 > structured.HORIZON_MONTHS:
            raise ReviewError(422, f"路线图调整要写新的起始月（1～{structured.HORIZON_MONTHS}）和月数，结束不超过第 "
                                   f"{structured.HORIZON_MONTHS} 个月")
        value = f"{start_month}+{months}"
    if len(value) > MAX_TEXT:
        raise ReviewError(422, f"说明不超过 {MAX_TEXT} 字")
    _blocked(db, user, project, m, action, value, item=item.id)
    item.result, item.value, item.draft = result, value, False
    item.decided_by, item.decided_at = user.username, utcnow()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code, meeting=m.id,
                 item=item.id, target=item.key, choice=result, length=len(value))
    db.commit()
    db.refresh(item)
    return item


# ---- 路线图重排（程序） ----

def reschedule(measures: list[dict[str, Any]], moves: dict[str, tuple[int, int]]) -> dict[str, Any]:
    """按客户要的起始月重排：依赖方顺延到不早于被依赖方；要调的措施排到所依赖措施之前 → 依赖冲突；
    同一责任部门与被调整措施时间重叠 → 资源冲突提示。返回新措施表、甘特条和冲突。"""
    ms = {str(x.get("id", "")): copy.deepcopy(x) for x in measures}
    before = {k: (int(x.get("start_month") or 1), int(x.get("start_month") or 1) + int(x.get("months") or 1) - 1)
              for k, x in ms.items()}
    changed: set[str] = set()
    for k, (s, n) in moves.items():
        if k in ms:
            ms[k]["start_month"], ms[k]["months"] = s, n
            changed.add(k)
    depends: list[dict[str, Any]] = []
    for _ in range(len(ms) + 1):
        moved = False
        for k, x in ms.items():
            for dep in x.get("depends") or []:
                d = ms.get(str(dep))
                if d is None or int(d["start_month"]) <= int(x["start_month"]):
                    continue
                if k in moves:                                     # 客户要提前的措施早于它依赖的措施：留人定
                    if not any(c["measure"] == k and c["depends_on"] == dep for c in depends):
                        depends.append({"measure": k, "depends_on": str(dep),
                                        "text": f"{k} 调到第 {x['start_month']} 月，早于它依赖的 {dep}"
                                                f"（第 {d['start_month']} 月起），请一并调整 {dep} 或改起始月"})
                    continue
                x["start_month"] = int(d["start_month"])           # 依赖方顺延
                x["months"] = min(int(x.get("months") or 1), structured.HORIZON_MONTHS - x["start_month"] + 1)
                changed.add(k)
                moved = True
        if not moved:
            break
    for k in changed:
        ms[k]["phase"] = plan_d5d7._phase(int(ms[k]["start_month"]))
    end = {k: int(x["start_month"]) + int(x.get("months") or 1) - 1 for k, x in ms.items()}
    resource: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for k in sorted(changed):
        owner = str(ms[k].get("owner", "") or "").strip()
        if not owner or owner in plan_d5d7.PLACEHOLDERS:
            continue
        for o, y in ms.items():
            a, b = sorted((k, o))
            pair = (a, b)
            if o == k or pair in seen or str(y.get("owner", "") or "").strip() != owner:
                continue
            lo, hi = max(int(ms[k]["start_month"]), int(y["start_month"])), min(end[k], end[o])
            if lo <= hi:
                seen.add(pair)
                resource.append({"owner": owner, "measures": list(pair), "months": [lo, hi],
                                 "text": f"{owner}在第 {lo}～{hi} 月同时承担 {pair[0]}、{pair[1]}，请核对人手"})
    bars = sorted(({"id": k, "title": str(x.get("title", "")), "phase": x.get("phase") or plan_d5d7._phase(int(x["start_month"])),
                    "start": int(x["start_month"]), "end": end[k], "owner": str(x.get("owner", "")),
                    "before": list(before[k]), "moved": k in changed} for k, x in ms.items()),
                  key=lambda b: (b["start"], b["id"]))
    return {"measures": list(ms.values()), "bars": bars, "changed": sorted(changed),
            "conflicts": {"depends": depends, "resource": resource}}


def _moves(rows: list[MeetingItem]) -> dict[str, tuple[int, int]]:
    out: dict[str, tuple[int, int]] = {}
    for i in rows:
        if i.result == "accept" and (mv := _MEASURE.match(i.key)) and (x := _move(i.value)):
            out[mv.group(1)] = x
    return out


def _plan(db: Session, project: Project, rows: list[MeetingItem]) -> dict[str, Any] | None:
    moves = _moves(rows)
    return reschedule(_measures(db, project), moves) if moves else None


# ---- 影响预览与确认 ----

def _chapter(target: str) -> tuple[str, int | None] | None:
    tm = _TARGET.match(target)
    return (tm.group(1), int(tm.group(2)) if tm.group(2) else None) if tm else None


def _effects(rows: list[MeetingItem], plan: dict[str, Any] | None,
             titles: dict[str, str] | None = None) -> list[dict]:
    out: list[dict] = []
    for i in rows:
        if i.result == "change_order":
            out.append({"kind": "change_order", "item": i.id, "text": f"{target_name(i.key, titles)}的意见转变更单候选"})
        elif i.result == "rework":
            out.append({"kind": "rework", "item": i.id, "target": i.key,
                        "text": f"{target_name(i.key, titles)}由 Agent 按意见回改，新版本待你审"})
        elif i.result == "accept" and _chapter(i.key):
            out.append({"kind": "stale", "item": i.id, "target": i.key,
                        "text": f"{target_name(i.key, titles)}已写的章标“需更新”，顾问按意见改"})
    if plan is not None:
        out.append({"kind": "roadmap", "changed": plan["changed"],
                    "text": f"路线图程序重排 {len(plan['changed'])} 项措施（{'、'.join(plan['changed'])}），写回 D7"})
        for c in plan["conflicts"]["resource"]:
            out.append({"kind": "resource_conflict", "text": c["text"]})
        for c in plan["conflicts"]["depends"]:
            out.append({"kind": "depends_conflict", "text": c["text"]})
    return out


def preview(db: Session, project: Project) -> dict[str, Any]:
    m = _require(db, project)
    rows = mt.items(db, m)
    plan = _plan(db, project, rows)
    return {"meeting": m.id, "effects": _effects(rows, plan, measure_titles(db, project)),
            "unmarked": sum(1 for i in rows if not i.result), "gantt": plan["bars"] if plan else [],
            "conflicts": plan["conflicts"] if plan else {"depends": [], "resource": []}}


def confirm_blocked(db: Session, project: Project, user: User) -> str | None:
    return allowed.not_manager(db, project, user, "方案评审回流只有本项目项目经理能确认")


def _reopen(db: Session, user: User, project: Project, codes: set[str]) -> int:
    n = 0
    for c in sorted(codes):
        d = _deliverable(project, c)
        if d is not None and d.status == "signed":
            revise.reopen(db, user, project, d)
            n += 1
    return n


def confirm(db: Session, user: User, project: Project) -> dict[str, Any]:
    action = "plan.review_confirm"
    m = _require(db, project)
    if why := confirm_blocked(db, project, user):
        audit.record(db, actor=user.username, action=action, result="denied", project_code=project.code,
                     meeting=m.id, reason="not_manager")
        db.commit()
        raise ReviewError(403, why)
    if m.status != "open":
        raise ReviewError(409, "这次方案评审回流已确认")
    rows = mt.items(db, m)
    if not rows:
        raise ReviewError(409, "还没有录入评审意见；客户没有意见也请录一条“无意见”并选接受")
    unmarked = sum(1 for i in rows if not i.result)
    if unmarked:
        raise ReviewError(409, f"还有 {unmarked} 条评审意见没处理")
    plan = _plan(db, project, rows)
    data: dict[str, Any] = {}
    if plan is not None and plan["conflicts"]["depends"]:
        raise ReviewError(409, "路线图调整有依赖冲突：" + "；".join(c["text"] for c in plan["conflicts"]["depends"]))
    if plan is not None:                                   # 先校验，不通过不动任何东西
        data = {**(structured.load(db, project.id, "D7") or {}), "measures": plan["measures"]}
        r = structured.check("D7", data)
        if r.errors:
            raise ReviewError(409, "路线图重排后校验未通过：" + "；".join(r.errors[:5]))
    effects = _effects(rows, plan)
    touched = {c[0] for e in effects if e["kind"] in ("stale", "rework") and (c := _chapter(e["target"]))}
    if plan is not None:
        touched.add("D7")
    reopened = _reopen(db, user, project, touched)
    stale = orders = 0
    rework: dict[str, dict[int, list[str]]] = {}
    by_id = {i.id: i for i in rows}
    try:
        if plan is not None:
            d7 = _deliverable(project, "D7")
            if d7 is None:
                raise ReviewError(409, "本项目没有 D7，不能写回路线图")
            dsvc.write_structured(db, user, project, d7, data, note=f"{SOURCE}：路线图程序重排")
            db.refresh(d7)
        for e in effects:
            i = by_id.get(e.get("item", 0))
            if e["kind"] == "change_order" and i is not None:
                text = i.value or i.suggested
                dlv = [{"code": d.code, "title": d.title} for d in project.deliverables]
                order = contract_checks.change_order(
                    {"text": text, "deliverables": sorted({*mt._DCODE.findall(text), i.key.split("-")[0]}
                                                          if not _MEASURE.match(i.key) else {"D7"})}, dlv)
                requirements.save_change_orders(db, user, project, [order], SOURCE)
                orders += 1
            elif e["kind"] in ("stale", "rework") and (ch := _chapter(e["target"])):
                stale += loops.on_upstream_change(db, project, SOURCE, [ch])
                if e["kind"] == "rework" and ch[1] is not None and i is not None:
                    rework.setdefault(ch[0], {}).setdefault(ch[1], []).append(
                        f"客户评审意见：{i.suggested}" + (f"（处理要求：{i.value}）" if i.value else ""))
    except dsvc.DeliverableError as e:
        db.rollback()
        raise ReviewError(e.status, str(e.detail)) from e
    m.status, m.confirmed_by, m.confirmed_at = "confirmed", user.username, utcnow()
    job_ids = [jobs.enqueue(db, JOB_KIND, {"project": project.code, "user": user.username, "meeting": m.id,
                                           "deliverable": code, "sections": {str(k): v for k, v in secs.items()}},
                            created_by=user.username, project_code=project.code, max_attempts=1)
               for code, secs in sorted(rework.items())]
    counts = {r: sum(1 for i in rows if i.result == r) for r in RESULTS}
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code, meeting=m.id,
                 stale_sections=stale, change_orders=orders, reopened=reopened,
                 roadmap_changed=len(plan["changed"]) if plan else 0,
                 resource_conflicts=len(plan["conflicts"]["resource"]) if plan else 0, rework_jobs=len(job_ids),
                 **counts)
    db.commit()
    db.refresh(m)
    return {**mt.meeting_out(db, m, with_items=False), "stale_sections": stale, "change_orders": orders,
            "reopened": reopened, "rework_jobs": job_ids, "effects": effects,
            "gantt": plan["bars"] if plan else []}


# ---- 评审意见处理表（方案附件） ----

def table_rows(db: Session, project: Project, m: Meeting | None = None) -> list[list[str]]:
    m = m if m is not None else current(db, project)
    if m is None:
        return []
    rows = mt.items(db, m)
    plan = _plan(db, project, rows) if m.status == "open" else None
    strict = project.tier == "strict"
    titles = measure_titles(db, project)
    out = []
    for n, i in enumerate(rows, 1):
        res = _result_text(i, plan)
        out.append([str(n), STRICT_TEXT if strict else i.suggested, target_name(i.key, titles),
                    RESULTS.get(i.result, "未处理"), res or "—", i.decided_by or "—"])
    return out


TABLE_HEAD = ["序号", "评审意见", "涉及", "处理", "回改与结果", "处理人"]


def table_markdown(rows: list[list[str]]) -> str:
    def cell(s: str) -> str:
        return " ".join(s.split()).replace("|", "\\|") or "—"
    lines = ["| " + " | ".join(TABLE_HEAD) + " |", "|" + "---|" * len(TABLE_HEAD)]
    return "\n".join(lines + ["| " + " | ".join(cell(c) for c in r) + " |" for r in rows])


# ---- 设计 → 验收关口 ----

def _active_jobs(db: Session, project: Project) -> int:
    return sum(1 for j in db.scalars(select(Job).where(Job.kind == JOB_KIND, Job.project_code == project.code,
                                                       Job.status.in_(ACTIVE))))


def applies(db: Session, project: Project) -> bool:
    """新流程项目（有 D5 或 D7）或开过方案评审回流的项目才查。"""
    if current(db, project) is not None:
        return True
    return bool(project.intake) and any(_deliverable(project, c) is not None for c in ("D5", "D7"))


def missing(db: Session, project: Project) -> list[str]:
    out: list[str] = []
    m = current(db, project)
    if m is None:
        out.append("方案评审回流还没开")
    elif m.status == "open":
        n = sum(1 for i in mt.items(db, m) if not i.result)
        out.append(f"评审意见还有 {n} 条没处理" if n else "评审意见处理完待项目经理确认")
    if n := _active_jobs(db, project):
        out.append(f"Agent 回改进行中（{n} 件），新版本待你审")
    unsigned = [c for c in CODES if (d := _deliverable(project, c)) is not None and d.status != "signed"]
    if unsigned:
        out.append(f"方案与制度定稿签字：{'、'.join(unsigned)} 未签署")
    return out


def gate(db: Session, project: Project) -> dict[str, Any]:
    miss = missing(db, project)
    return {"name": "设计 → 验收", "green": not miss, "missing": miss}


# ---- Agent 回改（后台任务） ----

@jobs.handler(JOB_KIND)
def _job(payload: dict, ctx: jobs.JobContext) -> None:
    with SessionLocal() as db:
        project = db.scalar(select(Project).where(Project.code == payload.get("project", "")))
        user = db.scalar(select(User).where(User.username == payload.get("user", "")))
        if project is None or user is None or not user.is_active or membership(db, project.id, user.id) is None:
            raise jobs.JobError("发起人已不是项目成员或项目不存在", retry=False)
        d = dsvc.get_deliverable(db, project, str(payload.get("deliverable", "")))
        if d is None:
            raise jobs.JobError("交付件不存在", retry=False)
        written = failed = 0
        for seq, asks in sorted((int(k), v) for k, v in (payload.get("sections") or {}).items()):
            try:
                body = revise._rewrite(db, user, project, d, seq, [str(a) for a in asks])
                dsvc.write_section(db, user, project, d, seq, body, agent_code=revise.AGENT, note=REWORK_NOTE)
                written += 1
            except (revise.RevisionError, dsvc.DeliverableError, gateway.GatewayError, call.AgentUnavailable,
                    call.QualificationBlocked, call.OutputInvalid, runtime.AgentNotReady) as e:
                db.rollback()
                failed += 1
                audit.record(db, actor=user.username, action="plan.review_rework", result="error",
                             project_code=project.code, deliverable=d.code, section=seq, reason=type(e).__name__)
                db.commit()
            db.refresh(d)
        audit.record(db, actor=user.username, action="plan.review_rework", result="allowed",
                     project_code=project.code, deliverable=d.code, written=written, failed=failed,
                     meeting=payload.get("meeting"))
        db.commit()
        if failed and not written:
            raise jobs.JobError("Agent 回改失败，该章已标“需更新”，请顾问按意见改", retry=False)
