"""六期 A210（#1497）：统一导入。要求业务角色；只有项目成员能用，非成员一律 404。

POST /api/projects/{code}/import                  导入一份文件（multipart：file）→ 机密级检测 → 隐藏编号对位 → 变更集
POST /api/projects/{code}/import/{batch}/apply    逐处接受后写回（multipart：file 同一份文件、accept / reject 为 JSON 数组；
                                                  签回件另带 signed_on、pages，未对位手选签回件带 kind，#1846）

规则见 app/project/unified_import.py。
"""
import json

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import unified_import as svc

router = APIRouter(prefix="/api/projects", tags=["unified-import"], dependencies=[Depends(require_business)])


def _ids(raw: str) -> list[str]:
    try:
        v = json.loads(raw or "[]")
    except ValueError as e:
        raise HTTPException(422, "接受 / 拒绝清单格式不对") from e
    if not isinstance(v, list):
        raise HTTPException(422, "接受 / 拒绝清单格式不对")
    return [str(x)[:64] for x in v[:2000]]


@router.post("/{code}/import")
def import_file(code: str, file: UploadFile | None = File(default=None), db: Session = Depends(get_db),
                user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)          # 先判成员（非成员 404），再看文件
    if file is None:
        raise HTTPException(422, "请选择要导入的文件")
    data = file.file.read(svc.MAX_BYTES + 1)
    try:
        return svc.identify(db, user, p, file.filename or "", data)
    except svc.UnifiedImportError as e:
        raise HTTPException(e.status, e.detail) from e


@router.post("/{code}/import/{batch}/apply")
def apply_import(code: str, batch: str, file: UploadFile | None = File(default=None),
                 accept: str = Form(default="[]", max_length=40000), reject: str = Form(default="[]", max_length=40000),
                 kind: str = Form(default="", max_length=16), signed_on: str = Form(default="", max_length=10),
                 pages: int = Form(default=0, ge=0, le=1000), db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    if file is None:
        raise HTTPException(422, "请带上导入时的同一份文件")
    data = file.file.read(svc.MAX_BYTES + 1)
    try:
        return svc.apply(db, user, p, batch, data, _ids(accept), _ids(reject), filename=file.filename or "",
                         kind=kind, signed_on=signed_on, pages=pages)
    except svc.UnifiedImportError as e:
        raise HTTPException(e.status, e.detail) from e
