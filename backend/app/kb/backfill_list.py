"""六期 B85（#1539）：专家认可后补清单（总成 6.5“专家认可等人工步骤不挂起，记后补清单，上线后补”、第八节）。

只读汇总，不落库、不加迁移：
- 只收三类须知识专家认可的条目：公司做法、黄金样例（待审条目 + 签署终版自动提名）、非公开来源的基准数据（BMK）；
  通用条目、行业参考、公开来源的一律不进。
- 按专业派卡：沿用专家工作台按专长派单（expert_ux.assignee_map）；没派到人的，在不是作者的知识专家里
  按本周已排分钟最少的派；每位专家每周可用工时上限 tasks_expert_week_minutes（负责人 12-06 定 16 小时），
  装不下的标“下周起”排队，不挂起其他工作。
- 六期 C8（#2157）：产品基线差异审阅卡（baseline_review）也进本清单，派给擅长该产品的知识专家，不阻塞发布。
- 认可（内容审核通过）或提名已处理后，条目不再是待审 / 待认可，自然从清单消失；清单清空即后补完成。
"""
from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..models import KbVersion
from ..project import my_tasks as mt
from . import baseline_review, expert_ux as ux
from . import golden_nominate
from . import review as rv

KINDS = {"practice": "公司做法", "golden": "黄金样例", "benchmark": "基准数据", "baseline": "产品基线差异审阅"}
# 每张卡预计分钟，与“我的任务”同一口径（MINUTES）
CARD_MINUTES = {"practice": mt.MINUTES["practice"], "benchmark": mt.MINUTES["benchmark"], "golden": mt.MINUTES["golden_nominate"],
                "baseline": mt.MINUTES["template_approval"]}
OVERFLOW = "下周起"


def kind_of(v: KbVersion) -> str | None:
    """三类之一；不需专家认可的返回 None。基准数据只收非公开来源。"""
    k = v.item.knowledge_kind or ""
    if k == "golden":
        return "golden"
    if k != "practice":
        return None
    if v.item.doc_type == "BMK":
        return None if v.source_type == "public" else "benchmark"
    return "practice"


def _ts(x: datetime | None) -> str:
    return x.isoformat() if x else ""


def entries(db: Session) -> list[dict[str, Any]]:
    """清单行（按提交先后）。只出编号、标题、专业与派单，不出正文。"""
    pending = ux._pending(db)
    amap = ux.assignee_map(db, pending)
    rows: list[dict[str, Any]] = []
    for v in pending:
        k = kind_of(v)
        if k is None:
            continue
        rows.append({"key": f"v{v.id}", "kind": k, "kind_name": KINDS[k], "ref_id": v.id, "doc_id": v.item.doc_id,
                     "title": v.title, "product": v.item.product or "", "assignee": amap.get(v.id, ""),
                     "authors": sorted(rv._authors(v)), "minutes": CARD_MINUTES[k],
                     "since": _ts(v.submitted_at or v.created_at), "link": f"/kb/card/practice?v={v.id}"})
    for c in golden_nominate.cards(db):
        rows.append({"key": f"g{c['ref_id']}", "kind": "golden", "kind_name": KINDS["golden"], "ref_id": c["ref_id"],
                     "doc_id": "", "title": c["title"], "product": str(c.get("slot", "")).split(".")[0],
                     "assignee": "", "authors": [], "minutes": CARD_MINUTES["golden"],
                     "since": _ts(c.get("created_at")),
                     "link": golden_nominate.LINK.format(ref=c["ref_id"])})
    for c in baseline_review.cards(db):
        rows.append({"key": f"b{c['ref_id']}", "kind": "baseline", "kind_name": KINDS["baseline"], "ref_id": c["ref_id"],
                     "doc_id": "", "title": c["title"], "product": c["product"],
                     "assignee": (c["experts"] or [""])[0], "authors": [], "minutes": CARD_MINUTES["baseline"],
                     "since": _ts(c.get("created_at")), "link": c["link"]})
    rows.sort(key=lambda r: (r["since"], r["key"]))
    return rows


def plan(rows: Iterable[dict[str, Any]], experts: Iterable[str], week_minutes: int) -> dict[str, Any]:
    """按容量派卡（纯计算）：按先后逐张排；已派的进本人本周（装不下标下周起），未派的给本周已排最少、不是作者的专家。"""
    pool = sorted(set(experts))
    used = {u: 0 for u in pool}
    out: list[dict[str, Any]] = []
    for r in rows:
        r = dict(r)
        who = r.get("assignee") or ""
        if who not in used:
            cands = [u for u in pool if u not in (r.get("authors") or ())]
            who = min(cands, key=lambda u: (used[u], u)) if cands else ""
        week = ""
        if who and used[who] + r["minutes"] <= week_minutes:
            used[who] += r["minutes"]
            week = "本周"
        r["assignee"], r["week"] = who, week or OVERFLOW
        out.append(r)
    counts = {k: sum(1 for r in out if r["kind"] == k) for k in KINDS}
    return {"rows": out, "week_minutes": week_minutes, "total": len(out), "kinds": KINDS, "counts": counts,
            "this_week": sum(1 for r in out if r["week"] == "本周"),
            "queued": sum(1 for r in out if r["week"] == OVERFLOW),
            "experts": [{"username": u, "planned_minutes": used[u]} for u in pool],
            "done": not out}


def listing(db: Session) -> dict[str, Any]:
    return plan(entries(db), ux.experts(db), get_settings().tasks_expert_week_minutes)
