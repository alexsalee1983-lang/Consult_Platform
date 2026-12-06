"""六期 B72：需求发现与防刷绿（docs/知识健康口径v3.3.md 第三节第 1 层“需求发现”、第六节“防刷绿”；开发计划 v3.3 第 4 波）。

- **需求发现**：顾问检索零命中（审计 kb.search / kb.basis，results = 0）按检索词摘要哈希 × 产品聚类，近 discovery_days 天内
  同类 ≥ zero_hit_min 次 → “新增槽位提议”卡给知识专家（产品专家）。审计不记检索原文，卡上只有产品、阶段、次数；
  专家采纳或不采纳都进审计（kb.slot_proposal），处理过的同类不再出卡。取代 kbmap“覆盖与缺口”里零命中排序的用途。
- **防刷绿**：槽位删减或降级（need 变少、required 由是变否）须知识专家认可并进审计（kb.slot_change）。
  基线 = 最近一份健康快照里的槽位指纹；未认可的删减、降级在下一份快照里原样保留（不会因为快照滚动而“自动转正”），
  认可后下一份快照才按新配置记。
- 参数在 knowledge/controls/health_rules_v1.yaml 的 reconcile.discovery 段（试行 r1）。
资质边界：只判断知识需求是否被定义，不涉及测评或认证结论。
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..models import AuditLog, User
from ..models.kb import KbHealthSnapshot

SEARCH_ACTIONS = ("kb.search", "kb.basis")
PROPOSAL_ACTION = "kb.slot_proposal"
CHANGE_ACTION = "kb.slot_change"
DECISIONS = {"accept": "采纳", "dismiss": "不采纳"}
SLOTS_KEY = "slots"                                   # 快照 v33 段里的槽位指纹
LINK = "/kb/health?discovery=1"


class DiscoveryError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


def _ref(*parts: str) -> int:
    """稳定的卡片编号（int32 内）：同一聚类 / 同一处改动每次算出来一样。"""
    return int(hashlib.sha256("|".join(parts).encode()).hexdigest()[:7], 16)


def _details(db: Session, actions: Iterable[str], since: datetime | None = None,
             result: str | None = None) -> Iterable[tuple[datetime, dict[str, Any]]]:
    q = select(AuditLog.at, AuditLog.detail).where(AuditLog.action.in_(tuple(actions)))
    if since is not None:
        q = q.where(AuditLog.at >= since)
    if result is not None:
        q = q.where(AuditLog.result == result)
    for at, d in db.execute(q):
        try:
            yield at, json.loads(d or "{}")
        except ValueError:
            continue


# ---- 需求发现：零命中聚类 ----

def cluster(rows: Iterable[tuple[datetime, Mapping[str, Any]]], min_hits: int) -> list[dict[str, Any]]:
    """零命中检索 → 聚类（检索词摘要哈希 × 产品）；同类 ≥ min_hits 次的出提议。没有摘要哈希的不聚类。"""
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for at, x in rows:
        if x.get("results") != 0 or not x.get("query_sha"):
            continue
        f = x.get("filters") or {}
        key = (str(x["query_sha"]), str(f.get("product") or ""))
        g = groups.setdefault(key, {"query_sha": key[0], "product": key[1], "hits": 0, "stages": set(),
                                    "first_at": at, "last_at": at})
        g["hits"] += 1
        if f.get("stage"):
            g["stages"].add(str(f["stage"]))
        g["first_at"], g["last_at"] = min(g["first_at"], at), max(g["last_at"], at)
    out = []
    for (sha, prod), g in groups.items():
        if g["hits"] >= min_hits:
            out.append({**g, "ref_id": _ref("zero", sha, prod), "stages": sorted(g["stages"])})
    out.sort(key=lambda g: (-g["hits"], g["product"], g["query_sha"]))
    return out


def proposals(db: Session, base: Path | None = None, now: datetime | None = None) -> list[dict[str, Any]]:
    """待处理的新增槽位提议（处理过的聚类不再出现）。"""
    from .reconcile import load_rules

    rules = load_rules(base)
    since = (now or utcnow()) - timedelta(days=rules.discovery_days)
    done = {int(x.get("ref_id", -1)) for _, x in _details(db, (PROPOSAL_ACTION,))}
    rows = _details(db, SEARCH_ACTIONS, since, "allowed")
    return [p for p in cluster(rows, rules.zero_hit_min) if p["ref_id"] not in done]


def _title(p: Mapping[str, Any]) -> str:
    where = p["product"] or "未限定产品"
    stage = f"（{'、'.join(p['stages'])}）" if p["stages"] else ""
    return f"新增槽位提议：{where}{stage}同类检索零命中 {p['hits']} 次"


def decide_proposal(db: Session, user: User, ref_id: int, decision: str, base: Path | None = None) -> dict[str, Any]:
    if decision not in DECISIONS:
        raise DiscoveryError(422, "decision 只能是 accept 或 dismiss")
    p = next((x for x in proposals(db, base) if x["ref_id"] == ref_id), None)
    if p is None:
        raise DiscoveryError(404, "提议不存在或已处理")
    audit.record(db, actor=user.username, action=PROPOSAL_ACTION, result=decision, ref_id=ref_id,
                 product=p["product"], hits=p["hits"], query_sha=p["query_sha"])
    return {"ref_id": ref_id, "decision": decision}


# ---- 防刷绿：槽位删减、降级须认可 ----

def fingerprint(demands: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """新格式槽位指纹：产品:章节:槽位编号 → 检查点、层、need、required（只存编号与数值，不存检索词）。"""
    out: dict[str, dict[str, Any]] = {}
    for prod, d in demands.items():
        for ch, slots in d.chapters.items():
            for s in slots:
                out[f"{prod}:{ch}:{s.get('id', '')}"] = {
                    "checkpoint": str(s.get("checkpoint", "")), "layer": str(s.get("layer", "")),
                    "need": int(s.get("need", 1) or 1), "required": bool(s.get("required", False))}
    return out


def _sig(key: str, old: Mapping[str, Any], new: Mapping[str, Any] | None) -> str:
    return hashlib.sha256(json.dumps([key, old, new], sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def diff(baseline: Mapping[str, Mapping[str, Any]], current: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """基线 → 当前配置里的删减与降级（新增、升级不用认可）。"""
    out = []
    for key, old in sorted(baseline.items()):
        new = current.get(key)
        if new is None:
            kind, what = "remove", "删减"
        elif new.get("need", 1) < old.get("need", 1) or (old.get("required") and not new.get("required")):
            kind, what = "downgrade", "降级"
        else:
            continue
        sig = _sig(key, old, new)
        out.append({"ref_id": int(sig[:7], 16), "sig": sig, "key": key, "kind": kind, "label": what,
                    "product": key.split(":", 1)[0], "old": dict(old), "new": dict(new) if new else None})
    return out


def _approved(db: Session) -> set[str]:
    return {str(x.get("sig")) for _, x in _details(db, (CHANGE_ACTION,), result="approved")}


def _baseline(db: Session) -> dict[str, dict[str, Any]] | None:
    from .health_snapshot import V33

    for cells in db.scalars(select(KbHealthSnapshot.cells).order_by(KbHealthSnapshot.snap_date.desc()).limit(7)):
        slots = ((cells or {}).get(V33) or {}).get(SLOTS_KEY)
        if isinstance(slots, dict):
            return slots
    return None


def pending_changes(db: Session, base: Path | None = None) -> list[dict[str, Any]]:
    from .reconcile import demands

    old = _baseline(db)
    if old is None:                                   # 还没有带指纹的快照：以当前配置为基线
        return []
    ok = _approved(db)
    return [c for c in diff(old, fingerprint(demands(base))) if c["sig"] not in ok]


def carry(db: Session, base: Path | None = None) -> dict[str, dict[str, Any]]:
    """下一份快照的槽位指纹：当前配置，但未认可的删减、降级保留基线原值（不自动转正）。"""
    from .reconcile import demands

    cur = fingerprint(demands(base))
    old = _baseline(db)
    if old is None:
        return cur
    ok = _approved(db)
    for c in diff(old, cur):
        if c["sig"] not in ok:
            cur[c["key"]] = c["old"]
    return cur


def approve_change(db: Session, user: User, ref_id: int, reason: str, base: Path | None = None) -> dict[str, Any]:
    c = next((x for x in pending_changes(db, base) if x["ref_id"] == ref_id), None)
    if c is None:
        raise DiscoveryError(404, "改动不存在或已认可")
    audit.record(db, actor=user.username, action=CHANGE_ACTION, result="approved", ref_id=ref_id, sig=c["sig"],
                 key=c["key"], kind=c["kind"], reason_len=len(reason))
    return {"ref_id": ref_id, "key": c["key"], "kind": c["kind"]}


# ---- 我的任务卡 ----

def tasks(db: Session, base: Path | None = None) -> list[dict[str, Any]]:
    """给知识专家的卡：新增槽位提议、槽位删减 / 降级待认可。"""
    out = []
    for p in proposals(db, base):
        out.append({"kind": "slot_proposal", "ref_id": p["ref_id"], "title": _title(p), "link": LINK,
                    "hits": p["hits"], "created_at": p["first_at"]})
    for c in pending_changes(db, base):
        out.append({"kind": "slot_change", "ref_id": c["ref_id"], "link": LINK, "hits": 0, "created_at": None,
                    "title": f"槽位{c['label']}待认可：{c['key']}"})
    return out


def listing(db: Session, base: Path | None = None) -> dict[str, Any]:
    ps = [{"ref_id": p["ref_id"], "product": p["product"], "stages": p["stages"], "hits": p["hits"],
           "title": _title(p), "last_at": p["last_at"].isoformat() if p["last_at"] else None}
          for p in proposals(db, base)]
    cs = [{k: c[k] for k in ("ref_id", "key", "kind", "label", "product", "old", "new")}
          for c in pending_changes(db, base)]
    return {"proposals": ps, "changes": cs}
