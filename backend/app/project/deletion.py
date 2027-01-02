"""项目资料删除与删除记录（M4 ②）。

依据：docs/客户数据告知模板与合同条款.md 第六节、第 X.3 条（到期经人工确认后删除并形成删除记录；客户可书面要求提前删除），
决策记录 2026-11-13（删除发起与确认、删除前的经验回流检查点）。

规则：
- 到期删除：平台规则自动发起（scan_due，worker 每小时跑一次，也可 `python -m app.cli deletion-scan`），
  不是大模型 Agent；requested_by="platform"，应完成日期 = 保留期到期日。
  项目经理更正保留期后不再到期的，待确认的到期申请自动撤销（retention.accept 调用 cancel_if_not_due）。
- 提前删除：客户书面要求，由本项目的项目经理发起（写文号、收到日期，文号先过机密级检测、不写客户名称），
  应完成日期 = 收到日期起第 EARLY_WORKING_DAYS 个工作日（周一至周五，不扣法定节假日，节前请留余量）。
  业务负责人可以撤销提前删除申请（客户撤回时，写理由）；到期申请不能撤销，只能由项目经理按约定更正保留期。
- 确认：持“业务负责人”角色（project_lead）的人确认，不必是项目成员；不能是发起人。确认时必须选经验回流情况：
  done 已回流（填投料编号，即知识区上传编号）/ none 无可回流内容 / client_refused 客户不同意回流；
  项目标了“客户不同意回流”的只能选 client_refused。回流不阻塞删除。
- 执行：确认后排队后台任务 project.delete（可重复执行）：删对象存储项目区“项目代号/”下的全部文件，
  删证据、资料、交付件（含已签署的）及全部章节版本、质量评审、签署记录、驳回记录、确认卡、交付链运行、对话；
  移除全部项目成员，项目只留代号、档位、保留期和删除时间（代号不再复用）。审计日志、大模型用量（只有计数）保留。
- 同一项目同时只能有一个未结束的申请（pending / confirmed）。
- 删除记录（record）可交给客户：项目代号、档位、删除范围、计数、发起和确认人、日期、回流情况（只记编号）。
- 审计只记编号、日期、计数和回流情况，不记文号以外的任何客户内容（文号也不进审计）。
- 六期 A166 两步确认（54-v4 收尾“处置”节点）：验收 → 复盘 → 归档三步完成后，项目经理在处置节点发起（输项目代号 + 勾声明，
  kind=closing）→ 业务负责人在“资料删除”页终确认（再输代号 + 勾声明，所有种类都要）→ 生成删除确认书编号
  DC-月日-编号（certificate_no，按确认时间与申请编号推出，不另存）待客户签收。输入的代号与声明不进审计；安全审计员只读队列与详情。
- 六期 #1237 G2 第 8 条（告知模板第 X.3.4 条）：法律法规要求保留的工作底稿不随删除销毁。项目经理或业务负责人
  （须为项目成员）把交付件标注为法定须保留并写法规依据（set_statutory_hold，过机密级检测，审计只记依据长度和摘要）；
  执行删除时该交付件及其章节、版本保留（继续按保密义务保护），计数 statutory_kept，其余照常删除。
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from ..core import clock
from ..core import allowed, audit
from ..core.config import get_settings
from ..core.db import utcnow
from ..core.permissions import PROJECT_LEAD, PROJECT_MANAGER, SECURITY_AUDITOR, membership, roles_of
from ..models import (
    AgentRun,
    AgentRunStep,
    ChatLanding,
    Confirmation,
    Conversation,
    Deliverable,
    DeliverableSection,
    Evidence,
    ProjectConsent,
    SummaryCard,
    KbUpload,
    Message,
    Project,
    ProjectDeletion,
    ProjectDocument,
    ProjectMember,
    QualityReview,
    ReviewIssue,
    ReviewWaiver,
    RevisionFeature,
    SectionVersion,
    SignOff,
    User,
)
from ..kb import feedback as kb_feedback
from ..services import guard, jobs, storage
from . import consistency, customizations, findings, judgment, my_tasks, retention, survey
from ..core.errors import ServiceError

JOB_KIND = "project.delete"
PLATFORM = "platform"
EARLY_WORKING_DAYS = 10
MAX_FLOWBACK_REFS = 20

EXPIRY, EARLY, CLOSING = "expiry", "early", "closing"
PENDING, CONFIRMED, DONE, CANCELLED = "pending", "confirmed", "done", "cancelled"
OPEN = (PENDING, CONFIRMED)
FLOWBACK = {"done": "已回流", "none": "无可回流内容", "client_refused": "客户不同意回流"}
KIND_NAMES = {EXPIRY: "保留期到期", EARLY: "客户书面要求提前删除", CLOSING: "结项处置"}
CLOSING_STEPS = ("验收", "复盘", "归档")
# 六期 A169 收尾节点（负责人 12-08 定顺序 验收 → 复盘 → 归档 → 处置）；驾驶舱与工序树都取 closing_nodes()，不各算各的
CLOSING_NODES = (("accept", "验收"), ("retro", "复盘"), ("archive", "归档"), ("dispose", "处置"))
# 处置分工链（54-v4）：只有发起和终确认由人做，清单与引用核对由平台完成
CHAIN = (("发起", "项目经理", "输项目代号并勾确认声明"), ("整理清单", "平台", "按处置清单列出将删除的份数"),
         ("核对引用", "平台", "核对知识区回流投料编号并预填"), ("终确认", "业务负责人", "再输代号并勾确认声明，生成删除确认书"))

SCOPE = ("对象存储中的客户资料原件与解析结果", "证据（资料、访谈纪要、现场观察）", "严格保护摘要卡与客户同意记录", "交付件（含已签署的最终版本）及全部章节版本",
         "质量评审、签署与驳回记录", "确认卡", "交付链运行记录", "顾问与 Agent 的对话", "项目成员关系")
KEPT = ("项目代号、档位、验收日和保留期", "本删除记录", "审计日志（只有编号、计数和哈希，不含客户内容）",
        "大模型用量统计（只有次数和字数）", "经标注的法定须保留工作底稿（继续按保密义务保护）")
STATUTORY_BASIS_MAX = 200


class DeletionError(ServiceError):
    pass


def add_working_days(d: date, n: int) -> date:
    """从 d 起数 n 个工作日（周一至周五，不含 d 当天）。"""
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def open_request(db: Session, project_id: int) -> ProjectDeletion | None:
    return db.scalar(select(ProjectDeletion).where(ProjectDeletion.project_id == project_id,
                                                   ProjectDeletion.status.in_(OPEN)))


def _lock_project(db: Session, p: Project) -> None:
    db.refresh(p, with_for_update=True)       # PostgreSQL 行锁：同一项目的发起、确认串行，避免出现两个未结束的申请


def _is_lead(db: Session, user: User) -> bool:
    return PROJECT_LEAD in roles_of(db, user.id)


def _can_view(db: Session, user: User) -> bool:
    return bool({PROJECT_LEAD, SECURITY_AUDITOR} & roles_of(db, user.id))


def certificate_no(d) -> str:
    """删除确认书编号：DC-确认月日-申请编号（终确认后才有）。"""
    return f"DC-{d.confirmed_at:%m%d}-{d.id:02d}" if d.confirmed_at else ""


def certificate_status(d) -> str:
    """#2046：确认书状态——终确认前为空，登记客户签收日后为“已签收”。"""
    if not d.confirmed_at:
        return ""
    return "已签收" if d.signed_on else "待客户签收"


