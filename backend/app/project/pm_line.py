"""六期 A122：项目管理横线（页头进入；docs/项目交付整体框架.md v0.3 第二节“横线”、第十节第 7、8、28 行）。

人只做两件事：周报有例外时看一下（无例外自动定稿，一键导出发出；#1240）、批变更单；其余由程序按已有数据现算，不落库、不加表（Ponytail：利旧 A27、A73、A103）。
1. 主计划与关口预测（plan）：里程碑取 stages.plan_source（D1 正文，没有退回已核对要点卡）；再叠加启动会回流（A103）
   写给“主计划”的刷新事件——开工日与周期改了按新开工日重排，里程碑改了按新里程碑，客户不可用时段（封网、年终决算等）
   落在某里程碑之前的整段顺延；当前阶段过了计划结束日还没走出的，预计日改为今天 + 7 天，后续里程碑一并顺延。
   A100 主计划上线后只换 _rows 的来源，预测规则不变。
2. 周报（weekly_report）：A27 本周简报 + 节点状态 + 关口预测 + 问题与风险 + 催收 + 变更单，现生成草稿；
   例外 = 问题与风险条数 + 逾期催收数，为 0 即自动定稿、不必审（总成人工收窄，#1240），有例外提示先看再导出；
   POST 导出 Word（export_weekly），发送只出导出件、不造发送包；改过的正文先过机密级检测，审计只记长度和摘要哈希。
3. 问题与风险（issues）：回流待定项（A103 issues 事件）+ 关口预测落后 + 授权书承诺签回逾期。
4. 变更单候选（change_candidates）：A73 变更单里 draft 的即候选（回流 F 类合同外需求已由 A103 自动落成），
   项目经理在需求页确认后提交客户；制度清单超份数（A116）合并后同样经 requirements.save_change_orders 进来。
5. 催收（chase）：资料（自评包到期、回流 D 类资料承诺日期）、确认（D4、D5 已签署未登记客户确认）、
   签字（授权书承诺签回日、关口 1 范围确认单签字凭证）三类；催收对象取回流 C 类日常接口人。
6. 本周客户会（A174，拍板 10）：我的任务右栏跨项目列本人所在项目本周的客户会——即上面主计划里程碑中“产出”
   是一场会（启动会、中期汇报、方案评审会……）且预计日落在本周一～周日的节点；数目与各项目主计划会议节点一致。
只给项目成员（非成员 404）；返回的是项目区内容，只给本项目成员看，不进审计。
"""
from __future__ import annotations

import hashlib
import io
import re
from datetime import date, datetime, timedelta
from typing import Any

from docx import Document
from docx.shared import Pt
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..core import clock
from ..core import audit
from ..core.db import utcnow
from ..models import ClientAck, Project, ProjectMember, SelfEvalPack, User
from ..schemas import PHASES
from ..services import guard
from . import bulk, client_meetings, configs, intake, meetings, plan_mandays, requirements, selfeval, stages
from .export import STATUS_NAMES, TZ
from ..core.errors import ServiceError

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MAX_TEXT = 20000
LATE_GRACE = 7                       # 落后阶段预计还要的天数
ACK_CODES = ("D4", "D5")             # 签署后要客户确认的交付件（同 client_ack.CODES）
CO_STATUS = {"draft": "候选，待项目经理确认", "agreement": "已确认，待补充协议", "effective": "已生效",
             "rejected": "未通过", "recorded": "已记录（范围内澄清）"}
_DATE = r"\d{4}-\d{2}-\d{2}"
_RANGE = re.compile(rf"({_DATE})(?:\s*(?:至|～|~|到|—|-{{1,2}})\s*({_DATE}))?")


class PmError(ServiceError):
    pass


def _d(s: str) -> date | None:
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def _ranges(text: str) -> list[tuple[date, date]]:
    out = []
    for a, b in _RANGE.findall(text):
        lo, hi = _d(a), _d(b) if b else _d(a)
        if lo and hi:
            out.append((min(lo, hi), max(lo, hi)))
    return out


def _reflow(db: Session, p: Project, target: str) -> dict[str, str]:
    """回流刷新事件按确认项键取最新值（后确认的会议覆盖先前的）。"""
    return {e["key"]: e["value"] for e in meetings.events(db, p, target)}


