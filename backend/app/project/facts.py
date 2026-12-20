"""六期 工序 v2 5.1：项目全景（project_facts，由合同要点卡字段与项目画像合并升级）。

- 字段清单按“产品 × 9 维度”放在 products/facts/catalog.yaml，不写死在代码里。
- 一行一个字段：值、状态、来源（类型 + 指到哪）、修订号；每次改值写一行修订（旧值哈希、新值、来源、操作人）。
- 没有全景行的字段读时预填：from contract:* 取合同要点卡（抽取快照），from profile:* 取项目画像；严格保护项目不预填（红线 5）。
- 范围、交付与验收、周期里程碑三维度在全景页只读（合同要点预览），改动走变更；会议计划日期例外可填。
- 写入带 If-Match 修订号，冲突 409；值过机密级检测（红线 3）；审计只记字段键、长度、哈希与类别（红线 4）。
- 停用不删除（S5）：active=False 的行不再计入，修订保留。修订表属客户数据，随项目删除（deletion.purge）。
- 读时比对：段落溯源 sources["facts"] = {字段键: 修订号}，stale_keys() 比当前修订号，大于记录值即需更新（入口不变）。
- 画像双写：画像键对应的字段写全景时同写 project_profile_values（起草仍按画像带入），画像保存时同写全景。
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..agents.knowledge import product_code
from ..core import audit
from ..core.db import utcnow
from ..core.errors import EditConflict, ServiceError
from ..core.yamlx import yaml_load
from ..models import ContractCard, Project, ProjectFact, ProjectFactRevision, ProjectProfileValue, User
from ..products.config import catalog_dir
from ..services import guard

MAX_VALUE = 2000
STATUSES = {"confirmed": "已确认", "pending": "Agent 抽取待核", "gap": "缺口·待选去向", "gap_self": "缺口·我来补",
            "gap_client": "缺口·问客户", "gap_na": "缺口·不需要", "assumption": "假设"}
# 缺口三去向（工序 v2 6.1，#1502）：没有值也没选去向的是 gap（关口 0 放行前必须选）；“不需要”必填理由
GAP_CHOICES = ("gap_self", "gap_client", "gap_na")
GAP_STATUSES = ("gap", *GAP_CHOICES)
MAX_REASON = 200
# 完整度环三段：已确认（含“不需要”）/ 待核（含假设）/ 缺口（我来补、问客户、没有值）
GROUP = {"confirmed": "confirmed", "gap_na": "confirmed", "pending": "pending", "assumption": "pending",
         "gap": "gap", "gap_self": "gap", "gap_client": "gap"}
SOURCES = {"contract": "合同", "proposal": "技术应答书", "presales": "售前纪要", "knowledge": "知识中心",
           "consultant": "顾问", "meeting": "会议条目", "return": "回收件", "change": "变更单"}
READONLY = "合同要点只读：范围、交付与验收、周期里程碑改动走变更登记册"


class FactsError(ServiceError):
    pass


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    dimension: str
    origin: str          # contract / profile / ""（只在全景里填）
    ref: str             # 来源键：合同要点键或画像键
    readonly: bool
    products: tuple[str, ...]


@dataclass(frozen=True)
class Dimension:
    key: str
    name: str
    readonly: bool
    fields: tuple[Field, ...]
    client_side: bool = False   # 客户侧事实维度（关口 0 预分类 C 的依据，#1502）


def _path() -> Path:
    return catalog_dir() / "products" / "facts" / "catalog.yaml"


@lru_cache(maxsize=4)
def _load(path: str, mtime: float) -> tuple[Dimension, ...]:
    data = yaml_load(Path(path).read_text(encoding="utf-8")) or {}
    dims = []
    for d in data.get("dimensions") or []:
        ro = bool(d.get("readonly"))
        fields = []
        for f in d.get("fields") or []:
            origin, _, ref = str(f.get("from") or "").partition(":")
            if not str(f["key"]).startswith(f"{d['key']}."):
                raise ValueError(f"全景字段 {f['key']} 须以维度 {d['key']}. 开头")
            fields.append(Field(key=f["key"], label=f["label"], dimension=d["key"], origin=origin, ref=ref,
                                readonly=ro and origin == "contract" and not f.get("editable"),
                                products=tuple(str(x).upper() for x in f.get("products") or ())))
        dims.append(Dimension(key=d["key"], name=d["name"], readonly=ro, fields=tuple(fields),
                              client_side=bool(d.get("client_side"))))
    return tuple(dims)


def dimensions(project: Project | None = None) -> list[Dimension]:
    """本项目产品适用的 9 维度与字段（products 过滤）。"""
    p = _path()
    dims = _load(str(p), p.stat().st_mtime)
    if project is None:
        return list(dims)
    code = product_code(project.service).upper()
    return [Dimension(d.key, d.name, d.readonly, tuple(f for f in d.fields if not f.products or code in f.products),
                      d.client_side) for d in dims]


def matrix(code: str) -> list[dict[str, Any]]:
    """A234（#1534）：规则与阈值 › 产品与模块配置的“全景字段清单 · 产品 × 9 维度”（按 products 过滤，只读）。"""
    code = code.upper()
    if not _path().is_file():          # 自定义配置目录可以没有字段清单：不列矩阵
        return []
    out = []
    for d in dimensions():
        labels = [f.label for f in d.fields if not f.products or code in f.products]
        out.append({"key": d.key, "name": d.name, "count": len(labels), "fields": labels, "readonly": d.readonly})
    return out


