"""六期 B70：知识健康对账（docs/知识健康口径v3.3.md 第三节第 3、4 层，docs/知识中心开发计划v3.3.md 第三、四节）。

知识健康唯一口径：需求（产品配置里新格式槽位 = 检查点 × 层 × 适用范围）到库里对账（供给 = 挂了控制项的条目），
每个槽位在每个“行业 × 地域”上三态——可用 ok / 勉强 weak / 缺 missing；原因只有三种：没有 none / 过时 stale / 不可信 untrusted。
- 依据层逐条核对条款清单（B71 slot_spec.clauses_for）：每条有现行、可信条目才算齐；即将生效算勉强（写明生效日）；
  一条条款都没有的检查点为缺（缺映射）。条目对条款：条目挂该检查点（或其控制项），条目类型属依据层，文号或文件名含该框架的标识。
- 方法、实践层按条数（槽位 need）：可用条数够 = 可用；加上勉强条目才够 = 勉强；否则缺。
- 可信（负责人 12-05 第 3 条）：依据须原文核对过（平台核验发布 auto_review=platform，或等级达 trusted_grades）；方法、实践按等级；
  条目 tags 含冲突标签（B69 选优未决）算不可信。时效：现行 / 即将生效（ref_status=upcoming 或生效日在后）/ 过时（废止、被替代、
  待复查、过了复审日）。条目须有现行版本、未下线、未冻结、已切块进检索。
- 章节：适用的槽位里，缺且（必填或依据层）→ 不能写 blocked；其余有非可用 → 勉强 weak；全可用 → 可写 writable；
  没有适用的新格式槽位 → 灰 grey（需求未定义）。可写率 = 可写 ÷ 已定义；需求已定义率 = 有新格式槽位的章节 ÷ 全部有槽位的章节。
- 近期可写率：近期项目（recent_days 内立项或在办）按项目实际行业、地域算，按开工远近加权（start_weights）；
  没有近期项目按 reconcile.contexts（v5.0：银行、电力 × 中国大陆）平均，basis=default。
- 热力图：产品 × 12 个统一控制域，每格按该域槽位用同一章节规则定状态，另给槽位三态计数。
- 只算知识这一侧（客户资料没到不在这里算）；纯程序、只读、不调模型、不写审计；只返回编号、计数与状态，不含条目正文与客户信息。
参数在 knowledge/controls/health_rules_v1.yaml 的 reconcile 段（试行 r1），改值升版本、走规则变更审批。
资质边界：只回答“知识够不够支撑差距分析与整改建议”，不是测评或认证结论。
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from ..core.db import utcnow
from . import demand_discovery, meta

RULES_FILE = Path("knowledge") / "controls" / "health_rules_v1.yaml"
STATES = ("ok", "weak", "missing")                       # 好 → 差
REASONS = {"none": "没有", "stale": "过时", "untrusted": "不可信"}
PAGE_REASON = {"none": "missing", "stale": "stale", "untrusted": "untrusted"}   # 页面键（frontend/src/kbHealth.js REASONS）
CHAPTER = ("writable", "weak", "blocked", "grey")
LABEL = {"ok": "可用", "weak": "勉强", "missing": "缺", "writable": "可写", "blocked": "不能写", "grey": "需求未定义"}
FILL = {"依据": "采集", "方法": "Agent 起草", "实践": "专家 / 投料箱"}
GENERIC = "通用"
VOID = ("repealed", "superseded")
REGION_NAMES = {"CN": "中国大陆", "HK": "香港", "MO": "澳门", "SEA": "东南亚", "AF": "非洲"}   # 页面显示名 ↔ 辖区代码
MAX_LIST = 50
# B73 签字交付件校准缺省：近 window_days 天；签字前改动率 > heavy 算改得多，< light 算几乎没改；
# 同章样本 >= min_samples 且背离占比 >= diverge_rate 出“规则校准”卡
CALIBRATION = {"window_days": 180, "heavy": 0.3, "light": 0.1, "min_samples": 3, "diverge_rate": 0.5}


@dataclass(frozen=True)
class Rules:
    version: str
    recent_days: int
    contexts: tuple[tuple[str, str], ...]
    trusted_grades: dict[str, tuple[str, ...]]
    start_weights: tuple[tuple[int | None, int], ...]   # (开工距今天数上限，None = 其余；权重)
    basis_banner_rate: int
    conflict_tag: str
    severity: dict[str, float] = field(default_factory=lambda: {"blocked": 2.0, "weak": 1.0})
    fallback_demand: float = 0.5                         # 无近期项目时按默认范围算的需求折扣
    hours: dict[str, float] = field(default_factory=lambda: {"依据": 0.25, "方法": 0.5, "实践": 1.0})
    discovery_days: int = 90                             # B72：零命中聚类看近多少天
    zero_hit_min: int = 3                                # B72：同类零命中几次出“新增槽位提议”
    calibration: dict[str, float] = field(default_factory=lambda: dict(CALIBRATION))   # B73：签字交付件校准
    discovery_weekly_max: int = 3                        # #905：每产品每周最多出几张提议
    discovery_exclude: tuple[str, ...] = ()              # #905：不算零命中的账号（评测、冒烟）


def parse_rules(raw: Mapping[str, Any], recent_days: int) -> Rules:
    """校验 reconcile 段；不合格抛 ValueError（CI：tests/test_kb_reconcile.py 读仓库文件）。"""
    r = raw.get("reconcile") or {}
    problems: list[str] = []
    ctx = tuple((str(c.get("industry", "")), str(c.get("jurisdiction", ""))) for c in r.get("contexts") or [])
    if not ctx or not all(i and j for i, j in ctx):
        problems.append("reconcile.contexts 应为非空的 {industry, jurisdiction} 列表")
    tg = {str(k): tuple(map(str, v or [])) for k, v in (r.get("trusted_grades") or {}).items()}
    if set(tg) != set(meta.KNOWLEDGE_LAYERS):
        problems.append(f"reconcile.trusted_grades 应恰为 {'/'.join(meta.KNOWLEDGE_LAYERS)} 三层")
    sw: list[tuple[int | None, int]] = []
    for w in r.get("start_weights") or []:
        d, n = w.get("within_days"), w.get("weight")
        if not (isinstance(n, int) and n > 0) or not (d is None or isinstance(d, int) and d > 0):
            problems.append("reconcile.start_weights 每项应为 {within_days: 正整数或省略, weight: 正整数}")
        sw.append((d, n))
    if not sw or sw[-1][0] is not None:
        problems.append("reconcile.start_weights 最后一项应省略 within_days（其余项目的权重）")
    rate = r.get("basis_banner_rate", 95)
    if not (isinstance(rate, int) and 0 < rate <= 100):
        problems.append("reconcile.basis_banner_rate 应为 1～100")
    version = str(r.get("version") or "")
    if not version:
        problems.append("reconcile.version 必填")
    u = r.get("urgency") or {}
    sev = {str(k): v for k, v in (u.get("severity") or {"blocked": 2, "weak": 1}).items()}
    hours = {str(k): v for k, v in (u.get("hours") or {"依据": 0.25, "方法": 0.5, "实践": 1}).items()}
    fb = u.get("fallback_demand", 0.5)
    if set(sev) != {"blocked", "weak"} or not all(isinstance(v, int | float) and v > 0 for v in sev.values()):
        problems.append("reconcile.urgency.severity 应恰为 blocked、weak 两项正数")
    if set(hours) != set(meta.KNOWLEDGE_LAYERS) or not all(isinstance(v, int | float) and v > 0 for v in hours.values()):
        problems.append(f"reconcile.urgency.hours 应恰为 {'/'.join(meta.KNOWLEDGE_LAYERS)} 三层正数（小时）")
    if not (isinstance(fb, int | float) and 0 < fb <= 1):
        problems.append("reconcile.urgency.fallback_demand 应在 0～1 之间")
    disc = r.get("discovery") or {}
    days, hits = disc.get("window_days", 90), disc.get("zero_hit_min", 3)
    weekly, excl = disc.get("weekly_max", 3), disc.get("exclude_actors") or []
    if not all(isinstance(v, int) and not isinstance(v, bool) and v > 0 for v in (days, hits, weekly)):
        problems.append("reconcile.discovery.window_days、zero_hit_min、weekly_max 应为正整数")
    if not (isinstance(excl, list) and all(isinstance(a, str) for a in excl)):
        problems.append("reconcile.discovery.exclude_actors 应为账号名列表")
    cal = {**CALIBRATION, **(r.get("calibration") or {})}
    if set(cal) != set(CALIBRATION) or not all(isinstance(v, int | float) and not isinstance(v, bool) and v > 0
                                               for v in cal.values()):
        problems.append("reconcile.calibration 只能有 " + "、".join(CALIBRATION) + "，且都为正数")
    elif not (cal["light"] < cal["heavy"] <= 1 and cal["diverge_rate"] <= 1):
        problems.append("reconcile.calibration 应满足 light < heavy <= 1、diverge_rate <= 1")
    if problems:
        raise ValueError("；".join(problems))
    return Rules(version, recent_days, ctx, tg, tuple(sw), rate, str(r.get("conflict_tag") or "冲突未决"),
                 {k: float(v) for k, v in sev.items()}, float(fb), {k: float(v) for k, v in hours.items()},
                 int(days), int(hits), {k: float(v) for k, v in cal.items()}, int(weekly), tuple(excl))


def load_rules(base: Path | None = None) -> Rules:
    from ..products.config import catalog_dir

    from ..services import rule_set

    raw = yaml.safe_load(((base or catalog_dir()) / RULES_FILE).read_text(encoding="utf-8")) or {}
    raw = rule_set.overlay(raw)                    # 六期 C2：页面改过、负责人批准过的规则值与 r#
    return parse_rules(raw, int(raw.get("recent_days", 90)))


# ---- 供给 ----

@dataclass
class Supply:
    """一条条目的对账要素（不含正文）。controls 为条目挂的控制项或检查点编号（大写）。"""
    id: int
    controls: tuple[str, ...]
    doc_type: str
    grade: str = "candidate"
    verified: bool = False                 # 依据原文经平台核验发布（auto_review=platform）
    state: str = "current"                 # current / upcoming / stale
    effective: date | None = None
    conflict: bool = False
    industries: tuple[str, ...] = ()
    jurisdiction: str = ""
    ref_text: str = ""                     # 文号 + 文件名（大写去空格），对条款清单的框架

    def applies(self, industry: str, jurisdiction: str) -> bool:
        inds = self.industries or (GENERIC,)
        return (GENERIC in inds or industry in inds) and (not self.jurisdiction or self.jurisdiction == jurisdiction)

    def covers(self, ref: str) -> bool:
        """挂控制项 = 覆盖它全部检查点；挂检查点只覆盖那一个；槽位写到控制项时挂其任一检查点也算。"""
        ref = ref.upper()
        return any(c == ref or ref.startswith(c + ".") or c.startswith(ref + ".") for c in self.controls)


def _norm(s: str) -> str:
    return "".join(s.split()).upper()


def fw_keys(fw: Mapping[str, Any]) -> tuple[str, ...]:
    """框架标识：映射表可写 match 列表；否则取名称括号前部分，国标取“GB/T 编号”，其余取首个词。"""
    if fw.get("match"):
        return tuple(_norm(str(x)) for x in fw["match"])
    name = str(fw.get("name", "")).split("（")[0].strip()
    parts = name.split()
    key = " ".join(parts[:2]) if parts[:1] in (["GB/T"], ["GB"]) else (parts[0] if parts else "")
    return (_norm(key),) if key else ()


def is_trusted(s: Supply, layer: str, rules: Rules) -> bool:
    return not s.conflict and (s.grade in rules.trusted_grades[layer] or (layer == "依据" and s.verified))


def _judge(cands: list[Supply], need: int, layer: str, rules: Rules) -> dict[str, Any]:
    """一组候选条目对“要 need 条”的三态与原因。"""
    good = [s for s in cands if s.state == "current" and is_trusted(s, layer, rules)]
    weak = [s for s in cands if s.state == "upcoming" or (s.state == "current" and not is_trusted(s, layer, rules))]
    stale = [s for s in cands if s.state == "stale"]
    reasons: list[str] = []
    if len(good) >= need:
        state = "ok"
    elif len(good) + len(weak) >= need:
        state = "weak"
    else:
        state = "missing"
        reasons.append("stale" if stale else "none")
    if state != "ok":
        if any(s.state == "upcoming" for s in weak):
            reasons.append("stale")
        if any(s.state == "current" for s in weak):
            reasons.append("untrusted")
    eff = sorted(str(s.effective) for s in weak if s.state == "upcoming" and s.effective)
    out: dict[str, Any] = {"state": state, "reasons": sorted(set(reasons)), "have": len(good), "need": need,
                           "items": sorted(s.id for s in good + weak)[:MAX_LIST]}
    if eff:
        out["effective"] = eff[0]
    return out


ClauseFn = Callable[[str, str, str], list[dict[str, Any]]]


def judge_slot(slot: Mapping[str, Any], supply: list[Supply], industry: str, jurisdiction: str,
               clauses: ClauseFn, frameworks: Mapping[str, Any], rules: Rules) -> dict[str, Any]:
    """一个新格式槽位在该行业 × 地域的三态、原因与明细。"""
    layer, ref = slot["layer"], slot["checkpoint"]
    types = (slot["type"],) if slot.get("type") else meta.KNOWLEDGE_LAYERS[layer]
    cands = [s for s in supply if s.doc_type in types and s.covers(ref) and s.applies(industry, jurisdiction)]
    base = {"slot": slot["id"], "title": str(slot.get("title") or slot.get("name") or slot["id"]), "checkpoint": ref,
            "layer": layer, "required": bool(slot.get("required")), "fill": FILL[layer]}
    if layer != "依据":
        return {**base, **_judge(cands, int(slot.get("need", 1)), layer, rules)}
    rows = []
    for c in clauses(ref, industry, jurisdiction):
        keys = fw_keys(frameworks.get(c["fw"]) or {"name": c.get("framework", "")})
        hit = [s for s in cands if any(k and k in s.ref_text for k in keys)]
        rows.append({"fw": c["fw"], "clause": c["clause"], **_judge(hit, 1, layer, rules)})
    if not rows:
        return {**base, "state": "missing", "reasons": ["none"], "no_mapping": True, "clauses": [], "have": 0,
                "need": 0}
    worst = max(rows, key=lambda r: STATES.index(r["state"]))["state"]
    reasons = sorted({x for r in rows if r["state"] != "ok" for x in r["reasons"]})
    eff = sorted(r["effective"] for r in rows if r.get("effective"))
    out = {**base, "state": worst, "reasons": reasons, "have": sum(r["state"] == "ok" for r in rows),
           "need": len(rows), "clauses": rows[:MAX_LIST]}
    if eff:
        out["effective"] = eff[0]
    return out


def _applies(slot: Mapping[str, Any], industry: str, jurisdiction: str) -> bool:
    sc = slot.get("scope") or {}
    inds, jurs = sc.get("industries") or [], sc.get("jurisdictions") or []
    return (not inds or GENERIC in inds or industry in inds) and (not jurs or jurisdiction in jurs)


def chapter_status(slots: Iterable[Mapping[str, Any]]) -> str:
    """章节规则（负责人 12-05 第 1、2 条）：缺且（必填或依据层）不能写；有非可用勉强；全可用可写；无槽位灰。"""
    rows = list(slots)
    if not rows:
        return "grey"
    if any(r["state"] == "missing" and (r["required"] or r["layer"] == "依据") for r in rows):
        return "blocked"
    return "weak" if any(r["state"] != "ok" for r in rows) else "writable"


@dataclass
class Demand:
    """一个产品的需求：章节 → 新格式槽位；all_chapters 含只有旧格式槽位的章节（需求未定义）。"""
    product: str
    chapters: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    titles: dict[str, str] = field(default_factory=dict)
    all_chapters: set[str] = field(default_factory=set)


def demands(base: Path | None = None) -> dict[str, Demand]:
    """产品配置里的槽位按章节归组（章节键取槽位 chapter，没写取“产品.步骤”）；只看 ready 产品。"""
    from ..products import config

    out: dict[str, Demand] = {}
    for prod in config.load(base).products.values():
        if prod.status != "ready":
            continue
        d = out.setdefault(prod.code, Demand(prod.code))
        for step in prod.chain:
            for s in step.slots:
                ch = str(s.get("chapter") or f"{prod.code}.{step.key}")
                d.all_chapters.add(ch)
                d.titles.setdefault(ch, step.name)
                if "checkpoint" in s and "layer" in s:
                    d.chapters.setdefault(ch, []).append(dict(s))
    return out


def reconcile(demand: Demand, supply: list[Supply], industry: str, jurisdiction: str, clauses: ClauseFn,
              frameworks: Mapping[str, Any], rules: Rules, domain_of: Callable[[str], str]) -> dict[str, Any]:
    """一个产品在一个行业 × 地域上的对账：章节、可写率、需求已定义率、依据层可用率、各域格子。"""
    chapters: dict[str, dict[str, Any]] = {}
    by_domain: dict[str, list[dict[str, Any]]] = {}
    ch_by_domain: dict[str, dict[str, int]] = {}         # 域 → 章节状态计数（章节只看落在该域的槽位）
    for ch in sorted(demand.all_chapters):
        rows = [judge_slot(s, supply, industry, jurisdiction, clauses, frameworks, rules)
                for s in demand.chapters.get(ch, []) if _applies(s, industry, jurisdiction)]
        mine: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            r["chapter"] = ch
            by_domain.setdefault(domain_of(r["checkpoint"]), []).append(r)
            mine.setdefault(domain_of(r["checkpoint"]), []).append(r)
        for dom, rs in mine.items():
            cnt = ch_by_domain.setdefault(dom, {k: 0 for k in CHAPTER[:3]})
            cnt[chapter_status(rs)] += 1
        chapters[ch] = {"chapter": ch, "title": demand.titles.get(ch, ""), "status": chapter_status(rows),
                        "slots": rows}
    defined = [c for c in chapters.values() if c["status"] != "grey"]
    ok = sum(c["status"] == "writable" for c in defined)
    basis = [r for c in defined for r in c["slots"] if r["layer"] == "依据"]
    cells = {}
    for dom, rows in by_domain.items():
        n = {s: sum(r["state"] == s for r in rows) for s in STATES}
        why: dict[str, int] = {}                          # A137 角标：未可用槽位的原因计数（none / stale / untrusted）
        for r in rows:
            for x in r["reasons"] if r["state"] != "ok" else ():
                why[x] = why.get(x, 0) + 1
        cells[dom] = {"status": chapter_status(rows), **n, "chapters": ch_by_domain.get(dom, {}), "reasons": why}
    return {"product": demand.product, "industry": industry, "jurisdiction": jurisdiction,
            "chapters": len(chapters), "defined": len(defined), "writable": ok,
            "rate": round(100 * ok / len(defined)) if defined else None,
            "defined_rate": round(100 * len(demand.chapters) / len(demand.all_chapters)) if demand.all_chapters else None,
            "basis_slots": len(basis), "basis_ok": sum(r["state"] == "ok" for r in basis),
            "basis_rate": round(100 * sum(r["state"] == "ok" for r in basis) / len(basis)) if basis else None,
            "chapter_list": list(chapters.values()), "cells": cells}


# ---- 读库 ----

def supply_rows(db: Session, today: date, rules: Rules) -> list[Supply]:
    from ..models import KbChunk, KbItem, KbVersion

    items = [i for i in db.scalars(select(KbItem).where(KbItem.control_ids.is_not(None))) if i.control_ids]
    vids = [i.current_version_id for i in items if i.current_version_id]
    if not vids:
        return []
    vers = {v.id: v for v in db.scalars(select(KbVersion).where(KbVersion.id.in_(vids)))}
    chunked = set(db.scalars(select(KbChunk.version_id).where(KbChunk.version_id.in_(vids)).distinct()))
    out: list[Supply] = []
    for i in items:
        v = vers.get(i.current_version_id or 0)
        if v is None or i.retired or i.frozen_by is not None or v.id not in chunked:
            continue
        out.append(supply_of(i, v, today, rules))
    return out


def supply_of(i: Any, v: Any, today: date, rules: Rules) -> Supply:
    """一条条目（KbItem + 现行 KbVersion）的对账要素：时效、可信、冲突、适用范围。"""
    from .gap_loop import RECHECK

    void = v.ref_status in VOID or (v.repeal_date is not None and v.repeal_date <= today)
    if void or v.recheck_state in RECHECK or (v.review_date is not None and v.review_date < today):
        state = "stale"
    elif v.ref_status == "upcoming" or (v.effective_date is not None and v.effective_date > today):
        state = "upcoming"
    else:
        state = "current"
    return Supply(i.id, tuple(str(c).strip().upper() for c in i.control_ids or ()), i.doc_type,
                  grade=i.grade or "candidate", verified=v.auto_review == "platform", state=state,
                  effective=v.effective_date, conflict=rules.conflict_tag in (i.tags or []),
                  industries=tuple(map(str, i.industries or [])), jurisdiction=i.jurisdiction or "",
                  ref_text=_norm(f"{v.ref_code}|{v.ref_document}|{v.source_detail}"))


def recent_contexts(db: Session, rules: Rules) -> list[dict[str, Any]]:
    """近期项目（未删除，recent_days 内立项或仍在办）的产品、行业（别名归一）、地域（项目暂无辖区字段，按中国大陆）与权重。"""
    from ..models import Project, ProjectConfig
    from ..services.indicators_v4 import _industry_of

    now = utcnow()
    since = now - timedelta(days=rules.recent_days)
    rows = db.scalars(select(Project).where(Project.deleted_at.is_(None), or_(
        Project.created_at >= since, and_(Project.accepted_on.is_(None), Project.terminated_on.is_(None)))))
    cfg = {pid: prod for pid, prod in db.execute(select(ProjectConfig.project_id, ProjectConfig.product))}
    out = []
    for p in rows:
        start = p.early_start_on or p.created_at.date()
        age = abs((now.date() - start).days)
        weight = next(w for d, w in rules.start_weights if d is None or age <= d)
        out.append({"product": str(cfg.get(p.id) or (p.service or "").strip().split(" ")[0]).upper(),
                    "industry": _industry_of(p.industry), "jurisdiction": "CN", "weight": weight})
    return out


def _fabricated(db: Session, days: int) -> int:
    from ..services import indicators

    end = utcnow()
    return sum(s.fabricated for s in indicators._signed(db, end - timedelta(days=days), end, None))


class Engine:
    """一次对账的共享输入（规则、需求、供给、映射、本体），供 overview / cell / 快照共用。"""

    def __init__(self, db: Session, base: Path | None = None) -> None:
        from . import ontology, slot_spec

        self.db, self.base = db, base
        self.rules = load_rules(base)
        self.demands = demands(base)
        self.supply = supply_rows(db, utcnow().date(), self.rules)
        self.onto = ontology.load(base)
        _, mappings = slot_spec._load(slot_spec._root(base))
        self.frameworks = mappings.get("frameworks") or {}
        self._clauses = lambda ref, ind, jur: slot_spec.clauses_for(ref, ind, jur, base=base)
        self._cache: dict[tuple[str, str, str], dict[str, Any]] = {}

    def domain_of(self, ref: str) -> str:
        c = self.onto.controls.get(".".join(ref.split(".")[:3]))
        return c.domain_key if c else ""

    def run(self, product: str, industry: str, jurisdiction: str) -> dict[str, Any]:
        key = (product, industry, jurisdiction)
        if key not in self._cache:
            self._cache[key] = reconcile(self.demands[product], self.supply, industry, jurisdiction, self._clauses,
                                         self.frameworks, self.rules, self.domain_of)
        return self._cache[key]

    def contexts(self, product: str, industry: str | None, region: str | None,
                 recent: list[dict[str, Any]]) -> tuple[str, list[tuple[str, str, int]]]:
        if industry:
            return "filter", [(industry, region or "CN", 1)]
        mine = [(r["industry"], r["jurisdiction"], r["weight"]) for r in recent if r["product"] == product
                and (not region or r["jurisdiction"] == region)]
        if mine:
            return "recent", mine
        return "default", [(i, j, 1) for i, j in self.rules.contexts if not region or j == region]


def _weighted(rows: list[tuple[dict[str, Any], int]], key: str) -> int | None:
    pairs = [(r[key], w) for r, w in rows if r[key] is not None]
    return round(sum(v * w for v, w in pairs) / sum(w for _, w in pairs)) if pairs else None


def overview(db: Session, product: str | None = None, industry: str | None = None, region: str | None = None,
             base: Path | None = None) -> dict[str, Any]:
    """GET /api/kb/health/overview 的数据：每产品近期可写率、需求已定义率、依据层可用率，热力图格，横幅，趋势。"""
    from . import health_snapshot

    eng = Engine(db, base)
    region = region_code(region)
    recent = recent_contexts(db, eng.rules)
    prods = [p for p in sorted(eng.demands) if not product or p == product.upper()]
    rows, heat = [], {}
    basis_ok = basis_all = 0
    agg = {"w_ok": 0, "w_def": 0, "ok": 0, "def": 0, "chapters": 0, "defined_ch": 0}
    for p in prods:
        basis, ctxs = eng.contexts(p, industry, region, recent)
        runs = [(eng.run(p, i, j), w) for i, j, w in ctxs]
        for r, w in runs:
            agg["w_ok"] += w * r["writable"]
            agg["w_def"] += w * r["defined"]
            agg["ok"] += r["writable"]
            agg["def"] += r["defined"]
        if runs:
            d = eng.demands[p]
            agg["chapters"] += len(d.all_chapters)
            agg["defined_ch"] += len(d.chapters)
        rows.append({"product": p, "basis": basis, "contexts": [{"industry": i, "jurisdiction": j, "weight": w}
                                                                 for i, j, w in ctxs],
                     "rate": _weighted(runs, "rate"), "defined_rate": runs[0][0]["defined_rate"] if runs else None,
                     "basis_rate": _weighted(runs, "basis_rate")})
        basis_ok += sum(r["basis_ok"] for r, _ in runs)
        basis_all += sum(r["basis_slots"] for r, _ in runs)
        heat[p] = {}
        for d in eng.onto.domains:
            cs = [r["cells"][d.key] for r, _ in runs if d.key in r["cells"]]
            if not cs:
                heat[p][d.key] = {"status": "grey", "ok": 0, "weak": 0, "missing": 0}
                continue
            heat[p][d.key] = {"status": max((c["status"] for c in cs), key=CHAPTER[:3].index),
                              **{s: sum(c[s] for c in cs) for s in STATES},
                              "chapters": {k: max(c["chapters"].get(k, 0) for c in cs) for k in CHAPTER[:3]},
                              "reasons": {k: max(c["reasons"].get(k, 0) for c in cs)
                                          for k in REASONS if any(c["reasons"].get(k) for c in cs)}}
    fab = _fabricated(db, eng.rules.recent_days)
    basis_rate = round(100 * basis_ok / basis_all) if basis_all else None
    banners = []
    if fab:
        banners.append({"key": "fabricated", "text": f"近 {eng.rules.recent_days} 天签署交付件有编造条款号 {fab} 次"})
    if basis_rate is not None and basis_rate < eng.rules.basis_banner_rate:
        banners.append({"key": "basis_rate",
                        "text": f"依据层可用率 {basis_rate}% 低于 {eng.rules.basis_banner_rate}%"})
    trend = health_snapshot.trend_v33(db, product=product)
    pct = lambda a, b: round(100 * a / b) if b else None  # noqa: E731
    mine = [r for r in recent if not product or r["product"] == product.upper()]
    for b in banners:
        b["kind"] = b["key"]
    return {"rules_version": eng.rules.version, "recent_days": eng.rules.recent_days,
            "filter": {"product": product or "", "industry": industry or "", "region": region or ""},
            "domains": [{"key": d.key, "name": d.name} for d in eng.onto.domains],
            "products": rows, "heat": heat, "basis_rate": basis_rate, "fabricated": fab, "banners": banners,
            "trend": _page_trend(trend), "trend_v33": trend,
            # ---- 以下为 A64 健康总览页面字段（frontend/src/kbHealth.js 的接口约定），与上面同一份对账结果 ----
            "recent_writable_rate": pct(agg["w_ok"], agg["w_def"]), "writable_rate": pct(agg["ok"], agg["def"]),
            # #905：按格子算（已定义格 ÷ 全部格），与图例“需求未定义 N 格”同一口径；没有新格式槽位的产品计 0
            "defined_rate": pct(sum(c["status"] != "grey" for r in heat.values() for c in r.values()),
                                sum(len(r) for r in heat.values())),
            "recent": {"projects": len(mine), "opportunities": 0},
            "filters": _filters(eng, recent),
            "applied": {"industry": industry or "近期涉及", "region": region_name(region) if region else "近期涉及",
                        "product": product.upper() if product else "全部"},
            "cells": [{"product": p, "rate": r["rate"], "domains": {k: _chapter_counts(v) for k, v in heat[p].items()}}
                      for p, r in zip(prods, rows, strict=True)]}


def region_code(region: str | None) -> str | None:
    """页面传显示名（中国大陆）或代码（CN）都认，内部统一用代码。"""
    if not region:
        return region
    return next((k for k, v in REGION_NAMES.items() if v == region), region)


def region_name(code: str) -> str:
    return REGION_NAMES.get(code, code)


def _filters(eng: Engine, recent: list[dict[str, Any]]) -> dict[str, Any]:
    inds = sorted({i for i, _ in eng.rules.contexts} | {r["industry"] for r in recent if r["industry"]})
    regs = sorted({j for _, j in eng.rules.contexts} | {r["jurisdiction"] for r in recent})
    return {"industries": inds, "regions": [region_name(j) for j in regs], "products": sorted(eng.demands),
            "recent_industries": sorted({r["industry"] for r in recent if r["industry"]}),
            "recent_regions": sorted({region_name(r["jurisdiction"]) for r in recent})}


def _chapter_counts(h: Mapping[str, Any]) -> dict[str, int]:
    """热力图格 → 页面计数（章）：可写 / 勉强 / 不能写；灰格只给 undefined。"""
    if h.get("status") == "grey":
        return {"undefined": 1}
    ch = h.get("chapters") or {}
    why = h.get("reasons") or {}
    return {"writable": ch.get("writable", 0), "weak": ch.get("weak", 0), "blocked": ch.get("blocked", 0),
            "reasons": {PAGE_REASON[k]: why[k] for k in REASONS if why.get(k)}}


def _page_trend(trend: Mapping[str, Any]) -> dict[str, Any]:
    """trend_v33 → 页面趋势：每点取各产品可写率平均；口径变更看 rules_version 与本体版本（B76）；预计达标取合并序列的旬区间。"""
    from . import health_snapshot

    pts = []
    for p in trend.get("points") or []:
        rates = [v["rate"] for v in p["products"].values() if v.get("rate") is not None]
        if rates:
            note = "、".join(t for t, on in (("规则变更", p.get("rules_changed")), ("本体升版", p.get("ontology_changed"))) if on)
            pts.append({"date": p["date"], "rate": round(sum(rates) / len(rates)), "rules_version": p["rules_version"],
                        "ontology_version": p.get("ontology_version", ""), "note": note})
    ol = health_snapshot.outlook([{"date": p["date"], "products": {"ALL": {"rate": p["rate"]}}} for p in pts]).get("ALL", {})
    return {"points": pts, "eta": ol.get("eta"), "target": health_snapshot.TARGET_RATE,
            "slowing": ol.get("trend") == "放缓"}


def cell(db: Session, product: str, domain: str, industry: str | None = None, region: str | None = None,
         base: Path | None = None) -> dict[str, Any] | None:
    """GET /api/kb/health/cell 的数据：该产品该域涉及的章节 → 槽位三态、原因、依据条款 n/m、去补入口。产品不存在返回 None。"""
    eng = Engine(db, base)
    product = product.upper()
    region = region_code(region)
    if product not in eng.demands:
        return None
    _, ctxs = eng.contexts(product, industry, region, recent_contexts(db, eng.rules))
    out = []
    for i, j, _ in ctxs:
        r = eng.run(product, i, j)
        chs = []
        for ch in r["chapter_list"]:
            slots = [s for s in ch["slots"] if eng.domain_of(s["checkpoint"]) == domain]
            if slots:
                chs.append({"chapter": ch["chapter"], "title": ch["title"], "status": ch["status"],
                            "slots": [_explain(s) for s in slots]})
        out.append({"industry": i, "jurisdiction": j, "chapters": chs})
    name = next((d.name for d in eng.onto.domains if d.key == domain), "")
    return {"product": product, "domain": domain, "domain_name": name, "rules_version": eng.rules.version,
            "contexts": out, **_page_cell(out)}


SLOT_LAYER = {"依据": "basis", "方法": "method", "实践": "practice"}
PAGE_STATE = {"writable": "writable", "weak": "weak", "blocked": "blocked", "grey": "undefined"}
PAGE_FILL = {"依据": "collect", "方法": "intake", "实践": "expert"}


def _page_reason(s: Mapping[str, Any]) -> str:
    if s.get("effective") and s["state"] == "weak":
        return "upcoming"
    rs = s.get("reasons") or []
    return "missing" if "none" in rs or not rs else rs[0]


def _page_cell(ctxs: list[dict[str, Any]]) -> dict[str, Any]:
    """A64 抽屉字段（frontend/src/kbHealth.js mockCell 的形状）：首个行业 × 地域为主，其余列在“其他范围”。"""
    def state_of(c: Mapping[str, Any]) -> str:
        sts = [ch["status"] for ch in c["chapters"]]
        return PAGE_STATE[max(sts, key=CHAPTER.index)] if sts else "undefined"

    if not ctxs:
        return {"state": "undefined", "scope": "", "chapters": [], "slots": [], "basis": None, "fill": [], "todo": [],
                "reasons": {}, "other_scopes": [], "platform_filling": None, "needed_by": "",
                "note": "这一格的需求（槽位）还没定义，由 Agent 起草、产品专家认可后才计入。"}
    main, rest = ctxs[0], ctxs[1:]
    slots = [s for ch in main["chapters"] for s in ch["slots"]]
    state = state_of(main)
    reasons: dict[str, int] = {}
    for s in slots:
        if s["state"] != "ok":
            k = _page_reason(s)
            reasons[k] = reasons.get(k, 0) + 1
    items = [{"clause": f"{c['fw']} {c['clause']}", "state": c["state"],
              "reason": "upcoming" if c.get("effective") else _page_reason({**c, "reasons": c.get("reasons", [])}),
              **({"effective": c["effective"]} if c.get("effective") else {})}
             for s in slots if s["layer"] == "依据" for c in s.get("clauses", [])]
    basis = {"have": sum(x["state"] == "ok" for x in items), "need": len(items), "items": items} if items else None
    gaps = [s for s in slots if s["state"] != "ok"]
    todo = [{"action": "补做法" if s["state"] == "missing" else "认可", "what": s["slot"], "who": "产品专家",
             "minutes": 15, "fill": "expert"} for s in gaps if s["layer"] == "实践"]
    return {
        "state": state, "scope": f"{main['industry']} · {region_name(main['jurisdiction'])}",
        "chapters": [f"{ch['chapter']} {ch['title']}".strip() for ch in main["chapters"]],
        "needed_by": "", "reasons": reasons,
        "other_scopes": [{"scope": f"{c['industry']} · {region_name(c['jurisdiction'])}", "state": state_of(c), "note": ""}
                         for c in rest],
        "todo": todo, "platform_filling": None, "basis": basis,
        "slots": [{"layer": SLOT_LAYER[s["layer"]], "title": s.get("title") or s["slot"], "state": s["state"],
                   "reason": _page_reason(s)} for s in slots],
        "fill": sorted({PAGE_FILL[s["layer"]] for s in gaps}, key=list(PAGE_FILL.values()).index),
        "note": "" if slots else "这一格的需求（槽位）还没定义，由 Agent 起草、产品专家认可后才计入。",
    }


def _explain(s: Mapping[str, Any]) -> dict[str, Any]:
    out = {k: s[k] for k in ("slot", "title", "checkpoint", "layer", "required", "state", "reasons", "have", "need", "fill")}
    out["label"] = LABEL[s["state"]]
    out["reason_text"] = "、".join(REASONS[x] for x in s["reasons"])
    if s.get("effective"):
        out["effective"] = s["effective"]
    if s["layer"] == "依据":
        out["no_mapping"] = bool(s.get("no_mapping"))
        out["clauses"] = [{"fw": c["fw"], "clause": c["clause"], "state": c["state"]} for c in s.get("clauses", [])]
        out["missing_clauses"] = [f"{c['fw']} {c['clause']}" for c in s.get("clauses", []) if c["state"] != "ok"]
    return out


def snapshot_data(db: Session, base: Path | None = None) -> dict[str, Any]:
    """存进每日快照的精简版（只存数值、编号与状态）：默认筛选下每产品三个率与热力图格。"""
    ov = overview(db, base=base)
    return {"rules_version": ov["rules_version"], "recent_days": ov["recent_days"], "basis_rate": ov["basis_rate"],
            "fabricated": ov["fabricated"],
            "products": {r["product"]: {k: r[k] for k in ("basis", "rate", "defined_rate", "basis_rate")}
                         for r in ov["products"]},
            "heat": ov["heat"], "slots": demand_discovery.carry(db, base)}   # B72：槽位指纹，防刷绿基线


# ---- 补齐：对账缺口与统一紧迫度（第 3 波：B45 排序、B41 缺口来源改接） ----

def basis_key(fw: str, frameworks: Mapping[str, Any]) -> str:
    """依据层缺口键：框架名称括号前部分（公开法规标准名，采集机按名称找）；没有名称用框架编号。"""
    name = str((frameworks.get(fw) or {}).get("name") or fw)
    return name.split("（")[0].split("(")[0].strip()[:200] or fw


def slot_key(product: str, slot_id: str) -> str:
    """方法、实践层缺口键：slot:<产品>:<槽位编号>（补的是这个槽位要的条目）。"""
    return f"slot:{product}:{slot_id}"


def slot_product(key: str) -> str:
    """slot_key 的产品部分；不是槽位缺口返回空串。"""
    return key.split(":")[1] if key.startswith("slot:") and key.count(":") >= 2 else ""


def collect_gaps(runs: Iterable[tuple[str, Mapping[str, Any], float, bool]], frameworks: Mapping[str, Any],
                 rules: Rules) -> tuple[list[dict[str, Any]], set[str]]:
    """对账结果 → 缺口清单（docs/知识中心整体架构.md 4.3，负责人 12-05 合一）。runs：（产品，对账结果，需求权重，是否近期项目）。
    缺口 = 补上后受益章节按严重度求和（不能写 2、勉强 1）；近期需求 = 出现该缺口的行业 × 地域的权重和；
    紧迫度 = 缺口 × 近期需求；排序值 = 紧迫度 ÷ 预估工时（按层）。依据层按条款清单逐条，同一框架合成一个缺口；
    缺映射的检查点不出缺口（线 2 补映射，B71 报告可查）。返回（缺口，本次看过的全部键）。"""
    acc: dict[str, dict[str, Any]] = {}
    seen: set[str] = set()

    def add(key: str, layer: str, product: str, ch: Mapping[str, Any], ctx: tuple[str, str, str], w: float,
            recent: bool, what: str) -> None:
        g = acc.setdefault(key, {"key": key, "layer": layer, "products": set(), "chapters": {}, "contexts": {},
                                 "projects": 0, "what": set(), "red": False})
        g["products"].add(product)
        g["red"] = g["red"] or ch["status"] == "blocked"      # 六期 B50：有不能写的章节（红格）
        sev = rules.severity["blocked" if ch["status"] == "blocked" else "weak"]
        cid = f"{product}:{ch['chapter']}"
        g["chapters"][cid] = max(g["chapters"].get(cid, 0.0), sev)
        if ctx not in g["contexts"]:
            g["contexts"][ctx] = w
            g["projects"] += int(recent)
        g["what"].add(what)

    for product, r, w, recent in runs:
        ctx = (product, str(r["industry"]), str(r["jurisdiction"]))
        for ch in r["chapter_list"]:
            for s in ch["slots"]:
                if s["layer"] == "依据":
                    for c in s.get("clauses", []):
                        k = basis_key(c["fw"], frameworks)
                        seen.add(k)
                        if c["state"] != "ok":
                            add(k, "依据", product, ch, ctx, w, recent, f"{c['fw']} {c['clause']}")
                    continue
                k = slot_key(product, s["slot"])
                seen.add(k)
                if s["state"] != "ok":
                    add(k, s["layer"], product, ch, ctx, w, recent, s["checkpoint"])
    out = []
    for g in acc.values():
        gap = sum(g["chapters"].values())
        demand = sum(g["contexts"].values())
        urgency = gap * demand
        hours = rules.hours[g["layer"]]
        out.append({"key": g["key"], "layer": g["layer"], "products": sorted(g["products"]),
                    "chapters": sorted(g["chapters"])[:MAX_LIST], "what": sorted(g["what"])[:MAX_LIST],
                    "gap": gap, "demand": round(demand, 2), "projects": g["projects"], "urgency": round(urgency, 2),
                    "hours": hours, "sort": round(urgency / hours, 2), "red": g["red"]})
    out.sort(key=lambda g: (-g["sort"], g["key"]))
    return out, seen


def _gap_runs(eng: Engine, recent: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any], float, bool]]:
    runs = []
    for p in sorted(eng.demands):
        basis, ctxs = eng.contexts(p, None, None, recent)
        k = 1.0 if basis == "recent" else eng.rules.fallback_demand
        runs += [(p, eng.run(p, i, j), w * k, basis == "recent") for i, j, w in ctxs]
    return runs


def gap_list(db: Session, base: Path | None = None) -> tuple[list[dict[str, Any]], set[str]]:
    """缺口池的唯一来源（B41 feed、B45 排序共用）：每个产品按近期项目的行业 × 地域对账（无近期项目按默认范围、需求打折）。"""
    eng = Engine(db, base)
    return collect_gaps(_gap_runs(eng, recent_contexts(db, eng.rules)), eng.frameworks, eng.rules)


def fills(s: Supply, gap: Mapping[str, Any]) -> bool:
    """这条条目（认可发布后）能不能补这个缺口：类型属该层；依据层文号或文件名含框架名，方法、实践层覆盖缺口的检查点。"""
    if s.doc_type not in meta.KNOWLEDGE_LAYERS.get(gap["layer"], ()):
        return False
    if gap["layer"] == "依据":
        return bool(_norm(gap["key"])) and _norm(gap["key"]) in s.ref_text
    return any(s.covers(w) for w in gap["what"])


def approval_gains(db: Session, versions: Iterable[Any], base: Path | None = None) -> tuple[dict[int, float], int | None]:
    """v3.3 第 4 波（替代旧就绪度的“认可后提升”）：待认可版本 → 认可后能补上的对账缺口排序值之和（B45 紧迫度 ÷ 工时），
    另给近期可写率（%）。同一口径、同一份缺口清单，专家审核排序与补齐排序一致。"""
    eng = Engine(db, base)
    runs = _gap_runs(eng, recent_contexts(db, eng.rules))
    gaps, _ = collect_gaps(runs, eng.frameworks, eng.rules)
    today = utcnow().date()
    out: dict[int, float] = {}
    for v in versions:
        s = supply_of(v.item, v, today, eng.rules)
        out[v.id] = round(sum(g["sort"] for g in gaps if fills(s, g)), 2)
    w_ok = sum(w * r["writable"] for _, r, w, _ in runs)
    w_def = sum(w * r["defined"] for _, r, w, _ in runs)
    return out, round(100 * w_ok / w_def) if w_def else None