# ---- 1. 主计划与关口预测 ----

def plan(db: Session, p: Project, today: date | None = None) -> dict:
    today = today or clock.today()
    rows, period = stages.plan_source(db, p)
    ev = _reflow(db, p, "plan")
    source = "D1 或合同要点卡"
    if ev.get("milestones") and (r := stages.card_milestone_rows(ev["milestones"])):
        rows, source = r, "启动会回流"
    if ev.get("start") and _ranges(ev["start"]):
        period = ev["start"]
    span = _ranges(period)
    start = span[0][0] if span else None
    week = max(today - start, timedelta(0)).days // 7 + 1 if start else p.week
    blackouts = _ranges(ev.get("blackout", ""))
    pending = list(blackouts)
    slip, out = 0, []
    for stage, when, what in rows:
        i = stages.phase_index(stage)
        planned = _planned(when, start)
        item = {"stage": stage, "when": when, "what": what, "planned": _iso(planned), "predicted": _iso(planned),
                "slip_days": 0, "status": "upcoming", "reason": ""}
        if i is not None and p.phase > i:
            item["status"] = "done"
        elif planned is not None:
            reasons = []
            end = planned + timedelta(days=slip)
            if i is not None and p.phase == i:
                item["status"] = "current"
                if today > end:
                    late_to = today + timedelta(days=LATE_GRACE)
                    slip += (late_to - end).days
                    end = late_to
                    item["status"] = "late"
                    reasons.append(f"{stage}计划 {planned.isoformat()} 结束，现在仍未走出")
            for b in list(pending):
                if b[0] <= end:
                    days = (b[1] - b[0]).days + 1
                    slip += days
                    end += timedelta(days=days)
                    pending.remove(b)
                    reasons.append(f"避开客户不可用时段 {b[0].isoformat()}～{b[1].isoformat()}（{days} 天）")
            if slip and not reasons:
                reasons.append("前序里程碑顺延")
            item.update(predicted=end.isoformat(), slip_days=(end - planned).days, reason="；".join(reasons))
        out.append(item)
    dated = [x for x in out if x["planned"]]
    adj = plan_mandays.adjust_total(db, p)          # issue 1229 ③：调整计划里的结项推迟天数
    finish = {"planned": dated[-1]["planned"],
              "predicted": (date.fromisoformat(dated[-1]["predicted"]) + timedelta(days=adj)).isoformat()} if dated else {
        "planned": None, "predicted": None}
    return {"start": _iso(start), "week": week, "today": today.isoformat(), "source": source,
            "milestones": out, "finish": finish, "late": any(x["status"] == "late" for x in out),
            "blackouts": [{"from": a.isoformat(), "to": b.isoformat()} for a, b in blackouts],
            "reflow_events": len(ev), "version": plan_mandays.current_version(db, p), "adjust_days": adj, "phase": PHASES[p.phase] if 0 <= p.phase < len(PHASES) else PHASES[0]}


def _planned(when: str, start: date | None) -> date | None:
    """里程碑“时间”列 → 计划结束日：日期取最后一个；“第 3～5 周”按开工日折成第 5 周最后一天。"""
    ds = re.findall(_DATE, when)
    if ds:
        return _d(ds[-1])
    m = re.search(r"(\d+)\s*周", when)
    if m and start is not None:
        return start + timedelta(days=int(m.group(1)) * 7 - 1)
    return None


# ---- 3. 问题与风险 ----

def issues(db: Session, p: Project, today: date | None = None, forecast: dict | None = None) -> dict:
    today = today or clock.today()
    forecast = forecast or plan(db, p, today)
    items = [{"kind": "issue", "source": "会议回流待定", "text": f"“{e['label']}”待定，待客户答复",
              "since": (e["created_at"] or "")[:10]} for e in meetings.events(db, p, "issues")]
    for m in forecast["milestones"]:
        if m["status"] == "late":
            items.append({"kind": "risk", "source": "关口预测",
                          "text": f"{m['stage']}阶段落后，预计 {m['predicted']} 完成（计划 {m['planned']}）",
                          "since": m["planned"]})
    pr = intake.promise(db, p, today)
    if pr and pr["overdue"]:
        items.append({"kind": "risk", "source": "授权台账", "text": f"授权书承诺 {pr['due']} 签回，已逾期",
                      "since": pr["due"]})
    return {"items": items, "counts": {"issue": sum(1 for x in items if x["kind"] == "issue"),
                                       "risk": sum(1 for x in items if x["kind"] == "risk")}}


