"""六期 v3.5 5.15（#1585）：现场调研三条后端。要求业务角色；只有项目成员能看，非成员和别的项目的场次一律 404。

GET  /api/projects/{code}/research/sessions                          场次列表（状态、角标 要点待确认 N / 应收 N；legacy 旧访谈纪要只读）
POST /api/projects/{code}/research/legacy/{ev}/points                从旧纪要整理要点（F.12 第 3 条，一次性，只在调研段；#1769）
POST /api/projects/{code}/research/sessions                          建场次（kind interview / observe / tech）
GET  /api/projects/{code}/research/sessions/{mid}                    场次详情（条目、本场先确认、访谈标签集）
POST /api/projects/{code}/research/sessions/{mid}/start|end|cancel   开始 / 会上结束（待收尾）/ 取消
GET  /api/projects/{code}/research/sessions/{mid}/offline.xlsx       离线记录表（隐藏场次编号；只从回收页签统一导入，issue 1789）
GET  /api/projects/{code}/research/sessions/{mid}/pack               场次离线包 zip（提纲与观察表 Word + 离线记录表；严格保护不出，#2526）
POST /api/projects/{code}/research/sessions/{mid}/notes              速记（5 个访谈专用标签）
POST /api/projects/{code}/research/sessions/{mid}/items/{iid}/checkpoint   改挂点（checkpoint_by=user，rev 乐观锁；只给作者）
GET  /api/projects/{code}/research/sessions/{mid}/items/{iid}/history      速记版本历史（#1780，总成附录 F.4）
POST /api/projects/{code}/research/sessions/{mid}/items/{iid}/restore      速记恢复到此版（新建一版，不改历史）
POST /api/projects/{code}/research/sessions/{mid}/marks              题卡四键 / 观察项四态
GET  /api/projects/{code}/research/sessions/{mid}/brief              会前 ① 本部门问卷汇总切片：自评雷达对比、矛盾、不清楚、有证据缺资料、陪填题数（六期 A239）
GET  /api/projects/{code}/research/sessions/{mid}/ledger             回收台账按本场部门过滤（资料 + 自评包，六期 A239）
GET  /api/projects/{code}/research/sessions/{mid}/hints              会上 Agent 提示栏：≤3 条追问建议（经网关，只读；严格保护 409；#1786）
GET  /api/projects/{code}/research/sessions/{mid}/wrap               收尾一屏三块（不写）
POST /api/projects/{code}/research/sessions/{mid}/wrap               完成收尾（一个事务；要点整理入后台任务）
GET  /api/projects/{code}/research/points?session=&status=          收工确认视图（按检查点分组）
POST /api/projects/{code}/research/points/{pid}                      认 / 改 / 删 / 拆开 / 保留矛盾 / 以某方为准
POST /api/projects/{code}/research/points/confirm-all                全部认（只含高把握）
GET  /api/projects/{code}/research/points/{pid}/history              要点版本历史（#1780）
POST /api/projects/{code}/research/points/{pid}/restore              要点恢复到此版（新建一版，不改历史）
GET  /api/projects/{code}/research/matrix                            取证矩阵（五态格子、行状态、覆盖率与阈值）
GET  /api/projects/{code}/research/matrix/cell?checkpoint=&source=   格子抽屉（全部来源编号）
POST /api/projects/{code}/research/matrix/cell                       人改格子 / 恢复；整行放弃 / 转后补（写理由）
POST /api/projects/{code}/research/coverage-threshold                项目经理调取证覆盖率阈值（50%～100%）
GET  /api/projects/{code}/research/asks?status=                      追问清单（target_session 为空 = 书面追问表）
GET  /api/projects/{code}/research/asks/written.xlsx                  书面追问表（隐藏追问编号；回填后回收页签统一导入自动闭合，#1846）
GET  /api/projects/{code}/research/daily?day=                        今日进度摘要（程序出，不调模型）
GET  /api/projects/{code}/research/sessions/{mid}/cofill             陪填层（题目、已答、未答数；A240，5.13.4）
POST /api/projects/{code}/research/sessions/{mid}/cofill             陪填提交（进问卷汇总、“有证据”加应收、重算追问）
GET  /api/projects/{code}/research/tech/{mid}               技术验证记录表（E7，只深度交付；非技术验证场次 404）
POST /api/projects/{code}/research/tech/{mid}               记验证项（过 guard；遇 IP、口令只记“已查看，未记录”）
POST /api/projects/{code}/research/tech/{mid}/{iid}/correct 追加更正（原始记录只读，不走评审签字）
GET  /api/research/today                                             今日场次（我所在项目；驾驶舱与我的任务进调研助手）
规则见 app/project/research.py。
"""
from datetime import date
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import client_files, cofill
from ..project import dept_slice
from ..project import research as svc
from ..project import research_offline, research_written

