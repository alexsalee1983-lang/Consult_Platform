"""质量门禁与签署（M3 ⑤）。要求业务角色；只有项目成员能看能操作，非成员一律 404。

POST /api/projects/{code}/deliverables/{dcode}/reviews            发起质量评审（202，后台执行）
GET  /api/projects/{code}/deliverables/{dcode}/reviews            评审列表（新的在前，不含问题清单）
GET  /api/projects/{code}/deliverables/{dcode}/reviews/{rid}      某次评审：结论、计数、问题清单、评审报告、驳回记录
POST /api/projects/{code}/deliverables/{dcode}/reviews/{rid}/waivers  项目经理驳回评审 Agent 提出的一条阻断（必须写理由）
GET  /api/projects/{code}/deliverables/{dcode}/signoff            签署流程：状态、门禁、最近评审、流程记录
POST /api/projects/{code}/deliverables/{dcode}/signoff/submit     顾问审核完成，提交签署（门禁不过 409）
POST /api/projects/{code}/deliverables/{dcode}/signoff/sign       项目经理签署（非项目经理 403）
POST /api/projects/{code}/deliverables/{dcode}/signoff/return     项目经理退回修改（必须写理由）
POST /api/projects/{code}/deliverables/{dcode}/signoff/review     五期 A83：项目经理复核某章当前版本 {seq, version}（不能复核自己写的版本）

四期 A26：
GET  /api/projects/{code}/deliverables/{dcode}/revise             一键修订状态（最近一次任务、剩余机械问题、是否转人工）
POST /api/projects/{code}/deliverables/{dcode}/revise             一键修订（202，后台执行，最多 REVISE_MAX_ROUNDS 轮）
POST /api/projects/{code}/deliverables/{dcode}/client-feedback    录入客户意见（每条一张确认卡）
POST /api/projects/{code}/deliverables/{dcode}/signoff/expert     六期 #1133：深度交付知识专家审阅 {decision: approve|return, comment}
POST /api/projects/{code}/deliverables/{dcode}/signoff/merged     核对与签署合并（D3 门禁 0 问题，项目经理）
GET  /api/deliverables/batch-sign                                本人任经理的项目里待签的 D3 及能否签
POST /api/deliverables/batch-sign                                批量签（逐份判、逐份审计）
五期 A76：
GET  /api/projects/{code}/gates/sign                             有交付件待签署的关口（各关口同下一行）
GET  /api/projects/{code}/gates/{phase}/sign                     关口（PHASES 序号）待签交付件及本人能否一次签完
POST /api/projects/{code}/gates/{phase}/sign                     按关口合签：任一份不能签整批不签（409），签署记录与审计仍每份一条
五期 A21：
GET  /api/projects/{code}/deliverables/{dcode}/basis              签署锁定的依据清单、依据变化、进行中的更正版 / 增量版及增量段落
POST /api/projects/{code}/deliverables/{dcode}/correction         项目经理一键生成更正版 / 增量版草稿（只改受影响段落）
GET  /api/projects/{code}/baseline                                基线交付包：包版本、合并依据清单、各交付件状态
六期 #1523 A224 审阅分级：
GET  /api/projects/{code}/deliverables/{dcode}/review-tier        当前级别（签 / 审 / 看 / 免）、来源、项目升级、自检升级；审级另列各章与基线是否一致
POST /api/projects/{code}/deliverables/{dcode}/review-tier        项目经理升级 {level}（只能升不能降，降级 / 平级 422，非项目经理 403）
POST /api/projects/{code}/deliverables/{dcode}/review/bulk-pass   审级：与产品基线一致的段一键批量通过（非审级 409）
POST /api/projects/{code}/deliverables/{dcode}/review/pass        审级：逐条通过差异段、Agent 标出项 {seq}
签署接口另按写签分离阻断（对客户交付件按章判断：起草人、最后修改人的章未经另一位项目经理复核不能签，403）。
严格保护 422。规则见 app/project/quality.py、app/project/revise.py。
"""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core import proxy
from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import is_manager, project_for_member, require_business
from ..models import Project, QualityReview, ReviewWaiver, SignOff, User
from ..project import ask_now, basis_lock, card_model
from ..project import confirmations as conf_svc
from ..project import deliverables as dsvc
from ..project import expert_sample
from ..project import quality as svc
from ..project import review_tier
from ..project import revise as revise_svc
from ..project import draft_job as draft_svc

