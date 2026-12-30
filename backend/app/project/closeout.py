"""四期 A31 ⑦项目终止、⑧结项清单（docs/人工职责清单.md“结项清单与项目终止”）。

结项清单：列出未签交付件、未关的卡、待复查（被标“需更新”）的章，逐项关闭后 ready=True。
项目终止：只有项目经理能做；停止自动推进（autoflow 跳过 terminated_on 非空的项目）、关闭全部待办卡，
保留期从终止日起算（到期删除仍走 deletion 的到期流程）。审计只记代号与原因长度，不记原因原文。

四期 A38 结项复盘（docs/交付链输入输出方案.md 8.3，两步提交，与结项分开），都只有项目经理能做：
1. 预览去标识结果 preview()：从已签署交付件的改稿差异（revision_mining.collect，项目代号已换【客户】、已过机密级检测）
   列出将交给知识中心的候选，界面上可改、可取消勾选；不同意经验积累（flowback_allowed=False）或严格保护时不可用。
2. 提交知识中心 submit()：预览后才可点；送来的条目再换一次项目代号、过 guard，拼成一份 Markdown 经投料箱以项目沉淀投料
   （之后照常走解析、去标识、起草、审核，不绕过）；确认去标识由项目经理担责，审计记 deid_confirmed_by。
3. 本项目无可沉淀 skip()：须写理由（计入跳过率，审计 project.retro_skip 只记理由长度）。
4. 结项：复盘提交或跳过之前不能登记验收（retention.accept 拦 409）；核对清单 checklist() 列未签交付件、未关的卡、
   需更新的章、未处理修订指令（定制项 proposed / pending_pm）和复盘状态。
   合同验收标准逐条：五期 A79 接入——要点卡（已核对的最新版）“验收标准”按行 / 分号拆条，项目经理逐条勾选，
   勾选记审计 closeout.acceptance（只记条目哈希与勾否，不记原文；标准改了哈希变、旧勾选自然失效），未勾完 ready=False；
   客户确认凭证（A42）：至少登记一份验收单签字凭证。
四期 A42：终止分“终止”与“提前结项”（kind），都写原因、清掉暂停，随即按保留期生成删除计划（deletion_due_on），
之后照常进结项复盘（可跳过）。
六期 A121 ㉑ 复盘与沉淀（docs/项目交付整体框架.md v0.3、示意 36）：
- 结项清单另出 retro_summary：实际周期（对计划，主计划 A100 未上线前取立项日期 + 计划周数，同 kb_precheck.need_by）、
  签字前改动率（读 B73 已记的审计 kb.sign_calibration，同一交付件重签取最后一次，不重算）、变更单数。只出数字。
  #2432 加返工轮次（每份已提交交付件平均退回次数，sign_offs）与回流时效（客户会议会后到提交回流的平均天数，meetings）。
- 预览候选除改稿差异外，加“题库改写”：A105 调研准备里人工改过的题面（标准版 → 本项目版；Agent 改写待核对的不算），
  A105 未合并时跳过；同样换项目代号、过机密级检测。
- 一两句心得选填（note，≤200 字），与勾选的候选拼进同一份投料；只有心得也可提交；审计只记长度。
#1879（总成 v3.5 5.10，走查 A5、A6）：
- 沉淀候选只列四类：公司做法、常见坑、异议应答、黄金样例候选（RETRO_KINDS）。现由程序规则从终稿与项目材料取：
  终稿里 Agent 初稿被删改 → 常见坑；专家在签署稿里补充 → 公司做法；对话落地的客户异议应答（ChatLanding objection
  已落地）→ 异议应答；签字前改动率 ≤ GOLDEN_MAX_RATE 的已签署交付件 → 黄金样例候选（认可仍在入库第 8 步由知识专家做一次）。
  Agent 从三问与终稿提炼（萃取提示词）须改 Agent md，待负责人同意；三问照旧随提交拼进投料。
- 题库改写不再列为候选：属于基线比对，结项程序自动生成“产品基线升版候选”卡（owner_gate tpl:，trigger 项目里改过），
  复盘只显示一句“已生成 N 条基线候选，已转公司模板 › 版本与审批”，不让人勾（7.4）。预览、跳过时生成（同指纹不重复）；
  严格保护或未同意经验积累不生成（AC-strict-05）。
- retro_info 加“沉淀去向”（已发布 / 退回 / 被引用），取 kb.cite_archive.upload_outcome，与投料箱“我投的”同源。
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date

from ..core import clock
from ..core.db import utcnow

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.permissions import PROJECT_LEAD, PROJECT_MANAGER, membership, require_manager, roles_of
from ..models import AuditLog, Confirmation, Customization, Deliverable, DeliverableSection, Project, User
from ..services import guard
from . import retention
from ..core.errors import ServiceError

TERMINATED_NOTE = "项目终止，自动关闭"
OPEN_CUSTOMIZATION = ("proposed", "pending_pm")       # 未处理的修订指令 / 定制项
RETRO_FILE = "结项复盘候选.md"
ITEM_TITLE_MAX, ITEM_TEXT_MAX, ITEMS_MAX, NOTE_MAX = 200, 4000, 50, 200
RETRO_KINDS = ("公司做法", "常见坑", "异议应答", "黄金样例候选")          # #1879 总成 5.10 走查 A5
MINING_KIND = {"pitfall": "常见坑", "review_item": "公司做法"}
GOLDEN_MAX_RATE = 0.2                                  # 签字前改动率不超过 20% 的终稿出黄金样例候选
BASELINE_TRIGGER, BASELINE_KIND = "项目里改过", "题库"


class CloseoutError(ServiceError):
    pass


ACCEPT_ACTION = "closeout.acceptance"
_ACCEPT_NO = re.compile(r"^\s*(?:[（(]?\d{1,2}[)）.、．]|[一二三四五六七八九十]{1,2}[、.．])\s*")


def _accept_key(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def acceptance_items(db: Session, p: Project) -> list[dict]:
    """五期 A79：要点卡验收标准逐条 + 是否已勾选（审计里每条的最后一次勾选为准）。"""
    from . import intake

    card = intake._checked(db, p)
    value = str(((card.fields or {}).get("acceptance") or {}).get("value") or "") if card else ""
    texts = [t for x in re.split(r"[\n；;]", value) if (t := _ACCEPT_NO.sub("", x).strip())]
    if not texts:
        return []
    ticks = acceptance_ticks(db, p)
    return [{"key": k, "text": t, "checked": ticks.get(k, False)} for t in texts for k in [_accept_key(t)]]


def acceptance_ticks(db: Session, p: Project) -> dict[str, bool]:
    """条目哈希 → 最后一次勾选（A79 验收标准、六期 A119 项目管理任务共用）。"""
    ticks: dict[str, bool] = {}
    for detail in db.scalars(select(AuditLog.detail).where(AuditLog.project_code == p.code,
                                                           AuditLog.action == ACCEPT_ACTION,
                                                           AuditLog.result == "allowed").order_by(AuditLog.id)):
        d = json.loads(detail or "{}")
        ticks[str(d.get("item"))] = bool(d.get("checked"))
    return ticks


def tick_acceptance(db: Session, user: User, p: Project, key: str, checked: bool) -> list[dict]:
    """项目经理勾选（或取消）一条验收标准；结项后不再改。"""
    m = membership(db, p.id, user.id)
    if m is None or m.project_role != PROJECT_MANAGER:
        audit.record(db, actor=user.username, action=ACCEPT_ACTION, result="denied", project_code=p.code,
                     reason="not_manager")
        raise CloseoutError(403, "只有本项目的项目经理能对照验收标准")
    if p.deleted_at is not None or p.accepted_on is not None:
        raise CloseoutError(409, "项目已验收或资料已删除")
    from . import acceptance_check                   # 六期 A119：交付件清单里的项目管理任务也在这里登记
    if key not in {i["key"] for i in acceptance_items(db, p)} | acceptance_check.task_keys(db, p):
        raise CloseoutError(422, "要点卡验收标准里没有这一条（可能已改过，请刷新）")
    audit.record(db, actor=user.username, action=ACCEPT_ACTION, result="allowed", project_code=p.code,
                 item=key, checked=checked)
    return acceptance_items(db, p)


def d3_missing(db: Session, p: Project) -> list[str]:
    """收尾检查项（#2493，负责人 12-30，总成 5.13 v3.5）：D3 事实清单经客户确认闭环。原在分析 → 设计关口（A111、#1243），
    调研 → 分析只看回收六条后移到收尾，不丢。新流程（intake）项目，或开过客户确认轮次的项目才查；旧流程没开过的返回空。"""
    from . import d3_confirm
    if not p.intake and not d3_confirm.rounds(db, p):
        return []
    return d3_confirm.missing(db, p)


def checklist(db: Session, p: Project) -> dict:
    from . import customizations
    drops = customizations.dropped(db, p)            # issue 2365（总成 2.12 ③）：与交付件表同口径，整份去掉的不计数、不挡结项
    dels = [d for d in db.scalars(select(Deliverable).where(Deliverable.project_id == p.id).order_by(Deliverable.id))
            if d.code not in drops]
    unsigned = [{"code": d.code, "title": d.title, "status": d.status} for d in dels if d.status != "signed"]
    cards = [{"id": c.id, "kind": c.kind, "title": c.title} for c in db.scalars(
        select(Confirmation).where(Confirmation.project_id == p.id, Confirmation.status == "open")
        .order_by(Confirmation.id))]
    code_of = {d.id: d.code for d in dels}
    stale = [{"deliverable_code": code_of[s.deliverable_id], "seq": s.seq, "title": s.title} for s in db.scalars(
        select(DeliverableSection).where(DeliverableSection.deliverable_id.in_(code_of),
                                         DeliverableSection.stale_reason != "")
        .order_by(DeliverableSection.deliverable_id, DeliverableSection.seq))]
    pending = [{"id": c.id, "text": c.text, "status": c.status} for c in db.scalars(
        select(Customization).where(Customization.project_id == p.id,
                                    Customization.status.in_(OPEN_CUSTOMIZATION)).order_by(Customization.id))]
    from . import intake
    contract = intake.contract_block(db, p)          # 四期 A32：先行启动合同未签不能结项
    from . import client_docs
    proofs = [client_docs.proof_out(x) for x in client_docs.list_proofs(db, p)]
    no_acceptance = not any(x["kind"] == "acceptance" for x in proofs)   # 四期 A42：验收单签字凭证
    from . import requirements
    req = requirements.closeout_blockers(db, p)      # 五期 A73：未处理的变更单、未落实的修订指令
    accept = acceptance_items(db, p)                 # 五期 A79：合同验收标准逐条
    unticked = sum(not i["checked"] for i in accept)
    d3 = d3_missing(db, p)
    return {"d3_confirm_missing": d3, "acceptance_items": accept, "acceptance_unchecked": unticked, "sign_proofs": proofs, "acceptance_proof_missing": no_acceptance, "unsigned": unsigned, "open_cards": cards, "stale_sections": stale, "open_customizations": pending,
            "contract": contract, "retro": retro_info(db, p), "retro_summary": retro_summary(db, p), **req,
            "revisit": revisit_info(db, p), "archive": _archive(db, p, dels, proofs),
            "ready": not (d3 or unsigned or cards or stale or pending or contract or no_acceptance or unticked
                          or req["open_change_orders"] or req["open_revisions"]),   # 六期 A169：验收不等复盘
            "terminated_on": p.terminated_on.isoformat() if p.terminated_on else None,
            "terminate_kind": p.terminate_kind, "paused_on": p.paused_on.isoformat() if p.paused_on else None}


TERMINATE_KINDS = {"terminate": "终止", "early_close": "提前结项"}


def terminate(db: Session, user: User, p: Project, reason: str, today: date | None = None,
              kind: str = "terminate") -> Project:
    action = "project.terminate"
    m = membership(db, p.id, user.id)
    if m is None or m.project_role != PROJECT_MANAGER:
        audit.record(db, actor=user.username, action=action, result="denied", project_code=p.code,
                     reason="not_manager")
        db.commit()
        raise CloseoutError(403, "只有本项目的项目经理能终止项目")
    if p.deleted_at is not None or p.terminated_on is not None or p.accepted_on is not None:
        raise CloseoutError(409, "项目已验收、已终止或资料已删除")
    if kind not in TERMINATE_KINDS:
        raise CloseoutError(422, "只能选终止或提前结项")
    if not reason.strip():
        raise CloseoutError(422, f"请填写{TERMINATE_KINDS[kind]}原因")
    today = today or clock.today()
    p.terminated_on, p.terminate_reason, p.terminate_kind = today, reason, kind
    p.paused_on, p.pause_reason = None, ""
    p.deletion_due_on = retention.add_months(today, p.retention_months)
    closed = 0
    for c in db.scalars(select(Confirmation).where(Confirmation.project_id == p.id, Confirmation.status == "open")):
        c.status, c.resolution = "resolved", TERMINATED_NOTE
        closed += 1
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code,
                 reason_len=len(reason), kind=kind, closed_cards=closed, deletion_due_on=p.deletion_due_on.isoformat())
    db.commit()
    return p


def _cycle(p: Project) -> dict:
    from .kb_precheck import need_by

    start = p.early_start_on or p.created_at.date()
    if p.accepted_on:
        end, src = p.accepted_on, "accepted"
    elif p.terminated_on:
        end, src = p.terminated_on, "terminated"
    else:
        end, src = clock.today(), "today"
    planned, actual = (need_by(p) - start).days, (end - start).days
    return {"start": start.isoformat(), "end": end.isoformat(), "end_source": src, "planned_days": planned,
            "actual_days": actual, "delta_days": actual - planned,
            "plan_source": "立项日期 + 计划周数（主计划 A100 上线后改取主计划）"}


def _edit_rate(db: Session, p: Project) -> dict:
    """B73 签署时已记的各章签字前改动率；同一交付件重签只取最后一次。"""
    from ..kb.sign_calibration import ACTION

    last: dict = {}
    for detail in db.scalars(select(AuditLog.detail).where(AuditLog.action == ACTION, AuditLog.result == "recorded",
                                                            AuditLog.project_code == p.code).order_by(AuditLog.id)):
        try:
            x = json.loads(detail or "{}")
        except ValueError:
            continue
        last[x.get("ref", x.get("deliverable"))] = x
    per: list[dict] = []
    allr: list[float] = []
    for x in last.values():
        rates = []
        for v in (x.get("chapters") or {}).values():
            try:
                rates.append(float(v[1]))
            except (TypeError, ValueError, IndexError):
                continue
        if rates:
            allr += rates
            per.append({"code": str(x.get("deliverable", "")), "rate": round(sum(rates) / len(rates), 4)})
    per.sort(key=lambda d: d["code"])
    return {"rate": round(sum(allr) / len(allr), 4) if allr else None, "chapters": len(allr), "deliverables": per}


def _rework(db: Session, p: Project) -> dict:
    """#2432：每份已提交过的交付件平均被退回次数（sign_offs.action=return，同季度评审“返工次数”口径）。"""
    from ..models import SignOff

    rows = db.execute(select(SignOff.deliverable_id, SignOff.action).where(SignOff.project_id == p.id)).all()
    submitted = {d for d, a in rows if a == "submit"}
    returns = sum(a == "return" and d in submitted for d, a in rows)
    return {"avg_rounds": round(returns / len(submitted), 2) if submitted else None, "materials": len(submitted)}


