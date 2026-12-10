"""指标看板 v1（三期 F2①）：GET /api/indicators?days=30，只给咨询业务负责人（其他角色 403）。
四期 F5：GET /api/projects/{code}/automation?days=7 自动化账本，项目成员可看。
五期 A65：两处都带 cards（每类卡片的待处理、卡门禁、已处理、推翻、自动确认、抽检），口径见 app/project/card_model.py。

只返回数字和口径，不返回项目代号、标题和正文；口径见 app/services/indicators.py。
"""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.config import get_settings
from ..core.permissions import PROJECT_LEAD, project_for_member, require_business, roles_of
from ..models import Project, User
from ..kb import sign_calibration
from ..project import card_model
from ..services import automation_ledger, indicators, indicators_drift, indicators_v4, quality_incidents, quarter_review

router = APIRouter(prefix="/api", tags=["indicators"], dependencies=[Depends(require_business)])


@router.get("/indicators")
def get_indicators(days: int = Query(30, ge=1, le=366), db: Session = Depends(get_db),
                   user: User = Depends(current_user)) -> dict:
    if PROJECT_LEAD not in roles_of(db, user.id):
        raise HTTPException(403, "指标看板只给咨询业务负责人")
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    return {"days": days, **indicators.compute(db, start, end), "v4": indicators_v4.summary(db, start, end),  # 四期 F2③
            "quality_incidents": quality_incidents.summary(db, end),   # 四期 F3：质量事件只出计数
            "automation": {**automation_ledger.acceptance(db, start, end),     # 四期 F5：三条验收与自适应抽检
                           "spot": automation_ledger.adaptive_spot_rate(db, _base_rate())},
            "cards": card_model.stats(db, list(db.scalars(select(Project.id)))),   # 五期 A65：与全景同一口径
            "sign_calibration": sign_calibration.metrics(db, start, end),         # 六期 B73：签字交付件校准一致率
            "kb_board": indicators.kb_board(db, start, end),                      # 六期 A131：知识格八项里看板侧的数
            # 六期 A143 一屏经营盘：北极星与上一个同长时间窗比；自动化“谁在做”只要计数，不出条目
            "prev_qualified": indicators.qualified_count(db, start - (end - start), start),
            "ledger": {k: v for k, v in automation_ledger.ledger(db, start, end).items() if k != "entries"}}


@router.get("/indicators/drift")
def get_drift(weeks: int = Query(8, ge=1, le=52), db: Session = Depends(get_db),
              user: User = Depends(current_user)) -> dict:
    """四期 A31 ⑩：判断数据埋点关闭时的按周漂移指标（确认卡推荐率、评审阻断数、改稿幅度分桶），无正文。"""
    if PROJECT_LEAD not in roles_of(db, user.id):
        raise HTTPException(403, "指标看板只给咨询业务负责人")
    end = datetime.now(timezone.utc)
    return {"weeks_n": weeks, **indicators_drift.weekly(db, end - timedelta(days=7 * weeks), end)}


@router.get("/indicators/quarter")
def get_quarter(db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """六期 A175：季度评审一页（上季度与此前两季度的可写率、签字前修改率、写稿用时、返工次数），只出数字。"""
    if PROJECT_LEAD not in roles_of(db, user.id):
        raise HTTPException(403, "季度评审只给咨询业务负责人")
    return quarter_review.summary(db)


@router.post("/indicators/quarter/archive")
def archive_quarter(db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """六期 A175：存档季度评审（审计只记季度和四个数字），我的任务里的季度评审卡随之消失。"""
    if PROJECT_LEAD not in roles_of(db, user.id):
        raise HTTPException(403, "季度评审只给咨询业务负责人")
    return quarter_review.archive(db, user)


def _base_rate() -> float:
    return float(getattr(get_settings(), "survey_spot_rate", 0.1))   # E3① 合并前没有该配置项，按 10%


@router.get("/projects/{code}/automation")
def project_automation(code: str, days: int = Query(7, ge=1, le=366), db: Session = Depends(get_db),
                       user: User = Depends(current_user)) -> dict:
    """四期 F5：驾驶舱页头“本周自动 N / 人工 M / 抽检差错 K”与自动条目；只有项目成员能看，非成员 404。"""
    p = project_for_member(db, code, user)
    end = datetime.now(timezone.utc)
    return {"days": days, **automation_ledger.ledger(db, end - timedelta(days=days), end, [p.code]),
            "cards": card_model.stats(db, [p.id])}
