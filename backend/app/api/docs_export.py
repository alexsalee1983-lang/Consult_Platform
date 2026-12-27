"""issue 2048（六期 v10 对齐）：交付件总表与客户会议表导出（规则见 app/project/docs_export.py）。

POST /api/projects/{code}/docs/export               导出交付件总表（xlsx，隐藏编号，自动登记；项目成员）
POST /api/projects/{code}/client-meetings/export    导出客户会议表（xlsx，登记即“已外发”；项目成员）

路由须在 plan_mandays 之前挂（否则 client-meetings/{name} 把 export 当会名）。
文件小、即时生成，与离线确认表等其他对客 Excel 一样同步返回、不保存；登记经 client_files.register（审计 client_file.export）。
"""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import Project, User
from ..project import client_files, docs_export

router = APIRouter(prefix="/api/projects", tags=["docs-export"], dependencies=[Depends(require_business)])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _file(db: Session, user: User, p: Project, kind: str, name: str, data: bytes) -> Response:
    return Response(data, media_type=XLSX,
                    headers={**client_files.register(db, user, p, kind, data),
                             "Content-Disposition": f"attachment; filename=\"{kind}.xlsx\"; filename*=UTF-8''{quote(name)}"})


@router.post("/{code}/docs/export")
def export_docs(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> Response:
    p = project_for_member(db, code, user)
    name, data = docs_export.docs_table(db, user, p)
    return _file(db, user, p, "docs_table", name, data)


@router.post("/{code}/client-meetings/export")
def export_meetings(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> Response:
    p = project_for_member(db, code, user)
    name, data = docs_export.meetings_table(db, p)
    return _file(db, user, p, "client_meetings", name, data)
