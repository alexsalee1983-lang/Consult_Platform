"""issue 1229 ③④：计划与人日、关口拒签 / 迟签（规则见 app/project/plan_mandays.py）。

GET  /api/projects/{code}/mandays                         人日：合同 / 已用 / 预计完工、累积线、本周每人估算与确认
POST /api/projects/{code}/mandays                         本人确认一周人日 {week（周一）, days}
GET  /api/projects/{code}/plan/versions                   计划版本与调整记录
POST /api/projects/{code}/plan/versions                   调整计划 / 日程（项目经理）：版本 +1，超合同工期自动登记变更
GET  /api/projects/{code}/client-schedule                 客户侧安排：访谈日程按角色 × 周
POST /api/projects/{code}/gate-signoffs/{dcode}           D4、D5 约定签回日期或拒签（项目经理）
GET  /api/projects/{code}/gate-signoffs/{dcode}/reminder  迟签提醒文本（平台只出文本，由人发出）

只给项目成员（非成员 404）。
"""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import plan_mandays as svc

router = APIRouter(prefix="/api/projects", tags=["plan_mandays"], dependencies=[Depends(require_business)])


class MandayIn(BaseModel):
    week: date
    days: float


class AdjustIn(BaseModel):
    summary: str = Field(max_length=svc.MAX_SUMMARY)
    shift_days: int = 0
    end_shift_days: int = 0
    client_meeting: bool = False


class SignoffIn(BaseModel):
    due: date | None = None
    refused: bool = False
    route: str = Field(default="", max_length=16)
    reason: str = Field(default="", max_length=svc.MAX_REASON)


def _run(fn, *a):  # noqa: ANN001, ANN202
    try:
        return fn(*a)
    except svc.PlanError as e:
        raise HTTPException(e.status, e.detail) from e


@router.get("/{code}/mandays")
def get_mandays(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return svc.mandays(db, project_for_member(db, code, user))


@router.post("/{code}/mandays")
def post_manday(code: str, body: MandayIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    r = _run(svc.confirm_manday, db, user, p, body.week, body.days)
    return {"week": r.week.isoformat(), "confirmed": r.confirmed}


@router.get("/{code}/plan/versions")
def get_versions(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return svc.versions(db, project_for_member(db, code, user))


@router.post("/{code}/plan/versions")
def post_version(code: str, body: AdjustIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    v = _run(svc.adjust, db, user, p, body.summary, body.shift_days, body.end_shift_days, body.client_meeting)
    return svc.version_out(v)


@router.get("/{code}/client-schedule")
def get_client_schedule(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return svc.client_schedule(db, project_for_member(db, code, user))


@router.post("/{code}/gate-signoffs/{dcode}")
def post_signoff(code: str, dcode: str, body: SignoffIn, db: Session = Depends(get_db),
                 user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _run(svc.set_signoff, db, user, p, dcode, body.due, body.refused, body.route, body.reason)


@router.get("/{code}/gate-signoffs/{dcode}/reminder")
def get_reminder(code: str, dcode: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return _run(svc.reminder, db, user, project_for_member(db, code, user), dcode)
