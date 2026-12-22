"""六期 工序 v2 4.6 / 5.7 / 6.1（#1502）：关口 0（立项 · 项目全景放行）。

- 关口页 = 清单 + 放行按钮：每一项“已满足 / 未满足（去处理 →）”，全部满足才能放行。关口 0 两项：
  ① 全景每个缺口都有去向（我来补 / 问客户 / 不需要）；② 知识准备度没有“来不及补”的红格，或业务负责人已在取舍卡上拍板。
  “来不及补” = 有不能写的章（知识预检取舍卡），且预计补齐日期晚于需要日期或还没排补齐日期。
- 预分类 A / B / C（谁能决定，程序规则给初值，不调模型；说明文本留给 #1492 由 Agent 起草）：
  B 已定需告知 = 有值且来源是合同 / 技术应答书 / 售前纪要（不一致项已选以合同为准或纳入范围的也是 B）；
  C 要客户定 = 客户侧事实维度（catalog.yaml 的 client_side）或已选“问客户”（不一致项交客户确认的也是 C）；其余 A 内部能定。
- 去向的读接口：“问客户”的缺口 → 启动材料待确认事项（asks）；C 类 → 启动会 PPT 待确认页、B 类 → PPT 正文（kickoff）。
  本单只出数据，不改 PPT 生成。
- 放行（只给本项目项目经理）：校验清单 → 锁定合同要点基线快照（范围、交付与验收、周期里程碑三维度，
  不含可填的会议计划日期）：还没有全景行的字段按当前预填值落一行修订，快照只记 {字段键: 修订号}，
  值从修订表按号取（修订只增不改，快照即不可变）。快照与放行人、时间、基线版本（取当前范围基线版本，
  变更签回后由变更登记册升版）及本体版本指纹（ontology_lock，#1584）记在项目配置快照 gate0 键下——只有键与号，不含客户原文；不加迁移。
  放行后这些字段在全景里不能再改，改动走变更登记册。
- 审计只记计数与基线版本，不记原文（红线 4）。
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import allowed, audit
from ..core.db import utcnow
from ..core.errors import ServiceError
from ..core.permissions import is_manager
from ..models import Project, ProjectFactRevision, User
from . import facts

KEY = "gate0"
BASELINE_DIMS = ("scope", "delivery", "schedule")
DOC_SOURCES = ("contract", "proposal", "presales")
CLASSES = {"A": "内部能定", "B": "已定需告知", "C": "要客户定"}
LOCKED = "合同要点基线已在关口 0 放行时锁定，改动走变更登记册"
NOT_MANAGER = "只有本项目的项目经理能放行"
RELEASED = "关口 0 已放行"


class Gate0Error(ServiceError):
    pass


def state(db: Session, p: Project) -> dict[str, Any] | None:
    from . import depth
    g = depth._snap(db, p).get(KEY)
    return g if isinstance(g, dict) else None


def locked_keys(db: Session, p: Project) -> set[str]:
    g = state(db, p)
    return set((g or {}).get("baseline") or {})


def classify(f: dict[str, Any], client_side: bool) -> str:
    if f.get("value") and f.get("source_type") in DOC_SOURCES:
        return "B"
    if client_side or f.get("status") == "gap_client":
        return "C"
    return "A"


def _items(p: Project, v: dict[str, Any]) -> list[dict[str, Any]]:
    """缺口（含已选“不需要”的）与不一致项，带去向与预分类。"""
    side = {d.key: d.client_side for d in facts.dimensions(p)}
    out = []
    for d in v["dimensions"]:
        for f in d["fields"]:
            if f["status"] not in facts.GAP_STATUSES or f["value"]:
                continue
            c = classify(f, side.get(d["key"], False))
            out.append({"kind": "gap", "key": f["key"], "label": f["label"], "dimension": d["name"],
                        "disposition": f["status"] if f["status"] in facts.GAP_CHOICES else "",
                        "disposition_name": facts.STATUSES[f["status"]].removeprefix("缺口·")
                        if f["status"] in facts.GAP_CHOICES else "", "reason": f["reason"],
                        "class": c, "class_name": CLASSES[c]})
    for x in v.get("inconsistencies") or []:
        choice = x.get("choice") or ""
        c = "B" if choice in ("contract", "include") else "C"
        out.append({"kind": "inconsistency", "key": x.get("fact_key") or x.get("key", ""), "label": x.get("name", ""),
                     "dimension": "", "disposition": choice, "disposition_name": "", "reason": "",
                     "class": c, "class_name": CLASSES[c]})
    return out


def _knowledge(db: Session, p: Project) -> dict[str, Any]:
    from . import depth, kb_precheck
    pre = kb_precheck.view(db, p)
    t = pre.get("tradeoff")
    st = depth.sync(db, p, t)
    late = bool(t and (t.get("late") or not t.get("expected_by")))
    decided = bool(st and st.get("state") == "decided")
    return {"late": late, "decided": decided, "blocked": (t or {}).get("blocked", 0),
            "expected_by": (t or {}).get("expected_by"), "need_by": pre.get("need_by")}


def checklist(db: Session, p: Project, v: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], list, dict]:
    v = v or facts.view(db, p)
    items = _items(p, v)
    open_gaps = [x for x in items if x["kind"] == "gap" and not x["disposition"]]
    k = _knowledge(db, p)
    if not k["late"]:
        kdetail = "没有来不及补的红格"
    elif k["decided"]:
        kdetail = f"{k['blocked']} 章不能写，业务负责人已在取舍卡上拍板"
    else:
        kdetail = (f"{k['blocked']} 章不能写，" + (f"预计 {k['expected_by']} 补齐，晚于需要日期 {k['need_by']}"
                   if k["expected_by"] else "补齐日期未排") + "；生成补齐计划或等业务负责人在取舍卡上拍板")
    checks = [
        {"key": "gaps", "label": "全景每个缺口都有去向", "met": not open_gaps,
         "detail": f"还有 {len(open_gaps)} 个缺口没选“我来补 / 问客户 / 不需要”" if open_gaps else "缺口都已选去向",
         "to": "p0-facts", "to_label": "去选去向"},
        {"key": "knowledge", "label": "知识准备度没有来不及补的红格（或业务负责人已拍板）",
         "met": not k["late"] or k["decided"], "detail": kdetail, "to": "p0-facts?view=kb", "to_label": "去看知识准备度"},
    ]
    return checks, items, k


def _baseline_out(db: Session, p: Project, g: dict[str, Any]) -> list[dict[str, Any]]:
    snap = g.get("baseline") or {}
    if not snap:
        return []
    revs = {(r.key, r.revision): r for r in db.scalars(select(ProjectFactRevision).where(
        ProjectFactRevision.project_id == p.id, ProjectFactRevision.key.in_(list(snap))))}
    out = []
    for key, rev in snap.items():
        f = facts.field_of(p, key)
        r = revs.get((key, rev))
        out.append({"key": key, "label": f.label if f else key, "revision": rev,
                    "value": r.value if r is not None else "", "status": r.status if r is not None else ""})
    return out


def view(db: Session, user: User, p: Project) -> dict[str, Any]:
    """GET /api/projects/{code}/gate0。"""
    checks, items, _ = checklist(db, p)
    g = state(db, p)
    ready = all(c["met"] for c in checks)
    acts = {} if g else {"release": None if is_manager(db, p, user) else NOT_MANAGER}
    if g is None and ready is False and acts.get("release") is None:
        acts["release"] = "清单还有未满足项"
    asks = [x for x in items if x["kind"] == "gap" and x["disposition"] == "gap_client"]
    released = None if g is None else {"at": g.get("at"), "by": g.get("by", ""), "baseline_version": g.get("baseline_version"),
                                       "baseline": _baseline_out(db, p, g),
                                       "ontology_version": (g.get("ontology") or {}).get("version")}
    return {"checks": checks, "ready": ready, "released": released, "items": items,
            "counts": {c: sum(1 for x in items if x["class"] == c) for c in CLASSES},
            "asks": asks, "kickoff": {"confirm": [x for x in items if x["class"] == "C"],
                                      "body": [x for x in items if x["class"] == "B"]},
            "classes": CLASSES, **allowed.pack(acts)}


def release(db: Session, user: User, p: Project) -> dict[str, Any]:
    """POST /api/projects/{code}/gate0/release：校验清单 + 锁定合同要点基线快照。"""
    action = "project.gate0.release"
    if not is_manager(db, p, user):
        audit.record(db, actor=user.username, action=action, result="denied", project_code=p.code, reason="not_manager")
        db.commit()
        raise Gate0Error(403, NOT_MANAGER)
    if state(db, p) is not None:
        raise Gate0Error(409, RELEASED)
    v = facts.view(db, p)
    checks, items, _ = checklist(db, p, v)
    unmet = [c for c in checks if not c["met"]]
    if unmet:
        audit.record(db, actor=user.username, action=action, result="denied", project_code=p.code,
                     reason="unmet", unmet=[c["key"] for c in unmet])
        db.commit()
        raise Gate0Error(422, {"message": "清单还有未满足项，不能放行", "unmet": unmet})
    from . import depth, requirements
    got = facts.rows(db, p)
    snap: dict[str, int] = {}
    for d in v["dimensions"]:
        if d["key"] not in BASELINE_DIMS:
            continue
        for x in d["fields"]:
            f = facts.field_of(p, x["key"])
            if f is None or not f.readonly:
                continue
            row = got.get(f.key)
            if row is None:   # 预填值落一行修订，快照才能按号取回
                row = facts._write(db, user, p, f, None, x["value"], x["status"], x["source_type"] or "contract",
                                   x["source_ref"])
            snap[f.key] = row.revision
    version = requirements.baseline(db, p)
    from . import ontology_lock   # 同时锁本体版本（总成 v3.5 5.x，#1584）
    g = {"at": utcnow().isoformat(timespec="seconds"), "by": user.username, "baseline_version": version, "baseline": snap,
         "ontology": ontology_lock.lock(db, p)}
    depth._save(db, depth._row(db, p), KEY, g)
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code,
                 baseline_version=version, ontology_version=g["ontology"]["version"], fields=len(snap), gaps=sum(1 for x in items if x["kind"] == "gap"))
    db.commit()
    return view(db, user, p)
