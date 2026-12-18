"""六期 A168（#985）：公司模板审批（账户区 › 规则与阈值 › 公司模板）与客户模板（交付设置 › 对外格式）。

GET  /api/settings/templates                    版本列表（知识管理员、业务负责人；项目经理只读）
POST /api/settings/templates                    上传新版本（multipart：file、note），仅知识管理员；锁定区缺则拒收
GET  /api/settings/templates/{vid}/trial        试导出样张（虚拟数据）
GET  /api/settings/templates/{vid}/compare      与当前生效版逐部位对比
GET  /api/settings/templates/kinds              模板库五类文本模板（A214）与离线记录表、PPT 母版、Word 样式（A233）：变量表、锁定区、生效版本、内置文本、各版本在用项目数
POST /api/settings/templates/kinds/{kind}       登记某类新版（json：sections、note、clause_change），仅知识管理员；锁定区被改拒收，
                                                授权与告知书、数据处置确认书条款改动须声明，业务负责人批准后才生效
GET  /api/settings/templates/candidates         新版候选（A209：来源、涉及项目数、阶段），涉及项目多的排前
POST /api/settings/templates/candidates         登记候选（multipart：file、note、origin、source_ref、project_count、
                                                layout_change、sign_level），仅知识管理员；依据修订等触发走服务函数
POST /api/settings/templates/{vid}/review       知识管理员审（json：approve、reason；退回须写理由）
POST /api/settings/templates/{vid}/expert-ack   知识专家认可版式变更或签级模板
POST /api/settings/templates/{vid}/approve      批准生效，仅业务负责人，须已审、版式变更须有专家认可，上传人不能自批
POST /api/settings/templates/{vid}/reject       退回（json：reason 必填），仅业务负责人
GET    /api/projects/{code}/client-template     客户模板状态（项目成员；非成员 404）
POST   /api/projects/{code}/client-template     上传客户模板（multipart：file），仅本项目项目经理
DELETE /api/projects/{code}/client-template     删除客户模板，仅本项目项目经理
GET  /api/settings/template-packs                   产品模板包（A218：SOC、IRE v1 已生效、待专家复核；版本记录），业务角色可看
GET  /api/settings/template-packs/{product}         一个模板包（文件清单、版本记录）
GET  /api/settings/template-packs/{product}/files/{key}  预览一个文件（报告框架、问卷、访谈提纲等，md 原文）
PUT    /api/projects/{code}/client-template/format  对外格式字段（交付语言、联合署名、术语映射），仅本项目项目经理（issue 1372）
GET    /api/projects/{code}/templates/updates   A213：各交付件“有新版 vN”与差异（项目成员；已外发 / 已签 locked）
POST   /api/projects/{code}/templates/rebase    A213：按新版重套（json：code，空 = 全部可套的），仅本项目项目经理

规则见 app/project/doc_templates.py。系统管理员只管存储与备份，不进这些接口。
"""
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import (KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT, PROJECT_LEAD, PROJECT_MANAGER, project_for_member,
                                require_business, user_roles)
from ..models import ProjectMember, User
from ..products import packs
from ..project import doc_templates as svc
from ..project import template_kinds
from ..project import client_side, consistency, template_rebase
from ..project.plan_mandays import PlanError
from ..project.export import MIME, level_text

router = APIRouter(tags=["doc-templates"])


def _err(e: svc.TemplateError) -> HTTPException:
    return HTTPException(e.status, e.detail)


def _mode(db: Session, user: User, roles: set[str]) -> str:
    if KNOWLEDGE_ADMIN in roles:
        return "maintain"
    if PROJECT_LEAD in roles:
        return "approve"
    if KNOWLEDGE_EXPERT in roles:
        return "expert"        # A209：看候选与差异、认可版式变更
    is_pm = db.scalar(select(ProjectMember.project_id).where(ProjectMember.user_id == user.id,
                                                     ProjectMember.project_role == PROJECT_MANAGER).limit(1))
    if is_pm is not None:
        return "readonly"
    raise HTTPException(403, "没有权限查看公司模板（需要知识管理员、业务负责人、知识专家或项目经理）")


def _need(roles: set[str], role: str, what: str) -> None:
    if role not in roles:
        raise HTTPException(403, f"只有{what}能执行此操作")


@router.get("/api/settings/templates")
def list_templates(db: Session = Depends(get_db), user: User = Depends(current_user),
                   roles: set[str] = Depends(user_roles)) -> dict:
    mode = _mode(db, user, roles)
    data = svc.list_company()
    used = template_kinds.usage(db)
    for v in data["versions"]:
        v["used_by"] = used.get(v["id"], 0)     # A214：哪些项目在用（只给项目数）
    return {"mode": mode, "locks": list(svc.LOCKS.values()), **data}