BACKFLOW_KINDS = ("kickoff", "midterm", "review", "closing", "monthly")   # 客户会议；现场访谈与调研场次不算回流时效


def _backflow(db: Session, p: Project) -> dict:
    """#2432：客户会议会后（day，没有取建会时间）到一键提交回流（reflowed_at）的平均天数；未提交的不计。"""
    from ..models import Meeting

    days = [(r.date() - (d or c.date())).days for d, c, r in db.execute(
        select(Meeting.day, Meeting.created_at, Meeting.reflowed_at).where(
            Meeting.project_id == p.id, Meeting.kind.in_(BACKFLOW_KINDS), Meeting.reflowed_at.is_not(None)))]
    return {"avg_days": round(sum(days) / len(days), 1) if days else None, "count": len(days)}


def retro_summary(db: Session, p: Project) -> dict:
    """六期 A121：复盘页的数字（实际周期、签字前改动率、变更单数；#2432 加返工轮次、回流时效），只出数字不出正文。"""
    from ..models import ChangeOrder

    status = list(db.scalars(select(ChangeOrder.status).where(ChangeOrder.project_id == p.id)))
    return {"cycle": _cycle(p), "edit_rate": _edit_rate(db, p),
            "change_orders": {"total": len(status), "effective": sum(s == "effective" for s in status)},
            "rework": _rework(db, p), "backflow": _backflow(db, p)}


