"""六期 A101：知识预检与“生成补齐”（docs/项目交付整体框架.md v0.3 节点 ②、示意 36）。

- 预检：本项目产品在项目行业 × 地域上的 B70 对账章节可写状态（复用 A90/A91 kb_writable._run），只读、按需算——
  建项后首次打开项目首页即算出，不另起后台任务、不另存快照（对账本身是纯程序，按需算就是最新）。
- K3（#1228，口径 K048）：预检卡记下立项当日的知识快照号（snapshot）——取立项日及以前最近一份每日快照（B56），
  快照每天一份、不改写，按立项日即可事后查，不加字段、不加迁移。
- 哪天要用（need_by）：主计划（A100）起草日；A100 未上线前取 立项日期（先行启动日优先）+ 计划周数，返回 need_by_source 注明来源。
- 生成补齐（项目经理）：本项目的对账缺口（reconcile.collect_gaps，口径同 B41 feed、B45 排序）按“业务需求”信号登记进
  缺口池 kb_gaps（导入计划，A64 / B45 同一份数据，不另建表）；期限写进 due（每周计划的紧迫度）与 need_by（取更早），
  B45 每周分流重算 need_by 时保留它。事件编号是项目 id 的哈希，知识侧看不到项目代号；重复点不重复记信号。
- 一句经验：仓库没有文字投料接口，只给投料箱跳转（A96 上线后改链接）。
- 六期 B48②：另出本项目组合的可写率（writable_rate）与不能写章节的取舍卡（tradeoff，是否等补齐、预计补齐日期），不拦立项；
  B78（口径 v3.4 X21）：取舍卡给业务负责人、抄送项目经理（to / cc）；本项目缺口按本项目组合算，严重度 ÷ 工时，不改全局排序。
纯程序、不调模型；只出编号、计数与状态；审计只记计数。资质边界：只说知识够不够支撑差距分析与整改建议。
"""
from __future__ import annotations

import hashlib
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..kb import acquisition as acq
from ..kb import gap_loop, gap_plan, gap_pool, reconcile
from ..models import KbGap, Project, User
from ..models.kb import KbHealthSnapshot
from . import kb_writable

INTAKE_LINK = "/kb/intake"
NEED_BY_SOURCE = "start_plus_weeks"
NEED_BY_NOTE = "立项日期 + 计划周数（主计划 A100 未上线，上线后改取主计划起草日）"
GAP_STATE = {"pending": "未推入", "open": "补齐中", "closed": "已补齐"}


def need_by(p: Project) -> date:
    start = p.early_start_on or p.created_at.date()
    return start + timedelta(weeks=max(1, p.total_weeks or 12))


def snapshot_on(db: Session, day: date) -> dict[str, Any] | None:
    """day 当天及以前最近一份知识健康每日快照的编号；一份都没有返回 None。"""
    s = db.scalar(select(KbHealthSnapshot).where(KbHealthSnapshot.snap_date <= day)
                  .order_by(KbHealthSnapshot.snap_date.desc()).limit(1))
    if s is None:
        return None
    return {"id": s.id, "date": s.snap_date.isoformat(), "label": f"S-{s.snap_date:%Y%m%d}"}


def event_ref(p: Project) -> str:
    return "pre-" + hashlib.sha256(f"project:{p.id}".encode()).hexdigest()[:12]


def _gaps(db: Session, p: Project) -> tuple[str, dict[str, Any] | None, list[dict[str, Any]]]:
    """本项目对账结果与本项目的缺口（本项目 产品 × 行业 × 地域，按主组合计严重度，不乘兜底）。"""
    eng = reconcile.Engine(db)
    product, result = kb_writable._run(db, p, eng)
    if not result:
        return product, None, []
    gaps, _ = reconcile.collect_gaps([(product, result, True)], eng.frameworks, eng.rules)
    return product, result, gaps


def _gap_rows(db: Session, gaps: list[dict[str, Any]], ref: str) -> list[dict[str, Any]]:
    rows = {g.gap_key: g for g in db.scalars(select(KbGap).where(KbGap.gap_key.in_([g["key"] for g in gaps])))} \
        if gaps else {}
    out = []
    for g in gaps:
        r = rows.get(g["key"])
        pushed = r is not None and ref in (r.events or [])
        state = (r.status if r.status in GAP_STATE else "open") if pushed and r is not None else "pending"
        out.append({"key": g["key"], "id": r.id if pushed and r is not None else None, "layer": g["layer"], "chapters": g["chapters"][:20], "sort": g["sort"],
                    "pushed": pushed, "state": state, "state_label": GAP_STATE[state],
                    "route": r.route if r is not None else "",
                    "route_label": gap_plan.ROUTES.get(r.route, "") if r is not None else "",
                    "plan": r.plan if r is not None else "",
                    "need_by": r.need_by.isoformat() if r is not None and r.need_by else None,
                    **reconcile.gap_status(g)})          # AC-gap-02：状态与原因同缺口与补齐一处取
    return out


