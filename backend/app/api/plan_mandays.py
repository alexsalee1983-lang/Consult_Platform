"""issue 1229 ③④：计划与人日、关口拒签 / 迟签（规则见 app/project/plan_mandays.py）。

GET  /api/projects/{code}/mandays                         人日：合同 / 已用 / 预计完工、累积线、本周每人估算与确认
POST /api/projects/{code}/mandays                         本人确认一周人日 {week（周一）, days}
GET  /api/projects/{code}/plan/versions                   计划版本与调整记录
POST /api/projects/{code}/plan/versions                   调整计划 / 日程（项目经理）：版本 +1，超合同工期自动登记变更
GET  /api/projects/{code}/plan/adjust                     进度泳道：基线虚影、当前计划、可能延期预警（六期 A217，app/project/plan_adjust.py）
POST /api/projects/{code}/plan/adjust/preview             调整计划四步向导：{reason, origin, days} → 两方案与影响预览
POST /api/projects/{code}/plan/adjust/confirm             确认（项目经理）{reason, origin, days, choice}：改当前计划并级联，超合同登记变更
GET  /api/projects/{code}/client-schedule                 客户侧安排：访谈日程按角色 × 周
POST /api/projects/{code}/gate-signoffs/{dcode}           D4、D5 约定签回日期或拒签（项目经理）
GET  /api/projects/{code}/gate-signoffs/{dcode}/reminder  迟签提醒文本（平台只出文本，由人发出）
GET  /api/projects/{code}/client-meetings                 交付设置“客户会议”表（issue 1363 ①，app/project/client_meetings.py）
POST /api/projects/{code}/client-meetings                 加一场会（项目经理）{name, date, reason}
POST /api/projects/{code}/client-meetings/{name}          改日期 / 合并 / 跳过 / 恢复默认（项目经理）{action, date, into, reason}
GET  /api/projects/{code}/handovers                       转交记录（issue 1363 ②，app/project/handover.py）
POST /api/projects/{code}/handovers                       发起转交（项目经理）{from_user, to_user}：清点并由 Agent 生成交接摘要草稿
POST /api/projects/{code}/handovers/{hid}/confirm         确认转交（项目经理）{summary 可改}：待办、主写一并转给接手人
POST   /api/projects/{code}/client-schedule/tasks           客户侧补一件事（项目经理）{dept, week, hours, label, kind}（issue 1372，app/project/client_side.py）
DELETE /api/projects/{code}/client-schedule/tasks/{tid}     删一件事（项目经理）
POST   /api/projects/{code}/client-schedule/adopt           一键采纳 Agent 调整建议（项目经理）{task_id, week}
POST   /api/projects/{code}/client-schedule/limit           约定每部门每周小时上限（项目经理）{hours}
PUT    /api/projects/{code}/client-schedule/prereads        会前预读说明（项目经理）{meeting, dept, material, minutes, decision, attendees}
DELETE /api/projects/{code}/client-schedule/prereads/{rid}  删一条预读说明（项目经理）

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
from ..project import client_meetings, client_side, handover, plan_adjust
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


class PlanAdjustIn(BaseModel):
    reason: str = Field(max_length=16)
    origin: date
    days: int
    choice: str = Field(default="", max_length=16)


class SignoffIn(BaseModel):
    due: date | None = None
    refused: bool = False
    route: str = Field(default="", max_length=16)
    reason: str = Field(default="", max_length=svc.MAX_REASON)


class MeetingIn(BaseModel):
    action: str = Field(max_length=16)
    on: date | None = Field(default=None, alias="date")
    into: str = Field(default="", max_length=client_meetings.MAX_NAME)
    reason: str = Field(default="", max_length=svc.MAX_SUMMARY)


class MeetingAddIn(BaseModel):
    name: str = Field(max_length=client_meetings.MAX_NAME)
    on: date | None = Field(default=None, alias="date")
    reason: str = Field(default="", max_length=svc.MAX_SUMMARY)


class ClientTaskIn(BaseModel):
    dept: str = Field(max_length=32)
    week: date
    hours: float
    label: str = Field(max_length=64)
    kind: str = Field(default="other", max_length=16)


class AdoptIn(BaseModel):
    task_id: int
    week: date


class LimitIn(BaseModel):
    hours: float


class PrereadIn(BaseModel):
    meeting: str = Field(max_length=32)
    dept: str = Field(max_length=32)
    material: str = Field(default="", max_length=200)
    minutes: int = 0
    decision: str = Field(default="", max_length=200)
    attendees: str = Field(default="", max_length=100)


class HandoverIn(BaseModel):
    from_user: str = Field(max_length=64)
    to_user: str = Field(max_length=64)


class HandoverConfirmIn(BaseModel):
    summary: str | None = Field(default=None, max_length=handover.MAX_SUMMARY)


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


@router.get("/{code}/plan/adjust")
def get_plan_adjust(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return plan_adjust.state(db, user, project_for_member(db, code, user))


@router.post("/{code}/plan/adjust/preview")
def post_plan_adjust_preview(code: str, body: PlanAdjustIn, db: Session = Depends(get_db),
                             user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _run(plan_adjust.preview, db, p, body.reason, body.origin, body.days)


@router.post("/{code}/plan/adjust/confirm")
def post_plan_adjust_confirm(code: str, body: PlanAdjustIn, db: Session = Depends(get_db),
                             user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _run(plan_adjust.confirm, db, user, p, body.reason, body.origin, body.days, body.choice)


@router.get("/{code}/client-schedule")
def get_client_schedule(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return {**svc.client_schedule(db, p), **client_side.view(db, p)}


@router.post("/{code}/client-schedule/tasks", status_code=201)
def post_client_task(code: str, body: ClientTaskIn, db: Session = Depends(get_db),
                     user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    t = _run(client_side.add_task, db, user, p, body.dept, body.week, body.hours, body.label, body.kind)
    return {"id": t.id, "dept": t.dept, "week": t.week.isoformat(), "hours": t.hours, "label": t.label,
            "kind": t.kind}


@router.delete("/{code}/client-schedule/tasks/{tid}", status_code=204)
def delete_client_task(code: str, tid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> None:
    _run(client_side.delete_task, db, user, project_for_member(db, code, user), tid)


@router.post("/{code}/client-schedule/adopt")
def adopt_client_suggestion(code: str, body: AdoptIn, db: Session = Depends(get_db),
                            user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    _run(client_side.adopt, db, user, p, body.task_id, body.week)
    return get_client_schedule(code, db, user)


@router.post("/{code}/client-schedule/limit")
def post_client_limit(code: str, body: LimitIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    _run(client_side.set_limit, db, user, p, body.hours)
    return get_client_schedule(code, db, user)


@router.put("/{code}/client-schedule/prereads")
def put_client_preread(code: str, body: PrereadIn, db: Session = Depends(get_db),
                       user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    _run(client_side.set_preread, db, user, p, body.meeting, body.dept, body.material, body.minutes, body.decision,
         body.attendees)
    return get_client_schedule(code, db, user)


@router.delete("/{code}/client-schedule/prereads/{rid}", status_code=204)
def delete_client_preread(code: str, rid: int, db: Session = Depends(get_db),
                          user: User = Depends(current_user)) -> None:
    _run(client_side.delete_preread, db, user, project_for_member(db, code, user), rid)


@router.post("/{code}/gate-signoffs/{dcode}")
def post_signoff(code: str, dcode: str, body: SignoffIn, db: Session = Depends(get_db),
                 user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _run(svc.set_signoff, db, user, p, dcode, body.due, body.refused, body.route, body.reason)


@router.get("/{code}/gate-signoffs/{dcode}/reminder")
def get_reminder(code: str, dcode: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return _run(svc.reminder, db, user, project_for_member(db, code, user), dcode)


@router.get("/{code}/client-meetings")
def get_client_meetings(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return client_meetings.view(db, project_for_member(db, code, user), user)


@router.post("/{code}/client-meetings", status_code=201)
def add_client_meeting(code: str, body: MeetingAddIn, db: Session = Depends(get_db),
                       user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _run(client_meetings.add, db, user, p, body.name, body.on, body.reason)


@router.post("/{code}/client-meetings/{name}")
def change_client_meeting(code: str, name: str, body: MeetingIn, db: Session = Depends(get_db),
                          user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _run(client_meetings.change, db, user, p, name, body.action, body.reason, body.on, body.into)


@router.get("/{code}/handovers")
def get_handovers(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return handover.listing(db, project_for_member(db, code, user))


@router.post("/{code}/handovers", status_code=201)
def post_handover(code: str, body: HandoverIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _run(handover.draft, db, user, p, body.from_user, body.to_user)


@router.post("/{code}/handovers/{hid}/confirm")
def confirm_handover(code: str, hid: int, body: HandoverConfirmIn, db: Session = Depends(get_db),
                     user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _run(handover.confirm, db, user, p, hid, body.summary)