def _archive(db: Session, p: Project, dels: list[Deliverable], proofs: list[dict]) -> dict:
    """#1230 归档包内容（54-v4 收尾 › 归档）：终版交付件、签字页、外发登记三项只出数字。"""
    from . import client_files

    return {"deliverables_signed": sum(d.status == "signed" for d in dels), "deliverables_total": len(dels),
            "sign_proofs": len(proofs), "exports": len(client_files.ledger(db, p)["exports"])}


# ---- #1230（D14，负责人 2026-12-06 / 12-11）：客户回访固定 5 题，交付总监回访 ----
REVISIT_ACTION = "closeout.revisit"
REVISIT_QUESTIONS = [("pro", "专业度"), ("usable", "交付件能直接用"), ("comm", "响应与沟通"),
                     ("burden", "对日常工作的打扰"), ("recommend", "是否愿意推荐")]
REVISIT_SCORED = ("pro", "usable", "comm", "burden")
# 去标识要点只用固定选项，不收自由文本（审计和库里都不会有客户原文）
REVISIT_POINTS = {"training": "希望增加宣贯或培训", "usable": "交付件需更贴合日常使用", "pace": "节奏或会议安排",
                  "comm": "沟通响应", "scope": "希望扩大范围（转后续机会）", "other": "其他（会上口头，未记录）"}


