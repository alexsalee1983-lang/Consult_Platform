"""六期 走查 C5（总成 v3.5 第四节“完成”行、6.0 第 7 条）：知识卡乐观更新的后端——单格增量重算。

人点“认可 / 通过”让版本发布后（review.review、专家改稿后认可），排一个 kb.cell_recheck 后台任务（jobs.enqueue）：
- 只重算这条条目挂的检查点落到的槽位（不跑全量对账、不重算快照），在各 行业 × 地域 组合下比较发布前
  （上一现行版本，没有就当这条不存在）与发布后的槽位状态（不能写 → 勉强 → 可写）；
- 有槽位变好，或受影响槽位本来就都可写 → better：关卡（前端“已处理 · 等重算”里消失并提示），审计记一条；
- 受影响槽位有未可用的、但一个也没变好 → same：卡回到认可人的“我的任务”（kb_recheck 卡），写明原因，
  原因与下一步沿用投料后格子没变好的口径（gap_plan.NEXT）；条目没挂控制项或没有槽位落到它 → 原因“找不到”。
结果只写回任务 payload（编号、状态码、原因码、槽位计数），不另建表、无迁移；审计只记编号与计数，不记正文。
"""
from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import aware, utcnow
from ..models import Job, KbItem, KbVersion
from ..services import jobs
from . import reconcile as rc

KIND = "kb.cell_recheck"
RANK = {"missing": 0, "weak": 1, "ok": 2}
KEEP_DAYS = 14                              # 没变好的退回卡最多挂 14 天；之后再认可同一条目变好即收
REASON_ORDER = ("notfound", "untrusted", "stale", "none")


def affected(demands: Mapping[str, rc.Demand], controls: Iterable[str]) -> list[tuple[str, dict[str, Any]]]:
    """条目挂的控制项 / 检查点落到的（产品, 槽位）；判定与对账同一口径（Supply.covers）。"""
    probe = rc.Supply(0, tuple(str(c).strip().upper() for c in controls if str(c).strip()), "")
    if not probe.controls:
        return []
    return [(p, s) for p, d in sorted(demands.items()) for ch in sorted(d.chapters) for s in d.chapters[ch]
            if probe.covers(str(s["checkpoint"]))]


def _state(slot: Mapping[str, Any], product: str, supply: list[rc.Supply], ind: str, jur: str, inputs: Mapping[str, Any]
           ) -> dict[str, Any]:
    ref = str(slot["checkpoint"]).upper()
    pool = [s for s in supply if s.covers(ref)]          # 只带覆盖这个检查点的供给
    r = rc.judge_slot(slot, pool, ind, jur, inputs["clauses"], inputs["frameworks"], inputs["rules"])
    if rc.slot_key(product, r["slot"]) in inputs["notfound"]:
        from . import slot_findable

        r = slot_findable.mark(r)
    return r


def diff(slots: list[tuple[str, dict[str, Any]]], before: list[rc.Supply], after: list[rc.Supply],
         scopes: Iterable[tuple[str, str]], inputs: Mapping[str, Any]) -> dict[str, Any]:
    """受影响槽位逐个组合比较前后状态。纯函数：只判传进来的槽位。"""
    rows = []
    for ind, jur in scopes:
        for product, slot in slots:
            if not rc._applies(slot, ind, jur):
                continue
            b = _state(slot, product, before, ind, jur, inputs)
            a = _state(slot, product, after, ind, jur, inputs)
            rows.append((RANK[b["state"]], RANK[a["state"]], a))
    if not rows:
        return {"result": "same", "reason": "notfound", "slots": 0, "improved": 0}
    improved = sum(a > b for b, a, _ in rows)
    if improved or all(a == RANK["ok"] for _, a, _ in rows):
        return {"result": "better", "reason": "", "slots": len(rows), "improved": improved}
    why = Counter(x for _, a, r in rows if a != RANK["ok"] for x in r["reasons"])
    reason = max(REASON_ORDER, key=lambda x: (why.get(x, 0), -REASON_ORDER.index(x))) if why else "none"
    return {"result": "same", "reason": reason, "slots": len(rows), "improved": 0}


