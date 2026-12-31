"""四期 E2①：调研助手平台侧接口。要求业务角色；只有项目成员能看能写，非成员一律 404。

GET  /api/projects/{code}/survey/questions                 按项目画像选出的题目
GET  /api/projects/{code}/survey/packs                     调研包清单（不含题面）
POST /api/projects/{code}/survey/packs/{pack}/results      导入回传：封闭题转待确认事实，矛盾标出；不过检查整批 422
GET  /api/projects/{code}/survey/packs/{pack}/client.xlsx  交给客户的问卷 Excel（封面、进度页、分领域、下拉、隐藏编号；六期 A107）
GET  /api/projects/{code}/survey/materials/client.xlsx     交给客户的资料清单 Excel（同一版式；六期 A107）
GET  /api/projects/{code}/survey/facts                     事实确认单（含开放题回答）
POST /api/projects/{code}/survey/facts/{id}/confirm        确认一条事实（只记确认人角色）
GET  /api/projects/{code}/survey/pool                      答案池：按题号汇聚，带来源渠道、可信度、题状态（四期 E3①）
GET  /api/projects/{code}/survey/spot-checks               自动确认的抽检队列
POST /api/projects/{code}/survey/facts/{id}/spot-check     抽检结论（通过 / 不通过退回人工）
POST /api/projects/{code}/survey/selfeval                    生成客户自评包（加密离线网页 + 邮件正文；口令只返回这一次）（四期 E3②）
GET  /api/projects/{code}/survey/selfeval                    客户自评包清单（状态、截止日、提醒阶段）
POST /api/projects/{code}/survey/selfeval/{s}/sent           记发出时间
GET  /api/projects/{code}/survey/selfeval/{s}/template.xlsx  Excel 模板（兜底）
POST /api/projects/{code}/survey/selfeval/{s}/import         导入浏览器本机解密后的答卷 → 答案池（客户自评）
POST /api/projects/{code}/survey/selfeval/{s}/import-xlsx    导入 Excel 答卷（文件不保存）
DELETE /api/projects/{code}/survey/selfeval/{s}/import       撤销本次导入
GET  /api/projects/{code}/survey/agenda                    现场议程：按受访角色分快速确认 / 议程 / 补问，补资料请求，转人工（四期 E3③）
GET  /api/projects/{code}/survey/interview-plan          访谈提纲：一角色一卡，?extra=启动会新增角色（按相近模板派生）（六期 A106）
POST /api/projects/{code}/survey/interview-plan/schedule 访谈日程自动排：受访名单 × 现场窗口 × 不可用时段 × 先管理后执行（不落库，六期 A106）
GET  /api/projects/{code}/survey/interview-plan/inputs   排日程入参：取自最近一次已确认的启动会回流（A103）
GET  /api/projects/{code}/survey/interview-plan/saved    已保存的日程（未保存为 null）
PUT  /api/projects/{code}/survey/interview-plan/saved    保存拖动后的日程，与自动排基线的改动计数记 B73 候选
POST /api/projects/{code}/survey/interview-plan/saved/send     一键发客户接口人确认
POST /api/projects/{code}/survey/interview-plan/saved/confirm  登记客户已确认（可带客户调整后的日程），回填主计划
GET  /api/projects/{code}/survey/interview-plan/plan-entries   回填主计划的访谈场次（客户确认后才有）
GET  /api/projects/{code}/survey/interview-plan/export   导出访谈计划与提纲 Word（按角色分节）
GET  /api/projects/{code}/survey/interview-plan/saved/download?fmt=docx|xlsx  下载给客户确认的日程（只含时间、部门、议题、参与角色），自动外发登记（issue 1825）
GET  /api/projects/{code}/survey/d2                      D2 调研包页：状态、现在要你做、生成依据、发布后收窄的现场访谈（五期 A58）
PUT  /api/projects/{code}/survey/d2/basis                D2 生成依据（重点深挖、不访谈范围、受访人）；D2 未签署时立即重新生成
GET  /api/projects/{code}/survey/d2/pack                 已发布 D2 的调研包（现场填答用；D2 未签署 409；生成调研包只由平台内部调用，不对外，五期 A59）
GET  /api/projects/{code}/d3/client-confirm               D3 事实清单客户确认：本轮状态、逐条客户意见与处理（六期 A111）
GET  /api/projects/{code}/d3/client-confirm/export.xlsx   导出客户确认版 Excel（只含事实与证据编号；没有进行中的轮次就开一轮）
POST /api/projects/{code}/d3/client-confirm/import        导入客户反馈 Excel（multipart：file，按隐藏编号对上，文件不保存）
POST /api/projects/{code}/d3/client-confirm/items/{id}    逐条处理异议：evidence 补证 / change 修改（带 value）/ accept 认可
题库只经命令行 survey-import 导入。规则见 app/project/survey.py。
"""
from datetime import date, datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core import audit
from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..models.survey import SurveyAnswer
from ..models.survey import SelfEvalPack
from ..project import client_excel
from ..project import client_files
from ..project import selfeval as se
from ..project import agenda as agenda_svc
from ..project import d2pack
from ..project import d3_confirm as d3c
from ..project import interview_plan as iplan
from ..project.node_names import file_label
from ..project import onsite
from ..project import research
from ..project import survey as svc