def _can_revisit(db: Session, user: User, p: Project) -> bool:
    m = membership(db, p.id, user.id)
    return m is not None and (m.project_role == PROJECT_MANAGER or PROJECT_LEAD in roles_of(db, user.id))


def revisit_info(db: Session, p: Project, user: User | None = None) -> dict:
    rec = None
    detail = db.scalar(select(AuditLog.detail).where(
        AuditLog.project_code == p.code, AuditLog.action == REVISIT_ACTION, AuditLog.result == "allowed")
        .order_by(AuditLog.id.desc()).limit(1))
    if detail:
        d = json.loads(detail)
        sc, rec_ok = d.get("scores") or {}, bool(d.get("recommend"))
        rec = {"scores": sc, "recommend": rec_ok, "points": list(d.get("points") or []),
               "radar": [int(sc.get(k, 0)) * 20 for k in REVISIT_SCORED] + [100 if rec_ok else 0]}
    return {"questions": [{"key": k, "text": t} for k, t in REVISIT_QUESTIONS],
            "points": [{"key": k, "text": t} for k, t in REVISIT_POINTS.items()], "record": rec,
            "can_edit": None if user is None else _can_revisit(db, user, p)}


def record_revisit(db: Session, user: User, p: Project, scores: dict[str, int], recommend: bool,
                   points: list[str]) -> dict:
    """交付总监（业务负责人角色）或项目经理登记回访；只记评分与固定选项。"""
    if not _can_revisit(db, user, p):
        audit.record(db, actor=user.username, action=REVISIT_ACTION, result="denied", project_code=p.code,
                     reason="not_allowed")
        raise CloseoutError(403, "客户回访由交付总监或项目经理登记")
    if set(scores) != set(REVISIT_SCORED) or any(not 1 <= int(v) <= 5 for v in scores.values()):
        raise CloseoutError(422, "前四题各打 1～5 分")
    if any(x not in REVISIT_POINTS for x in points):
        raise CloseoutError(422, "改进要点只能从固定选项里选（不记客户原文）")
    audit.record(db, actor=user.username, action=REVISIT_ACTION, result="allowed", project_code=p.code,
                 scores={k: int(scores[k]) for k in REVISIT_SCORED}, recommend=bool(recommend),
                 points=sorted(set(points)))
    return revisit_info(db, p, user)


