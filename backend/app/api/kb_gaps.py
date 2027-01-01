"""五期 B45：公司知识缺口的萃取题、征集卡（规则见 app/kb/gap_plan.py）。业务角色可调，只有被派的人能处理。

GET  /api/kb/gaps/board          六期 A138 缺口与补齐页（app/kb/gap_board.py）：业务负责人、知识管理员、知识专家；
                                  #2224 产品、行业、地域、格子都不带时按业务负责人定的默认组合筛（没设的项 = 全部），
                                  带了以地址为准，空值 = 明确选全部；返回 default 供页面标“默认”
                                  知识专家默认 mine=1“与我相关”（派给本人或本专业），可切全部
                                  #2565：wait=agent 看 Agent 在补的只读行；offset / limit 分页，返回 total
POST /api/kb/gaps/{gap_id}/pass   我不熟，转给下一位做过同类项目的人（不是派给本人的 404）
GET  /api/kb/gaps/purchase       #1234 K2：待决定采购的付费标准缺口（app/kb/gap_purchase.py），只给业务负责人
POST /api/kb/gaps/{gap_id}/purchase  同意采购（转需人工下载）/ 暂不采购（关缺口），只给业务负责人
POST /api/kb/gaps/{gap_id}/define  六期 #1689 需求定义：{ask, scoring: new | inherit}，缺口转 Agent 起草（app/kb/gap_ops.py）
GET  /api/kb/gaps/assignees      批量转派可选的人（在用的知识专家、知识管理员）
POST /api/kb/gaps/batch          批量转派 / 批量退回：{ids, action: reassign | return, to, reason}；以上三个只给知识管理员
回答走投料箱（/kb/intake），槽位补齐后缺口自动关闭，卡片随之消失。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT, PROJECT_LEAD, require_any, require_business
from ..kb import gap_board, gap_ops, gap_plan, gap_purchase, link_pool
from ..models import User
from ..services import rule_set

router = APIRouter(prefix="/api/kb/gaps", tags=["kb"], dependencies=[Depends(require_business)])


@router.get("/board", dependencies=[Depends(require_any(KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT, PROJECT_LEAD))])
def get_board(product: str | None = Query(None, max_length=16), industry: str | None = Query(None, max_length=32),
              region: str | None = Query(None, max_length=16),
              cell: str | None = Query(None, max_length=48, pattern=r"^[A-Za-z0-9_-]+:[A-Za-z0-9_.-]+$"),
              mine: bool = False, wait: str = Query("", pattern="^(|agent)$"),
              offset: int = Query(0, ge=0), limit: int = Query(gap_board.ROW_LIMIT, ge=1, le=gap_board.ROW_LIMIT),
              db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    me = (user.username, link_pool.scope(db, user))
    default = rule_set.writable_default()   # 不在请求里 sync（性能预算 15 条）；多进程由 runtime_config.follow 追版本
    if product is None and industry is None and region is None and cell is None:   # #2224：无参数用业务负责人定的默认组合
        product, industry, region = default["product"] or None, default["industry"] or None, default["region"] or None
    out = gap_board.board(db, product=product, industry=industry, region=region, cell=cell,
                          mine=me if mine else None, me=me, wait=wait, offset=offset, limit=limit)
    return {**out, "default": default}


@router.post("/{gap_id}/pass")
def pass_on(gap_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    try:
        return gap_plan.pass_on(db, user, gap_id)
    except gap_plan.GapPlanError as e:
        raise HTTPException(e.status, e.detail) from e


class PurchaseIn(BaseModel):
    choice: str = Field(max_length=8)        # buy 同意采购 / skip 暂不采购


@router.get("/purchase", dependencies=[Depends(require_any(PROJECT_LEAD))])
def purchase_cards(db: Session = Depends(get_db)) -> dict:
    return {"cards": gap_purchase.cards(db)}


@router.post("/{gap_id}/purchase", dependencies=[Depends(require_any(PROJECT_LEAD))])
def purchase(gap_id: int, body: PurchaseIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    try:
        return gap_purchase.decide(db, user, gap_id, body.choice)
    except gap_purchase.PurchaseError as e:
        raise HTTPException(e.status, e.detail) from e


class DefineIn(BaseModel):
    ask: str = Field(max_length=500)                    # 写法要求
    scoring: str = Field("new", max_length=8)          # new 新建 1～5 级锚定 / inherit 沿用上级节点


class BatchIn(BaseModel):
    ids: list[int] = Field(max_length=gap_ops.BATCH_LIMIT)
    action: str = Field(max_length=8)                   # reassign 转派 / return 退回
    to: str = Field("", max_length=64)
    reason: str = Field("", max_length=200)


@router.post("/{gap_id}/define", dependencies=[Depends(require_any(KNOWLEDGE_ADMIN))])
def define(gap_id: int, body: DefineIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return gap_ops.define(db, user, gap_id, body.ask, body.scoring)


@router.get("/assignees", dependencies=[Depends(require_any(KNOWLEDGE_ADMIN))])
def assignees(db: Session = Depends(get_db)) -> dict:
    return {"people": gap_ops.assignees(db)}


@router.post("/batch", dependencies=[Depends(require_any(KNOWLEDGE_ADMIN))])
def batch(body: BatchIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return gap_ops.batch(db, user, body.ids, body.action, to=body.to, reason=body.reason)