def _check_declared(project_code: str, declared: bool, p: Project, what: str) -> None:
    if not declared:
        raise DeletionError(422, f"请勾选确认声明后再{what}")
    if project_code.strip() != p.code:
        raise DeletionError(422, "项目代号不符：请输入本项目代号")


# ---- 六期 A166：收尾“处置”节点 ----

def closing_nodes_from(done: tuple[bool, bool, bool, bool], p: Project, today: date | None = None) -> list[dict]:
    """四个收尾节点的状态：完成 ok；按顺序第一个未完成的为当前 cur；其余 todo。处置节点带保留期倒计时。"""
    cur = next((i for i, x in enumerate(done) if not x), None)
    st = retention.status(p, today)
    nodes = [{"id": k, "name": n, "done": x, "state": "ok" if x else ("cur" if i == cur else "todo")}
             for i, ((k, n), x) in enumerate(zip(CLOSING_NODES, done))]
    nodes[-1].update(due_on=p.deletion_due_on.isoformat() if p.deletion_due_on else None, days_left=st.days_left)
    return nodes


def closing_state(db: Session, p: Project, today: date | None = None) -> dict:
    """收尾顺序：验收 → 复盘 → 归档 → 处置。前三步都完成、交付件全部定稿才可发起删除。"""
    from . import disposal                     # disposal 引用本模块，函数内导入避免循环
    done = (p.accepted_on is not None, bool(p.retro_state), disposal.gate(db, p)["done"] >= len(disposal.GATE_KINDS))
    steps = [{"name": n, "done": x} for n, x in zip(CLOSING_STEPS, done)]
    todo = [n for n, x in zip(CLOSING_STEPS, done) if not x]
    # #2610（#2428 选 B）：删除前置条件另加“交付件全部定稿”（status=signed）；缺项只给编号与名称，不含正文
    missing = [{"code": d.code, "title": d.title}
               for d in sorted(p.deliverables, key=lambda d: (len(d.code), d.code, d.id)) if d.status != "signed"]
    if missing:
        todo.append(f"交付件定稿 {len(missing)} 件")
    dels = list_for_project(db, p)
    last = dels[0] if dels else None
    disposed = p.deleted_at is not None or bool(last and last.confirmed_at and last.status != CANCELLED)
    return {"steps": steps, "nodes": closing_nodes_from((*done, disposed), p, today),
            "ready": not todo and p.deleted_at is None,
            "blocked_reason": (f"验收、复盘、归档完成后才能发起（还差：{'、'.join(todo)}）" if todo else ""),
            "missing_deliverables": missing,
            "chain": [{"step": a, "by": b, "what": c} for a, b, c in CHAIN],
            "request": ({"id": last.id, "kind": last.kind, "status": last.status,
                         "certificate_no": certificate_no(last)} if last and last.status != CANCELLED else None)}


