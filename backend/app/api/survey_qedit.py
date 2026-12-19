"""六期 A241：调研准备 › 问卷页签（页内增删改与增量补发；总成 v3.5 5.13.2）。

GET   /api/projects/{code}/survey/q                          按部门的题、版本、改动数
PATCH /api/projects/{code}/survey/q/items/{id}               行内改：题干、闭合选项、建议填写角色、跳题条件、部门
POST  /api/projects/{code}/survey/q/order                    拖动排序（本部门题的新顺序）
GET   /api/projects/{code}/survey/q/bank?dept=               从题库挑（按本部门检查点过滤）
POST  /api/projects/{code}/survey/q/items                    加题：source=bank（qid）/ manual（必须挂检查点）/ agent（后台起草）
POST  /api/projects/{code}/survey/q/items/{id}/confirm       确认或放弃 Agent 草稿
GET   /api/projects/{code}/survey/q/items/{id}/impact        删题影响（是否只靠问卷取证）
POST  /api/projects/{code}/survey/q/items/{id}/remove        删题：改成访谈 / 仍删除（写理由）
GET   /api/projects/{code}/survey/q/issue.xlsx?dept=&kind=   发放（full，v1）/ 生成增量补发件（delta，只含改动的题）
规则见 app/project/survey_qedit.py。
"""
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import survey_prep
from ..project import survey_qedit as svc

router = APIRouter(prefix="/api/projects", tags=["survey-q"], dependencies=[Depends(require_business)])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class EditIn(BaseModel):
    text: str | None = Field(None, max_length=1000)
    options: list[str] | None = Field(None, max_length=20)
    role: str | None = Field(None, max_length=200)
    skip_if: str | None = Field(None, max_length=1000)
    dept: str | None = Field(None, max_length=200)


class OrderIn(BaseModel):
    dept: str = Field("", max_length=200)
    ids: list[int] = Field(..., max_length=2000)


class AddIn(BaseModel):
    source: str = Field(..., max_length=16)
    dept: str = Field("", max_length=200)
    qid: str = Field("", max_length=32)
    text: str = Field("", max_length=1000)
    control: str = Field("", max_length=200)
    options: list[str] | None = Field(None, max_length=20)
    role: str = Field("", max_length=200)
    skip_if: str = Field("", max_length=1000)


class ConfirmIn(BaseModel):
    accept: bool = True


class RemoveIn(BaseModel):
    choice: str = Field(..., max_length=16)
    reason: str = Field("", max_length=1000)


def _call(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except (svc.QEditError, survey_prep.PrepError) as e:
        raise HTTPException(e.status, e.detail) from e


@router.get("/{code}/survey/q")
def view(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return svc.view(db, p)


@router.patch("/{code}/survey/q/items/{item_id}")
def edit(code: str, item_id: int, body: EditIn, db: Session = Depends(get_db),
         user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    it = _call(svc.edit, db, user, p, item_id, body.model_dump(exclude_none=True))
    return svc.view(db, p) | {"item_id": it.id}


@router.post("/{code}/survey/q/order")
def order(code: str, body: OrderIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _call(svc.reorder, db, user, p, body.dept, body.ids)


@router.get("/{code}/survey/q/bank")
def bank(code: str, dept: str = "", q: str = "", db: Session = Depends(get_db),
         user: User = Depends(current_user)) -> list[dict]:
    p = project_for_member(db, code, user)
    return svc.bank_for(db, p, dept, q)


@router.post("/{code}/survey/q/items", status_code=201)
def add(code: str, body: AddIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    if body.source == "bank":
        it = _call(svc.add_bank, db, user, p, body.dept, body.qid)
    elif body.source == "manual":
        it = _call(svc.add_manual, db, user, p, body.dept, body.text, body.control, body.options, body.role,
                   body.skip_if)
    elif body.source == "agent":
        it = _call(svc.draft_agent, db, user, p, body.dept, body.control)
    else:
        raise HTTPException(422, "source 只能是 bank（题库）/ manual（手写）/ agent（Agent 出题）")
    return svc.view(db, p) | {"item_id": it.id}


@router.post("/{code}/survey/q/items/{item_id}/confirm")
def confirm(code: str, item_id: int, body: ConfirmIn, db: Session = Depends(get_db),
            user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    _call(svc.confirm_draft, db, user, p, item_id, body.accept)
    return svc.view(db, p)


@router.get("/{code}/survey/q/items/{item_id}/impact")
def impact(code: str, item_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _call(svc.impact, db, p, item_id)


@router.post("/{code}/survey/q/items/{item_id}/remove")
def remove(code: str, item_id: int, body: RemoveIn, db: Session = Depends(get_db),
           user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    _call(svc.remove, db, user, p, item_id, body.choice, body.reason)
    return svc.view(db, p)


@router.get("/{code}/survey/q/issue.xlsx")
def issue(code: str, dept: str = "", kind: str = "delta", db: Session = Depends(get_db),
          user: User = Depends(current_user)) -> Response:
    p = project_for_member(db, code, user)
    name, data = _call(svc.issue, db, user, p, dept, kind)
    return Response(data, media_type=XLSX,
                    headers={"Content-Disposition": f"attachment; filename=\"questionnaire.xlsx\"; "
                                                    f"filename*=UTF-8''{quote(name)}"})
