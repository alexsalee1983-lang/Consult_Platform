"""六期 B48①：写稿时提示知识缺口（docs/平台整体设计总成.md P1“写稿时提示知识缺口”；docs/知识健康口径v3.3.md 第七节第 10 行）。

- 编辑器知识侧栏按本章槽位显示三态 + 原因（v4 定稿，全平台同一口径），状态只读 B70 对账结果（kb_writable._run），不另算：
  可写 = 槽位可用；勉强 = 槽位勉强（即将生效、未达可信、冲突未决）或可选槽位缺（能写，要核对）；
  不能写 = 必填或依据层槽位缺（同 reconcile.chapter_status 判章不能写的条件）。原因：没有 / 过时 / 不可信 / 找不到（缺映射）。
  需求未定义的章（灰）不列槽位、不计缺口。
- 缺槽一键转成知识任务：本槽位的对账缺口（reconcile.collect_gaps，口径同 B41 feed、A101 预检）按“写稿缺槽”触发源记进缺口池
  kb_gaps，由 B45 每周分流；事件编号是 项目 id + 槽位 的哈希——同一项目同一槽位只记一次，知识侧看不到项目代号。
  缺映射的依据槽位不出缺口（线 2 补映射），侧栏只提示。交付侧只写缺口池，不写知识库。
纯程序、不调模型；只出编号、计数与状态；审计只记计数与层。资质边界：只说知识能否支撑差距分析与整改建议。
"""
from __future__ import annotations

import hashlib
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..kb import acquisition as acq
from ..kb import gap_loop, gap_pool, reconcile
from ..models import Deliverable, KbGap, Project, User
from . import deliverables, kb_precheck, kb_writable

KIND = "draft"
LABEL = {"ok": "可写", "weak": "勉强", "blocked": "不能写"}
ORDER = ("blocked", "weak", "ok")                          # 差 → 好
NOT_FOUND = "找不到"
NO_MAPPING = "依据缺映射，由知识侧补映射后自动出缺口"


class DraftGapError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


def slot_state(s: dict[str, Any]) -> str:
    if s["state"] == "ok":
        return "ok"
    if s["state"] == "missing":
        return "blocked" if s.get("required") or s["layer"] == "依据" else "weak"
    return "weak"


def event_ref(p: Project, slot: str) -> str:
    return "draft-" + hashlib.sha256(f"project:{p.id}:slot:{slot}".encode()).hexdigest()[:12]


def _chapter(db: Session, p: Project, d: Deliverable, seq: int) -> tuple[str, dict | None, dict | None, Any]:
    deliverables.require_section(d, seq)
    eng = reconcile.Engine(db)
    product, result = kb_writable._run(db, p, eng)
    key = kb_writable.chapter_key(product, d.code, seq)
    ch = next((c for c in (result or {}).get("chapter_list", []) if c["chapter"] == key), None)
    return product, result, ch, eng


def _slot_gaps(product: str, result: dict, ch: dict, s: dict, eng: Any) -> list[dict[str, Any]]:
    """只含这一格的对账结果 → 缺口（依据层按条款同框架合一，方法、实践层按槽位）。"""
    one = {"industry": result.get("industry", ""), "jurisdiction": result.get("jurisdiction", ""),
           "chapter_list": [{**ch, "slots": [s]}]}
    return reconcile.collect_gaps([(product, one, 1.0, True)], eng.frameworks, eng.rules)[0]


def _view(db: Session, p: Project, product: str, result: dict | None, ch: dict | None, eng: Any) -> dict[str, Any]:
    if ch is None or ch["status"] == "grey" or result is None:
        return {"product": product, "chapter": "", "status": "grey", "label": reconcile.LABEL["grey"],
                "slots": [], "counts": {k: 0 for k in LABEL}}
    rows = []
    for s in ch["slots"]:
        st = slot_state(s)
        keys = [g["key"] for g in _slot_gaps(product, result, ch, s, eng)] if st != "ok" else []
        rows.append({"slot": s["slot"], "title": str(s.get("title") or s["slot"]), "layer": s["layer"],
                     "required": bool(s.get("required")), "state": st, "label": LABEL[st],
                     "reasons": [reconcile.REASONS[r] for r in s.get("reasons", [])], "keys": keys,
                     "note": NO_MAPPING if st != "ok" and not keys and s.get("no_mapping") else ""})
        if rows[-1]["note"]:
            rows[-1]["reasons"].append(NOT_FOUND)
    gaps = {g.gap_key: g for g in db.scalars(select(KbGap).where(
        KbGap.gap_key.in_({k for r in rows for k in r["keys"]})))} if any(r["keys"] for r in rows) else {}
    for r in rows:
        ref = event_ref(p, r["slot"])
        mine = [gaps[k] for k in r.pop("keys") if k in gaps and ref in (gaps[k].events or [])]
        r["can_push"] = r["state"] != "ok" and not r["note"]
        task = "pending" if not mine else ("open" if any(g.status == "open" for g in mine) else "closed")
        r["task"], r["task_label"] = task, kb_precheck.GAP_STATE[task]
    rows.sort(key=lambda r: ORDER.index(r["state"]))
    return {"product": product, "chapter": ch["chapter"], "status": ch["status"],
            "label": reconcile.LABEL[ch["status"]], "slots": rows[:100],
            "counts": {k: sum(1 for r in rows if r["state"] == k) for k in LABEL}}


def view(db: Session, p: Project, d: Deliverable, seq: int) -> dict[str, Any]:
    """GET …/deliverables/{dcode}/sections/{seq}/kb-slots。"""
    product, result, ch, eng = _chapter(db, p, d, seq)
    return _view(db, p, product, result, ch, eng)


def push(db: Session, p: Project, d: Deliverable, seq: int, slot: str, user: User) -> dict[str, Any]:
    """POST …/sections/{seq}/kb-slots/{slot}/gap：这一格的缺口按“写稿缺槽”记进缺口池（调用方已核项目成员）。"""
    product, result, ch, eng = _chapter(db, p, d, seq)
    s = next((x for x in (ch or {}).get("slots", []) if x["slot"] == slot), None)
    if s is None or result is None or ch is None:
        raise DraftGapError(404, "本章没有这个槽位")
    if slot_state(s) == "ok":
        raise DraftGapError(409, "这一格可写，不用转成知识任务")
    gaps = _slot_gaps(product, result, ch, s, eng)
    if not gaps:
        raise DraftGapError(409, NO_MAPPING)
    by, ref = kb_precheck.need_by(p), event_ref(p, slot)
    gap_pool.record(db, [acq.Signal(g["key"], KIND, ref, impact=max(1, round(g["urgency"])), due=by) for g in gaps])
    gap_loop._set_need(db, {g["key"]: gap_loop.need_of_layer(g["key"], g["layer"]) for g in gaps})
    for r in db.scalars(select(KbGap).where(KbGap.gap_key.in_([g["key"] for g in gaps]), KbGap.status == "open")):
        if r.need_by is None or r.need_by > by:
            r.need_by = by
    db.commit()
    audit.record(db, actor=user.username, action="project.kb_draft_gap", result="allowed", project_code=p.code,
                 deliverable=d.code, seq=seq, layer=s["layer"], gaps=len(gaps))
    return _view(db, p, product, result, ch, eng)
