"""交付件分章节与版本（M3）。要求业务角色；只有项目成员能看能写，非成员一律 404。

GET  /api/projects/{code}/deliverables/{dcode}                          交付件概览：大纲、各章当前版本、来源计数
PUT  /api/projects/{code}/deliverables/{dcode}/outline                  设置大纲（完整的章节标题列表）
POST /api/projects/{code}/deliverables/{dcode}/statutory-hold          标注 / 取消法定须保留的工作底稿（项目经理或业务负责人；
     {"hold": true, "basis": "法规依据"}，删除时保留，规则见 app/project/deletion.set_statutory_hold，#1237 G2 第 8 条）
GET  /api/projects/{code}/deliverables/{dcode}/sections/{seq}           某章正文（默认当前版本，?version= 看历史）和版本列表
PUT  /api/projects/{code}/deliverables/{dcode}/sections/{seq}           顾问修改某章：新建一个版本（可带 base_version 防覆盖）
GET  /api/projects/{code}/deliverables/{dcode}/sections/{seq}/history   版本历史：版本号、谁、何时、来源、与上一版差异（#1780）
POST /api/projects/{code}/deliverables/{dcode}/sections/{seq}/restore   恢复到此版：用该版正文新建一版，不改历史（#1780）
GET  /api/projects/{code}/deliverables/{dcode}/sections/{seq}/diff      两个版本的差异（?a=1&b=2，统一 diff 格式）
GET  /api/projects/{code}/assessment                                    成熟度初判、符合性条、风险矩阵（二期 A10，规则见 app/project/assessment.py）
GET  /api/projects/{code}/deliverables/{dcode}/export                   导出 Word（各章当前版本，套模板；规则见 app/project/export.py）
     ?format=pptx 导出 PowerPoint（二期 A9，规则见 app/project/export_pptx.py）
     挂本交付件、未关闭且已“冻结导出”的质量事件存在时 409（四期 F3②）
GET  /api/projects/{code}/deliverables/{dcode}/export/precheck?edition=   导出前自动检查与对外格式（六期 #1277，只读；规则见 app/project/export_check.py）
GET  /api/projects/{code}/outputs                                        输出页：按阶段的 D1～D8 输出包组件清单、结项复盘组件（四期 A33）
GET  /api/projects/{code}/outputs/export?stage=                         阶段包一键导出（zip，各件沿用单件导出规则；规则见 app/project/outputs.py）
POST /api/projects/{code}/deliverables/{dcode}/form/import              上传合同（multipart：file），后台 Agent 抽取表单要点（四期 A28②，202）
GET  /api/projects/{code}/deliverables/{dcode}/form/import              最近一次合同导入的状态与抽取结果（回填表单，顾问核对后提交）

严格保护项目只收占位符版本（真名、IP、系统名 422）；已签署的交付件写入 409；机密级命中 422（不保存）。规则见 app/project/deliverables.py。
"""
from datetime import datetime
from typing import Annotated

from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from ..agents.knowledge import product_code
from ..core import audit
from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import PROJECT_MANAGER, PROJECT_ROLES, project_for_member, require_business
from ..models import Deliverable, Project, ProjectMember, User
from ..project import assessment
from ..project import deliverables as svc
from ..project import export as export_svc
from ..project import export_check
from ..project import export_pptx
from ..project import form_import
from ..project import outward
from ..project import outputs as outputs_svc
from ..project import provenance, timeline
from ..project import runs as runs_svc
from ..project import forms as forms_svc
from ..project import contract_checks, intake, kb_draft_gap, kb_impact, kb_precheck, kb_writable, loops
from ..products import config as product_config
from ..services import quality_incidents

router = APIRouter(prefix="/api/projects", tags=["deliverables"], dependencies=[Depends(require_business)])