def _survey_rewrites(db: Session, p: Project) -> list[tuple[str, str, str]]:
    """A105 调研准备里人工改过的题面（标准版 → 本项目版）：[(题号, 控制点, 去标识正文)]，过不了机密级检测的不出。"""
    try:
        from ..models.survey import SurveyPrepItem  # type: ignore[attr-defined]
    except ImportError:
        return []
    out = []
    for it in db.scalars(select(SurveyPrepItem).where(
            SurveyPrepItem.project_id == p.id, SurveyPrepItem.kind == "question", SurveyPrepItem.status == "active",
            SurveyPrepItem.std_text != "", SurveyPrepItem.rewritten.is_(False)).order_by(SurveyPrepItem.code)):
        if it.text.strip() == it.std_text.strip():
            continue
        text = _deid(f"- 标准题面：{it.std_text}\n- 本项目改写：{it.text}", p.code)
        if not guard.check(text).blocked:
            out.append((it.code, it.control or "", text))
    return out


def _baseline_sig(p: Project, qcode: str, text: str) -> str:
    return hashlib.sha256("|".join(("retro", p.code, qcode, text)).encode("utf-8")).hexdigest()[:16]


def baseline_candidates(db: Session, p: Project, propose: bool = False) -> int:
    """#1879：结项程序自动做基线比对——题库改写出“产品基线升版候选”卡（待业务负责人审批，不生效）；返回本项目已生成条数。
    严格保护、未同意经验积累不生成、不计（AC-strict-05）；同一题同一改写同一指纹，不重复出卡。"""
    from ..models import RuntimeConfigItem
    from ..services import owner_gate

    if p.tier == "strict" or not p.flowback_allowed:
        return 0
    rows = _survey_rewrites(db, p)
    if not rows:
        return 0
    from ..models import ProjectConfig

    target = db.scalar(select(ProjectConfig.product).where(ProjectConfig.project_id == p.id)) or "未定产品"
    sigs = []
    for qcode, control, text in rows:
        sig = _baseline_sig(p, qcode, text)
        sigs.append(owner_gate.TPL + sig)
        if propose:
            owner_gate.propose_template(db, owner_gate.PLATFORM, sig, {
                "target": target, "trigger": BASELINE_TRIGGER, "kind": BASELINE_KIND, "draft": text,
                "basis": [control] if control else [], "agent": ""})
    return len(set(db.scalars(select(RuntimeConfigItem.key).where(RuntimeConfigItem.key.in_(sigs)))))


