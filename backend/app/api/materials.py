"""六期 A108：⑦ 资料与自评回收——资料清单台账与批量拖入。要求业务角色；只有项目成员能看能写，非成员一律 404。

GET  /api/projects/{code}/materials              资料清单台账：每项五种状态之一、证据编号、说明；
                                                 未挂项的资料编号；refusal 非空时界面灰掉拖入入口（A104 授权未签回、严格档）
POST /api/projects/{code}/materials/intake       拖入多份（multipart：files 多个）→ guard → 按隐藏编号或文件名挂清单项；
                                                 授权未签回、严格档整批 422；逐份结果 stored / blocked / duplicate / rejected
PUT  /api/projects/{code}/materials/{item}       人工改状态：missing / offline / substitute（须写说明）/ stored（须给 D-xx）
"""
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..kb import parse
from ..models import User
from ..project import materials as svc

router = APIRouter(prefix="/api/projects", tags=["materials"], dependencies=[Depends(require_business)])

MAX_FILES = 20


class MarkIn(BaseModel):
    status: str = Field(max_length=16)
    note: str = Field(default="", max_length=200)
    evidence_code: str = Field(default="", max_length=16)


@router.get("/{code}/materials")
def get_ledger(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return svc.ledger(db, project_for_member(db, code, user))


@router.post("/{code}/materials/intake")
def intake(code: str, files: list[UploadFile] | None = File(default=None), db: Session = Depends(get_db),
           user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    if files and len(files) > MAX_FILES:
        raise HTTPException(413, f"一次最多拖入 {MAX_FILES} 份")
    batch: list[tuple[str, bytes, str]] = []
    for f in files or []:
        data = f.file.read(parse.MAX_BYTES + 1)
        if len(data) > parse.MAX_BYTES:
            raise HTTPException(413, f"文件超过 {parse.MAX_BYTES // 1024 // 1024}MB")
        batch.append((f.filename or "", data, f.content_type or ""))
    try:
        return svc.intake_files(db, user, p, batch)
    except svc.MaterialError as e:
        raise HTTPException(e.status, e.detail) from e


@router.put("/{code}/materials/{item}")
def mark(code: str, item: str, body: MarkIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return svc.mark(db, user, p, item, body.status, body.note, body.evidence_code)
    except svc.MaterialError as e:
        raise HTTPException(e.status, e.detail) from e