def request_closing(db: Session, user: User, p: Project, project_code: str, declared: bool,
                    today: date | None = None) -> ProjectDeletion:
    """项目经理在处置节点发起删除（第一步）；由业务负责人终确认（第二步）。"""
    action = "project.deletion.request"
    m = membership(db, p.id, user.id)
    if m is None or m.project_role != PROJECT_MANAGER:
        audit.record(db, actor=user.username, action=action, result="denied", project_code=p.code,
                     reason="not_manager")
        raise DeletionError(403, "只有本项目的项目经理能发起处置")
    st = closing_state(db, p)
    if not st["ready"]:
        raise DeletionError(409, st["blocked_reason"] or "项目资料已删除")
    _check_declared(project_code, declared, p, "发起")
    _lock_project(db, p)
    if open_request(db, p.id) is not None:
        db.commit()
        raise DeletionError(409, "这个项目已有未完成的删除申请")
    today = today or clock.today()
    d = ProjectDeletion(project_id=p.id, kind=CLOSING, status=PENDING, requested_by=user.username,
                        due_by=p.deletion_due_on or add_working_days(today, EARLY_WORKING_DAYS),
                        flowback_refs=[], counts={})
    db.add(d)
    db.commit()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code,
                 deletion_id=d.id, kind=CLOSING, due_by=d.due_by.isoformat())
    return d


# ---- 发起 ----

def scan_due(db: Session, today: date | None = None) -> list[ProjectDeletion]:
    """平台规则：为已到期、还没删除、没有未结束申请的项目发起到期删除。可重复执行。"""
    today = today or clock.today()
    made = []
    due = db.scalars(select(Project).where(Project.deleted_at.is_(None), Project.deletion_due_on.is_not(None),
                                           Project.deletion_due_on <= today).order_by(Project.id)).all()
    for p in due:
        _lock_project(db, p)
        if p.deleted_at is not None or open_request(db, p.id) is not None \
                or retention.status(p, today).state != retention.DUE:
            db.commit()
            continue
        d = ProjectDeletion(project_id=p.id, kind=EXPIRY, status=PENDING, requested_by=PLATFORM,
                            due_by=p.deletion_due_on, flowback_refs=[], counts={})
        db.add(d)
        db.commit()
        audit.record(db, actor=PLATFORM, action="project.deletion.request", result="allowed", project_code=p.code,
                     deletion_id=d.id, kind=EXPIRY, due_by=d.due_by.isoformat())
        made.append(d)
    return made


