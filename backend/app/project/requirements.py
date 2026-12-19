"""需求页后端（五期 A73）：变更单落库与项目经理确认、决定记录、修订指令四路汇总。

- 变更单：四期 A40 会上勾选 / 会议纪要回填起草的合同外需求落库（同一条未处理的不重复落库），只有本项目项目经理能处理：
  confirm 确认（涉及费用或合同条款的先到“待补充协议”，否则直接转定制项）/ agreement_signed 补充协议已签（转定制项）/
  reject 不通过。转成的定制项 source=change，经项目经理确认即生效（结构类同样），并按上游变更标下游章“需更新”。
  五期 A81：变更单带工期周数的，转生效时累加到项目总周数并调 stages.plan_writeback（D1 周期 + 已生效变更单周数）。
- 决定记录（只读汇总，不另建表）：交付件签署、已处理的确认卡（平台运维类卡除外）、项目经理处理过的变更单；
  每条标是否项目经理所定。
- 修订指令（只读汇总）：签署人退回（SignOff return，之后重新提交或签署即关闭）、客户意见卡、上游变更（章标“需更新”）、
  顾问对话改稿建议卡，四路一张清单；勘误卡（已签署件引用条目下线）按“上游变更”归类，带来源卡编号。
- 结项核对（closeout.checklist 调 closeout_blockers）：未处理的变更单（待确认、待补充协议）与未落实的修订指令未清不能结项。
- 六期 A125 变更登记册（#1091，迁移 0092）：变更单表即全项目唯一的变更登记册（BG-编号）。任意页“记为变更”由项目成员登记
  （register：类型、来源页、人日 / 工期影响、是否超合同），项目经理三选一判定：clarify 范围内澄清（只记录）/
  adjust 范围内调整（直接生效；超合同的不能选）/ formal 正式变更（出变更单 CO-编号交客户签认，签回 agreement_signed 后
  生效、范围基线升版）。范围类（scope / extra / deliverable）生效时转定制项，人员、时间、人日类只记计划影响。
  summary 给登记册页：各状态计数、已生效与待定人日、当前基线版本、累计人日线与一句结论、本周新增（周报取用）。
  变更单 Word（export_docx）只在判为正式变更后出，导出记审计（版本、大小、哈希）即外发登记。
- 六期 A227（#1526，迁移 0110）去人日：登记只收工期（天）与交付件增减，“人日”类型下线（老条目照常显示）；summary 改为
  累计工期（天）对照合同工期（关口 0 基线起止日）；接受（生效）时同一事务回写全景并升范围基线版本，规则在 change_ledger.py。
审计只记编号、状态、计数和长度，不记需求、意见原文。
"""
from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import date, datetime, timedelta
from io import BytesIO

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import allowed, audit
from ..core.db import utcnow
from ..models import ChangeOrder, Confirmation, Customization, Deliverable, Project, SignOff, User
from ..services import guard
from . import bulk, change_ledger, comments, confirmations, customizations, loops, scope_ripple
from ..core.errors import ServiceError

STATUS_NAMES = {"draft": "待项目经理确认", "agreement": "已确认，待补充协议", "effective": "已生效",
                "rejected": "未通过", "recorded": "已记录（范围内澄清）"}
OPEN = ("draft", "agreement")
DECISIONS = ("confirm", "agreement_signed", "reject", "clarify", "adjust", "formal")
MAX_COMMENT = 500
# 六期 A125 变更登记册
KINDS = {"scope": "范围", "extra": "客户额外需求", "deliverable": "交付件", "time": "时间", "staff": "人员"}
OLD_KINDS = {"days": "人日（已下线）"}                 # 六期 A227：老条目照常显示，不再能登记
CUSTOMIZE_KINDS = ("scope", "extra", "deliverable")   # 生效时转定制项；其余只动计划
VERDICTS = {"clarify": "范围内澄清", "adjust": "范围内调整", "formal": "正式变更"}
REGISTER_SOURCE = "记为变更"
MAX_REQUEST, MAX_ORIGIN, MAX_WEEKS = 500, 64, 52
ROUTES = {"return": "签署人退回", "feedback": "客户意见", "upstream": "上游变更", "chat": "顾问对话"}