def field_of(project: Project, key: str) -> Field | None:
    return next((f for d in dimensions(project) for f in d.fields if f.key == key), None)


def _hash(value: str) -> str:
    return hashlib.sha256((value or "").encode("utf-8")).hexdigest()


def rows(db: Session, project: Project) -> dict[str, ProjectFact]:
    return {r.key: r for r in db.scalars(select(ProjectFact).where(ProjectFact.project_id == project.id))}


def _card(db: Session, project: Project) -> ContractCard | None:
    """预填用的合同要点卡：最新一版抽取完的合同卡（已核对或草稿）。"""
    return db.scalar(select(ContractCard).where(
        ContractCard.project_id == project.id, ContractCard.status.in_(("checked", "draft")),
        ContractCard.basis_kind.in_(("contract", "supplement", "award", "letter", "manual")))
        .order_by(ContractCard.version.desc()).limit(1))


def _prefill(f: Field, card: ContractCard | None, prof: dict[str, ProjectProfileValue]) -> dict[str, Any] | None:
    if f.origin == "contract" and card is not None:
        item = (card.fields or {}).get(f.ref)
        if not isinstance(item, dict):
            return None
        value, state = str(item.get("value") or ""), item.get("state") or ""
        if not value:
            return {"value": "", "status": "gap_client" if state == "clarify" else "gap", "source_type": "contract",
                    "source_ref": f"合同要点卡第 {card.version} 版"}
        ok = state == "verified" and card.status == "checked"
        return {"value": value, "status": "confirmed" if ok else "pending", "source_type": "contract",
                "source_ref": str(item.get("source") or f"合同要点卡第 {card.version} 版")[:200]}
    if f.origin == "profile" and f.ref in prof and prof[f.ref].value:
        return {"value": prof[f.ref].value, "status": "confirmed", "source_type": "consultant", "source_ref": "项目画像"}
    return None


def _field_out(f: Field, row: ProjectFact | None, pre: dict[str, Any] | None) -> dict[str, Any]:
    if row is not None and row.active:
        cur = {"value": row.value or "", "status": row.status, "source_type": row.source_type,
               "source_ref": row.source_ref, "updated_by": row.updated_by, "updated_at": row.updated_at}
    elif pre is not None:
        cur = {**pre, "updated_by": "", "updated_at": None}
    else:
        cur = {"value": "", "status": "gap", "source_type": "", "source_ref": "", "updated_by": "", "updated_at": None}
    return {"key": f.key, "label": f.label, "dimension": f.dimension, **cur,
            "status_name": STATUSES.get(cur["status"], cur["status"]), "group": GROUP.get(cur["status"], "gap"),
            "source_name": SOURCES.get(cur["source_type"], ""), "revision": row.revision if row is not None else 0,
            "active": row.active if row is not None else True, "prefilled": row is None and pre is not None,
            "readonly": f.readonly, "origin": f.origin,
            "reason": cur["source_ref"] if cur["status"] == "gap_na" else ""}


