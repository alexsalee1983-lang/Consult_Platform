"""三期 B19：控制项中枢（知识区 k0013 的 kb_frameworks / kb_controls / kb_control_checkpoints / kb_control_mappings）。

- import_files：把随镜像发布的 knowledge/controls/v0.yaml 与 mappings_v0.yaml 导入（#744，worker 每天、运维命令 kb-controls-import），幂等；
- import_catalog：导入 knowledge/controls 的控制项清单（#237 格式）与映射（#245 格式），按（编号, 目录版本）幂等；
- applies：适用性规则判定（行业、等保级别、辖区、部署形态；参照 800-53B 基线、OSCAL Profile）；
- supersede_framework：标准换版，旧版标 superseded，返回受影响的映射与控制项（模板、在办项目的影响由 B15/A12 接上后补）；
- reduce / import_batch（#2390，总成 6.9 第 6 条）：删减或降级须产品专家认可并进审计；扩展映射批次作者不能自审、新视角须业务负责人批；
- relate_items：写条目关系（#1671，总成 6.7）；“取代”时被取代条目发布为已被替代（可写率原因“过时”），返回受影响条目与槽位。

关系类型与 C12 同一套取值（NIST IR 8477、SCF STRM）；只存条款号与简短理由，不存标准原文。
控制项是差距分析的评估维度，不是测评或认证的判定项：理由里出现结论性用语直接拒收（资质边界）。
"""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.yamlx import yaml_load

from ..models import KbControl, KbControlCheckpoint, KbControlMapping, KbFramework

RELATIONS = ("等价", "子集", "超集", "交集")
# 六期 O3（总成 6.9）：视角目录。中枢（控制项 → 检查点）不变，等保 / 行业监管 / 方法参考挂“依据”视角，
# SOC-CMM 一类成熟度能力项挂“能力”视角（公司自写，只引编号）；六期只做这两个，其他视角不预留。
VIEW_KINDS = {"依据": "依据视角（等保、行业监管；ISO 27001、CSF 为方法参考 basis=false）", "能力": "能力视角（成熟度能力项）"}
ITEM_RELATIONS = ("实施", "佐证", "细化", "取代")      # 条目之间（kb_item_relations，O2）
NODE_KINDS = {"rubric": "评分标准", "evidence": "证据项"}  # 检查点下两类正式节点（kb_checkpoint_nodes，O2）
REVIEW_PENDING = "待复核"                               # 依据换版后映射的状态
METHODS = ("examine", "interview", "test")          # SP 800-53A：检查、访谈、测试
RULE_KEYS = {"industries": "industry", "mlps_levels": "mlps_level", "jurisdictions": "jurisdiction",
             "deployments": "deployment"}
FORBIDDEN = ("测评结论", "密评结论", "认证结论", "通过测评", "符合认证要求", "可通过审核", "满足等保", "符合等保", "达到三级")


class ControlDataError(ValueError):
    """控制项清单或映射数据不合格。"""


def _check_text(where: str, text: str) -> None:
    hit = next((w for w in FORBIDDEN if w in text), None)
    if hit:
        raise ControlDataError(f"{where}：出现资质结论性用语“{hit}”")


def _validate_controls(catalog: Mapping[str, Any]) -> set[str]:
    codes: set[str] = set()
    for c in catalog.get("controls", []):
        for key in ("id", "name", "product", "domain"):
            if not c.get(key):
                raise ControlDataError(f"控制项缺字段 {key}：{c.get('id', '?')}")
        if c["id"] in codes:
            raise ControlDataError(f"控制项编号重复：{c['id']}")
        codes.add(c["id"])
        unknown = set(c.get("applicability") or {}) - set(RULE_KEYS)
        if unknown:
            raise ControlDataError(f"{c['id']} 适用性规则维度未知：{sorted(unknown)}")
        for cp in c.get("checkpoints") or []:
            if not cp.get("id") or not cp.get("objective"):
                raise ControlDataError(f"{c['id']} 检查点缺 id 或 objective")
            bad = set(cp.get("methods") or []) - set(METHODS)
            if bad:
                raise ControlDataError(f"{c['id']}.{cp['id']} 检查方法未知：{sorted(bad)}")
            _check_text(f"{c['id']}.{cp['id']}", cp["objective"])
    return codes


