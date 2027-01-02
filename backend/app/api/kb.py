"""知识投料接口（投料箱）。要求业务角色。

POST /api/kb/intake          上传一个文件（multipart，字段名 file；可选 project 来源项目，须是成员，否则 404；
                             A96：可选 client 平台外项目客户代号、gap “补这个”的缺口编号），
                             返回投料记录（不含来源项目）；机密级命中 422、重复 409；
                             A219：带程序锁定区标记的 Word：知识管理员投的转公司模板新版候选（返回 routed=template_candidate），
                             其他角色 422（模板请交知识管理员登记）；
                             客户来源的模板 422 已拒收
GET  /api/kb/intake/wanted   A96“现在最缺”：投料能补的缺口最多 3 条
GET  /api/kb/intake          投料列表：知识专家、知识管理员看全部，其他人只看自己上传的
DELETE /api/kb/intake/{id}   撤回投料（#906，只限上传人；冒烟测试收尾）：删原件、解析和去标识结果；已起草草稿 409
GET  /api/kb/intake/{id}     投料详情，附前 20 个片段预览（去标识通过后为去标识后的内容）；看不到的一律 404
GET  /api/kb/intake/{id}/deid           去标识报告（不含原文）+ 去标识后预览
POST /api/kb/intake/{id}/deid/rerun     带补充词重跑去标识（知识专家、知识管理员；补充词不保存）
POST /api/kb/intake/{id}/deid/decision  确认去标识结果：pass / reject（知识管理员，不能是上传者本人；
                                        B62 涉及客户/机构的例外再由业务负责人批准）
GET  /api/kb/deid/weekly                去标识处置周汇总（B62：业务负责人、知识管理员；只有计数）
POST /api/kb/intake/{id}/source-fields  上传人补齐自动起草草稿的待补来源字段（#746）：
                             {"industry": 来源行业, "reuse": "allowed" | "denied"}；不是上传人 403，没有待补 409

顾问也可以投料（架构设计：顾问“可以投料和反馈”）。投料只是原料，进入知识库还要去标识和双人审核。
"""
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT, PROJECT_LEAD, require_business, roles_of
from ..kb import cite_archive, deid, deid_flow, intake, intake_draft, parse
from ..models import KbUpload, User

router = APIRouter(prefix="/api/kb", tags=["kb"], dependencies=[Depends(require_business)])

PREVIEW_CHUNKS = 20
NOT_FOUND = "投料记录不存在"


class UploadOut(BaseModel):
    id: int
    filename: str
    kind: str
    size: int
    status: str             # received 待解析 / parsed 已解析 / failed 解析失败
    error: str
    page_count: int
    section_count: int
    chunk_count: int
    char_count: int
    uploaded_by: str
    created_at: datetime
    parsed_at: datetime | None
    golden_hint: bool = False   # #922：投料人勾了“我觉得可以推荐为黄金样例”（只作参考）
    pending_reason: str = ""    # #906：去标识待确认的原因（为什么没自动通过），不含原文
    cited: int = 0              # 六期 B80：这份投料产生的条目累计被引用次数（投料箱“被引用 N 次”）
    published: bool = False     # #1129：这份投料产生的条目已有现行（已发布）版本
    golden_note: str = ""       # #1224 K1 / #1293：投料时勾黄金样例的核对结论（投料返回与“我投的”列表）
    reject_reason: str = ""     # #1129：去标识退回时审核意见的第一句（投料箱“退回加一句原因”）


class UploadDetail(UploadOut):
    preview: list[dict]     # [{heading, text}]，前 20 个片段
    pending_fields: list[str] = []   # #746：自动起草的草稿待补的来源字段（上传人补齐）
    draft_count: int = 0             # #978：自动起草出的草稿数；为 0 时页面才给手填“建知识条目”兜底


def _sees_all(db: Session, user: User) -> bool:
    return bool(roles_of(db, user.id) & {KNOWLEDGE_EXPERT, KNOWLEDGE_ADMIN})


def _out(up: KbUpload, db: Session | None = None) -> UploadOut:
    out = UploadOut.model_validate(up, from_attributes=True)
    if db is not None and up.status == "deid_pending":
        out.pending_reason = deid_flow.pending_reason(up, deid_flow.latest_report(db, up.id))
    return out


class TemplateRoutedOut(BaseModel):
    """六期 A219：投料识别为公司模板，已转新版候选（不进知识条目）。"""
    routed: str = "template_candidate"
    template_candidate: int     # 候选版本编号（公司模板 › 版本与审批）
    label: str
    message: str