class SectionRow(BaseModel):
    seq: int
    title: str
    current_version: int
    chars: int
    updated_at: datetime
    sources: dict
    unresolved: list[str]
    knowledge_updates: list[dict] = []   # 引用的知识条目已更新 / 下线（二期 B4）
    stale: str = ""                      # 上游变更后待复核的原因（四期 A31⑫），空 = 无
    human_final: bool = False            # 当前版本是人手改的：人工定稿，刷新时跳过（五期 A55 页面标注）


class DeliverableDetail(BaseModel):
    code: str
    title: str
    status: str
    revision: int
    updated_at: datetime | None
    updated_by: str
    sections: list[SectionRow]
    totals: dict                 # 当前版本的来源计数：evidence / knowledge / inferred / unresolved
    edit: str = "doc"            # 五期 A55 改法：doc 文稿类可改 / tool 工具类只读（产品配置 deliverables[].edit）
    dropped: int | None = None   # 五期 A57：项目经理确认整份去掉时为定制项编号（页面变灰、只读）
    tabs: list[dict] = []        # 五期 A55 预览页签：按产品配置 outputs 的组件格式分（规则见 app/project/outputs.page）
    statutory_hold: bool = False  # 六期 #1237 G2 第 8 条：法定须保留的工作底稿，删除时保留
    statutory_basis: str = ""
    facts_hint: str = ""          # issue 2202：D3 放行后还没生成时的一行原因（runs.facts_hint）


class StatutoryHoldIn(BaseModel):
    hold: bool
    basis: str = Field(default="", max_length=1000)    # 长度上限在 deletion.set_statutory_hold 里按 200 字给中文提示


class FormIn(BaseModel):
    values: dict[str, str] = Field(default_factory=dict)


class OutlineIn(BaseModel):
    titles: list[str] = Field(min_length=1, max_length=svc.MAX_SECTIONS)
    base_rev: int | None = None        # A199：上次读到的交付件 revision，不一致返回 409


class SectionIn(BaseModel):
    body: str = Field(min_length=1, max_length=svc.MAX_BODY_CHARS)
    note: str = Field(default="", max_length=svc.MAX_NOTE)
    base_version: int | None = None
    # 五期 B30：本次编辑里写稿助手插入的内容，只用来判定段落来源（Agent 生成），不存原文
    assist_inserted: list[Annotated[str, Field(max_length=provenance.MAX_INSERTED_CHARS)]] = Field(
        default_factory=list, max_length=provenance.MAX_INSERTED)


class VersionMeta(BaseModel):
    version: int
    chars: int
    note: str
    author: str
    agent_code: str
    created_at: datetime


class SectionDetail(BaseModel):
    seq: int
    title: str
    current_version: int
    version: int                 # 本次返回的版本（0 = 还没有正文）
    body: str
    sources: dict
    note: str
    author: str
    agent_code: str
    created_at: datetime | None
    versions: list[VersionMeta]
    blocks: list[dict] = []      # 五期 B30：按段来源（段落原文 + 来源标签），见 app/project/provenance.py
    marks: dict[str, str] = {}   # 六期 A197：产出统一标识代码（来源 / 依据 / 待人确认），中文名在前端 outputMarks.json


def _raise(e: svc.DeliverableError):
    raise HTTPException(e.status, e.detail) from e


def _load(db: Session, code: str, dcode: str, user: User):
    p = project_for_member(db, code, user)
    try:
        return p, svc.require_deliverable(db, p, dcode)
    except svc.DeliverableError as e:
        _raise(e)


def _detail(db: Session, d: Deliverable) -> DeliverableDetail:
    updates = kb_impact.deliverable_updates(db, d)
    from ..project import customizations
    return DeliverableDetail(**outputs_svc.page(d.project, d.code), dropped=customizations.dropped(db, d.project).get(d.code),
                             code=d.code, title=d.title, status=d.status, revision=d.revision,
                             updated_at=d.updated_at, updated_by=d.updated_by,
                             statutory_hold=d.statutory_hold, statutory_basis=d.statutory_basis,
                             facts_hint=runs_svc.facts_hint(db, d.project) if d.code == runs_svc.FACTS_DELIVERABLE else "",
                             sections=[SectionRow(**r, knowledge_updates=updates.get(r["seq"], []))
                                       for r in svc.outline(d)],
                             totals={**svc.totals(d), "knowledge_updates": sum(len(x) for x in updates.values())})