class RequirementError(ServiceError):
    pass


# ---- 变更单 ----

def save_change_orders(db: Session, user: User, project: Project, orders: list[dict], source: str) -> None:
    """把回填起草的变更单落库，给每条补上 id 与状态。同一需求未处理的已在库里则复用。不提交。"""
    existing = {o.request: o for o in db.scalars(select(ChangeOrder).where(
        ChangeOrder.project_id == project.id, ChangeOrder.status.in_(OPEN)))}
    for o in orders:
        row = existing.get(o["request"])
        if row is None:
            row = ChangeOrder(project_id=project.id, request=o["request"], affects=list(o["affects"]), weeks=o["weeks"],
                              commercial=bool(o["commercial"]), source=source, status="draft",
                              created_by=user.username)
            db.add(row)
            db.flush()
            existing[row.request] = row
            audit.record(db, actor=user.username, action="change_order.create", result="allowed",
                         project_code=project.code, change_order=row.id, affects=row.affects,
                         commercial=row.commercial, length=len(row.request))
        o["id"], o["status"] = row.id, row.status


def list_change_orders(db: Session, project: Project) -> list[ChangeOrder]:
    return list(db.scalars(select(ChangeOrder).where(ChangeOrder.project_id == project.id)
                           .order_by(ChangeOrder.id.desc())))


def get_change_order(db: Session, project: Project, oid: int) -> ChangeOrder | None:
    o = db.get(ChangeOrder, oid)
    return o if o is not None and o.project_id == project.id else None


DECIDE_STATES = {"confirm": ("draft",), "clarify": ("draft",), "adjust": ("draft",), "formal": ("draft",),
                 "agreement_signed": ("agreement",), "reject": OPEN}
NOT_MANAGER = "变更单只有本项目项目经理能确认"


def decide_blocked(db: Session, project: Project, user: User) -> str | None:
    """六期 F1：处理变更单的角色校验，decide 与 allowed_actions 共用。"""
    return allowed.not_manager(db, project, user, NOT_MANAGER)


def change_order_actions(o: ChangeOrder, blocked: str | None) -> dict:
    return allowed.pack({a: blocked for a, states in DECIDE_STATES.items() if o.status in states})


def _to_customization(db: Session, user: User, project: Project, o: ChangeOrder) -> Customization:
    codes = {d.code for d in project.deliverables}
    p = customizations.classify(o.request, codes)
    if not p.deliverable and len(o.affects) == 1:
        p = replace(p, deliverable=o.affects[0])
    item = customizations._new(db, user, project, p, "change")
    if item.status == "proposed":                    # 项目经理已确认，直接生效
        customizations._activate(item, user.username)
        customizations._upstream(db, project, item)
    customizations._record(db, user, project, "customization.create", item)
    return item