def _validate_mappings(codes: set[str], mappings: Mapping[str, Any]) -> None:
    frameworks = mappings.get("frameworks") or {}
    for code, fw in frameworks.items():   # 六期 B71：scope 只用适用性规则的维度
        if (fw or {}).get("view_kind", "依据") not in VIEW_KINDS:
            raise ControlDataError(f"框架 {code} 视角须为 {'/'.join(VIEW_KINDS)}")
        unknown = set((fw or {}).get("scope") or {}) - set(RULE_KEYS)
        if unknown:
            raise ControlDataError(f"框架 {code} 适用范围维度未知：{sorted(unknown)}")
    for code, rows in (mappings.get("mappings") or {}).items():
        if code not in codes:
            raise ControlDataError(f"映射的控制项不在清单里：{code}")
        for r in rows:
            where = f"{code} → {r.get('fw')} {r.get('clause')}"
            if r.get("fw") not in frameworks:
                raise ControlDataError(f"{where}：框架未登记")
            if r.get("rel") not in RELATIONS:
                raise ControlDataError(f"{where}：关系类型须为 {'/'.join(RELATIONS)}")
            s = r.get("strength")
            if isinstance(s, bool) or not isinstance(s, int) or not 1 <= s <= 10:
                raise ControlDataError(f"{where}：强度须为 1～10 的整数")
            if not str(r.get("clause") or "").strip():
                raise ControlDataError(f"{where}：缺条款号")
            _check_text(where, str(r.get("why") or ""))


def _import_controls(db: Session, catalog: Mapping[str, Any], added: dict[str, int]) -> dict[str, KbControl]:
    version = str(catalog["version"])
    by_code: dict[str, KbControl] = {}
    for c in catalog.get("controls", []):
        row = db.scalar(select(KbControl).where(KbControl.code == c["id"], KbControl.catalog_version == version))
        if row is None:
            row = KbControl(code=c["id"], catalog_version=version, name=c["name"], product=c["product"],
                            domain=c["domain"], industries=list(c.get("industries") or []),
                            applicability=dict(c.get("applicability") or {}), params=list(c.get("params") or []),
                            status=c.get("status", "draft"))
            db.add(row)
            db.flush()
            added["controls"] += 1
        by_code[c["id"]] = row
        for seq, cp in enumerate(c.get("checkpoints") or [], start=1):
            cp_code = f"{c['id']}.{cp['id']}"
            if db.scalar(select(KbControlCheckpoint.id).where(KbControlCheckpoint.control_id == row.id,
                                                              KbControlCheckpoint.code == cp_code)) is None:
                db.add(KbControlCheckpoint(control_id=row.id, code=cp_code, seq=seq, objective=cp["objective"],
                                           methods=list(cp.get("methods") or [])))
                added["checkpoints"] += 1
    return by_code


def import_catalog(db: Session, catalog: Mapping[str, Any],
                   mappings: Mapping[str, Any] | None = None) -> dict[str, int]:
    """导入清单与映射，返回新增条数；已存在的（同编号同版本）不改，内容修订走新目录版本。调用方负责 commit。"""
    codes = _validate_controls(catalog)
    if mappings:
        _validate_mappings(codes, mappings)
    added = {"controls": 0, "checkpoints": 0, "mappings": 0, "frameworks": 0}
    by_code = _import_controls(db, catalog, added)
    if mappings:
        mver = str(mappings.get("catalog_version") or catalog["version"])
        fws: dict[str, KbFramework] = {}
        for code, fw in (mappings.get("frameworks") or {}).items():
            fv = str(fw["version"])
            row = db.scalar(select(KbFramework).where(KbFramework.code == code, KbFramework.version == fv))
            if row is None:
                row = KbFramework(code=code, version=fv, name=fw["name"], view_kind=fw.get("view_kind", "依据"),
                                  basis=bool(fw.get("basis", True)))
                db.add(row)
                db.flush()
                added["frameworks"] += 1
            fws[code] = row
        for code, rows in (mappings.get("mappings") or {}).items():
            ctl = by_code[code]
            for r in rows:
                fw = fws[r["fw"]]
                clause = str(r["clause"])
                exists = db.scalar(select(KbControlMapping.id).where(
                    KbControlMapping.control_id == ctl.id, KbControlMapping.framework_id == fw.id,
                    KbControlMapping.clause == clause, KbControlMapping.mapping_version == mver))
                if exists is None:
                    db.add(KbControlMapping(control_id=ctl.id, framework_id=fw.id, clause=clause, relation=r["rel"],
                                            strength=r["strength"], rationale=str(r.get("why") or "")[:300],
                                            mapping_version=mver))
                    added["mappings"] += 1
    db.flush()
    return added


