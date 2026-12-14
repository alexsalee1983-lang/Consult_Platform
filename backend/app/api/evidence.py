"""项目区资料与证据编号。要求业务角色；只有项目成员能看能写，非成员一律 404。

GET  /api/projects/{code}/evidences              证据清单（D-xx 客户资料、I-xx 访谈纪要、O-xx 现场观察）
GET  /api/projects/{code}/evidences/{evidence}   证据详情：纪要 / 观察带正文；资料带解析状态和前 20 节预览
POST /api/projects/{code}/documents              上传客户资料（multipart：file，可选 title），分配 D-xx；
                                                 机密级命中 422（不保存）、重复 409、严格保护 422
POST /api/projects/{code}/notes                  录入访谈纪要 / 现场观察（JSON），分配 I-xx / O-xx
POST /api/projects/{code}/notes/extract          纪要文件（multipart：file，.docx/.md/.txt ≤2MB）→ 正文，填进录入框；
                                                 不保存文件、不分配编号；机密级命中 422、严格保护 422
POST /api/projects/{code}/evidences/{evidence}/local-only
                                                 把资料标为仅现场使用（项目经理，写客户通知文号）：删除原件和
                                                 解析结果，不可撤销；同一文件再上传 422
"""
from datetime import date, datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..kb import parse
from ..models import Evidence, User
from ..models.evidence import EVIDENCE_KIND_NAMES
from ..project import client_requests
from ..project import evidence as ev_svc

router = APIRouter(prefix="/api/projects", tags=["evidence"], dependencies=[Depends(require_business)])

PREVIEW_SECTIONS = 20


class EvidenceOut(BaseModel):
    code: str
    kind: str                   # document / interview / observation
    kind_name: str
    title: str
    interviewee_role: str
    occurred_on: date | None
    chars: int
    status: str                 # 资料：received 待解析 / parsed 已解析 / failed 解析失败 / local_only 仅现场使用；纪要和观察：ready；已删除：deleted
    filename: str               # 资料的原文件名（只在项目区接口里出现）
    error: str
    created_by: str
    created_at: datetime
    local_only: bool = False
    local_only_at: datetime | None = None
    local_only_by: str = ""
    local_only_ref: str = ""
    deleted_at: datetime | None = None
    deleted_by: str = ""


class EvidenceDetail(EvidenceOut):
    content: str                # 纪要 / 观察正文
    preview: list[dict]         # 资料解析后的前 20 节 [{heading, text}]


class RenameIn(BaseModel):
    title: str   # 长度在服务层校验：非成员先得到 404，不因请求体先报 422


class LocalOnlyIn(BaseModel):
    request_ref: str = Field(max_length=64)


class NoteIn(BaseModel):
    kind: str = Field(pattern="^(interview|observation)$")
    title: str = Field(min_length=1, max_length=200)
    interviewee_role: str = Field(default="", max_length=100)
    occurred_on: date | None = None
    content: str = Field(min_length=1)


def _out(e: Evidence, cls=EvidenceOut, **extra):
    d = e.document
    return cls(code=e.code, kind=e.kind, kind_name=EVIDENCE_KIND_NAMES.get(e.kind, e.kind), title=e.title,
               interviewee_role=e.interviewee_role, occurred_on=e.occurred_on,
               chars=d.char_count if d else e.char_count,
               status="deleted" if e.deleted_at else d.status if d else "ready",
               filename=d.filename if d else "", error=d.error if d else "", created_by=e.created_by,
               created_at=e.created_at, local_only=bool(d and d.local_only),
               local_only_at=d.local_only_at if d else None, local_only_by=d.local_only_by if d else "",
               local_only_ref=d.local_only_ref if d else "", deleted_at=e.deleted_at, deleted_by=e.deleted_by,
               **extra)


def _raise(e: ev_svc.EvidenceError):
    raise HTTPException(e.status, e.detail) from e


