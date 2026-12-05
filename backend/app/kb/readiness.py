"""条目状态与专家指标（原三期 F2② 就绪度看板的残留部分）。

v3.3 第 4 波（docs/知识中心开发计划v3.3.md 第三节“下线旧计算”）：章节 × 槽位就绪度、分级加权、三层总览
（matrix）已下线，知识健康只有 B70 对账一个口径（app/kb/reconcile.py）。这里只留：
- evalset_paths()：A24 章节级装配评测集的路径（assembly_eval 留作评测，gap_plan 读）；
- _slot_states()：按知识 key 查条目状态（ready 已发布未停用且不在待复查 / candidate 有草稿或待审 / recheck 待复查
  （reason=feedback：顾问标“过时 / 不对”）/ retired 已下线 / missing 库里没有（reason=unavailable：缺口获取失败满 3 次））
  与缺格等什么（wait，gap_route）；gap_loop 判断引用缺失是否已补上用；
- expert_metrics()：按条目类型的采纳率、专家分钟 / 条、修改率（长期接近 0 提醒抽查）。
只读、不调模型、不写审计、不建表；只返回知识 key、条目类型和计数，不含正文。
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..models import KbGap, KbItem, KbReview, KbVersion
from . import feedback, gap_route

EDIT_MIN_REVIEWS = 20       # 有修改记录的采纳至少这么多条才判断，免得样本太少误报
EDIT_LOW_RATE = 0.05        # 修改率不高于 5% 算“接近 0”
DEFAULT_EVALSET = Path("knowledge") / "eval" / "assembly_samples.yaml"
STATES = ("ready", "candidate", "recheck", "retired", "missing")
RECHECK = ("pending", "failed")


def _ratio(num: int | float, den: int) -> float | None:
    return round(num / den, 4) if den else None


def evalset_paths() -> list[Path]:
    raw = get_settings().kb_readiness_evalsets.strip()
    if not raw:
        from ..products.config import catalog_dir

        return [catalog_dir() / DEFAULT_EVALSET]
    out: list[Path] = []
    for part in (p.strip() for p in raw.split(",")):
        if not part:
            continue
        path = Path(part)
        out.extend(sorted(path.glob("*.yaml")) if path.is_dir() else [path])
    return out


def _slot_states(db: Session, keys: set[str]) -> dict[str, dict[str, str]]:
    if not keys:
        return {}
    items = {i.import_key: i for i in db.scalars(select(KbItem).where(KbItem.import_key.in_(keys)))}
    pending = set(db.scalars(select(KbVersion.item_id).where(
        KbVersion.item_id.in_([i.id for i in items.values()]), KbVersion.status.in_(("draft", "in_review")))))
    current = {v.id: v for v in db.scalars(select(KbVersion).where(
        KbVersion.id.in_([i.current_version_id for i in items.values() if i.current_version_id])))}
    out: dict[str, dict[str, str]] = {}
    for key in keys:
        item = items.get(key)
        if item is None:
            out[key] = {"state": "missing", "doc_type": "", "layer": "", "reason": "", "grade": ""}
            continue
        v = current.get(item.current_version_id or 0)
        if item.retired:
            state = "retired"
        elif v is None:
            state = "candidate" if item.id in pending else "missing"
        elif v.recheck_state in RECHECK:
            state = "recheck"
        else:
            state = "ready"
        reason = "feedback" if state == "recheck" and feedback.is_feedback_recheck(v) else ""
        out[key] = {"state": state, "doc_type": item.doc_type, "layer": item.layer, "reason": reason,
                    "grade": item.grade or "candidate"}
    from . import gap_loop       # 四期 B41⑤：缺槽对应的缺口获取失败满 3 次，健康格注明“暂无可用来源”

    for key in gap_loop.unavailable_keys(db, {k for k, s in out.items() if s["state"] in ("missing", "retired")}):
        out[key]["reason"] = "unavailable"
    # 五期 A64：缺格状态（自动获取中 / 等专家 / 等成稿 / 等项目沉淀）；库里没有的条目按缺口写明的 need 分流
    gaps = {k: n for k, n in db.execute(select(KbGap.gap_key, KbGap.need).where(
        KbGap.gap_key.in_([k for k, s in out.items() if s["state"] in ("missing", "retired")]), KbGap.status == "open"))}
    for key, s in out.items():
        s["wait"] = gap_route.wait_of(s["state"], s["reason"], doc_type=s["doc_type"], layer=s["layer"],
                                      need=gaps.get(key, ""))
    return out


def expert_metrics(db: Session, since: datetime, until: datetime) -> dict[str, Any]:
    rows = db.execute(
        select(KbItem.doc_type, KbReview.decision, KbReview.findings)
        .join(KbVersion, KbReview.version_id == KbVersion.id).join(KbItem, KbVersion.item_id == KbItem.id)
        .where(KbReview.review_role == "content", KbReview.created_at >= since, KbReview.created_at < until)).all()
    acc: dict[str, dict[str, Any]] = {}
    for doc_type, decision, findings in rows:
        a = acc.setdefault(doc_type, {"reviews": 0, "approved": 0, "minutes": [], "edited": []})
        a["reviews"] += 1
        f = findings if isinstance(findings, dict) else {}
        if isinstance(f.get("minutes"), int | float) and not isinstance(f.get("minutes"), bool):
            a["minutes"].append(float(f["minutes"]))
        if decision == "approve":
            a["approved"] += 1
            if isinstance(f.get("edited"), bool):
                a["edited"].append(f["edited"])
    by_type, alerts = [], []
    for doc_type in sorted(acc):
        a = acc[doc_type]
        edit_rate = _ratio(sum(a["edited"]), len(a["edited"]))
        low = len(a["edited"]) >= EDIT_MIN_REVIEWS and edit_rate is not None and edit_rate <= EDIT_LOW_RATE
        by_type.append({"doc_type": doc_type, "reviews": a["reviews"], "approved": a["approved"],
                        "adopt_rate": _ratio(a["approved"], a["reviews"]),
                        "minutes_per_item": round(sum(a["minutes"]) / len(a["minutes"]), 1) if a["minutes"] else None,
                        "edit_rate": edit_rate, "edit_samples": len(a["edited"]), "low_edit": low})
        if low:
            alerts.append(f"{doc_type}：近期 {len(a['edited'])} 条采纳的修改率 {edit_rate:.0%}，接近 0，"
                          "可能在顺手点采纳，建议抽查已采纳条目")
    return {"by_type": by_type, "alerts": alerts,
            "edit_min_reviews": EDIT_MIN_REVIEWS, "edit_low_rate": EDIT_LOW_RATE}
