"""四期 A31 ⑦项目终止、⑧结项清单（docs/人工职责清单.md“结项清单与项目终止”）。

结项清单：列出未签交付件、未关的卡、待复查（被标“需更新”）的章，逐项关闭后 ready=True。
项目终止：只有项目经理能做；停止自动推进（autoflow 跳过 terminated_on 非空的项目）、关闭全部待办卡，
保留期从终止日起算（到期删除仍走 deletion 的到期流程）。审计只记代号与原因长度，不记原因原文。

四期 A38 结项复盘（docs/交付链输入输出方案.md 8.3，两步提交，与结项分开），都只有项目经理能做：
1. 预览去标识结果 preview()：从已签署交付件的改稿差异（revision_mining.collect，项目代号已换【客户】、已过机密级检测）
   列出将交给知识中心的候选，界面上可改、可取消勾选；不同意经验积累（flowback_allowed=False）或严格档时不可用。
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
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date

from ..core.db import utcnow

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.permissions import PROJECT_MANAGER, membership
from ..models import AuditLog, Confirmation, Customization, Deliverable, DeliverableSection, Project, User
from ..services import guard
from . import retention

TERMINATED_NOTE = "项目终止，自动关闭"
OPEN_CUSTOMIZATION = ("proposed", "pending_pm")       # 未处理的修订指令 / 定制项
RETRO_FILE = "结项复盘候选.md"
ITEM_TITLE_MAX, ITEM_TEXT_MAX, ITEMS_MAX = 200, 4000, 50


class CloseoutError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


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


def checklist(db: Session, p: Project) -> dict:
    dels = list(db.scalars(select(Deliverable).where(Deliverable.project_id == p.id).order_by(Deliverable.id)))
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
    return {"acceptance_items": accept, "acceptance_unchecked": unticked, "sign_proofs": proofs, "acceptance_proof_missing": no_acceptance, "unsigned": unsigned, "open_cards": cards, "stale_sections": stale, "open_customizations": pending,
            "contract": contract, "retro": retro_info(p), **req,
            "ready": not (unsigned or cards or stale or pending or contract or no_acceptance or unticked
                          or req["open_change_orders"] or req["open_revisions"]) and bool(p.retro_state),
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
    today = today or date.today()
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


def retro_info(p: Project) -> dict:
    return {"state": p.retro_state, "reason": p.retro_reason, "by": p.retro_by,
            "at": p.retro_at.isoformat() if p.retro_at else None, "upload_id": p.retro_upload_id,
            "previewed": p.retro_previewed_at is not None,
            "can_submit": p.flowback_allowed and p.tier != "strict"}


def _require_manager(db: Session, user: User, p: Project, action: str) -> None:
    m = membership(db, p.id, user.id)
    if m is None or m.project_role != PROJECT_MANAGER:
        audit.record(db, actor=user.username, action=action, result="denied", project_code=p.code,
                     reason="not_manager")
        db.commit()
        raise CloseoutError(403, "只有本项目的项目经理能做结项复盘")
    if p.deleted_at is not None:
        raise CloseoutError(409, "项目资料已删除")
    if p.retro_state:
        raise CloseoutError(409, "结项复盘已提交或已跳过")


def _require_consent(p: Project) -> None:
    if p.tier == "strict":
        raise CloseoutError(409, "严格档资料不出现场，只能选“本项目无可沉淀”")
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
    for d in sorted(p.deliverables, key=lambda x: x.code):
        if d.status != "signed":
            continue
        cands, counts, _ = revision_mining.collect(db, p, d)
        blocked += counts["blocked"]
        for c in cands:
            items.append({"id": f"{d.code}-{c['section']}-{c['kind']}", "deliverable": d.code,
                          "kind_name": c["kind_name"], "title": c["title"], "text": _item_text(c)})
    p.retro_previewed_at = utcnow()
    db.commit()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code,
                 items=len(items), blocked=blocked)
    return {"items": items, "blocked": blocked, "retro": retro_info(p)}


def submit(db: Session, user: User, p: Project, items: list[dict]) -> dict:
    """第 2 步：预览后提交知识中心；项目经理确认去标识并担责。"""
    from ..kb import intake

    action = "project.retro_submit"
    _require_manager(db, user, p, action)
    _require_consent(p)
    if p.retro_previewed_at is None:
        raise CloseoutError(409, "先预览去标识结果，再提交知识中心")
    rows = [(_deid(i.get("title", "").strip(), p.code), _deid(i.get("text", "").strip(), p.code)) for i in items]
    rows = [(t, x) for t, x in rows if t or x]
    if not rows:
        raise CloseoutError(422, "没有勾选要提交的内容；无可沉淀请选“本项目无可沉淀”并写理由")
    lines = ["# 结项复盘候选", "", "来源：项目沉淀（结项复盘，四期 A38），项目经理已预览并确认去标识，待知识审核。", ""]
    for t, x in rows:
        lines += [f"## {t or '（无标题）'}", "", x, ""]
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
                 items=len(rows), chars=len(md), upload_id=res.upload.id, deid_confirmed_by=user.username)
    return {"retro": retro_info(p)}


def skip(db: Session, user: User, p: Project, reason: str) -> dict:
    """本项目无可沉淀：须写理由，计入跳过率。"""
    action = "project.retro_skip"
    _require_manager(db, user, p, action)
    reason = reason.strip()
    if not reason:
        raise CloseoutError(422, "请写明本项目无可沉淀的理由")
    if guard.check(reason).blocked:
        raise CloseoutError(422, "理由里有机密级内容，请删改后再提交")
    p.retro_state, p.retro_reason, p.retro_at, p.retro_by = "skipped", reason, utcnow(), user.username
    db.commit()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code,
                 reason_len=len(reason), consent=p.flowback_allowed, tier=p.tier)
    return {"retro": retro_info(p)}