def import_files(db: Session, base: Path | None = None) -> dict[str, int]:
    """#744：导入随部署发布的控制项清单与映射（catalog_dir()/knowledge/controls），幂等；会提交。"""
    from ..products.config import catalog_dir

    d = (base or catalog_dir()) / "knowledge" / "controls"
    catalog = yaml_load((d / "v0.yaml").read_text(encoding="utf-8"))
    mappings = yaml_load((d / "mappings_v0.yaml").read_text(encoding="utf-8"))
    added = import_catalog(db, catalog, mappings)
    db.commit()
    return added


def applies(rule: Mapping[str, Any], context: Mapping[str, Any]) -> bool:
    """适用性规则：每个给了取值范围的维度，上下文给出该维度时须落在范围内；空规则或上下文未给的维度不排除。"""
    for key, ctx_key in RULE_KEYS.items():
        allowed = rule.get(key)
        if allowed and ctx_key in context and context[ctx_key] not in allowed:
            return False
    return True


def view_catalog(db: Session) -> list[dict[str, Any]]:
    """O3：视角目录——按视角列现行框架（编号、版本、是否依据、映射条数）。"""
    from sqlalchemy import func

    counts = dict(db.execute(select(KbControlMapping.framework_id, func.count())
                             .group_by(KbControlMapping.framework_id)).all())
    rows = db.scalars(select(KbFramework).where(KbFramework.status == "current")
                      .order_by(KbFramework.view_kind, KbFramework.code)).all()
    return [{"kind": k, "name": name,
             "frameworks": [{"code": f.code, "version": f.version, "name": f.name, "basis": f.basis,
                             "mappings": int(counts.get(f.id, 0))} for f in rows if f.view_kind == k]}
            for k, name in VIEW_KINDS.items()]


def supersede_framework(db: Session, code: str, version: str, *, new_version: str, new_name: str) -> dict[str, Any]:
    """标准换版：登记新版、旧版标 superseded，返回挂在旧版上的映射（带核对日期）、控制项与受影响条目（O3）。
    依据框架（basis）换版时，旧版上的映射降“待复核”；#1695（总成 6.7 触发“视角映射换版”）受影响条目现行版本标
    “依据已变”待复查（同 B59 口径：对账按过时，在途未签章节出“依据已换版 · 看勘误”条，已签件走 A134 勘误卡），
    已在复查队列里的不重复标，返回 marked。调用方负责 commit。"""
    old = db.scalar(select(KbFramework).where(KbFramework.code == code, KbFramework.version == version))
    if old is None or old.status != "current":
        raise ControlDataError(f"{code} {version} 不存在或已不是现行版本")
    new = db.scalar(select(KbFramework).where(KbFramework.code == code, KbFramework.version == new_version))
    if new is None:
        new = KbFramework(code=code, version=new_version, name=new_name, view_kind=old.view_kind, basis=old.basis)
        db.add(new)
        db.flush()
    old.status = "superseded"
    old.superseded_by_id = new.id
    rows = db.execute(select(KbControl.code, KbControlMapping)
                      .join(KbControl, KbControl.id == KbControlMapping.control_id)
                      .where(KbControlMapping.framework_id == old.id)
                      .order_by(KbControl.code, KbControlMapping.clause)).all()
    if old.basis:
        for _, m in rows:
            m.status = REVIEW_PENDING
    ctl_codes = sorted({c for c, _ in rows})
    db.flush()
    items = affected_items(db, ctl_codes)
    marked = (_mark_basis_changed(db, [i["doc_id"] for i in items], f"{code} {version}", f"{code} {new_version}")
              if old.basis else [])
    return {"framework": f"{code} {version}", "superseded_by": f"{code} {new_version}",
            "mappings": [{"control": c, "clause": m.clause, "relation": m.relation, "status": m.status,
                          "verified_on": m.verified_on.isoformat() if m.verified_on else None} for c, m in rows],
            "controls": ctl_codes, "items": items, "marked": marked}