router = APIRouter(prefix="/api/projects", tags=["quality"], dependencies=[Depends(require_business)])


class ReviewOut(BaseModel):
    id: int
    revision: int
    versions: dict
    status: str
    conclusion: str
    conclusion_name: str
    blocking: int
    major: int
    minor: int
    open_blocking: int           # 未驳回的阻断（门禁按它判断）
    waived: int                  # 已驳回的阻断
    stale: bool                  # 交付件在评审后有修改
    error: str
    model: str
    prompt_version: str
    created_by: str
    created_at: datetime
    finished_at: datetime | None


class WaiverOut(BaseModel):
    issue: int                   # 问题清单下标
    reason: str
    actor: str
    created_at: datetime


class ReviewDetail(ReviewOut):
    issues: list[dict]           # 每条另有 waivable：评审 Agent 提出的阻断，项目经理可以驳回
    report: str
    waivers: list[WaiverOut]


class WaiveIn(BaseModel):
    issue: int = Field(ge=0)
    reason: str = Field(max_length=svc.MAX_COMMENT)


class SignOffOut(BaseModel):
    id: int
    action: str
    revision: int
    versions: dict
    review_id: int | None
    waived: int                  # 依据的评审中被驳回的阻断条数
    comment: str
    actor: str
    created_at: datetime


class SignOffState(BaseModel):
    deliverable: str
    status: str
    revision: int
    gate: bool
    reasons: list[str]
    latest_review: ReviewOut | None
    history: list[SignOffOut]
    # 四期 A26
    drafters: list[str] = []          # 起草人（各章第 1 版作者）
    last_modifiers: list[str] = []    # 最后修改人（各章当前版本作者）
    separation_exempt: bool = False   # 写签分离豁免（对内件，默认 D3）
    sign_block: str = ""              # 当前用户因写签分离不能签的原因；空 = 无冲突
    merged: bool = False              # 走核对与签署合并（D3）
    merged_ready: bool = False        # 现在就能一步签
    # 五期 A83 按章复核
    sign_conflicts: list[int] = []    # 当前用户因写签分离要先经他人复核的章
    reviewable: list[dict] = []       # 当前用户可复核、且有项目经理等着的章 {seq, title, version, author, waiting}
    section_reviews: list[dict] = []  # 当前有效的复核 {seq, version, actor}
    # 五期 A54 待确认卡进门禁
    notes: list[str] = []             # 提示类卡：只提醒，不拦提交签署
    defaulted: int = 0                # 按推荐一键处理（按默认写法）的卡数，签署时给项目经理看
    defaulted_sections: list[int] = []  # 这些卡关联的章
    submitted_by: str = ""            # 最近一次提交人；platform = 平台自动提交
    # 六期 #1133 深度交付知识专家审阅
    expert_required: bool = False     # 本件签署前须知识专家审阅（深度交付的对客户交付件）
    expert_block: str = ""            # 还没审阅通过的原因；空 = 不需要或已通过
    can_expert_review: bool = False   # 当前用户现在可以审阅（深度）
    sample_pending: bool = False      # 六期 #1308：标准深度签署后被抽中、等知识专家事后审阅
    can_sample_review: bool = False   # 当前用户现在可以审阅
    # 六期 #1888（总成 6.8 第 5 条）：审阅看什么。严格保护项目只看摘要卡版本（占位符正文 + 摘要卡 S-xx，无客户原文入口）
    review_basis: str = "evidence"    # evidence = 项目证据；summary_cards = 去标识摘要卡


