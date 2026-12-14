"""去标识流程：规则替换 → 脱敏审查 Agent 复查 + 工具层检测（C7，接 guard，只能更严）→ 人工确认。

1. 解析完成后，后台任务 kb.deid 自动跑第一轮（规则 + Agent 复查），生成去标识报告（待确认）。
2. 复核人（知识管理员）看报告和去标识后的预览；发现漏网的名称时，带补充词重跑（同步执行，补充词不保存、
   不写审计，只记个数）。
3. 复核人确认：
   - 通过：报告 passed；投料改用去标识后的文件名；**原件和未去标识的解析结果从对象存储删除**，只留去标识后正文。
   - 退回：报告 rejected；原件、解析结果、去标识结果全部删除。
   复核人必须是知识管理员，且不能是上传者本人（与知识发布的双人审核一致）。
4. 六期 B52 自动化：后台第一轮结论干净（通过 / 低风险、Agent 已复查、无组合风险和人工确认项、非低置信识别件）
   且未被抽中抽检（按上传哈希确定、比例 KB_DEID_SAMPLE_RATE）的，由系统自动通过；其余照旧推人工确认（例外卡）。
5. 六期 B52②：通过后入队 kb.intake_draft，由知识库建设 Agent 自动拆条目建草稿（app/kb/intake_draft.py）。
6. 六期 B62 例外分级：只涉及人名、规模、区间的低风险例外由知识管理员一步处置；涉及客户/机构名称、残余风险高
   或 Agent 未完成复查的（needs_owner），管理员通过后进 owner_pending，由咨询业务负责人第二步批准才生效
   （负责人≠管理员≠上传者）；退回一步生效。负责人另看一步处置的周汇总（weekly）。
7. 六期 #969 AD33：上传者之外没有在用的知识管理员时（单管理员部署），待确认件自动转咨询业务负责人审批卡，
   由负责人（≠上传者）一步确认，不再卡死。
报告、审计、日志都不记原文和“原文 → 占位符”对照（sanitizer.md“边界与禁止”）。
"""
from __future__ import annotations

import json
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..core import audit
from ..core.config import get_settings
from ..core.db import SessionLocal, utcnow
from ..core.permissions import KNOWLEDGE_ADMIN, PROJECT_LEAD, roles_of
from ..models import KbDeidReport, KbUpload, User, UserRole
from ..services import jobs, storage
from . import deid, deid_agent, deid_check, intake_draft, parse  # noqa: F401  intake_draft 注册 kb.intake_draft
from .intake import AREA

PENDING, PASSED, REJECTED, SUPERSEDED = "pending", "passed", "rejected", "superseded"
OWNER_PENDING = "owner_pending"     # B62：管理员已通过，待咨询业务负责人批准
OWNER_WORDS = ("客户", "机构", "单位", "公司", "名称")
AUTO_ACTOR = "system:deid-auto"


