"""指标看板 v1（三期 F2①）：GET /api/indicators?days=30，只给业务负责人（其他角色 403）。
四期 F5：GET /api/projects/{code}/automation?days=7 自动化账本，项目成员可看。
六期 A221：agent_results 按 Agent 列近 7 天运行结果（平台管理不设 Agent 页签）。
五期 A65：两处都带 cards（每类卡片的待处理、卡门禁、已处理、推翻、自动确认、抽检），口径见 app/project/card_model.py。

只返回数字和口径，不返回项目代号、标题和正文；口径见 app/services/indicators.py。
"""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.config import get_settings
from ..core.metrics import speed_summary
from ..core.permissions import PROJECT_LEAD, require_business, roles_of
from ..models import User
from ..kb import sign_calibration
from ..project import card_model, practice
from ..services import (automation_ledger, indicators, indicators_snapshot, indicators_v4, peer_benchmark, quality_incidents,
                       quarter_review, success_metrics)

router = APIRouter(prefix="/api", tags=["indicators"], dependencies=[Depends(require_business)])


@router.get("/indicators")
def get_indicators(days: int = Query(30, ge=1, le=366), db: Session = Depends(get_db),
                   user: User = Depends(current_user)) -> dict:
    if PROJECT_LEAD not in roles_of(db, user.id):
        raise HTTPException(403, "指标看板只给业务负责人")
    # #2396：库里的数读快照（indicators_snapshot），依赖表有写入、跨天、改设置或超过兜底时长才按原口径重算；
    # 速度块的交互计数在进程内，照旧每次现取
    out = indicators_snapshot.get(db, days, lambda: _board(db, days))
    return {**out, "speed": {**speed_summary(), **out["speed"]}}


def _board(db: Session, days: int) -> dict:
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    speed, success = success_metrics.blocks(db, start, end)
    base = indicators.compute(db, start, end)
    base["metrics"] = [_slim_metric(m) for m in base["metrics"]]
    return {"days": days, **base, "v4": _slim_v4(indicators_v4.summary(db, start, end)),  # 四期 F2③
            "quality_incidents": quality_incidents.summary(db, end, detail=False),   # 四期 F3：质量事件只出计数
            "automation": {**automation_ledger.acceptance(db, start, end),     # 四期 F5：三条验收与自适应抽检
                           "spot": automation_ledger.adaptive_spot_rate(db, _base_rate())},
            "cards": card_model.stats(db, practice.real_ids(db)),   # #1251 练习项目不计入   # 五期 A65：与全景同一口径
            "sign_calibration": sign_calibration.metrics(db, start, end),         # 六期 B73：签字交付件校准一致率
            "kb_board": indicators.kb_board(db, start, end),
            # 六期 A221：Agent 运行结果固定近 7 天（v7 演示），不随时间窗变
            "agent_results": {"days": 7, "rows": indicators.agent_results(db, end - timedelta(days=7), end)},                      # 六期 A131：知识格八项里看板侧的数
            # 六期 A143 一屏经营盘：北极星与上一个同长时间窗比；自动化“谁在做”只要计数，不出条目
            "prev_qualified": indicators.qualified_count(db, start - (end - start), start),
            "ledger": {k: v for k, v in automation_ledger.ledger(db, start, end).items() if k != "entries"},
            # 六期 A251：“速度”块，交互慢于 100ms 的次数（自进程启动起，按页面路由模板，不随时间窗）
            # 六期 F.11（#1844）：速度块加每页主动作用时、Agent 建议采纳率、返工；另出 v3.5 成功指标块（只按产品聚合）
            "speed": speed, "success": success,
            # 六期 F8（#1537）：同业对标只读知识库已发布的行业参考条目；没有就是空表，不出假数
            "peer_benchmark": peer_benchmark.rows(db, {m["key"] for m in base["metrics"]})}


@router.get("/indicators/quarter")
def get_quarter(db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """六期 A175：季度评审一页（上季度与此前两季度的可写率、签字前修改率、写稿用时、返工次数），只出数字。"""
    if PROJECT_LEAD not in roles_of(db, user.id):
        raise HTTPException(403, "季度评审只给业务负责人")
    return quarter_review.summary(db)


@router.post("/indicators/quarter/archive")
def archive_quarter(db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """六期 A175：存档季度评审（审计只记季度和四个数字），我的任务里的季度评审卡随之消失。"""
    if PROJECT_LEAD not in roles_of(db, user.id):
        raise HTTPException(403, "季度评审只给业务负责人")
    return quarter_review.archive(db, user)


# #2290：响应体积（性能预算 12KB）。只裁看板不用的字段，口径与服务层、CLI 报告不变：
# 指标去掉 redline（status 已带红线判定）和空的 note、detail；v4 去掉可写率格（看板写明“见知识健康”），
# 格子只留表格列（key 已是“产品·行业”）。
GRID_COLS = ("key", "signed", "fabricated_clauses", "published", "auto_publish_rate")


def _slim_metric(m: dict) -> dict:
    return {k: v for k, v in m.items() if k != "redline" and not (k in ("note", "detail") and not v)}


def _slim_v4(rep: dict) -> dict:
    return {"extraction_skip": rep["extraction_skip"], "grids": [{k: g[k] for k in GRID_COLS} for g in rep["grids"]]}


def _base_rate() -> float:
    return float(getattr(get_settings(), "survey_spot_rate", 0.1))   # E3① 合并前没有该配置项，按 10%