router = APIRouter(prefix="/api/projects", tags=["survey"], dependencies=[Depends(require_business)])


class QuestionOut(BaseModel):
    qid: str
    control: str
    kind: str
    text: str
    options: list[dict]


class PackOut(BaseModel):
    code: str
    pack_hash: str
    tier: str
    questions: int
    created_by: str
    created_at: datetime
    returned: int


class AnswerIn(BaseModel):
    qid: str = Field(max_length=32)
    value: str = Field(default="", max_length=16)
    text: str = Field(default="", max_length=4000)
    source: str = Field(default="", max_length=16)   # 空 = 渠道默认来源；现场题卡可写 evidence（现场证据）


class ResponseIn(BaseModel):
    respondent_role: str = Field(max_length=64)
    answers: list[AnswerIn] = Field(max_length=500)


class ResultsIn(BaseModel):
    pack_hash: str = Field(max_length=64)
    channel: str = Field(default="onsite", max_length=16)
    responses: list[ResponseIn] = Field(max_length=svc.MAX_RESPONSES)


class ResultsOut(BaseModel):
    facts: int
    unclear: int
    open: int
    conflicts: int
    auto_confirmed: int
    requests: int = 0       # 证据不足、列进补资料请求的题数（E3③ 自动分流）
    to_manual: int = 0      # 转人工（发确认卡）的题数


class FactOut(BaseModel):
    id: int
    qid: str
    control: str
    kind: str
    respondent_role: str
    value: str
    label: str
    text: str
    fact_status: str
    conflict: bool
    confirmed_role: str
    confirmed_at: datetime | None
    channel: str
    source: str
    credibility: int
    spot_check: str
    domain: str = ""   # 六期 #1180：题的控制域，事实清单工作台按它分大纲
    options: list[dict] = []   # 六期 #1186：本题选项 [{key, label}]，改事实时选
    report: list[str] = []     # 六期 #1186：被差距分析报告引用的章（如“2 发现表”），空 = 未被引用


class ConfirmIn(BaseModel):
    confirmed_role: str = Field(max_length=64)


class PoolOut(BaseModel):
    qid: str
    control: str
    key_control: bool
    status: str
    value: str
    answers: list[FactOut]


class ReviseIn(BaseModel):
    value: str = Field(max_length=16)
    confirmed_role: str = Field(max_length=64)


class SpotIn(BaseModel):
    passed: bool