def _tradeoff(chapters: list[dict[str, Any]], gaps: list[dict[str, Any]], rows: list[dict[str, Any]],
              by: date) -> dict[str, Any] | None:
    """六期 B48②：有不能写的章时给业务负责人（抄送项目经理）的“是否等补齐”取舍卡（不拦立项）。预计补齐日期复用
    缺口池已排的需要日期（B45 分流 / A101 倒排），取不能写章相关缺口里最晚的；没排期的只给条数。"""
    blocked = [c["chapter"] for c in chapters if c["status"] == "blocked"]
    if not blocked:
        return None
    bset = set(blocked)
    related = {g["key"] for g in gaps if any(c.split(":", 1)[-1] in bset for c in g["chapters"])}
    dates = [r["need_by"] for r in rows if r["key"] in related and r["need_by"]]
    expected = max(dates) if dates else None
    return {"blocked": len(blocked), "chapters": blocked[:50], "gaps": len(related), "expected_by": expected,
            "undated": len(related) - len(dates), "late": bool(expected and expected > by.isoformat()),
            "question": f"本项目 {len(blocked)} 章知识不能写，是否等补齐再写这几章？",
            "options": [{"key": "wait", "label": "等补齐", "hint": "生成补齐，按需要日期推入导入计划，这几章补齐后再写"},
                        {"key": "go", "label": "不等，按勉强写", "hint": "照常推进，这几章由顾问凭经验写差距分析与整改建议，"
                                                                   "质量门禁按不能写写理由驳回"}],
            "to": "业务负责人", "cc": "项目经理", "note": "只给取舍，不拦立项"}


def view(db: Session, p: Project, pre: tuple | None = None) -> dict[str, Any]:
    """GET /api/projects/{code}/kb-precheck。"""
    _, industry, jur = kb_writable.context(db, p)
    product, result, gaps = pre or _gaps(db, p)
    prefix = f"{product}."
    chapters = [{"chapter": c["chapter"], "status": c["status"], "label": kb_writable.STATUS_LABEL[c["status"]]}
                for c in (result or {}).get("chapter_list", []) if c["status"] != "grey" and c["chapter"].startswith(prefix)]
    counts = {k: sum(1 for c in chapters if c["status"] == k) for k in ("writable", "weak", "blocked")}
    rows = _gap_rows(db, gaps, event_ref(p))
    return {"writable_rate": (result or {}).get("rate"), "tradeoff": _tradeoff(chapters, gaps, rows, need_by(p)),
            "product": product, "industry": (result or {}).get("industry", industry),
            "jurisdiction": (result or {}).get("jurisdiction", jur), "defined": bool(chapters),
            "chapters": chapters[:200], "counts": counts, "need_by": need_by(p).isoformat(),
            "need_by_source": NEED_BY_SOURCE, "need_by_note": NEED_BY_NOTE, "gaps": rows[:200],
            "pushed": sum(1 for g in rows if g["pushed"]), "intake_link": INTAKE_LINK,
            "snapshot": snapshot_on(db, p.created_at.date())}


def fill(db: Session, p: Project, user: User) -> dict[str, Any]:
    """POST /api/projects/{code}/kb-precheck/fill：缺口倒排期限推入缺口池（调用方已核项目经理）。"""
    pre = _gaps(db, p)
    gaps = pre[2]
    by, ref = need_by(p), event_ref(p)
    if gaps:
        gap_pool.record(db, [acq.Signal(g["key"], "business", ref, impact=max(1, round(g["urgency"])), due=by)
                             for g in gaps])
        gap_loop._set_need(db, {g["key"]: gap_loop.need_of_layer(g["key"], g["layer"]) for g in gaps})
        for r in db.scalars(select(KbGap).where(KbGap.gap_key.in_([g["key"] for g in gaps]),
                                                KbGap.status == "open")):
            if r.need_by is None or r.need_by > by:
                r.need_by = by
        db.commit()
    out = view(db, p, pre)
    audit.record(db, actor=user.username, action="project.kb_precheck.fill", result="allowed",
                 project_code=p.code, gaps=len(gaps), pushed=out["pushed"])
    return out
