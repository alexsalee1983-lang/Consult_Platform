"""六期 工序 v2 5.7 / 6.12～6.13（#1503，A216）：验收 = 统一三关口 + 合同映射（含可选关口、商务与付款摘要）。

- 三个固定关口（各在对应会后，关口页 = 清单 + 放行按钮，前端 GateChecklist）：
  ① 启动会后：范围与计划确认单、授权书签回（签字凭证 kind=scope、授权台账必签项）；
  ② 中期汇报会后：差距分析报告客户确认（D4 有晚于最近签署的客户确认记录，client_ack）；
  ③ 结项汇报会后：只留“验收单签回”一项（签字凭证 kind=acceptance）。原“结项关口两项”（验收单 + 处置确认书）作废，
     处置确认书只是归档条件（disposal.py），不再算关口。
- 合同映射：合同要点基线（全景 delivery.acceptance 验收标准、constraints.payments 付款节点）的派生视图，逐条映射到关口。
  程序按关键词给初值（映射口径由咨询协调 md 承担，#1487）；条目可由项目经理手改，手改只存差异
  {条目号: 关口}，落在全景表 project_facts 的 gates.contract_map 一行，每次手改一条修订（project_fact_revisions）。
  这一行不在全景字段清单里，全景页不显示；不加迁移。
- 可选关口：合同另有阶段验收（如方案确认）时，映射到 opt-n4 的条目让“方案评审会后”出现一个可选关口；没有映射就不出现。
- 放行（只给本项目项目经理）：清单全满足才能放；放行人与时间记在项目配置快照 gates 键下（同关口 0，不加迁移）。
  关口 ③ 放行即登记验收：验收日 = 验收单签回件上的签字日期，沿用 retention.accept（保留期默认值不改），收尾倒计时由此起算；
  已登记过验收的不改。
- 驾驶舱“商务与付款”摘要按关口分组（payments），只读。
- 审计只记关口、条目号、修订号与计数，不记合同原文（红线 4）。
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import allowed, audit
from ..core.db import utcnow
from ..core.errors import ServiceError
from ..core.permissions import is_manager
from ..models import ClientSignProof, Deliverable, Project, ProjectFactRevision, User
from . import closeout, facts

KEY = "gates.released"   # 放行记录；不能叫 gates——快照里的 gates 是产品门禁规则列表（products/config.py）
MAP_KEY = "gates.contract_map"
MAP_FIELD = facts.Field(key=MAP_KEY, label="合同映射（验收条款与付款节点 → 关口）", dimension="gates", origin="",
                        ref="", readonly=False, products=())
FIXED = ("1", "2", "3")
OPTIONAL = ("opt-n4",)
META: dict[str, dict[str, str]] = {
    "1": {"name": "关口 ①", "title": "确认单与授权书签回", "after": "启动会后", "meeting": "n1-meet"},
    "2": {"name": "关口 ②", "title": "差距分析报告客户确认", "after": "中期汇报会后", "meeting": "n3-meet"},
    "3": {"name": "关口 ③", "title": "验收单签回", "after": "结项汇报会后", "meeting": "n5-meet"},
    "opt-n4": {"name": "可选关口", "title": "合同阶段验收（方案确认）", "after": "方案评审会后", "meeting": "n4-meet"},
}
# 程序初值的关键词（按顺序取第一条命中；“阶段验收”要排在“验收”前）
RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("opt-n4", ("方案确认", "方案评审", "阶段验收")),
    ("1", ("启动", "签订", "签约", "预付", "首付", "确认单", "授权")),
    ("2", ("中期", "差距", "现状")),
    ("3", ("验收", "结项", "尾款", "终验")),
)
KINDS = {"acceptance": "验收条款", "payment": "付款节点"}
STATUS = {"open": "未满足", "ready": "可放行", "passed": "已放行", "stale": "已放行 · 条件被推翻，需更新"}
NOT_MANAGER = "只有本项目的项目经理能放行或改映射"


class GatesError(ServiceError):
    pass


def _split(text: str) -> list[str]:
    return [t for x in re.split(r"[\n；;·]+", text or "") if (t := closeout._ACCEPT_NO.sub("", x).strip())]


def _value(db: Session, p: Project, key: str) -> str:
    f = facts.field_of(p, key)
    return facts._current_value(db, p, f) if f is not None else ""


def auto_gate(kind: str, text: str) -> str:
    for gid, words in RULES:
        if any(w in text for w in words):
            return gid
    return "3" if kind == "acceptance" else ""      # 验收条款默认挂验收（关口 ③）；付款节点看不出来就留“未映射”


def _overrides(db: Session, p: Project) -> tuple[dict[str, str], int]:
    row = facts.rows(db, p).get(MAP_KEY)
    if row is None:
        return {}, 0
    try:
        got = json.loads(row.value or "{}")
    except (TypeError, ValueError):
        got = {}
    return ({k: v for k, v in got.items() if isinstance(v, str)} if isinstance(got, dict) else {}), row.revision


def entries(db: Session, p: Project) -> tuple[list[dict[str, Any]], int]:
    over, rev = _overrides(db, p)
    out, seen = [], set()
    for kind, key in (("acceptance", "delivery.acceptance"), ("payment", "constraints.payments")):
        for text in _split(_value(db, p, key)):
            eid = f"{kind[0]}-{hashlib.sha256(text.encode('utf-8')).hexdigest()[:8]}"
            if eid in seen:
                continue
            seen.add(eid)
            auto = auto_gate(kind, text)
            gate = over.get(eid, auto)
            out.append({"id": eid, "kind": kind, "kind_name": KINDS[kind], "text": text, "gate": gate,
                        "auto_gate": auto, "manual": eid in over})
    return out, rev


def _released(db: Session, p: Project) -> dict[str, Any]:
    from . import depth
    snap = depth._snap(db, p)
    g = snap.get(KEY)
    if isinstance(g, dict) and g:
        return g
    # 旧数据兼容：#1566 之前放行记录写在 gates 键上，把产品门禁规则列表覆盖成了 dict；读到就迁回 KEY
    legacy = snap.get("gates")
    if isinstance(legacy, dict) and legacy:
        return legacy
    return {}


def _deliv(p: Project, code: str) -> Deliverable | None:
    return next((d for d in p.deliverables if d.code.upper() == code), None)


def _proof(db: Session, p: Project, kind: str) -> ClientSignProof | None:
    return db.scalar(select(ClientSignProof).where(ClientSignProof.project_id == p.id, ClientSignProof.kind == kind)
                     .order_by(ClientSignProof.id.desc()).limit(1))


def _ack_check(db: Session, p: Project, code: str, key: str, label: str) -> dict[str, Any]:
    from . import client_ack
    d = _deliv(p, code)
    ok = d is not None and client_ack.confirmed(db, p, d)
    return {"key": key, "label": label, "met": ok,
            "detail": "已登记晚于最近签署的客户确认记录" if ok else ("本项目没有这份交付件" if d is None
                                                       else "签署后登记客户确认邮件或纪要"),
            "to": f"docs?d={code}", "to_label": "去登记客户确认"}


def checks(db: Session, p: Project, gid: str) -> list[dict[str, Any]]:
    if gid == "1":
        from . import intake
        st = intake.auth_state(db, p)
        miss = [intake.AUTH_KINDS[k] for k in intake.required_auths(p) if not intake._signed(st, k)]
        from . import scope_ripple
        scope = _proof(db, p, "scope")
        resign = scope_ripple.resign_due(db, p) if scope else None     # A248：范围变更纳入后待补签 → 条件被推翻
        return [
            {"key": "scope_signed", "label": "范围与计划确认单签回", "met": scope is not None and resign is None,
             "detail": scope_ripple.resign_text(resign) if resign else
             f"签字日期 {scope.signed_on.isoformat()}" if scope else "上传确认单签字页",
             "to": scope_ripple.RESIGN_SEG if resign else "n1-meet", "to_label": "去补签" if resign else "去会后回收"},
            {"key": "auth_signed", "label": "授权书签回", "met": not miss,
             "detail": "必签项都已签回" if not miss else "还差：" + "、".join(miss),
             "to": "p0-facts?view=contract", "to_label": "去授权台账"},
        ]
    if gid == "2":
        return [_ack_check(db, p, "D4", "gap_confirmed", "差距分析报告客户确认")]
    if gid == "3":
        pr = _proof(db, p, "acceptance")
        return [{"key": "acceptance_signed", "label": "验收单签回", "met": pr is not None,
                 "detail": f"签字日期 {pr.signed_on.isoformat()}" if pr else "上传验收单签回件",
                 "to": "n5-close", "to_label": "去上传签回件"}]
    return [_ack_check(db, p, "D5", "stage_confirmed", "合同约定的阶段验收：方案客户确认")]


def _status(released: bool, ready: bool) -> str:
    """A248（总成 2.12 ②）：由条件实时算；已放行后条件被推翻的不显示“已放行”（放行快照保留）。"""
    if released:
        return "passed" if ready else "stale"
    return "ready" if ready else "open"


def _gate_ids(rows: list[dict[str, Any]]) -> list[str]:
    return [*FIXED, *[g for g in OPTIONAL if any(x["gate"] == g for x in rows)]]


def _gate_out(db: Session, p: Project, gid: str, rows: list[dict[str, Any]],
              rel: dict[str, Any], manager: bool) -> dict[str, Any]:
    cs = checks(db, p, gid)
    ready = all(c["met"] for c in cs)
    r = rel.get(gid) if isinstance(rel.get(gid), dict) else None
    status = _status(bool(r), ready)
    acts = {} if r else {"release": NOT_MANAGER if not manager else None if ready else "清单还有未满足项"}
    mine = [x for x in rows if x["gate"] == gid]
    return {"id": gid, **META[gid], "optional": gid in OPTIONAL, "checks": cs, "ready": ready, "status": status,
            "status_name": STATUS[status], "released": r,
            "clauses": [x for x in mine if x["kind"] == "acceptance"],
            "payments": [x for x in mine if x["kind"] == "payment"], **allowed.pack(acts)}


def _revisions(db: Session, p: Project) -> list[dict[str, Any]]:
    return [{"revision": r.revision, "actor": r.actor, "created_at": r.created_at} for r in db.scalars(
        select(ProjectFactRevision).where(ProjectFactRevision.project_id == p.id, ProjectFactRevision.key == MAP_KEY)
        .order_by(ProjectFactRevision.revision.desc()).limit(20))]


def view(db: Session, user: User, p: Project) -> dict[str, Any]:
    """GET /api/projects/{code}/gates：三关口（+ 映射出的可选关口）状态、合同映射清单、商务与付款按关口分组。"""
    rows, rev = entries(db, p)
    rel = _released(db, p)
    manager = is_manager(db, p, user)
    gates = [_gate_out(db, p, g, rows, rel, manager) for g in _gate_ids(rows)]
    ready = {g["id"]: g["status"] in ("ready", "passed") for g in gates}
    for x in rows:
        x["met"] = bool(ready.get(x["gate"]))
    return {"gates": gates, "map": rows, "unmapped": [x for x in rows if x["gate"] not in ready],
            "map_revision": rev, "map_revisions": _revisions(db, p),
            "choices": [{"id": g, "name": META[g]["name"], "after": META[g]["after"]} for g in (*FIXED, *OPTIONAL)],
            "accepted_on": p.accepted_on.isoformat() if p.accepted_on else None,
            "deletion_due_on": p.deletion_due_on.isoformat() if p.deletion_due_on else None,
            **allowed.pack({"edit_map": None if manager else NOT_MANAGER})}


def brief(db: Session, p: Project, gid: str) -> dict[str, Any]:
    """一个关口的简况（验收对照表等只读处用）。"""
    cs = checks(db, p, gid)
    r = _released(db, p).get(gid)
    ready = all(c["met"] for c in cs)
    return {"id": gid, "name": META[gid]["name"], "title": META[gid]["title"], "ready": ready,
            "status": _status(bool(r), ready)}


def _deny(db: Session, user: User, p: Project, action: str, **why: Any) -> None:
    audit.record(db, actor=user.username, action=action, result="denied", project_code=p.code, **why)
    db.commit()


def release(db: Session, user: User, p: Project, gid: str) -> dict[str, Any]:
    """POST /api/projects/{code}/gates/{gid}/release。"""
    action = "project.gates.release"
    rows, _ = entries(db, p)
    if gid not in _gate_ids(rows):
        raise GatesError(404, "没有这个关口")
    if not is_manager(db, p, user):
        _deny(db, user, p, action, gate=gid, reason="not_manager")
        raise GatesError(403, NOT_MANAGER)
    rel = _released(db, p)
    if rel.get(gid):
        raise GatesError(409, f"{META[gid]['name']}已放行")
    cs = checks(db, p, gid)
    unmet = [c for c in cs if not c["met"]]
    if unmet:
        _deny(db, user, p, action, gate=gid, reason="unmet", unmet=[c["key"] for c in unmet])
        raise GatesError(422, {"message": "清单还有未满足项，不能放行", "unmet": unmet})
    if gid == "3" and p.accepted_on is None:
        from . import retention
        pr = _proof(db, p, "acceptance")
        assert pr is not None                                       # 清单已满足 = 有验收单签回件
        try:
            retention.accept(db, user, p, pr.signed_on, None)      # 收尾倒计时起点 = 验收单签字日期（保留期默认值不改）
        except retention.RetentionError as e:
            raise GatesError(e.status, e.detail) from e
        db.refresh(p)
    from . import depth
    rel = _released(db, p)
    depth._save(db, depth._row(db, p), KEY, {**rel, gid: {"at": utcnow().isoformat(timespec="seconds"),
                                                         "by": user.username}})
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, gate=gid,
                 checks=len(cs))
    db.commit()
    return view(db, user, p)


def set_map(db: Session, user: User, p: Project, entry: str, gate: str | None, revision: int | None) -> dict[str, Any]:
    """PUT /api/projects/{code}/gates/map：手改一条映射（gate 为空 = 恢复程序初值）；带当前修订号防覆盖。"""
    action = "project.gates.map"
    if not is_manager(db, p, user):
        _deny(db, user, p, action, entry=entry, reason="not_manager")
        raise GatesError(403, NOT_MANAGER)
    rows, rev = entries(db, p)
    if entry not in {x["id"] for x in rows}:
        raise GatesError(404, "合同映射里没有这一条")
    if gate is not None and gate not in (*FIXED, *OPTIONAL):
        raise GatesError(422, "关口只能是 ①、②、③ 或可选关口")
    if revision is None or revision != rev:
        raise GatesError(409, {"message": "映射已被别人改过，请刷新后再改", "revision": rev})
    over, _ = _overrides(db, p)
    if gate is None:
        over.pop(entry, None)
    else:
        over[entry] = gate
    row = facts.rows(db, p).get(MAP_KEY)
    row = facts._write(db, user, p, MAP_FIELD, row, json.dumps(over, ensure_ascii=False, sort_keys=True),
                       "confirmed", "consultant", "合同映射手改")
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, entry=entry,
                 gate=gate or "auto", revision=row.revision)
    db.commit()
    return view(db, user, p)