def _fact(db: Session, a: SurveyAnswer, cited: set[str] | None = None) -> FactOut:
    label, domain, options = svc.option_label_domain(db, a.qid, a.value)
    return FactOut(id=a.id, qid=a.qid, control=a.control, kind=a.kind, respondent_role=a.respondent_role,
                   value=a.value, label=label, text=a.text, domain=domain, options=options,
                   report=svc.report_refs(a.control, cited or set()),
                   fact_status=a.fact_status, conflict=a.conflict, confirmed_role=a.confirmed_role,
                   confirmed_at=a.confirmed_at, channel=a.channel, source=a.source,
                   credibility=svc.CREDIBILITY.get(a.source, 0), spot_check=a.spot_check)


def _raise(e: svc.SurveyError):
    raise HTTPException(e.status, e.detail) from e


@router.get("/{code}/survey/questions", response_model=list[QuestionOut])
def questions(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    return [QuestionOut(**{"options": [], **svc.question_json(q, p.industry)})
            for q in svc.select_questions(db, p)]


# 五期 A59：不再对外提供“生成调研包”；调研包只在 D2 生成时由平台内部生成（app/project/d2pack.py），
# 现场填答取已发布 D2 的那一包（GET survey/d2/pack）。


@router.get("/{code}/survey/packs", response_model=list[PackOut])
def list_packs(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    return [PackOut(code=k.code, pack_hash=k.pack_hash, tier=k.tier, questions=len(k.qids), created_by=k.created_by,
                    created_at=k.created_at, returned=k.returned) for k in svc.list_packs(db, p)]


def _xlsx_response(name: str, data: bytes, reg: dict[str, str]) -> Response:
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={**reg, "Content-Disposition": f"attachment; filename=\"client.xlsx\"; filename*=UTF-8''{quote(name)}"})


@router.get("/{code}/survey/packs/{pack}/client.xlsx")
def client_questionnaire(code: str, pack: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """六期 A107：交给客户的问卷 Excel；导回由 A108 用 client_excel.read_back 按隐藏编号对上。"""
    p = project_for_member(db, code, user)
    try:
        name, data = client_excel.export_questionnaire(db, user, p, pack)
        return _xlsx_response(name, data, client_files.register(db, user, p, "questionnaire", data, pack))
    except svc.SurveyError as e:
        _raise(e)


@router.get("/{code}/survey/materials/client.xlsx")
def client_materials(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    try:
        name, data = client_excel.export_materials(db, user, p)
        return _xlsx_response(name, data, client_files.register(db, user, p, "materials", data))
    except svc.SurveyError as e:
        _raise(e)


@router.post("/{code}/survey/packs/{pack}/results", response_model=ResultsOut, status_code=201)
def import_results(code: str, pack: str, body: ResultsIn, db: Session = Depends(get_db),
                   user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    responses = [svc.ResponseIn(r.respondent_role, [svc.AnswerIn(a.qid, a.value, a.text, a.source)
                                                    for a in r.answers]) for r in body.responses]
    try:
        return svc.import_results(db, user, p, pack, body.pack_hash, responses, body.channel)
    except svc.SurveyError as e:
        _raise(e)


@router.get("/{code}/survey/facts", response_model=list[FactOut])
def facts(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    cited = svc.cited_controls(db, p)
    return [_fact(db, a, cited) for a in svc.list_answers(db, p)]


@router.post("/{code}/survey/facts/{answer_id}/revise", response_model=FactOut)
def revise(code: str, answer_id: int, body: ReviseIn, db: Session = Depends(get_db),
           user: User = Depends(current_user)):
    """六期 #1186：事实清单工作台改事实（回写并重算报告受影响段落）。"""
    p = project_for_member(db, code, user)
    a = svc.get_answer(db, p, answer_id)
    if a is None:
        raise HTTPException(404, "事实不存在")
    try:
        return _fact(db, svc.revise_fact(db, user, p, a, body.value, body.confirmed_role), svc.cited_controls(db, p))
    except svc.SurveyError as e:
        _raise(e)


@router.post("/{code}/survey/facts/{answer_id}/confirm", response_model=FactOut)
def confirm(code: str, answer_id: int, body: ConfirmIn, db: Session = Depends(get_db),
            user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    a = svc.get_answer(db, p, answer_id)
    if a is None:
        raise HTTPException(404, "事实不存在")
    try:
        return _fact(db, svc.confirm_fact(db, user, p, a, body.confirmed_role))
    except svc.SurveyError as e:
        _raise(e)


@router.get("/{code}/survey/pool", response_model=list[PoolOut])
def answer_pool(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    return [PoolOut(**{**q, "answers": [_fact(db, a) for a in q["answers"]]}) for q in svc.pool(db, p)]


@router.get("/{code}/survey/spot-checks", response_model=list[FactOut])
def spot_checks(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    return [_fact(db, a) for a in svc.spot_queue(db, p)]


@router.post("/{code}/survey/facts/{answer_id}/spot-check", response_model=FactOut)
def spot_check(code: str, answer_id: int, body: SpotIn, db: Session = Depends(get_db),
               user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    a = svc.get_answer(db, p, answer_id)
    if a is None:
        raise HTTPException(404, "事实不存在")
    try:
        return _fact(db, svc.spot_verdict(db, user, p, a, body.passed))
    except svc.SurveyError as e:
        _raise(e)


@router.post("/{code}/survey/facts/{answer_id}/need-evidence", response_model=FactOut)
def need_evidence(code: str, answer_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """五期 A60：D3 页事实确认，标“待补证”。"""
    p = project_for_member(db, code, user)
    a = svc.get_answer(db, p, answer_id)
    if a is None:
        raise HTTPException(404, "事实不存在")
    try:
        return _fact(db, svc.need_evidence(db, user, p, a))
    except svc.SurveyError as e:
        _raise(e)


# ---------- 四期 E3②：客户自评包 ----------

class SelfEvalIn(BaseModel):
    pack: str = Field(max_length=16)
    respondent_role: str = Field(max_length=64)
    due_date: date


class SelfEvalCreated(BaseModel):
    code: str
    version: int
    pack_hash: str
    due_date: date
    password: str          # 只在这里返回一次，平台不保存
    html: str
    filename: str
    mail_text: str


class SelfEvalOut(BaseModel):
    code: str
    pack: str
    version: int
    respondent_role: str
    questions: int
    due_date: date
    status: str
    sent_at: datetime | None
    remind_stage: int
    imported_at: datetime | None
    answers: int
    created_by: str
    created_at: datetime


class SelfAnswerIn(BaseModel):
    qid: str = Field(max_length=32)
    value: str = Field(default="", max_length=16)
    note: str = Field(default="", max_length=500)


class SelfImportIn(BaseModel):
    version: int
    pack_hash: str = Field(max_length=64)
    answers: list[SelfAnswerIn] = Field(max_length=500)
    confirm: bool = False


class SelfImportOut(ResultsOut):
    unanswered: int
    mismatch: int
    extras: list[dict]


def _se_out(db: Session, sp: SelfEvalPack) -> SelfEvalOut:
    pack = db.get(svc.SurveyPack, sp.pack_id)
    return SelfEvalOut(code=sp.code, pack=pack.code if pack else "", version=sp.version,
                       respondent_role=sp.respondent_role, questions=len(sp.qids), due_date=sp.due_date,
                       status=sp.status, sent_at=sp.sent_at, remind_stage=sp.remind_stage,
                       imported_at=sp.imported_at, answers=len(sp.answer_ids or []), created_by=sp.created_by,
                       created_at=sp.created_at)


@router.post("/{code}/survey/selfeval", response_model=SelfEvalCreated, status_code=201)
def create_selfeval(code: str, body: SelfEvalIn, response: Response, db: Session = Depends(get_db),
                    user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    response.headers["Cache-Control"] = "no-store"          # 口令只出现一次，不留缓存
    try:
        return se.generate(db, user, p, body.pack, body.respondent_role, body.due_date)
    except svc.SurveyError as e:
        _raise(e)


@router.get("/{code}/survey/selfeval", response_model=list[SelfEvalOut])
def list_selfeval(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    return [_se_out(db, sp) for sp in se.list_packs(db, p)]


@router.post("/{code}/survey/selfeval/{s}/sent", response_model=SelfEvalOut)
def selfeval_sent(code: str, s: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    try:
        return _se_out(db, se.mark_sent(db, user, p, se.get(db, p, s)))
    except svc.SurveyError as e:
        _raise(e)


@router.post("/{code}/survey/selfeval/dispatch-all")
def selfeval_dispatch_all(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """issue 1802 一键发放（全部部门）：只项目经理；返回各部门 Excel 的 zip。"""
    p = project_for_member(db, code, user)
    if not research._is_pm(db, p, user):
        raise HTTPException(403, "一键发放只由项目经理操作")
    try:
        name, data = se.dispatch_all(db, user, p)
    except svc.SurveyError as e:
        _raise(e)
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f"attachment; filename=\"dispatch.zip\"; filename*=UTF-8''{quote(name)}"})


@router.post("/{code}/survey/selfeval/{s}/dispatch")
def selfeval_dispatch(code: str, s: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """issue 1802 导出 Excel（某部门）：下载并记“已发出”，回收台账算应收。"""
    p = project_for_member(db, code, user)
    try:
        sp = se.get(db, p, s)
        name, data = se.dispatch(db, user, p, sp)
        return _xlsx_response(name, data, client_files.register(db, user, p, "questionnaire", data, sp.code))
    except svc.SurveyError as e:
        _raise(e)


@router.get("/{code}/survey/selfeval/{s}/template.xlsx")
def selfeval_template(code: str, s: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    try:
        sp = se.get(db, p, s)
    except svc.SurveyError as e:
        _raise(e)
    name = f"{p.code}-{sp.code}-v{sp.version}-客户自评.xlsx"
    return Response(se.template_xlsx(db, p, sp),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename=\"{p.code}-{sp.code}.xlsx\"; "
                                                    f"filename*=UTF-8''{quote(name)}"})


@router.post("/{code}/survey/selfeval/{s}/import", response_model=SelfImportOut, status_code=201)
def selfeval_import(code: str, s: str, body: SelfImportIn, db: Session = Depends(get_db),
                    user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    try:
        sp = se.get(db, p, s)
        answers = [se.Answer(a.qid, a.value, a.note) for a in body.answers]
        return se.import_answers(db, user, p, sp, body.version, body.pack_hash, answers, [], body.confirm)
    except svc.SurveyError as e:
        _raise(e)


@router.post("/{code}/survey/selfeval/{s}/import-xlsx", response_model=SelfImportOut, status_code=201)
async def selfeval_import_xlsx(code: str, s: str, file: UploadFile | None = File(None), confirm: bool = Form(False),
                               db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = project_for_member(db, code, user)          # 先判成员（非成员 404），再看文件
    try:
        sp = se.get(db, p, s)
        if file is None:
            raise svc.SurveyError(422, "请选择 Excel 答卷文件")
        data = await file.read(se.XLSX_MAX + 1)
        version, given_hash, answers, extras = se.from_xlsx(db, sp, se.read_xlsx(data))
        return se.import_answers(db, user, p, sp, version, given_hash, answers, extras, confirm, via="xlsx")
    except svc.SurveyError as e:
        _raise(e)


@router.delete("/{code}/survey/selfeval/{s}/import")
def selfeval_undo(code: str, s: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return se.undo_import(db, user, p, se.get(db, p, s))
    except svc.SurveyError as e:
        _raise(e)
@router.get("/{code}/survey/agenda")
def survey_agenda(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return agenda_svc.build(db, p)



# ---------- 六期 A106：访谈提纲（一角色一卡）与日程自动排（规则见 app/project/interview_plan.py）----------
class PersonIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    role: str = Field(min_length=1, max_length=40)


class WindowIn(BaseModel):
    start: date
    end: date


class RangeIn(BaseModel):
    start: date
    end: date | None = None


class UnavailIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    date: date


class ScheduleIn(BaseModel):
    people: list[PersonIn] = Field(max_length=200)
    window: WindowIn
    blackout: list[RangeIn] = Field(default_factory=list, max_length=100)
    unavailable: list[UnavailIn] = Field(default_factory=list, max_length=500)


@router.get("/{code}/survey/interview-plan")
def interview_outline(code: str, extra: list[str] = Query(default_factory=list, max_length=30),
                      db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return iplan.outline(db, p, [e[:40] for e in extra])


@router.post("/{code}/survey/interview-plan/schedule")
def interview_schedule(code: str, body: ScheduleIn, db: Session = Depends(get_db),
                       user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        out = iplan.schedule_for(p, body.model_dump(mode="json"))
    except iplan.PlanError as e:
        raise HTTPException(422, str(e)) from e
    audit.record(db, actor=user.username, action="survey.interview_schedule", result="ok", project_code=p.code,
                 **out["counts"])      # 只记人数、场数，不记姓名
    return out

class SessionIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    role: str = Field(min_length=1, max_length=40)
    date: date
    start: str = Field(max_length=5)
    end: str = Field(max_length=5)


class SaveIn(BaseModel):
    sessions: list[SessionIn] = Field(max_length=iplan.MAX_SESSIONS)
    auto: list[SessionIn] | None = Field(default=None, max_length=iplan.MAX_SESSIONS)
    base_rev: int | None = None        # A199


class ConfirmIn(BaseModel):
    sessions: list[SessionIn] | None = Field(default=None, max_length=iplan.MAX_SESSIONS)


def _flow(fn, *args) -> dict:
    try:
        return fn(*args)
    except iplan.PlanError as e:
        raise HTTPException(422, str(e)) from e
    except iplan.FlowError as e:
        raise HTTPException(e.status, e.detail) from e


@router.get("/{code}/survey/interview-plan/inputs")
def interview_inputs(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return iplan.inputs_from_meeting(db, project_for_member(db, code, user))


@router.get("/{code}/survey/interview-plan/saved")
def interview_saved(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict | None:
    p = project_for_member(db, code, user)
    return _with_review(db, p, iplan.saved_out(iplan.get_saved(db, p)))


def _with_review(db: Session, p, out: dict | None) -> dict | None:
    """#1297：日程带场次覆盖检查，覆盖够的自动通过，只把覆盖不足的场次列给人。"""
    if out is not None:
        out["review"] = iplan.review_saved(db, p, iplan.get_saved(db, p))
    return out


@router.put("/{code}/survey/interview-plan/saved")
def interview_save(code: str, body: SaveIn, db: Session = Depends(get_db),
                   user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    data = body.model_dump(mode="json")
    return _with_review(db, p, _flow(iplan.save, db, user, p, data["sessions"], data["auto"], data["base_rev"]))


@router.post("/{code}/survey/interview-plan/saved/send")
def interview_send(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _with_review(db, p, _flow(iplan.send, db, user, p))


@router.post("/{code}/survey/interview-plan/saved/confirm")
def interview_confirm(code: str, body: ConfirmIn, db: Session = Depends(get_db),
                      user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _with_review(db, p, _flow(iplan.confirm, db, user, p, body.model_dump(mode="json")["sessions"]))


@router.get("/{code}/survey/interview-plan/plan-entries")
def interview_plan_entries(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return {"entries": iplan.plan_entries(db, project_for_member(db, code, user))}


@router.get("/{code}/survey/interview-plan/export")
def interview_export(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> Response:
    from ..project.export import ExportError

    p = project_for_member(db, code, user)
    try:
        data, name = iplan.export_docx(db, user, p)
    except ExportError as e:
        raise HTTPException(e.status, e.detail) from e
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={**client_files.register(db, user, p, "interview", data),
                             "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


@router.get("/{code}/survey/interview-plan/saved/download")
def interview_download(code: str, fmt: str = Query("docx", max_length=8), db: Session = Depends(get_db),
                       user: User = Depends(current_user)) -> Response:
    """issue 1825（总成 5.13.2）：日程“导出给客户确认”= 下载 + 外发登记（client_file.export，只记大小与哈希）。"""
    from ..project.export import ExportError

    p = project_for_member(db, code, user)
    try:
        data, name = _flow(iplan.download_schedule, db, user, p, fmt)
    except ExportError as e:
        raise HTTPException(e.status, e.detail) from e
    media = ("application/vnd.openxmlformats-officedocument.wordprocessingml.document" if fmt == "docx"
             else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    return Response(data, media_type=media,
                    headers={**client_files.register(db, user, p, "schedule", data, iplan.get_saved(db, p).rev or 0),
                             "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


# ---------- 六期 A109：现场访谈与观察（规则见 app/project/onsite.py）----------

class OnsiteTodayIn(ScheduleIn):
    day: date


class OnsiteMaskIn(BaseModel):
    text: str = Field(max_length=onsite.MAX_NOTE)


class OnsitePickIn(BaseModel):
    qid: str = Field(max_length=32)
    pick: str = Field(max_length=16)
    note: str = Field("", max_length=onsite.MAX_NOTE)
    conflict: bool = False


class OnsiteObsIn(BaseModel):
    qid: str = Field("", max_length=32)
    text: str = Field(max_length=onsite.MAX_NOTE)


class OnsiteFinishIn(BaseModel):
    role: str = Field(max_length=40)
    day: date
    picks: list[OnsitePickIn] = Field(max_length=onsite.MAX_ITEMS)
    observations: list[OnsiteObsIn] = Field(default_factory=list, max_length=onsite.MAX_ITEMS)
    extra: str = Field("", max_length=onsite.MAX_NOTE)


class OnsiteLockIn(BaseModel):
    role: str = Field(max_length=40)
    day: date
    resume: bool = False


def _onsite_call(fn):
    try:
        return fn()
    except onsite.OnsiteError as e:
        raise HTTPException(e.status, e.detail) from e
    except iplan.PlanError as e:
        raise HTTPException(422, str(e)) from e


@router.post("/{code}/survey/onsite/today")
def onsite_today(code: str, body: OnsiteTodayIn, db: Session = Depends(get_db),
                 user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _onsite_call(lambda: onsite.today(db, p, body.model_dump(mode="json", exclude={"day"}), body.day))


@router.get("/{code}/survey/onsite")
def onsite_view(code: str, role: str = Query(min_length=1, max_length=40), db: Session = Depends(get_db),
                user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _onsite_call(lambda: onsite.view(db, p, role.strip()))


@router.get("/{code}/survey/onsite/observe-guide")
def onsite_observe_guide(code: str, role: str = Query("", max_length=40), db: Session = Depends(get_db),
                         user: User = Depends(current_user)) -> dict:
    """观察要点抽屉（issue 1687）：按场次列完整要点与知识条目。"""
    p = project_for_member(db, code, user)
    return _onsite_call(lambda: onsite.observe_guide(db, p, role.strip()))


@router.post("/{code}/survey/onsite/mask")
def onsite_mask(code: str, body: OnsiteMaskIn, db: Session = Depends(get_db),
                user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _onsite_call(lambda: onsite.mask(db, user, p, body.text))


@router.post("/{code}/survey/onsite/lock")
def onsite_lock(code: str, body: OnsiteLockIn, db: Session = Depends(get_db),
                user: User = Depends(current_user)) -> dict:
    """#1090 C11 访谈记录锁：取锁兼心跳；resume=离线自动保存后重新上线（以后上线者为准并提示合并）。"""
    p = project_for_member(db, code, user)
    return _onsite_call(lambda: onsite.lock(db, user, p, body.role, body.day, body.resume))


@router.delete("/{code}/survey/onsite/lock", status_code=204)
def onsite_unlock(code: str, role: str = Query(min_length=1, max_length=40), day: date = Query(),
                  db: Session = Depends(get_db), user: User = Depends(current_user)) -> None:
    p = project_for_member(db, code, user)
    onsite.unlock(user, p, role, day)


@router.post("/{code}/survey/onsite/finish", status_code=201)
def onsite_finish(code: str, body: OnsiteFinishIn, db: Session = Depends(get_db),
                  user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _onsite_call(lambda: onsite.finish(db, user, p, body.role, body.day,
                                              [x.model_dump() for x in body.picks],
                                              [x.model_dump() for x in body.observations], body.extra))

# ---------- 五期 A58：D2 调研包三件（生成依据 + 页面状态；规则见 app/project/d2pack.py）----------

class D2BasisIn(BaseModel):
    focus: str = Field("", max_length=d2pack.MAX_FOCUS)
    exclude: str = Field("", max_length=d2pack.MAX_FOCUS)
    interviewees: dict[str, str] = Field(default_factory=dict)
    base_rev: int | None = None        # A199


@router.get("/{code}/survey/d2")
def d2_state(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return d2pack.state(db, p)


@router.get("/{code}/survey/d2/pack")
def d2_pack(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """五期 A59：调研助手只用已发布的 D2；D2 未签署时 409。"""
    p = project_for_member(db, code, user)
    try:
        return d2pack.published_pack(db, p)
    except d2pack.D2Error as e:
        raise HTTPException(e.status, e.detail) from e


@router.put("/{code}/survey/d2/basis")
def d2_basis(code: str, body: D2BasisIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        d2pack.save_basis(db, user, p, body.focus, body.exclude, body.interviewees, body.base_rev)
    except d2pack.D2Error as e:
        raise HTTPException(e.status, e.detail) from e
    db.refresh(p)
    return d2pack.state(db, p)


# ---- 六期 A111：D3 事实清单客户确认 ----

class ResolveIn(BaseModel):
    action: str = Field(max_length=16)
    value: str = Field(default="", max_length=4000)


@router.get("/{code}/d3/client-confirm")
def d3_confirm_state(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return d3c.state(db, project_for_member(db, code, user))


@router.get("/{code}/d3/client-confirm/export.xlsx")
def d3_confirm_export(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    try:
        m, data = d3c.export_xlsx(db, user, p)
    except svc.SurveyError as e:
        _raise(e)
    name = f"{p.code}-{file_label('D3', '调研事实清单')}-客户确认版-第{m.id}轮.xlsx"
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={**client_files.register(db, user, p, "d3_confirm", data, m.id),
                             "Content-Disposition": f"attachment; filename=\"{p.code}-confirm.xlsx\"; "
                                                    f"filename*=UTF-8''{quote(name)}"})


@router.post("/{code}/d3/client-confirm/import")
async def d3_confirm_import(code: str, file: UploadFile | None = File(None), db: Session = Depends(get_db),
                            user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)          # 先判成员（非成员 404），再看文件
    try:
        if file is None:
            raise svc.SurveyError(422, "请选择客户填回的 Excel 文件")
        return d3c.import_feedback(db, user, p, await file.read(se.XLSX_MAX + 1))
    except svc.SurveyError as e:
        _raise(e)


@router.post("/{code}/d3/client-confirm/items/{iid}")
def d3_confirm_resolve(code: str, iid: int, body: ResolveIn, db: Session = Depends(get_db),
                       user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return d3c.item_out(d3c.resolve(db, user, p, iid, body.action, body.value))
    except svc.SurveyError as e:
        _raise(e)