def request_early(db: Session, user: User, p: Project, request_ref: str, received_on: date,
                  today: date | None = None) -> ProjectDeletion:
    """客户书面要求提前删除：项目经理发起。"""
    action = "project.deletion.request"
    m = membership(db, p.id, user.id)
    if m is None or m.project_role != PROJECT_MANAGER:
        audit.record(db, actor=user.username, action=action, result="denied", project_code=p.code,
                     reason="not_manager")
        raise DeletionError(403, "只有本项目的项目经理能发起提前删除")
    ref = request_ref.strip()
    if not ref:
        raise DeletionError(422, "请填写客户书面要求的文号或编号（不写客户名称）")
    if received_on > (today or clock.today()):
        raise DeletionError(422, "收到日期不能晚于今天")
    result = guard.check(ref)
    if result.blocked:
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=p.code,
                     reason="guard", categories=sorted({f.kind for f in result.findings}))
        raise DeletionError(422, f"{result.summary()}，没有保存")
    _lock_project(db, p)
    if open_request(db, p.id) is not None:
        db.commit()
        raise DeletionError(409, "这个项目已有未完成的删除申请")
    d = ProjectDeletion(project_id=p.id, kind=EARLY, status=PENDING, requested_by=user.username,
                        request_ref=ref[:64], received_on=received_on,
                        due_by=add_working_days(received_on, EARLY_WORKING_DAYS), flowback_refs=[], counts={})
    db.add(d)
    db.commit()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code,
                 deletion_id=d.id, kind=EARLY, received_on=received_on.isoformat(), due_by=d.due_by.isoformat())
    return d


def cancel_if_not_due(db: Session, actor: str, p: Project) -> None:
    """保留期更正后不再到期：撤销待确认的到期申请（已确认、删除中的不撤销）。"""
    if retention.status(p).state == retention.DUE:
        return
    for d in db.scalars(select(ProjectDeletion).where(ProjectDeletion.project_id == p.id,
                                                      ProjectDeletion.kind == EXPIRY,
                                                      ProjectDeletion.status == PENDING)):
        d.status, d.cancelled_by, d.cancel_reason = CANCELLED, actor, "保留期已更正，未到期"
        db.commit()
        audit.record(db, actor=actor, action="project.deletion.cancel", result="allowed", project_code=p.code,
                     deletion_id=d.id, reason="retention_corrected")


# ---- 业务负责人：确认、撤销 ----

def get_for_lead(db: Session, user: User, deletion_id: int, action: str, read_only: bool = False) -> ProjectDeletion:
    if not (_can_view(db, user) if read_only else _is_lead(db, user)):
        audit.record(db, actor=user.username, action=action, result="denied", reason="not_project_lead",
                     deletion_id=deletion_id)
        raise DeletionError(403, "只有业务负责人能确认或撤销删除")
    d = db.get(ProjectDeletion, deletion_id)
    if d is None:
        raise DeletionError(404, "删除申请不存在")
    return d


def confirm_blocked(d: ProjectDeletion, user: User) -> str | None:
    """六期 F1：写签分离，发起人不能确认自己发起的删除；confirm 与 allowed_actions 共用。"""
    if d.requested_by == user.username:
        return "你是发起人，需另一位业务负责人确认"
    return None


def actions(d: ProjectDeletion, user: User) -> dict:
    return allowed.pack({"confirm": confirm_blocked(d, user)} if d.status == PENDING else {})


