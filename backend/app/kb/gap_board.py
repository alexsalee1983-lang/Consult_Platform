"""六期 A138：缺口与补齐页（54-v4 知识中心 › 缺口与补齐，#990）的唯一取数——不加表、不加迁移、不调模型。

- 缺口：缺口池（kb_gaps，app/kb/gap_pool.py）未关闭的条目；与 B70 对账缺口（reconcile.gap_list 同一算法）按缺口键对上，
  拿到产品、行业 × 地域、产品 × 控制域格子、受益章节和排序值（紧迫度 ÷ 预估工时）。
- 去向（流向图）：卡在人身上 = 来源确认、需人工下载、派给人的萃取题 / 征集卡；审核中 = 原件已上传核对中；
  其余都是 Agent / 平台在补（只给数字，界面只放人要做的事）。
- 顶部四数（负责人 12-08 定）：未补缺口 · 卡在人身上 · 本周补齐（近 7 天因入库 / 采集关闭）· 平均补齐时长（近 30 天补齐的）。
- 清单只列卡在人身上的，按排序值从高到低；补完解锁几章 = 受益章节数，同章节还有别的未补缺口时写“离解锁还差 N 项”。
- 筛选：产品 / 行业 / 地区 / 格子（产品:控制域），有筛选时只留能对上对账缺口的条目。
只返回编号、计数与状态；缺口键是公开法规标准名、网址或槽位编号，不含客户原文。
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.db import aware, utcnow
from ..models import AuditLog, KbGap, KbSource
from . import acquisition as acq
from . import gap_pool, health_snapshot, reconcile

HUMAN_PLANS = {"confirm": "来源确认", gap_pool.MANUAL: "手动下载", gap_pool.LEGAL: "待法务"}
HUMAN_ROUTES = {"extract": "萃取题", "solicit": "征集"}
FIX = {"collect": "采集", "draft": "Agent 起草", "extract": "萃取题", "solicit": "征集", "project": "项目沉淀"}
WHO = {"confirm": "知识管理员", gap_pool.MANUAL: "知识管理员", gap_pool.LEGAL: "法务"}
DONE = ("published", "collected")
FEED_FIX = {"萃取题", "征集", "手动下载"}     # #2040 v10“等投料”：要人投料或回答的缺口（与前端 KbGaps FEED_FIX 同口径）
WAIT = {"approve": "待认可 · 不阻塞", "feed": "等投料", "person": "卡在人身上", "agent": "Agent 在补"}
ROW_LIMIT = 200
# #2565（总成 6.3 ④排序、6.2“先补这几格”同一排序键）：人做 → 待认可 → 等投料 → Agent 在补
GROUP = {"person": 0, "approve": 1, "feed": 2, "agent": 3}
FOCUS_N = 5


def priority(r: Mapping[str, Any]) -> tuple[Any, ...]:
    """缺口列表与健康总览“先补这几格”共用的唯一排序键：组（人做 → 待认可 → 等投料 → Agent）→ 阻塞在办交付在前 →
    影响（解锁章数 × 项目数）从大到小 → 到期日近的在前（没有到期日排后）→ 排序值（紧迫度 ÷ 工时）→ 编号。"""
    return (GROUP[r["wait_key"]], not r["blocking"], -r["impact"], r["need_by"] or "9999-12-31", -r["sort"], r["id"])


def _recon(db: Session, eng: reconcile.Engine | None = None) -> dict[str, dict[str, Any]]:
    """缺口键 → 对账信息（产品、范围、格子、章节、排序值），与 reconcile.gap_list 同一份对账。"""
    eng = eng or reconcile.Engine(db)
    runs = reconcile._gap_runs(eng)
    gaps, _ = reconcile.collect_gaps(runs, eng.frameworks, eng.rules)
    cells: dict[str, set[str]] = {}
    scopes: dict[str, set[tuple[str, str, str]]] = {}
    for product, r, _ in runs:
        for ch in r["chapter_list"]:
            for s in ch["slots"]:
                cell = f"{product}:{eng.domain_of(s['checkpoint'])}"
                keys = ([reconcile.basis_key(c["fw"], eng.frameworks) for c in s.get("clauses", []) if c["state"] != "ok"]
                        if s["layer"] == "依据" else [reconcile.slot_key(product, s["slot"])] if s["state"] != "ok" else [])
                for k in keys:
                    cells.setdefault(k, set()).add(cell)
                    scopes.setdefault(k, set()).add((product, str(r["industry"]), str(r["jurisdiction"])))
    return {g["key"]: {"products": g["products"], "chapters": g["chapters"], "what": g["what"], "sort": g["sort"],
                       "layer": g["layer"], "red": g["red"], "reasons": g["reasons"], "cells": sorted(cells.get(g["key"], ())),
                       "scopes": sorted(scopes.get(g["key"], ()))} for g in gaps}


def owner(g: KbGap) -> str:
    """human 卡在人身上 / review 审核中 / agent 平台在补。"""
    if g.plan in HUMAN_PLANS or (g.route in HUMAN_ROUTES and g.assignee):
        return "human"
    if g.plan == gap_pool.UPLOADED:
        return "review"
    return "agent"


def _match(info: Mapping[str, Any] | None, product: str | None, industry: str | None, region: str | None,
           cell: str | None) -> bool:
    if not (product or industry or region or cell):
        return True
    if info is None:
        return False
    if cell and cell not in info["cells"]:
        return False
    return any((not product or p == product) and (not industry or i == industry) and (not region or j == region)
               for p, i, j in info["scopes"])


def _source_of(g: KbGap, sources: list[tuple[str, str]]) -> str:
    """依据层缺口“去补”到来源与采集该来源那一行：缺口要取的网址落在哪个正式来源（白名单）之下。"""
    u = gap_pool.target(g)
    return next((code for code, url in sources if acq.in_whitelist(u, (url,))), "")


def _row(g: KbGap, info: Mapping[str, Any] | None, others: int, now: datetime,
         sources: list[tuple[str, str]] | None = None, packs: Mapping[int, str] | None = None,
         agent: bool = False) -> dict[str, Any]:
    since = aware(g.routed_at) or aware(g.opened_at) or now
    chapters = len(info["chapters"]) if info else 0
    fix = HUMAN_PLANS.get(g.plan) or HUMAN_ROUTES.get(g.route) or FIX.get(g.route, "采集")
    status = reconcile.gap_status(info)
    origin, how = _origin(g, status["reason_label"])
    wait = "agent" if agent else "approve" if status["endorse_pending"] else "feed" if fix in FEED_FIX else "person"
    projects = int(g.demand or 0)
    return {"id": g.id, "key": g.gap_key[:200], "need": g.need, "layer": info["layer"] if info else "",
            "what": list(info["what"][:3]) if info else [], "cell": info["cells"][0] if info and info["cells"] else "",
            "fix": fix, "who": g.assignee or WHO.get(g.plan, "知识管理员"), "waited_days": max(0, (now - since).days),
            "demand": g.demand, "need_by": g.need_by.isoformat() if g.need_by else None,
            "chapters": chapters, "remaining": others, "sort": info["sort"] if info else round(g.score, 2),
            # #2565：影响 = 解锁章数 × 要用的项目数；逾期 = 过了需要日期；阻塞 = 不能写且有在办 / 即将开工项目要用
            "projects": projects, "impact": chapters * projects,
            "overdue": bool(g.need_by and g.need_by < now.date()),
            "blocking": status["status"] == "blocked" and projects > 0, "readonly": agent,
            **status,
            # #2040 v10 缺口表：状态（可写 / 勉强 / 不能写）、怎么来的、来源、卡在哪（等谁）；wait_key 供筛选芯片
            "state": status["status_label"], "how": how, "origin_label": origin, "wait_key": wait, "wait": WAIT[wait],
            # AC-gap-03：依据层缺口的下发包去向——所在正式来源编号、是否已排进本周下发包（plan=direct）
            # #1815：package 最近一个包含它的下发包号（来源与采集页按包号逐行列出，“去补”直达那一行）
            **({"source": _source_of(g, sources or []), "in_package": g.plan == "direct",
                "package": (packs or {}).get(g.id, "")}
               if info and info["layer"] == "依据" else {})}


def _origin(g: KbGap, reason: str) -> tuple[str, str]:
    """来源 = 次数最多的触发信号名（acquisition.KIND_LABELS），怎么来的 = 对账原因 + 各信号次数。只用信号名与计数，不含原文。"""
    kinds = {k: int(n) for k, n in (g.kinds or {}).items() if k in acq.KIND_LABELS}
    order = sorted(kinds, key=lambda k: (-kinds[k], k))
    origin = acq.KIND_LABELS[order[0]] if order else ""
    parts = ([f"对账：{reason}"] if reason else []) + [f"{acq.KIND_LABELS[k]} {kinds[k]} 次" for k in order]
    return origin, " · ".join(parts)


def board(db: Session, *, product: str | None = None, industry: str | None = None, region: str | None = None,
          cell: str | None = None, now: datetime | None = None,
          mine: tuple[str, set[str] | None] | None = None,
          recon: Mapping[str, Mapping[str, Any]] | None = None,
          me: tuple[str, set[str] | None] | None = None, wait: str = "", offset: int = 0,
          limit: int = ROW_LIMIT) -> dict[str, Any]:
    """mine=(用户名, 本专业产品或 None)：知识专家“与我相关”——清单只留派给本人或本专业格子的，四数与流向不变。
    me=(用户名, 本专业产品或 None)：只用来算筛选芯片的“与我相关”数（#2040 counts），不筛清单。
    #2565：wait="agent" 时清单换成 Agent 在补的只读行（readonly）；清单按 priority 排、offset / limit 分页，total 为分页前行数。"""
    now = now or utcnow()
    product = product.upper() if product else None
    region = reconcile.region_code(region)
    if cell:
        p, _, d = cell.partition(":")
        cell = f"{p.upper()}:{d}"
    info = recon if recon is not None else _recon(db)
    rows = [g for g in db.scalars(select(KbGap).where(KbGap.status == "open").order_by(KbGap.id))
            if _match(info.get(g.gap_key), product, industry, region, cell)]
    kind = {g.id: owner(g) for g in rows}
    human = [g for g in rows if kind[g.id] == "human"]
    agent = [g for g in rows if kind[g.id] == "agent"]
    collecting = sum(1 for g in agent if g.route == "collect" or g.plan == "direct")

    chapter_open: dict[str, int] = {}
    for g in rows:
        for c in (info.get(g.gap_key) or {}).get("chapters", []):
            chapter_open[c] = chapter_open.get(c, 0) + 1

    def others(g: KbGap) -> int:
        chs = (info.get(g.gap_key) or {}).get("chapters", [])
        return max((chapter_open[c] - 1 for c in chs), default=0)

    sources = [(c, u) for c, u in db.execute(select(KbSource.code, KbSource.url).where(KbSource.status == "active")
                                             .order_by(KbSource.code))]
    pk = gap_pool.pack_codes_by_gap(db)
    out = [_row(g, info.get(g.gap_key), others(g), now, sources, pk) for g in human]
    out.sort(key=priority)
    # AC-gap-04（总成 6.0 第 3 条 D2）：待认可的公司做法单列“待认可（后补清单，不阻塞）”，不计卡在人身上
    pending = [r for r in out if r["endorse_pending"]]
    out = [r for r in out if not r["endorse_pending"]]
    blocking = len(human) - len(pending)
    # issue 2617（v10.2“流向”桑基图）：来源 → 卡在哪，所有未补缺口各计一次（平台在补、审核中都记 agent）；不随清单筛选变
    link: dict[tuple[str, str], int] = {}
    for f, t in [*((r["origin_label"] or "其他", r["wait_key"]) for r in [*out, *pending]),
                 *((_origin(g, "")[0] or "其他", "agent") for g in rows if kind[g.id] != "human")]:
        link[(f, t)] = link.get((f, t), 0) + 1
    links = [{"from": f, "to": t, "n": n} for (f, t), n in sorted(link.items(), key=lambda x: (-x[1], x[0]))]

    def related(r: Mapping[str, Any], who: tuple[str, set[str] | None]) -> bool:
        return r["who"] == who[0] or (who[1] is not None and r["cell"].split(":")[0] in who[1])

    # #2040 v10 六个筛选芯片计数（清单筛选前）
    me = me or mine
    counts = {"mine": sum(1 for r in out if related(r, me)) if me else 0, "all": len(out) + len(pending),
              "person": len(out), "approve": len(pending), "onto": onto_count(db, product, me[1] if me else None),
              "feed": sum(1 for r in out if r["wait_key"] == "feed"), "agent": len(agent)}
    if wait == "agent":
        out = sorted((_row(g, info.get(g.gap_key), others(g), now, sources, pk, agent=True) for g in agent), key=priority)
    if mine is not None:
        out = [r for r in out if related(r, mine)]
    total = len(out)

    closed = [g for g in db.scalars(select(KbGap).where(KbGap.status == "closed", KbGap.close_reason.in_(DONE),
                                                        KbGap.closed_at.is_not(None)))
              if _match(info.get(g.gap_key), product, industry, region, cell)]
    week = [g for g in closed if aware(g.closed_at) >= now - timedelta(days=7)]  # type: ignore[operator]
    month = [g for g in closed if aware(g.closed_at) >= now - timedelta(days=30)]  # type: ignore[operator]
    spans = [(aware(g.closed_at) - aware(g.opened_at)).total_seconds() / 86400 for g in month]  # type: ignore[operator]
    # #2455 v10 KPI 附注“本周 -N”：近 7 天未补缺口净变化 = 新开（含已关掉的）− 关闭（任何关闭原因）
    ago = now - timedelta(days=7)
    gone = [g for g in db.scalars(select(KbGap).where(KbGap.status == "closed", KbGap.closed_at.is_not(None)))
            if aware(g.closed_at) >= ago and _match(info.get(g.gap_key), product, industry, region, cell)]  # type: ignore[operator]
    born = sum(1 for g in [*rows, *gone] if g.opened_at and aware(g.opened_at) >= ago)

    trend = reconcile._page_trend(health_snapshot.trend_v33(db, 90, end=now.date(), product=product))
    return {"filter": {"product": product or "", "industry": industry or "", "region": region or "", "cell": cell or "",
                       "mine": mine is not None},
            "kpis": {"open": len(rows), "human": blocking, "pending": len(pending), "done_week": len(week), "week_delta": born - len(gone),
                     # #2620 四数小注：本周补齐里 Agent 自动 / 人工拆分（按关闭时的补法归属，owner=human 记人工）
                     "done_week_split": {"agent": sum(1 for g in week if owner(g) != "human"),
                                         "human": sum(1 for g in week if owner(g) == "human")},
                     "avg_days": round(sum(spans) / len(spans), 1) if spans else None},
            "flow": {"pool": len(rows), "agent": len(agent), "collecting": collecting, "other": len(agent) - collecting,
                     "human": blocking, "pending": len(pending), "review": sum(1 for g in rows if kind[g.id] == "review"), "done_week": len(week),
                     "links": links},
            "counts": counts, "rows": out[offset:offset + limit], "total": total, "offset": offset, "limit": limit,
            "pending_rows": pending[:ROW_LIMIT], "trend": trend, "options": _options(info)}


