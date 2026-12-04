"""五期 B55：知识健康三维打分与近期可写率（docs/知识中心整体架构.md 4.1、12.1、12.4 第 1 条）。

- 三维在统一控制项上只算一次（B54 `ontology.heat`），再按产品视图投影到产品 × 12 个统一控制域：
  够不够 = 所选检查点、要求的判断工具和公司实践里“有内容且检索取得到”的比例；
  新不新 = 已覆盖条目里在复审期内、所引依据现行、不在待复查的比例；
  靠不靠谱 = 分级加权（AI 基线 0.5 / 专家认可 0.8 / 多项目验证 1.0）、单一来源再 ×0.8。都换算成 0～100 整数分。
- 检索召回按条计：条目须有现行版本、未下线（含投毒冻结）、已切块进检索才计入“够”；取不到的不算。
- 格子：三维各按阈值定色，最差一维（先比颜色再比分数）定格子颜色，格上显示该维分数；
  必填检查点有缺整格最高橙；近期项目（recent_days 内立项或在办）的产品必填缺直接红并标 ⛔不能写；
  所引依据已废止或被替代且无替代也 ⛔不能写；其余红为“能写但把握不大”；视图不涉及的域为灰格 na，不计分。
- 近期可写率（每产品一个总指标）：近期项目要写的章节（A24 章节级装配评测集）里必填槽位都就绪的比例；
  没有近期项目时分母取该产品全部章节，basis=all（页面标“无近期项目，按全量”）。
- 阈值与规则在 knowledge/controls/health_rules_v1.yaml，带 version，结果里回传 rules_version；改动走规则变更审批。
只读、不调模型、不写审计、不建表；只返回编号、计数和分数，不含条目正文与客户信息。
每日快照、30 天趋势、预计补齐日期、检索召回的在线抽测留后续工作项（快照要建表）。
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from ..core.db import utcnow
from ..models import KbChunk, KbItem, KbVersion, Project, ProjectConfig, SurveyQuestion
from . import ontology, readiness

RULES_FILE = Path("knowledge") / "controls" / "health_rules_v1.yaml"
COLORS = ("green", "orange", "red")              # 好 → 差
VOID_REFS = ("repealed", "superseded")
PRACTICE = "公司实践"
MAX_LIST = 20


@dataclass(frozen=True)
class Rules:
    version: str
    recent_days: int
    thresholds: dict[str, tuple[int, int]]
    cap_orange: bool
    red_recent: bool
    grade_weight: dict[str, float]
    single_source_factor: float
    recall_sample: int
    control_covers_checkpoints: bool
    tool_doc_types: dict[str, tuple[str, ...]]


def parse_rules(raw: Mapping[str, Any]) -> Rules:
    """校验规则配置；不合格抛 ValueError（CI：tests/test_kb_health_dims.py 读仓库文件）。"""
    problems: list[str] = []
    version = str(raw.get("version") or "")
    if not version:
        problems.append("version 必填")
    th: dict[str, tuple[int, int]] = {}
    for d in ontology.DIMS:
        t = (raw.get("thresholds") or {}).get(d) or {}
        g, o = t.get("green"), t.get("orange")
        if not (isinstance(g, int) and isinstance(o, int) and 0 <= o < g <= 100):
            problems.append(f"thresholds.{d} 应为 0 ≤ orange < green ≤ 100 的整数")
            continue
        th[d] = (g, o)
    gw = {str(k): float(v) for k, v in (raw.get("grade_weight") or {}).items()}
    if set(gw) != set(readiness.GRADE_WEIGHT) or not all(0 <= v <= 1 for v in gw.values()):
        problems.append(f"grade_weight 应恰为 {sorted(readiness.GRADE_WEIGHT)}，取值 0～1")
    tools = raw.get("tool_doc_types") or {}
    if set(tools) != set(ontology.TOOLS):
        problems.append(f"tool_doc_types 应恰为五类判断工具 {'/'.join(ontology.TOOLS)}")
    factor, days, sample = raw.get("single_source_factor", 0.8), raw.get("recent_days", 90), raw.get("recall_sample", 5)
    if not (isinstance(factor, int | float) and 0 < factor <= 1):
        problems.append("single_source_factor 应在 (0, 1]")
    if not (isinstance(days, int) and 1 <= days <= 366) or not (isinstance(sample, int) and sample >= 1):
        problems.append("recent_days 应为 1～366，recall_sample 应为正整数")
    if problems:
        raise ValueError("；".join(problems))
    return Rules(version, days, th, bool(raw.get("cap_orange_on_required_missing", True)),
                 bool(raw.get("red_on_recent_required_missing", True)), gw, float(factor), sample,
                 bool(raw.get("control_tag_covers_checkpoints", True)),
                 {t: tuple(str(x) for x in tools.get(t) or []) for t in ontology.TOOLS})


def load_rules(base: Path | None = None) -> Rules:
    from ..products.config import catalog_dir

    path = (base or catalog_dir()) / RULES_FILE
    return parse_rules(yaml.safe_load(path.read_text(encoding="utf-8")) or {})


@dataclass
class ItemRow:
    """一条条目的打分要素（不含正文）。tags 是条目的控制项编号（control_ids，已转大写）。"""
    controls: tuple[str, ...]
    doc_type: str = ""
    tags: tuple[str, ...] = ()
    kind: str = ""
    grade: str = "candidate"
    single_source: bool = False
    retrievable: bool = True       # 有现行版本、未下线、已切块进检索
    fresh: bool = True             # 复审期内、依据现行、不在待复查
    void_basis: bool = False       # 所引依据已废止或被替代且无替代


def _targets(onto: ontology.Ontology, tag: str) -> list[tuple[str, str | None]]:
    """控制项编号 → [(控制项, 检查点或 None=整项)]。"""
    upper = {cid.upper(): cid for cid in onto.controls}
    t = tag.strip().upper()
    if t in upper:
        return [(upper[t], None)]
    head, _, cp = t.rpartition(".")
    cid = upper.get(head)
    if cid and cp.lower() in {c.lower() for c in onto.controls[cid].checkpoints}:
        return [(cid, next(c for c in onto.controls[cid].checkpoints if c.lower() == cp.lower()))]
    return []


def bases(onto: ontology.Ontology, ids: Iterable[str], items: Iterable[ItemRow],
          question_controls: Iterable[str], rules: Rules) -> dict[str, dict[str, Any]]:
    """控制项底数（只算一次）：checkpoints 命中、tools、practice、fresh / reliable 0～100、void_basis、items 条数。"""
    want = set(ids)
    acc: dict[str, dict[str, Any]] = {cid: {"cps": set(), "all": False, "tools": set(), "practice": False,
                                            "items": [], "void": False} for cid in want}
    for it in items:
        hit: dict[str, list[str | None]] = {}
        for tag in it.controls:
            for cid, cp in _targets(onto, tag):
                if cid in want:
                    hit.setdefault(cid, []).append(cp)
        for cid, cps in hit.items():
            a = acc[cid]
            a["void"] = a["void"] or it.void_basis
            if not it.retrievable:              # 检索召回按条计：取不到的不计入“够”，也不进新不新、靠不靠谱
                continue
            a["items"].append(it)
            for cp in cps:
                if cp is None:
                    a["all"] = a["all"] or rules.control_covers_checkpoints
                else:
                    a["cps"].add(cp)
            a["tools"] |= {t for t in ontology.TOOLS if it.doc_type in rules.tool_doc_types[t] or t in it.tags}
            a["practice"] = a["practice"] or it.kind == "practice"
    upper = {cid.upper(): cid for cid in want}
    for q in question_controls:
        cid = upper.get(q.strip().upper())
        if cid:
            acc[cid]["tools"].add("题库")
    out: dict[str, dict[str, Any]] = {}
    for cid, a in acc.items():
        its: list[ItemRow] = a["items"]
        cps = onto.controls[cid].checkpoints
        rel = [rules.grade_weight.get(i.grade, rules.grade_weight["candidate"])
               * (rules.single_source_factor if i.single_source else 1) for i in its]
        out[cid] = {"checkpoints": {cp: a["all"] or cp in a["cps"] for cp in cps}, "tools": sorted(a["tools"]),
                    "practice": a["practice"], "items": len(its), "void_basis": a["void"],
                    "fresh": round(100 * sum(i.fresh for i in its) / len(its), 2) if its else 0.0,
                    "reliable": round(100 * sum(rel) / len(rel), 2) if rel else 0.0}
    return out


def color(dim: str, score: float, rules: Rules) -> str:
    g, o = rules.thresholds[dim]
    s = int(score)
    return "green" if s >= g else "orange" if s >= o else "red"


def _missing(sel: ontology.Selected, b: Mapping[str, Any] | None) -> list[str]:
    b = b or {}
    hits = b.get("checkpoints") or {}
    out = [f"{sel.id}.{cp}" for cp in sel.checkpoints if not hits.get(cp)]
    out += [f"{sel.id}:{t}" for t in sel.tools if t not in (b.get("tools") or [])]
    if sel.practice and not b.get("practice"):
        out.append(f"{sel.id}:{PRACTICE}")
    return out


def cells(onto: ontology.Ontology, view: ontology.View, base: Mapping[str, Mapping[str, Any]], rules: Rules,
          recent: bool) -> dict[str, dict[str, Any]]:
    """一个产品视图的 12 个统一控制域格子。recent：该产品有近期项目。"""
    proj = ontology.project(view, base, onto)
    by_domain: dict[str, list[ontology.Selected]] = {}
    for sel in view.controls:
        by_domain.setdefault(onto.controls[sel.id].domain_key, []).append(sel)
    out: dict[str, dict[str, Any]] = {}
    for d in onto.domains:
        p = proj.get(d.key)
        if p is None:
            out[d.key] = {"status": "na"}
            continue
        sels = by_domain[d.key]
        dims = {k: int(p[k]) for k in ontology.DIMS}
        colors = {k: color(k, dims[k], rules) for k in ontology.DIMS}
        worst = max(ontology.DIMS, key=lambda k: (COLORS.index(colors[k]), -dims[k]))
        status = colors[worst]
        missing = sorted(m for s in sels if s.required for m in _missing(s, base.get(s.id)))
        void = sorted(s.id for s in sels if (base.get(s.id) or {}).get("void_basis"))
        reasons: list[str] = []
        if missing and rules.cap_orange and status == "green":
            status = "orange"
        if missing and recent and rules.red_recent:
            status = "red"
            reasons.append("recent_required_missing")
        if void:
            status = "red"
            reasons.append("void_basis")
        level = "" if status != "red" else ("blocked" if reasons else "weak")
        out[d.key] = {"status": status, "score": dims[worst], "worst": worst, "dims": dims, "dim_colors": colors,
                      "red_level": level, "blocked_reasons": reasons, "controls": p["controls"],
                      "required_missing_count": len(missing), "required_missing": missing[:MAX_LIST],
                      "void_basis": void[:MAX_LIST]}
    return out


# ---- 读库 ----

def _item_rows(db: Session, today: date) -> list[ItemRow]:
    items = [i for i in db.scalars(select(KbItem).where(KbItem.control_ids.is_not(None))) if i.control_ids]
    if not items:
        return []
    vids = [i.current_version_id for i in items if i.current_version_id]
    vers = {v.id: v for v in db.scalars(select(KbVersion).where(KbVersion.id.in_(vids)))} if vids else {}
    chunked = set(db.scalars(select(KbChunk.version_id).where(KbChunk.version_id.in_(vids)).distinct())) if vids else set()
    out: list[ItemRow] = []
    for i in items:
        v = vers.get(i.current_version_id or 0)
        live = v is not None and not i.retired and i.frozen_by is None
        repealed = v is not None and (v.ref_status in VOID_REFS or (v.repeal_date is not None and v.repeal_date <= today))
        fresh = (live and not repealed and v.recheck_state not in readiness.RECHECK
                 and (v.review_date is None or v.review_date >= today))
        out.append(ItemRow(controls=tuple(str(c).upper() for c in i.control_ids), doc_type=i.doc_type,
                           tags=tuple(map(str, i.tags or [])), kind=i.knowledge_kind or "", grade=i.grade or "candidate",
                           single_source=bool(v and v.single_source), retrievable=live and v.id in chunked,
                           fresh=fresh, void_basis=live and repealed and not (v and v.ref_replaced_by)))
    return out


def _question_controls(db: Session) -> list[str]:
    rows = db.scalars(select(SurveyQuestion.control).where(SurveyQuestion.enabled.is_(True)))
    return [c for r in rows for c in str(r or "").split(",") if c.strip()]


def recent_projects(db: Session, days: int) -> list[tuple[str, str]]:
    """近期项目（days 天内立项或仍在办、未删除）的（产品代码，行业）。"""
    since = utcnow() - timedelta(days=days)
    rows = db.scalars(select(Project).where(Project.deleted_at.is_(None), or_(
        Project.created_at >= since, and_(Project.accepted_on.is_(None), Project.terminated_on.is_(None)))))
    cfg = dict(db.execute(select(ProjectConfig.project_id, ProjectConfig.product)).all())
    out = []
    for p in rows:
        prod = str(cfg.get(p.id) or (p.service or "").strip().split(" ")[0]).upper()
        out.append((prod, (p.industry or "").strip()))
    return out


def writable_rates(products: Iterable[str], evalsets: list[dict[str, Any]],
                   projects: list[tuple[str, str]]) -> list[dict[str, Any]]:
    """近期可写率：近期项目要写的章节里“够写”（必填槽位都就绪，readiness 的 red 为假）的比例；无近期项目按全量。"""
    from ..services.indicators_v4 import _industry_of

    out = []
    for prod in products:
        sets = [es for es in evalsets if str(es["product"]).upper() == prod]
        mine = [ind for code, ind in projects if code == prod]
        total = ok = 0
        if mine:
            for ind in mine:
                use = [es for es in sets if not es.get("industry") or es["industry"] == _industry_of(ind)] or sets
                chs = [c for es in use for c in es["chapters"]]
                total += len(chs)
                ok += sum(not c["red"] for c in chs)
        else:
            chs = [c for es in sets for c in es["chapters"]]
            total, ok = len(chs), sum(not c["red"] for c in chs)
        out.append({"product": prod, "basis": "recent" if mine else "all", "recent_projects": len(mine),
                    "chapters": total, "writable": ok,
                    "rate": round(100 * ok / total) if total else None})
    return out


def overview(db: Session, base_dir: Path | None = None) -> dict[str, Any]:
    """健康总览数据：近期可写率 + 产品 × 统一控制域三维格子。视图配置有误的产品列进 errors，不影响其他产品。"""
    from ..products import config

    rules = load_rules(base_dir)
    onto = ontology.load(base_dir)
    views: dict[str, ontology.View] = {}
    errors: list[dict[str, str]] = []
    for prod in config.load(base_dir).products.values():
        if prod.status != "ready":
            continue
        try:
            views[prod.code] = ontology.view_of(prod, onto)
        except ValueError as e:
            errors.append({"product": prod.code, "error": str(e)})
    today = utcnow().date()
    projects = recent_projects(db, rules.recent_days)
    recent = {code for code, _ in projects}
    ids = {s.id for v in views.values() for s in v.controls}       # 底数对视图并集只算一次（同 ontology.heat）
    base = bases(onto, ids, _item_rows(db, today), _question_controls(db), rules)
    m = readiness.matrix(db)
    return {"rules_version": rules.version, "recent_days": rules.recent_days, "recall_sample": rules.recall_sample,
            "thresholds": {d: {"green": g, "orange": o} for d, (g, o) in rules.thresholds.items()},
            "ontology_version": onto.version, "domains": [{"key": d.key, "name": d.name} for d in onto.domains],
            "writable": writable_rates(views, m["evalsets"], projects),
            "cells": {code: cells(onto, v, base, rules, code in recent) for code, v in views.items()},
            "errors": errors}
