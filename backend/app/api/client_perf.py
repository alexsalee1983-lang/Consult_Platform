"""前端交互耗时上报（六期 A251，#1608，总成 2.7 第 6 条）：交互慢于 100ms 的次数进 系统 › 指标看板 的“速度”块。

POST /api/client-perf        登录用户可报（带 CSRF）；
POST /api/client-perf/batch  同上，一次最多 200 条（六期 F.11，#1844：前端埋点缓冲定时送出）；只收页面路由模板、动作类型、耗时毫秒，不收任何页面内容（红线 4）。
计数进 Prometheus（cp_client_interactions_total / cp_client_slow_interactions_total，按路由模板）；
不进库、不写审计。action=main（六期 F.11，#1844）为“进入页面到主动作完成”的用时，单独计次数与毫秒合计，不算交互次数。
路由模板数量设上限，超出的归到 “other”，防止乱报把指标标签撑爆。
"""
from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field

from ..core import metrics
from ..core.auth import current_user
from ..models import User

router = APIRouter(tags=["client-perf"])


class ClientPerfIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    route: str = Field(max_length=80, pattern=r"^/[A-Za-z0-9/:_.-]*$")
    action: Literal["click", "nav", "submit", "load", "main"]
    ms: int = Field(ge=0, le=600_000)


class ClientPerfBatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rows: list[ClientPerfIn] = Field(max_length=200)


def _record(row: ClientPerfIn) -> None:
    if row.action == "main":
        metrics.record_main(row.route, row.ms)
    else:
        metrics.record_interaction(row.route, row.ms)


@router.post("/api/client-perf", status_code=204)
def report_client_perf(body: ClientPerfIn, user: User = Depends(current_user)) -> Response:
    _record(body)
    return Response(status_code=204)


@router.post("/api/client-perf/batch", status_code=204)
def report_client_perf_batch(body: ClientPerfBatchIn, user: User = Depends(current_user)) -> Response:
    for row in body.rows:
        _record(row)
    return Response(status_code=204)