def confirm(db: Session, user: User, deletion_id: int, flowback: str, flowback_refs: list[int],
            project_code: str = "", declared: bool = False) -> ProjectDeletion:
    action = "project.deletion.confirm"
    d = get_for_lead(db, user, deletion_id, action)
    p = d.project
    _check_declared(project_code, declared, p, "终确认")
    if flowback not in FLOWBACK:
        raise DeletionError(422, "请选择经验回流情况：已回流 / 无可回流内容 / 客户不同意回流")
    refs = sorted({int(x) for x in flowback_refs})
    if flowback == "done":
        if not refs:
            raise DeletionError(422, "选“已回流”时请填投料编号")
        if len(refs) > MAX_FLOWBACK_REFS:
            raise DeletionError(422, f"投料编号最多 {MAX_FLOWBACK_REFS} 个")
        found = set(db.scalars(select(KbUpload.id).where(KbUpload.id.in_(refs))))
        if missing := [x for x in refs if x not in found]:
            raise DeletionError(422, f"投料编号不存在：{', '.join(map(str, missing))}")
    else:
        refs = []
    if not p.flowback_allowed and flowback != "client_refused":
        raise DeletionError(422, "这个项目标记了“客户不同意回流”，回流情况只能选“客户不同意回流”")
    _lock_project(db, p)
    db.refresh(d, with_for_update=True)
    if d.status != PENDING:
        db.commit()
        raise DeletionError(409, "这个申请不在待确认状态")
    if why := confirm_blocked(d, user):
        db.commit()
        audit.record(db, actor=user.username, action=action, result="denied", project_code=p.code,
                     deletion_id=d.id, reason="same_person")
        raise DeletionError(403, why)
    d.status, d.confirmed_by, d.confirmed_at = CONFIRMED, user.username, utcnow()
    d.flowback, d.flowback_refs = flowback, refs
    db.commit()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, deletion_id=d.id,
                 kind=d.kind, flowback=flowback, flowback_refs=refs, certificate_no=certificate_no(d))
    d.job_id = jobs.enqueue(db, JOB_KIND, {"deletion_id": d.id}, created_by=user.username, project_code=p.code)
    db.commit()
    return d


def register_signed(db: Session, user: User, deletion_id: int, signed_on: date) -> ProjectDeletion:
    """#2046：业务负责人登记客户签收删除确认书的日期；可更正。审计只记编号与日期。"""
    action = "project.deletion.signed"
    d = get_for_lead(db, user, deletion_id, action)
    if not d.confirmed_at:
        raise DeletionError(409, "终确认后才有删除确认书，才能登记客户签收")
    if signed_on > clock.today():
        raise DeletionError(422, "签收日期不能晚于今天")
    if signed_on < d.confirmed_at.date():
        raise DeletionError(422, "签收日期不能早于终确认日期")
    previous = d.signed_on
    d.signed_on = signed_on
    db.commit()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=d.project.code,
                 deletion_id=d.id, certificate_no=certificate_no(d), signed_on=signed_on.isoformat(),
                 previous=previous.isoformat() if previous else "")
    return d


def cancel(db: Session, user: User, deletion_id: int, reason: str) -> ProjectDeletion:
    action = "project.deletion.cancel"
    d = get_for_lead(db, user, deletion_id, action)
    if d.kind == EXPIRY:
        raise DeletionError(409, "到期删除不能撤销；保留期另有约定的，请项目经理更正保留期")
    if len("".join(reason.split())) < 4:
        raise DeletionError(422, "请写明撤销理由（例如客户书面撤回）")
    result = guard.check(reason)
    if result.blocked:
        raise DeletionError(422, f"{result.summary()}，没有保存")
    db.refresh(d, with_for_update=True)
    if d.status != PENDING:
        db.commit()
        raise DeletionError(409, "这个申请不在待确认状态")
    d.status, d.cancelled_by, d.cancel_reason = CANCELLED, user.username, reason.strip()[:200]
    db.commit()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=d.project.code,
                 deletion_id=d.id)
    return d


# ---- 执行 ----