def queue(db: Session, v: KbVersion, prev_id: int | None, actor: str) -> int:
    """版本发布后排单格增量重算（会提交）。prev_id：发布前条目的现行版本（没有为空）。"""
    return jobs.enqueue(db, KIND, {"version": v.id, "item": v.item_id, "prev": prev_id, "doc": v.item.doc_id},
                        created_by=actor, max_attempts=3)


def recheck(db: Session, payload: Mapping[str, Any], base: Path | None = None) -> dict[str, Any]:
    item = db.get(KbItem, int(payload.get("item") or 0))
    if item is None:
        return {"result": "same", "reason": "notfound", "slots": 0, "improved": 0}
    eng = rc.Engine(db, base)
    slots = affected(eng.demands, item.control_ids or [])
    refs = {str(s["checkpoint"]).upper() for _, s in slots}
    after = [s for s in eng.supply if any(s.covers(r) for r in refs)]   # 只带覆盖受影响检查点的供给
    before = [s for s in after if s.id != item.id]
    prev = db.get(KbVersion, int(payload["prev"])) if payload.get("prev") else None
    if prev is not None and prev.id != payload.get("version"):
        before.append(rc.supply_of(item, prev, utcnow().date(), eng.rules))
    inputs = {"clauses": eng._clauses, "frameworks": eng.frameworks, "rules": eng.rules, "notfound": eng.notfound}
    return diff(slots, before, after, eng.scopes(), inputs)


@jobs.handler(KIND, with_db=True)
def _run(db: Session, payload: dict, ctx: jobs.JobContext | None) -> None:
    out = recheck(db, payload)
    job = db.get(Job, ctx.job_id) if ctx is not None else None
    if job is not None:
        job.payload = json.dumps({**payload, **out}, ensure_ascii=False, sort_keys=True)
    audit.record(db, actor=(ctx.created_by if ctx else "") or "platform", action="kb.cell_recheck",
                 result="allowed", doc_id=str(payload.get("doc") or ""), outcome=out["result"],
                 reason=out["reason"] or None, slots=out["slots"], improved=out["improved"])
    db.commit()


def _load(j: Job) -> dict[str, Any]:
    try:
        p = json.loads(j.payload or "{}")
    except ValueError:
        p = {}
    return p if isinstance(p, dict) else {}


def rechecking(db: Session, me: str) -> list[dict[str, Any]]:
    """本人认可后还在排队 / 重算中的（“已处理 · 等重算”分组）：任务编号与条目编号，不含正文。"""
    rows = db.scalars(select(Job).where(Job.kind == KIND, Job.created_by == me[:64],
                                        Job.status.in_((jobs.QUEUED, jobs.RUNNING))).order_by(Job.id))
    return [{"job": j.id, "doc_id": str(_load(j).get("doc") or "")} for j in rows]


def returned(db: Session, me: str, now: Any = None) -> list[tuple[Job, dict[str, Any]]]:
    """本人认可后格子没变好、退回待处理的（KEEP_DAYS 内；同一条目之后又有变好的重算即收）。"""
    return returned_by_user(db, now).get(me[:64], [])


def returned_by_user(db: Session, now: Any = None) -> dict[str, list[tuple[Job, dict[str, Any]]]]:
    """按认可人分组一次读齐（逐位专家收集待办时 SQL 条数不随人数增长，#1403 口径）。"""
    cut = (now or utcnow()) - timedelta(days=KEEP_DAYS)
    rows = list(db.scalars(select(Job).where(Job.kind == KIND, Job.status == jobs.DONE).order_by(Job.id)))
    last: dict[tuple[str, Any], tuple[Job, dict[str, Any]]] = {}
    for j in rows:
        p = _load(j)
        last[(j.created_by or "", p.get("item"))] = (j, p)   # 同一人同一条目只看最近一次
    out: dict[str, list[tuple[Job, dict[str, Any]]]] = {}
    for (who, _), (j, p) in last.items():
        if p.get("result") == "same" and j.finished_at is not None and aware(j.finished_at) >= cut:
            out.setdefault(who, []).append((j, p))
    return out