def view(db: Session, project: Project) -> dict[str, Any]:
    strict = project.tier == "strict"
    card = None if strict else _card(db, project)
    prof = {} if strict else {r.key: r for r in db.scalars(
        select(ProjectProfileValue).where(ProjectProfileValue.project_id == project.id))}
    got = rows(db, project)
    dims, totals = [], {"confirmed": 0, "pending": 0, "gap": 0}
    for d in dimensions(project):
        fields = [_field_out(f, got.get(f.key), _prefill(f, card, prof)) for f in d.fields]
        fields = [x for x in fields if x["active"]]
        counts = {"confirmed": 0, "pending": 0, "gap": 0}
        for x in fields:
            counts[x["group"]] += 1
        for k, v in counts.items():
            totals[k] += v
        dims.append({"key": d.key, "name": d.name, "readonly": d.readonly, "counts": counts, "total": len(fields),
                     "fields": fields})
    incons = []
    if not strict:
        from . import intake
        by_ref = {f.ref: f.key for d in dimensions(project) for f in d.fields if f.origin == "contract"}
        incons = [{**x, "fact_key": by_ref.get(x["key"], "")} for x in intake.inconsistencies(intake.cards(db, project))]
    return {"strict": strict, "card_version": card.version if card else None, "dimensions": dims, "totals": totals,
            "inconsistencies": incons, "statuses": STATUSES, "sources": SOURCES}


def _write(db: Session, user: User, project: Project, f: Field, row: ProjectFact | None, value: str, status: str,
           source_type: str, source_ref: str, active: bool = True) -> ProjectFact:
    old = row.value if row is not None else ""
    if row is None:
        row = ProjectFact(project_id=project.id, dimension=f.dimension, key=f.key, revision=0)
        db.add(row)
    row.value, row.status, row.source_type, row.source_ref = value, status, source_type, source_ref[:200]
    row.active, row.updated_by, row.updated_at = active, user.username, utcnow()
    row.revision = (row.revision or 0) + 1
    db.add(ProjectFactRevision(project_id=project.id, key=f.key, revision=row.revision,
                               old_hash=_hash(old) if old else "", value=value, status=status,
                               source_type=source_type, source_ref=source_ref[:200], actor=user.username))
    return row


def _current_value(db: Session, project: Project, f: Field) -> str:
    row = rows(db, project).get(f.key)
    if row is not None:
        return row.value or ""
    pre = None if project.tier == "strict" else _prefill(f, _card(db, project), {})
    return (pre or {}).get("value") or ""


def _guard(db: Session, user: User, project: Project, key: str, text: str) -> None:
    result = guard.check(text)
    if result.blocked:
        audit.record(db, actor=user.username, action="facts.save", result="blocked", project_code=project.code,
                     reason="guard", key=key, categories=sorted({x.kind for x in result.findings}))
        db.commit()
        raise FactsError(422, {"blocked": True, "summary": f"{result.summary()}，没有保存",
                               "findings": [{"kind": x.kind, "label": x.label} for x in result.findings[:10]]})


def save(db: Session, user: User, project: Project, key: str, if_match: str | None, value: str | None,
         status: str | None, source_type: str | None = None, source_ref: str = "", active: bool | None = None,
         reason: str | None = None) -> dict[str, Any]:
    f = field_of(project, key)
    if f is None:
        raise FactsError(404, "全景里没有这个字段")
    if f.readonly and not (value is None and status in GAP_CHOICES and not _current_value(db, project, f)):
        raise FactsError(422, READONLY)   # 例外：合同没写明的只读字段可以选缺口去向（关口 0，#1502）
    from . import gate0
    if key in gate0.locked_keys(db, project):
        raise FactsError(422, gate0.LOCKED)
    row = rows(db, project).get(key)
    current = row.revision if row is not None else 0
    if if_match is None or not if_match.strip().strip('"').isdigit():
        raise FactsError(428, "缺少 If-Match 修订号")
    if (base := int(if_match.strip().strip('"'))) != current:   # #1780 差异带谁、何时、字段
        raise EditConflict(f"“{f.label}”", current, base, by=row.updated_by if row is not None else "",
                           at=row.updated_at.isoformat() if row is not None and row.updated_at else "",
                           fields=[f.label], extra={"message": "这一项已被别人改过，请刷新后再改", "revision": current})
    if status is not None and status not in STATUSES:
        raise FactsError(422, "状态不对")
    if source_type is not None and source_type not in SOURCES:
        raise FactsError(422, "来源不对")
    text = (value if value is not None else (row.value if row is not None else "")) or ""
    text = text.strip()
    if len(text) > MAX_VALUE:
        raise FactsError(422, f"每项不超过 {MAX_VALUE} 字")
    if value is not None and text:
        _guard(db, user, project, key, text)
    if status is None:
        status = "confirmed" if text else "gap"
    why = (reason or "").strip()
    if status == "gap_na":
        # “不需要”必填理由（只此一项必填，#1502）；理由记在来源位置上（来源 = 顾问），同样过机密级检测
        if not why:
            raise FactsError(422, "选“不需要”请写一句理由")
        if len(why) > MAX_REASON:
            raise FactsError(422, f"理由不超过 {MAX_REASON} 字")
        _guard(db, user, project, key, why)
    st = source_type or ("consultant" if value is not None or status == "gap_na"
                         else (row.source_type if row is not None else "consultant"))
    ref = why if status == "gap_na" else (
        source_ref or ("" if value is not None or row is None or status in GAP_CHOICES else row.source_ref))
    old_text = (row.value or "") if row is not None else ""
    row = _write(db, user, project, f, row, text, status, st, ref,
                 active if active is not None else (row.active if row is not None else True))
    stale = 0
    if text != old_text:
        from . import source_map
        stale = source_map.mark_stale_for_key(db, project, key)   # 改后传法“需更新”（#1529）：引用本字段的段落
    if f.origin == "profile" and value is not None:
        _profile_sync(db, user, project, f.ref, text)
    db.flush()
    audit.record(db, actor=user.username, action="facts.save", result="allowed", project_code=project.code,
                 key=key, revision=row.revision, status=status, length=len(text), hash=_hash(text)[:16],
                 active=row.active, stale_sections=stale)
    db.commit()
    return _field_out(f, row, None)