def _mark_basis_changed(db: Session, doc_ids: list[str], old: str, new: str) -> list[str]:
    """受影响条目现行版本标待复查，原因按 basis_downgrade.REASON 格式（kb_impact 据此拆出旧条款 → 新条款）。"""
    from ..core.db import utcnow
    from ..models import KbItem, KbVersion
    from .basis_downgrade import REASON
    from .recheck import OPEN_STATES

    note = f"{REASON}{old} 已被替代，新版 {new}，请按新版复审"[:200]
    now, out = utcnow(), []
    for it in db.scalars(select(KbItem).where(KbItem.doc_id.in_(doc_ids))) if doc_ids else []:
        v = db.get(KbVersion, it.current_version_id) if it.current_version_id else None
        if v is None or v.recheck_state in OPEN_STATES:
            continue
        v.recheck_state, v.recheck_at, v.recheck_reason = "pending", now, note
        out.append(it.doc_id)
    db.flush()
    return sorted(out)


def affected_items(db: Session, control_codes: list[str]) -> list[dict[str, Any]]:
    """O3：挂在这些控制项（或其检查点）上的现行条目。control_ids 存控制项或检查点编号，检查点编号取前三段比对。"""
    from ..models import KbItem

    wanted = set(control_codes)
    if not wanted:
        return []
    out = []
    for it in db.scalars(select(KbItem).where(KbItem.retired.is_(False), KbItem.current_version_id.is_not(None))
                         .order_by(KbItem.doc_id)):
        hit = sorted({c for c in (it.control_ids or []) if ".".join(str(c).split(".")[:3]) in wanted})
        if hit:
            out.append({"doc_id": it.doc_id, "controls": hit, "slot": it.slot or ""})
    return out


SUPERSEDE = "取代"


def _supersede(db: Session, src: Any, dst: Any, actor: str) -> str | None:
    """src 取代 dst：dst 现行版本还没作废时沿用正文发布新版本、现行状态改“已被替代”，下游走 B59 降级链。返回 dst 编号。"""
    from ..core.db import utcnow
    from ..models import KbVersion
    from . import basis_downgrade
    from .basis_change import publish_status
    from .reconcile import VOID

    if dst.current_version_id is None:
        return None
    cur = db.get(KbVersion, dst.current_version_id)
    if cur is None or cur.ref_status in VOID:
        return None
    publish_status(db, actor, dst, status="superseded", replaced_by=src.doc_id, effective=None,
                   note=f"条目关系变更：被 {src.doc_id} 取代，现行状态改为已被替代")
    basis_downgrade.enqueue(db, [{"doc_id": dst.doc_id, "status": "superseded", "replaced_by": src.doc_id}],
                            utcnow().date(), actor=actor)
    return dst.doc_id


def _live(db: Session, item: Any) -> bool:
    """条目有已发布且未作废的现行版本（“取代”只在取代方发布后生效，#1717）。"""
    from ..models import KbVersion
    from .reconcile import VOID

    cur = db.get(KbVersion, item.current_version_id) if item.current_version_id else None
    return cur is not None and cur.status == "published" and cur.ref_status not in VOID


