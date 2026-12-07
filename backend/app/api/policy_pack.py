"""D6 制度包清单页（六期 A116）。要求业务角色；非项目成员一律 404。规则见 app/project/policy_pack.py。

GET  /api/projects/{code}/policy-pack                                   清单：来源、状态、客户批注数、四件套、制度库、合同份数
POST /api/projects/{code}/policy-pack/add                               从制度库加（file_key）或自定文件名加（项目经理确认后生效）
POST /api/projects/{code}/policy-pack/files/{fid}/remove                删（必须写理由，项目经理确认后生效）
POST /api/projects/{code}/policy-pack/files/{fid}/rename                改名
POST /api/projects/{code}/policy-pack/files/{fid}/mark                  回改已审 / 客户已认可
POST /api/projects/{code}/policy-pack/comments                          导入客户批注 Word（multipart：file），Agent 后台按批注回改
POST /api/projects/{code}/policy-pack/files/{fid}/comments/{cid}/decide 与其他交付件冲突的批注由人定
"""
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import deliverables as dsvc
from ..project import multifile
from ..project import policy_pack as svc
from ..project import word_return

router = APIRouter(prefix="/api/projects", tags=["policy-pack"], dependencies=[Depends(require_business)])


def _call(fn, *args):
    try:
        return fn(*args)
    except svc.PackError as e:
        raise HTTPException(e.status, e.detail) from e
    except (multifile.FilesError, dsvc.DeliverableError) as e:
        raise HTTPException(e.status, e.detail) from e


@router.get("/{code}/policy-pack")
def pack_view(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return _call(svc.view, db, user, project_for_member(db, code, user))


class AddIn(BaseModel):
    file_key: str = Field(default="", max_length=32)
    title: str = Field(default="", max_length=multifile.MAX_TITLE)
    tier: str = Field(default="", max_length=16)
    action: Literal["新建", "修订"] = "新建"


@router.post("/{code}/policy-pack/add", status_code=201)
def pack_add(code: str, body: AddIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _call(svc.add, db, user, p, body.file_key, body.title, body.tier, body.action)


class RemoveIn(BaseModel):
    reason: str = Field(default="", max_length=svc.MAX_REASON)


@router.post("/{code}/policy-pack/files/{fid}/remove", status_code=201)
def pack_remove(code: str, fid: int, body: RemoveIn, db: Session = Depends(get_db),
                user: User = Depends(current_user)) -> dict:
    return _call(svc.remove, db, user, project_for_member(db, code, user), fid, body.reason)


class RenameIn(BaseModel):
    title: str = Field(max_length=multifile.MAX_TITLE)


@router.post("/{code}/policy-pack/files/{fid}/rename")
def pack_rename(code: str, fid: int, body: RenameIn, db: Session = Depends(get_db),
                user: User = Depends(current_user)) -> dict:
    return _call(svc.rename, db, user, project_for_member(db, code, user), fid, body.title)


class MarkIn(BaseModel):
    state: Literal["reviewed", "client_ok"]


@router.post("/{code}/policy-pack/files/{fid}/mark")
def pack_mark(code: str, fid: int, body: MarkIn, db: Session = Depends(get_db),
              user: User = Depends(current_user)) -> dict:
    return _call(svc.mark, db, user, project_for_member(db, code, user), fid, body.state)


@router.post("/{code}/policy-pack/comments", status_code=202)
def pack_comments(code: str, file: UploadFile | None = File(default=None), db: Session = Depends(get_db),
                  user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)               # 先判成员（非成员 404），再看文件
    if file is None:
        raise HTTPException(422, "请选择客户批注后的 Word 文件")
    return _call(svc.import_comments, db, user, p, file.file.read(word_return.MAX_BYTES + 1))


class DecideIn(BaseModel):
    choice: Literal["client", "keep"]


@router.post("/{code}/policy-pack/files/{fid}/comments/{cid}/decide")
def pack_decide(code: str, fid: int, cid: str, body: DecideIn, db: Session = Depends(get_db),
                user: User = Depends(current_user)) -> dict:
    return _call(svc.decide, db, user, project_for_member(db, code, user), fid, cid, body.choice)
