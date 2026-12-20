"""总成附录 F.3：模型 / 网关不可用时的降级（只读状态 + 发起人处理例外卡）。

GET  /api/model-status                          当前是否判“模型不可用”、本人已排队等恢复的任务数（Agent 栏显示用，不含错误细节）
POST /api/model-status/jobs/{job_id}/resubmit   例外卡“重新提交”：等满 24 小时转失败的本人任务按原参数重新排队
POST /api/model-status/jobs/{job_id}/handwrite  例外卡“改为手写”：标记已处理，卡消失
不是本人的、不是这类任务一律 404。审计不记原文。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core import audit
from ..core.auth import current_user
from ..core.db import get_db
from ..models import User
from ..services import gateway, jobs

router = APIRouter(tags=["model-status"])


class StatusOut(BaseModel):
    unavailable: bool
    queued: int


class ResolveOut(BaseModel):
    job_id: int
    status: str


@router.get("/api/model-status", response_model=StatusOut)
def model_status(user: User = Depends(current_user), db: Session = Depends(get_db)) -> StatusOut:
    queued = jobs.queued_for(db, user.username)
    return StatusOut(unavailable=gateway.unavailable() or jobs.outage_waiting(db), queued=queued)


def _resolve(db: Session, user: User, job_id: int, resubmit: bool) -> ResolveOut:
    job = jobs.resolve_expired(db, job_id, user.username, resubmit)
    if job is None:
        raise HTTPException(404, "没有这项排队任务")
    audit.record(db, actor=user.username, action="job.outage_resolve", result="allowed",
                 project_code=job.project_code, job_id=job_id, kind=job.kind,
                 choice="resubmit" if resubmit else "handwrite")
    return ResolveOut(job_id=job.id, status=job.status)


@router.post("/api/model-status/jobs/{job_id}/resubmit", response_model=ResolveOut)
def resubmit(job_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)) -> ResolveOut:
    return _resolve(db, user, job_id, True)


@router.post("/api/model-status/jobs/{job_id}/handwrite", response_model=ResolveOut)
def handwrite(job_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)) -> ResolveOut:
    return _resolve(db, user, job_id, False)