def relate_items(db: Session, from_doc: str, relation: str, to_doc: str, *, actor: str,
                 defer: bool = False) -> dict[str, Any]:
    """#1671（总成 6.7 触发“条目关系变更”）：写 from 条目 → to 条目的关系，按（from, 关系, to）幂等。
    关系为“取代”且新建时：to 条目沿用正文发布新版本、现行状态改“已被替代”（替代文件记 from 编号），
    对账按 VOID 判“过时”；引用它的下游走 B59 降级链（后台任务，含当天快照重算）；返回 affected_items 的受影响条目
    与槽位、要重算的格子（产品 × 域）。#1717：from 条目还没发布（或 defer=True，如导入的新版本还是草稿）时只记关系，
    返回 pending=True，等 from 发布时由 apply_pending_supersede 生效；审核退回、删除草稿都不动 to。
    审计只记编号与关系类型。会提交。"""
    from ..core import audit
    from ..models import KbItem, KbItemRelation

    if relation not in ITEM_RELATIONS:
        raise ControlDataError(f"条目关系须为 {'/'.join(ITEM_RELATIONS)}")
    if from_doc == to_doc:
        raise ControlDataError("条目不能与自己建关系")
    src = db.scalar(select(KbItem).where(KbItem.doc_id == from_doc))
    dst = db.scalar(select(KbItem).where(KbItem.doc_id == to_doc))
    if src is None or dst is None:
        raise ControlDataError("条目不存在")
    key = (KbItemRelation.from_item_id == src.id, KbItemRelation.relation == relation,
           KbItemRelation.to_item_id == dst.id)
    created = db.scalar(select(KbItemRelation.id).where(*key)) is None
    if created:
        db.add(KbItemRelation(from_item_id=src.id, relation=relation, to_item_id=dst.id, source="manual"))
        db.commit()
    superseded, pending = None, False
    if relation == SUPERSEDE:
        if defer or not _live(db, src):
            pending = True
        else:
            superseded = _supersede(db, src, dst, actor)
    codes = sorted({".".join(str(c).split(".")[:3]) for c in dst.control_ids or []})
    items = affected_items(db, codes) if superseded else []
    cells = [{"product": dst.product, "domain": dst.domain}] if superseded else []
    audit.record(db, actor=actor, action="kb.item_relation", result="allowed", relation=relation,
                 to=dst.doc_id, created=created, superseded=superseded is not None, pending=pending,
                 affected=len(items), **{"from": src.doc_id})
    return {"from": src.doc_id, "relation": relation, "to": dst.doc_id, "created": created,
            "superseded": superseded, "pending": pending, "items": items, "cells": cells}


def apply_pending_supersede(db: Session, src: Any, *, actor: str) -> list[str]:
    """#1717：src 条目发布（审核通过）后，让它待生效的“取代”关系生效——对方还没作废的降为已被替代。
    返回本次降级的条目编号。src 自身已作废（被取代 / 废止）时不生效。审计只记编号。"""
    from ..core import audit
    from ..models import KbItem, KbItemRelation

    if not _live(db, src):
        return []
    dsts = db.scalars(select(KbItem).join(KbItemRelation, KbItemRelation.to_item_id == KbItem.id).where(
        KbItemRelation.from_item_id == src.id, KbItemRelation.relation == SUPERSEDE)).all()
    done = [d for d in (_supersede(db, src, x, actor) for x in dsts) if d]
    for d in done:
        audit.record(db, actor=actor, action="kb.item_relation", result="allowed", relation=SUPERSEDE, to=d,
                     created=False, superseded=True, pending=False, affected=0, **{"from": src.doc_id})
    return done


# ---- #2390：扩展点规则第 4、5 项（总成 6.9 第 6 条） ----
# 中枢只增不改：删减 = 标 retired、降级 = active 退回 draft，行不删；须该产品的产品专家认可并进审计。
REDUCE_ACTIONS = {"删减": "retired", "降级": "draft"}


def check_reduction(action: str, *, product: str, actor: str, approver: str, reason: str,
                    experts: Mapping[str, Any]) -> None:
    """删减或降级控制项 / 检查点的认可校验（纯函数）：动作只认删减 / 降级，认可人须是该产品的产品专家
    （档案擅长该产品的在用知识专家），须写理由且不带资质结论用语；提议人不能自己认可。"""
    if action not in REDUCE_ACTIONS:
        raise ControlDataError(f"动作须为 {'/'.join(REDUCE_ACTIONS)}")
    if not approver:
        raise ControlDataError(f"{action}须由产品专家认可：缺认可人")
    if approver == actor:
        raise ControlDataError(f"{action}须由产品专家认可：提议人不能自己认可")
    if approver not in set(experts.get(product.upper()) or ()):
        raise ControlDataError(f"{action}须由产品专家认可：{approver} 不是 {product} 的产品专家")
    if not reason.strip():
        raise ControlDataError(f"{action}须写理由")
    _check_text(f"{action}理由", reason)