def _objections(db: Session, p: Project) -> tuple[list[dict], int]:
    """已落地的客户异议应答（项目材料）→ “异议应答”候选；换项目代号、过机密级检测。"""
    from ..models import ChatLanding

    out, blocked = [], 0
    for x in db.scalars(select(ChatLanding).where(ChatLanding.project_id == p.id, ChatLanding.kind == "objection",
                                                  ChatLanding.status == "landed").order_by(ChatLanding.id)):
        text = _deid((x.text or "").strip(), p.code)
        if not text:
            continue
        if guard.check(text).blocked:
            blocked += 1
            continue
        where = f"（{x.deliverable_code}）" if x.deliverable_code else ""
        out.append({"id": f"OBJ-{x.id}", "deliverable": x.deliverable_code, "kind_name": "异议应答",
                    "title": f"异议应答{where}：{text.splitlines()[0][:40]}", "text": text})
    return out, blocked


def _golden(db: Session, p: Project, signed: dict[str, str]) -> list[dict]:
    """签字前改动率 ≤ GOLDEN_MAX_RATE 的已签署交付件 → “黄金样例候选”（只出编号与改动率，认可在入库第 8 步）。"""
    out = []
    for d in _edit_rate(db, p)["deliverables"]:
        title = signed.get(d["code"])
        if title is None or d["rate"] > GOLDEN_MAX_RATE:
            continue
        name = _deid(title, p.code)
        out.append({"id": f"GLD-{d['code']}", "deliverable": d["code"], "kind_name": "黄金样例候选",
                    "title": f"黄金样例候选：{d['code']}《{name}》",
                    "text": f"终稿 {d['code']}《{name}》签字前改动率 {round(d['rate'] * 100)}%，"
                            "建议作黄金样例；由知识专家在入库第 8 步认可一次。"})
    return out


