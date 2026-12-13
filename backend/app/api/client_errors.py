"""前端错误上报（六期 A184，issue 1425）：页面出错不白屏，同时把“出了错”报给后端计数。

POST /api/client-errors   登录用户可报（带 CSRF）；只收错误类型、组件名、消息哈希、页面路由模板，
不收错误原文、堆栈与页面数据（红线 4）。计数进 Prometheus（cp_client_errors_total，按类型），
应用日志只记组件名、路由模板与哈希。
"""
import logging
from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from ..core.auth import current_user
from ..core.metrics import CLIENT_ERRORS
from ..models import User

router = APIRouter(tags=["client-errors"])
log = logging.getLogger(__name__)


class ClientErrorIn(BaseModel):
    kind: Literal["render", "error", "rejection"]
    component: str = Field(default="", max_length=64, pattern=r"^[A-Za-z0-9_.$-]*$")
    message_hash: str = Field(pattern=r"^[0-9a-f]{8,64}$")
    route: str = Field(max_length=160, pattern=r"^/[A-Za-z0-9/:_.-]*$")


@router.post("/api/client-errors", status_code=204)
def report_client_error(body: ClientErrorIn, user: User = Depends(current_user)) -> Response:
    CLIENT_ERRORS.labels(kind=body.kind).inc()
    log.warning("前端出错 kind=%s component=%s route=%s hash=%s", body.kind, body.component or "-",
                body.route, body.message_hash)
    return Response(status_code=204)
