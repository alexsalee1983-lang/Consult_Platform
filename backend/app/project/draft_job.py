"""各工序页“让 Agent 起草”统一入口（issue 2476；总成附录 C 各工序页、2.10 动词通则“生成 / 让 Agent 起草 → jobs.enqueue，产出写草稿”）。

- 前置 = 依据齐（issue 1898 同一口径）：本交付件在知识预检里有“无知识”（blocked）章节即依据不齐，拒绝起草（409，带缺的章），
  业务负责人在取舍卡选了“不等，按勉强写”（go）即放行；需求未定义不拦。界面同时置灰并链到补齐处。
- 起草（后台任务 deliverable.draft）：一章或本交付件全部章节，每章经报告与客户沟通 Agent（report-writer，沿用已有授权，
  不新增工具授权）起草一次，模型只经 agents/call.py；写入只经 deliverables.write_section（机密级检测、严格保护占位符、
  来源核对照旧），成为该章的新草稿版本，修改说明记“Agent 起草”。起草期间顾问手改过的章不覆盖，发冲突卡（同一键修订）。
- 模型不可用时排队等恢复（总成附录 F.3），不转失败；界面状态行显示“起草中 / 等模型恢复”。
- 不建表：进行中与最近一次的状态从本交付件的任务记录取。审计只记 任务类型、对象编号、Agent 名、输入哈希、计数，不记正文。
"""
from __future__ import annotations

import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agents import call, knowledge, runtime, tools
from ..core import audit
from ..core.db import SessionLocal
from ..core.errors import ServiceError
from ..core.permissions import membership
from ..models import Deliverable, Job, Project, User
from ..services import gateway, injection, jobs
from . import deliverables, loops
from .revise import _FENCE

JOB_KIND = "deliverable.draft"
AGENT = "report-writer"
ACTIVE = ("queued", "running")
NOTE = "Agent 起草"
INSTRUCTIONS = (
    "任务：起草本章正文。已有正文的在其基础上补全改好；来源标注（[I-xx] [D-xx] [O-xx] [S-xx] [L…] [推断]）原样保留，"
    "新写的内容按项目区资料和检索到的知识标注来源，没有依据的标 [推断]；不新增客户真实名称、人名、口令、IP 等机密级内容；"
    "不写测评、认证结论，用“差距分析、符合性初判、整改建议”。只输出本章正文（Markdown），不要章标题，不要解释。"
)


class DraftJobError(ServiceError):
    pass


def basis_missing(db: Session, p: Project, dcode: str) -> list[str]:
    """本交付件依据不齐的章节（知识预检 blocked）；取舍卡已定“不等”或需求未定义返回空。"""
    from . import depth, kb_precheck
    pre = kb_precheck.view(db, p)
    if not pre.get("defined"):
        return []
    st = depth.tradeoff_state(db, p) or {}
    if st.get("state") == "decided" and st.get("choice") == "go":
        return []
    return [c["chapter"] for c in pre.get("chapters") or []
            if c.get("status") == "blocked" and (c.get("chapter") or "").split(".")[1:2] == [dcode]]


def _jobs_of(db: Session, project: Project, d: Deliverable) -> list[tuple[Job, dict]]:
    rows = db.scalars(select(Job).where(Job.kind == JOB_KIND, Job.project_code == project.code).order_by(Job.id.desc()))
    out = []
    for j in rows:
        try:
            payload = json.loads(j.payload or "{}")
        except ValueError:
            continue
        if payload.get("deliverable") == d.code:
            out.append((j, payload))
    return out


def state(db: Session, project: Project, d: Deliverable) -> dict:
    last = next(iter(_jobs_of(db, project, d)), None)
    missing = basis_missing(db, project, d.code)
    job, payload = last if last else (None, {})
    return {"job_id": job.id if job else None, "status": job.status if job else "",
            "seqs": list(payload.get("seqs") or []), "created_at": job.created_at if job else None,
            "finished_at": job.finished_at if job else None, "error": (job.last_error or "") if job else "",
            "waiting_model": bool(job and job.status == "queued" and job.last_error == jobs.OUTAGE_WAIT),
            "basis_ok": not missing, "basis_missing": missing}