@router.post("/intake", response_model=UploadOut | TemplateRoutedOut, status_code=201)
def submit(file: UploadFile = File(...), project: str = Form("", max_length=32), client: str = Form("", max_length=24),
           gap: int = Form(0, ge=0), golden: bool = Form(False), db: Session = Depends(get_db), user: User = Depends(current_user)):
    limit = parse.max_bytes()
    data = file.file.read(limit + 1)   # 同步端点在线程池执行，不阻塞事件循环
    if len(data) > limit:
        raise HTTPException(413, f"文件超过 {limit // 1024 // 1024}MB")
    try:
        r = intake.submit(db, user, file.filename or "", data, file.content_type or "", project, client=client, gap=gap,
                          golden=golden)
    except intake.IntakeError as e:
        raise HTTPException(e.status, e.detail) from e
    if r.upload is None:
        t = r.template or {}
        return TemplateRoutedOut(template_candidate=t["id"], label=t.get("label", ""),
                                 message=f"已转模板候选 {t.get('label', '')}，待知识管理员审，不进知识条目")
    return _out(r.upload).model_copy(update={"golden_note": r.golden_note})


class WantedOut(BaseModel):
    id: int
    label: str              # #906：产品 · 交付链步骤 第 N 章（中文，不含内部编号）
    key: str = ""           # 内部键 产品.槽位编号，只放悬停提示
    need: str               # 方法 / 实践 / 样例
    demand: int             # 需要它的在做 / 即将开工项目数
    domain: str = ""        # #2620：控制域名（槽位检查点所属域；旧格式槽位为空）
    layer: str = ""         # #2620：知识层（槽位新格式 layer，旧格式取 need）
    impact: str = ""        # #2620：影响（第 N 章 · M 个项目；不出项目编号）


@router.get("/intake/wanted", response_model=list[WantedOut])
def wanted(db: Session = Depends(get_db)):
    """六期 A96“现在最缺”：投料能补的开着的缺口，按统一紧迫度最多 3 条。"""
    return intake.wanted(db)


class RoutedOut(BaseModel):
    template_candidate: int     # 公司模板候选版本编号
    label: str
    uploaded_at: str | None = None
    status: str                 # “已转模板候选 → 公司模板”
    stage_name: str = ""        # 候选眼下在哪一环
    link: str


@router.get("/intake/routed", response_model=list[RoutedOut])
def list_routed(user: User = Depends(current_user)):
    """#1869（总成 6.4 v3.5）：“我投的”去向行——误投后已转公司模板候选的，只给投料人本人。"""
    return intake.routed(user)


@router.get("/intake", response_model=list[UploadOut])
def list_uploads(db: Session = Depends(get_db), user: User = Depends(current_user)):
    q = select(KbUpload).order_by(KbUpload.id.desc()).limit(200)
    if not _sees_all(db, user):
        mine = KbUpload.uploaded_by == user.username
        lead = _owner_queue(db, user)                     # B62：负责人另看待自己批准的去标识件
        q = q.where(or_(mine, KbUpload.id.in_(lead)) if lead else mine)
    ups = list(db.scalars(q))
    ids = [u.id for u in ups]
    cited = cite_archive.cited_by_upload(db, ids)
    published = cite_archive.published_uploads(db, ids)
    reasons = deid_flow.reject_reasons(db, [u.id for u in ups if u.status == "deid_rejected"])
    golden = intake.golden_notes(db, ids)
    return [_out(u, db).model_copy(update={"cited": cited.get(u.id, 0), "published": u.id in published,
                                           "reject_reason": reasons.get(u.id, ""), "golden_note": golden.get(u.id, "")})
            for u in ups]