def _profile_sync(db: Session, user: User, project: Project, pkey: str, value: str) -> None:
    """画像双写（工序 v2 13.5 第 6 条“要点卡字段与画像值双写”）：起草仍按画像带入，值变了沿用画像的“需更新”规则。"""
    from . import profile
    cur = db.scalar(select(ProjectProfileValue).where(ProjectProfileValue.project_id == project.id,
                                                      ProjectProfileValue.key == pkey))
    if (cur.value if cur else "") == value:
        return
    if cur is None:
        db.add(ProjectProfileValue(project_id=project.id, key=pkey, value=value, updated_by=user.username))
    else:
        cur.value, cur.updated_by, cur.updated_at = value, user.username, utcnow()
    ask = next((a for a in profile.asks(project) if a.key == pkey), None)
    if ask is not None:
        db.flush()
        profile._stale(db, project, [ask])


def from_profile(db: Session, user: User, project: Project, changed: dict[str, str]) -> None:
    """画像保存后同写全景（由 profile.save 调用，不另记审计、不提交）。"""
    by_ref = {f.ref: f for d in dimensions(project) for f in d.fields if f.origin == "profile"}
    got = rows(db, project)
    for pkey, value in changed.items():
        f = by_ref.get(pkey)
        if f is None:
            continue
        row = got.get(f.key)
        if row is not None and row.value == value:
            continue
        _write(db, user, project, f, row, value, "confirmed" if value else "gap", "consultant", "项目画像",
               row.active if row is not None else True)


def revisions(db: Session, project: Project, key: str) -> list[dict[str, Any]]:
    if field_of(project, key) is None:
        raise FactsError(404, "全景里没有这个字段")
    out = db.scalars(select(ProjectFactRevision).where(
        ProjectFactRevision.project_id == project.id, ProjectFactRevision.key == key)
        .order_by(ProjectFactRevision.revision.desc()))
    return [{"revision": r.revision, "value": r.value, "status": r.status, "status_name": STATUSES.get(r.status, ""),
             "source_type": r.source_type, "source_name": SOURCES.get(r.source_type, ""), "source_ref": r.source_ref,
             "actor": r.actor, "created_at": r.created_at} for r in out]


def current_revisions(db: Session, project: Project) -> dict[str, int]:
    return {k: r.revision for k, r in rows(db, project).items()}


def stale_keys(db: Session, project: Project, sources: dict | None) -> list[str]:
    """读时比对（工序 v2 5.3）：段落溯源 sources["facts"] = {字段键: 生成时的修订号}；当前修订号更大即“需更新”。"""
    used = (sources or {}).get("facts") or {}
    if not isinstance(used, dict):
        return []
    cur = current_revisions(db, project)
    return sorted(k for k, rev in used.items() if isinstance(rev, int) and cur.get(k, 0) > rev)


def delete_for_project(db: Session, project_id: int) -> int:
    db.execute(delete(ProjectFactRevision).where(ProjectFactRevision.project_id == project_id))
    return db.execute(delete(ProjectFact).where(ProjectFact.project_id == project_id)).rowcount or 0