def register(db: Session, user: User, project: Project, request: str, kind: str, origin: str = "",
             weeks: int | None = None, affects: list[str] | None = None, commercial: bool = False,
             duration_days: int | None = None, deliverables_add: list[str] | None = None,
             deliverables_remove: list[str] | None = None) -> ChangeOrder:
    """任意页“记为变更”：项目成员登记一条，待项目经理判定。同一内容未处理的不重复登记，返回已有的。
    影响只记工期（天）与交付件增减（A227）；只给周数的老入口按周数记工期。"""
    action = "change_order.create"
    request, origin, affects = (request or "").strip(), (origin or "").strip(), list(affects or [])
    if not request or len(request) > MAX_REQUEST:
        raise RequirementError(422, f"变更内容必填，不超过 {MAX_REQUEST} 字")
    if kind not in KINDS:
        raise RequirementError(422, "类型只能是" + "、".join(KINDS.values()))
    if len(origin) > MAX_ORIGIN:
        raise RequirementError(422, f"来源不超过 {MAX_ORIGIN} 字")
    if weeks is not None and not 0 <= weeks <= MAX_WEEKS:
        raise RequirementError(422, f"工期影响在 0～{MAX_WEEKS} 周")
    try:
        duration_days, dd = change_ledger.normalize(duration_days, deliverables_add, deliverables_remove)
    except change_ledger.ImpactError as e:
        raise RequirementError(422, str(e)) from e
    if duration_days and weeks is None and duration_days > 0:
        weeks = min(-(-duration_days // 7), MAX_WEEKS)   # 五期 A81 生效时按周数回写计划
    codes = {d.code for d in project.deliverables}
    if unknown := sorted(set(affects) - codes):
        raise RequirementError(422, "本项目没有交付件 " + "、".join(unknown))
    if guard.check(f"{request}\n{origin}\n{change_ledger.text_of(dd)}").blocked:
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=project.code,
                     reason="guard", length=len(request))
        db.commit()
        raise RequirementError(422, "内容命中机密级检测，没有登记")
    row = db.scalars(select(ChangeOrder).where(ChangeOrder.project_id == project.id, ChangeOrder.request == request,
                                               ChangeOrder.status.in_(OPEN))).first()
    if row is None:
        row = ChangeOrder(project_id=project.id, request=request, affects=affects, weeks=weeks, commercial=commercial,
                          source=REGISTER_SOURCE, status="draft", created_by=user.username, kind=kind, origin=origin,
                          verdict="", duration_days=duration_days,
                          deliverables_delta=dd if dd["add"] or dd["remove"] else None)
        db.add(row)
        db.flush()
        audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                     change_order=row.id, kind=kind, duration_days=duration_days, weeks=weeks, affects=affects,
                     commercial=commercial, add=len(dd["add"]), remove=len(dd["remove"]), length=len(request),
                     origin_length=len(origin))
        db.commit()
        db.refresh(row)
    return row


def _bulk_orders(db: Session, project: Project) -> list[ChangeOrder] | None:
    return bulk.rows(db, "change_orders", project.id, lambda ids: bulk.group(db.scalars(select(ChangeOrder).where(
        ChangeOrder.project_id.in_(ids)).order_by(ChangeOrder.id)), lambda r: r.project_id))


def orders(db: Session, project: Project) -> list[ChangeOrder]:
    """本项目全部变更单（按编号）；列表接口批量算健康卡时一次取齐（单 1250）。"""
    got = _bulk_orders(db, project)
    if got is not None:
        return got
    return list(db.scalars(select(ChangeOrder).where(ChangeOrder.project_id == project.id).order_by(ChangeOrder.id)))


def baseline(db: Session, project: Project) -> int:
    """当前范围基线版本：v1 起，每张签回生效的正式变更单升一版。"""
    got = _bulk_orders(db, project)
    if got is not None:
        return max([1, *(o.baseline for o in got if o.baseline)])
    return max([1, *(b for b in db.scalars(select(ChangeOrder.baseline).where(
        ChangeOrder.project_id == project.id, ChangeOrder.baseline.is_not(None))) if b)])


def _apply(db: Session, user: User, project: Project, o: ChangeOrder) -> None:
    """生效：范围类转定制项；带工期周数的累加总周数（A81）；工期、交付件影响回写全景（A227）；
    正式变更签回或回写了全景的升范围基线。A248：范围类纳入先沿依赖把下游已定稿件拉回“需更新”（scope_ripple）。"""
    if o.kind in CUSTOMIZE_KINDS:
        scope_ripple.on_accept(db, project, o)
        o.customization_id = _to_customization(db, user, project, o).id
    keys = change_ledger.writeback(db, user, project, o)
    if o.verdict == "formal" or keys:
        o.baseline = baseline(db, project) + 1
    if keys:
        change_ledger.record(db, user, project, o, keys)
    o.status = "effective"
    if o.weeks:                                      # 五期 A81：加了工期的变更生效，累加总周数并按 D1 回写计划
        project.total_weeks = (project.total_weeks or 0) + o.weeks


SIGNED_KEY = "change_signed"   # issue 1688：签回日期与签署人（客户角色键）记在项目配置快照，不加迁移


def signed_map(db: Session, project: Project) -> dict[str, dict]:
    from . import client_ack, depth
    v = depth._snap(db, project).get(SIGNED_KEY)
    v = v if isinstance(v, dict) else {}
    return {k: {**x, "signer_name": client_ack.ROLES.get(x.get("signer", ""), "")} for k, x in v.items()
            if isinstance(x, dict)}


