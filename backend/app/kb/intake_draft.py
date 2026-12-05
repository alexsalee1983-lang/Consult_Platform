"""六期 B52②：投料去标识通过后，知识库建设 Agent 自动分类、拆条目、补元数据，建成草稿。

- 触发：去标识通过（人工确认或 B52① 自动通过）后入队 kb.intake_draft（KB_INTAKE_AUTO_DRAFT，默认开）。
- 输入只取去标识后的正文，先过机密级检测（guard），命中整份不发模型；按章节分段交 kb-builder，
  条目格式、条款号只取原文等校验与公开资料起草共用（app/kb/drafting.py run_segments）。
- 来源按投料定：填了来源项目的为“项目沉淀”，否则“专家萃取”；不会记成公开资料。
- 每条通过校验的条目建一版草稿：作者记为上传者，挂投料编号、去标识报告、投料批次（U<编号>）。
  上传者是知识专家或知识管理员时，以上传者名义自动提交进认可队列（走提交时的引用、投毒门禁，不过的留草稿）；
  **不自动发布**：公司做法、黄金样例照旧由非作者知识专家认可后发布（两人原则，上传者不能自审）。
- 任务重复执行时，这份投料已建过草稿就不再起草。审计只记个数，不记正文。
"""
from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agents import call
from ..core import audit
from ..core.db import SessionLocal
from ..models import KbDeidReport, KbUpload, KbVersion, User
from ..services import gateway, guard, jobs, storage
from . import drafting, meta, parse, poison
from .files import Entry
from .intake import AREA
from .items import create_item

ACTOR = "system:kb-intake-draft"
RULES = (drafting.RULES
         .replace("从公开资料起草知识条目", "从去标识后的公司资料起草知识条目")
         .replace("输入是专家提供的**公开资料原文片段**",
                  "输入是已去标识的**公司内部资料片段**（项目沉淀或专家经验，名称已换成占位符，占位符照原样保留）")
         .replace("source_type: public", "source_type: （平台按投料填写，可不写）"))


def _source(up: KbUpload) -> tuple[str, str]:
    if up.source_project:
        return "project", f"投料 #{up.id}（项目沉淀）"
    return "expert", f"投料 #{up.id}（专家萃取）"


def _create(db: Session, up: KbUpload, report: KbDeidReport, e: Entry) -> str | None:
    """建一版草稿；不通过返回原因。"""
    if guard.check(f"{e.content.title}\n{e.content.body}").blocked:
        return "命中机密级检测"
    try:
        v = create_item(db, e.meta, e.content, created_by=up.uploaded_by)
    except meta.MetaError as ex:
        db.rollback()
        return str(ex)
    v.upload_id, v.deid_status, v.deid_report_id = up.id, "passed", report.id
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
    source_type, detail = _source(up)
    out = drafting.run_segments(db, ACTOR, md, drafting._segments(sections), source_type=source_type,
                                source_detail=detail, extra=RULES)
    created, submitted, rejected = 0, 0, len(out.rejected)
    user = db.scalar(select(User).where(User.username == up.uploaded_by))
    for e in out.accepted:
        v = _create(db, up, report, e)
        if isinstance(v, str):
            rejected += 1
            continue
        created += 1
        submitted += _submit(db, user, v)
    counts = {"calls": out.calls, "created": created, "submitted": submitted, "rejected": rejected,
              "demo": bool(out.note)}
    audit.record(db, actor=ACTOR, action="kb.intake_draft", result="allowed", upload_id=up.id, model=out.model,
                 source_length=len(full), **counts)
    return counts


@jobs.handler("kb.intake_draft")
def _job(payload: dict, _ctx: jobs.JobContext) -> None:
    with SessionLocal() as db:
        up = db.get(KbUpload, int(payload["upload_id"]))
        if up is None:
            return
        try:
            run(db, up)
        except gateway.GatewayError as e:
            raise jobs.JobError(f"模型调用失败：{str(e)[:100]}") from e
