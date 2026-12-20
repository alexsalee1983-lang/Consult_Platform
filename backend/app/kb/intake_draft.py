"""六期 B52②：投料去标识通过后，知识建设与萃取 Agent 自动分类、拆条目、补元数据，建成草稿。

- 触发：去标识通过（人工确认或 B52① 自动通过）后入队 kb.intake_draft（KB_INTAKE_AUTO_DRAFT，默认开）。
- 输入只取去标识后的正文，先过机密级检测（guard），命中整份不发模型；按章节分段交 kb-builder，
  条目格式、条款号只取原文等校验与公开资料起草共用（app/kb/drafting.py run_segments）。
- 来源按投料定：填了来源项目的为“项目沉淀”，否则“专家萃取”；不会记成公开资料。
- 每条通过校验的条目建一版草稿：作者记为上传者，挂投料编号、去标识报告、投料批次（U<编号>）。
  上传者是知识专家或知识管理员时，以上传者名义自动提交进认可队列（走提交时的引用、投毒门禁，不过的留草稿）；
  **不自动发布**：公司做法、黄金样例照旧由非作者知识专家认可后发布（两人原则，上传者不能自审）。
- 任务重复执行时，这份投料已建过草稿就不再起草。审计只记个数，不记正文。
- #746（负责人 12-05“都同意”）：脱敏审查 / 知识建设与萃取 Agent 要的来源信息由平台带出，写进资料来源说明：
  来源行业取来源项目的行业，保密协议是否允许脱敏复用取授权台账“去标识经验积累同意（X.4）”；投料只有
  项目沉淀、专家萃取两种来源，都不是内部制度改造，不需要授权编号。客户已撤回同意、不同意回流或严格保护的
  明确不允许复用，不起草。推不出的**不拒草稿、不填默认值**：草稿保留，来源说明末尾标“待补字段：……”，
  不自动提交、人工提交也拦（review.submit），进上传人的我的任务（intake_fields），由上传人补齐（fill）。
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..agents import call
from ..core import audit
from ..core.db import SessionLocal
from ..models import KbDeidReport, KbUpload, KbVersion, Project, User
from ..services import gateway, guard, jobs, storage
from . import drafting, meta, parse, poison
from .files import Entry
from .intake import AREA, EXTERNAL_PREFIX
from .items import create_item

ACTOR = "system:kb-intake-draft"
RULES = (drafting.RULES
         .replace("从公开资料起草知识条目", "从去标识后的公司资料起草知识条目")
         .replace("输入是专家提供的**公开资料原文片段**",
                  "输入是已去标识的**公司内部资料片段**（项目沉淀或专家经验，名称已换成占位符，占位符照原样保留）")
         .replace("source_type: public", "source_type: （平台按投料填写，可不写）")
         + "\n5. 来源信息（来源行业、保密协议是否允许脱敏复用）由平台按来源项目和授权台账带出，写在“资料来源”里；"
         "本次来源是项目沉淀或专家萃取，不是公司内部制度改造，不需要授权编号。来源信息标“待补”的照常起草，"
         "不要退回、不要拒绝起草：平台会把这些草稿标为待补字段，由上传人补齐后才能提交审核。")
PENDING = meta.SOURCE_PENDING
FIELDS = ("来源行业", "保密协议")
REUSE_OK = "允许脱敏复用"


@dataclass
class SourceInfo:
    industry: str = ""
    reuse: str = ""                     # allowed / denied / 空 = 推不出

    @property
    def missing(self) -> list[str]:
        return [n for n, v in zip(FIELDS, (self.industry, self.reuse), strict=True) if not v]


def source_info(db: Session, up: KbUpload) -> SourceInfo:
    """从来源项目和授权台账推来源信息；推不出的留空（不填默认值）。"""
    from ..project import intake as project_intake

    p = db.scalar(select(Project).where(Project.code == up.source_project)) if up.source_project else None
    if p is None:
        return SourceInfo()
    info = SourceInfo(industry=p.industry or "")
    consent = project_intake.auth_state(db, p).get("deid_consent")
    if p.tier == "strict" or not p.flowback_allowed or (consent is not None and consent.status != "signed"):
        info.reuse = "denied"
    elif consent is not None:
        info.reuse = "allowed"
    return info


def _detail(up: KbUpload, industry: str, reuse_note: str, missing: list[str]) -> str:
    head = _source(up)[1]
    out = f"{head}；来源行业：{industry or '待补'}；保密协议：{reuse_note or '待补'}"
    return f"{out}；{PENDING}{'、'.join(missing)}" if missing else out


def draft_count(db: Session, upload_id: int) -> int:
    """这份投料自动起草出的条目版本数（任何状态都算，提交审核后也不再需要手填）。"""
    return db.scalar(select(func.count(KbVersion.id)).where(KbVersion.upload_id == upload_id)) or 0


def pending_fields(db: Session, upload_id: int) -> list[str]:
    """这份投料的草稿还待补哪些字段（取最早一条带标记的草稿）。"""
    d = db.scalar(select(KbVersion.source_detail).where(KbVersion.upload_id == upload_id, KbVersion.status == "draft",
                                                        KbVersion.source_detail.contains(PENDING))
                  .order_by(KbVersion.id).limit(1))
    return [x for x in d.split(PENDING, 1)[1].split("、") if x] if d else []


def pending_uploads(db: Session, username: str) -> list[tuple[int, list[str], object]]:
    """上传人名下有待补字段草稿的投料：[(投料编号, 待补字段, 最早建稿时间)]。"""
    rows = db.execute(select(KbVersion.upload_id, KbVersion.source_detail, KbVersion.created_at)
                      .where(KbVersion.created_by == username, KbVersion.status == "draft",
                             KbVersion.upload_id.is_not(None), KbVersion.source_detail.contains(PENDING))
                      .order_by(KbVersion.id))
    out: dict[int, tuple[int, list[str], object]] = {}
    for uid, d, at in rows:
        out.setdefault(uid, (uid, [x for x in d.split(PENDING, 1)[1].split("、") if x], at))
    return list(out.values())


def pending_by_user(db: Session) -> dict[str, list[tuple[int, list[str], object]]]:
    """pending_uploads 的全员版：{上传人: [(投料编号, 待补字段, 最早建稿时间)]}，#1403 负责人取舍卡共用一次读取。"""
    rows = db.execute(select(KbVersion.created_by, KbVersion.upload_id, KbVersion.source_detail, KbVersion.created_at)
                      .where(KbVersion.status == "draft", KbVersion.upload_id.is_not(None),
                             KbVersion.source_detail.contains(PENDING))
                      .order_by(KbVersion.id))
    out: dict[str, dict[int, tuple[int, list[str], object]]] = {}
    for who, uid, d, at in rows:
        out.setdefault(who, {}).setdefault(uid, (uid, [x for x in d.split(PENDING, 1)[1].split("、") if x], at))
    return {who: list(m.values()) for who, m in out.items()}