def _section(d: Deliverable, seq: int, version: int | None = None) -> SectionDetail:
    try:
        s = svc.require_section(d, seq)
    except svc.DeliverableError as e:
        _raise(e)
    v = svc.get_version(s, version)
    if version is not None and v is None:
        raise HTTPException(404, "版本不存在")
    metas = [VersionMeta(version=x.version, chars=x.char_count, note=x.note, author=x.author, agent_code=x.agent_code,
                         created_at=x.created_at) for x in reversed(s.versions)]
    return SectionDetail(seq=s.seq, title=s.title, current_version=s.current_version, version=v.version if v else 0,
                         body=v.body if v else "", sources=v.sources if v else {}, note=v.note if v else "",
                         author=v.author if v else "", agent_code=v.agent_code if v else "",
                         created_at=v.created_at if v else None, versions=metas,
                         blocks=provenance.for_review(v) if v else [],
                         marks=timeline.section_marks(
                             v.agent_code, v.sources,
                             timeline.signed_version(object_session(d), d, s.seq) == v.version) if v else {})


class Score(BaseModel):
    domain: str
    current: float
    target: float
    basis: str


class DomainCounts(BaseModel):
    domain: str
    counts: dict[str, int]       # met 符合 / partial 部分符合 / unmet 不符合 / insufficient 证据不足 / na 不适用


class Finding(BaseModel):
    code: str
    domain: str
    item: str
    conclusion: str
    impact: str                  # 高 / 中 / 低
    likelihood: str


class Assessment(BaseModel):
    scores_enabled: bool         # 产品配置 maturity_scores；数据安全为 false
    scores_label: str            # 成熟度初判；ISO 27001 为符合性初判
    source: str                  # gap：最近一次差距分析；空：还没有
    scores_source: str           # D4：已签署 D4 的成熟度初判表；gap；空
    scores: list[Score]
    domains: list[DomainCounts]
    findings: list[Finding]      # 风险矩阵：不符合、部分符合、证据不足且写了影响和可能性