def signers() -> list[dict[str, str]]:
    from . import client_ack
    return [{"key": k, "name": n} for k, n in client_ack.ROLES.items()]


def _signed_check(signed_on: date | None, signer: str) -> None:
    from . import client_ack
    if signed_on is not None and signed_on > date.today():
        raise RequirementError(422, "签回日期不能晚于今天")
    if signer and signer not in client_ack.ROLES:
        raise RequirementError(422, "签署人只能选客户角色：" + "、".join(client_ack.ROLES.values()))


def _save_signed(db: Session, project: Project, o: ChangeOrder, signed_on: date | None, signer: str) -> None:
    from . import depth
    cur = depth._snap(db, project).get(SIGNED_KEY)
    cur = dict(cur) if isinstance(cur, dict) else {}
    cur[str(o.id)] = {"on": (signed_on or date.today()).isoformat(), "signer": signer}
    depth._save(db, depth._row(db, project), SIGNED_KEY, cur)


def update_impact(db: Session, user: User, project: Project, o: ChangeOrder, duration_days: int | None,
                  deliverables_add: list[str] | None, deliverables_remove: list[str] | None) -> ChangeOrder:
    """issue 1688（v10 第 3338 行“补影响说明”）：未关的变更（待判定 / 待客户签认）由项目成员事后补填工期与交付件增减。
    A227 去人日：人员影响不再记人日。生效后的改动走新登记。"""
    action = "change_order.impact"
    if o.status not in OPEN:
        raise RequirementError(409, f"这条变更{STATUS_NAMES[o.status]}，影响不能再改；有新影响请另记为变更")
    try:
        days, dd = change_ledger.normalize(duration_days, deliverables_add, deliverables_remove)
    except change_ledger.ImpactError as e:
        raise RequirementError(422, str(e)) from e
    if guard.check(change_ledger.text_of(dd)).blocked:
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=project.code,
                     change_order=o.id, reason="guard")
        db.commit()
        raise RequirementError(422, "内容命中机密级检测，没有保存")
    o.duration_days, o.deliverables_delta = days, (dd if dd["add"] or dd["remove"] else None)
    if days and days > 0:
        o.weeks = min(-(-days // 7), MAX_WEEKS)
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 change_order=o.id, duration_days=days, add=len(dd["add"]), remove=len(dd["remove"]))
    db.commit()
    db.refresh(o)
    return o


def decide(db: Session, user: User, project: Project, o: ChangeOrder, decision: str, comment: str = "",
           signed_on: date | None = None, signer: str = "") -> ChangeOrder:
    action = "change_order.decide"
    comment = (comment or "").strip()
    signer = (signer or "").strip()
    if decision not in DECISIONS:
        raise RequirementError(422, "处理方式只能是范围内澄清、范围内调整、正式变更、确认、补充协议已签或不通过")
    if len(comment) > MAX_COMMENT:
        raise RequirementError(422, f"意见不超过 {MAX_COMMENT} 字")
    if why := decide_blocked(db, project, user):
        audit.record(db, actor=user.username, action=action, result="denied", project_code=project.code,
                     change_order=o.id, reason="not_manager")
        db.commit()
        raise RequirementError(403, why)
    if o.status not in DECIDE_STATES[decision]:
        raise RequirementError(409, f"这张变更单{STATUS_NAMES[o.status]}，不能这样处理")
    _signed_check(signed_on, signer)
    if decision == "adjust" and o.commercial:
        raise RequirementError(409, "超出合同的变更只能判为正式变更，由客户签认变更单")
    if comment and guard.check(comment).blocked:
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=project.code,
                     change_order=o.id, reason="guard")
        db.commit()
        raise RequirementError(422, "意见命中机密级检测，没有保存")
    if decision == "confirm":                        # 五期 A73 入口：超合同 = 正式变更，否则 = 范围内调整
        decision = "formal" if o.commercial else "adjust"
    if decision == "reject":
        o.status = "rejected"
    elif decision == "clarify":
        o.status, o.verdict = "recorded", "clarify"
    elif decision == "formal":
        o.status, o.verdict = "agreement", "formal"
    else:                                            # adjust / agreement_signed
        o.verdict = o.verdict or ("formal" if decision == "agreement_signed" else "adjust")
        _apply(db, user, project, o)
        if decision == "agreement_signed":
            _save_signed(db, project, o, signed_on, signer)
    o.comment = comment or o.comment
    o.decided_by, o.decided_at = user.username, utcnow()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 change_order=o.id, decision=decision, status=o.status, customization=o.customization_id,
                 verdict=o.verdict, baseline=o.baseline, comment_length=len(comment))
    db.commit()
    if o.status == "effective" and o.weeks:
        from . import stages                         # stages 依赖链长，延迟导入
        stages.plan_writeback(db, project, user.username)
    db.refresh(o)
    return o