class SectionReviewIn(BaseModel):
    seq: int = Field(ge=1)
    version: int = Field(ge=1)


class CommentIn(BaseModel):
    comment: str = Field(default="", max_length=svc.MAX_COMMENT)


def _raise(e: Exception):
    raise HTTPException(e.status, e.detail) from e


def _load(db: Session, code: str, dcode: str, user: User):
    p = project_for_member(db, code, user)
    try:
        return p, dsvc.require_deliverable(db, p, dcode)
    except dsvc.DeliverableError as e:
        _raise(e)


def _review(db: Session, r: QualityReview, revision: int) -> dict:
    b = svc.blocking_of(db, r)
    return {"open_blocking": b.remaining, "waived": b.waived, "id": r.id, "revision": r.revision, "versions": r.versions or {}, "status": r.status,
            "conclusion": r.conclusion, "conclusion_name": svc.CONCLUSIONS.get(r.conclusion, ""),
            "blocking": r.blocking, "major": r.major, "minor": r.minor, "stale": r.revision != revision,
            "error": r.error, "model": r.model, "prompt_version": r.prompt_version, "created_by": r.created_by,
            "created_at": r.created_at, "finished_at": r.finished_at}


def _signoff(db: Session, s: SignOff) -> SignOffOut:
    r = db.get(QualityReview, s.review_id) if s.review_id else None
    return SignOffOut(id=s.id, action=s.action, revision=s.revision, versions=s.versions or {}, review_id=s.review_id,
                      waived=svc.blocking_of(db, r).waived if r else 0,
                      comment=s.comment, actor=s.actor, created_at=s.created_at)


def _detail(db: Session, r: QualityReview, revision: int) -> ReviewDetail:
    issues = [{**i, "waivable": svc.waivable(i)} for i in r.issues or []]
    return ReviewDetail(**_review(db, r, revision), issues=issues, report=r.report,
                        waivers=[_waiver(w) for w in svc.list_waivers(db, r)])


def _waiver(w: ReviewWaiver) -> WaiverOut:
    return WaiverOut(issue=w.issue_index, reason=w.reason, actor=w.actor, created_at=w.created_at)


