"""六期 A122：项目管理横线（规则见 app/project/pm_line.py）。

GET  /api/projects/{code}/pm                         主计划与关口预测、问题与风险、变更单候选、催收（页头面板与 A99 首页）
GET  /api/projects/{code}/health                     六期 #1149 D13：我的项目卡五灯与主要问题（客户 / 我方 / 知识）
GET  /api/projects/{code}/pm/weekly-report           周报草稿（按节点状态现生成）
POST /api/projects/{code}/pm/weekly-report/export    人审后导出 Word（正文可改，先过机密级检测）；发送只出导出件

只给项目成员（非成员 404）。
"""
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import health5
from ..project import pm_line as svc
from ..project import client_files

router = APIRouter(prefix="/api/projects", tags=["pm_line"], dependencies=[Depends(require_business)])


class WeeklyExport(BaseModel):
    text: str | None = Field(default=None, max_length=svc.MAX_TEXT)


@router.get("/{code}/pm")
def pm_overview(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return svc.overview(db, project_for_member(db, code, user))


@router.get("/{code}/health")
def project_health(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return health5.card(db, project_for_member(db, code, user))


@router.get("/{code}/pm/weekly-report")
def weekly_report(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return svc.weekly_report(db, project_for_member(db, code, user))


@router.post("/{code}/pm/weekly-report/export")
def weekly_export(code: str, body: WeeklyExport, db: Session = Depends(get_db),
                  user: User = Depends(current_user)) -> Response:
    p = project_for_member(db, code, user)
    try:
        data, name = svc.export_weekly(db, user, p, body.text)
    except svc.PmError as e:
        raise HTTPException(e.status, e.detail) from e
    return Response(data, media_type=svc.DOCX_MIME, headers={
        **client_files.register(db, user, p, "weekly", data),
        "Content-Disposition": f"attachment; filename=\"{p.code}-weekly.docx\"; filename*=UTF-8''{quote(name)}",
        "Cache-Control": "no-store"})