def baseline_check(o: ChangeOrder, base: int | None = None) -> str:
    """issue 1333（54-v4 f-change“对照基线”）：对照合同要点卡（范围基线）的一句话结论。"""
    if o.commercial:
        cur = o.baseline - 1 if o.baseline else base
        return f"超出（范围基线 v{cur} 不含）" if cur else "超出（范围基线不含）"
    if o.kind == "staff":
        return "—"
    if o.kind == "time":
        days = change_ledger.duration(o)
        return f"影响合同工期（{days:+d} 天）" if days else "合同未约定具体日期"
    return "在档位范围内"


def change_order_out(o: ChangeOrder, base: int | None = None) -> dict:
    return {"id": o.id, "code": f"CO-{o.id}", "reg_code": f"BG-{o.id:02d}", "request": o.request,
            "affects": o.affects, "weeks": o.weeks,
            "commercial": o.commercial, "source": o.source, "status": o.status, "status_name": STATUS_NAMES[o.status],
            "comment": o.comment, "customization_id": o.customization_id, "created_by": o.created_by,
            "created_at": o.created_at, "decided_by": o.decided_by, "decided_at": o.decided_at,
            "kind": o.kind, "kind_name": KINDS.get(o.kind) or OLD_KINDS.get(o.kind, o.kind), "origin": o.origin,
            "impact": change_ledger.impact_out(o),
            "verdict": o.verdict, "verdict_name": VERDICTS.get(o.verdict, ""), "baseline": o.baseline,
            "baseline_check": baseline_check(o, base)}


def _num(x: float) -> float | int:
    return int(x) if float(x).is_integer() else round(x, 1)


def summary(db: Session, project: Project, today: date | None = None, mandays: bool = True) -> dict:
    """登记册页头（A227 去人日）：计数、已生效与待定工期（天）、合同工期、基线版本、累计工期线（已生效，按生效时间）
    与一句结论、本周新增（周报取用）。mandays=True 另带老人日口径（合同人日、已生效 / 待定人日，只给
    plan_mandays、health5 用，#1493 人日下线时随之去掉）；登记册接口传 False。"""
    today = today or date.today()
    rows = orders(db, project)
    eff = sorted((r for r in rows if r.status == "effective"), key=lambda r: (r.decided_at or r.created_at, r.id))
    series, cum = [], 0
    for r in eff:
        cum += change_ledger.duration(r)
        series.append({"reg_code": f"BG-{r.id:02d}", "date": (r.decided_at or r.created_at).date().isoformat(),
                       "duration_days": change_ledger.duration(r), "cum": cum})
    pending = sum(change_ledger.duration(r) for r in rows if r.status in OPEN)
    mon = today - timedelta(days=today.weekday())
    base = baseline(db, project)
    counts = {k: sum(1 for r in rows if r.status == k) for k in STATUS_NAMES}
    text = f"已生效变更累计工期 {cum:+d} 天，范围基线 v{base}"
    if counts["draft"] or counts["agreement"]:
        text += f"；{counts['draft']} 条待判定、{counts['agreement']} 条待客户签认（工期 {pending:+d} 天）"
    out = {"counts": counts, "duration_effective": cum, "duration_pending": pending,
            "weeks_effective": sum(r.weeks or 0 for r in eff), "baseline": base, "series": series,
            "week_new": sum(1 for r in rows if r.created_at.date() >= mon), "conclusion": text}
    if mandays:
        from . import depth, quote                   # issue 1229：合同人日 = 档位基准人日（与驾驶舱“投入”灯同口径）
        out.update(contract_days=_num(quote.params()["base_days"].get(depth.get(db, project)) or 0),
                   days_effective=_num(sum(r.days or 0 for r in eff)),
                   days_pending=_num(sum(r.days or 0 for r in rows if r.status in OPEN)))
    else:                                            # 登记册接口：合同工期 = 关口 0 基线（未放行取全景当前）的起止日
        _, got = change_ledger._baseline_values(db, project)
        out["contract_duration"] = change_ledger.contract_duration(
            got.get(change_ledger.PERIOD_KEY) or change_ledger._current(db, project, change_ledger.PERIOD_KEY))
    return out


