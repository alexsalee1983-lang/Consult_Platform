"""知识条目与审批接口。要求业务角色；编辑、提交、审核只限知识专家、知识管理员（规则见 app/kb/review.py）。

GET  /api/kb/items                       条目列表（筛选：layer、product、stage、doc_type、status、q）
POST /api/kb/items                       新建条目和第 1 版草稿（从去标识通过的投料，或公开资料直接填写）
GET  /api/kb/items/{doc_id}              条目详情：元数据、现行版本、版本历史
POST /api/kb/items/{doc_id}/versions     基于现行版本建新草稿（修订）
GET  /api/kb/items/{doc_id}/usage        被引用情况：引用它的项目数、交付件数、章节数（知识侧角色；不返回项目代号，二期 B4）
POST /api/kb/items/{doc_id}/retire       下线（知识管理员）
POST /api/kb/items/{doc_id}/reconfirm    复审确认仍有效，复审日期顺延一个周期（知识专家）
GET  /api/kb/versions/{id}               版本详情：正文、审核记录、与现行版本的差异、相似条目
PATCH /api/kb/versions/{id}              修改草稿
POST /api/kb/versions/{id}/submit        提交待审
POST /api/kb/versions/{id}/review        审核：role=content|compliance，decision=approve|reject
GET  /api/kb/review-queue?limit=&offset=&batch=   待审版本，轻量列表 {total, items}，详情走 GET /versions/{id}（知识专家、知识管理员）
GET  /api/kb/recheck-queue?limit=&offset=&batch=  待复审（单人发布、待补复审）的现行版本，同上；复审操作用 POST /items/{doc_id}/reconfirm
GET  /api/kb/samples                     抽检队列：自动发布（平台核验的依据原文、知识审核 Agent 审过的）中待抽检、
                                         抽检不通过的，附两类各自的问题率（同上；B11）；另含使用反馈待复查的条目（B13）
POST /api/kb/versions/{id}/sample        抽检：decision=pass|fail（知识专家，不能是导入人；二期 B10；依据层到期异常知识管理员也可了结，#1586）
GET  /api/kb/meta                        元数据取值表（层级、目录、产品、阶段、类型……），界面下拉框用
GET  /api/kb/versions?status=&mine=      版本列表（知识专家、知识管理员）：草稿、待审、退回等
GET  /api/kb/stats                       知识地图与健康（含近 30 天到期续期计数 renew，#1188）：来源构成、覆盖矩阵（按产品、模块，B6）、缺口 TOP、贡献统计、待复审、本月运营、顾问反馈（A17）（知识专家、知识管理员）
GET  /api/kb/search?q=                   知识检索（全文 + 向量，RRF 融合），只返回已发布、看得到的条目
GET  /api/kb/basis?q=                    依据查询（只查 L4 依据库），附引用格式

普通顾问只能看到已发布、未下线的现行版本；看不到的条目和版本一律 404。
"""
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from ..core.auth import current_user
from ..core.db import get_db, utcnow
from ..core.permissions import KNOWLEDGE_ADMIN, require_any, require_business
from ..kb import ask as kb_ask
from ..kb import autopublish, citations, labels
from ..kb import agree_agent, cite_archive, item_batch
from ..kb import meta as kb_meta
from ..kb import refs as kb_refs
from ..kb import review as rv
from ..kb import search as kb_search
from ..kb.items import ItemMeta, VersionContent
from ..project import kb_impact
from ..models import KbItem, KbItemAlias, KbItemLabel, KbVersion, User

router = APIRouter(prefix="/api/kb", tags=["kb"], dependencies=[Depends(require_business)])

NOT_FOUND = "知识条目不存在"


class ItemMetaIn(BaseModel):
    layer: str
    domain: str
    product: str
    doc_type: str
    stage: str
    capabilities: list[str]
    industries: list[str] = Field(default_factory=lambda: ["通用"])
    classification: str = "internal"
    visible_roles: list[str] = Field(default_factory=lambda: ["consultant", "admin"])
    owner: str = ""
    tags: list[str] = Field(default_factory=list)
    control_ids: list[str] = Field(default_factory=list)
    knowledge_kind: str = ""          # 三期 B35："" / practice / golden，留空按类型和来源推断
    slot: str = ""
    products: list[str] = Field(default_factory=list)   # 多个产品（B15），主产品 product 在前；空 = 只有主产品
    derived_from: str = Field(default="", max_length=40)   # 四期 B42：派生自哪个条目（解读、做法挂依据）
    source_code: str = Field(default="", max_length=16)    # 六期 B68：行业参考条目挂的 S4 来源编号


class ContentIn(BaseModel):
    title: str = Field(max_length=200)
    body: str = Field(default="", max_length=500_000)
    source_type: str
    source_detail: str = Field(default="", max_length=300)
    summary: str = Field(default="", max_length=1000)
    applicability: str = Field(default="", max_length=500)
    change_note: str = Field(default="", max_length=1000)
    ref_document: str = Field(default="", max_length=200)
    ref_version: str = Field(default="", max_length=64)
    ref_status: str = Field(default="", max_length=16)
    ref_code: str = Field(default="", max_length=100)
    ref_replaced_by: str = Field(default="", max_length=200)
    effective_date: date | None = None
    review_date: date | None = None
    marketing_score: int | None = Field(default=None, ge=0, le=100)   # 六期 B68：行业参考营销识别分