@router.get("/intake/{upload_id}", response_model=UploadDetail)
def get_upload(upload_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    up = _visible_upload(db, upload_id, user)
    if up.status.startswith("deid_"):
        report = deid_flow.latest_report(db, up.id)
        preview = deid_flow.preview(report, PREVIEW_CHUNKS) if report else []
    elif up.status == "parsed":
        preview = (intake.parsed_result(up) or {}).get("chunks", [])[:PREVIEW_CHUNKS]
    else:
        preview = []
    return UploadDetail(**_out(up, db).model_dump(), preview=preview,
                        pending_fields=intake_draft.pending_fields(db, up.id),
                        draft_count=intake_draft.draft_count(db, up.id))


@router.delete("/intake/{upload_id}", status_code=204)
def withdraw_upload(upload_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> None:
    """#906 撤回投料：只限上传人（别人一律 404）；已起草条目草稿的 409。"""
    up = db.get(KbUpload, upload_id)
    if up is None or up.uploaded_by != user.username:
        raise HTTPException(404, NOT_FOUND)
    try:
        intake.withdraw(db, up, user.username)
    except intake.IntakeError as e:
        raise HTTPException(e.status, e.detail) from e


# ---- 去标识 ----

class DeidReportOut(BaseModel):
    """去标识审查报告：只有类别、占位符、次数和章节位置，没有原文。"""
    id: int
    status: str
    total: int
    replacements: list[dict]
    agent_status: str
    agent_note: str
    conclusion: str
    risk_level: str
    combination_risks: list[dict]
    manual_items: list[str]
    safe_filename: str
    created_by: str
    created_at: datetime
    reviewed_by: str
    reviewed_at: datetime | None
    comment: str
    preview: list[dict] = []
    to_lead: bool = False           # AD33：无第二位知识管理员，已转业务负责人确认


class TermIn(BaseModel):
    term: str = Field(min_length=1, max_length=100)
    category: str = Field(max_length=16)


class RerunIn(BaseModel):
    extra_terms: list[TermIn] = Field(default_factory=list, max_length=50)


class DecisionIn(BaseModel):
    decision: str = Field(pattern="^(pass|reject)$")
    comment: str = Field(default="", max_length=1000)


def _owner_queue(db: Session, user: User) -> set[int]:
    if PROJECT_LEAD not in roles_of(db, user.id):
        return set()
    return deid_flow.owner_pending_ids(db) | deid_flow.to_lead_ids(db)      # AD33：无第二位知识管理员的待确认件


def _visible_upload(db: Session, upload_id: int, user: User) -> KbUpload:
    up = db.get(KbUpload, upload_id)
    if up is None or (up.uploaded_by != user.username and not _sees_all(db, user)
                      and up.id not in _owner_queue(db, user)):
        raise HTTPException(404, NOT_FOUND)
    return up


def _report_out(report, db: Session | None = None, up: KbUpload | None = None) -> DeidReportOut:
    out = DeidReportOut.model_validate(report, from_attributes=True)
    out.preview = deid_flow.preview(report, PREVIEW_CHUNKS)
    out.to_lead = bool(db is not None and up is not None and report.status == deid_flow.PENDING
                       and deid_flow.to_lead(db, up))
    return out


@router.get("/intake/{upload_id}/deid", response_model=DeidReportOut)
def get_deid(upload_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    up = _visible_upload(db, upload_id, user)
    report = deid_flow.latest_report(db, up.id)
    if report is None:
        raise HTTPException(404, "还没有去标识报告（解析或去标识仍在进行）")
    return _report_out(report, db, up)


@router.post("/intake/{upload_id}/deid/rerun", response_model=DeidReportOut)
def rerun_deid(upload_id: int, body: RerunIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    up = _visible_upload(db, upload_id, user)
    if not _sees_all(db, user):
        raise HTTPException(403, "只有知识专家、知识管理员能重跑去标识")
    try:
        terms = [deid.Term(t.term.strip(), t.category) for t in body.extra_terms]
        report = deid_flow.run(db, up, user.username, terms)
    except ValueError as e:
        status = e.status if isinstance(e, deid_flow.DeidFlowError) else 422
        raise HTTPException(status, str(e)) from e
    return _report_out(report)


@router.post("/intake/{upload_id}/deid/decision", response_model=DeidReportOut)
def decide_deid(upload_id: int, body: DecisionIn, db: Session = Depends(get_db),
                user: User = Depends(current_user)):
    up = _visible_upload(db, upload_id, user)
    try:
        report = deid_flow.decide(db, up, user, body.decision, body.comment)
    except deid_flow.DeidFlowError as e:
        raise HTTPException(e.status, str(e)) from e
    return _report_out(report)


@router.get("/deid/weekly")
def deid_weekly(db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    if not roles_of(db, user.id) & {PROJECT_LEAD, KNOWLEDGE_ADMIN}:
        raise HTTPException(403, "去标识周汇总只给业务负责人、知识管理员")
    return deid_flow.weekly(db)


class SourceFieldsIn(BaseModel):
    industry: str = Field(default="", max_length=32)
    reuse: str = Field(pattern="^(allowed|denied)$")


@router.post("/intake/{upload_id}/source-fields")
def fill_source_fields(upload_id: int, body: SourceFieldsIn, db: Session = Depends(get_db),
                       user: User = Depends(current_user)) -> dict:
    up = _visible_upload(db, upload_id, user)
    try:
        return intake_draft.fill(db, user, up, body.industry, body.reuse)
    except intake_draft.FillError as e:
        raise HTTPException(e.status, str(e)) from e