def retro_info(db: Session, p: Project) -> dict:
    from ..kb import cite_archive

    flow = cite_archive.upload_outcome(db, p.retro_upload_id) if p.retro_upload_id else None
    return {"state": p.retro_state, "reason": p.retro_reason, "by": p.retro_by,
            "at": p.retro_at.isoformat() if p.retro_at else None, "upload_id": p.retro_upload_id,
            "previewed": p.retro_previewed_at is not None,
            "can_submit": p.flowback_allowed and p.tier != "strict",
            "kinds": list(RETRO_KINDS), "baseline_candidates": baseline_candidates(db, p), "flow": flow}


def _require_manager(db: Session, user: User, p: Project, action: str) -> None:
    require_manager(db, user, p, "只有本项目的项目经理能做结项复盘", err=CloseoutError, action=action, commit=True)
    if p.deleted_at is not None:
        raise CloseoutError(409, "项目资料已删除")
    if p.retro_state:
        raise CloseoutError(409, "结项复盘已提交或已跳过")


def _require_consent(p: Project) -> None:
    if p.tier == "strict":
        raise CloseoutError(409, "严格保护资料不出现场，只能选“本项目无可沉淀”")
    if not p.flowback_allowed:
        raise CloseoutError(409, "客户未同意或已撤回去标识经验积累，只能选“本项目无可沉淀”")


def _deid(text: str, code: str) -> str:
    return text.replace(code, "【客户】") if code else text


def _item_text(cand: dict) -> str:
    lines = []
    for c in cand["changes"]:
        if c["before"]:
            lines.append(f"- 初稿：{c['before']}")
        if c["after"]:
            lines.append(f"- 签署稿：{c['after']}")
    return "\n".join(lines)


def preview(db: Session, user: User, p: Project) -> dict:
    """第 1 步：列出将交给知识中心的去标识候选（不落库正文，只记预览时间）。"""
    from . import revision_mining

    action = "project.retro_preview"
    _require_manager(db, user, p, action)
    _require_consent(p)
    items: list[dict] = []
    blocked = 0
    signed: dict[str, str] = {}
    for d in sorted(p.deliverables, key=lambda x: x.code):
        if d.status != "signed":
            continue
        signed[d.code] = d.title
        cands, counts, _ = revision_mining.collect(db, p, d)
        blocked += counts["blocked"]
        for c in cands:
            kind = MINING_KIND[c["kind"]]
            items.append({"id": f"{d.code}-{c['section']}-{c['kind']}", "deliverable": d.code, "kind_name": kind,
                          "title": kind + c["title"][len(c["kind_name"]):], "text": _item_text(c)})
    objections, ob_blocked = _objections(db, p)
    items += objections + _golden(db, p, signed)
    blocked += ob_blocked
    order = {k: n for n, k in enumerate(RETRO_KINDS)}
    items.sort(key=lambda i: order[i["kind_name"]])
    baseline = baseline_candidates(db, p, propose=True)    # 基线比对程序自动做（7.4），不进候选
    p.retro_previewed_at = utcnow()
    db.commit()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code,
                 items=len(items), blocked=blocked, baseline=baseline)
    return {"items": items, "blocked": blocked, "retro": retro_info(db, p)}