class NewItemIn(BaseModel):
    meta: ItemMetaIn
    content: ContentIn
    upload_id: int | None = None


class NewVersionIn(BaseModel):
    content: ContentIn
    upload_id: int | None = None


class EditIn(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    body: str | None = Field(default=None, max_length=500_000)
    summary: str | None = Field(default=None, max_length=1000)
    applicability: str | None = Field(default=None, max_length=500)
    change_note: str | None = Field(default=None, max_length=1000)
    source_detail: str | None = Field(default=None, max_length=300)
    ref_document: str | None = Field(default=None, max_length=200)
    ref_version: str | None = Field(default=None, max_length=64)
    ref_status: str | None = Field(default=None, max_length=16)
    ref_code: str | None = Field(default=None, max_length=100)
    ref_replaced_by: str | None = Field(default=None, max_length=200)
    effective_date: date | None = None
    base_rev: int | None = None        # A199：上次读到的 rev，不一致返回 409
    review_date: date | None = None


class ReviewIn(BaseModel):
    role: str = Field(pattern="^(content|compliance)$")
    decision: str = Field(pattern="^(approve|reject)$")
    comment: str = Field(default="", max_length=1000)


class SampleIn(BaseModel):
    decision: str = Field(pattern="^(pass|fail)$")
    comment: str = Field(default="", max_length=1000)


class ReasonIn(BaseModel):
    reason: str = Field(default="", max_length=200)


class VersionBrief(BaseModel):
    id: int
    version: int
    status: str
    title: str
    created_by: str
    created_at: datetime
    submitted_by: str
    published_at: datetime | None
    review_date: date | None
    single_review: bool = False         # 单人发布，待补复审
    auto_review: str = ""               # platform：平台核验自动发布（二期 B10）；agent：知识审核 Agent（B11）
    sample_state: str = ""              # 抽检：pending / passed / failed
    required_roles: list[str] = []      # 发布需要的审核（B12：第三级只要 content）
    recheck_state: str = ""             # 使用反馈待复查（B13）：pending / passed / failed
    recheck_reason: str = ""


class VersionRow(VersionBrief):
    """列表用的轻量行：不含正文、差异、相似条目、引用核对。"""
    doc_id: str


class VersionPage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[VersionRow]


class ReviewOut(BaseModel):
    reviewer: str
    review_role: str
    decision: str
    comment: str
    findings: dict = {}                 # 知识审核 Agent 的逐项检查和问题清单（review_role=agent，二期 B11）
    created_at: datetime


class VersionOut(VersionBrief):
    doc_id: str
    rev: int = 0                       # A199：草稿修订号，修改时作 base_rev 带回
    summary: str
    body: str
    applicability: str
    change_note: str
    source_type: str
    source_detail: str
    ref_document: str
    ref_version: str
    ref_status: str
    ref_code: str = ""
    ref_replaced_by: str = ""
    deid_status: str
    effective_date: date | None
    self_review_allowed: bool = False   # 公开资料单人发布开关允许作者本人审核这个版本
    single_source: bool = False         # 四期 B42：只有一个人提供，检索降权；非作者知识专家确认第二来源后清除（#696 界面入口）
    reviews: list[ReviewOut] = []
    diff: list[str] = []
    expiry_diff: bool = False           # 到期异常复核：diff 是“上次复审时的版本 → 现行版本”（总成 6.7）
    similar: list[dict] = []
    citations: list[dict] = []      # 二期 B8：引用核对（知识侧角色可见）


class ItemOut(BaseModel):
    doc_id: str
    layer: str
    domain: str
    product: str
    doc_type: str
    stage: str
    capabilities: list[str]
    industries: list[str]
    classification: str
    visible_roles: list[str]
    owner: str
    tags: list[str] = []
    control_ids: list[str] = []
    knowledge_kind: str = ""
    slot: str = ""
    grade: str = ""                     # 四期 B43：candidate 候选 / usable 可用 / recommended 推荐
    retired: bool
    title: str = ""
    current: VersionBrief | None = None
    # #2040 知识全景“条目”表（列表接口填；详情另按 issue 1837 口径填 citations、state）
    citations: int = 0
    state: str = ""                     # 现行 / 已换版 / 已废止 / 待认可 / 即将生效 / 待复查 / 已下线；没有现行版本为空
    source: str = ""                    # 来源 · 认可：现行版本来源类别 · 分级，如“公开资料 · 可用”
    archive_candidate: bool = False     # 六期 B80 180 天零引用归档候选（cite_archive.candidates 同口径）
    superseded: bool = False            # 已换版（state == 已换版）


class ItemDetail(ItemOut):
    versions: list[VersionBrief] = []
    aliases: list[str] = []             # 旧编号等别名（B15）；doc_id 是现行编号
    products: list[str] = []            # 全部服务产品（B15 标签表），主产品在前
    # issue 1837（总成 6.1 条目详情 v3.5，AC-kpano-09）：被引用次数（与知识全景同口径）、状态、征求意见稿“参考”
    reference: bool = False             # 征求意见稿：只作参考，界面灰色“参考”标签


def _err(e: rv.ReviewError):
    return HTTPException(e.status, str(e))


def _brief(v: KbVersion) -> VersionBrief:
    b = VersionBrief.model_validate(v, from_attributes=True)
    b.required_roles = list(rv.required_roles(v))
    return b


def _item_out(db: Session, item: KbItem, cls=ItemOut, versions: list[KbVersion] | None = None):
    cur = db.get(KbVersion, item.current_version_id) if item.current_version_id else None
    latest = cur or (item.versions[-1] if item.versions else None)
    data = {c: getattr(item, c) for c in ItemOut.model_fields
            if hasattr(item, c) and c not in ("current", "title", "citations", "state", "source", "archive_candidate", "superseded")}
    out = cls(**data, title=latest.title if latest else "", current=_brief(cur) if cur else None)
    if versions is not None:
        out.versions = [_brief(v) for v in versions]
    return out


def _item(db: Session, doc_id: str, user: User) -> KbItem:
    """路径参数可以是现行编号或别名（B15）：按别名访问直接返回该条目、不重定向；可见性与 404 语义不变。"""
    r = kb_refs.resolve(db, [doc_id]).get(doc_id)
    item = db.get(KbItem, r.item_id) if r else None
    if item is None or not rv.can_view(db, user, item):
        raise HTTPException(404, NOT_FOUND)
    return item


def _version(db: Session, version_id: int, user: User) -> KbVersion:
    v = db.get(KbVersion, version_id)
    if v is None or not rv.can_view(db, user, v.item, v):
        raise HTTPException(404, NOT_FOUND)
    return v


def _row(v: KbVersion) -> VersionRow:
    return VersionRow(**_brief(v).model_dump(), doc_id=v.item.doc_id)


def _page(db: Session, stmt, limit: int, offset: int) -> VersionPage:
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    rows = db.scalars(stmt.options(selectinload(KbVersion.item)).limit(limit).offset(offset))
    return VersionPage(total=total, limit=limit, offset=offset, items=[_row(v) for v in rows])


def _version_out(db: Session, v: KbVersion, user: User) -> VersionOut:
    out = VersionOut(**_brief(v).model_dump(), doc_id=v.item.doc_id,
                     **{k: getattr(v, k) for k in ("summary", "body", "applicability", "change_note", "source_type",
                                                   "source_detail", "ref_document", "ref_version", "ref_status",
                                                   "ref_code", "ref_replaced_by",
                                                   "deid_status", "effective_date")}, rev=v.rev or 0)
    if rv.is_knowledge_user(db, user):          # 审核信息只给知识侧角色
        out.self_review_allowed = rv.self_review_allowed(v)
        out.single_source = bool(v.single_source)
        out.reviews = [ReviewOut.model_validate(r, from_attributes=True) for r in v.reviews]
        out.diff = rv.diff_with_current(db, v)
        out.expiry_diff = rv.expiry_diff(v)
        out.similar = rv.similar_items(db, v) if v.status in ("draft", "in_review") else []
        out.citations = citations.as_dicts(citations.for_version(db, v))   # 二期 B8：引用核对，审核页并排看原文
    return out


ITEM_PAGE_MAX = 500
# #2565（6.1 ④筛选芯片）：按对账口径算的状态筛选，在服务端做，total 按筛选后算
ITEM_STATUS = "^(|retired|published|unpublished|pending_approval|archive_candidate|superseded|industry)$"


class ItemPage(BaseModel):
    items: list[ItemOut]
    offset: int
    limit: int
    total: int


@router.get("/items", response_model=ItemPage)
def list_items(response: Response, layer: str = "", product: str = "", stage: str = "", doc_type: str = "",
               status: str = Query("", pattern=ITEM_STATUS),
               control: str = Query("", max_length=32), domain: str = Query("", max_length=16),
               q: str = Query("", max_length=100), limit: int = Query(ITEM_PAGE_MAX, ge=1, le=ITEM_PAGE_MAX),
               offset: int = Query(0, ge=0), db: Session = Depends(get_db), user: User = Depends(current_user)):
    """#2040：分页（limit ≤ 500、offset），每条带来源、被引用次数（与知识全景同口径，cite_archive 累计）、归档候选、状态与已换版。
    #2565：响应体 {items, offset, limit, total}（X-Total-Count 保留兼容）；status 另收 pending_approval（待认可）、
    archive_candidate（归档候选）、superseded（已换版）、industry（行业参考）。
    #2620：control / domain 按挂载的控制项、控制域筛（与知识全景域下钻同一挂载口径），total 按筛选后算。"""
    stmt = select(KbItem).order_by(KbItem.doc_id)
    for col, val in ((KbItem.layer, layer), (KbItem.stage, stage), (KbItem.doc_type, doc_type)):
        if val:
            stmt = stmt.where(col == val)
    if product:                                   # 按产品标签（B15）：多产品条目在每个产品下都列出
        stmt = stmt.where(KbItem.id.in_(select(KbItemLabel.item_id).where(KbItemLabel.kind == "product",
                                                                          KbItemLabel.value == product)))
    if status == "retired":
        stmt = stmt.where(KbItem.retired.is_(True))
    elif status == "published":
        stmt = stmt.where(KbItem.current_version_id.is_not(None), KbItem.retired.is_(False))
    elif status == "unpublished":
        stmt = stmt.where(KbItem.current_version_id.is_(None))
    elif status == "industry":
        stmt = stmt.where(KbItem.knowledge_kind == "industry", KbItem.retired.is_(False))
    elif status in ("pending_approval", "superseded", "archive_candidate"):
        stmt = stmt.where(KbItem.current_version_id.is_not(None), KbItem.retired.is_(False))
    if q:
        # 用子查询不用 JOIN + DISTINCT：kb_items 有 json 列，PostgreSQL 的 DISTINCT 比较不了 json
        stmt = stmt.where(or_(KbItem.doc_id.contains(q),
                              KbItem.id.in_(select(KbVersion.item_id).where(KbVersion.title.contains(q))),
                              KbItem.id.in_(select(KbItemAlias.item_id).where(KbItemAlias.alias.contains(q)))))
    seen = [i for i in db.scalars(stmt) if rv.can_view(db, user, i)]
    if control or domain:
        from ..kb import ontology

        onto = ontology.load()
        seen = [i for i in seen if _mounted_to(i, onto, control.upper(), domain.upper())]
    from ..kb import grade as kb_grade
    from ..kb import reconcile

    cites = cite_archive.citations(db) if seen else {}
    cand = {c["doc_id"] for c in cite_archive.candidates(db, cites=cites)} if seen else set()
    rules, today = reconcile.load_rules(), utcnow().date()
    if status == "archive_candidate":
        seen = [i for i in seen if i.doc_id in cand]
    elif status in ("pending_approval", "superseded"):
        want = "待认可" if status == "pending_approval" else "已换版"
        seen = [i for i in seen if _state(db, i, rules, today)[0] == want]
    response.headers["X-Total-Count"] = str(len(seen))
    page = seen[offset:offset + limit]
    out = []
    for i in page:
        o = _item_out(db, i)
        c = cites.get(i.doc_id)
        o.citations = c.count if c else 0
        o.archive_candidate = i.doc_id in cand
        o.state, _ = _state(db, i, rules, today)
        o.superseded = o.state == "已换版"
        cur = db.get(KbVersion, i.current_version_id) if i.current_version_id else None
        if cur is not None:
            st = kb_meta.SOURCE_TYPES.get(cur.source_type or "", "")
            o.source = " · ".join(x for x in (st, kb_grade.GRADES.get(i.grade or "", "")) if x)
        out.append(o)
    return ItemPage(items=out, offset=offset, limit=limit, total=len(seen))


@router.post("/items", response_model=VersionOut, status_code=201)
def create(body: NewItemIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    try:
        v = rv.new_item(db, user, ItemMeta(**body.meta.model_dump()), VersionContent(**body.content.model_dump()),
                        body.upload_id)
    except rv.ReviewError as e:
        raise _err(e) from e
    return _version_out(db, v, user)


@router.get("/items/{doc_id}", response_model=ItemDetail)
def get_item(doc_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    item = _item(db, doc_id, user)
    versions = item.versions if rv.is_knowledge_user(db, user) else [
        v for v in item.versions if v.id == item.current_version_id]
    out = _item_out(db, item, ItemDetail, versions)
    out.products = labels.products_of(db, [item.id]).get(item.id, [item.product])
    out.aliases = kb_refs.aliases_of(db, item.id)
    out.citations, out.state, out.reference = _detail_marks(db, item)
    return out


def _detail_marks(db: Session, item: KbItem) -> tuple[int, str, bool]:
    """issue 1837：条目详情的引用次数、状态与“参考”标签。状态沿对账口径（reconcile.supply_of / is_trusted）：
    依据被替代为“已换版”、废止为“已废止”；实践层现行但不可信为“待认可”（同 gap_status 的 D2 待认可）。"""
    from ..kb import feedback
    from ..kb import panorama as pn
    from ..kb import reconcile

    cites = feedback.item_citations(db, item.doc_id, pn.CITE_DAYS)
    state, reference = _state(db, item, reconcile.load_rules(), utcnow().date())
    return cites, state, reference


def _mounted_to(item: KbItem, onto: Any, control: str, domain: str) -> bool:
    """条目是否挂到指定控制项 / 控制域（知识全景 mounted 口径：别名归一、本体里没有的控制项不算）。"""
    from ..kb import panorama as pn

    mine = [c for c in map(pn._cid, map(str, item.control_ids or ())) if c in onto.controls]
    return any((not control or c == control) and (not domain or onto.controls[c].domain_key == domain) for c in mine)


def pending_ids(db: Session) -> set[str]:
    """待认可条目编号（#2620：知识全景状态行“待认可 N”与条目表“待认可”筛选同一口径 _state）。"""
    from ..kb import reconcile

    rules, today = reconcile.load_rules(), utcnow().date()
    q = select(KbItem).where(KbItem.current_version_id.is_not(None), KbItem.retired.is_(False))
    items = [i for i in db.scalars(q) if kb_meta.layer_of(i.doc_type, i.knowledge_kind or "") == "实践"]
    vers = {v.id: v for v in db.scalars(select(KbVersion).where(KbVersion.id.in_([i.current_version_id for i in items])))} if items else {}
    return {i.doc_id for i in items if _state(db, i, rules, today, vers.get(i.current_version_id))[0] == "待认可"}


def _state(db: Session, item: KbItem, rules: object, today: date, cur: KbVersion | None = None) -> tuple[str, bool]:
    """条目状态与“参考”标签（详情、列表共用一份口径，#2040）。"""
    from ..kb import reconcile

    if cur is None and item.current_version_id:
        cur = db.get(KbVersion, item.current_version_id)
    if cur is None:
        return "已下线" if item.retired else "", False
    reference = "征求意见" in f"{cur.ref_document}{cur.ref_version}{cur.title}"
    if item.retired:
        return "已下线", reference
    s = reconcile.supply_of(item, cur, today, rules)  # type: ignore[arg-type]
    layer = kb_meta.layer_of(item.doc_type, item.knowledge_kind or "")
    if cur.ref_status == "superseded" or cur.ref_replaced_by:
        state = "已换版"
    elif cur.ref_status == "repealed" or (cur.repeal_date is not None and cur.repeal_date <= today):
        state = "已废止"
    elif s.state == "stale":
        state = "待复查"
    elif s.state == "upcoming":
        state = "即将生效"
    elif layer == "实践" and not reconcile.is_trusted(s, layer, rules):
        state = "待认可"
    else:
        state = "现行"
    return state, reference


class UsageOut(BaseModel):
    projects: int
    deliverables: int
    sections: int


@router.get("/items/{doc_id}/usage", response_model=UsageOut)
def item_usage(doc_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if not rv.is_knowledge_user(db, user):
        raise HTTPException(403, "只有知识专家、知识管理员能查看条目的引用情况")
    item = _item(db, doc_id, user)
    return kb_impact.usage_counts(db, item.doc_id)


@router.post("/items/{doc_id}/versions", response_model=VersionOut, status_code=201)
def revise(doc_id: str, body: NewVersionIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    item = _item(db, doc_id, user)
    try:
        v = rv.new_version(db, user, item, VersionContent(**body.content.model_dump()), body.upload_id)
    except rv.ReviewError as e:
        raise _err(e) from e
    return _version_out(db, v, user)


@router.post("/items/{doc_id}/retire", response_model=ItemOut)
def retire(doc_id: str, body: ReasonIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    try:
        return _item_out(db, rv.retire(db, user, _item(db, doc_id, user), body.reason))
    except rv.ReviewError as e:
        raise _err(e) from e


@router.post("/items/{doc_id}/reconfirm", response_model=VersionBrief)
def reconfirm(doc_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    try:
        return _brief(rv.reconfirm(db, user, _item(db, doc_id, user)))
    except rv.ReviewError as e:
        raise _err(e) from e


@router.get("/versions/{version_id}", response_model=VersionOut)
def get_version(version_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return _version_out(db, _version(db, version_id, user), user)


@router.patch("/versions/{version_id}", response_model=VersionOut)
def edit(version_id: int, body: EditIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    try:
        v = rv.edit_draft(db, user, _version(db, version_id, user), body.model_dump(exclude_unset=True, exclude={"base_rev"}),
                          base_rev=body.base_rev)
    except rv.ReviewError as e:
        raise _err(e) from e
    return _version_out(db, v, user)


@router.post("/versions/{version_id}/submit", response_model=VersionOut)
def submit(version_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    try:
        v = rv.submit(db, user, _version(db, version_id, user))
    except rv.ReviewError as e:
        raise _err(e) from e
    return _version_out(db, v, user)


@router.post("/versions/{version_id}/review", response_model=VersionOut)
def do_review(version_id: int, body: ReviewIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    v = _version(db, version_id, user)
    if body.decision == "reject" and not body.comment.strip():      # 六期 A97 续（54-v4 F19）：退回必填理由
        raise HTTPException(422, "退回须写理由：哪里不对、要怎么改")
    try:
        v = rv.review(db, user, v, body.role, body.decision, body.comment)
    except rv.ReviewError as e:
        raise _err(e) from e
    return _version_out(db, v, user)


def _knowledge_only(db: Session, user: User) -> None:
    if not rv.is_knowledge_user(db, user):
        raise HTTPException(403, "只有知识专家、知识管理员能查看")


class ArchiveIn(BaseModel):
    doc_ids: list[str] = Field(min_length=1, max_length=500)


def _archive_err(e: cite_archive.ArchiveError) -> HTTPException:
    return HTTPException(e.status, str(e))


@router.get("/archive/candidates")
def archive_candidates(db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """六期 B80：180 天零引用的归档候选（知识专家、知识管理员可看，知识管理员按批确认）。"""
    _knowledge_only(db, user)
    return {"days": cite_archive.ARCHIVE_DAYS, "items": cite_archive.candidates(db)}


@router.get("/archive")
def archive_list(db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    _knowledge_only(db, user)
    return {"items": cite_archive.archived(db)}


@router.post("/archive")
def archive_confirm(body: ArchiveIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    try:
        return cite_archive.confirm(db, user, body.doc_ids)
    except cite_archive.ArchiveError as e:
        raise _archive_err(e) from e


class ItemBatchIn(BaseModel):
    doc_ids: list[str] = Field(min_length=1, max_length=item_batch.LIMIT)
    action: str = Field(max_length=16)
    to: str = Field("", max_length=64)
    reason: str = Field("", max_length=200)


@router.post("/items/batch", dependencies=[Depends(require_any(KNOWLEDGE_ADMIN))])
def items_batch(body: ItemBatchIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """六期 #1704：知识全景条目列表批量确认 / 退回 / 归档 / 转派，只给知识管理员；逐条按单条规则，办不了的进 skipped。"""
    return item_batch.batch(db, user, body.doc_ids, body.action, to=body.to, reason=body.reason)


@router.post("/archive/{doc_id}/restore")
def archive_restore(doc_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    try:
        return cite_archive.restore(db, user, doc_id)
    except cite_archive.ArchiveError as e:
        raise _archive_err(e) from e


@router.get("/review-queue", response_model=VersionPage)
def review_queue(limit: int = Query(200, ge=1, le=500), offset: int = Query(0, ge=0),
                 batch: str = Query("", max_length=64),
                 db: Session = Depends(get_db), user: User = Depends(current_user)):
    _knowledge_only(db, user)
    stmt = select(KbVersion).where(KbVersion.status == "in_review")
    if batch:                                   # 五期 A93：我的任务按批次聚合的卡点进来，只看该入库批次
        stmt = stmt.where(KbVersion.batch_key == batch)
    return _page(db, stmt.order_by(KbVersion.submitted_at, KbVersion.id), limit, offset)


@router.get("/recheck-queue", response_model=VersionPage)
def recheck_queue(limit: int = Query(200, ge=1, le=500), offset: int = Query(0, ge=0),
                  batch: str = Query("", max_length=64),
                  db: Session = Depends(get_db), user: User = Depends(current_user)):
    """单人发布、待另一位知识专家补复审的已发布版本（工作台“补复审”待办的落点）。"""
    _knowledge_only(db, user)
    stmt = select(KbVersion).where(KbVersion.status == "published", KbVersion.single_review.is_(True))
    if batch:
        stmt = stmt.where(KbVersion.batch_key == batch)
    return _page(db, stmt.order_by(KbVersion.id), limit, offset)


@router.get("/samples")
def samples(batch: str = Query("", max_length=64), db: Session = Depends(get_db),
            user: User = Depends(current_user)) -> dict:
    _knowledge_only(db, user)
    rows = [v for v in autopublish.sample_queue(db) if not batch or v.batch_key == batch]
    return {**autopublish.sample_stats(db), "agent": autopublish.sample_stats(db, autopublish.AGENT), "items": [_version_out(db, v, user) for v in rows]}


@router.get("/ingest/exceptions")
def ingest_exceptions(db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """例外清单（#1222）：入库流水线唯一的人工入口，限知识专家、知识管理员。"""
    from ..kb import ingest_run

    _knowledge_only(db, user)
    return {"items": ingest_run.exceptions(db)}


class IngestRetryIn(BaseModel):
    batch: str = Field(min_length=1, max_length=64)


@router.post("/ingest/exceptions/retry", dependencies=[Depends(require_any(KNOWLEDGE_ADMIN))])
def ingest_retry(body: IngestRetryIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """#1860：例外清单里重新提交一个“入库出错”的批次（排 kb.ingest_run），限知识管理员。"""
    from ..kb import ingest_run

    job_id = ingest_run.retry_batch(db, body.batch, user.username)
    if job_id is None:
        raise HTTPException(404, "这个批次不在入库出错状态")
    return {"job_id": job_id}


class IngestResolveIn(BaseModel):
    decision: str = Field(pattern="^(source|withdraw|release)$")
    source: str = Field("", max_length=300)
    ref_code: str = Field("", max_length=100)


@router.post("/ingest/exceptions/{version_id}/resolve", dependencies=[Depends(require_any(KNOWLEDGE_ADMIN))])
def ingest_resolve(version_id: int, body: IngestResolveIn, db: Session = Depends(get_db),
                   user: User = Depends(current_user)) -> dict:
    """AC-kact-16：例外清单逐条补来源 / 撤回 / 放行，限知识管理员。"""
    from ..kb import ingest_run

    v = db.get(KbVersion, version_id)
    if v is None:
        raise HTTPException(404, "这个版本不在例外清单里")
    try:
        status = ingest_run.resolve(db, v, user.username, body.decision, body.source, body.ref_code)
    except ingest_run.ResolveError as e:
        raise HTTPException(e.status, str(e)) from e
    except rv.ReviewError as e:
        raise _err(e) from e
    return {"status": status, "doc_id": v.item.doc_id}


class IngestBatchIn(BaseModel):
    """#2040 例外清单批量条：确认 = 按 Agent 建议放行，退回 = 撤回；ids 为例外编号（V+版本号）。"""
    action: str = Field(pattern="^(confirm|return)$")
    ids: list[str] = Field(min_length=1, max_length=50)


BATCH_DECISIONS = {"confirm": "release", "return": "withdraw"}


@router.post("/ingest/exceptions/batch", dependencies=[Depends(require_any(KNOWLEDGE_ADMIN))])
def ingest_batch(body: IngestBatchIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """#2040：例外清单批量 确认 / 退回，逐条走 resolve（同一份发布前检查与审计），限知识管理员。
    只处理版本例外（V+版本号）；批次例外（B-…）与处理失败的逐条写进 skipped，不中断其余。"""
    from ..kb import ingest_run

    done: list[str] = []
    skipped: list[dict] = []
    for rid in dict.fromkeys(body.ids):
        vid = rid[1:] if rid.startswith("V") else ""
        v = db.get(KbVersion, int(vid)) if vid.isdigit() else None
        if v is None:
            skipped.append({"id": rid[:64], "reason": "不是版本例外，请逐条处理"})
            continue
        try:
            ingest_run.resolve(db, v, user.username, BATCH_DECISIONS[body.action])
        except (ingest_run.ResolveError, rv.ReviewError) as e:
            db.rollback()
            skipped.append({"id": rid, "reason": str(e)[:200]})
            continue
        done.append(rid)
    return {"done": done, "skipped": skipped}


class AgreeAgentIn(BaseModel):
    version_ids: list[int] = Field(min_length=1, max_length=agree_agent.LIMIT)
    comment: str = Field("", max_length=500)


@router.post("/versions/agree-agent")
def agree_agent_batch(body: AgreeAgentIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """六期 #2227（总成 6.5 步 7、6.0 第 5 条）：在审与待抽检版本批量“同意 Agent 意见”，限知识专家、知识管理员；
    逐条走 review / sample_check，Agent 拿不准、冲突与逐条规则拒绝的写进 skipped。返回与例外清单批量条同形。"""
    _knowledge_only(db, user)
    return agree_agent.batch(db, user, body.version_ids, body.comment)


@router.post("/versions/{version_id}/sample", response_model=VersionOut)
def sample(version_id: int, body: SampleIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    try:
        v = autopublish.sample_check(db, user, _version(db, version_id, user), body.decision, body.comment)
    except rv.ReviewError as e:
        raise _err(e) from e
    return _version_out(db, v, user)


def _search_error(e: kb_search.SearchError):
    return HTTPException(e.status, e.detail)


@router.get("/search")
def search(q: str = Query("", max_length=500), layer: str = "", product: str = "", stage: str = "",
           doc_type: str = "", limit: int = Query(8, ge=1, le=20), archived: bool = False,
           db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    try:
        return kb_search.search(db, user, q, layer=layer, product=product, stage=stage, doc_type=doc_type,
                                limit=limit, source="user",      # #905：顾问本人检索才进需求发现
                                include_archived=archived)       # 六期 B80：默认不含已归档条目
    except kb_search.SearchError as e:
        raise _search_error(e) from e


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    history: list[dict] = Field(default_factory=list, max_length=12)   # 本次页面里前几轮问答 [{role, content}]


@router.post("/ask")
def ask(body: AskIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """五期 A63：公司知识问答（只用公司知识库，不带项目资料），app/kb/ask.py。"""
    try:
        return kb_ask.ask(db, user, body.question, body.history)
    except kb_ask.AskError as e:
        raise HTTPException(e.status, e.detail) from e


@router.get("/basis")
def basis(q: str = Query("", max_length=500), ref_document: str = Query("", max_length=200),
          limit: int = Query(5, ge=1, le=20), db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    try:
        return kb_search.basis(db, user, q, ref_document=ref_document, limit=limit, source="user")
    except kb_search.SearchError as e:
        raise _search_error(e) from e



@router.get("/meta")
def meta_options() -> dict:
    m = kb_meta
    return {"layers": m.LAYERS, "domains": m.DOMAINS, "products": m.PRODUCTS, "industries": list(m.INDUSTRIES), "stages": list(m.STAGES),
            "doc_types": m.DOC_TYPES, "capabilities": list(m.CAPABILITIES), "classifications": m.CLASSIFICATIONS,
            "source_types": m.SOURCE_TYPES, "visible_roles": m.VISIBLE_ROLES, "ref_statuses": m.REF_STATUSES,
            "version_statuses": m.VERSION_STATUSES}


@router.get("/versions", response_model=list[VersionRow])
def list_versions(status: str = Query("", max_length=16), mine: bool = False,
                  limit: int = Query(200, ge=1, le=500), offset: int = Query(0, ge=0),
                  db: Session = Depends(get_db), user: User = Depends(current_user)):
    _knowledge_only(db, user)
    stmt = select(KbVersion).order_by(KbVersion.id.desc())
    if status:
        stmt = stmt.where(KbVersion.status == status)
    if mine:
        stmt = stmt.where(KbVersion.created_by == user.username)
    return _page(db, stmt, limit, offset).items


# 知识健康里只给知识专家、知识管理员的逐条明细（五期 A52）
KB_STATS_DETAIL = ("feedback", "calibration", "repeated_zero_hit_questions_30d", "contributors")


@router.get("/stats")
def stats(db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """知识健康（设计稿 06；五期 A52 起所有业务角色只读）。“零命中检索”只有次数：审计不记检索词原文，看不到具体问题。

    非知识专家、知识管理员只拿计数（覆盖矩阵、缺口、就绪类计数），不含逐条明细：顾问反馈条目、专家校准、
    重复零命中问题、贡献者。"""
    from datetime import timedelta

    from sqlalchemy import func

    from ..core.db import utcnow
    from ..models import AuditLog

    knowledge = rv.is_knowledge_user(db, user)
    live = (select(KbItem, KbVersion).join(KbVersion, KbItem.current_version_id == KbVersion.id)
            .where(KbItem.retired.is_(False), KbVersion.status == "published"))
    rows = db.execute(live).all()
    by_source: dict[str, int] = {}
    coverage: dict[str, dict[str, int]] = {}
    products = labels.products_of(db, [item.id for item, _ in rows])
    for item, v in rows:
        by_source[v.source_type] = by_source.get(v.source_type, 0) + 1
        for code in products.get(item.id, [item.product]):          # 按产品标签计数（B15）
            coverage.setdefault(code, {}).setdefault(item.stage, 0)
            coverage[code][item.stage] += 1
    month_ago = utcnow() - timedelta(days=30)
    searches = db.scalars(select(AuditLog.detail).where(AuditLog.action.in_(("kb.search", "kb.basis")),
                                                       AuditLog.result == "allowed", AuditLog.at >= month_ago)).all()
    zero = sum(1 for d in searches if '"results": 0' in (d or ""))
    from ..kb import feedback as kb_feedback
    from ..kb import agent_sample, auto_renew, autopublish, kbmap
    from ..services import calibration

    # #1960：护栏抽检不通过率与自动发布暂停门禁同源（autopublish.sample_stats，各类最近窗口、pending 与 #1675
    # 作废旧版不计），platform 平台核验 + agent 知识审核 Agent 合计并给分项；只出计数
    spot = {k: autopublish.sample_stats(db, k) for k in (autopublish.PLATFORM, autopublish.AGENT)}
    guard_spot = {"checked": sum(x["checked"] for x in spot.values()), "failed": sum(x["failed"] for x in spot.values()),
                  **{k: {"checked": x["checked"], "failed": x["failed"]} for k, x in spot.items()}}

    out = {
        **kbmap.overview(db, [(item, v) for item, v in rows], month_ago),
        "feedback": kb_feedback.health(db),        # 四期 A17：顾问反馈进知识健康
        "archive": cite_archive.summary(db),       # 六期 B80：180 天零引用归档候选与已归档数（不判红绿）
        "calibration": calibration.summary(db),    # 五期 B32：专家与 Agent 一致率
        "renew": auto_renew.summary(db),            # #1188 D27：近 30 天到期续期 / 转复核计数（运营指标“保鲜”）
        "guard_spot": guard_spot,                  # #1960：运营指标“护栏抽检不通过率”
        # #2456 B：运营指标“专家一致率”近 30 天（依据层家族 Agent 抽检；非依据层人工抽检另列），只出计数
        "expert_agreement": {"days": 30, **agent_sample.agreement(db, month_ago, utcnow() + timedelta(seconds=1))},
        "published": len(rows),
        "by_source": by_source,
        "coverage": coverage,
        "review_due": len(rv.review_due(db, 0)),
        "review_due_30d": len(rv.review_due(db, 30)),
        "in_review": db.scalar(select(func.count()).select_from(KbVersion).where(KbVersion.status == "in_review")),
        "drafts": db.scalar(select(func.count()).select_from(KbVersion).where(KbVersion.status == "draft")),
        "retired": db.scalar(select(func.count()).select_from(KbItem).where(KbItem.retired.is_(True))),
        "published_30d": db.scalar(select(func.count()).select_from(KbVersion)
                                   .where(KbVersion.published_at >= month_ago)),
        # #2443：知识运营页头“本周入库”（近 7 天发布，与 published_30d 同口径）
        "published_7d": db.scalar(select(func.count()).select_from(KbVersion)
                                  .where(KbVersion.published_at >= utcnow() - timedelta(days=7))),
        "searches_30d": len(searches),
        "zero_hit_searches_30d": zero,
    }
    if not knowledge:
        for k in KB_STATS_DETAIL:
            out.pop(k, None)
    return out