@router.get("/{code}/evidences", response_model=list[EvidenceOut])
def list_evidences(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    return [_out(e) for e in ev_svc.list_evidences(db, p)]


@router.get("/{code}/evidences/{evidence}", response_model=EvidenceDetail)
def get_evidence(code: str, evidence: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    e = ev_svc.get_evidence(db, p, evidence)
    if e is None:
        raise HTTPException(404, "证据不存在")
    preview: list[dict] = []
    if e.document is not None:
        preview = (ev_svc.document_sections(e.document) or [])[:PREVIEW_SECTIONS]
    return _out(e, EvidenceDetail, content=e.content, preview=preview)


@router.post("/{code}/documents", response_model=EvidenceOut, status_code=201)
def upload_document(code: str, file: UploadFile = File(...), title: str = Form(default="", max_length=200),
                          db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    limit = parse.max_bytes()
    data = file.file.read(limit + 1)   # 同步端点在线程池执行，不阻塞事件循环
    if len(data) > limit:
        raise HTTPException(413, f"文件超过 {limit // 1024 // 1024}MB")
    try:
        r = ev_svc.upload_document(db, user, p, file.filename or "", data, file.content_type or "", title)
    except ev_svc.EvidenceError as e:
        _raise(e)
    db.refresh(r.evidence, attribute_names=["document"])
    return _out(r.evidence)


@router.post("/{code}/notes", response_model=EvidenceOut, status_code=201)
def add_note(code: str, body: NoteIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    try:
        e = ev_svc.add_note(db, user, p, body.kind, body.title, body.content, body.interviewee_role,
                            body.occurred_on)
    except ev_svc.EvidenceError as err:
        _raise(err)
    return _out(e)



class ExtractOut(BaseModel):
    content: str
    chars: int


@router.post("/{code}/notes/extract", response_model=ExtractOut)
def extract_note(code: str, file: UploadFile | None = File(default=None), db: Session = Depends(get_db),
                 user: User = Depends(current_user)):
    p = project_for_member(db, code, user)          # 先判成员（非成员 404），再看文件
    if file is None:
        raise HTTPException(422, "请选择纪要文件")
    data = file.file.read(ev_svc.NOTE_FILE_MAX + 1)
    try:
        text = ev_svc.extract_note(db, user, p, file.filename or "", data)
    except ev_svc.EvidenceError as err:
        _raise(err)
    return ExtractOut(content=text, chars=len(text))


@router.post("/{code}/evidences/{evidence}/local-only", response_model=EvidenceOut)
def mark_local_only(code: str, evidence: str, body: LocalOnlyIn, db: Session = Depends(get_db),
                    user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    e = ev_svc.get_evidence(db, p, evidence)
    if e is None:
        raise HTTPException(404, "证据不存在")
    try:
        ev_svc.mark_local_only(db, user, p, e, body.request_ref)
    except ev_svc.EvidenceError as err:
        _raise(err)
    db.refresh(e, attribute_names=["document"])
    return _out(e)


def _member_evidence(db: Session, code: str, evidence: str, user: User) -> tuple:
    p = project_for_member(db, code, user)
    e = ev_svc.get_evidence(db, p, evidence)
    if e is None:
        raise HTTPException(404, "证据不存在")
    return p, e


@router.patch("/{code}/evidences/{evidence}", response_model=EvidenceOut)
def rename_evidence(code: str, evidence: str, body: RenameIn, db: Session = Depends(get_db),
                    user: User = Depends(current_user)):
    """改标题（录入人或项目经理）：编号不变；标题过机密级检测，审计不记标题。"""
    p, e = _member_evidence(db, code, evidence, user)
    try:
        ev_svc.rename_evidence(db, user, p, e, body.title)
    except ev_svc.EvidenceError as err:
        _raise(err)
    return _out(e)


@router.delete("/{code}/evidences/{evidence}", response_model=EvidenceOut)
def delete_evidence(code: str, evidence: str, misfiled: bool = False, db: Session = Depends(get_db),
                    user: User = Depends(current_user)):
    """删除证据（录入人或项目经理，不可撤销）：编号保留不复用，内容和文件清空；已签署交付件引用的 409。
    misfiled=true（客户误交，#1237 第 7 条）：删除后在客户要求台账登记“误交资料删除并告知客户”，24 小时内告知。"""
    p, e = _member_evidence(db, code, evidence, user)
    try:
        ev_svc.delete_evidence(db, user, p, e)
    except ev_svc.EvidenceError as err:
        _raise(err)
    if misfiled:
        client_requests.register_misfiled(db, user, p, e.code)
    db.refresh(e, attribute_names=["document"])
    return _out(e)