def start(db: Session, user: User, project: Project, d: Deliverable, seq: int | None = None) -> int:
    """排一次起草（seq 为空 = 本交付件全部章节）。返回任务编号。"""
    if d.status == "signed":
        raise DraftJobError(409, f"{d.code} 已签署；要改请先重新打开")
    if seq is not None:
        deliverables.require_section(d, seq)
    seqs = [seq] if seq is not None else [s.seq for s in sorted(d.sections, key=lambda s: s.seq)]
    if not seqs:
        raise DraftJobError(409, f"{d.code} 还没有章节，请先定目录")
    if any(j.status in ACTIVE for j, _ in _jobs_of(db, project, d)):
        raise DraftJobError(409, f"{d.code} 已有进行中的 Agent 起草，请等它结束")
    if missing := basis_missing(db, project, d.code):
        audit.record(db, actor=user.username, action="deliverable.draft.request", result="denied",
                     project_code=project.code, deliverable=d.code, reason="basis_missing", missing=len(missing))
        db.commit()
        raise DraftJobError(409, f"依据不齐：缺 {len(missing)} 章的知识，补齐后再起草")
    try:
        runtime.ready_doc(db, AGENT)
    except runtime.AgentNotReady as e:
        raise DraftJobError(503, str(e)) from e
    job_id = jobs.enqueue(db, JOB_KIND, {"project": project.code, "deliverable": d.code, "user": user.username,
                                         "seqs": seqs}, created_by=user.username, project_code=project.code, max_attempts=1)
    audit.record(db, actor=user.username, action="deliverable.draft.request", result="allowed",
                 project_code=project.code, deliverable=d.code, job_id=job_id, job_kind=JOB_KIND, agent=AGENT,
                 sections=len(seqs))
    db.commit()
    return job_id


def _draft(db: Session, user: User, project: Project, d: Deliverable, seq: int) -> tuple[str, str]:
    """起草一章，返回（正文，输入哈希）。"""
    s = deliverables.require_section(d, seq)
    v = deliverables.get_version(s)
    doc = runtime.ready_doc(db, AGENT)
    card = runtime.project_card(db, user, AGENT, project.code)
    kb_block, _ = knowledge.retrieve(db, user, AGENT, project, f"{d.title} {s.title}")
    current = v.body if v else ""
    message = f"{INSTRUCTIONS}\n\n# 第 {seq} 章 {s.title}（{f'当前 v{s.current_version}' if current else '尚无正文'}）\n\n{current}"
    digest = hashlib.sha256(message.encode("utf-8")).hexdigest()[:16]
    res = call.call(db, AGENT, message, actor=user.username, doc=doc, project=project,
                    system=runtime.system_prompt(doc, card, injection.as_data("检索到的知识库内容", kb_block)),
                    level=doc.level)
    if res.completion.demo:
        raise DraftJobError(503, "未配置大模型，不能让 Agent 起草")
    return _FENCE.sub("", res.completion.text.strip()).strip(), digest


def run(db: Session, user: User, project: Project, d: Deliverable, seqs: list[int]) -> dict:
    written = conflicts = skipped = 0
    hashes: list[str] = []
    for seq in seqs:
        if deliverables.get_section(d, seq) is None:
            skipped += 1
            continue
        base = deliverables.require_section(d, seq).current_version or 0
        body, digest = _draft(db, user, project, d, seq)
        hashes.append(digest)
        db.refresh(d)
        s = deliverables.require_section(d, seq)
        if loops.human_edits_since(s, base):            # 起草期间顾问手改过：不覆盖，发冲突卡
            loops.conflict_card(db, project, d, s, base, body, user.username, NOTE)
            conflicts += 1
            continue
        try:
            deliverables.write_section(db, user, project, d, seq, body, agent_code=AGENT, note=NOTE)
            written += 1
        except deliverables.DeliverableError:
            db.rollback()                                # 机密级、占位符、内容没变等：这章不写，留给人处理
            skipped += 1
        db.refresh(d)
    return {"sections": len(seqs), "written": written, "conflicts": conflicts, "skipped": skipped,
            "input_hash": hashlib.sha256("".join(hashes).encode()).hexdigest()[:16] if hashes else ""}


@jobs.handler(JOB_KIND, model=True)
def _job(payload: dict, _ctx: jobs.JobContext) -> None:
    with SessionLocal() as db:
        project = db.scalar(select(Project).where(Project.code == payload.get("project", "")))
        d = deliverables.get_deliverable(db, project, payload.get("deliverable", "")) if project else None
        user = db.scalar(select(User).where(User.username == payload.get("user", "")))
        if project is None or d is None or user is None or not user.is_active or membership(db, project.id, user.id) is None:
            raise jobs.JobError("发起人已不是项目成员或交付件不存在", retry=False)
        try:
            out = run(db, user, project, d, [int(i) for i in payload.get("seqs", [])])
        except (DraftJobError, runtime.AgentNotReady, tools.ToolError, gateway.GatewayError, call.OutputInvalid) as e:
            db.rollback()
            if isinstance(e, gateway.ModelUnavailable) or (isinstance(e, gateway.GatewayError) and e.timeout):
                raise                                    # 总成附录 F.3：排队等模型恢复，不转失败
            audit.record(db, actor=user.username, action="deliverable.draft", result="error", project_code=project.code,
                         deliverable=d.code, job_kind=JOB_KIND, agent=AGENT, reason=type(e).__name__)
            db.commit()
            raise jobs.JobError(getattr(e, "detail", "") or type(e).__name__, retry=False) from e
        audit.record(db, actor=user.username, action="deliverable.draft", result="allowed", project_code=project.code,
                     deliverable=d.code, job_kind=JOB_KIND, agent=AGENT, **out)
        db.commit()