@router.get("/{code}/assessment", response_model=Assessment)
def project_assessment(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return assessment.view(db, project_for_member(db, code, user))


@router.get("/{code}/kb-line")
def kb_line(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """六期 A91：项目页一行“知识 N 章不能写 · 客户资料 N 项未到”（项目成员，非成员 404）。"""
    return kb_writable.project_line(db, project_for_member(db, code, user))


@router.get("/{code}/kb-precheck")
def kb_precheck_view(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """六期 A101：知识预检——章节可写状态、哪天要用与来源、已推入导入计划的缺口状态（项目成员，非成员 404）。
    #1128：取舍卡登记为待决（业务负责人“我的任务”出卡），decision 带决定状态与按钮可用性。"""
    p = project_for_member(db, code, user)
    return _with_decision(db, user, p, kb_precheck.view(db, p))


def _with_decision(db: Session, user: User, p: Project, out: dict) -> dict:
    from ..project import depth
    return {**out, "decision": depth.card_out(db, user, p, depth.sync(db, p, out.get("tradeoff")))}


class TradeoffDecideIn(BaseModel):
    choice: str = Field(max_length=8)
    reason: str = Field(default="", max_length=200)


class TradeoffNoteIn(BaseModel):
    text: str = Field(max_length=200)


@router.post("/{code}/kb-precheck/decide")
def kb_tradeoff_decide(code: str, body: TradeoffDecideIn, db: Session = Depends(get_db),
                       user: User = Depends(current_user)) -> dict:
    """#1128：知识取舍卡由业务负责人决定（不必是成员；非负责人一律 403，不暴露项目是否存在）。"""
    from ..project import depth
    if why := depth.decide_blocked(db, user):
        audit.record(db, actor=user.username, action="project.kb_tradeoff.decide", result="denied", reason="not_lead")
        db.commit()
        raise HTTPException(403, why)
    p = db.scalar(select(Project).where(Project.code == code, Project.deleted_at.is_(None)))
    if p is None:
        raise HTTPException(404, "项目不存在")
    try:
        return depth.decide(db, user, p, body.choice, body.reason)
    except depth.DepthError as e:
        raise HTTPException(e.status, e.detail) from None


@router.post("/{code}/kb-precheck/note")
def kb_tradeoff_note(code: str, body: TradeoffNoteIn, db: Session = Depends(get_db),
                     user: User = Depends(current_user)) -> dict:
    """#1128：抄送的项目经理补充一句意见（不能代决）。"""
    from ..project import depth
    p = project_for_member(db, code, user)
    try:
        return depth.add_note(db, user, p, body.text)
    except depth.DepthError as e:
        raise HTTPException(e.status, e.detail) from None


@router.post("/{code}/kb-precheck/fill")
def kb_precheck_fill(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """六期 A101：生成补齐——本项目缺口倒排期限推入缺口池（只给本项目项目经理）。"""
    p = project_for_member(db, code, user)
    m = db.get(ProjectMember, (p.id, user.id))
    if m is None or m.project_role != PROJECT_MANAGER:
        audit.record(db, actor=user.username, action="project.kb_precheck.fill", result="denied",
                     project_code=p.code, reason="not_manager")
        raise HTTPException(403, "只有本项目的项目经理能生成补齐")
    return _with_decision(db, user, p, kb_precheck.fill(db, p, user))


@router.get("/{code}/deliverables/{dcode}/kb-writable")
def deliverable_kb_writable(code: str, dcode: str, db: Session = Depends(get_db),
                            user: User = Depends(current_user)) -> dict:
    """六期 A90：各章知识三态（可写 / 把握不大 / ⛔不能写）与把握不大的引用。"""
    p, d = _load(db, code, dcode, user)
    return kb_writable.deliverable_view(db, p, d)


@router.get("/{code}/deliverables/{dcode}/sections/{seq}/kb-slots")
def section_kb_slots(code: str, dcode: str, seq: int, db: Session = Depends(get_db),
                     user: User = Depends(current_user)) -> dict:
    """六期 B48①：本章槽位三态（可写 / 勉强 / 不能写 + 原因，读 B70 对账）与是否已转知识任务（项目成员）。"""
    p, d = _load(db, code, dcode, user)
    try:
        return kb_draft_gap.view(db, p, d, seq)
    except svc.DeliverableError as e:
        _raise(e)


@router.post("/{code}/deliverables/{dcode}/sections/{seq}/kb-slots/{slot}/gap")
def section_kb_slot_gap(code: str, dcode: str, seq: int, slot: str, db: Session = Depends(get_db),
                        user: User = Depends(current_user)) -> dict:
    """六期 B48①：缺槽一键转成知识任务——写进缺口池（写稿缺槽），同一项目同一槽位去重；只写缺口池，不写知识库。"""
    p, d = _load(db, code, dcode, user)
    try:
        return kb_draft_gap.push(db, p, d, seq, slot, user)
    except svc.DeliverableError as e:
        _raise(e)
    except kb_draft_gap.DraftGapError as e:
        raise HTTPException(e.status, e.detail) from e


@router.get("/{code}/deliverables/{dcode}", response_model=DeliverableDetail)
def get_deliverable(code: str, dcode: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _, d = _load(db, code, dcode, user)
    return _detail(db, d)


@router.post("/{code}/deliverables/{dcode}/statutory-hold", response_model=DeliverableDetail)
def statutory_hold(code: str, dcode: str, body: StatutoryHoldIn, db: Session = Depends(get_db),
                   user: User = Depends(current_user)):
    from ..project import deletion
    p, d = _load(db, code, dcode, user)
    try:
        d = deletion.set_statutory_hold(db, user, p, d, body.hold, body.basis)
    except deletion.DeletionError as e:
        raise HTTPException(e.status, e.detail) from e
    return _detail(db, d)


def _no_manual_d2(d: Deliverable) -> None:
    """五期 A58：D2 由平台按生成依据程序生成，没有人工编辑入口（改生成依据即重新生成）。"""
    if d.code == "D2":
        raise HTTPException(409, "D2 由平台按生成依据程序生成，不能人工编辑；请修改生成依据")


@router.put("/{code}/deliverables/{dcode}/outline", response_model=DeliverableDetail)
def put_outline(code: str, dcode: str, body: OutlineIn, db: Session = Depends(get_db),
                user: User = Depends(current_user)):
    p, d = _load(db, code, dcode, user)
    _no_manual_d2(d)
    try:
        d = svc.set_outline(db, user, p, d, body.titles, base_rev=body.base_rev)
    except svc.DeliverableError as e:
        _raise(e)
    return _detail(db, d)


@router.get("/{code}/deliverables/{dcode}/form")
def get_form(code: str, dcode: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """四期 A14：D1、D2 表单定义；writable=False 表示已有正文，表单只读（之后在编辑器里改）。"""
    p, d = _load(db, code, dcode, user)
    form = forms_svc.load_form(d.code, product_code(p.service))
    if form is None:
        raise HTTPException(404, f"{d.code} 没有表单")
    try:
        prod = product_config.product(product_code(p.service))
    except product_config.CatalogError:
        prod = None                                     # 产品配置不可用时不预填，表单照常可填
    rows = db.execute(select(User.display_name, User.username, ProjectMember.project_role)
                      .join(ProjectMember, ProjectMember.user_id == User.id).where(ProjectMember.project_id == p.id)
                      .order_by(ProjectMember.project_role != PROJECT_MANAGER, User.username)).all()
    members = [(dn or un, PROJECT_ROLES.get(r, r)) for dn, un, r in rows]   # A28① 角色与职责按项目成员预填
    card = intake.d1_card(db, p) if d.code == "D1" else None     # 五期 A77：已核对的要点卡驱动 D1 预填
    answers = contract_checks.d1_answers(db, p) if card else {}
    return {**forms_svc.schema(form, p.tier, prod, p, members, card, answers),
            "writable": not any(s.current_version for s in d.sections)}


@router.post("/{code}/deliverables/{dcode}/form", response_model=DeliverableDetail, status_code=201)
def post_form(code: str, dcode: str, body: FormIn, db: Session = Depends(get_db),
              user: User = Depends(current_user)):
    p, d = _load(db, code, dcode, user)
    form = forms_svc.load_form(d.code, product_code(p.service))
    if form is None:
        raise HTTPException(404, f"{d.code} 没有表单")
    try:
        d = forms_svc.submit(db, user, p, d, form, body.values)
    except (svc.DeliverableError, forms_svc.FormError) as e:
        raise HTTPException(e.status, e.detail) from e
    return _detail(db, d)


@router.post("/{code}/deliverables/{dcode}/form/import", status_code=202)
def import_form(code: str, dcode: str, file: UploadFile | None = File(default=None), db: Session = Depends(get_db),
                user: User = Depends(current_user)) -> dict:
    """四期 A28②：上传合同，后台由 Agent 抽取表单要点；严格保护 422，机密级命中 422（文件不保存）。"""
    p, d = _load(db, code, dcode, user)             # 先判成员（非成员 404），再看文件
    if file is None:
        raise HTTPException(422, "请选择合同文件")
    data = file.file.read(form_import.evidence.NOTE_FILE_MAX + 1)
    try:
        job_id = form_import.start(db, user, p, d, file.filename or "", data)
    except form_import.ImportError_ as e:
        raise HTTPException(e.status, e.detail) from e
    return {"job_id": job_id, "status": "queued"}


@router.get("/{code}/deliverables/{dcode}/form/import")
def import_form_state(code: str, dcode: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """最近一次合同导入的状态；done 时 values 为抽取结果，前端回填表单待顾问核对。"""
    p, d = _load(db, code, dcode, user)
    return form_import.state(db, p, d)


@router.get("/{code}/deliverables/{dcode}/sections/{seq}", response_model=SectionDetail)
def get_section(code: str, dcode: str, seq: int, version: int | None = Query(default=None, ge=1),
                db: Session = Depends(get_db), user: User = Depends(current_user)):
    _, d = _load(db, code, dcode, user)
    return _section(d, seq, version)


@router.put("/{code}/deliverables/{dcode}/sections/{seq}", response_model=SectionDetail, status_code=201)
def put_section(code: str, dcode: str, seq: int, body: SectionIn, db: Session = Depends(get_db),
                user: User = Depends(current_user)):
    p, d = _load(db, code, dcode, user)
    _no_manual_d2(d)
    try:
        svc.write_section(db, user, p, d, seq, body.body, note=body.note, base_version=body.base_version,
                          inserted=body.assist_inserted)
    except svc.DeliverableError as e:
        _raise(e)
    db.refresh(d)
    return _section(d, seq)


class RestoreIn(BaseModel):
    version: int = Field(ge=1)
    base_version: int | None = None


@router.get("/{code}/deliverables/{dcode}/sections/{seq}/history")
def section_history(code: str, dcode: str, seq: int, db: Session = Depends(get_db),
                    user: User = Depends(current_user)) -> dict:
    """#1780 工作台右栏“版本”：新的在前，每版带与上一版的差异（统一差异行）。"""
    _, d = _load(db, code, dcode, user)
    try:
        s = svc.require_section(d, seq)
    except svc.DeliverableError as e:
        _raise(e)
    out, prev = [], None
    for v in s.versions:
        out.append({"version": v.version, "by": svc.version_by(v), "at": v.created_at.isoformat() if v.created_at else None,
                    "source": svc.version_source(v), "source_name": "Agent" if v.agent_code else "人", "note": v.note,
                    "chars": v.char_count, "current": v.version == s.current_version,
                    "diff": svc.diff(s, prev.version, v.version) if prev is not None else []})
        prev = v
    return {"seq": seq, "current_version": s.current_version, "versions": out[::-1]}


@router.post("/{code}/deliverables/{dcode}/sections/{seq}/restore", response_model=SectionDetail, status_code=201)
def section_restore(code: str, dcode: str, seq: int, body: RestoreIn, db: Session = Depends(get_db),
                    user: User = Depends(current_user)):
    p, d = _load(db, code, dcode, user)
    _no_manual_d2(d)
    try:
        svc.restore_section(db, user, p, d, seq, body.version, base_version=body.base_version)
    except svc.DeliverableError as e:   # 段落冲突 detail 带谁、何时、字段
        _raise(e)
    db.refresh(d)
    return _section(d, seq)


@router.get("/{code}/deliverables/{dcode}/sections/{seq}/diff")
def section_diff(code: str, dcode: str, seq: int, a: int = Query(ge=1), b: int = Query(ge=1),
                 db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    _, d = _load(db, code, dcode, user)
    try:
        return {"seq": seq, "a": a, "b": b, "diff": svc.diff(svc.require_section(d, seq), a, b)}
    except svc.DeliverableError as e:
        _raise(e)


@router.get("/{code}/deliverables/{dcode}/errata")
def errata(code: str, dcode: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """四期 A31②：已签署件引用的条目下线后的勘误页（按当前知识状态生成，原签署版本不动）。"""
    p, d = _load(db, code, dcode, user)
    return loops.errata_page(db, p, d)


def _export_file(db: Session, user: User, p, d: Deliverable, format: str, edition: str = "client"):
    """单件导出（含质量事件冻结与对外硬规则检查）；不通过抛 HTTPException。阶段包逐件复用。"""
    frozen = quality_incidents.export_frozen(db, p.code, d.code)
    if frozen is not None:                           # 四期 F3②：质量事件遏制“冻结导出”
        audit.record(db, actor=user.username, action="deliverable.export", result="blocked", project_code=p.code,
                     deliverable=d.code, reason="quality_incident_frozen", incident=frozen)
        raise HTTPException(409, f"{d.code} 因质量事件 #{frozen} 冻结导出，事件复盘关闭后恢复")
    text = "\n".join([d.title] + [f"{s.title}\n{v.body if (v := svc.get_version(s)) else ''}" for s in d.sections])
    hits = outward.check(text)
    if hits:                                         # 四期 A31⑨：对外文本过资质边界与机密级硬规则
        audit.record(db, actor=user.username, action="deliverable.export", result="blocked", project_code=p.code,
                     deliverable=d.code, reason="outward_rule", categories=hits)
        raise HTTPException(422, f"{d.code} 正文命中对外硬规则（{'、'.join(hits)}），改正后再导出")
    mod = export_pptx if format == "pptx" else export_svc
    try:
        return mod.export_deliverable(db, user, p, d, edition=edition)
    except export_svc.ExportError as e:
        raise HTTPException(e.status, e.detail) from e


@router.get("/{code}/deliverables/{dcode}/export/precheck")
def export_precheck(code: str, dcode: str, edition: str = Query(default="client", pattern="^(client|internal)$"),
                    db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """六期 #1277（54-v4 EXPCHK）：导出框里的导出前自动检查（红 block 不能导出、黄 warn 写进修订说明）与对外格式。"""
    p, d = _load(db, code, dcode, user)
    return export_check.precheck(db, p, d, edition)


@router.get("/{code}/deliverables/{dcode}/export")
def export_deliverable(code: str, dcode: str, format: str = Query(default="docx", pattern="^(docx|pptx)$"),
                       edition: str = Query(default="client", pattern="^(client|internal)$"),
                       db: Session = Depends(get_db), user: User = Depends(current_user)):
    p, d = _load(db, code, dcode, user)
    r = _export_file(db, user, p, d, format, edition)   # 六期 #1231：统一导出框选客户版 / 内部版
    mod = export_pptx if format == "pptx" else export_svc
    return Response(r.data, media_type=mod.MIME, headers={
        "Content-Disposition": f"attachment; filename=\"{p.code}-deliverable.{format}\"; filename*=UTF-8''{quote(r.filename)}",
        "X-Export-Id": r.export_id, "Cache-Control": "no-store"})


@router.get("/{code}/outputs")
def outputs(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """四期 A33：输出页（D1～D8 输出包组件清单按阶段分组、已签署标记、结项复盘组件）。"""
    return outputs_svc.packs(project_for_member(db, code, user))


@router.get("/{code}/outputs/export")
def export_stage(code: str, stage: str = Query(min_length=1, max_length=20),
                 db: Session = Depends(get_db), user: User = Depends(current_user)):
    """四期 A33：阶段包一键导出（zip）。阶段不存在 404；没有一件能导出 409。"""
    p = project_for_member(db, code, user)
    codes = outputs_svc.stage_codes(p, stage)
    if not codes:
        raise HTTPException(404, f"没有“{stage}”阶段的交付件")

    def one(dcode: str, fmt: str):
        d = next(x for x in p.deliverables if x.code == dcode)
        try:
            r = _export_file(db, user, p, d, fmt)
        except HTTPException as e:
            return str(e.detail)
        return r.filename, r.data

    data, meta = outputs_svc.stage_zip(p, stage, codes, one)
    if not meta["exported"]:
        raise HTTPException(409, f"“{stage}”阶段还没有能导出的交付件（见各交付件页）")
    audit.record(db, actor=user.username, action="outputs.stage_export", result="allowed", project_code=p.code, **meta)
    db.commit()
    name = f"{p.code}-{stage}阶段包.zip"
    return Response(data, media_type="application/zip", headers={
        "Content-Disposition": f"attachment; filename=\"{p.code}-stage.zip\"; filename*=UTF-8''{quote(name)}",
        "Cache-Control": "no-store"})
