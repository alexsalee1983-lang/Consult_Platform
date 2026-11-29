"""四期 A43：下载改完传回。要求业务角色；只有项目成员能用，非成员一律 404。

POST /api/projects/{code}/deliverables/{dcode}/component-return   传回改好的 PPT（multipart：file、decisions JSON）
     逐页比对、改动分类；有口径 / 事实 / 结构改动没选处理方式时只返回清单（needs_decision），一处不写。

规则见 app/project/component_return.py。
"""
import json

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import component_return
from ..project import deliverables as dsvc

router = APIRouter(prefix="/api/projects", tags=["component-return"], dependencies=[Depends(require_business)])


@router.post("/{code}/deliverables/{dcode}/component-return")
def component_return_upload(code: str, dcode: str, file: UploadFile | None = File(default=None),
                            decisions: str = Form(default="{}", max_length=20000),
                            db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)                # 先判成员（非成员 404），再看文件
    try:
        d = dsvc.require_deliverable(db, p, dcode)
    except dsvc.DeliverableError as e:
        raise HTTPException(e.status, e.detail) from e
    if file is None:
        raise HTTPException(422, "请选择改好的 PPT 文件")
    try:
        chosen = json.loads(decisions or "{}")
    except ValueError as e:
        raise HTTPException(422, "处理方式格式不对") from e
    if not isinstance(chosen, dict):
        raise HTTPException(422, "处理方式格式不对")
    data = file.file.read(component_return.MAX_BYTES + 1)
    try:
        return component_return.apply(db, user, p, d, data, {str(k): str(v) for k, v in chosen.items()})
    except component_return.ReturnError as e:
        raise HTTPException(e.status, e.detail) from e