def export_docx(db: Session, project: Project, o: ChangeOrder) -> bytes:
    """变更单 Word（交客户签认）：只在判为正式变更后出；签回后由项目经理点“补充协议已签”生效。"""
    from docx import Document                        # 只在导出时用

    if o.verdict != "formal" or o.status not in ("agreement", "effective"):
        raise RequirementError(409, "判为正式变更后才出变更单")
    cur = o.baseline - 1 if o.baseline else baseline(db, project)
    doc = Document()
    doc.add_heading(f"变更单 CO-{o.id}", level=1)
    doc.add_paragraph(f"项目：{project.code}　登记编号：BG-{o.id:02d}　类型：{KINDS.get(o.kind, o.kind)}")
    days, dd = change_ledger.duration(o), change_ledger.delta(o)
    rows = [("变更内容", o.request), ("来源", o.origin or o.source),
            ("工期影响", f"{days:+d} 天" if days else "不变"),
            ("新增交付件", "、".join(dd["add"]) or "无"), ("去掉的交付件", "、".join(dd["remove"]) or "无"),
            ("影响的交付件", "、".join(o.affects or []) or "无"),
            ("范围基线", f"v{cur} → v{cur + 1}（客户签认后生效）"),
            ("项目经理意见", o.comment or "—")]
    t = doc.add_table(rows=len(rows), cols=2)
    for i, (k, v) in enumerate(rows):
        t.cell(i, 0).text, t.cell(i, 1).text = k, v
    doc.add_paragraph("客户签认：＿＿＿＿＿＿＿＿　日期：＿＿＿＿＿＿")
    doc.add_paragraph("项目经理：＿＿＿＿＿＿＿＿　日期：＿＿＿＿＿＿")
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def delete_for_project(db: Session, project_id: int) -> int:
    from sqlalchemy import delete
    return db.execute(delete(ChangeOrder).where(ChangeOrder.project_id == project_id)).rowcount or 0


# ---- 决定记录 ----

_NOT_DECISIONS = (*loops.PLATFORM_KINDS, confirmations.FEEDBACK_KIND, comments.SUGGEST_KIND, comments.OFFLINE_KIND)


def decisions(db: Session, project: Project) -> list[dict]:
    pms = set(loops.managers(db, project))
    codes = {d.id: d.code for d in project.deliverables}
    out: list[dict] = []
    for s in db.scalars(select(SignOff).where(SignOff.project_id == project.id, SignOff.action == "sign")):
        code = codes.get(s.deliverable_id, "")
        out.append({"source": "sign", "ref": f"sign:{s.id}", "title": f"签署 {code}（v{s.revision}）",
                    "result": "范围固定（D1 范围确认单已签）" if code == "D1" else "已签署", "deliverable": code,
                    "section": None, "decided_by": s.actor, "decided_at": s.created_at, "by_manager": s.actor in pms})
    for c in db.scalars(select(Confirmation).where(Confirmation.project_id == project.id,
                                                   Confirmation.status == "resolved",
                                                   Confirmation.kind.not_in(_NOT_DECISIONS))):
        out.append({"source": "card", "ref": f"confirmation:{c.id}", "title": c.title, "result": c.resolution,
                    "deliverable": c.deliverable_code, "section": c.section_seq, "decided_by": c.resolved_by,
                    "decided_at": c.resolved_at or c.created_at, "by_manager": c.resolved_by in pms})
    for o in db.scalars(select(ChangeOrder).where(ChangeOrder.project_id == project.id,
                                                  ChangeOrder.status != "draft")):
        result = "项目经理不通过" if o.status == "rejected" else f"项目经理确认：{STATUS_NAMES[o.status]}"
        out.append({"source": "change_order", "ref": f"change_order:{o.id}", "title": f"变更单 CO-{o.id}：{o.request}",
                    "result": result, "deliverable": "、".join(o.affects), "section": None, "decided_by": o.decided_by,
                    "decided_at": o.decided_at or o.created_at, "by_manager": o.decided_by in pms})
    out.sort(key=lambda i: _ts(i["decided_at"]), reverse=True)
    return out


