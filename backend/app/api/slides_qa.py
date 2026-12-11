"""六期 #1231：启动会、中期汇报、方案评审材料页的预判问答草稿。要求业务角色；只有项目成员能用，非成员 404。

POST /api/projects/{code}/slides-qa/draft   {"stage": "kickoff" | "midterm" | "review"} → Agent 起草预判问答（不落库）
规则见 app/project/slides_qa.py。
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import slides_qa as svc

router = APIRouter(prefix="/api/projects", tags=["slides-qa"], dependencies=[Depends(require_business)])


class DraftIn(BaseModel):
    stage: str = Field(max_length=20)


@router.post("/{code}/slides-qa/draft")
def slides_qa_draft(code: str, body: DraftIn, db: Session = Depends(get_db),
                    user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return svc.draft(db, user, p, body.stage)
    except svc.SlidesQaError as e:
        raise HTTPException(e.status, e.detail) from e
