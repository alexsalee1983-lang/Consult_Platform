"""v4.0 验收口径（四期 F2③，总体规划第七节验收第 2、3、7 条）：一处核对，复用已有计算，不建表、不调模型、不写审计。

- 经验萃取跳过率：口径同 app/project/extraction_trigger.stats（跳过 /（已答 + 跳过），累计），高于 30% 标红。
- 格子（B53）= 产品目录 status=ready 的产品 × 已配置 status=ready 的行业（行业配置限定了产品的只配那些产品）；
  配置读不出来时退回 SOC、IRE × 银行、电力四格。下文“四格”即这些格子。
- 四格分列：
  - 编造条款号：窗内签署交付件按项目归格（产品取立项配置，没有配置按服务名开头；行业取项目行业，城商行、银行/金融、电网等别名先归一），
    对比评测的编造条号不分格，只在总数里（indicators.compute 的 fabricated_clauses）。
  - 自动发布率：窗内发布的知识版本，条目产品是该格产品或 GEN、行业含该格行业或“通用”（或未填）就算进该格；
    通用条目会同时算进多格，所以四格的发布数相加可以大于总数。
- 四格可写率（v3.3 第 4 波起，旧章节就绪度已下线）：每格按 B70 对账（app/kb/reconcile.py，产品 × 行业 × 中国大陆）的
  章节可写率；产品没有槽位需求的格显示“需求未定义”。目标读 KB_WRITABLE_TARGETS（如 "SOC·银行=0.7,IRE·电力=0.6"，格名也可写 SOC-银行），认所有已配置格子，没配的格显示“未校准”。
"""
from __future__ import annotations

from datetime import datetime
from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..models import KbItem, KbVersion, Project, ProjectConfig
from . import indicators

PRODUCTS = ("SOC", "IRE")          # 配置读不出来时的退回格子
INDUSTRIES = ("银行", "电力")
OTHER = "其他"
GENERAL_PRODUCT, GENERAL_INDUSTRY = "GEN", "通用"
SKIP_THRESHOLD = 0.3


def _catalog() -> Any:
    from ..products import config

    try:
        return config.catalog()
    except Exception:                        # noqa: BLE001  配置读不出来时指标仍可用，退回四格
        return None


def _ready_industries(cat: Any) -> list[Any]:
    return sorted((i for i in cat.industries.values() if i.status == "ready"), key=lambda i: i.code)


def grid_rows() -> list[dict[str, str]]:
    cat = _catalog()
    rows: list[dict[str, str]] = []
    if cat is not None:
        inds = _ready_industries(cat)
        for p in sorted((p for p in cat.products.values() if p.status == "ready"), key=lambda p: p.code):
            rows += [{"key": f"{p.code}·{i.name}", "product": p.code, "industry": i.name}
                     for i in inds if not i.products or p.code in i.products]
    return rows or [{"key": f"{p}·{i}", "product": p, "industry": i} for p in PRODUCTS for i in INDUSTRIES]


def grid_keys() -> set[str]:
    return {g["key"] for g in grid_rows()}


_PRODUCTS = "indicators_v4_products"


def _product_of(db: Session, project: Project) -> str:
    # #1652：同一请求逐项目调用（指标、自动化账本），一次取齐全部项目的产品代号放进会话，免 N+1
    cache = db.info.get(_PRODUCTS)
    if cache is None:
        cache = db.info[_PRODUCTS] = dict(db.execute(select(ProjectConfig.project_id, ProjectConfig.product)).tuples().all())
    cfg = cache.get(project.id)
    if project.id not in cache:
        cfg = db.scalar(select(ProjectConfig.product).where(ProjectConfig.project_id == project.id))
    if cfg:
        return str(cfg).upper()
    head = (project.service or "").strip().split(" ")[0].upper()
    return head if head in {g["product"] for g in grid_rows()} else ""


def _industry_of(raw: str | None) -> str:
    """项目行业是自由填写的（试用机见过“城商行”“银行/金融”“电网”），归到四格的两个行业；其余原样返回。"""
    s = (raw or "").strip()
    cat = _catalog()
    for ind in _ready_industries(cat) if cat is not None else []:
        if s == ind.name or s in ind.aliases or any(x.strip() in ind.aliases for x in s.split("/")):
            return str(ind.name)
    if "银行" in s or s in ("城商行", "农商行", "金融"):
        return "银行"
    if "电力" in s or "电网" in s:
        return "电力"
    return s


def grid_of(db: Session, project: Project) -> str:
    key = f"{_product_of(db, project)}·{_industry_of(project.industry)}"
    return key if key in grid_keys() else OTHER


def item_applies(product: str, industries: list[str] | None, grid: str) -> bool:
    gp, gi = grid.split("·")
    inds = list(industries or [])
    return product in (gp, GENERAL_PRODUCT) and (not inds or gi in inds or GENERAL_INDUSTRY in inds)


