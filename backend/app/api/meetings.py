"""客户会议回流（六期 A103）。要求业务角色；只有项目成员能看，非成员和别的项目的会议一律 404。

GET  /api/projects/{code}/meetings                              会议清单（不含确认项）
POST /api/projects/{code}/meetings                              建会（kind：kickoff），同类未确认的直接返回它
GET  /api/projects/{code}/meetings/{mid}                        会议与 A～G 确认项
POST /api/projects/{code}/meetings/{mid}/items/{iid}            逐项点选：confirm / change（带 value）/ pending
POST /api/projects/{code}/meetings/{mid}/returns/{key}          登记 / 撤销固定回流材料已回流（issue 1342，body returned）
POST /api/projects/{code}/meetings/{mid}/notes                  会上记录（会开着时；我方笔记本，不投屏、不算确认项；issue 1231）
POST /api/projects/{code}/meetings/{mid}/minutes                导入会议纪要（multipart：file），Agent 预填待核对（202）
GET  /api/projects/{code}/meetings/{mid}/minutes                最近一次纪要预填的状态
GET  /api/projects/{code}/meetings/{mid}/preview                确认前影响预览（不落库）
POST /api/projects/{code}/meetings/{mid}/confirm                项目经理确认并刷新下游（其他成员 403）
POST /api/projects/{code}/meetings/{mid}/items/{iid}/tag        速记标签、去向、记为变更、行动项负责人与截止（六期 A222）
POST /api/projects/{code}/meetings/{mid}/items/{iid}/done       行动项标完成（body done，缺省 true）
GET  /api/projects/{code}/meetings/{mid}/reflow                 回流预览：每条默认去向（程序规则）
POST /api/projects/{code}/meetings/{mid}/reflow/commit          一键提交回流（单事务分发，提交后只能追加更正）
（#1204 下线 GET meeting-events：回流刷新事件由授权台账、项目管理横线等消费方在各自接口里带出）
GET  /api/projects/{code}/meetings/{mid}/offline                会后离线确认表条目（已确认会议里仍待定的项；六期 A130）
GET  /api/projects/{code}/meetings/{mid}/offline.xlsx           导出离线确认表 Excel（A107 客户 Excel 版式，导出记审计）
POST /api/projects/{code}/meetings/{mid}/offline/import         导入客户回填（multipart：file），只返回逐项建议，不落库
POST /api/projects/{code}/meetings/{mid}/offline/apply          逐项应用：按建议确认 / 按回填 / 仍待定（经追加更正）
GET  /api/projects/{code}/onsite/daily?day=                     驻场日报（场次累计、新增资料与冲突、还缺资料、明天、待确认项）
GET  /api/projects/{code}/meeting-prep/{kind}                  issue 1688：会前分工与议题（kind 见 meeting_prep.KINDS；议题未保存时按台账拼草稿）
POST /api/projects/{code}/meeting-prep/{kind}/roles            保存分工（主讲 / 记录台 / 计时与异议登记，只能选本项目成员）
POST /api/projects/{code}/meeting-prep/{kind}/agenda           保存确认、排好序的议题（过机密级检测）
规则见 app/project/meetings.py；离线确认表与驻场日报见 app/project/onsite_daily.py。
"""
from datetime import date
from typing import NoReturn
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import Meeting, Project, User
from ..project import evidence
from ..project import client_files
from ..project.selfeval import XLSX_MAX
from ..project import meeting_returns as returns_svc
from ..project import meeting_reflow as reflow_svc
from ..project import meeting_prep as prep_svc
from ..project import meetings as svc
from ..project import onsite_daily as daily_svc

router = APIRouter(prefix="/api/projects", tags=["meetings"], dependencies=[Depends(require_business)])


class OpenIn(BaseModel):
    kind: str = Field(default="kickoff", max_length=16)


class MarkIn(BaseModel):
    result: str = Field(max_length=16)
    value: str = Field(default="", max_length=svc.MAX_VALUE * 2)


class DecisionIn(BaseModel):
    item_id: int
    choice: str = Field(max_length=16)
    value: str = Field(default="", max_length=svc.MAX_VALUE)