@router.post("/{code}/deliverables/{dcode}/reviews", response_model=ReviewOut, status_code=202)
def request_review(code: str, dcode: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p, d = _load(db, code, dcode, user)
    try:
        r = svc.request_review(db, user, p, d)
    except svc.QualityError as e:
        _raise(e)
    return ReviewOut(**_review(db, r, d.revision))


@router.get("/{code}/deliverables/{dcode}/reviews", response_model=list[ReviewOut])
def list_reviews(code: str, dcode: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _, d = _load(db, code, dcode, user)
    return [ReviewOut(**_review(db, r, d.revision)) for r in svc.list_reviews(db, d)]


@router.get("/{code}/deliverables/{dcode}/reviews/{rid}", response_model=ReviewDetail)
def get_review(code: str, dcode: str, rid: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _, d = _load(db, code, dcode, user)
    r = db.get(QualityReview, rid)
    if r is None or r.deliverable_id != d.id:
        raise HTTPException(404, "评审记录不存在")
    return _detail(db, r, d.revision)


@router.post("/{code}/deliverables/{dcode}/reviews/{rid}/waivers", response_model=ReviewDetail)
def waive_issue(code: str, dcode: str, rid: int, body: WaiveIn, db: Session = Depends(get_db),
                user: User = Depends(current_user)):
    p, d = _load(db, code, dcode, user)
    r = db.get(QualityReview, rid)
    if r is None or r.deliverable_id != d.id:
        raise HTTPException(404, "评审记录不存在")
    try:
        svc.waive(db, user, p, d, r, body.issue, body.reason)
    except svc.QualityError as e:
        _raise(e)
    db.refresh(d)
    return _detail(db, r, d.revision)


def _state(db: Session, d, user: User) -> SignOffState:
    p, snap = db.get(Project, d.project_id), svc.snapshot(d)
    g = svc.gate(db, d)
    latest = svc.latest_review(db, d)
    drafters, last = svc.writers(d)
    merged = svc.merged_kind(d)
    dflt = card_model.defaulted(db, d)
    return SignOffState(deliverable=d.code, status=d.status, revision=d.revision,
                        gate=g.ok and d.status != "signed", reasons=g.reasons,
                        latest_review=ReviewOut(**_review(db, latest, d.revision)) if latest else None,
                        history=[_signoff(db, s) for s in svc.list_signoffs(db, d)],
                        drafters=sorted(drafters), last_modifiers=sorted(last),
                        separation_exempt=svc.separation_exempt(d),
                        sign_block=svc.separation_conflict(db, p, d, user.username), merged=merged,
                        merged_ready=merged and not svc.merged_check(db, d),
                        sign_conflicts=[seq for seq, _ in svc.section_conflicts(db, p, d, user.username)],
                        reviewable=svc.reviewable_sections(db, p, d, user),
                        section_reviews=[{"seq": int(seq), "version": snap[seq], "actor": a}
                                         for seq, who in sorted(svc.section_reviews(db, d).items(), key=lambda x: int(x[0]))
                                         for a in sorted(who)],
                        notes=g.notes, defaulted=len(dflt),
                        defaulted_sections=sorted({c.section_seq for c in dflt if c.section_seq}),
                        submitted_by=svc.last_submit_actor(db, d) if d.status == "review" else "",
                        expert_required=svc.expert_required(db, p, d), expert_block=svc.expert_block(db, p, d),
                        can_expert_review=svc.expert_refusal(db, p, d, user) is None,
                        sample_pending=expert_sample.pending(db, d) is not None,
                        can_sample_review=expert_sample.refusal(db, d, user) is None,
                        review_basis="summary_cards" if p.tier == "strict" else "evidence")


@router.get("/{code}/deliverables/{dcode}/signoff", response_model=SignOffState)
def signoff_state(code: str, dcode: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _, d = _load(db, code, dcode, user)
    return _state(db, d, user)


def _act(fn, code: str, dcode: str, body: "CommentIn", db: Session, user: User) -> SignOffState:
    p, d = _load(db, code, dcode, user)
    try:
        fn(db, user, p, d, body.comment)
    except svc.QualityError as e:
        _raise(e)
    db.refresh(d)
    return _state(db, d, user)


@router.post("/{code}/deliverables/{dcode}/signoff/submit", response_model=SignOffState)
def signoff_submit(code: str, dcode: str, body: CommentIn, db: Session = Depends(get_db),
                   user: User = Depends(current_user)):
    return _act(svc.submit, code, dcode, body, db, user)


@router.post("/{code}/deliverables/{dcode}/signoff/sign", response_model=SignOffState,
             dependencies=[Depends(proxy.no_proxy_sign)])   # 六期 #1767：签署不可代理
def signoff_sign(code: str, dcode: str, body: CommentIn, db: Session = Depends(get_db),
                 user: User = Depends(current_user)):
    out = _act(svc.sign, code, dcode, body, db, user)
    p, d = _load(db, code, dcode, user)
    ask_now.on_sign(db, user, p, d)            # 六期 B49：签署后落补经验卡进“我的任务”（不阻塞）
    return out


@router.post("/{code}/deliverables/{dcode}/signoff/resign", response_model=SignOffState,
             dependencies=[Depends(proxy.no_proxy_sign)])   # issue 1880：补签同签署，不可代理
def signoff_resign(code: str, dcode: str, body: CommentIn, db: Session = Depends(get_db),
                   user: User = Depends(current_user)):
    return _act(svc.resign, code, dcode, body, db, user)


@router.post("/{code}/deliverables/{dcode}/signoff/return", response_model=SignOffState)
def signoff_return(code: str, dcode: str, body: CommentIn, db: Session = Depends(get_db),
                   user: User = Depends(current_user)):
    return _act(svc.send_back, code, dcode, body, db, user)


@router.post("/{code}/deliverables/{dcode}/signoff/review", response_model=SignOffState)
def signoff_section_review(code: str, dcode: str, body: SectionReviewIn, db: Session = Depends(get_db),
                           user: User = Depends(current_user)):
    p, d = _load(db, code, dcode, user)
    try:
        svc.review_section(db, user, p, d, body.seq, body.version)
    except svc.QualityError as e:
        _raise(e)
    db.refresh(d)
    return _state(db, d, user)


class ExpertReviewIn(BaseModel):
    decision: str = Field(max_length=10)
    comment: str = Field(default="", max_length=2000)


@router.post("/{code}/deliverables/{dcode}/signoff/expert", response_model=SignOffState)
def signoff_expert(code: str, dcode: str, body: ExpertReviewIn, db: Session = Depends(get_db),
                   user: User = Depends(current_user)):
    """六期 #1133：深度交付知识专家审阅（approve 通过 / return 驳回回起草，驳回必须写理由）。"""
    p, d = _load(db, code, dcode, user)
    try:
        svc.expert_review(db, user, p, d, body.decision, body.comment)
    except svc.QualityError as e:
        _raise(e)
    db.refresh(d)
    return _state(db, d, user)


class SampleReviewIn(BaseModel):
    result: str = Field(max_length=10)
    comment: str = Field(default="", max_length=2000)
    category: str = Field(default="", max_length=32)


@router.post("/{code}/deliverables/{dcode}/signoff/sample")
def signoff_sample(code: str, dcode: str, body: SampleReviewIn, db: Session = Depends(get_db),
                   user: User = Depends(current_user)) -> dict:
    """六期 #1308：标准深度签署后抽检，知识专家事后审阅（pass 通过 / issue 发现问题，登记质量事件）。"""
    p, d = _load(db, code, dcode, user)
    try:
        incident = expert_sample.review(db, user, p, d, body.result, body.comment, body.category)
    except expert_sample.SampleError as e:
        raise HTTPException(status_code=e.status, detail=e.detail) from None
    return {"result": body.result, "incident": incident}


@router.post("/{code}/deliverables/{dcode}/signoff/merged", response_model=SignOffState)
def signoff_merged(code: str, dcode: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p, d = _load(db, code, dcode, user)
    try:
        svc.sign_merged(db, user, p, d)
    except svc.QualityError as e:
        _raise(e)
    db.refresh(d)
    return _state(db, d, user)


# ---- 按关口合签（五期 A76）----

@router.get("/{code}/gates/sign")
def gate_list(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return {"gates": svc.gate_list(db, user, p)}


@router.get("/{code}/gates/{phase}/sign")
def gate_state(code: str, phase: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return svc.gate_state(db, user, p, phase)
    except svc.QualityError as e:
        _raise(e)


@router.post("/{code}/gates/{phase}/sign", dependencies=[Depends(proxy.no_proxy_sign)])
def gate_sign(code: str, phase: int, body: CommentIn, db: Session = Depends(get_db),
              user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        signed = svc.gate_sign(db, user, p, phase, body.comment)
    except svc.QualityError as e:
        _raise(e)
    return {"phase": phase, "signed": signed}


# ---- 签署锁定依据、更正版 / 增量版、基线交付包（五期 A21）----

@router.get("/{code}/deliverables/{dcode}/basis")
def basis_state(code: str, dcode: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p, d = _load(db, code, dcode, user)
    return {**basis_lock.state(db, p, d), "is_manager": is_manager(db, p, user)}


@router.post("/{code}/deliverables/{dcode}/correction", status_code=201)
def correction_start(code: str, dcode: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p, d = _load(db, code, dcode, user)
    if not is_manager(db, p, user):
        raise HTTPException(403, "只有项目经理能生成更正版 / 增量版")
    try:
        out = basis_lock.start(db, user, p, d)
    except (basis_lock.CorrectionError, dsvc.DeliverableError) as e:
        _raise(e)
    db.refresh(d)
    return {**out, "state": basis_lock.state(db, p, d)}


@router.get("/{code}/baseline")
def baseline_package(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return basis_lock.package(db, project_for_member(db, code, user))


# ---- 一键修订、客户意见（四期 A26）----

class ReviseState(BaseModel):
    status: str                  # 最近一次修订任务：queued / running / done / failed；没修订过为空
    trigger: str
    created_at: datetime | None
    finished_at: datetime | None
    error: str
    max_rounds: int
    mechanical_open: int         # 当前评审里还没修的机械问题
    pending_feedback: int        # 已采纳、还没修订的客户意见
    handoff: bool                # 自动修订已结束、仍有机械问题：转人工


@router.get("/{code}/deliverables/{dcode}/revise", response_model=ReviseState)
def revise_state(code: str, dcode: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p, d = _load(db, code, dcode, user)
    return ReviseState(**revise_svc.state(db, p, d))


@router.post("/{code}/deliverables/{dcode}/revise", response_model=ReviseState, status_code=202)
def revise_start(code: str, dcode: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p, d = _load(db, code, dcode, user)
    try:
        revise_svc.start(db, user, p, d)
    except revise_svc.RevisionError as e:
        _raise(e)
    db.refresh(d)
    return ReviseState(**revise_svc.state(db, p, d))


class DraftJobIn(BaseModel):
    seq: int | None = Field(default=None, ge=1)     # 空 = 本交付件全部章节


class DraftJobState(BaseModel):
    job_id: int | None
    status: str                  # "" 没起草过 / queued / running / done / failed
    seqs: list[int]
    created_at: datetime | None
    finished_at: datetime | None
    error: str
    waiting_model: bool          # 总成附录 F.3：排队等模型恢复
    basis_ok: bool               # 依据齐前置（issue 1898 同一口径）
    basis_missing: list[str]


@router.get("/{code}/deliverables/{dcode}/draft-jobs", response_model=DraftJobState)
def draft_job_state(code: str, dcode: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """issue 2476：“让 Agent 起草”最近一次后台任务状态与依据齐前置（项目成员，非成员 404）。"""
    p, d = _load(db, code, dcode, user)
    return DraftJobState(**draft_svc.state(db, p, d))


@router.post("/{code}/deliverables/{dcode}/draft-jobs", response_model=DraftJobState, status_code=202)
def draft_job_start(code: str, dcode: str, body: DraftJobIn, db: Session = Depends(get_db),
                    user: User = Depends(current_user)):
    """issue 2476（总成 2.10 动词通则）：让 Agent 起草一章或全部章节 → jobs.enqueue，完成后写成草稿新版本；依据不齐 409。"""
    p, d = _load(db, code, dcode, user)
    try:
        draft_svc.start(db, user, p, d, body.seq)
    except (draft_svc.DraftJobError, dsvc.DeliverableError) as e:
        _raise(e)
    db.refresh(d)
    return DraftJobState(**draft_svc.state(db, p, d))


class ReopenIn(BaseModel):
    reason: str = Field(min_length=2, max_length=500)


@router.post("/{code}/deliverables/{dcode}/reopen")
def reopen(code: str, dcode: str, body: ReopenIn, db: Session = Depends(get_db),
           user: User = Depends(current_user)) -> dict:
    """issue 1233（54-v4 M.reopen）：已完成的工序页重新打开 = 已签署的交付件回到起草（v+1 草稿），原因必填，只有项目经理。"""
    p, d = _load(db, code, dcode, user)
    if not is_manager(db, p, user):
        raise HTTPException(403, "只有项目经理能重新打开")
    reason = body.reason.strip()
    if len(reason) < 2:
        raise HTTPException(422, "请写明重新打开的原因")
    if not revise_svc.reopen(db, user, p, d, reason=reason, trigger="manual"):
        raise HTTPException(409, "这份交付件还没签署，不用重新打开")
    return {"code": d.code, "status": d.status, "revision": d.revision}


class FeedbackItem(BaseModel):
    section: int | None = Field(default=None, ge=1)
    text: str = Field(max_length=conf_svc.MAX_TEXT)


class FeedbackIn(BaseModel):
    items: list[FeedbackItem] = Field(max_length=conf_svc.MAX_FEEDBACK_ITEMS)


@router.post("/{code}/deliverables/{dcode}/client-feedback", status_code=201)
def client_feedback(code: str, dcode: str, body: FeedbackIn, db: Session = Depends(get_db),
                    user: User = Depends(current_user)) -> dict:
    p, d = _load(db, code, dcode, user)
    try:
        cards = conf_svc.create_feedback(db, user, p, d, [(i.section, i.text) for i in body.items])
    except conf_svc.ConfirmationError as e:
        _raise(e)
    return {"confirmations": [c.id for c in cards]}


# ---- D3 批量签（四期 A26）：跨项目，路径不在 /api/projects 下 ----

batch_router = APIRouter(prefix="/api/deliverables", tags=["quality"], dependencies=[Depends(require_business)])


class BatchItem(BaseModel):
    project: str = Field(max_length=32)
    deliverable: str = Field(default="D3", max_length=8)


class BatchIn(BaseModel):
    items: list[BatchItem] = Field(min_length=1, max_length=50)


@batch_router.get("/batch-sign")
def batch_candidates(db: Session = Depends(get_db), user: User = Depends(current_user)) -> list[dict]:
    return svc.batch_candidates(db, user)


@batch_router.post("/batch-sign", dependencies=[Depends(proxy.no_proxy_sign)])
def batch_sign(body: BatchIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> list[dict]:
    return svc.batch_sign(db, user, [(i.project, i.deliverable.upper()) for i in body.items])


# ---- 六期 #1523 A224：审阅分级 ----

class TierRaiseIn(BaseModel):
    level: str = Field(max_length=16)
    rev: int | None = Field(default=None, ge=0)   # #2480：所读审阅级版本号，不一致 409


class TierPassIn(BaseModel):
    seq: int = Field(ge=1)


def _tier(fn, *args) -> None:
    try:
        fn(*args)
    except review_tier.TierError as e:
        raise HTTPException(e.status, e.detail) from None


@router.get("/{code}/deliverables/{dcode}/review-tier")
def tier_view(code: str, dcode: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p, d = _load(db, code, dcode, user)
    return review_tier.view(db, p, d)


@router.post("/{code}/deliverables/{dcode}/review-tier")
def tier_raise(code: str, dcode: str, body: TierRaiseIn, db: Session = Depends(get_db),
               user: User = Depends(current_user)) -> dict:
    p, d = _load(db, code, dcode, user)
    _tier(review_tier.raise_level, db, user, p, d, body.level, is_manager(db, p, user), body.rev)
    return review_tier.view(db, p, d)


@router.post("/{code}/deliverables/{dcode}/review/bulk-pass")
def tier_bulk_pass(code: str, dcode: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p, d = _load(db, code, dcode, user)
    _tier(review_tier.bulk_pass, db, user, p, d, is_manager(db, p, user))
    return review_tier.view(db, p, d)


@router.post("/{code}/deliverables/{dcode}/review/pass")
def tier_pass(code: str, dcode: str, body: TierPassIn, db: Session = Depends(get_db),
              user: User = Depends(current_user)) -> dict:
    p, d = _load(db, code, dcode, user)
    _tier(review_tier.pass_sections, db, user, p, d, [body.seq], is_manager(db, p, user))
    return review_tier.view(db, p, d)


# ---- 六期 #1606 A249：定稿按审阅分级（签进定稿链 / 审通过即定稿 / 看直接定稿 / 免无定稿）----

@router.post("/{code}/deliverables/{dcode}/finalize")
def finalize(code: str, dcode: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p, d = _load(db, code, dcode, user)
    try:
        return review_tier.finalize(db, user, p, d, is_manager(db, p, user))
    except review_tier.TierError as e:
        raise HTTPException(e.status, e.detail) from None