def by_grid(db: Session, start: datetime, end: datetime, project_ids: list[int] | None = None) -> list[dict[str, Any]]:
    """四格各一行：签署数、编造条款号（交付件）、发布数、自动发布数、自动发布率。"""
    rows = {g["key"]: {**g, "signed": 0, "fabricated_clauses": 0, "published": 0, "auto": 0} for g in grid_rows()}
    projects: dict[int, str] = {}
    for s in indicators.signed(db, start, end, project_ids):
        if s.project_id not in projects:
            p = db.get(Project, s.project_id)
            projects[s.project_id] = grid_of(db, p) if p else OTHER
        g = projects[s.project_id]
        if g in rows:
            rows[g]["signed"] += 1
            rows[g]["fabricated_clauses"] += s.fabricated
    for item_product, inds, auto_review in db.execute(
            select(KbItem.product, KbItem.industries, KbVersion.auto_review).join(KbItem, KbItem.id == KbVersion.item_id)
            .where(KbVersion.published_at >= start, KbVersion.published_at < end)).all():
        for g, r in rows.items():
            if item_applies(item_product, inds, g):
                r["published"] += 1
                r["auto"] += auto_review in indicators.AUTO_KINDS
    for r in rows.values():
        r["auto_publish_rate"] = round(r["auto"] / r["published"], 4) if r["published"] else None
    return list(rows.values())


def skip_status(counts: dict) -> dict[str, Any]:
    done = int(counts.get("answered", 0)) + int(counts.get("skipped", 0))
    value = round(int(counts.get("skipped", 0)) / done, 4) if done else None
    return {"label": "经验萃取跳过率", "value": value, "threshold": SKIP_THRESHOLD,
            "answered": int(counts.get("answered", 0)), "skipped": int(counts.get("skipped", 0)),
            "status": "na" if value is None else ("breach" if value > SKIP_THRESHOLD else "ok"),
            "note": "" if done else "还没有已答或跳过的萃取题"}


def targets() -> dict[str, float]:
    out: dict[str, float] = {}
    keys = grid_keys()
    for part in (get_settings().kb_writable_targets or "").split(","):
        key, _, val = part.strip().partition("=")
        prod, _, ind = key.strip().replace("-", "·").partition("·")
        key = f"{prod.strip().upper()}·{ind.strip()}"
        try:
            num = float(val)
        except ValueError:
            continue
        if key in keys and 0 <= num <= 1:
            out[key] = num
    return out


def grid_rates(db: Session) -> dict[str, tuple[float | None, int]]:
    """每格（产品 × 行业，地域按中国大陆）的 B70 对账可写率（0～1）与已定义章节数；产品没有槽位需求的格不出。"""
    from ..kb import reconcile

    eng = reconcile.Engine(db)
    out: dict[str, tuple[float | None, int]] = {}
    for g in grid_rows():
        if g["product"] in eng.demands:
            r = eng.run(g["product"], g["industry"], "CN")
            out[g["key"]] = (None if r["rate"] is None else round(r["rate"] / 100, 4), int(r["defined"]))
    return out


def writable_grids(rates: Mapping[str, tuple[float | None, int]]) -> list[dict[str, Any]]:
    """四格可写率与目标（v3.3 第 4 波起取 B70 对账，旧章节就绪度已下线）；rates 取 grid_rates()。"""
    goal = targets()
    out = []
    for g in grid_rows():
        value, chapters = rates.get(g["key"], (None, 0))
        target = goal.get(g["key"])
        if value is None:
            status, label = "na", "未定义"
        elif target is None:
            status, label = "uncalibrated", "未校准"
        else:
            status, label = ("ok", "达标") if value >= target else ("below", "未达标")
        out.append({**g, "chapters": chapters, "rate": value, "target": target,
                    "gap": round(value - target, 4) if value is not None and target is not None else None,
                    "status": status, "label": label})
    return out


def summary(db: Session, start: datetime, end: datetime, project_ids: list[int] | None = None) -> dict[str, Any]:
    from ..project import extraction_trigger

    return {"extraction_skip": skip_status(extraction_trigger.stats(db)),
            "grids": by_grid(db, start, end, project_ids),
            "writable_grids": writable_grids(grid_rates(db))}


def render(rep: dict[str, Any]) -> str:
    """CLI indicators --v4 的一页汇总（只有数字）。"""
    def pct(v: float | None) -> str:
        return "—" if v is None else f"{v * 100:.1f}%"
    s = rep["extraction_skip"]
    lines = [f"经验萃取跳过率：{pct(s['value'])}（已答 {s['answered']}、跳过 {s['skipped']}，阈值 30%）"
             + ("  ← 超阈值" if s["status"] == "breach" else ""),
             "", "四格            签署  编造条款号  发布  自动  自动发布率"]
    for r in rep["grids"]:
        lines.append(f"{r['key']:<10}  {r['signed']:>5}  {r['fabricated_clauses']:>9}  {r['published']:>4}  "
                     f"{r['auto']:>4}  {pct(r['auto_publish_rate']):>8}")
    lines += ["", "四格            章节  可写率   目标     差距     状态"]
    for r in rep["writable_grids"]:
        gap = "—" if r["gap"] is None else f"{r['gap'] * 100:+.1f}%"
        lines.append(f"{r['key']:<10}  {r['chapters']:>4}  {pct(r['rate']):>7}  {pct(r['target']):>7}  {gap:>7}  "
                     f"{r['label']}")
    return "\n".join(lines)
