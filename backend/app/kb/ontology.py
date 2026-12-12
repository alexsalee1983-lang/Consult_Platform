"""五期 B54：统一本体与产品视图投影（docs/知识中心整体架构.md 3.2、3.6、12.1）。

- 本体只建一套：控制项与检查点读 knowledge/controls/v0.yaml（B19 同一份），统一控制域与主域读 domains_v1.yaml；
  每个控制项恰好一个主域（产品原域默认 + 按控制项改挂），次域只作关联提示，聚合只算主域。
- 产品视图 = 投影：products/*.yaml 的 view 写选哪些控制项和检查点（required 必填）、深度要求（tools 五类判断工具、
  practice 公司实践）、聚合权重 weight；可跨产品选；没写 view 的产品按本体 product 整组选入、不加深度。
- 三维只算一次：底数按控制项算一份（够不够的检查点 / 判断工具 / 公司实践命中，新不新、靠不靠谱 0～100），
  `heat` 对所有视图的控制项并集只调一次底数函数，各产品格子取同一份底数按视图聚合。
  底数怎么算、颜色与红色分级由 B55 做；这里只读文件、不连数据库、不建表。
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.core.yamlx import yaml_load

TOOLS = ("题库", "评分锚定", "发现初判", "整改建议模板", "基准数据")   # 五类判断工具（4.1）
DIMS = ("enough", "fresh", "reliable")                                # 够不够、新不新、靠不靠谱
DOMAINS_FILE = Path("knowledge") / "controls" / "domains_v1.yaml"
CONTROLS_FILE = Path("knowledge") / "controls" / "v0.yaml"
MAX_WEIGHT = 10


@dataclass(frozen=True)
class Domain:
    key: str
    name: str


@dataclass(frozen=True)
class Control:
    id: str
    product: str
    domain_key: str
    secondary: tuple[str, ...]
    checkpoints: tuple[str, ...]


@dataclass(frozen=True)
class Ontology:
    version: str
    domains: tuple[Domain, ...]
    controls: dict[str, Control]


@dataclass(frozen=True)
class Selected:
    id: str
    required: bool
    weight: float
    checkpoints: tuple[str, ...]
    tools: tuple[str, ...]
    practice: bool


@dataclass(frozen=True)
class View:
    product: str
    controls: tuple[Selected, ...]


def _read(path: Path) -> dict[str, Any]:
    return yaml_load(path.read_text(encoding="utf-8")) or {}


def _build(domains_doc: Mapping[str, Any], catalog: Mapping[str, Any], problems: list[str]) -> Ontology:
    domains = tuple(Domain(str(d.get("key", "")), str(d.get("name", ""))) for d in domains_doc.get("domains") or [])
    keys = {d.key for d in domains}
    if len(domains) != 12 or len(keys) != 12:
        problems.append(f"统一控制域应为 12 个且 key 不重复，现为 {len(domains)} 个")
    defaults: Mapping[str, Mapping[str, str]] = domains_doc.get("from_product_domains") or {}
    overrides: Mapping[str, str] = domains_doc.get("overrides") or {}
    secondary: Mapping[str, list[str]] = domains_doc.get("secondary") or {}
    controls: dict[str, Control] = {}
    for c in catalog.get("controls") or []:
        cid, product = str(c.get("id", "")), str(c.get("product", ""))
        by_domain = defaults.get(product) or {}       # "*"：该产品不论原域都挂这一域（GEN 共性项挂 GOV，#1240）
        key = overrides.get(cid) or by_domain.get(str(c.get("domain", ""))) or by_domain.get("*", "")
        if key not in keys:
            problems.append(f"{cid} 没有可用的统一主域（产品 {product} 原域 {c.get('domain')!r}）")
        sec = tuple(s for s in secondary.get(cid) or [] if s != key)
        if set(sec) - keys:
            problems.append(f"{cid} 次域未知：{sorted(set(sec) - keys)}")
        cps = tuple(str(cp.get("id")) for cp in c.get("checkpoints") or [])
        controls[cid] = Control(cid, product, key, sec, cps)
    for cid in set(overrides) | set(secondary):
        if cid not in controls:
            problems.append(f"domains_v1 写了不存在的控制项 {cid}")
    return Ontology(str(domains_doc.get("version", "")), domains, controls)


@lru_cache(maxsize=4)
def _load(base: Path) -> tuple[Ontology, tuple[str, ...]]:
    problems: list[str] = []
    onto = _build(_read(base / DOMAINS_FILE), _read(base / CONTROLS_FILE), problems)
    return onto, tuple(problems)


def load(base: Path | None = None) -> Ontology:
    from ..products.config import catalog_dir

    return _load(base or catalog_dir())[0]


def _num(v: Any) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool)


def _select(where: str, cid: str, raw: Mapping[str, Any], onto: Ontology, problems: list[str]) -> Selected | None:
    ctl = onto.controls.get(cid)
    if ctl is None:
        problems.append(f"{where}：控制项 {cid} 不在本体里")
        return None
    required, weight, practice = raw.get("required", False), raw.get("weight", 1), raw.get("practice", False)
    cps = raw.get("checkpoints") or list(ctl.checkpoints)
    tools = raw.get("tools") or []
    bad = len(problems)
    if not isinstance(required, bool) or not isinstance(practice, bool):
        problems.append(f"{where}：{cid} 的 required、practice 应为 true 或 false")
    if not _num(weight) or not 0 < weight <= MAX_WEIGHT:
        problems.append(f"{where}：{cid} 的 weight 应为 0～{MAX_WEIGHT} 之间的正数")
    if not isinstance(cps, list) or set(map(str, cps)) - set(ctl.checkpoints):
        problems.append(f"{where}：{cid} 的 checkpoints {cps!r} 不在本体检查点 {list(ctl.checkpoints)} 里")
    if not isinstance(tools, list) or set(tools) - set(TOOLS):
        problems.append(f"{where}：{cid} 的 tools {tools!r} 只能取 {'/'.join(TOOLS)}")
    if len(problems) != bad:
        return None
    return Selected(cid, required, float(weight), tuple(map(str, cps)), tuple(tools), practice)


def parse_view(product: str, raw: Any, onto: Ontology, problems: list[str]) -> View:
    """解析产品配置的 view；问题追加到 problems。没写 view 时按本体 product 整组选入。"""
    where = f"{product} view"
    if raw is None or raw == {}:
        raw = {"include": [product]}
    if not isinstance(raw, dict):
        problems.append(f"{where} 应为对象")
        return View(product, ())
    defaults = raw.get("defaults") or {}
    include = raw.get("include") or []
    entries = raw.get("controls") or []
    if not isinstance(defaults, dict) or not isinstance(include, list) or not isinstance(entries, list):
        problems.append(f"{where}：defaults 应为对象，include、controls 应为列表")
        return View(product, ())
    picked: dict[str, Mapping[str, Any]] = {}
    for code in include:
        ids = [c.id for c in onto.controls.values() if c.product == code]
        if not ids:
            problems.append(f"{where}：include 的 {code!r} 在本体里没有控制项")
        picked.update({cid: {} for cid in ids})
    for e in entries:
        if not isinstance(e, dict) or not isinstance(e.get("id"), str):
            problems.append(f"{where}：controls 每项应为带 id 的对象")
            continue
        picked[e["id"]] = {k: v for k, v in e.items() if k != "id"}
    out = [s for cid, own in picked.items()
           if (s := _select(where, cid, {**defaults, **own}, onto, problems)) is not None]
    return View(product, tuple(out))


def view_of(prod: Any, onto: Ontology | None = None) -> View:
    """产品配置（products.config.Product）的视图；配置有误时抛 ValueError。"""
    problems: list[str] = []
    v = parse_view(prod.code, prod.raw.get("view"), onto or load(), problems)
    if problems:
        raise ValueError("；".join(problems))
    return v


def validate(base: Path | None = None) -> list[str]:
    """本体与各产品视图的问题清单（空 = 通过；CI：tests/test_ontology.py）。"""
    from ..products import config

    root = base or config.catalog_dir()
    onto, problems = _load(root)
    out = list(problems)
    for prod in config.load(root).products.values():
        parse_view(prod.code, prod.raw.get("view"), onto, out)
    return out


def _enough(sel: Selected, base: Mapping[str, Any]) -> float:
    """所选检查点、要求的判断工具、要求的公司实践都当必填检查点计入（4.1），命中数 ÷ 应有数 × 100。"""
    hits_cp = base.get("checkpoints") or {}
    have = set(base.get("tools") or [])
    hits = sum(bool(hits_cp.get(cp)) for cp in sel.checkpoints) + sum(t in have for t in sel.tools)
    need = len(sel.checkpoints) + len(sel.tools)
    if sel.practice:
        need += 1
        hits += bool(base.get("practice"))
    return 100.0 * hits / need if need else 0.0


def project(view: View, base: Mapping[str, Mapping[str, Any]], onto: Ontology) -> dict[str, dict[str, Any]]:
    """把控制项底数按视图投影到统一控制域：各维按权重加权平均，最差维定 score；只算主域。
    没有底数的控制项三维都按 0 计；必填且没有底数或够不够为 0 的列进 required_missing。"""
    acc: dict[str, dict[str, Any]] = {}
    for sel in view.controls:
        key = onto.controls[sel.id].domain_key
        cell = acc.setdefault(key, {"w": 0.0, **{d: 0.0 for d in DIMS}, "controls": 0, "required_missing": []})
        b = base.get(sel.id)
        vals = {"enough": _enough(sel, b), "fresh": float(b.get("fresh") or 0),
                "reliable": float(b.get("reliable") or 0)} if b else dict.fromkeys(DIMS, 0.0)
        for d in DIMS:
            cell[d] += vals[d] * sel.weight
        cell["w"] += sel.weight
        cell["controls"] += 1
        if sel.required and vals["enough"] == 0:
            cell["required_missing"].append(sel.id)
    out: dict[str, dict[str, Any]] = {}
    for key, cell in acc.items():
        dims = {d: round(cell[d] / cell["w"], 2) for d in DIMS}
        worst = min(DIMS, key=lambda d: dims[d])
        out[key] = {**dims, "worst": worst, "score": dims[worst], "controls": cell["controls"],
                    "required_missing": sorted(cell["required_missing"])}
    return out


def heat(views: Mapping[str, View], base_fn: Callable[[set[str]], Mapping[str, Mapping[str, Any]]],
         onto: Ontology) -> dict[str, dict[str, dict[str, Any]]]:
    """产品 × 统一控制域：底数对所有视图的控制项并集只算一次，各产品共用同一份。"""
    ids = {s.id for v in views.values() for s in v.controls}
    base = base_fn(ids)
    return {code: project(v, base, onto) for code, v in views.items()}