def purge(db: Session, p: Project) -> dict:
    """删除项目区的全部内容，返回各类计数。可重复执行（已删的计 0）。"""
    counts: dict[str, int] = {}
    pid = p.id

    # 对象存储：项目代号/ 下的全部对象，加上资料表里登记的键（防止键不在前缀下）
    keys = set()
    for doc in db.scalars(select(ProjectDocument).where(ProjectDocument.project_id == pid)):
        keys.update(k for k in (doc.object_key, doc.parsed_key) if k)
    if storage.enabled():
        keys.update(storage.list_keys("project", f"{p.code}/"))
        for k in sorted(keys):
            storage.delete("project", k)
    elif keys:
        raise jobs.JobError("对象存储未启用，项目文件删不掉，稍后重试")
    counts["files"] = len(keys)

    def drop(model, *where) -> int:
        return db.execute(delete(model).where(*where)).rowcount or 0

    conv = select(Conversation.id).where(Conversation.project_id == pid)
    drop(ChatLanding, ChatLanding.project_id == pid)                  # 五期 A63 落地卡（引用对话），先删
    counts["messages"] = drop(Message, Message.conversation_id.in_(conv))
    db.execute(update(Conversation).where(Conversation.project_id == pid).values(handoff_from=None))  # 自引用先断开
    counts["conversations"] = drop(Conversation, Conversation.project_id == pid)
    counts["findings"] = findings.delete_for_project(db, pid)        # 发现引用运行记录，先删
    runs = select(AgentRun.id).where(AgentRun.project_id == pid)
    drop(AgentRunStep, AgentRunStep.run_id.in_(runs))
    counts["runs"] = drop(AgentRun, AgentRun.project_id == pid)
    drop(ReviewIssue, ReviewIssue.project_id == pid)
    drop(ReviewWaiver, ReviewWaiver.project_id == pid)
    drop(RevisionFeature, RevisionFeature.project_id == pid)   # 四期 F4② 特征（不含正文）
    counts["sign_offs"] = drop(SignOff, SignOff.project_id == pid)
    counts["quality_reviews"] = drop(QualityReview, QualityReview.project_id == pid)
    from . import intake
    counts["contract_cards"] = intake.delete_for_project(db, pid)     # 四期 A32 合同要点卡
    from . import client_docs
    counts["sign_proofs"] = client_docs.delete_for_project(db, pid)   # 四期 A42 签字凭证（只有哈希与日期）
    from . import client_ack
    counts["client_acks"] = client_ack.delete_for_project(db, pid)    # 五期 A69 客户确认记录（原件随项目区前缀删）
    from . import multifile
    counts["deliverable_files"] = multifile.delete_for_project(db, pid)   # 五期 A61 文件清单，引用定制项，先删
    counts["project_terms"] = consistency.delete_for_project(db, pid)   # 五期 A62 术语表与关键数字表
    from . import meetings, requirements, research
    from . import interview_plan
    counts["interview_schedules"] = interview_plan.delete_for_project(db, pid)   # 六期 A106 访谈日程
    counts["research"] = research.delete_for_project(db, pid)   # 六期 v3.5 5.15 要点、追问、取证格子
    counts["meetings"] = meetings.delete_for_project(db, pid)   # 六期 A103 会议回流（确认项、刷新事件）
    from . import onsite_daily
    counts["project_notices"] = onsite_daily.delete_for_project(db, pid)   # issue 1345 日报推送记录
    from . import key_persons
    counts["key_persons"] = key_persons.delete_for_project(db, pid)   # 六期 A167 客户关键人
    from . import materials
    counts["material_receipts"] = materials.delete_for_project(db, pid)   # 六期 A108 资料清单台账
    from . import review_deck
    counts["review_slides"] = review_deck.delete_for_project(db, pid)   # 六期 A246 评审 PPT 改字与批注
    from . import plan_mandays
    from . import retro
    counts["retro"] = retro.delete_for_project(db, pid)   # #1339 复盘三问、团队补充、后续机会（归档包随项目区前缀删）
    counts["plan_mandays"] = plan_mandays.delete_for_project(db, pid)   # issue 1229 人日、计划版本、约定签回日期
    counts["change_orders"] = requirements.delete_for_project(db, pid)   # 五期 A73 变更单，引用定制项，先删
    counts["customizations"] = customizations.delete_for_project(db, pid)   # 四期 A30，引用确认卡，先删
    from . import profile
    counts["profile_values"] = profile.delete_for_project(db, pid)      # 五期 A56 项目画像
    from . import facts
    counts["project_facts"] = facts.delete_for_project(db, pid)   # 六期 工序 v2 项目全景与修订表
    from . import depth
    counts["kb_tradeoff_notes"] = depth.delete_for_project(db, pid)    # #1128 知识取舍卡的项目经理意见
    counts["confirmations"] = drop(Confirmation, Confirmation.project_id == pid)
    judgment.delete_for_project(db, pid)
    kb_feedback.delete_for_project(db, pid)          # 知识使用反馈（三期 B29）
    my_tasks.delete_for_project(db, pid)
    counts["survey_answers"] = survey.delete_for_project(db, pid)   # 四期 E2① 调研回传与调研包
    # 法定须保留的工作底稿（#1237 G2 第 8 条）：交付件及其章节、版本保留，其余交付件照常删除
    purgeable = (Deliverable.project_id == pid, Deliverable.statutory_hold.is_(False))
    dels = select(Deliverable.id).where(*purgeable)
    secs = select(DeliverableSection.id).where(DeliverableSection.deliverable_id.in_(dels))
    counts["statutory_kept"] = db.scalar(select(func.count()).select_from(Deliverable)
                                         .where(Deliverable.project_id == pid, Deliverable.statutory_hold.is_(True))) or 0
    counts["signed_deliverables"] = db.scalar(select(func.count()).select_from(Deliverable)
                                              .where(*purgeable, Deliverable.status == "signed"))
    counts["section_versions"] = drop(SectionVersion, SectionVersion.section_id.in_(secs))
    drop(DeliverableSection, DeliverableSection.deliverable_id.in_(dels))
    counts["deliverables"] = drop(Deliverable, *purgeable)
    counts["evidences"] = drop(Evidence, Evidence.project_id == pid)
    counts["summary_cards"] = drop(SummaryCard, SummaryCard.project_id == pid)
    counts["consents"] = drop(ProjectConsent, ProjectConsent.project_id == pid)
    counts["documents"] = drop(ProjectDocument, ProjectDocument.project_id == pid)
    from . import member_events
    counts["member_events"] = member_events.delete_for_project(db, pid)   # 六期 A225 成员事件
    counts["members"] = drop(ProjectMember, ProjectMember.project_id == pid)
    return counts