def onto_count(db: Session, product: str | None, scope: set[str] | None) -> int:
    """#2620：“本体变更”芯片计数 = 本体变更卡 + 待核对的本体变更（与 kind=onto 视图同源 link_pool），按所选产品、专家本专业筛。"""
    from . import link_pool

    def keep(p: object) -> bool:
        return (product is None or p == product) and (scope is None or p in scope)

    # 只计数不取检查点详情：不走 link_pool.checks()（逐条查 KbControlCheckpoint），免 N+1
    done = {json.loads(d or "{}").get("checkpoint")
            for d in db.scalars(select(AuditLog.detail).where(AuditLog.action == link_pool.CHECK_ACTION))}
    return (sum(1 for c in link_pool.clusters(db) if keep(c["product"]))
            + sum(1 for _, x in link_pool._accepted(db) if x["checkpoint"] not in done and keep(x.get("product"))))


def focus(db: Session, info: Mapping[str, Mapping[str, Any]], *, product: str | None, industry: str | None,
          region: str | None, now: datetime | None = None) -> dict[str, Any]:
    """#2565（总成 6.2“先补这几格”）：所选组合下要人做或等投料的缺口前 FOCUS_N 行（与缺口列表同一数据源、同一 priority），
    平台在补只计数。只一条 SQL（未关闭缺口），不取来源与下发包。"""
    now = now or utcnow()
    product = product.upper() if product else None
    region = reconcile.region_code(region)
    rows = [g for g in db.scalars(select(KbGap).where(KbGap.status == "open").order_by(KbGap.id))
            if _match(info.get(g.gap_key), product, industry, region, None)]
    kind = {g.id: owner(g) for g in rows}
    # #2620（H.2）：待认可行也进“先补这几格”（同一 priority：人做 → 待认可 → 等投料），带状态原因 reason_label
    out = sorted((_row(g, info.get(g.gap_key), 0, now) for g in rows if kind[g.id] == "human"), key=priority)
    keep = ("cell", "layer", "state", "status", "chapters", "projects", "impact", "overdue", "blocking", "who",
            "need_by", "wait_key", "wait", "fix", "reasons", "reason_label", "endorse_pending")
    return {"rows": [{"gap_id": r["id"], **{k: r.get(k) for k in keep}} for r in out[:FOCUS_N]],
            "counts": {"person": sum(r["wait_key"] == "person" for r in out),
                       "agent": sum(1 for g in rows if kind[g.id] == "agent"),
                       "feed": sum(r["wait_key"] == "feed" for r in out),
                       "approve": sum(r["wait_key"] == "approve" for r in out)}}


def _options(info: Mapping[str, Mapping[str, Any]]) -> dict[str, list[str]]:
    """筛选下拉：对账缺口涉及的产品、行业、地区（地区给显示名，接口两种都认）。"""
    sc = [s for v in info.values() for s in v["scopes"]]
    return {"products": sorted({p for p, _, _ in sc}), "industries": sorted({i for _, i, _ in sc}),
            "regions": sorted({reconcile.region_name(j) for _, _, j in sc})}
