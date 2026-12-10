"""六期 A168（#985）：公司模板审批（账户区 › 规则与阈值 › 公司模板）与客户模板（交付设置 › 对外格式）。

GET  /api/settings/templates                    版本列表（知识管理员、咨询业务负责人；项目经理只读）
POST /api/settings/templates                    上传新版本（multipart：file、note），仅知识管理员；锁定区缺则拒收
GET  /api/settings/templates/{vid}/trial        试导出样张（虚拟数据）
GET  /api/settings/templates/{vid}/compare      与当前生效版逐部位对比
POST /api/settings/templates/{vid}/approve      批准生效，仅咨询业务负责人，上传人不能自批
POST /api/settings/templates/{vid}/reject       退回（json：reason 必填），仅咨询业务负责人
GET    /api/projects/{code}/client-template     客户模板状态（项目成员；非成员 404）
POST   /api/projects/{code}/client-template     上传客户模板（multipart：file），仅本项目项目经理
DELETE /api/projects/{code}/client-template     删除客户模板，仅本项目项目经理

规则见 app/project/doc_templates.py。系统管理员只管存储与备份，不进这些接口。
"""
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import (KNOWLEDGE_ADMIN, PROJECT_LEAD, PROJECT_MANAGER, project_for_member,
                                require_business, user_roles)
from ..models import Project, ProjectMember, ProjectTerm, User
from ..project import doc_templates as svc
from ..project.export import MIME, level_text

router = APIRouter(tags=["doc-templates"])


def _err(e: svc.TemplateError) -> HTTPException:
    return HTTPException(e.status, e.detail)


def _mode(db: Session, user: User, roles: set[str]) -> str:
    if KNOWLEDGE_ADMIN in roles:
        return "maintain"
    if PROJECT_LEAD in roles:
        return "approve"
    is_pm = db.scalar(select(ProjectMember.project_id).where(ProjectMember.user_id == user.id,
                                                     ProjectMember.project_role == PROJECT_MANAGER).limit(1))
    if is_pm is not None:
        return "readonly"
    raise HTTPException(403, "没有权限查看公司模板（需要知识管理员、咨询业务负责人或项目经理）")


def _need(roles: set[str], role: str, what: str) -> None:
    if role not in roles:
        raise HTTPException(403, f"只有{what}能执行此操作")


@router.get("/api/settings/templates")
def list_templates(db: Session = Depends(get_db), user: User = Depends(current_user),
                   roles: set[str] = Depends(user_roles)) -> dict:
    mode = _mode(db, user, roles)
    return {"mode": mode, "locks": list(svc.LOCKS.values()), **svc.list_company()}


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


def _docx(data: bytes, name: str) -> Response:
    return Response(data, media_type=MIME,
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


@router.get("/api/settings/templates/{vid}/trial")
def trial_template(vid: int, db: Session = Depends(get_db), user: User = Depends(current_user),
                   roles: set[str] = Depends(user_roles)) -> Response:
    if _mode(db, user, roles) == "readonly":
        raise HTTPException(403, "只有知识管理员或咨询业务负责人能试导出")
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
    _need(roles, PROJECT_LEAD, "咨询业务负责人")
    try:
        return svc.decide(db, user, vid, True)
    except svc.TemplateError as e:
        raise _err(e) from e


@router.post("/api/settings/templates/{vid}/reject")
def reject_template(vid: int, reason: str = Body(default="", embed=True), db: Session = Depends(get_db),
                    user: User = Depends(current_user), roles: set[str] = Depends(user_roles)) -> dict:
    _need(roles, PROJECT_LEAD, "咨询业务负责人")
    try:
        return svc.decide(db, user, vid, False, reason)
    except svc.TemplateError as e:
        raise _err(e) from e


# ---- 客户模板 ----

@router.get("/api/projects/{code}/client-template", dependencies=[Depends(require_business)])
def client_template(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return {**svc.client_state(p), "format": _format_rules(db, p)}


def _format_rules(db: Session, p: Project) -> dict:
    """六期 #1149 D17：对外格式并入密级、术语（54-v4 FMT12）。密级标识与资质边界用语由程序锁定区统一填写，
    术语表从 D1、D3 正文自动建（五期 A62），这里只读汇总。"""
    rows = db.execute(select(ProjectTerm.kind, func.count()).where(ProjectTerm.project_id == p.id)
                      .group_by(ProjectTerm.kind)).all()
    n = {k: c for k, c in rows}
    return {"level": level_text(p), "internal_level": "公司内部",
            "terms": {"term": n.get("term", 0), "number": n.get("number", 0)},
            "wording": "结论用语统一为差距分析、符合性初判、整改建议（不出具测评、认证结论）",
            "revision": "每次导出相对客户上次收到的版本自动生成修订说明", "language": "中文"}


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
