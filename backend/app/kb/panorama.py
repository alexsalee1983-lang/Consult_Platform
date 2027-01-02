"""知识全景（六期 A141，docs/知识中心整体架构.md 第三屏“知识全景”，示意 design/screens/53）。

回答“库里有什么”：12 统一控制域 × 知识层（依据 / 方法 / 实践 / 样例 + 行业参考）条数、每域控制项·检查点数、
近 30 天新增、标准映射覆盖、类型构成、90 天累计；下钻 控制域 → 控制项 → 检查点与条目（到标题为止，不出正文）。
只表数量不表好坏（能不能写看健康总览 B70）；不做基线对照，“对照某日”按条目入库时间回看（之后下线的不回补）。

- 条目：已发布、未下线的现行版本；条目挂哪个域按 control_ids（检查点编号取前三段）→ 统一本体主域（ontology.py），
  一个条目挂多个控制项时每个域只算一次；没挂或挂了本体里没有的编号算“未挂载”。
- 知识层：依据、方法、实践、样例四层 + 行业参考（O7，meta.layer_of 唯一口径）。
- 映射覆盖：视图内控制项中，在 mappings_v0.yaml 里对应到该组框架任一条款的比例（条款全集不在库内，按控制项口径算）。
- 只读文件和已有表，不建表、不调模型；资质边界：映射只用于差距分析定位依据，不代表测评或认证的判定。
"""
from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import meta, ontology, precedence, slot_spec

LAYERS = tuple(meta.KNOWLEDGE_LAYERS)
layer_of = meta.layer_of
FW_GROUPS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("MLPS", "等保 2.0", ("MLPS", "MLPS_ICS", "MLPS_CLOUD")),
    ("REG", "行业监管", ("BNK_ITRM", "BNK_BCM", "BNK_OUTS", "PBOC_IR", "PWR_SCADA", "PWR_NSM")),
    ("ISO", "ISO 27001", ("ISO27001",)),
    ("CSF", "NIST CSF", ("CSF",)),
)
LEVELS = ("S1", "S2", "S3", "公司实践", "S4")
NEW_DAYS, GROWTH_DAYS, CITE_DAYS, STEP_DAYS = 30, 90, 90, 7
INDUSTRY_TYPE = "行业参考要点"
MAX_ITEMS, MAX_HITS = 200, 20


@dataclass(frozen=True)
class Row:
    doc_id: str
    title: str
    doc_type: str
    kind: str
    controls: tuple[str, ...]
    industries: tuple[str, ...]
    jurisdiction: str
    created: date
    level: str
    version: int
    review_date: date | None
    restricted: bool
    visible_roles: tuple[str, ...]


def mappings_doc() -> Mapping[str, Any]:
    return slot_spec._load(slot_spec._root(None))[1]


def catalog() -> Mapping[str, Mapping[str, Any]]:
    return slot_spec._load(slot_spec._root(None))[0]


def _cid(ref: str) -> str:
    return ".".join(str(ref).strip().upper().split(".")[:3])


def mounted(r: Row, onto: ontology.Ontology) -> tuple[str, ...]:
    return tuple(dict.fromkeys(c for c in map(_cid, r.controls) if c in onto.controls))


def load_rows(db: Session) -> list[Row]:
    from ..models import KbItem, KbVersion

    # #1652：每请求一次，只取列表要的列（不读正文、不逐条懒加载条目），一条 SQL 取齐
    q = (select(KbItem.doc_id, KbVersion.title, KbItem.doc_type, KbItem.knowledge_kind, KbItem.control_ids,
                KbItem.industries, KbItem.jurisdiction, KbItem.created_at, KbVersion.ref_document, KbVersion.ref_code,
                KbVersion.source_type, KbItem.layer, KbVersion.version, KbVersion.review_date, KbItem.classification,
                KbItem.visible_roles)
         .join(KbVersion, KbItem.current_version_id == KbVersion.id)
         .where(KbItem.retired.is_(False), KbVersion.status == "published"))
    out = []
    for (doc_id, title, doc_type, kind, controls, industries, juris, created, ref_doc, ref_code, src, layer, version,
         review, cls, roles) in db.execute(q).tuples():
        level = precedence.tier_of(ref_document=ref_doc, ref_code=ref_code, source_type=src, layer=layer)
        out.append(Row(doc_id, title, doc_type, kind or "", tuple(map(str, controls or ())),
                       tuple(map(str, industries or ())), juris or "CN", created.date(), level, version, review,
                       cls == "restricted", tuple(roles or ())))
    return out