# ---- 4. 变更单候选 ----

def change_candidates(db: Session, p: Project) -> dict:
    rows = requirements.orders(db, p)
    items = [{"id": r.id, "request": r.request, "source": r.source, "affects": r.affects or [], "weeks": r.weeks,
              "commercial": r.commercial, "status": r.status, "status_name": CO_STATUS.get(r.status, r.status)}
             for r in rows if r.status in ("draft", "agreement")]
    return {"items": items, "counts": {"candidate": sum(1 for r in rows if r.status == "draft"),
                                       "agreement": sum(1 for r in rows if r.status == "agreement"),
                                       "effective": sum(1 for r in rows if r.status == "effective")},
            "note": "候选由会议回流与制度清单自动生成；项目经理在需求页确认后提交客户"}


# ---- 5. 催收 ----

def chase(db: Session, p: Project, today: date | None = None) -> dict:
    today = today or clock.today()
    contact = _reflow(db, p, "directory").get("daily_contact", "")
    items: list[dict] = []

    def add(kind: str, what: str, due: date | None, source: str, **extra: object) -> None:
        items.append({"kind": kind, "what": what, "due": _iso(due), "source": source, "contact": contact,
                      "overdue": bool(due and due < today) or kind == "拒签",
                      "late_days": (today - due).days if due and due < today else 0,
                      "stage": selfeval.stage_for(due, today) if due else 0, **extra})

    packs = bulk.rows(db, "selfeval_packs", p.id, lambda ids: bulk.group(db.scalars(select(SelfEvalPack).where(
        SelfEvalPack.project_id.in_(ids), SelfEvalPack.status.in_(selfeval.OPEN)).order_by(SelfEvalPack.id)),
        lambda r: r.project_id))
    if packs is None:
        packs = list(db.scalars(select(SelfEvalPack).where(SelfEvalPack.project_id == p.id,
                                                           SelfEvalPack.status.in_(selfeval.OPEN))))
    for sp in packs:
        add("资料", f"自评包 {sp.code}（{sp.respondent_role}）", sp.due_date, "自评回收")
    for seg in re.split(r"[\n；;]", _reflow(db, p, "collection").get("materials", "")):
        if seg.strip() and (rg := _ranges(seg)):
            add("资料", re.sub(rf"[，,：:\s]*{_DATE}.*$", "", seg.strip())[:60] or "资料", rg[0][1], "启动会回流")
    acks = bulk.rows(db, "client_ack_codes", p.id, lambda ids: bulk.group(db.execute(select(
        ClientAck.project_id, ClientAck.deliverable_code).where(ClientAck.project_id.in_(ids))).all(), lambda r: r[0]))
    acked = ({r[1] for r in acks} if acks is not None
             else set(db.scalars(select(ClientAck.deliverable_code).where(ClientAck.project_id == p.id))))
    gates = plan_mandays.signoffs(db, p)            # issue 1229 ④：约定签回日期（默认签署日 +3 天）与拒签
    for d in sorted(p.deliverables, key=lambda x: (len(x.code), x.code)):
        if d.code in ACK_CODES and d.status == "signed" and d.code not in acked:
            g = gates.get(d.code)
            add("拒签" if g and g.refused else "确认", f"{d.code} {d.title} 客户确认",
                plan_mandays.due_for(d, g), "客户确认记录", code=d.code,
                route=plan_mandays.ROUTES.get(g.route, "") if g and g.refused else "")
    from . import meeting_returns                     # issue 1342：会后固定回流材料，未回流的催收，逾期冒泡驾驶舱

    for r in meeting_returns.pending(db, p, today):
        add(r["chase"] if r["chase"] in ("资料", "签字") else "资料", r["name"], _d(r["due"] or ""), "会后回流")
    pr = intake.promise(db, p, today)
    if pr:
        add("签字", "客户数据授权书签回", _d(pr["due"]), "授权台账")
    if p.phase == 0 and stages.SCOPE_PROOF_MISSING in stages.gate1_exit_missing(db, p):
        add("签字", "范围与计划确认单签字", None, "关口 1")
    items.sort(key=lambda x: (not x["overdue"], x["due"] or "9999"))
    return {"items": items, "contact": contact,
            "counts": {"total": len(items), "overdue": sum(1 for x in items if x["overdue"]),
                       **{k: sum(1 for x in items if x["kind"] == k) for k in ("资料", "确认", "签字", "拒签")}}}


