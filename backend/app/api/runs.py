"""交付链运行（M3 ④ Agent 编排）。要求业务角色；只有项目成员能看能发起，非成员一律 404。

POST /api/projects/{code}/runs                 发起一次交付链运行（步骤按项目配置快照），202，后台执行
GET  /api/projects/{code}/chain                本项目交付链的步骤（驾驶舱进度条用）
GET  /api/projects/{code}/runs                 本项目的运行列表（新的在前）
GET  /api/projects/{code}/runs/{rid}           某次运行：状态、每步记录、发过的确认卡、差距分析产出
POST /api/projects/{code}/runs/{rid}/cancel    取消未结束的运行
POST /api/projects/{code}/runs/facts           项目经理重新生成只读的 D3（issue 2301：评审有“重要”项须重新生成再签）

严格保护 422；已有未结束的运行 409；Agent 未就绪 409。规则见 app/project/runs.py。
四期 A29（《平台规划刷新设计》2.2）：发起（重跑）、取消（暂停）只给项目经理，项目成员只读（403）；
自动推进（app/project/autoflow.py）照旧由平台发起，不经这里。
"""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business, require_manager
from ..models import Agent, AgentRun, Project, User
from ..products import config
from ..project import runs as svc

router = APIRouter(prefix="/api/projects", tags=["runs"], dependencies=[Depends(require_business)])


class StepOut(BaseModel):
    step: str
    name: str
    agent_code: str
    status: str
    output: str
    refs: dict
    prompt_version: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    started_at: datetime
    finished_at: datetime | None


class RunOut(BaseModel):
    id: int
    chain: str
    status: str
    next_step: str               # 下一步（或正在跑的一步）；结束后为 end
    waiting_cards: list[int]
    card_ids: list[int]
    error: str
    created_by: str
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None
    config_sha: str = ""         # 发起时的配置哈希（快照、md 版本、模型）


class RunDetail(RunOut):
    steps: list[StepOut]


def _out(db: Session, project: Project, run: AgentRun) -> dict:
    return {"id": run.id, "chain": run.chain, "status": run.status, "next_step": svc._step_key(db, project, run),
            "waiting_cards": run.waiting_cards or [], "card_ids": run.card_ids or [], "error": run.error,
            "created_by": run.created_by, "created_at": run.created_at, "updated_at": run.updated_at,
            "finished_at": run.finished_at, "config_sha": run.config_sha or ""}


def _detail(db: Session, project: Project, run: AgentRun) -> RunDetail:
    names = svc.step_names(db, project)
    steps = [StepOut(step=s.step, name=names.get(s.step, s.step), agent_code=s.agent_code, status=s.status,
                     output=s.output, refs=s.refs or {}, prompt_version=s.prompt_version, model=s.model,
                     prompt_tokens=s.prompt_tokens, completion_tokens=s.completion_tokens, started_at=s.started_at,
                     finished_at=s.finished_at) for s in run.steps]
    return RunDetail(**_out(db, project, run), steps=steps)


def _run(db: Session, code: str, rid: int, user: User) -> tuple:
    project = project_for_member(db, code, user)
    run = svc.get_run(db, project, rid)
    if run is None:
        raise HTTPException(404, "运行记录不存在")
    return project, run


def _require_manager(db: Session, project: Project, user: User) -> None:
    require_manager(db, user, project, "只有项目经理能重跑或暂停交付链，项目成员只读", action="run.start")


@router.post("/{code}/runs", response_model=RunOut, status_code=202)
def start(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    project = project_for_member(db, code, user)
    _require_manager(db, project, user)
    try:
        run = svc.start(db, user, project)
    except svc.RunError as e:
        raise HTTPException(e.status, str(e)) from e
    return _out(db, project, run)


REGEN = "d3-regenerate"


@router.post("/{code}/runs/facts", response_model=RunOut, status_code=202)
def regenerate_facts(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """issue 2301（#2263-6）：项目经理重新生成只读的 D3（评审有“重要”项不能带着签，只能重新生成后重新评审）。"""
    project = project_for_member(db, code, user)
    _require_manager(db, project, user)
    run = svc.start_facts(db, user, project, trigger=REGEN, regenerate=True)
    if run is None:
        reason = svc.facts_skip(db, project, regenerate=True)
        raise HTTPException(409, svc.FACTS_SKIP_TEXT.get(reason, reason) or "现在不能重新生成")
    return _out(db, project, run)


class ChainStepOut(BaseModel):
    key: str
    number: int
    name: str
    agent: str
    agent_name: str
    output: str                  # 写入的交付件；空 = 产出存运行记录


@router.get("/{code}/chain", response_model=list[ChainStepOut])
def chain(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    project = project_for_member(db, code, user)
    try:
        chain_steps = svc.steps(db, project)
    except config.CatalogError as e:
        raise HTTPException(503, "服务产品配置有问题，交付链暂不可用") from e
    names = {a.code: a.name for a in db.scalars(select(Agent))}
    return [ChainStepOut(key=s.key, number=s.number, name=s.name, agent=s.agent,
                         agent_name=f"{names.get(s.agent, s.agent)} Agent", output=s.deliverable) for s in chain_steps]


@router.get("/{code}/runs", response_model=list[RunOut])
def list_runs(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    project = project_for_member(db, code, user)
    return [_out(db, project, r) for r in svc.list_runs(db, project)]


@router.get("/{code}/runs/{rid}", response_model=RunDetail)
def get_run(code: str, rid: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    project, run = _run(db, code, rid, user)
    return _detail(db, project, run)


@router.post("/{code}/runs/{rid}/cancel", response_model=RunOut)
def cancel(code: str, rid: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    project, run = _run(db, code, rid, user)
    _require_manager(db, project, user)
    try:
        run = svc.cancel(db, user, project, run)
    except svc.RunError as e:
        raise HTTPException(e.status, str(e)) from e
    return _out(db, project, run)