def filter_rows(rows: Iterable[Row], *, industry: str | None = None, region: str | None = None,
                as_of: date | None = None) -> list[Row]:
    return [r for r in rows
            if (not industry or not r.industries or industry in r.industries or "通用" in r.industries)
            and (not region or (r.jurisdiction or "CN") == region)
            and (as_of is None or r.created <= as_of)]


def view_controls(product: str, onto: ontology.Ontology) -> set[str]:
    """产品视图选中的控制项；没有这个产品时抛 KeyError。"""
    from ..products import config

    prod = config.catalog().products[product]
    return {s.id for s in ontology.view_of(prod, onto).controls}


def products_using(onto: ontology.Ontology) -> dict[str, list[str]]:
    from ..products import config

    out: dict[str, set[str]] = {}
    for code, prod in config.catalog().products.items():
        try:
            ids = {s.id for s in ontology.view_of(prod, onto).controls}
        except ValueError:
            ids = set()
        for cid in ids:
            out.setdefault(cid, set()).add(code)
    for cid, c in onto.controls.items():
        out.setdefault(cid, set()).add(c.product)
    return {k: sorted(v) for k, v in out.items()}


def _fw_clauses(mdoc: Mapping[str, Any], cid: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for r in (mdoc.get("mappings") or {}).get(cid) or []:
        for key, _, fws in FW_GROUPS:
            if r.get("fw") in fws:
                out.setdefault(key, []).append(str(r.get("clause", "")))
    return out


def _pct(a: int, b: int) -> int:
    return round(a * 100 / b) if b else 0


def aggregate(rows: list[Row], onto: ontology.Ontology, mdoc: Mapping[str, Any], *, today: date,
              as_of: date | None = None, in_view: set[str] | None = None,
              pending: set[str] | None = None) -> dict[str, Any]:
    """pending：待认可条目编号（#2620，总成 6.1 ①状态行“待认可 N”，与条目表“待认可”筛选同一口径）；不给则不出该数。"""
    ref = as_of or today
    everything = rows
    rows = [r for r in rows if r.created <= ref]
    ctl = {k: c for k, c in onto.controls.items() if in_view is None or k in in_view}
    since = ref - timedelta(days=NEW_DAYS)
    cells: dict[str, Counter[str]] = {d.key: Counter() for d in onto.domains}
    new: Counter[str] = Counter()
    counted: list[Row] = []
    unmounted = 0
    for r in rows:
        m = mounted(r, onto)
        mine = [c for c in m if c in ctl]
        if not m:
            unmounted += 1
        if in_view is not None and not mine:
            continue
        counted.append(r)
        for dom in {onto.controls[c].domain_key for c in mine}:
            cells[dom][layer_of(r.doc_type, r.kind)] += 1
            if r.created > since:
                new[dom] += 1
    domains = [{"key": d.key, "name": d.name, "cells": {ly: cells[d.key][ly] for ly in LAYERS},
                "controls": sum(1 for c in ctl.values() if c.domain_key == d.key),
                "checkpoints": sum(len(c.checkpoints) for c in ctl.values() if c.domain_key == d.key),
                "in_view": sum(1 for c in ctl.values() if c.domain_key == d.key) if in_view is not None else None,
                "new_30d": new[d.key]} for d in onto.domains]
    if as_of is not None:   # #2565（总成 6.1 ③）：对照某日每格给 delta = 现状 − 对照日（按入库时间回看，之后下线的不回补）
        now = _layer_counts([r for r in everything if r.created <= today], onto, ctl, in_view)
        for d in domains:
            d["delta"] = {ly: now[d["key"]][ly] - d["cells"][ly] for ly in LAYERS}
    levels = Counter(r.level for r in counted)
    types = Counter(INDUSTRY_TYPE if r.kind == "industry" else meta.DOC_TYPES.get(r.doc_type, r.doc_type) for r in counted)
    coverage = []
    fw = {cid: _fw_clauses(mdoc, cid) for cid in ctl}   # #1652：每控制项算一次，不按框架组重复算
    for key, label, _ in FW_GROUPS:
        hit = [cid for cid in ctl if fw[cid].get(key)]
        clauses = {c for cid in hit for c in fw[cid][key]}
        coverage.append({"key": key, "label": label, "rate": _pct(len(hit), len(ctl)), "controls": len(hit),
                         "clauses": len(clauses)})
    # #2620（总成 6.1 右栏“标准映射”环：…… / 未映射）：一个框架组都没映射到的控制项
    bare = sum(1 for cid in ctl if not any(fw[cid].get(k) for k, _, _ in FW_GROUPS))
    coverage.append({"key": "UNMAPPED", "label": "未映射", "rate": _pct(bare, len(ctl)), "controls": bare, "clauses": 0})
    days = sorted({ref - timedelta(days=n) for n in range(GROWTH_DAYS, -1, -STEP_DAYS)} | {ref})
    growth = [{"date": d.isoformat(), "n": sum(1 for r in counted if r.created <= d)} for d in days]
    return {
        "as_of": as_of.isoformat() if as_of else None, "layers": list(LAYERS), "domains": domains,
        "totals": {"items": len(counted), "controls": len(ctl), "checkpoints": sum(len(c.checkpoints) for c in ctl.values()),
                   "mounted_rate": _pct(len(rows) - unmounted, len(rows)), "unmounted": unmounted,
                   "new_30d": sum(1 for r in counted if r.created > since),
                   "levels": _shares(levels, len(counted)),
                   **({"pending": sum(1 for r in counted if r.doc_id in pending)} if pending is not None else {})},
        "coverage": coverage,
        "types": [{"label": k, "n": n} for k, n in types.most_common()],
        "growth": growth,
    }


def _layer_counts(rows: Iterable[Row], onto: ontology.Ontology, ctl: Mapping[str, Any],
                  in_view: set[str] | None) -> dict[str, Counter[str]]:
    """域 → 知识层 → 条数，与 aggregate 的 cells 同一口径（只算挂到视图内控制项的条目）。"""
    cells: dict[str, Counter[str]] = {d.key: Counter() for d in onto.domains}
    for r in rows:
        mine = [c for c in mounted(r, onto) if c in ctl]
        for dom in {onto.controls[c].domain_key for c in mine}:
            cells[dom][layer_of(r.doc_type, r.kind)] += 1
    return cells


def _shares(c: Counter[str], total: int) -> dict[str, int]:
    """来源级别占比（整数百分比，合计 100；没有条目时全 0）。"""
    if not total:
        return dict.fromkeys(LEVELS, 0)
    raw = {k: c[k] * 100 / total for k in LEVELS}
    out = {k: int(v) for k, v in raw.items()}
    for k in sorted(LEVELS, key=lambda k: raw[k] - out[k], reverse=True)[:100 - sum(out.values())]:
        out[k] += 1
    return out


def can_see(r: Row, knowledge: bool) -> bool:
    return knowledge or not r.restricted or "consultant" in r.visible_roles


REUSE_TOP = 5


def reuse(rows: list[Row], cites: Mapping[str, Any], *, knowledge: bool, limit: int = REUSE_TOP,
          now: datetime | None = None) -> dict[str, Any]:
    """K3（#1228，54-v4 知识全景“引用 · 复用”）：视图内条目按累计引用次数取前 limit 条（编号、标题、次数、最后引用日），
    另计零引用条数。cites 为 cite_archive.citations（现行编号 → Cite）；受限条目对非知识角色不列。只出计数，不含项目。
    #2005（60-v10“引用与复用”三数，同一批可见条目）：cited_30d 近 30 天有效引用次数（核对得上的章节引用 + 顾问对话引用）；
    reuse_rate 被引用过的条目 ÷ 可见条目（%）；top10_share 累计引用最多的前 10% 条目（至少 1 条）占全部引用（%），没有引用为 None。"""
    seen = [r for r in rows if can_see(r, knowledge)]
    hit = sorted((r for r in seen if (c := cites.get(r.doc_id)) and c.count),
                 key=lambda r: (-cites[r.doc_id].count, r.doc_id))
    top = [{"doc_id": r.doc_id, "title": r.title, "citations": cites[r.doc_id].count,
            "last_cited": cites[r.doc_id].last.date().isoformat() if cites[r.doc_id].last else None} for r in hit[:limit]]
    since = (now or datetime.now(UTC)) - timedelta(days=NEW_DAYS)
    total = sum(cites[r.doc_id].count for r in hit)
    head = sum(cites[r.doc_id].count for r in hit[:max(1, math.ceil(len(seen) / 10))])
    return {"top": top, "zero": len(seen) - len(hit),
            "cited_30d": sum(1 for r in hit for t in cites[r.doc_id].times if t >= since),
            "reuse_rate": _pct(len(hit), len(seen)), "top10_share": _pct(head, total) if total else None}


def domain_detail(rows: list[Row], onto: ontology.Ontology, mdoc: Mapping[str, Any], key: str, *,
                  citations: Mapping[str, int], in_view: set[str] | None = None) -> dict[str, Any] | None:
    dom = next((d for d in onto.domains if d.key == key), None)
    if dom is None:
        return None
    names = catalog()
    using = products_using(onto)
    by_ctl: dict[str, list[Row]] = {}
    for r in rows:
        for c in mounted(r, onto):
            by_ctl.setdefault(c, []).append(r)
    out = []
    for cid, c in onto.controls.items():
        if c.domain_key != key or (in_view is not None and cid not in in_view):
            continue
        mine = by_ctl.get(cid, [])
        cl = _fw_clauses(mdoc, cid)
        out.append({"id": cid, "name": str((names.get(cid) or {}).get("name", "")), "products": using.get(cid, []),
                    "clauses": {k: cl.get(k, [])[:3] for k in ("MLPS", "ISO", "CSF")},
                    "cells": {ly: sum(1 for r in mine if layer_of(r.doc_type, r.kind) == ly) for ly in LAYERS},
                    "checkpoints": len(c.checkpoints),
                    "citations": sum(citations.get(r.doc_id, 0) for r in mine)})
    out.sort(key=lambda x: (-x["citations"], x["id"]))
    seen = {r.doc_id: r for x in out for r in by_ctl.get(x["id"], [])}
    items = set(seen)
    # #2620：本域 4 层合计按条目去重（一条挂多个控制项只计一次），前端不再把各控制项 cells 相加
    layers = Counter(layer_of(r.doc_type, r.kind) for r in seen.values())
    return {"key": dom.key, "name": dom.name, "controls": out, "items": len(items),
            "layers": {ly: layers[ly] for ly in LAYERS},
            "checkpoints": sum(x["checkpoints"] for x in out),
            "products": sorted({p for x in out if sum(x["cells"].values()) for p in x["products"]})}


def control_detail(rows: list[Row], onto: ontology.Ontology, cid: str, *, citations: Mapping[str, int],
                   knowledge: bool) -> dict[str, Any] | None:
    c = onto.controls.get(cid)
    if c is None:
        return None
    raw = catalog().get(cid) or {}
    cps = [{"id": f"{cid}.{cp.get('id')}", "objective": str(cp.get("objective", ""))} for cp in raw.get("checkpoints") or []]
    items = [{"doc_id": r.doc_id, "title": r.title, "layer": layer_of(r.doc_type, r.kind), "level": r.level,
              "version": r.version, "review_date": r.review_date.isoformat() if r.review_date else "",
              "citations": citations.get(r.doc_id, 0)}
             for r in rows if cid in mounted(r, onto) and can_see(r, knowledge)]
    items.sort(key=lambda x: (LAYERS.index(x["layer"]), -x["citations"], x["doc_id"]))
    return {"id": cid, "name": str(raw.get("name", "")), "domain": c.domain_key, "checkpoints": cps,
            "items": items[:MAX_ITEMS], "total": len(items)}


def find(rows: list[Row], onto: ontology.Ontology, mdoc: Mapping[str, Any], q: str) -> list[dict[str, Any]]:
    """按控制项编号、条目编号、标准条款号反查到控制项。"""
    q = q.strip()
    if not q:
        return []
    up, tokens = q.upper(), set(q.replace("，", " ").split())
    names = catalog()
    hits: list[dict[str, Any]] = []

    def add(kind: str, cid: str, label: str) -> None:
        if cid in onto.controls and len(hits) < MAX_HITS and not any(h["control"] == cid and h["kind"] == kind for h in hits):
            hits.append({"kind": kind, "control": cid, "name": str((names.get(cid) or {}).get("name", "")),
                         "domain": onto.controls[cid].domain_key, "label": label})

    for r in rows:
        if r.doc_id.upper() == up:
            for cid in mounted(r, onto):
                add("item", cid, r.doc_id)
    for cid in onto.controls:
        if up in cid:
            add("control", cid, cid)
    fws = mdoc.get("frameworks") or {}
    for cid, rs in (mdoc.get("mappings") or {}).items():
        for m in rs or []:
            clause = str(m.get("clause", ""))
            if clause and (clause == q or clause in tokens):
                add("clause", str(cid), f"{(fws.get(m.get('fw')) or {}).get('name', m.get('fw'))} {clause}")
    return hits


def capabilities(rows: list[Row], onto: ontology.Ontology, in_view: set[str], *, as_of: date | None = None) -> list[dict[str, Any]]:
    """O8（总成 v3.5 6.9 第 3 条）：产品视图选能力视角时，知识全景按能力项展开——
    能力项挂的控制项（限本视图）上的条目按层计数；同一条目挂多个控制项只计一次，视角只是换分组。"""
    rows = [r for r in rows if as_of is None or r.created <= as_of]
    out: list[dict[str, Any]] = []
    for node in onto.capabilities.values():
        ctl = {m.control for m in node.mounts} & in_view
        if not ctl:
            continue
        mine = [r for r in rows if set(mounted(r, onto)) & ctl]
        layers = Counter(layer_of(r.doc_type, r.kind) for r in mine)
        out.append({"key": node.id, "name": node.name, "ref": node.ref, "controls": sorted(ctl),
                    "cells": {ly: layers[ly] for ly in LAYERS}, "items": len(mine)})
    return out


REL_REVERSE = {"实施": "被实施", "佐证": "被佐证", "细化": "被细化", "取代": "被取代"}


def relations(db: Session, me: Any, *, can_view: Any) -> dict[str, Any]:
    """O9（总成 v3.5 6.9 第 4 条，kb_item_relations）：一个条目的关系——指出去的（实施 / 佐证 / 细化 / 取代）与指进来的；
    对方条目按 can_view(item) 过滤，看不到的只计数不列；只给编号、标题、关系，不含正文。me 由调用方查好并核过可见。"""
    from ..models import KbItem, KbItemRelation, KbVersion

    rels = db.scalars(select(KbItemRelation).where((KbItemRelation.from_item_id == me.id) | (KbItemRelation.to_item_id == me.id))
                      .order_by(KbItemRelation.id)).all()
    ids = {x for r in rels for x in (r.from_item_id, r.to_item_id) if x and x != me.id}
    items = {i.id: i for i in db.scalars(select(KbItem).where(KbItem.id.in_(ids)))} if ids else {}
    vids = [i.current_version_id for i in items.values() if i.current_version_id]
    titles = {v.id: v.title for v in db.scalars(select(KbVersion).where(KbVersion.id.in_(vids)))} if vids else {}
    out: list[dict[str, Any]] = []
    hidden = 0
    for r in rels:
        outgoing = r.from_item_id == me.id
        oid = r.to_item_id if outgoing else r.from_item_id
        other = items.get(oid) if oid else None
        if other is not None and not can_view(other):
            hidden += 1
            continue
        out.append({"relation": r.relation if outgoing else REL_REVERSE.get(r.relation, r.relation),
                    "direction": "out" if outgoing else "in", "source": r.source,
                    "doc_id": other.doc_id if other else None,
                    "title": titles.get(other.current_version_id, "") if other else "",
                    "retired": bool(other.retired) if other else False,
                    "ref": r.to_ref if outgoing and other is None else ""})
    return {"doc_id": me.doc_id, "relations": out, "hidden": hidden}