router = APIRouter(prefix="/api/projects", tags=["research"], dependencies=[Depends(require_business)])
P = "/{code}/research"


class SessionIn(BaseModel):
    kind: str = Field(max_length=16)
    dept: str = Field(default="", max_length=64)
    role_layer: str = Field(default="", max_length=32)
    day: date | None = None
    lead: str = Field(default="", max_length=64)
    scribe: str = Field(default="", max_length=64)


class NoteIn(BaseModel):
    tag: str = Field(max_length=16)
    text: str = Field(default="", max_length=svc.MAX_TEXT)
    checkpoint: str = Field(default="", max_length=64)
    card_id: int | None = None
    lead_name: str = Field(default="", max_length=120)
    to_dept: str = Field(default="", max_length=64)


class AnchorIn(BaseModel):
    checkpoint: str = Field(max_length=64)
    rev: int | None = None


class RestoreIn(BaseModel):
    version: int = Field(ge=0)
    rev: int | None = None


class MarkIn(BaseModel):
    kind: Literal["card", "obs"]
    checkpoint: str = Field(default="", max_length=64)
    result: str = Field(default="", max_length=16)
    label: str = Field(default="", max_length=64)
    temp: bool = False          # #1867：会上临时加卡
    new_find: bool = False      # 临时卡不挂检查点时标“新发现”
    item_id: int | None = None  # 按卡编号标结果（新发现没有检查点）


class ReceivableIn(BaseModel):
    name: str = Field(max_length=200)
    due_on: date | None = None


class UnaskedIn(BaseModel):
    item_id: int
    drop: bool = False


class WrapIn(BaseModel):
    receivables: list[ReceivableIn] | None = Field(default=None, max_length=100)
    unasked: list[UnaskedIn] = Field(default_factory=list, max_length=100)
    elapsed_ms: int | None = Field(default=None, ge=0, le=3_600_000)   # F.11：打开收尾到完成的毫秒数，只进审计


class PointIn(BaseModel):
    action: str = Field(max_length=16)
    statement: str = Field(default="", max_length=svc.MAX_STATEMENT * 2)
    rev: int | None = None
    prefer: int | None = None
    reason: str = Field(default="", max_length=200)


class AllIn(BaseModel):
    session: int | None = None


class CellIn(BaseModel):
    checkpoint: str = Field(max_length=64)
    source: str = Field(max_length=80)
    state: str | None = Field(default=None, max_length=12)
    note: str = Field(default="", max_length=200)


class TechIn(BaseModel):
    checkpoint: str = Field(max_length=64)
    item: str = Field(max_length=64)
    method: str = Field(default="", max_length=32)
    record: str = Field(default="", max_length=500)
    status: str = Field(max_length=12)
    unrecorded: bool = False


class TechFixIn(BaseModel):
    record: str = Field(default="", max_length=500)
    status: str = Field(default="", max_length=12)
    unrecorded: bool = False
    reason: str = Field(max_length=64)


class TransferIn(BaseModel):
    dept: str = Field(min_length=1, max_length=64)
    note: str = Field(default="", max_length=200)


class ThresholdIn(BaseModel):
    value: float


