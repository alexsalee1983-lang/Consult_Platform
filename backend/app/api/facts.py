"""六期 工序 v2 5.1：项目全景。要求业务角色；只有项目成员能看能填，非成员 404。

GET /api/projects/{code}/facts                         9 维度分组，含各维度已确认 / 待核 / 缺口数
PUT /api/projects/{code}/facts/{key}                   改一项（If-Match: 当前修订号，冲突 409；过机密级检测）
GET /api/projects/{code}/facts/export.xlsx            导出项目全景 xlsx（隐藏编号 字段键@修订号；issue 1687）
GET /api/projects/{code}/facts/{key}/revisions         修订记录（新的在前）
GET /api/projects/{code}/facts/{key}/impact            改前看影响：段落（保存后标需更新）+ 日程、问卷、提纲（只提示）（#1529）
GET /api/projects/{code}/sources                       信息源地图：五条规则、13 类主数据、干系人部门（#1529）
GET /api/projects/{code}/departments/impact?name=      停用部门前看影响（级联 / 需更新 / 保留）
POST /api/projects/{code}/departments/retire           停用部门 = 改全景干系人（带干系人修订号，冲突 409）
GET /api/projects/{code}/gate0                         关口 0 清单、缺口去向与 A/B/C 预分类、放行状态与合同要点基线（#1502）
POST /api/projects/{code}/gate0/release                放行（只给本项目项目经理；清单未满足 422，已放行 409）
GET  /api/projects/{code}/gates                        统一三关口（+ 映射出的可选关口）状态、合同映射清单、付款按关口（#1503）
POST /api/projects/{code}/gates/{gid}/release          关口放行（项目经理；关口 ③ 放行即按验收单签字日期登记验收）
GET  /api/projects/{code}/ontology-lock                锁定的本体版本、当前版本与升版影响清单（#1584）
POST /api/projects/{code}/ontology-lock/decide         本体升版选升级 / 保持（只给本项目项目经理）
PUT  /api/projects/{code}/gates/map                    手改一条合同映射（项目经理；带修订号，gate 为空恢复程序初值）
规则见 app/project/facts.py。
"""
from urllib.parse import quote

from fastapi import APIRouter, Depends, Header, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import facts as svc
from ..project import gate0, gates, ontology_lock, source_map

router = APIRouter(prefix="/api/projects", tags=["facts"], dependencies=[Depends(require_business)])


class FactIn(BaseModel):
    value: str | None = Field(default=None, max_length=svc.MAX_VALUE + 100)
    status: str | None = Field(default=None, max_length=16)
    source_type: str | None = Field(default=None, max_length=16)
    source_ref: str = Field(default="", max_length=200)
    active: bool | None = None
    reason: str | None = Field(default=None, max_length=svc.MAX_REASON + 50)   # 缺口选“不需要”时必填（#1502）


@router.get("/{code}/facts")
def get_facts(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return svc.view(db, project_for_member(db, code, user))


@router.get("/{code}/facts/export.xlsx")
def export_facts(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> Response:
    """导出项目全景（issue 1687）：xlsx 带隐藏编号，离线核对后经 回收 › 统一导入 回来。"""
    from ..project import client_files, facts_excel
    p = project_for_member(db, code, user)
    name, data = facts_excel.export(db, user, p)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={**client_files.register(db, user, p, "facts", data), "Content-Disposition": f"attachment; filename=\"panorama.xlsx\"; filename*=UTF-8''{quote(name)}"})


@router.put("/{code}/facts/{key}")
def put_fact(code: str, key: str, body: FactIn, if_match: str | None = Header(default=None),
             db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return svc.save(db, user, p, key, if_match, body.value, body.status, body.source_type, body.source_ref, body.active,
                    body.reason)


@router.get("/{code}/facts/{key}/revisions")
def get_revisions(code: str, key: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> list:
    return svc.revisions(db, project_for_member(db, code, user), key)


@router.get("/{code}/facts/{key}/impact")
def get_fact_impact(code: str, key: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return source_map.fact_impact(db, project_for_member(db, code, user), key)


@router.get("/{code}/sources")
def get_sources(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return source_map.view(db, project_for_member(db, code, user))


@router.get("/{code}/departments/impact")
def get_department_impact(code: str, name: str = Query(max_length=32), db: Session = Depends(get_db),
                          user: User = Depends(current_user)) -> dict:
    return source_map.department_impact(db, project_for_member(db, code, user), name)


class RetireIn(BaseModel):
    name: str = Field(max_length=32)
    revision: int | None = None


@router.post("/{code}/departments/retire")
def retire_department(code: str, body: RetireIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return source_map.retire_department(db, user, project_for_member(db, code, user), body.name, body.revision)


@router.get("/{code}/gate0")
def get_gate0(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return gate0.view(db, user, project_for_member(db, code, user))


@router.post("/{code}/gate0/release")
def release_gate0(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return gate0.release(db, user, project_for_member(db, code, user))


@router.get("/{code}/ontology-lock")
def get_ontology_lock(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return ontology_lock.view(db, user, project_for_member(db, code, user))


class OntologyDecideIn(BaseModel):
    choice: str = Field(max_length=16)


@router.post("/{code}/ontology-lock/decide")
def decide_ontology_lock(code: str, body: OntologyDecideIn, db: Session = Depends(get_db),
                         user: User = Depends(current_user)) -> dict:
    return ontology_lock.decide(db, user, project_for_member(db, code, user), body.choice)


class GateMapIn(BaseModel):
    entry: str = Field(max_length=32)
    gate: str | None = Field(default=None, max_length=16)
    revision: int | None = None


@router.get("/{code}/gates")
def get_gates(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return gates.view(db, user, project_for_member(db, code, user))


@router.put("/{code}/gates/map")
def put_gate_map(code: str, body: GateMapIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return gates.set_map(db, user, project_for_member(db, code, user), body.entry, body.gate, body.revision)


@router.post("/{code}/gates/{gid}/release")
def release_gate(code: str, gid: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return gates.release(db, user, project_for_member(db, code, user), gid)
