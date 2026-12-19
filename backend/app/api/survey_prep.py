"""六期 A105：⑥ 调研准备 · 问卷与资料清单接口。要求业务角色；只有项目成员能看能写，非成员一律 404。

POST /api/projects/{code}/survey/prep                       按范围选题与资料清单并预填（只补缺的标准项）；有新题排 Agent 改写
GET  /api/projects/{code}/survey/prep?view=changed|all&kind= 工作清单，默认只看改动；带条数与质量门
GET  /api/projects/{code}/survey/prep/bank?q=               “从题库加”的候选（本产品、不在清单中）
POST /api/projects/{code}/survey/prep/items                 加：从题库加（qid）或自建（text，问卷题须带评估项）
GET  /api/projects/{code}/survey/prep/items/{id}            选中题详情：关联评估项、依据、答案去向
PATCH /api/projects/{code}/survey/prep/items/{id}           行内改：题面、评估项；checked 核对 Agent 改写
POST /api/projects/{code}/survey/prep/items/{id}/delete     删除（必须写一句理由）
POST /api/projects/{code}/survey/prep/items/{id}/restore    恢复标准版
GET  /api/projects/{code}/survey/prep/map                   信息源地图：控制项 × 部门、五态、实时检查（E5，issue 1514）
POST /api/projects/{code}/survey/prep/map/na                某行标“不适用”（必须写理由，留痕）
POST /api/projects/{code}/survey/prep/map/na/restore        恢复适用
规则见 app/project/survey_prep.py、app/project/evidence_map.py。
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import evidence_map
from ..project import survey_prep as svc

router = APIRouter(prefix="/api/projects", tags=["survey-prep"], dependencies=[Depends(require_business)])


class AddIn(BaseModel):
    kind: str = Field("question", max_length=16)
    qid: str = Field("", max_length=32)
    text: str = Field("", max_length=1000)
    control: str = Field("", max_length=200)
    domain: str = Field("", max_length=200)


class EditIn(BaseModel):
    text: str | None = Field(None, max_length=1000)
    control: str | None = Field(None, max_length=200)
    checked: bool = False


class DeleteIn(BaseModel):
    reason: str = Field("", max_length=1000)


class NaIn(BaseModel):
    control: str = Field(..., min_length=1, max_length=64)
    reason: str = Field("", max_length=1000)


class CellIn(BaseModel):
    control: str = Field(..., min_length=1, max_length=64)
    dept: str = Field(..., min_length=1, max_length=64)
    role: str = Field("", max_length=12)


class CellKeyIn(BaseModel):
    control: str = Field(..., min_length=1, max_length=64)
    dept: str = Field(..., min_length=1, max_length=64)


def _call(fn, *args):
    try:
        return fn(*args)
    except svc.PrepError as e:
        raise HTTPException(e.status, e.detail) from e


@router.post("/{code}/survey/prep", status_code=201)
def prepare(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _call(svc.prepare, db, user, p)


@router.get("/{code}/survey/prep")
def listing(code: str, view: str = "changed", kind: str = "", db: Session = Depends(get_db),
            user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _call(svc.listing, db, p, view, kind)


@router.get("/{code}/survey/prep/bank")
def bank(code: str, q: str = "", db: Session = Depends(get_db), user: User = Depends(current_user)) -> list[dict]:
    p = project_for_member(db, code, user)
    return svc.bank_candidates(db, p, q[:50])


@router.post("/{code}/survey/prep/items", status_code=201)
def add(code: str, body: AddIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return svc.item_json(_call(svc.add, db, user, p, body.kind, body.qid, body.text, body.control, body.domain))


@router.get("/{code}/survey/prep/items/{item_id}")
def detail(code: str, item_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _call(svc.detail, db, p, item_id)


@router.patch("/{code}/survey/prep/items/{item_id}")
def edit(code: str, item_id: int, body: EditIn, db: Session = Depends(get_db),
         user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return svc.item_json(_call(svc.edit, db, user, p, item_id, body.text, body.control, body.checked))


@router.post("/{code}/survey/prep/items/{item_id}/delete")
def delete(code: str, item_id: int, body: DeleteIn, db: Session = Depends(get_db),
           user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return svc.item_json(_call(svc.remove, db, user, p, item_id, body.reason))


@router.post("/{code}/survey/prep/items/{item_id}/restore")
def restore(code: str, item_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return svc.item_json(_call(svc.restore, db, user, p, item_id))


@router.get("/{code}/survey/prep/map")
def source_map(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return evidence_map.view(db, p)


@router.post("/{code}/survey/prep/map/na")
def mark_na(code: str, body: NaIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _call(evidence_map.mark_na, db, user, p, body.control, body.reason)


@router.post("/{code}/survey/prep/map/na/restore")
def undo_na(code: str, body: NaIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _call(evidence_map.undo_na, db, user, p, body.control)


@router.post("/{code}/survey/prep/map/cell")
def set_cell(code: str, body: CellIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """issue 1687：人改主责 / 印证格（role 空 = 无）。"""
    p = project_for_member(db, code, user)
    return _call(evidence_map.set_cell, db, user, p, body.control, body.dept, body.role)


@router.post("/{code}/survey/prep/map/cell/restore")
def restore_cell(code: str, body: CellKeyIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _call(evidence_map.restore_cell, db, user, p, body.control, body.dept)


@router.post("/{code}/survey/prep/map/reset")
def reset_cells(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """一键恢复 Agent 版本：整表丢弃人改格。"""
    p = project_for_member(db, code, user)
    return _call(evidence_map.reset_cells, db, user, p)
