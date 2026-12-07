"""六期 B49：当下一问与萃取访谈（规则见 app/project/ask_now.py、app/project/interview.py）。业务角色可用（三权分立，管理员与审计 403），只看本人的。

GET  /api/ask-now/{id}                    本人一道补经验题（“我的任务”里打开；负责人 12-08：改任务卡，不弹窗）
POST /api/ask-now/{id}/answer             选一个选项（末项“跳过”）；答案汇进萃取候选，派知识专家一键认可
GET  /api/interviews/{id}                 访谈详情（受访人、知识专家）：提纲、待确认的转写稿、本人贡献条目数
POST /api/interviews/{id}/transcript      上传转写稿（过机密级检测）
POST /api/interviews/{id}/confirm         受访人确认：投料，拆候选条目进审核
POST /api/interviews/{id}/return          受访人退回转写稿
开关 SILENT_MINING 关（默认）或生产环境：一律 404。别人的、不存在的 404；状态不对 409。
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import require_business
from ..models import User
from ..project import ask_now as svc
from ..project import extraction_trigger as et
from ..project import interview as iv_svc

router = APIRouter(tags=["ask-now"], dependencies=[Depends(require_business)])


class ChoiceIn(BaseModel):
    choice: int = Field(ge=0, le=9)


class TranscriptIn(BaseModel):
    text: str = Field(min_length=1, max_length=iv_svc.TRANSCRIPT_MAX)


def _on() -> None:
    if not svc.enabled():
        raise HTTPException(404, "补经验问题与萃取访谈未开启（只在测试机、试用机上开）")


@router.get("/api/ask-now/{qid}")
def question(qid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    _on()
    try:
        return {**svc.get(db, user, qid), "weekly_cap": svc.weekly_cap()}
    except et.ExtractionError as e:
        raise HTTPException(e.status, str(e)) from e


@router.post("/api/ask-now/{qid}/answer")
def answer(qid: int, data: ChoiceIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    _on()
    try:
        return svc.answer(db, user, qid, data.choice)
    except et.ExtractionError as e:
        raise HTTPException(e.status, str(e)) from e


def _iv(fn, *args):  # noqa: ANN001, ANN002, ANN202 - 统一把访谈错误转成 HTTP
    _on()
    try:
        return fn(*args)
    except iv_svc.InterviewError as e:
        raise HTTPException(e.status, e.detail) from e


@router.get("/api/interviews/{iid}")
def interview(iid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return _iv(iv_svc.get, db, user, iid)


@router.post("/api/interviews/{iid}/transcript")
def transcript(iid: int, data: TranscriptIn, db: Session = Depends(get_db),
               user: User = Depends(current_user)) -> dict:
    return _iv(iv_svc.transcript, db, user, iid, data.text)


@router.post("/api/interviews/{iid}/confirm")
def confirm(iid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return _iv(iv_svc.confirm, db, user, iid)


@router.post("/api/interviews/{iid}/return")
def send_back(iid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return _iv(iv_svc.send_back, db, user, iid)