class ApplyIn(BaseModel):
    decisions: list[DecisionIn] = Field(max_length=daily_svc.MAX_DECISIONS)


class CorrectionIn(BaseModel):
    text: str = Field(max_length=svc.MAX_VALUE * 2)
    item_id: int | None = None


def _out(db: Session, p: Project, user: User, m: Meeting, with_items: bool = True) -> dict:
    """六期 F1：会议带 allowed_actions（confirm），非项目经理附原因。"""
    return {**svc.meeting_out(db, m, with_items), **svc.meeting_actions(m, svc.confirm_blocked(db, p, user))}


def _raise(e: svc.MeetingError) -> NoReturn:
    raise HTTPException(e.status, e.detail) from e


def _meeting(db: Session, code: str, mid: int, user: User) -> tuple[Project, Meeting]:
    p = project_for_member(db, code, user)
    m = svc.get_meeting(db, p, mid)
    if m is None:
        raise HTTPException(404, "会议不存在")
    return p, m


@router.get("/{code}/meetings")
def list_meetings(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return {"items": [_out(db, p, user, m, with_items=False) for m in svc.list_meetings(db, p)]}


@router.post("/{code}/meetings")
def open_meeting(code: str, body: OpenIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return _out(db, p, user, svc.open_meeting(db, user, p, body.kind))
    except svc.MeetingError as e:
        _raise(e)


@router.get("/{code}/meetings/{mid}")
def meeting(code: str, mid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p, m = _meeting(db, code, mid, user)
    return _out(db, p, user, m)


@router.post("/{code}/meetings/{mid}/items/{iid}")
def mark(code: str, mid: int, iid: int, body: MarkIn, db: Session = Depends(get_db),
         user: User = Depends(current_user)) -> dict:
    p, m = _meeting(db, code, mid, user)
    try:
        return svc.item_out(svc.mark(db, user, p, m, iid, body.result, body.value))
    except svc.MeetingError as e:
        _raise(e)


class ReturnIn(BaseModel):
    returned: bool


@router.post("/{code}/meetings/{mid}/returns/{key}")
def set_return(code: str, mid: int, key: str, body: ReturnIn, db: Session = Depends(get_db),
               user: User = Depends(current_user)) -> dict:
    """issue 1342：登记 / 撤销固定回流材料已回流。"""
    p, m = _meeting(db, code, mid, user)
    try:
        return {"returns": returns_svc.set_returned(db, user, p, m, key, body.returned)}
    except returns_svc.ReturnError as e:
        raise HTTPException(e.status, e.detail) from e


class NoteIn(BaseModel):
    text: str = Field(max_length=svc.MAX_VALUE * 2)
    tags: list[str] = Field(default_factory=list, max_length=5)     # 六期 A222：速记带标签（键或中文名）


@router.post("/{code}/meetings/{mid}/notes", status_code=201)
def note(code: str, mid: int, body: NoteIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """issue 1231：会上记录（项目成员，会开着时）。"""
    p, m = _meeting(db, code, mid, user)
    tags = reflow_svc.norm_tags(body.tags)                    # 先核标签，免得记录落库了标签再 422
    try:
        row = svc.note(db, user, p, m, body.text)
        if tags:
            row = reflow_svc.set_tag(db, user, p, m, row.id, {"tags": tags})
        return svc.item_out(row)
    except svc.MeetingError as e:
        _raise(e)


@router.post("/{code}/meetings/{mid}/corrections", status_code=201)
def correct(code: str, mid: int, body: CorrectionIn, db: Session = Depends(get_db),
            user: User = Depends(current_user)) -> dict:
    """六期 A167：已开的会只读，纪要只能追加更正（项目成员）。"""
    p, m = _meeting(db, code, mid, user)
    try:
        return svc.item_out(svc.correct(db, user, p, m, body.text, body.item_id))
    except svc.MeetingError as e:
        _raise(e)


@router.post("/{code}/meetings/{mid}/minutes", status_code=202)
def import_minutes(code: str, mid: int, file: UploadFile | None = File(default=None),
                   db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p, m = _meeting(db, code, mid, user)          # 先判成员（非成员 404），再看文件
    if file is None:
        raise HTTPException(422, "请选择会议纪要文件")
    data = file.file.read(evidence.NOTE_FILE_MAX + 1)
    try:
        job_id = svc.start_minutes(db, user, p, m, file.filename or "", data)
    except svc.MeetingError as e:
        _raise(e)
    return {"job_id": job_id, "status": "queued"}


@router.get("/{code}/meetings/{mid}/minutes")
def minutes_state(code: str, mid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p, m = _meeting(db, code, mid, user)
    return svc.minutes_state(db, p, m)


@router.get("/{code}/meetings/{mid}/preview")
def preview(code: str, mid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p, m = _meeting(db, code, mid, user)
    return svc.preview(db, p, m)


@router.post("/{code}/meetings/{mid}/confirm")
def confirm(code: str, mid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p, m = _meeting(db, code, mid, user)
    try:
        return _out(db, p, user, svc.confirm(db, user, p, m), with_items=False)
    except svc.MeetingError as e:
        _raise(e)


# ---------- 六期 A222：速记标签与回流一键分发（规则见 app/project/meeting_reflow.py）----------

class TagIn(BaseModel):
    """只改请求里给了的字段（A228 会上“记为变更”只发 as_change，不清标签）；标签、去向收键或中文名。"""
    tags: list[str] | None = Field(default=None, max_length=len(reflow_svc.TAGS))
    dest: str | None = Field(default=None, max_length=16)
    dest_ref: str | None = Field(default=None, max_length=60)
    as_change: bool | None = None
    owner: str | None = Field(default=None, max_length=64)
    due_on: date | None = None


class ReflowRowIn(BaseModel):
    id: int
    dest: str = Field(default="", max_length=16)


class CommitIn(BaseModel):
    rows: list[ReflowRowIn] = Field(default_factory=list, max_length=500)   # 预览里改过的去向（可省）


class DoneIn(BaseModel):
    done: bool = True


@router.post("/{code}/meetings/{mid}/items/{iid}/tag")
def tag_item(code: str, mid: int, iid: int, body: TagIn, db: Session = Depends(get_db),
             user: User = Depends(current_user)) -> dict:
    p, m = _meeting(db, code, mid, user)
    return svc.item_out(reflow_svc.set_tag(db, user, p, m, iid, body.model_dump(include=body.model_fields_set)))


@router.post("/{code}/meetings/{mid}/items/{iid}/done")
def action_done(code: str, mid: int, iid: int, body: DoneIn | None = None, db: Session = Depends(get_db),
                user: User = Depends(current_user)) -> dict:
    p, m = _meeting(db, code, mid, user)
    return svc.item_out(reflow_svc.done(db, user, p, m, iid, body.done if body is not None else True))


@router.get("/{code}/meetings/{mid}/reflow")
def reflow_preview(code: str, mid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p, m = _meeting(db, code, mid, user)
    return reflow_svc.preview(db, p, m)


@router.post("/{code}/meetings/{mid}/reflow/commit")
def reflow_commit(code: str, mid: int, body: CommitIn | None = None, db: Session = Depends(get_db),
                  user: User = Depends(current_user)) -> dict:
    p, m = _meeting(db, code, mid, user)
    return reflow_svc.commit(db, user, p, m, [r.model_dump() for r in body.rows] if body is not None else None)


# ---------- 六期 A130：会后离线确认表、驻场日报（规则见 app/project/onsite_daily.py）----------

def _offline_raise(e: daily_svc.OfflineError) -> NoReturn:
    raise HTTPException(e.status, e.detail) from e


@router.get("/{code}/meetings/{mid}/offline")
def offline(code: str, mid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p, m = _meeting(db, code, mid, user)
    try:
        return daily_svc.offline_view(db, p, m)
    except daily_svc.OfflineError as e:
        _offline_raise(e)


@router.get("/{code}/meetings/{mid}/offline.xlsx")
def offline_xlsx(code: str, mid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> Response:
    p, m = _meeting(db, code, mid, user)
    try:
        name, data = daily_svc.offline_export(db, user, p, m)
    except daily_svc.OfflineError as e:
        _offline_raise(e)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={**client_files.register(db, user, p, "offline", data, m.id),
                             "Content-Disposition": f"attachment; filename=\"offline.xlsx\"; filename*=UTF-8''{quote(name)}"})


@router.post("/{code}/meetings/{mid}/offline/import")
def offline_import(code: str, mid: int, file: UploadFile | None = File(default=None),
                   db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p, m = _meeting(db, code, mid, user)          # 先判成员（非成员 404），再看文件
    if file is None:
        raise HTTPException(422, "请选择客户回填的离线确认表")
    data = file.file.read(XLSX_MAX + 1)          # 超限由 read_sheets 统一 422
    try:
        return daily_svc.offline_import(db, user, p, m, data)
    except daily_svc.OfflineError as e:
        _offline_raise(e)


@router.post("/{code}/meetings/{mid}/offline/apply")
def offline_apply(code: str, mid: int, body: ApplyIn, db: Session = Depends(get_db),
                  user: User = Depends(current_user)) -> dict:
    p, m = _meeting(db, code, mid, user)
    try:
        return daily_svc.offline_apply(db, user, p, m, [d.model_dump() for d in body.decisions])
    except daily_svc.OfflineError as e:
        _offline_raise(e)


@router.get("/{code}/onsite/daily")
def onsite_daily(code: str, day: str = "", db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        d = date.fromisoformat(day) if day else date.today()
    except ValueError as e:
        raise HTTPException(422, "日期格式应为 YYYY-MM-DD") from e
    return {**daily_svc.daily(db, p, d), "pushed": daily_svc.mark_read(db, user, p, d)}


class PushIn(BaseModel):
    day: str = ""


@router.post("/{code}/onsite/daily/push")
def onsite_daily_push(code: str, body: PushIn, db: Session = Depends(get_db),
                      user: User = Depends(current_user)) -> dict:
    """issue 1345：驻场日报发项目组（站内“我的任务”，不外发）。"""
    p = project_for_member(db, code, user)
    try:
        d = date.fromisoformat(body.day) if body.day else date.today()
    except ValueError as e:
        raise HTTPException(422, "日期格式应为 YYYY-MM-DD") from e
    return daily_svc.push(db, user, p, d)

class PrepRolesIn(BaseModel):
    lead: str = Field(default="", max_length=64)
    scribe: str = Field(default="", max_length=64)
    timer: str = Field(default="", max_length=64)


class AgendaItemIn(BaseModel):
    text: str = Field(default="", max_length=prep_svc.MAX_TEXT * 2)
    source: str = Field(default="", max_length=prep_svc.MAX_SOURCE * 2)


class PrepAgendaIn(BaseModel):
    items: list[AgendaItemIn] = Field(default_factory=list, max_length=prep_svc.MAX_ITEMS * 2)


@router.get("/{code}/meeting-prep/{kind}")
def meeting_prep(code: str, kind: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """issue 1688：会前分工与议题（未保存时议题按台账拼草稿）。"""
    p = project_for_member(db, code, user)
    try:
        return prep_svc.get(db, p, kind)
    except prep_svc.MeetingPrepError as e:
        raise HTTPException(e.status, e.detail) from e


@router.post("/{code}/meeting-prep/{kind}/roles")
def meeting_prep_roles(code: str, kind: str, body: PrepRolesIn, db: Session = Depends(get_db),
                       user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return prep_svc.save_roles(db, user, p, kind, body.model_dump())
    except prep_svc.MeetingPrepError as e:
        raise HTTPException(e.status, e.detail) from e


@router.post("/{code}/meeting-prep/{kind}/agenda")
def meeting_prep_agenda(code: str, kind: str, body: PrepAgendaIn, db: Session = Depends(get_db),
                        user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return prep_svc.save_agenda(db, user, p, kind, [x.model_dump() for x in body.items])
    except prep_svc.MeetingPrepError as e:
        raise HTTPException(e.status, e.detail) from e