@router.get(P + "/sessions")
def sessions(code: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    return {"sessions": svc.list_sessions(db, p), "status_names": svc.STATUS, "kinds": svc.session_kinds(db, p),
            "legacy": svc.legacy_notes(db, p)}


@router.post(P + "/legacy/{ev}/points", status_code=202)
def legacy_points(code: str, ev: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    return {"session": svc.session_out(db, p, svc.legacy_points(db, user, p, ev[:16]))}


@router.post(P + "/sessions", status_code=201)
def create(code: str, body: SessionIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    m = svc.create_session(db, user, p, body.kind, body.dept, body.role_layer, body.day, body.lead, body.scribe)
    return svc.session_out(db, p, m, detail=True)


@router.get(P + "/sessions/{mid}")
def session(code: str, mid: int, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    return svc.session_out(db, p, svc.get_session(db, p, mid), detail=True)


@router.get(P + "/sessions/{mid}/offline.xlsx")
def offline_xlsx(code: str, mid: int, user: User = Depends(current_user), db: Session = Depends(get_db)) -> Response:
    """issue 1789：场次离线记录表（带隐藏场次编号）；导入只在回收页签统一导入。"""
    p = project_for_member(db, code, user)
    name, data = research_offline.export(db, user, p, svc.get_session(db, p, mid))
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={**client_files.register(db, user, p, "session_offline", data, mid), "Content-Disposition": f"attachment; filename=\"offline.xlsx\"; filename*=UTF-8''{quote(name)}"})


@router.get(P + "/sessions/{mid}/pack")
def session_pack(code: str, mid: int, user: User = Depends(current_user), db: Session = Depends(get_db)) -> Response:
    """issue 2526（总成 5.13.3 会前 ④）：按场次导出离线包 zip（提纲与观察表 Word + 离线记录表 Excel），导出即外发登记。"""
    p = project_for_member(db, code, user)
    name, data = research_offline.session_pack(db, user, p, svc.get_session(db, p, mid))
    return Response(data, media_type="application/zip",
                    headers={**client_files.register(db, user, p, "session_pack", data, mid),
                             "Content-Disposition": f"attachment; filename=\"pack.zip\"; filename*=UTF-8''{quote(name)}"})


@router.get(P + "/sessions/{mid}/brief")
def session_brief(code: str, mid: int, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    return dept_slice.brief(db, project_for_member(db, code, user), mid)


@router.get(P + "/sessions/{mid}/ledger")
def session_ledger(code: str, mid: int, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    return dept_slice.ledger(db, project_for_member(db, code, user), mid)


@router.get(P + "/sessions/{mid}/hints")
def session_hints(code: str, mid: int, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    return svc.agent_hints(db, user, p, svc.get_session(db, p, mid))


@router.post(P + "/sessions/{mid}/notes", status_code=201)
def note(code: str, mid: int, body: NoteIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    i = svc.add_note(db, user, p, svc.get_session(db, p, mid), body.tag, body.text, body.checkpoint, body.card_id,
                     body.lead_name, body.to_dept)
    return svc.item_out(i)


@router.post(P + "/sessions/{mid}/items/{iid}/checkpoint")
def anchor(code: str, mid: int, iid: int, body: AnchorIn, user: User = Depends(current_user),
           db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    return svc.item_out(svc.set_checkpoint(db, user, p, svc.get_session(db, p, mid), iid, body.checkpoint, body.rev))


@router.get(P + "/sessions/{mid}/items/{iid}/history")
def note_history(code: str, mid: int, iid: int, user: User = Depends(current_user),
                 db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    return {"versions": svc.note_history(db, svc.get_session(db, p, mid), iid)}


@router.post(P + "/sessions/{mid}/items/{iid}/restore")
def note_restore(code: str, mid: int, iid: int, body: RestoreIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    return svc.item_out(svc.restore_note(db, user, p, svc.get_session(db, p, mid), iid, body.version, body.rev))


@router.post(P + "/sessions/{mid}/marks")
def marks(code: str, mid: int, body: MarkIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    return svc.item_out(svc.mark(db, user, p, svc.get_session(db, p, mid), body.kind, body.checkpoint, body.result, body.label,
                                 temp=body.temp, new_find=body.new_find, item_id=body.item_id))


@router.get(P + "/sessions/{mid}/wrap")
def wrap_view(code: str, mid: int, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    return svc.wrap_preview(db, p, svc.get_session(db, p, mid))


@router.post(P + "/sessions/{mid}/wrap")
def wrap(code: str, mid: int, body: WrapIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    recv = [r.model_dump() for r in body.receivables] if body.receivables is not None else None
    return svc.wrap_commit(db, user, p, svc.get_session(db, p, mid), recv, [u.model_dump() for u in body.unasked],
                            body.elapsed_ms)


@router.get(P + "/points")
def points(code: str, session: int | None = None, status: str = Query(default="", max_length=12),
           user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    return svc.list_points(db, p, session, status)


@router.post(P + "/points/confirm-all")
def confirm_all(code: str, body: AllIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    return {"confirmed": svc.confirm_all(db, user, p, body.session)}


@router.get(P + "/points/{pid}/history")
def point_history(code: str, pid: int, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    return {"versions": svc.point_history(db, p, pid)}


@router.post(P + "/points/{pid}/restore")
def point_restore(code: str, pid: int, body: RestoreIn, user: User = Depends(current_user),
                  db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    return svc.point_out(svc.restore_point(db, user, p, pid, body.version, body.rev))


@router.post(P + "/points/{pid}")
def point(code: str, pid: int, body: PointIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    return svc.point_out(svc.act_point(db, user, p, pid, body.action, body.statement, body.rev, body.prefer, body.reason))


@router.get(P + "/matrix")
def matrix(code: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    return svc.matrix(db, p)


@router.get(P + "/matrix/cell")
def cell(code: str, checkpoint: str = Query(max_length=64), source: str = Query(max_length=80),
         user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    return svc.cell_sources(db, p, checkpoint, source)


@router.post(P + "/matrix/cell")
def set_cell(code: str, body: CellIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    return svc.set_cell(db, user, p, body.checkpoint, body.source, body.state, body.note)


@router.post(P + "/coverage-threshold")
def threshold(code: str, body: ThresholdIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    return {"threshold": svc.set_coverage_min(db, user, p, body.value)}


@router.get(P + "/asks")
def asks(code: str, status: str = Query(default="open", max_length=12), user: User = Depends(current_user),
         db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    out: dict = {"asks": svc.list_asks(db, p, status)}
    if status == "open":                      # issue 1811：追问清单“已闭合 N”与 ?status=done 同源
        out["done"] = len(svc.list_asks(db, p, "done"))
    return out


@router.get(P + "/asks/written.xlsx")
def written_xlsx(code: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> Response:
    """#1846：书面追问表（没有后续场次的未闭合追问，带隐藏追问编号）；导入只在回收页签统一导入。"""
    p = project_for_member(db, code, user)
    name, data = research_written.export(db, user, p)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={**client_files.register(db, user, p, "written_asks", data), "Content-Disposition": f"attachment; filename=\"written.xlsx\"; filename*=UTF-8''{quote(name)}"})


@router.post(P + "/asks/{aid}/transfer")
def ask_transfer(code: str, aid: int, body: TransferIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)) -> dict:
    """issue 1687：未闭合追问转交其他部门（原条闭合，对新部门生成追问）。"""
    p = project_for_member(db, code, user)
    return {"ask": svc.transfer_ask(db, user, p, aid, body.dept, body.note)}


@router.get(P + "/daily")
def daily(code: str, day: date | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    return svc.daily_summary(db, p, day or svc.bj_today())


class CofillAnswerIn(BaseModel):
    qid: str = Field(max_length=32)
    value: str = Field(max_length=8)
    evidence: bool = False


class CofillIn(BaseModel):
    answers: list[CofillAnswerIn] = Field(max_length=cofill.MAX_ANSWERS)


@router.get(P + "/sessions/{mid}/cofill")
def cofill_view(code: str, mid: int, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    return cofill.view(db, p, svc.get_session(db, p, mid))


@router.post(P + "/sessions/{mid}/cofill")
def cofill_submit(code: str, mid: int, body: CofillIn, user: User = Depends(current_user),
                  db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    return cofill.submit(db, user, p, svc.get_session(db, p, mid), [a.model_dump() for a in body.answers])

@router.get(P + "/weekly")
def weekly(code: str, day: date | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """issue 1530：调研周报（定制里开，默认关）；本周进展由每日进度摘要汇总，程序出、不调模型。"""
    from ..project import customizations
    p = project_for_member(db, code, user)
    if customizations.research_weekly(db, p) is None:
        return {"on": False}
    return {"on": True, **svc.weekly_summary(db, p, day or svc.bj_today())}


# 放在最后：/{step} 不能挡住 notes、marks、wrap 等固定路径
@router.post(P + "/sessions/{mid}/{step}")
def step(code: str, mid: int, step: Literal["start", "end", "cancel"], user: User = Depends(current_user),
         db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    m = svc.get_session(db, p, mid)
    {"start": svc.start, "end": svc.end, "cancel": svc.cancel}[step](db, user, p, m)
    return svc.session_out(db, p, m, detail=True)


@router.get(P + "/tech/{mid}")
def tech_table(code: str, mid: int, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    return svc.tech_table(db, p, svc.get_session(db, p, mid))


@router.post(P + "/tech/{mid}", status_code=201)
def tech_record(code: str, mid: int, body: TechIn, user: User = Depends(current_user),
                db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    i = svc.tech_record(db, user, p, svc.get_session(db, p, mid), body.checkpoint, body.item, body.method, body.record,
                        body.status, body.unrecorded)
    return svc.item_out(i)


@router.post(P + "/tech/{mid}/{iid}/correct", status_code=201)
def tech_correct(code: str, mid: int, iid: int, body: TechFixIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)) -> dict:
    p = project_for_member(db, code, user)
    i = svc.tech_correct(db, user, p, svc.get_session(db, p, mid), iid, body.record, body.status, body.unrecorded,
                         body.reason)
    return svc.item_out(i)


today_router = APIRouter(prefix="/api/research", tags=["research"], dependencies=[Depends(require_business)])


@today_router.get("/today")
def today(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    return {"day": svc.bj_today().isoformat(), "items": svc.today_sessions(db, user)}