@router.get("/api/settings/templates/kinds")
def list_kinds(db: Session = Depends(get_db), user: User = Depends(current_user),
               roles: set[str] = Depends(user_roles)) -> dict:
    return {"mode": _mode(db, user, roles), **template_kinds.catalog(db)}


class KindIn(BaseModel):
    sections: dict[str, str] = Field(default_factory=dict)
    note: str = Field(default="", max_length=svc.MAX_NOTE)
    clause_change: bool = False


@router.post("/api/settings/templates/kinds/{kind}", status_code=201)
def upload_kind(kind: str, body: KindIn, db: Session = Depends(get_db), user: User = Depends(current_user),
                roles: set[str] = Depends(user_roles)) -> dict:
    _need(roles, KNOWLEDGE_ADMIN, "知识管理员")
    try:
        return template_kinds.upload(db, user, kind, body.sections, body.note, body.clause_change)
    except svc.TemplateError as e:
        raise _err(e) from e


@router.post("/api/settings/templates", status_code=201)
def upload_template(file: UploadFile | None = File(default=None), note: str = Form(default=""),
                    db: Session = Depends(get_db), user: User = Depends(current_user),
                    roles: set[str] = Depends(user_roles)) -> dict:
    _need(roles, KNOWLEDGE_ADMIN, "知识管理员")
    data = file.file.read(svc.MAX_BYTES + 1) if file is not None else b""
    try:
        return svc.upload_company(db, user, data, note)
    except svc.TemplateError as e:
        raise _err(e) from e


@router.get("/api/settings/templates/candidates")
def list_candidates(db: Session = Depends(get_db), user: User = Depends(current_user),
                    roles: set[str] = Depends(user_roles)) -> dict:
    mode = _mode(db, user, roles)
    return {"mode": mode, "origins": svc.ORIGINS, "candidates": svc.list_candidates()}


@router.post("/api/settings/templates/candidates", status_code=201)
def register_candidate(file: UploadFile | None = File(default=None), note: str = Form(default=""),
                       origin: str = Form(default="upload"), source_ref: str = Form(default=""),
                       project_count: int = Form(default=0), layout_change: bool = Form(default=False),
                       sign_level: bool = Form(default=False), db: Session = Depends(get_db),
                       user: User = Depends(current_user), roles: set[str] = Depends(user_roles)) -> dict:
    _need(roles, KNOWLEDGE_ADMIN, "知识管理员")
    data = file.file.read(svc.MAX_BYTES + 1) if file is not None else b""
    try:
        return svc.register_candidate(db, user.username, data, note, origin, source_ref, project_count,
                                      layout_change, sign_level)
    except svc.TemplateError as e:
        raise _err(e) from e


class ReviewIn(BaseModel):
    approve: bool = True
    reason: str = Field(default="", max_length=svc.MAX_NOTE)


@router.post("/api/settings/templates/{vid}/review")
def review_template(vid: int, body: ReviewIn, db: Session = Depends(get_db), user: User = Depends(current_user),
                    roles: set[str] = Depends(user_roles)) -> dict:
    _need(roles, KNOWLEDGE_ADMIN, "知识管理员")
    try:
        return svc.review(db, user, vid, body.approve, body.reason)
    except svc.TemplateError as e:
        raise _err(e) from e


@router.post("/api/settings/templates/{vid}/expert-ack")
def expert_ack_template(vid: int, db: Session = Depends(get_db), user: User = Depends(current_user),
                        roles: set[str] = Depends(user_roles)) -> dict:
    _need(roles, KNOWLEDGE_EXPERT, "知识专家")
    try:
        return svc.expert_ack(db, user, vid)
    except svc.TemplateError as e:
        raise _err(e) from e