class FillError(ValueError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def fill(db: Session, user: User, up: KbUpload, industry: str, reuse: str) -> dict:
    """上传人补齐来源字段。reuse=allowed：写入来源说明、去掉待补标记，上传人是知识人员时照常自动提交；
    reuse=denied：保密协议不允许复用，这份投料带标记的草稿全部退回。不记正文和填写内容。"""
    if up.uploaded_by != user.username:
        raise FillError(403, "只有上传人能补来源字段")
    vs = list(db.scalars(select(KbVersion).where(KbVersion.upload_id == up.id, KbVersion.status == "draft",
                                                 KbVersion.source_detail.contains(PENDING)).order_by(KbVersion.id)))
    if not vs:
        raise FillError(409, "这份投料没有待补字段的草稿")
    if reuse == "denied":
        for v in vs:
            v.status = "rejected"
        db.commit()
        audit.record(db, actor=user.username, action="kb.intake_fields", result="rejected", upload_id=up.id,
                     versions=len(vs))
        return {"filled": 0, "submitted": 0, "rejected": len(vs)}
    info = source_info(db, up)
    industry = info.industry or industry.strip()
    if not industry:
        raise FillError(422, "请填写来源行业")
    if guard.check(industry).blocked:
        raise FillError(422, "来源行业命中机密级检测")
    note = "允许脱敏复用（授权台账已签去标识经验积累同意）" if info.reuse == "allowed" else "允许脱敏复用（上传人确认）"
    detail = _detail(up, industry, note, [])
    for v in vs:
        v.source_detail = detail
    db.commit()
    submitted = sum(_submit(db, user, v) for v in vs)
    audit.record(db, actor=user.username, action="kb.intake_fields", result="allowed", upload_id=up.id,
                 versions=len(vs), submitted=submitted)
    return {"filled": len(vs), "submitted": submitted, "rejected": 0}


def _source(up: KbUpload) -> tuple[str, str]:
    if up.source_project.startswith(EXTERNAL_PREFIX):              # 六期 A96：平台外项目带客户代号
        return "project", f"投料 #{up.id}（项目沉淀 · 平台外项目 {up.source_project.removeprefix(EXTERNAL_PREFIX)}）"
    if up.source_project:
        return "project", f"投料 #{up.id}（项目沉淀）"
    return "expert", f"投料 #{up.id}（专家萃取）"


def _create(db: Session, up: KbUpload, report: KbDeidReport, e: Entry, detail: str) -> KbVersion | str:
    """建一版草稿；不通过返回原因。"""
    if guard.check(f"{e.content.title}\n{e.content.body}").blocked:
        return "命中机密级检测"
    try:
        v = create_item(db, e.meta, e.content, created_by=up.uploaded_by)
    except meta.MetaError as ex:
        db.rollback()
        return str(ex)
    v.upload_id, v.deid_status, v.deid_report_id = up.id, "passed", report.id
    v.source_detail = detail
    v.batch_key = poison.batch_key(up.uploaded_by, up.id)
    db.commit()
    return v


def _submit(db: Session, user: User | None, v: KbVersion) -> bool:
    """以上传者名义提交进认可队列；上传者不是知识人员或门禁不过的留草稿。"""
    from . import review

    if user is None or not review.is_knowledge_user(db, user):
        return False
    try:
        review.submit(db, user, v)
    except review.ReviewError:
        db.rollback()
        return False
    return True


def run(db: Session, up: KbUpload) -> dict:
    """返回计数（不含正文）。模型调用失败抛 gateway.GatewayError，由任务重试。"""
    if up.status != "deid_passed":
        return {"skipped": "not_passed"}
    if db.scalar(select(KbVersion.id).where(KbVersion.upload_id == up.id).limit(1)):
        return {"skipped": "already_drafted"}
    report = db.scalars(select(KbDeidReport).where(KbDeidReport.upload_id == up.id, KbDeidReport.status == "passed")
                        .order_by(KbDeidReport.id.desc()).limit(1)).first()
    if report is None or not report.deid_key:
        return {"skipped": "no_deid_text"}
    sections = [parse.Section(s["heading"], s["text"])
                for s in json.loads(storage.get(AREA, report.deid_key))["sections"]]
    full = "\n".join(s.text for s in sections)
    if guard.check(full).blocked:
        audit.record(db, actor=ACTOR, action="kb.intake_draft", result="blocked", upload_id=up.id, reason="guard")
        return {"skipped": "guard"}
    try:
        md = call.load(db, drafting.AGENT)
    except call.AgentUnavailable:
        audit.record(db, actor=ACTOR, action="kb.intake_draft", result="skipped", upload_id=up.id,
                     reason="agent_unavailable")
        return {"skipped": "agent_unavailable"}
    info = source_info(db, up)
    if info.reuse == "denied":
        audit.record(db, actor=ACTOR, action="kb.intake_draft", result="skipped", upload_id=up.id,
                     reason="reuse_denied")
        return {"skipped": "reuse_denied"}
    missing = info.missing
    source_type = _source(up)[0]
    detail = _detail(up, info.industry, "允许脱敏复用（授权台账已签去标识经验积累同意）" if info.reuse else "", missing)
    out = drafting.run_segments(db, ACTOR, md, drafting._segments(sections), source_type=source_type,
                                source_detail=detail, extra=RULES)
    created, submitted, rejected = 0, 0, len(out.rejected)
    user = db.scalar(select(User).where(User.username == up.uploaded_by))
    for e in out.accepted:
        v = _create(db, up, report, e, detail)
        if isinstance(v, str):
            rejected += 1
            continue
        created += 1
        if not missing:                                     # 待补字段的草稿不提交，等上传人补齐
            submitted += _submit(db, user, v)
    counts = {"calls": out.calls, "created": created, "submitted": submitted, "rejected": rejected,
              "pending_fields": created if missing else 0, "demo": bool(out.note)}
    audit.record(db, actor=ACTOR, action="kb.intake_draft", result="allowed", upload_id=up.id, model=out.model,
                 source_length=len(full), **counts)
    return counts


@jobs.handler("kb.intake_draft", model=True)
def _job(payload: dict, _ctx: jobs.JobContext) -> None:
    with SessionLocal() as db:
        up = db.get(KbUpload, int(payload["upload_id"]))
        if up is None:
            return
        try:
            run(db, up)
        except gateway.GatewayError as e:
            if isinstance(e, gateway.ModelUnavailable) or e.timeout:
                raise                                    # 总成附录 F.3：排队等模型恢复
            raise jobs.JobError(f"模型调用失败：{str(e)[:100]}") from e