class DeidFlowError(ValueError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _sections(up: KbUpload) -> list[tuple[str, str]]:
    if not up.parsed_key or up.raw_deleted_at:
        raise DeidFlowError(409, "解析结果不存在或原件已删除，不能再做去标识")
    data = json.loads(storage.get(AREA, up.parsed_key))
    return [(s["heading"], s["text"]) for s in data["sections"]]


def _scrub(texts: list[str], terms: list[deid.Term]) -> list[str]:
    """把 Agent 写的风险描述也过一遍替换，避免名称进报告。"""
    return [deid.deidentify([("", t)], "x", terms).sections[0][1] for t in texts]


def latest_report(db: Session, upload_id: int) -> KbDeidReport | None:
    return db.scalars(select(KbDeidReport).where(KbDeidReport.upload_id == upload_id)
                      .order_by(KbDeidReport.id.desc()).limit(1)).first()


def latest_reports(db: Session, upload_ids: list[int]) -> dict[int, KbDeidReport]:
    """#1403：多份投料各自最近一份报告，一条 SQL 读齐（我的任务不逐份查）。"""
    out: dict[int, KbDeidReport] = {}
    if upload_ids:
        for r in db.scalars(select(KbDeidReport).where(KbDeidReport.upload_id.in_(upload_ids))
                            .order_by(KbDeidReport.id.desc())):
            out.setdefault(r.upload_id, r)
    return out


def reject_reasons(db: Session, upload_ids: list[int]) -> dict[int, str]:
    """#1129 投料箱“退回加一句原因”：每份投料最近一份已退回报告的审核意见，只取第一句（≤60 字）。"""
    if not upload_ids:
        return {}
    out: dict[int, str] = {}
    for up_id, comment in db.execute(select(KbDeidReport.upload_id, KbDeidReport.comment)
                                     .where(KbDeidReport.upload_id.in_(upload_ids), KbDeidReport.status == REJECTED)
                                     .order_by(KbDeidReport.id.desc())).tuples():
        if up_id is not None and up_id not in out:
            out[up_id] = _first_sentence(comment or "")
    return out


def _first_sentence(text: str) -> str:
    text = text.strip()
    for i, ch in enumerate(text):
        if ch in "。！？；\n":
            return text[: i + (ch != "\n")].strip()[:60]
    return text[:60]


def run(db: Session, up: KbUpload, actor: str, extra_terms: list[deid.Term] | None = None) -> KbDeidReport:
    if up.status not in ("parsed", "deid_pending"):
        raise DeidFlowError(409, "当前状态不能做去标识")
    sections = _sections(up)
    human = list(extra_terms or [])
    first = deid.deidentify(sections, up.filename, human)
    agent = deid_agent.review(db, "\n\n".join(f"{h}\n{b}" for h, b in first.sections), actor, up.id)
    terms = human + agent.residual_terms
    result = deid.deidentify(sections, up.filename, terms) if agent.residual_terms else first

    chunks = parse.chunk([parse.Section(h, b) for h, b in result.sections])
    body = {"filename": result.filename, "sections": [{"heading": h, "text": b} for h, b in result.sections],
            "chunks": [{"heading": c.heading, "text": c.text} for c in chunks]}
    key = up.object_key.rsplit("/", 1)[0] + f"/deid-{utcnow().strftime('%Y%m%d%H%M%S%f')}.json"
    storage.put(AREA, key, json.dumps(body, ensure_ascii=False).encode(), "application/json")

    db.execute(update(KbDeidReport).where(KbDeidReport.upload_id == up.id,
                                          KbDeidReport.status.in_((PENDING, OWNER_PENDING)))
               .values(status=SUPERSEDED))
    # 工具层检测（C7）：对去标识后的全文做机密级检测和直接标识复查，结论与 Agent 取更严的一方
    tool = deid_check.check("\n\n".join(f"{h}\n{b}" for h, b in result.sections) + "\n" + result.filename)
    merged = deid_check.merge(agent, tool)
    risks = agent.combination_risks
    descs = _scrub([r["description"] for r in risks] + [r["handling"] for r in risks] + merged.manual_items, terms)
    n = len(risks)
    report = KbDeidReport(
        upload_id=up.id, replacements=[r.to_json() for r in result.replacements], residual_findings=[],
        status=PENDING, created_by=actor, total=result.total, agent_status=agent.status, agent_note=agent.note,
        conclusion=merged.conclusion, risk_level=merged.risk_level,
        combination_risks=[{"description": descs[i], "handling": descs[n + i]} for i in range(n)],
        manual_items=descs[2 * n:], deid_key=key, safe_filename=result.filename[:255])
    db.add(report)
    up.status = "deid_pending"
    db.commit()
    audit.record(db, actor=actor, action="kb.deid", result="allowed", upload_id=up.id, report_id=report.id,
                 replacements=result.total, extra_terms=len(human), agent_terms=len(agent.residual_terms),
                 agent_status=agent.status, conclusion=merged.conclusion,
                 tool_conclusion=tool.conclusion, tool_guard=len(tool.guard_labels),
                 tool_identifiers=sum(tool.identifiers.values()))
    return report


def preview(report: KbDeidReport, limit: int = 20) -> list[dict]:
    if not report.deid_key or report.status == REJECTED:
        return []
    return json.loads(storage.get(AREA, report.deid_key)).get("chunks", [])[:limit]


def needs_owner(report: KbDeidReport) -> bool:
    """B62：例外涉及客户/机构名称、残余风险高、Agent 未完成复查 → 两步；只涉及人名、规模、区间 → 一步（宁可多两步）。"""
    if report.risk_level == "高" or report.agent_status != "ok":
        return True
    texts = list(report.manual_items or []) + [f"{r.get('description', '')} {r.get('handling', '')}"
                                                for r in report.combination_risks or []]
    return any(w in t for t in texts for w in OWNER_WORDS)


def knowledge_admins(db: Session) -> set[str]:
    """在用的知识管理员账号。"""
    return set(db.scalars(select(User.username).join(UserRole, UserRole.user_id == User.id)
                          .where(UserRole.role_code == KNOWLEDGE_ADMIN, User.is_active.is_(True))))


def to_lead(db: Session, up: KbUpload, admins: set[str] | None = None) -> bool:
    """AD33：待确认件的上传者之外没有在用的知识管理员 → 转咨询业务负责人审批。"""
    return up.status == "deid_pending" and not ((knowledge_admins(db) if admins is None else admins) - {up.uploaded_by})


def to_lead_ids(db: Session) -> set[int]:
    """AD33：转负责人审批的待确认件（不含已在 owner_pending 的两步件）。"""
    admins = knowledge_admins(db)
    owner = owner_pending_ids(db)
    return {u.id for u in db.scalars(select(KbUpload).where(KbUpload.status == "deid_pending"))
            if u.id not in owner and to_lead(db, u, admins)}


def decide(db: Session, up: KbUpload, reviewer: User, decision: str, comment: str) -> KbDeidReport:
    report = latest_report(db, up.id)
    if report is not None and report.status == OWNER_PENDING and up.status == "deid_pending":
        return _owner_decide(db, up, report, reviewer, decision, comment)
    if (report is not None and report.status == PENDING and to_lead(db, up)
            and KNOWLEDGE_ADMIN not in roles_of(db, reviewer.id)):
        return _lead_decide(db, up, report, reviewer, decision, comment)
    if KNOWLEDGE_ADMIN not in roles_of(db, reviewer.id):
        raise DeidFlowError(403, "只有知识管理员能确认去标识结果")
    if reviewer.username == up.uploaded_by:
        audit.record(db, actor=reviewer.username, action="kb.deid_decision", result="blocked", upload_id=up.id,
                     reason="self_review")
        raise DeidFlowError(403, "不能确认自己上传的资料，请由另一位知识管理员确认")
    if report is None or report.status != PENDING or up.status != "deid_pending":
        raise DeidFlowError(409, "没有待确认的去标识报告")
    if decision not in ("pass", "reject"):
        raise DeidFlowError(422, "decision 只能是 pass 或 reject")
    if decision == "pass" and report.conclusion == "退回":
        raise DeidFlowError(409, "脱敏审查 Agent 结论为退回，不能直接通过；请补充替换词重跑，或退回")
    if decision == "pass" and needs_owner(report):
        report.status = OWNER_PENDING
        report.reviewed_by, report.reviewed_at, report.comment = reviewer.username, utcnow(), comment[:1000]
        db.commit()
        audit.record(db, actor=reviewer.username, action="kb.deid_decision", result="allowed", upload_id=up.id,
                     report_id=report.id, decision="pass", stage="admin", next="owner")
        return report
    return _apply(db, up, report, decision, reviewer.username, comment)


def _owner_decide(db: Session, up: KbUpload, report: KbDeidReport, reviewer: User, decision: str,
                  comment: str) -> KbDeidReport:
    if PROJECT_LEAD not in roles_of(db, reviewer.id):
        raise DeidFlowError(403, "这份资料的例外涉及客户或机构，需咨询业务负责人批准")
    if reviewer.username in (up.uploaded_by, report.reviewed_by):
        audit.record(db, actor=reviewer.username, action="kb.deid_decision", result="blocked", upload_id=up.id,
                     reason="same_person")
        raise DeidFlowError(403, "批准人不能是上传者或已确认的知识管理员，请由另一位咨询业务负责人批准")
    if decision not in ("pass", "reject"):
        raise DeidFlowError(422, "decision 只能是 pass 或 reject")
    admin = report.reviewed_by
    note = f"知识管理员 {admin} 已确认；负责人：{comment}" if comment else f"知识管理员 {admin} 已确认"
    return _apply(db, up, report, decision, reviewer.username, note)


def _lead_decide(db: Session, up: KbUpload, report: KbDeidReport, reviewer: User, decision: str,
                 comment: str) -> KbDeidReport:
    """AD33：无第二位知识管理员时由咨询业务负责人一步确认（负责人≠上传者；Agent 结论退回仍不能直接通过）。"""
    if PROJECT_LEAD not in roles_of(db, reviewer.id):
        raise DeidFlowError(403, "只有知识管理员能确认去标识结果")
    if reviewer.username == up.uploaded_by:
        audit.record(db, actor=reviewer.username, action="kb.deid_decision", result="blocked", upload_id=up.id,
                     reason="self_review")
        raise DeidFlowError(403, "不能确认自己上传的资料，请由另一位咨询业务负责人确认")
    if decision not in ("pass", "reject"):
        raise DeidFlowError(422, "decision 只能是 pass 或 reject")
    if decision == "pass" and report.conclusion == "退回":
        raise DeidFlowError(409, "脱敏审查 Agent 结论为退回，不能直接通过；请补充替换词重跑，或退回")
    note = f"无其他知识管理员，转负责人确认：{comment}" if comment else "无其他知识管理员，转负责人确认"
    return _apply(db, up, report, decision, reviewer.username, note)


def owner_pending_ids(db: Session) -> set[int]:
    return set(db.scalars(select(KbDeidReport.upload_id).where(KbDeidReport.status == OWNER_PENDING)))


def weekly(db: Session, days: int = 7) -> dict:
    """B62 周汇总：近 N 天已处置的去标识件数与类别计数（只有计数，不含原文和占位符对照）。"""
    since = utcnow() - timedelta(days=days)
    rows = db.scalars(select(KbDeidReport).where(KbDeidReport.status.in_((PASSED, REJECTED)),
                                                 KbDeidReport.reviewed_at >= since)).all()
    out = {"days": days, "total": len(rows), "passed": 0, "rejected": 0, "auto": 0, "one_step": 0,
           "two_step": 0, "categories": {}}
    for r in rows:
        out["passed" if r.status == PASSED else "rejected"] += 1
        if r.reviewed_by == AUTO_ACTOR:
            out["auto"] += 1
        elif r.status == PASSED and needs_owner(r):
            out["two_step"] += 1
        else:
            out["one_step"] += 1
        for x in r.replacements or []:
            c = str(x.get("category", ""))
            out["categories"][c] = out["categories"].get(c, 0) + int(x.get("count", 0))
    return out


def _sampled(up: KbUpload, rate: float) -> bool:
    """按上传哈希确定是否抽中（可复现，不用随机数）。"""
    return rate >= 1 or (rate > 0 and int((up.sha256 or "0")[:8].ljust(8, "0"), 16) / 0xFFFFFFFF < rate)


def _holds(up: KbUpload, report: KbDeidReport) -> list[str]:
    """不能自动通过的原因（规则 + 脱敏 Agent + 工具，不看抽检和开关）；空 = 干净。只出类别和已去原文的事项。"""
    out: list[str] = []
    if report.agent_status != "ok":
        out.append(f"脱敏审查 Agent {'未复查' if report.agent_status == 'skipped' else '复查失败'}"
                   + (f"（{report.agent_note}）" if report.agent_note else ""))
    if report.conclusion != "通过" or report.risk_level != "低":
        out.append(f"审查结论“{report.conclusion or '无'}”、风险{report.risk_level or '未定'}")
    if report.combination_risks:
        out.append(f"组合识别风险 {len(report.combination_risks)} 项")
    if report.manual_items:
        items = "；".join(str(x)[:80] for x in report.manual_items[:2])
        out.append(f"需人工确认 {len(report.manual_items)} 项：{items}")
    if not out:
        conf = json.loads(storage.get(AREA, up.parsed_key)).get("ocr_confidence")
        if conf is not None and conf < get_settings().kb_ocr_min_confidence:
            out.append("文字识别置信度低")
    return out


def _clean(up: KbUpload, report: KbDeidReport) -> bool:
    """规则 + 脱敏 Agent + 工具都干净（不看抽检）。"""
    if not get_settings().kb_deid_auto_pass or report.status != PENDING:
        return False
    return not _holds(up, report)


def pending_reason(up: KbUpload, report: KbDeidReport | None) -> str:
    """#906：去标识为什么停在待确认（投料列表、例外卡写明），不含原文。"""
    if up.status != "deid_pending" or report is None:
        return ""
    s = get_settings()
    if report.status == OWNER_PENDING:
        return "知识管理员已通过；例外涉及客户或机构，待咨询业务负责人批准"
    if not s.kb_deid_auto_pass:
        return "已关闭自动通过（KB_DEID_AUTO_PASS=false），逐份人工确认"
    holds = _holds(up, report)
    if holds:
        return "未自动通过：" + "；".join(holds)
    if report.created_by != up.uploaded_by:
        return "补充替换词重跑后的报告不自动通过，需知识管理员确认"
    if _sampled(up, s.kb_deid_sample_rate):
        return (f"机器结论干净，被随机抽检（比例 {s.kb_deid_sample_rate:.0%}）；"
                f"确认无误即通过，{s.kb_deid_sample_keep_days} 天内未检按机器结论通过")
    return "等待后台处理"


def auto_pass_ok(up: KbUpload, report: KbDeidReport) -> bool:
    return _clean(up, report) and not _sampled(up, get_settings().kb_deid_sample_rate)


def expire_samples(db: Session) -> int:
    """抽中抽检的原件最多留 KB_DEID_SAMPLE_KEEP_DAYS 天（负责人 2026-12-05“按建议”，红线 5）：
    超时未检的按机器结论通过、删原件，审计记“超时未检”（不记原文）。有问题的例外件不在此列，仍等人处理。"""
    days = get_settings().kb_deid_sample_keep_days
    cutoff = utcnow() - timedelta(days=days)
    done = 0
    for up in db.scalars(select(KbUpload).where(KbUpload.status == "deid_pending",
                                                KbUpload.created_at < cutoff)).all():
        report = latest_report(db, up.id)
        if report is None or not up.parsed_key or not _clean(up, report):
            continue
        audit.record(db, actor=AUTO_ACTOR, action="kb.deid_sample_timeout", result="allowed", upload_id=up.id,
                     report_id=report.id, keep_days=days)
        _apply(db, up, report, "pass", AUTO_ACTOR, f"抽检超时未检（{days} 天），按机器结论通过，原件已删")
        done += 1
    return done


def _apply(db: Session, up: KbUpload, report: KbDeidReport, decision: str, actor: str,
           comment: str) -> KbDeidReport:
    raw_keys = [up.object_key, up.parsed_key]
    old_deid = db.scalars(select(KbDeidReport.deid_key).where(KbDeidReport.upload_id == up.id,
                                                             KbDeidReport.id != report.id)).all()
    delete_keys = raw_keys + [k for k in old_deid if k] + ([report.deid_key] if decision == "reject" else [])
    for k in delete_keys:
        if k:
            storage.delete(AREA, k)
    report.status = PASSED if decision == "pass" else REJECTED
    report.reviewed_by, report.reviewed_at, report.comment = actor, utcnow(), comment[:1000]
    up.status = "deid_passed" if decision == "pass" else "deid_rejected"
    up.filename = report.safe_filename or up.filename
    up.raw_deleted_at = utcnow()
    db.commit()
    audit.record(db, actor=actor, action="kb.deid_decision", result="allowed", upload_id=up.id,
                 report_id=report.id, decision=decision, deleted_objects=len([k for k in delete_keys if k]),
                 auto=actor == AUTO_ACTOR)
    if decision == "pass" and get_settings().kb_intake_auto_draft:     # B52②：通过后自动起草条目草稿
        jobs.enqueue(db, "kb.intake_draft", {"upload_id": up.id}, created_by=actor)
    return report


@jobs.handler("kb.deid")
def _deid_job(payload: dict, ctx: jobs.JobContext) -> None:
    with SessionLocal() as db:
        up = db.get(KbUpload, int(payload["upload_id"]))
        if up is None:
            return                      # 投料已删除（去标识确认后清理），任务无事可做
        if up.status != "parsed":          # 已经做过（任务重复执行）或状态已变化
            return
        try:
            report = run(db, up, actor=up.uploaded_by)
            if auto_pass_ok(up, report):
                _apply(db, up, report, "pass", AUTO_ACTOR, "自动通过（B52）")
        except DeidFlowError as e:
            raise jobs.JobError(str(e), retry=False) from e