def _ts(t: datetime) -> float:
    return t.timestamp() if t.tzinfo else t.replace(tzinfo=utcnow().tzinfo).timestamp()


# ---- 修订指令 ----

def revision_instructions(db: Session, project: Project) -> dict:
    by_id: dict[int, Deliverable] = {d.id: d for d in project.deliverables}
    items: list[dict] = []
    later: dict[int, list[SignOff]] = {}
    signoffs = list(db.scalars(select(SignOff).where(SignOff.project_id == project.id).order_by(SignOff.id)))
    for s in signoffs:
        later.setdefault(s.deliverable_id, []).append(s)
    for s in signoffs:
        if s.action != "return":
            continue
        closed = any(x.id > s.id and x.action in ("submit", "sign") for x in later[s.deliverable_id])
        d = by_id.get(s.deliverable_id)
        items.append(_item("return", f"sign_off:{s.id}", d.code if d else "", None, s.comment, not closed,
                           s.actor, s.created_at))
    for kind, route in ((confirmations.FEEDBACK_KIND, "feedback"), (comments.SUGGEST_KIND, "chat")):
        for c in db.scalars(select(Confirmation).where(Confirmation.project_id == project.id, Confirmation.kind == kind)):
            items.append(_item(route, f"confirmation:{c.id}", c.deliverable_code, c.section_seq, c.reason,
                               c.status == "open", c.created_by, c.created_at, result=c.resolution))
    for c in db.scalars(select(Confirmation).where(Confirmation.project_id == project.id,
                                                   Confirmation.kind == loops.ERRATA)):
        items.append(_item("upstream", f"confirmation:{c.id}", c.deliverable_code, c.section_seq, c.reason,
                           c.status == "open", c.created_by, c.created_at, result=c.resolution, title=c.title,
                           source_card=c.id))
    for d in project.deliverables:
        for sec in d.sections:
            if sec.stale_reason:
                items.append(_item("upstream", f"section:{sec.id}", d.code, sec.seq, sec.stale_reason, True,
                                   "platform", sec.stale_at or sec.updated_at, title=sec.title))
    items.sort(key=lambda i: (not i["open"], -_ts(i["created_at"])))
    counts = {r: sum(1 for i in items if i["route"] == r and i["open"]) for r in ROUTES}
    return {"items": items, "counts": counts, "open": sum(counts.values())}


def _item(route: str, ref: str, dcode: str, seq: int | None, text: str, is_open: bool, by: str, at: datetime,
          result: str = "", title: str = "", source_card: int | None = None) -> dict:
    return {"source_card": source_card, "route": route, "route_name": ROUTES[route], "ref": ref, "deliverable": dcode, "section": seq,
            "section_title": title, "text": text, "open": is_open, "result": result, "created_by": by,
            "created_at": at}


# ---- 结项核对 ----

def closeout_blockers(db: Session, project: Project) -> dict:
    """结项前须清的需求侧事项：未处理的变更单、未落实的修订指令（清单）。"""
    orders = [change_order_out(o) for o in list_change_orders(db, project) if o.status in OPEN]
    revisions = [i for i in revision_instructions(db, project)["items"] if i["open"]]
    return {"open_change_orders": orders, "open_revisions": revisions}
