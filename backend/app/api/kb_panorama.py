"""知识全景接口（六期 A141，app/kb/panorama.py；docs/知识中心整体架构.md 第三屏）。全部业务角色只读：

- GET /api/kb/panorama?view=ontology|product&product=&industry=&region=&as_of=：12 域 × 4 层、控制项·检查点、近 30 天新增、
  映射覆盖、类型构成、90 天累计、引用 · 复用（按累计引用取前 5 条与最后引用日、零引用条数，K3）；totals.unmounted（未挂载数）只给业务负责人、知识专家、知识管理员，顾问不返回；
- GET /api/kb/panorama/domains/{key}：域下控制项（各层条数、对应条款、用到的产品、近 90 天引用数）；
- GET /api/kb/panorama/controls/{id}：检查点与条目（编号、标题、层、来源级别、版本、复审日、引用数；不含正文）；
- GET /api/kb/panorama/find?q=：按控制项、条目编号、标准条款号反查。
- GET /api/kb/panorama/items/{doc_id}/relations：条目关系（O9，实施 / 佐证 / 细化 / 取代）；产品视图选能力视角时总览带 capabilities（O8）。
- POST /api/kb/panorama/items/{doc_id}/relations {relation, to}：建立本条目 → to 的关系（#1695，只限知识管理员，同下线条目）；
  “取代”时 to 降为已被替代（本条还没发布则等发布后生效，#1717），在途交付件经 kb_impact 出“依据已换版 · 看勘误”，已签件走 A134 勘误卡（controls.relate_items）。
引用数只有计数、不含项目；受限条目对顾问不列标题（同 review.can_view）。
"""
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db, utcnow
from ..core.permissions import KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT, PROJECT_LEAD, require_business, roles_of
from ..kb import cite_archive, controls, feedback, ontology, reconcile
from ..kb import refs as kb_refs
from ..kb import panorama as pn
from ..kb import review as rv
from ..models import User

router = APIRouter(prefix="/api/kb/panorama", tags=["kb"], dependencies=[Depends(require_business)])
UNMOUNTED_ROLES = {PROJECT_LEAD, KNOWLEDGE_EXPERT, KNOWLEDGE_ADMIN}


def _scope(db: Session, view: str, product: str | None, industry: str | None, region: str | None,
           as_of: date | None) -> tuple[ontology.Ontology, list[pn.Row], set[str] | None]:
    onto = ontology.load()
    in_view = None
    if view == "product":
        try:
            in_view = pn.view_controls(product or "", onto)
        except (KeyError, ValueError):
            raise HTTPException(404, "没有这个产品") from None
    return onto, pn.filter_rows(pn.load_rows(db), industry=industry, region=region, as_of=as_of), in_view


def _citations(db: Session) -> dict[str, int]:
    return {x["doc_id"]: x["citations"] for x in feedback.stats(db, pn.CITE_DAYS)["items"]}


@router.get("")
def get_panorama(view: str = Query("ontology", pattern="^(ontology|product)$"), product: str | None = Query(None, max_length=16),
                 industry: str | None = Query(None, max_length=32), region: str | None = Query(None, max_length=16),
                 as_of: date | None = None, db: Session = Depends(get_db),
                 user: User = Depends(current_user)) -> dict[str, Any]:
    from ..products import config

    onto, rows, in_view = _scope(db, view, product, industry, region, None)
    from .kb_items import pending_ids

    out = pn.aggregate(rows, onto, pn.mappings_doc(), today=utcnow().date(), as_of=as_of, in_view=in_view,
                       pending=pending_ids(db))
    if not roles_of(db, user.id) & UNMOUNTED_ROLES:
        out["totals"].pop("unmounted")
    ref = as_of or utcnow().date()
    out["reuse"] = pn.reuse([r for r in rows if r.created <= ref and (in_view is None or set(pn.mounted(r, onto)) & in_view)],
                            cite_archive.citations(db), knowledge=rv.is_knowledge_user(db, user))
    cat = config.catalog()
    # O8（总成 v3.5 6.9 第 3 条）：产品视图所选视角为能力时，另按能力项展开（同一批条目，只换分组）
    kind = cat.products[product].view_kind if view == "product" and product in cat.products else "依据"
    if kind == "能力" and in_view is not None:
        out["capabilities"] = pn.capabilities(rows, onto, in_view, as_of=as_of)
    return {**out, "view": view, "product": product if view == "product" else None, "view_kind": kind,
            "filters": {"industry": industry, "region": region},
            "options": {"products": [{"code": p.code, "name": p.name} for p in cat.products.values()],
                        "industries": sorted(cat.industries), "regions": reconcile.REGION_NAMES}}


