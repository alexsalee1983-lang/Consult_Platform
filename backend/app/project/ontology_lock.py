"""六期 #1584（总成 v3.5 5.x“本体版本锁定”，负责人 12-17 同意本体 v7 第 4 项）：关口 0 锁本体版本、升版出影响清单。

- 锁定：关口 0 放行时（gate0.release）把本项目产品所用本体（控制项、检查点；检查点下的评分标准、证据项节点随检查点内容
  一起算）的指纹记进项目配置快照 gate0 键下的 ontology：目录版本号、总摘要、逐节点短摘要 {节点编号: 摘要}。
  只有编号与摘要，不含正文；不加迁移（同 gate0 基线快照）。
- 影响清单（GET /api/projects/{code}/ontology-lock）：本体（knowledge/controls/v0.yaml）与锁定指纹逐节点比，列出改动 / 新增 / 删除的
  检查点与控制项，再落到本项目：受影响的问卷题（本项目问卷包里挂在这些控制项上的题）、取证矩阵行（发现表里这些控制项的行，
  含证据编号数）、报告段（这些控制项被差距分析报告引用时的发现表、分域分析两章）。
- 选择（POST .../ontology-lock/decide，只给本项目项目经理，在 交付设置 里点）：
  升级 = 锁定指纹换成当前本体，受影响报告段标“需更新”（loops.on_upstream_change，总成 2.12）；
  保持 = 仍用锁定版本，记下已看过的当前摘要，同一版本不再提示。两种都审计原版本 / 新版本（只记版本号与摘要、计数）。
- 程序规则，不调模型；审计不记原文（红线 4）。
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import allowed, audit
from ..core.db import utcnow
from ..core.errors import ServiceError
from ..core.permissions import is_manager
from ..kb import ontology
from ..models import Finding, Project, SurveyPack, SurveyQuestion, User
from . import depth, gate0, loops, survey

KEY = "ontology"
CHOICES = {"upgrade": "升级", "keep": "保持"}
CHANGES = {"changed": "已改动", "added": "新增", "removed": "已删除"}
NOT_LOCKED = "关口 0 还没放行，本体版本还没锁定"
NOT_MANAGER = "只有本项目的项目经理能选升级或保持"
NO_CHANGE = "本体没有升版，不需要选择"
BAD_CHOICE = "只能选升级或保持"
STALE = "本体升版"


class OntologyLockError(ServiceError):
    pass


def _h(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()[:12]


def _catalog() -> dict[str, Any]:
    from ..products.config import catalog_dir
    return ontology._read(catalog_dir() / ontology.CONTROLS_FILE)


def fingerprint(product: str) -> dict[str, Any]:
    """本产品所用本体的指纹：控制项（不含检查点的部分）与每个检查点（含其下评分标准、证据项）各一个短摘要。"""
    cat = _catalog()
    nodes: dict[str, str] = {}
    for c in cat.get("controls") or []:
        if not isinstance(c, dict) or c.get("product") != product:
            continue
        cid = str(c.get("id", ""))
        nodes[cid] = _h({k: v for k, v in c.items() if k != "checkpoints"})
        for cp in c.get("checkpoints") or []:
            if isinstance(cp, dict):
                nodes[f"{cid}.{cp.get('id', '')}"] = _h(cp)
    return {"version": str(cat.get("version", "")), "digest": _h(nodes), "nodes": nodes}


def _product(db: Session, p: Project) -> str:
    return depth._row(db, p).product


def lock(db: Session, p: Project) -> dict[str, Any]:
    """关口 0 放行时调用：返回要记进 gate0 快照的本体指纹。"""
    return {**fingerprint(_product(db, p)), "at": utcnow().isoformat(timespec="seconds")}


def _diff(old: dict[str, str], new: dict[str, str]) -> list[dict[str, str]]:
    out = [{"node": k, "change": "removed"} for k in old if k not in new]
    out += [{"node": k, "change": "added"} for k in new if k not in old]
    out += [{"node": k, "change": "changed"} for k in old if k in new and old[k] != new[k]]
    out.sort(key=lambda x: x["node"])
    return [{**x, "change_name": CHANGES[x["change"]], "kind": "检查点" if x["node"].count(".") >= 3 else "控制项"}
            for x in out]


def _control(node: str) -> str:
    return ".".join(node.split(".")[:3])


def impact(db: Session, p: Project, locked: dict[str, Any], cur: dict[str, Any]) -> dict[str, Any]:
    """锁定指纹 vs 当前本体：受影响节点 → 本项目的问卷题、取证矩阵行、报告段。"""
    nodes = _diff(locked.get("nodes") or {}, cur["nodes"])
    ctrls = {_control(x["node"]) for x in nodes}
    qids = {q for pack in db.scalars(select(SurveyPack).where(SurveyPack.project_id == p.id)) for q in pack.qids or []}
    qs = db.scalars(select(SurveyQuestion).where(SurveyQuestion.qid.in_(qids)).order_by(SurveyQuestion.qid))         if qids and ctrls else []
    questions = [{"qid": q.qid, "control": q.control} for q in qs if ctrls & set(q.control.split(","))]
    rows = [{"fid": f.fid, "control": f.control_code, "evidence": len(f.evidence_refs or [])} for f in db.scalars(
        select(Finding).where(Finding.project_id == p.id, Finding.control_code.in_(ctrls)).order_by(Finding.fid))
            ] if ctrls else []
    cited = ctrls & survey.cited_controls(db, p) if ctrls else set()
    sections = [{"deliverable": "D4", "seq": seq, "title": name} for seq, name in survey.REPORT_SECTIONS] if cited else []
    return {"nodes": nodes, "controls": sorted(ctrls), "questions": questions, "evidence_rows": rows,
            "report_sections": sections}


def _state(db: Session, p: Project) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    g = gate0.state(db, p)
    return g, (g or {}).get(KEY) if g else None


def view(db: Session, user: User, p: Project) -> dict[str, Any]:
    """GET /api/projects/{code}/ontology-lock：锁定版本、当前版本、影响清单与可做的选择。"""
    cur = fingerprint(_product(db, p))
    g, lk = _state(db, p)
    current = {"version": cur["version"], "digest": cur["digest"]}
    if lk is None:
        return {"locked": None, "current": current, "upgrade_available": False, "impact": None,
                "reason": NOT_LOCKED if g is None else "", **allowed.pack({"decide": NOT_LOCKED})}
    pending = lk.get("digest") != cur["digest"]
    kept = pending and lk.get("kept_digest") == cur["digest"]
    deny = None if is_manager(db, p, user) else NOT_MANAGER
    return {"locked": {"version": lk.get("version"), "digest": lk.get("digest"), "at": lk.get("at")},
            "current": current, "upgrade_available": pending, "kept": kept,
            "impact": impact(db, p, lk, cur) if pending else None, "history": lk.get("history", []),
            **allowed.pack({"decide": deny if pending else NO_CHANGE})}


def decide(db: Session, user: User, p: Project, choice: str) -> dict[str, Any]:
    """POST /api/projects/{code}/ontology-lock/decide：项目经理选升级 / 保持。"""
    action = "project.ontology.decide"
    if choice not in CHOICES:
        raise OntologyLockError(422, BAD_CHOICE)
    if not is_manager(db, p, user):
        audit.record(db, actor=user.username, action=action, result="denied", project_code=p.code, reason="not_manager")
        db.commit()
        raise OntologyLockError(403, NOT_MANAGER)
    g, lk = _state(db, p)
    if g is None or lk is None:
        raise OntologyLockError(409, NOT_LOCKED)
    cur = fingerprint(_product(db, p))
    if lk.get("digest") == cur["digest"]:
        raise OntologyLockError(409, NO_CHANGE)
    imp = impact(db, p, lk, cur)
    now = utcnow().isoformat(timespec="seconds")
    entry = {"at": now, "by": user.username, "choice": choice, "from": lk.get("version"), "from_digest": lk.get("digest"),
             "to": cur["version"], "to_digest": cur["digest"], "nodes": len(imp["nodes"])}
    history = [*lk.get("history", []), entry]
    marked = 0
    if choice == "upgrade":
        new = {**cur, "at": now, "history": history}
        marked = loops.on_upstream_change(db, p, STALE, [(s["deliverable"], s["seq"]) for s in imp["report_sections"]])
    else:
        new = {**lk, "kept_digest": cur["digest"], "history": history}
    depth._save(db, depth._row(db, p), gate0.KEY, {**g, KEY: new})
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, choice=choice,
                 from_version=entry["from"], from_digest=entry["from_digest"], to_version=entry["to"],
                 to_digest=entry["to_digest"], nodes=len(imp["nodes"]), questions=len(imp["questions"]),
                 evidence_rows=len(imp["evidence_rows"]), sections_marked=marked)
    db.commit()
    return view(db, user, p)
