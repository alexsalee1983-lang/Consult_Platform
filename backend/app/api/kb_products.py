"""六期 #1751：知识中心 › 产品页（总成 6.6），从知识全景“产品”入口进，不加左栏项。全部业务角色只读：

GET /api/kb/products：产品目录（代号、名称、状态、视角），产品切换列表用，不再调整个全景接口（#2620）。
GET /api/kb/products/{code}：一次返回页头指标（题库覆盖率、基线版本、在用项目数；待审基线候选数只给知识管理员）、
六个页签摘要（范围 / 分工 / 问卷 / 观察 / 资料 / 交付件结构，每行标出自哪一层）与黄金样例（只作参照）。
口径见 app/kb/product_page.py；在用项目给数，代号只列当前用户是成员的（红线 6）。没有这个产品 404。
"""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import KNOWLEDGE_ADMIN, require_business, roles_of
from ..kb import product_page
from ..models import User

router = APIRouter(prefix="/api/kb/products", tags=["kb"], dependencies=[Depends(require_business)])


@router.get("")
def list_products() -> dict[str, Any]:
    from ..products import config

    return {"products": [{"code": p.code, "name": p.name, "status": p.status, "view_kind": p.view_kind}
                         for p in config.catalog().products.values()]}


@router.get("/{code}")
def get_product(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict[str, Any]:
    try:
        return product_page.build(db, code[:16], admin=KNOWLEDGE_ADMIN in roles_of(db, user.id), user_id=user.id)
    except product_page.ProductPageError as e:
        raise HTTPException(e.status, e.detail) from e