# ---- 汇总（页头面板、A99 首页） ----

def overview(db: Session, p: Project, today: date | None = None) -> dict:
    today = today or clock.today()
    pl = plan(db, p, today)
    iss, co, ch = issues(db, p, today, pl), change_candidates(db, p), chase(db, p, today)
    return {"plan": pl, "issues": iss, "change_orders": co, "chase": ch,
            "summary": {"late": pl["late"], "finish": pl["finish"], "issues": iss["counts"]["issue"],
                        "risks": iss["counts"]["risk"], "change_candidates": co["counts"]["candidate"],
                        "chase_overdue": ch["counts"]["overdue"], "chase_total": ch["counts"]["total"]}}


# ---- 6. 本周客户会（A174） ----

_MEETING = re.compile(r"[一-鿿]{1,6}?(?:会议|评审会|汇报会|会|汇报|评审)")
# A188（N-01）：会议节点进对应工序会议页——先按会名认，认不出按阶段，仍认不出进主计划
_PAGE_BY_NAME = (("启动", "n1-meet"), ("中期", "n3-meet"), ("评审", "n4-meet"), ("结项", "n5-meet"), ("验收", "n5-meet"),
                 ("例会", "mm"))
_PAGE_BY_PHASE = {0: "n1-meet", 2: "n3-meet", 3: "n4-meet", 4: "n5-meet", 5: "n5-meet"}


def meeting_page(name: str, stage: str) -> str:
    """主计划会议节点 → 工序会议页路由段（本周会议、驾驶舱 / 项目卡“下次会议”共用）。"""
    for word, seg in _PAGE_BY_NAME:
        if word in (name or ""):
            return seg
    i = stages.phase_index(stage) if stage else None
    return _PAGE_BY_PHASE.get(i, "plan") if i is not None else "plan"


def meeting_name(what: str) -> str:
    """里程碑“产出”里的会议名（启动会、中期汇报、方案评审会……）；不是会返回空。只取会名，不带交付件编号。"""
    m = _MEETING.search(what or "")
    return m.group(0) if m else ""


def in_week(live: list[dict], today: date) -> list[dict]:
    """client_meetings.live 的结果里日期落在本周（周一～周日）的会，按日期排（#2017 组合视图、团队负载共用）。"""
    mon = today - timedelta(days=today.weekday())
    sun = mon + timedelta(days=6)
    return sorted((m for m in live if (d := _d(m["date"] or "")) is not None and mon <= d <= sun),
                  key=lambda m: m["date"])


def week_meetings(db: Session, user: User, today: date | None = None) -> dict:
    """本人所在的未删除项目里，预计日落在本周（周一～周日）的会议节点，按日期排。"""
    from . import practice

    today = today or clock.today()
    mon = today - timedelta(days=today.weekday())
    sun = mon + timedelta(days=6)
    projects = db.scalars(select(Project).join(ProjectMember, ProjectMember.project_id == Project.id)
                          .where(ProjectMember.user_id == user.id, Project.deleted_at.is_(None), practice.real())
                          .options(selectinload(Project.deliverables))
                          .order_by(Project.code)).all()            # 练习项目不进“本周客户会”
    items = []
    configs.prefetch(db, [p.id for p in projects])
    with bulk.scope(db, [p.id for p in projects]):       # #1422：各项目的计划所需各表一次取齐，免 N+1
        lives = [(p, client_meetings.live(db, p, today)) for p in projects]
    for p, ms in lives:
        for m in in_week(ms, today):     # issue 1363：跳过、已合并的不列，改过的日期为准，加的会列入
            items.append({"project_code": p.code, "strict": p.tier == "strict", "name": m["name"], "stage": m["stage"],
                          "date": m["date"], "status": m["status"], "slip_days": m["slip_days"],
                          "link": f"/project/{p.code}/{meeting_page(m['name'], m['stage'])}"})
    items.sort(key=lambda x: (x["date"], x["project_code"]))
    return {"from": mon.isoformat(), "to": sun.isoformat(), "items": items}