@jobs.handler(JOB_KIND)
def _run(payload: dict, ctx: jobs.JobContext) -> None:
    from ..core.db import SessionLocal

    with SessionLocal() as db:
        d = db.get(ProjectDeletion, int(payload["deletion_id"]))
        if d is None:
            return
        db.refresh(d, with_for_update=True)
        if d.status != CONFIRMED:
            db.commit()
            return                                  # 已完成或已撤销：什么也不做
        p = d.project
        counts = purge(db, p)
        p.deleted_at = utcnow()
        d.status, d.completed_at = DONE, utcnow()
        # 重复执行时第二次计数为 0：保留第一次的结果
        d.counts = {k: max(v, (d.counts or {}).get(k, 0)) for k, v in counts.items()}
        db.commit()
        db.expire_all()
        audit.record(db, actor=PLATFORM, action="project.deletion.done", result="allowed", project_code=p.code,
                     deletion_id=d.id, confirmed_by=d.confirmed_by, flowback=d.flowback, counts=d.counts)


# ---- 回流标记、查询与删除记录 ----

def flowback_suggested(db: Session, p: Project) -> list[int]:
    """经验回流预填（二期 P16）：来源项目是本项目、去标识已通过的投料编号，供负责人确认时预填。

    项目标了“客户不同意回流”的不预填；投料在知识区库，只按代号查，不跨库 JOIN。
    """
    if not p.flowback_allowed:
        return []
    return sorted(db.scalars(select(KbUpload.id).where(KbUpload.source_project == p.code,
                                                       KbUpload.status == "deid_passed")
                             .limit(MAX_FLOWBACK_REFS)))


def set_flowback_allowed(db: Session, user: User, p: Project, allowed: bool) -> Project:
    action = "project.flowback"
    m = membership(db, p.id, user.id)
    if m is None or m.project_role != PROJECT_MANAGER:
        audit.record(db, actor=user.username, action=action, result="denied", project_code=p.code,
                     reason="not_manager")
        raise DeletionError(403, "只有本项目的项目经理能修改回流标记")
    p.flowback_allowed = allowed
    db.commit()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, allowed=allowed)
    return p


def list_for_lead(db: Session, user: User, status: str = "open") -> list[ProjectDeletion]:
    if not _can_view(db, user):
        raise DeletionError(403, "只有业务负责人能查看删除确认队列")
    stmt = select(ProjectDeletion).order_by(ProjectDeletion.due_by, ProjectDeletion.id)
    if status == "open":
        stmt = stmt.where(ProjectDeletion.status.in_(OPEN))
    elif status != "all":
        stmt = stmt.where(ProjectDeletion.status == status)
    return list(db.scalars(stmt.limit(500)))


def list_for_project(db: Session, p: Project) -> list[ProjectDeletion]:
    return list(db.scalars(select(ProjectDeletion).where(ProjectDeletion.project_id == p.id)
                           .order_by(ProjectDeletion.id.desc())))