def reduce(db: Session, code: str, *, version: str, action: str, actor: str, approver: str, reason: str,
           checkpoint: str = "") -> dict[str, Any]:
    """删减或降级一个控制项（或其下一个检查点）：产品专家认可后改状态并记审计（只记编号、状态与理由长度）；会提交。"""
    from ..core import audit
    from .baseline_review import product_experts

    ctl = db.scalar(select(KbControl).where(KbControl.code == code, KbControl.catalog_version == version))
    if ctl is None:
        raise ControlDataError(f"控制项不存在：{code} {version}")
    row: KbControl | KbControlCheckpoint | None = ctl
    if checkpoint:
        row = db.scalar(select(KbControlCheckpoint).where(KbControlCheckpoint.control_id == ctl.id,
                                                          KbControlCheckpoint.code == f"{code}.{checkpoint}"))
        if row is None:
            raise ControlDataError(f"检查点不存在：{code}.{checkpoint}")
    check_reduction(action, product=ctl.product, actor=actor, approver=approver, reason=reason,
                    experts=product_experts(db))
    old, new = row.status, REDUCE_ACTIONS[action]
    if action == "降级" and old != "active":
        raise ControlDataError(f"只有在用（active）的才能降级：现为 {old}")
    if old == "retired":
        raise ControlDataError("已删减，不能再改")
    row.status = new
    db.commit()
    out = {"code": row.code, "version": version, "kind": action, "from": old, "to": new, "approver": approver}
    audit.record(db, actor=actor, action="kb.control.reduce", result="ok", **out, reason_len=len(reason))
    return out


def check_batch_approval(mappings: Mapping[str, Any], *, actor: str, known: set[str],
                         roles: Mapping[str, set[str]]) -> list[str]:
    """映射批次的认可校验（纯函数）：作者不能自审，认可人须是另一名知识专家；批次里有库里还没有的框架（新视角）
    须由业务负责人批（batch.view_approver）。作者取提交人（actor），不信批次里自报的 author。返回新框架编号。"""
    from ..core.permissions import KNOWLEDGE_EXPERT, PROJECT_LEAD

    b = mappings.get("batch") or {}
    reviewer, lead = str(b.get("reviewer") or ""), str(b.get("view_approver") or "")
    authors = {actor, str(b.get("author") or actor)}
    if not reviewer:
        raise ControlDataError("映射批次须由知识专家认可：缺认可人")
    if reviewer in authors:
        raise ControlDataError("映射批次作者不能自审，须由另一名知识专家认可")
    if KNOWLEDGE_EXPERT not in roles.get(reviewer, set()):
        raise ControlDataError(f"映射批次须由知识专家认可：{reviewer} 不是在用知识专家")
    new = sorted(set(mappings.get("frameworks") or {}) - known)
    if new and (not lead or PROJECT_LEAD not in roles.get(lead, set())):
        raise ControlDataError(f"新视角 {'、'.join(new)} 须由业务负责人批（view_approver）")
    return new


def import_batch(db: Session, catalog: Mapping[str, Any], mappings: Mapping[str, Any], *, actor: str) -> dict[str, int]:
    """扩展映射批次导入（新视角 / 新映射）：先核认可人再走 import_catalog，审计记认可人、新框架编号与计数；会提交。
    随镜像发布的种子文件（import_files）已经 PR 审阅，不走这里。"""
    from ..core import audit
    from ..core.permissions import roles_of
    from ..models import User

    names = {str((mappings.get("batch") or {}).get(k) or "") for k in ("reviewer", "view_approver")} - {""}
    roles = {u.username: roles_of(db, u.id) for u in db.scalars(
        select(User).where(User.username.in_(names), User.is_active.is_(True)))}
    known = set(db.scalars(select(KbFramework.code)))
    new = check_batch_approval(mappings, actor=actor, known=known, roles=roles)
    added = import_catalog(db, catalog, mappings)
    db.commit()
    b = mappings.get("batch") or {}
    audit.record(db, actor=actor, action="kb.mapping_batch.import", result="ok", reviewer=b.get("reviewer"),
                 view_approver=b.get("view_approver") or "", new_frameworks=new, **added)
    return added