# ---- 2. 周报 ----

def weekly_report(db: Session, p: Project, now: datetime | None = None) -> dict:
    now = now or utcnow()
    today = now.astimezone(TZ).date()
    brief = stages.weekly_brief(db, p, now)
    ov = overview(db, p, today)
    pl, iss, co, ch = ov["plan"], ov["issues"], ov["change_orders"], ov["chase"]
    counts: dict[str, int] = {}
    for d in p.deliverables:
        counts[STATUS_NAMES.get(d.status, d.status)] = counts.get(STATUS_NAMES.get(d.status, d.status), 0) + 1
    sections = [
        {"heading": "本周进展", "lines": [
            f"当前阶段：{brief['phase']}（第 {pl['week']} 周）",
            f"本周平台自动完成 {brief['auto']['total']} 项，人工处理 {brief['manual']['total']} 项"]},
        {"heading": "节点状态", "lines": [f"{k} {v} 件" for k, v in counts.items()] or ["暂无交付件"]},
        {"heading": "关口预测", "lines": [
            f"{m['stage']}：计划 {m['planned'] or '未定'}，预计 {m['predicted'] or '未定'}"
            + (f"（{m['reason']}）" if m["reason"] else "") for m in pl["milestones"] if m["status"] != "done"]
            or ["里程碑均已完成或未排期"]},
        {"heading": "问题与风险", "lines": [f"[{'问题' if x['kind'] == 'issue' else '风险'}] {x['text']}"
                                       for x in iss["items"]] or ["无"]},
        {"heading": "下周待客户配合", "lines": [
            f"{x['kind']}：{x['what']}" + (f"，{x['due']} 到期" if x["due"] else "") + ("（已逾期）" if x["overdue"] else "")
            for x in ch["items"]] or ["无"]},
        {"heading": "变更", "lines": [f"变更单候选 {co['counts']['candidate']} 份，待补充协议 {co['counts']['agreement']} 份"]},
    ]
    title = f"{p.code} 项目周报（{brief['week_start'][5:]}～{today.isoformat()[5:]}）"
    text = "\n".join([title, *(f"\n{s['heading']}\n" + "\n".join(f"- {ln}" for ln in s["lines"]) for s in sections)])
    exceptions = len(iss["items"]) + sum(1 for x in ch["items"] if x["overdue"])
    note = ("无例外，已自动定稿，可直接导出 Word 发出" if not exceptions
            else f"有 {exceptions} 项例外（问题与风险、逾期催收），看一下再导出 Word 发出") + "；平台不代发"
    return {"title": title, "sections": sections, "text": text, "week_start": brief["week_start"],
            "exceptions": exceptions, "auto_final": not exceptions, "note": note}


def export_weekly(db: Session, user: User, p: Project, text: str | None = None) -> tuple[bytes, str]:
    draft = weekly_report(db, p)
    edited = text is not None and text.strip() != ""
    body = text if edited and text is not None else draft["text"]
    action = "project.weekly_report_export"
    if len(body) > MAX_TEXT:
        raise PmError(422, f"周报正文不超过 {MAX_TEXT} 字")
    g = guard.check(body)
    if g.blocked:
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=p.code,
                     length=len(body), categories=sorted({f.kind for f in g.findings}))
        db.commit()
        raise PmError(422, "周报里有机密级内容（口令、密钥、漏洞细节、IP 规划或个人信息），删掉后再导出")
    doc: Any = Document()
    doc.styles["Normal"].font.size = Pt(10.5)
    lines = body.splitlines()
    doc.add_heading(lines[0].strip() if lines else draft["title"], level=1)
    for ln in lines[1:]:
        s = ln.strip()
        if not s:
            continue
        if s.startswith("- "):
            doc.add_paragraph(s[2:], style="List Bullet")
        elif any(s == sec["heading"] for sec in draft["sections"]):
            doc.add_heading(s, level=2)
        else:
            doc.add_paragraph(s)
    buf = io.BytesIO()
    doc.save(buf)
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, length=len(body),
                 edited=edited, sha=hashlib.sha256(body.encode("utf-8")).hexdigest()[:12])
    db.commit()
    return buf.getvalue(), f"{p.code}-项目周报-{draft['week_start']}.docx"