@router.get("/domains/{key}")
def get_domain(key: str, view: str = Query("ontology", pattern="^(ontology|product)$"),
               product: str | None = Query(None, max_length=16), industry: str | None = Query(None, max_length=32),
               region: str | None = Query(None, max_length=16), as_of: date | None = None,
               db: Session = Depends(get_db)) -> dict[str, Any]:
    onto, rows, in_view = _scope(db, view, product, industry, region, as_of)
    out = pn.domain_detail(rows, onto, pn.mappings_doc(), key.upper(), citations=_citations(db), in_view=in_view)
    if out is None:
        raise HTTPException(404, "没有这个控制域")
    # #2005：控制项“状态”列与健康总览同一口径（产品视图按所选产品，本体视图按全部产品）
    slots = reconcile.control_slots(db, [product.upper()] if view == "product" and product else None, industry, region)
    states = reconcile.states_by_control(slots)
    for c in out["controls"]:
        c["state"] = states.get(c["id"])
    # #2620（#2619 kdom，负责人 01-02“环按控制项计数”）：控制项状态环与 4 层覆盖颜色由后端给，前端不再累加
    names = ("可写", "勉强", "不能写")
    out["state_counts"] = {**{k: sum(c["state"] == k for c in out["controls"]) for k in names},
                           "未定义": sum(c["state"] not in names for c in out["controls"])}
    out["layer_states"] = reconcile.layer_states(slots, [c["id"] for c in out["controls"]])
    return out


@router.get("/controls/{cid}")
def get_control(cid: str, industry: str | None = Query(None, max_length=32), region: str | None = Query(None, max_length=16),
                as_of: date | None = None, db: Session = Depends(get_db),
                user: User = Depends(current_user)) -> dict[str, Any]:
    onto, rows, _ = _scope(db, "ontology", None, industry, region, as_of)
    out = pn.control_detail(rows, onto, cid.upper(), citations=_citations(db), knowledge=rv.is_knowledge_user(db, user))
    if out is None:
        raise HTTPException(404, "没有这个控制项")
    return out


@router.get("/find")
def find(q: str = Query(..., min_length=1, max_length=64), db: Session = Depends(get_db)) -> dict[str, Any]:
    return {"q": q, "hits": pn.find(pn.load_rows(db), ontology.load(), pn.mappings_doc(), q)}


@router.get("/items/{doc_id}/relations")
def get_relations(doc_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict[str, Any]:
    """O9（总成 v3.5 6.9 第 4 条）：条目之间的关系（实施 / 佐证 / 细化 / 取代，含指进来的）；对方看不到的只计数。"""
    from ..models import KbItem

    ref = kb_refs.resolve(db, [doc_id]).get(doc_id)          # 现行编号或别名（B15），同条目详情
    item = db.get(KbItem, ref.item_id) if ref else None
    if item is None or not rv.can_view(db, user, item):
        raise HTTPException(404, "没有这个条目")
    return pn.relations(db, item, can_view=lambda i: rv.can_view(db, user, i))


class RelationIn(BaseModel):
    relation: str = Field(min_length=1, max_length=8)
    to: str = Field(min_length=1, max_length=64)


@router.post("/items/{doc_id}/relations")
def post_relation(doc_id: str, body: RelationIn, db: Session = Depends(get_db),
                  user: User = Depends(current_user)) -> dict[str, Any]:
    """#1695（总成 6.7 触发“条目关系变更”）：知识管理员在条目详情建立关系（编号或别名均可，按现行编号落库）；幂等。"""
    if KNOWLEDGE_ADMIN not in roles_of(db, user.id):
        raise HTTPException(403, "只有知识管理员能建立条目关系")
    refs = kb_refs.resolve(db, [doc_id, body.to])
    src, dst = refs.get(doc_id), refs.get(body.to)
    if src is None or dst is None:
        raise HTTPException(404, "没有这个条目")
    try:
        return controls.relate_items(db, src.doc_id, body.relation, dst.doc_id, actor=user.username)
    except controls.ControlDataError as e:
        raise HTTPException(422, str(e)) from e
