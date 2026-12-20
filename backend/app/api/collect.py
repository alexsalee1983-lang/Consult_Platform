"""六期 工序 v2 E4（#1505）：现场调研 › 回收页签的回收与汇总。要求业务角色；只有项目成员能看，非成员 404。

GET  /api/projects/{code}/collect/summary        四类回收进度环、累积到货曲线、回收完成关口六条、追问清单
GET  /api/projects/{code}/collect/digests        三类汇总（问卷汇总雷达 / 矛盾项 / 未答项、访谈汇总、观察汇总），只读
POST /api/projects/{code}/collect/asks/refresh   按问卷规则重算追问（问卷导入后也会自动跑）
POST /api/projects/{code}/collect/release        放行（回收完成）：只给项目经理、六条全满足；关口快照，进分析段（#1816）
规则见 app/project/collect_summary.py。
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import collect_summary as svc

router = APIRouter(prefix="/api/projects", tags=["collect"], dependencies=[Depends(require_business)])
P = "/{code}/collect"


@router.get(P + "/summary")
def summary(code: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    return svc.summary(db, project_for_member(db, code, user), user=user)


@router.get(P + "/digests")
def digests(code: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    return svc.digests(db, project_for_member(db, code, user))


@router.post(P + "/asks/refresh")
def refresh(code: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    return svc.refresh_survey_asks(db, user, project_for_member(db, code, user))


@router.post(P + "/release")
def release(code: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    return svc.release(db, user, project_for_member(db, code, user))
