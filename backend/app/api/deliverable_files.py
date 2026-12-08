"""多文件交付件的本次文件清单与导出全部（五期 A61）。要求业务角色；非项目成员一律 404。

GET  /api/projects/{code}/deliverables/{dcode}/files                          本次文件清单（未建时为按当前条件的预览）
POST /api/projects/{code}/deliverables/{dcode}/files/change                   增减文件（记定制项，项目经理确认后生效）
POST /api/projects/{code}/deliverables/{dcode}/files/export                   导出全部（后台打 zip，202）
GET  /api/projects/{code}/deliverables/{dcode}/files/export/{job_id}          导出状态
GET  /api/projects/{code}/deliverables/{dcode}/files/export/{job_id}/download 下载 zip
起草由交付链触发（runs 交给 multifile），缺母版、跨文件冲突卡经 /api/confirmations/{id}/resolve 处理。规则见 app/project/multifile.py。
"""
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import deliverables as dsvc
from ..project import multifile as svc
from ..project.node_names import file_label
from ..services import storage

router = APIRouter(prefix="/api/projects", tags=["deliverable-files"], dependencies=[Depends(require_business)])


class AddIn(BaseModel):
    title: str = Field(min_length=1, max_length=svc.MAX_TITLE)
    tier: str = Field(default="", max_length=16)
    action: Literal["新建", "修订"] = "新建"


class ChangeIn(BaseModel):
    add: list[AddIn] = Field(default_factory=list, max_length=10)
    remove: list[int] = Field(default_factory=list, max_length=30)


def _load(db: Session, code: str, dcode: str, user: User):
    p = project_for_member(db, code, user)
    d = dsvc.get_deliverable(db, p, dcode.strip().upper())
    if d is None:
        raise HTTPException(404, "交付件不存在")
    return p, d


def _call(fn, *args):
    try:
        return fn(*args)
    except svc.FilesError as e:
        raise HTTPException(e.status, e.detail) from e
    except dsvc.DeliverableError as e:
        raise HTTPException(e.status, e.detail) from e


@router.get("/{code}/deliverables/{dcode}/files")
def list_files(code: str, dcode: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p, d = _load(db, code, dcode, user)
    return _call(svc.view, db, p, d.code)


@router.post("/{code}/deliverables/{dcode}/files/change", status_code=201)
def change_files(code: str, dcode: str, body: ChangeIn, db: Session = Depends(get_db),
                 user: User = Depends(current_user)) -> dict:
    p, d = _load(db, code, dcode, user)
    items = _call(svc.change, db, user, p, d.code, [a.model_dump() for a in body.add], body.remove)
    return {"items": [{"id": i.id, "action": i.action, "title": i.section_title, "status": i.status} for i in items],
            **svc.view(db, p, d.code)}


@router.post("/{code}/deliverables/{dcode}/files/export", status_code=202)
def export_files(code: str, dcode: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p, d = _load(db, code, dcode, user)
    return {"job_id": _call(svc.request_export, db, user, p, d.code), "status": "queued"}


@router.get("/{code}/deliverables/{dcode}/files/export/{job_id}")
def export_status(code: str, dcode: str, job_id: int, db: Session = Depends(get_db),
                  user: User = Depends(current_user)) -> dict:
    p, d = _load(db, code, dcode, user)
    j = _call(svc.export_job, db, p, d.code, job_id)
    return {"job_id": j.id, "status": j.status, "error": j.last_error if j.status == "failed" else ""}


@router.get("/{code}/deliverables/{dcode}/files/export/{job_id}/download")
def export_download(code: str, dcode: str, job_id: int, db: Session = Depends(get_db),
                    user: User = Depends(current_user)):
    p, d = _load(db, code, dcode, user)
    j = _call(svc.export_job, db, p, d.code, job_id)
    if j.status != "done":
        raise HTTPException(409, "导出还没完成")
    try:
        data = storage.get("project", svc.export_key(p, d.code, j.id))
    except storage.StorageError as e:
        raise HTTPException(404, "导出文件已不存在") from e
    name = f"{p.code}-{file_label(d.code, d.title)}-全部文件.zip"
    return Response(data, media_type="application/zip", headers={
        "Content-Disposition": f"attachment; filename=\"{p.code}-files.zip\"; filename*=UTF-8''{quote(name)}",
        "Cache-Control": "no-store"})
