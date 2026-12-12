"""#1339（六期，迁移 0096）：收尾 › 复盘三问与团队补充、后续机会、生成归档包。要求业务角色；非成员 404。

GET  /api/projects/{code}/retro/answers                 三问（含预填）、团队补充、谁还没补
PUT  /api/projects/{code}/retro/answers                 项目经理保存三问 {diff, keep, next}（只改传了的问，空串清空）
PUT  /api/projects/{code}/retro/team                    成员补一条 {text}（空串撤回）
GET  /api/projects/{code}/closeout/opportunities        后续机会
POST /api/projects/{code}/closeout/opportunities        项目经理登记 {name, scale}
POST /api/projects/{code}/closeout/opportunities/{id}/handover   项目经理确认转商务
DELETE /api/projects/{code}/closeout/opportunities/{id}           删除（已转商务的不能删）
GET  /api/projects/{code}/closeout/archive              归档包内容说明与最近几次生成记录
POST /api/projects/{code}/closeout/archive              项目经理生成归档包（后台任务，202）
GET  /api/projects/{code}/closeout/archive/{job_id}/download     项目经理下载
规则见 app/project/retro.py。
"""
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core import audit
from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import retro as svc
from ..services import storage

router = APIRouter(prefix="/api/projects", tags=["retro"], dependencies=[Depends(require_business)])


class AnswersIn(BaseModel):
    diff: str | None = Field(default=None, max_length=svc.TEXT_MAX * 2)
    keep: str | None = Field(default=None, max_length=svc.TEXT_MAX * 2)
    next: str | None = Field(default=None, max_length=svc.TEXT_MAX * 2)


class TeamIn(BaseModel):
    text: str = Field(default="", max_length=svc.TEXT_MAX * 2)


class OpportunityIn(BaseModel):
    name: str = Field(max_length=svc.NAME_MAX * 2)
    scale: str = Field(default="", max_length=svc.SCALE_MAX * 2)


def _call(fn, *args):
    try:
        return fn(*args)
    except svc.RetroError as e:
        raise HTTPException(e.status, e.detail) from e


@router.get("/{code}/retro/answers")
def get_answers(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return svc.answers(db, project_for_member(db, code, user), user)


@router.put("/{code}/retro/answers")
def put_answers(code: str, body: AnswersIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _call(svc.save_answers, db, user, p, body.model_dump(exclude_none=True))


@router.put("/{code}/retro/team")
def put_team(code: str, body: TeamIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _call(svc.save_team, db, user, p, body.text)


@router.get("/{code}/closeout/opportunities")
def list_opportunities(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return svc.opportunities(db, project_for_member(db, code, user), user)


@router.post("/{code}/closeout/opportunities", status_code=201)
def add_opportunity(code: str, body: OpportunityIn, db: Session = Depends(get_db),
                    user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _call(svc.add_opportunity, db, user, p, body.name, body.scale)


@router.post("/{code}/closeout/opportunities/{oid}/handover")
def hand_over(code: str, oid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _call(svc.hand_over, db, user, p, oid)


@router.delete("/{code}/closeout/opportunities/{oid}", status_code=204)
def remove_opportunity(code: str, oid: int, db: Session = Depends(get_db),
                       user: User = Depends(current_user)) -> Response:
    p = project_for_member(db, code, user)
    _call(svc.remove_opportunity, db, user, p, oid)
    return Response(status_code=204)


@router.get("/{code}/closeout/archive")
def archive_info(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return svc.archive_jobs(db, project_for_member(db, code, user))


@router.post("/{code}/closeout/archive", status_code=202)
def make_archive(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return {"job_id": _call(svc.request_archive, db, user, p), "status": "queued"}


@router.get("/{code}/closeout/archive/{job_id}/download")
def download_archive(code: str, job_id: int, db: Session = Depends(get_db),
                     user: User = Depends(current_user)) -> Response:
    p = project_for_member(db, code, user)
    _call(svc._manager, db, user, p, "closeout.archive_download")
    j = _call(svc.archive_job, db, p, job_id)
    if j.status != "done":
        raise HTTPException(409, "归档包还没生成好")
    try:
        data = storage.get("project", svc.archive_key(p, j.id))
    except storage.StorageError as e:
        raise HTTPException(404, "归档包文件已不存在") from e
    audit.record(db, actor=user.username, action="closeout.archive_download", result="allowed", project_code=p.code,
                 job_id=j.id, size=len(data))
    db.commit()
    return Response(data, media_type="application/zip", headers={
        "Content-Disposition": f"attachment; filename=\"{p.code}-archive.zip\"; filename*=UTF-8''{quote(p.code + '-交付归档包.zip')}",
        "Cache-Control": "no-store"})