def pending_counts(db: Session, p: Project) -> dict:
    """确认前给业务负责人看的计数（不含任何内容）。"""
    pid = p.id
    dels = select(Deliverable.id).where(Deliverable.project_id == pid)

    def n(model, *where) -> int:
        return db.scalar(select(func.count()).select_from(model).where(*where)) or 0

    return {"documents": n(ProjectDocument, ProjectDocument.project_id == pid),
            "evidences": n(Evidence, Evidence.project_id == pid),
            "summary_cards": n(SummaryCard, SummaryCard.project_id == pid),
            "deliverables_with_content": n(Deliverable, Deliverable.project_id == pid, Deliverable.revision > 0),
            "signed_deliverables": n(Deliverable, Deliverable.project_id == pid, Deliverable.status == "signed"),
            "section_versions": n(SectionVersion, SectionVersion.section_id.in_(
                select(DeliverableSection.id).where(DeliverableSection.deliverable_id.in_(dels)))),
            "conversations": n(Conversation, Conversation.project_id == pid),
            "runs": n(AgentRun, AgentRun.project_id == pid),
            "statutory_held": n(Deliverable, Deliverable.project_id == pid, Deliverable.statutory_hold.is_(True))}


def set_statutory_hold(db: Session, user: User, p: Project, d: Deliverable, hold: bool, basis: str) -> Deliverable:
    """标注 / 取消法定须保留的工作底稿（项目经理或业务负责人，调用方已确认是项目成员）。

    标注必须写法规依据（不超过 200 字，过机密级检测）；取消时清空依据。审计只记交付件编号、依据长度和摘要。"""
    action = "project.statutory_hold"
    m = membership(db, p.id, user.id)
    if not ((m is not None and m.project_role == PROJECT_MANAGER) or _is_lead(db, user)):
        audit.record(db, actor=user.username, action=action, result="denied", project_code=p.code,
                     deliverable=d.code, reason="not_manager_or_lead")
        raise DeletionError(403, "只有本项目的项目经理或业务负责人能标注法定须保留的工作底稿")
    basis = (basis or "").strip() if hold else ""
    if hold:
        if not basis:
            raise DeletionError(422, "请写法规依据：哪部法律法规要求保留这份工作底稿")
        if len(basis) > STATUTORY_BASIS_MAX:
            raise DeletionError(422, f"法规依据不超过 {STATUTORY_BASIS_MAX} 字")
        if guard.check(basis).blocked:
            audit.record(db, actor=user.username, action=action, result="blocked", project_code=p.code,
                         deliverable=d.code, reason="guard")
            raise DeletionError(422, "法规依据里不要写机密内容，只写法律法规名称和条款")
    d.statutory_hold, d.statutory_basis, d.statutory_hold_by = hold, basis, user.username if hold else ""
    db.commit()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code,
                 deliverable=d.code, hold=hold, basis_len=len(basis), basis_sha=audit.digest(basis) if basis else "")
    return d


def record(d: ProjectDeletion) -> dict:
    """可交给客户的删除记录。"""
    p = d.project
    return {"deletion_id": d.id, "project_code": p.code, "tier": p.tier, "kind": d.kind, "kind_name": KIND_NAMES[d.kind],
            "accepted_on": p.accepted_on, "retention_months": p.retention_months,
            "deletion_due_on": p.deletion_due_on, "request_ref": d.request_ref, "received_on": d.received_on,
            "requested_by": d.requested_by, "requested_at": d.requested_at, "due_by": d.due_by,
            "confirmed_by": d.confirmed_by, "confirmed_at": d.confirmed_at, "completed_at": d.completed_at,
            "on_time": d.completed_at is not None and d.completed_at.date() <= d.due_by,
            "backups_purged_by": (d.completed_at.date() + timedelta(days=get_settings().backup_keep_days)
                                  if d.completed_at else None),
            "status": d.status, "certificate_no": certificate_no(d), "certificate_status": certificate_status(d),
            "signed_on": d.signed_on,
            "flowback": d.flowback, "flowback_name": FLOWBACK.get(d.flowback, ""),
            "flowback_refs": d.flowback_refs, "counts": d.counts, "scope": list(SCOPE), "kept": list(KEPT)}