def submit(db: Session, user: User, p: Project, items: list[dict], note: str = "") -> dict:
    """第 2 步：预览后提交知识中心；项目经理确认去标识并担责。"""
    from ..kb import intake

    action = "project.retro_submit"
    _require_manager(db, user, p, action)
    _require_consent(p)
    if p.retro_previewed_at is None:
        raise CloseoutError(409, "先预览去标识结果，再提交知识中心")
    rows = [(_deid(i.get("title", "").strip(), p.code), _deid(i.get("text", "").strip(), p.code)) for i in items]
    rows = [(t, x) for t, x in rows if t or x]
    note = _deid(note.strip(), p.code)
    if len(note) > NOTE_MAX:
        raise CloseoutError(422, f"心得最多 {NOTE_MAX} 字")
    from . import retro                              # #1339：三问与团队补充一并拼进投料
    extra = [(t, _deid(x, p.code)) for t, x in retro.submission_sections(db, p)]
    if not rows and not note and not extra:
        raise CloseoutError(422, "没有勾选要提交的内容；无可沉淀请选“本项目无可沉淀”并写理由")
    lines = ["# 结项复盘候选", "", "来源：项目沉淀（结项复盘，四期 A38），项目经理已预览并确认去标识，待知识审核。", ""]
    for t, x in rows:
        lines += [f"## {t or '（无标题）'}", "", x, ""]
    if note:
        lines += ["## 心得", "", note, ""]
    for t, x in extra:
        lines += [f"## {t}", "", x, ""]
    md = "\n".join(lines)
    g = guard.check(md)
    if g.blocked:
        kinds = sorted({f.kind for f in g.findings})
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=p.code,
                     reason="guard", categories=kinds, items=len(rows))
        raise CloseoutError(422, g.summary() + "，请删改后再提交")
    try:
        res = intake.submit(db, user, RETRO_FILE, md.encode("utf-8"), "text/markdown", project=p.code)
    except intake.IntakeError as e:
        raise CloseoutError(e.status, e.detail if isinstance(e.detail, str) else "投料被拒收") from e
    p.retro_state, p.retro_at, p.retro_by, p.retro_upload_id = "submitted", utcnow(), user.username, res.upload.id
    db.commit()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code,
                 items=len(rows), note_len=len(note), answers=len(extra), chars=len(md), upload_id=res.upload.id,
                 deid_confirmed_by=user.username)
    return {"retro": retro_info(db, p)}


def skip(db: Session, user: User, p: Project, reason: str) -> dict:
    """本项目无可沉淀：须写理由，计入跳过率。"""
    action = "project.retro_skip"
    _require_manager(db, user, p, action)
    reason = reason.strip()
    if not reason:
        raise CloseoutError(422, "请写明本项目无可沉淀的理由")
    if guard.check(reason).blocked:
        raise CloseoutError(422, "理由里有机密级内容，请删改后再提交")
    baseline_candidates(db, p, propose=True)          # #1879：跳过也照常做基线比对（严格保护、未同意不做）
    p.retro_state, p.retro_reason, p.retro_at, p.retro_by = "skipped", reason, utcnow(), user.username
    db.commit()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code,
                 reason_len=len(reason), consent=p.flowback_allowed, tier=p.tier)
    return {"retro": retro_info(db, p)}