def _docx(data: bytes, name: str) -> Response:
    return Response(data, media_type=MIME,
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


@router.get("/api/settings/templates/{vid}/trial")
def trial_template(vid: int, db: Session = Depends(get_db), user: User = Depends(current_user),
                   roles: set[str] = Depends(user_roles)) -> Response:
    if _mode(db, user, roles) == "readonly":
        raise HTTPException(403, "只有知识管理员或业务负责人能试导出")
    try:
        return _docx(svc.trial_export(db, user, vid), f"公司模板试导出样张-{vid}.docx")
    except svc.TemplateError as e:
        raise _err(e) from e


@router.get("/api/settings/templates/{vid}/compare")
def compare_template(vid: int, db: Session = Depends(get_db), user: User = Depends(current_user),
                     roles: set[str] = Depends(user_roles)) -> dict:
    _mode(db, user, roles)
    try:
        return svc.compare(vid)
    except svc.TemplateError as e:
        raise _err(e) from e


@router.post("/api/settings/templates/{vid}/approve")
def approve_template(vid: int, db: Session = Depends(get_db), user: User = Depends(current_user),
                     roles: set[str] = Depends(user_roles)) -> dict:
    _need(roles, PROJECT_LEAD, "业务负责人")
    try:
        return svc.decide(db, user, vid, True)
    except svc.TemplateError as e:
        raise _err(e) from e


@router.post("/api/settings/templates/{vid}/reject")
def reject_template(vid: int, reason: str = Body(default="", embed=True), db: Session = Depends(get_db),
                    user: User = Depends(current_user), roles: set[str] = Depends(user_roles)) -> dict:
    _need(roles, PROJECT_LEAD, "业务负责人")
    try:
        return svc.decide(db, user, vid, False, reason)
    except svc.TemplateError as e:
        raise _err(e) from e


# ---- 客户模板 ----

@router.get("/api/projects/{code}/client-template", dependencies=[Depends(require_business)])
def client_template(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    # 六期 #1149 D17：对外格式并入密级标注（程序锁定区）与术语口径（D1/D3 自动建，只给条数和前几个名称）
    rows = consistency.table(db, p)
    terms = [r.name for r in rows if r.kind == "term"]
    fmt = client_side.format_out(db, p)    # issue 1372：交付语言、联合署名、术语映射与封面预览
    return {**svc.client_state(p), "level": level_text(p),
            "terms": {"term": len(terms), "number": len(rows) - len(terms), "sample": terms[:5]},
            "format": fmt, "cover": client_side.cover(p, fmt, level_text(p))}


class TermIn(BaseModel):
    ours: str = Field(default="", max_length=32)
    theirs: str = Field(default="", max_length=32)


class FormatIn(BaseModel):
    language: str = Field(default="中文", max_length=16)
    co_sign: str = Field(default="", max_length=64)
    term_map: list[TermIn] = Field(default_factory=list)


@router.put("/api/projects/{code}/client-template/format", dependencies=[Depends(require_business)])
def put_client_format(code: str, body: FormatIn, db: Session = Depends(get_db),
                      user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        client_side.set_format(db, user, p, body.language, body.co_sign, [t.model_dump() for t in body.term_map])
    except PlanError as e:
        raise HTTPException(e.status, e.detail) from e
    return client_template(code, db, user)


@router.post("/api/projects/{code}/client-template", status_code=201, dependencies=[Depends(require_business)])
def upload_client_template(code: str, file: UploadFile | None = File(default=None), db: Session = Depends(get_db),
                           user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    data = file.file.read(svc.MAX_BYTES + 1) if file is not None else b""
    try:
        return svc.upload_client(db, user, p, data)
    except svc.TemplateError as e:
        raise _err(e) from e


@router.delete("/api/projects/{code}/client-template", status_code=204, dependencies=[Depends(require_business)])
def delete_client_template(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> None:
    p = project_for_member(db, code, user)
    try:
        svc.delete_client(db, user, p)
    except svc.TemplateError as e:
        raise _err(e) from e


# ---- 六期 A218（#1511）：产品模板包，只读预览；改动走上面的新版候选 ----

@router.get("/api/settings/template-packs", dependencies=[Depends(require_business)])
def list_template_packs() -> dict:
    return {"packs": packs.list_packs()}


@router.get("/api/settings/template-packs/{product}", dependencies=[Depends(require_business)])
def get_template_pack(product: str) -> dict:
    try:
        return packs.get(product)
    except packs.PackError as e:
        raise HTTPException(e.status, e.detail) from None


@router.get("/api/settings/template-packs/{product}/files/{key}", dependencies=[Depends(require_business)])
def template_pack_file(product: str, key: str) -> dict:
    try:
        return packs.file_text(product, key)
    except packs.PackError as e:
        raise HTTPException(e.status, e.detail) from None


# ---- A213：项目侧“有新版 vN”与按新版重套（规则见 app/project/template_rebase.py） ----

class RebaseIn(BaseModel):
    code: str = Field(default="", max_length=8)


@router.get("/api/projects/{code}/templates/updates", dependencies=[Depends(require_business)])
def template_updates(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return template_rebase.updates(db, user, p)


@router.post("/api/projects/{code}/templates/rebase", dependencies=[Depends(require_business)])
def template_rebase_apply(code: str, body: RebaseIn, db: Session = Depends(get_db),
                          user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return template_rebase.rebase(db, user, p, body.code)
    except template_rebase.RebaseError as e:
        raise HTTPException(e.status, e.detail) from e
