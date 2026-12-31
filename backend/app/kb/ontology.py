"""五期 B54：统一本体与产品视图投影（docs/知识中心整体架构.md 3.2、3.6、12.1）。

- 本体只建一套：控制项与检查点读 knowledge/controls/v0.yaml（B19 同一份），统一控制域与主域读 domains_v1.yaml；
  每个控制项恰好一个主域（产品原域默认 + 按控制项改挂），次域只作关联提示，聚合只算主域。
- 产品视图 = 投影：products/*.yaml 的 view 写选哪些控制项和检查点（required 必填）、深度要求（tools 五类判断工具、
  practice 公司实践）、聚合权重 weight；可跨产品选；没写 view 的产品按本体 product 整组选入、不加深度。
- 三维只算一次：底数按控制项算一份（够不够的检查点 / 判断工具 / 公司实践命中，新不新、靠不靠谱 0～100），
  `heat` 对所有视图的控制项并集只调一次底数函数，各产品格子取同一份底数按视图聚合。
  底数怎么算、颜色与红色分级由 B55 做；这里只读文件、不连数据库、不建表。

六期 O4、O6（#1584，总成 v3.5 6.9、6.0 第 2 条）：
- 一个中枢、多个视角：依据视角投影到统一控制域；能力视角（capability_v0.yaml，公司自写，只引 SOC-CMM 编号）
  投影到能力项。`heat_by_view` 底数仍对所有视图的控制项并集只算一次。
- 评分锚定从判断工具（TOOLS）迁为检查点下的评分标准节点：视图写 `rubric: true`，够不够按所选检查点逐个看有无
  评分标准节点（底数 rubrics）；旧写法 tools 里的“评分锚定”按 rubric: true 读。
- 扩展点校验（6.9 第 6 条）：控制项 / 检查点的属性维度、标签只认 extensions_v1.yaml 已登记的；
  属性取值可写成 {value, confidence}（Agent 标注）：置信 ≥ATTR_CONF_MIN 直接用，低于的转知识专家抽检（attr_triage），
  不进 effective_attrs；标签可设有效期 expires，到期自动失效（active_tags）、再导入带它的控制项拒收；
  控制项标签不进可写率分子（Control 不带标签，B70 对账读不到）。控制域增删升本体大版本见 expert_signoff（#2390）。
  产品槽位 mounts 的节点须在所挂视角里存在（依据 = 中枢控制项或检查点，能力 = 能力项）。
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.core.yamlx import yaml_load

TOOLS = ("题库", "发现初判", "整改建议模板", "基准数据")   # 判断工具（4.1）；评分锚定已迁为检查点下评分标准节点（O4）
RUBRIC_LEGACY = "评分锚定"                                     # 旧写法：tools 里写它 = rubric: true
DIMS = ("enough", "fresh", "reliable")                                # 够不够、新不新、靠不靠谱
DOMAINS_FILE = Path("knowledge") / "controls" / "domains_v1.yaml"
CONTROLS_FILE = Path("knowledge") / "controls" / "v0.yaml"
CAPABILITY_FILE = Path("knowledge") / "controls" / "capability_v0.yaml"
EXTENSIONS_FILE = Path("knowledge") / "controls" / "extensions_v1.yaml"
MAX_WEIGHT = 10
ATTR_CONF_MIN = 0.8                                                  # Agent 标注取值置信 ≥0.8 直接用（6.9 第 6 条）
ATTR_VALUE_KEYS = {"value", "confidence"}
BASIS, CAPABILITY = "依据", "能力"                                   # 视角（同 controls.VIEW_KINDS）
# 控制项、检查点的基础字段；其余属性只能经 extensions_v1 登记的 attrs / tags 接入（6.9 第 6 条）
CONTROL_KEYS = {"id", "name", "product", "domain", "industries", "status", "checkpoints", "params", "applicability",
                "attrs", "tags"}
CHECKPOINT_KEYS = {"id", "objective", "methods", "attrs"}
CAP_NODE_KEYS = {"id", "name", "ref", "mounts"}                     # 许可不清只收编号：不收原文字段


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
class CapMount:
    control: str
    rel: str
    strength: int | None      # 待 SOC-CMM 许可法务答复后补（D5），空 = 等权


@dataclass(frozen=True)
class CapNode:
    id: str
    name: str
    ref: str                  # SOC-CMM 能力项编号；空 = 公司自设
    mounts: tuple[CapMount, ...]


@dataclass(frozen=True)
class Ontology:
    version: str
    domains: tuple[Domain, ...]
    controls: dict[str, Control]
    capabilities: dict[str, CapNode] = field(default_factory=dict)


@dataclass(frozen=True)
class Selected:
    id: str
    required: bool
    weight: float
    checkpoints: tuple[str, ...]
    tools: tuple[str, ...]
    practice: bool
    rubric: bool = False      # 要求所选检查点下有评分标准节点（O4）


@dataclass(frozen=True)
class View:
    product: str
    controls: tuple[Selected, ...]


def _read(path: Path) -> dict[str, Any]:
    return yaml_load(path.read_text(encoding="utf-8")) or {}


def _read_opt(path: Path) -> dict[str, Any]:
    return _read(path) if path.is_file() else {}


def parse_capabilities(doc: Mapping[str, Any], onto: Ontology, problems: list[str]) -> dict[str, CapNode]:
    """能力视角目录（O6）：节点编号唯一、只挂中枢已有控制项，关系沿用 RELATIONS，强度空或 1～10，
    名称不得有资质结论用语；许可不清只收编号，不收原文字段。"""
    from .controls import FORBIDDEN, RELATIONS

    out: dict[str, CapNode] = {}
    for n in doc.get("nodes") or []:
        nid = str((n or {}).get("id", ""))
        where = f"能力视角 {nid or '?'}"
        if not nid.startswith("CAP.") or not str(n.get("name") or "").strip():
            problems.append(f"{where}：编号须以 CAP. 开头且有名称")
            continue
        if nid in out:
            problems.append(f"{where}：编号重复")
            continue
        extra = set(n) - CAP_NODE_KEYS
        if extra:
            problems.append(f"{where}：未登记字段 {sorted(extra)}（许可不清只收编号，不收 text 等原文）")
        name = str(n["name"])
        hit = next((w for w in FORBIDDEN if w in name), None)
        if hit:
            problems.append(f"{where}：名称出现资质结论性用语“{hit}”")
        mounts: list[CapMount] = []
        for m in n.get("mounts") or []:
            ctl, rel, st = str(m.get("control", "")), m.get("rel"), m.get("strength")
            if ctl not in onto.controls:
                problems.append(f"{where}：挂载的控制项 {ctl} 不在本体里")
            elif rel not in RELATIONS:
                problems.append(f"{where} → {ctl}：关系 {rel!r} 须为 {'/'.join(RELATIONS)}")
            elif st is not None and (isinstance(st, bool) or not isinstance(st, int) or not 1 <= st <= 10):
                problems.append(f"{where} → {ctl}：强度须为空或 1～10 的整数")
            else:
                mounts.append(CapMount(ctl, str(rel), st))
        if not mounts:
            problems.append(f"{where}：没有可用的挂载")
        out[nid] = CapNode(nid, name, str(n.get("ref") or ""), tuple(mounts))
    return out


def _attr_parts(v: Any) -> tuple[Any, Any]:
    """属性取值：人写的直接是取值；Agent 标注写成 {value, confidence}。返回（取值，置信；人写为 None）。"""
    if isinstance(v, dict):
        return v.get("value"), v.get("confidence")
    return v, None


# 角色型维度（#2445）：取值是受访角色名，不限枚举——role 单值、roles 列表
ROLE_KINDS = {"role": "一个非空角色名", "roles": "非空角色名列表"}


def _role_ok(v: Any, kind: str) -> bool:
    def one(x: Any) -> bool:
        return isinstance(x, str) and bool(x.strip())
    return one(v) if kind == "role" else isinstance(v, list) and bool(v) and all(map(one, v))


def _attrs_ok(where: str, attrs: Any, dims: Mapping[str, Any], problems: list[str]) -> None:
    if not isinstance(attrs, dict):
        problems.append(f"{where}：attrs 应为对象")
        return
    for k, raw in attrs.items():
        spec = dims.get(k)
        v, conf = _attr_parts(raw)
        if not isinstance(spec, dict):
            problems.append(f"{where}：属性维度 {k} 未登记（knowledge/controls/extensions_v1.yaml）")
        elif isinstance(raw, dict) and (set(raw) - ATTR_VALUE_KEYS or "confidence" not in raw):
            problems.append(f"{where}：属性 {k} 的 Agent 标注只写 value 和 confidence")
        elif spec.get("kind") in ROLE_KINDS:
            if not _role_ok(v, spec["kind"]):
                problems.append(f"{where}：属性 {k} 应为{ROLE_KINDS[spec['kind']]}")
            elif conf is not None and (not _num(conf) or not 0 <= conf <= 1):
                problems.append(f"{where}：属性 {k} 的置信应为 0～1 之间的数")
        elif v not in (spec.get("values") or []):
            problems.append(f"{where}：属性 {k} 的取值 {v!r} 不在登记取值 {spec.get('values')} 里")
        elif conf is not None and (not _num(conf) or not 0 <= conf <= 1):
            problems.append(f"{where}：属性 {k} 的置信应为 0～1 之间的数")


def effective_attrs(attrs: Mapping[str, Any]) -> dict[str, Any]:
    """直接可用的属性取值：人写的，或 Agent 标注置信 ≥ATTR_CONF_MIN 的；低于的等知识专家抽检，不用。"""
    out: dict[str, Any] = {}
    for k, raw in attrs.items():
        v, conf = _attr_parts(raw)
        if conf is None or (_num(conf) and conf >= ATTR_CONF_MIN):
            out[k] = v
    return out


def attr_triage(catalog: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Agent 标注的属性取值分流：use = 置信 ≥ATTR_CONF_MIN 直接用；sample = 低于的转知识专家抽检。人写的不进分流。"""
    out: dict[str, list[dict[str, Any]]] = {"use": [], "sample": []}

    def one(where: str, attrs: Any) -> None:
        for k, raw in (attrs or {}).items() if isinstance(attrs, dict) else ():
            v, conf = _attr_parts(raw)
            if conf is None or not _num(conf):
                continue
            out["use" if conf >= ATTR_CONF_MIN else "sample"].append(
                {"node": where, "dim": k, "value": v, "confidence": conf})

    for c in catalog.get("controls") or []:
        cid = str(c.get("id", "?"))
        one(cid, c.get("attrs"))
        for cp in c.get("checkpoints") or []:
            one(f"{cid}.{cp.get('id', '?')}", cp.get("attrs"))
    return out


def _expires(spec: Any) -> date | None | str:
    """标签有效期：没写为 None；写错返回原值字符串（由调用方报错）。"""
    raw = spec.get("expires") if isinstance(spec, dict) else None
    if raw is None:
        return None
    if isinstance(raw, date):
        return raw
    try:
        return date.fromisoformat(str(raw))
    except ValueError:
        return str(raw)


def active_tags(tags: Any, ext: Mapping[str, Any], today: date | None = None) -> list[str]:
    """生效的标签：已登记且没过有效期（到期当天仍有效，次日起自动失效）。"""
    reg = ext.get("tags") or {}
    day = today or date.today()
    out = []
    for t in tags or []:
        if t not in reg:
            continue
        exp = _expires(reg[t])
        if exp is None or (isinstance(exp, date) and exp >= day):
            out.append(t)
    return out


def check_extensions(catalog: Mapping[str, Any], ext: Mapping[str, Any], problems: list[str],
                     today: date | None = None) -> None:
    """6.9 第 6 条：控制项、检查点只认基础字段与已登记的属性维度、标签；过了有效期的标签导入拒收。"""
    dims = ext.get("dimensions") or {}
    tags = ext.get("tags") or {}
    day = today or date.today()
    for t, spec in tags.items():
        if isinstance(_expires(spec), str):
            problems.append(f"标签 {t} 的有效期 expires 应为 YYYY-MM-DD（knowledge/controls/extensions_v1.yaml）")
    for c in catalog.get("controls") or []:
        cid = str(c.get("id", "?"))
        extra = set(c) - CONTROL_KEYS
        if extra:
            problems.append(f"{cid}：未登记的属性 {sorted(extra)}，新维度走 attrs 并先登记")
        if "attrs" in c:
            _attrs_ok(cid, c["attrs"], dims, problems)
        bad_tags = [t for t in c.get("tags") or [] if t not in tags]
        if bad_tags:
            problems.append(f"{cid}：标签 {bad_tags} 未登记，导入拒收")
        expired = [t for t in c.get("tags") or [] if t in tags and t not in active_tags([t], ext, day)]
        if expired:
            problems.append(f"{cid}：标签 {expired} 已过有效期，导入拒收（到期自动失效，续期须知识专家重新认可定义）")
        for cp in c.get("checkpoints") or []:
            where = f"{cid}.{cp.get('id', '?')}"
            extra = set(cp) - CHECKPOINT_KEYS
            if extra:
                problems.append(f"{where}：未登记的属性 {sorted(extra)}")
            if "attrs" in cp:
                _attrs_ok(where, cp["attrs"], dims, problems)


def _node_ok(onto: Ontology, view: str, node: str) -> bool:
    if view == CAPABILITY:
        return node in onto.capabilities
    if node in onto.controls:
        return True
    cid, _, cp = node.rpartition(".")
    return cid in onto.controls and cp in onto.controls[cid].checkpoints


def check_mounts(product: str, raw: Mapping[str, Any], onto: Ontology, problems: list[str]) -> None:
    """O5/O6：产品槽位 mounts 的节点须在所挂视角里存在（格式由 products.config 校验）。"""
    for d in raw.get("deliverables") or []:
        for s in (d or {}).get("slots") or []:
            for m in (s or {}).get("mounts") or []:
                if not isinstance(m, dict):
                    continue
                view, node = str(m.get("view", "")), str(m.get("node", ""))
                if view in (BASIS, CAPABILITY) and not _node_ok(onto, view, node):
                    problems.append(f"{product} 槽位 {s.get('id')}：{view}视角没有节点 {node}")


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
    catalog = _read(base / CONTROLS_FILE)
    hub = _build(_read(base / DOMAINS_FILE), catalog, problems)
    check_extensions(catalog, _read_opt(base / EXTENSIONS_FILE), problems)
    caps = parse_capabilities(_read_opt(base / CAPABILITY_FILE), hub, problems)
    return Ontology(hub.version, hub.domains, hub.controls, caps), tuple(problems)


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
    rubric = raw.get("rubric", False)
    if isinstance(tools, list) and RUBRIC_LEGACY in tools:     # 旧写法兼容：评分锚定 = 要评分标准节点
        tools, rubric = [t for t in tools if t != RUBRIC_LEGACY], True
    bad = len(problems)
    if not isinstance(required, bool) or not isinstance(practice, bool) or not isinstance(rubric, bool):
        problems.append(f"{where}：{cid} 的 required、practice、rubric 应为 true 或 false")
    if not _num(weight) or not 0 < weight <= MAX_WEIGHT:
        problems.append(f"{where}：{cid} 的 weight 应为 0～{MAX_WEIGHT} 之间的正数")
    if not isinstance(cps, list) or set(map(str, cps)) - set(ctl.checkpoints):
        problems.append(f"{where}：{cid} 的 checkpoints {cps!r} 不在本体检查点 {list(ctl.checkpoints)} 里")
    if not isinstance(tools, list) or set(tools) - set(TOOLS):
        problems.append(f"{where}：{cid} 的 tools {tools!r} 只能取 {'/'.join(TOOLS)}")
    if len(problems) != bad:
        return None
    return Selected(cid, required, float(weight), tuple(map(str, cps)), tuple(tools), practice, rubric)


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
        check_mounts(prod.code, prod.raw, onto, out)
    return out


def _enough(sel: Selected, base: Mapping[str, Any]) -> float:
    """所选检查点、要求的判断工具、要求的公司实践都当必填检查点计入（4.1），命中数 ÷ 应有数 × 100。
    要求评分标准（rubric）时，所选检查点逐个看有无评分标准节点（底数 rubrics: {检查点: 有无}），各计一个应有。"""
    hits_cp = base.get("checkpoints") or {}
    have = set(base.get("tools") or [])
    hits = sum(bool(hits_cp.get(cp)) for cp in sel.checkpoints) + sum(t in have for t in sel.tools)
    need = len(sel.checkpoints) + len(sel.tools)
    if sel.rubric:
        rub = base.get("rubrics") or {}
        need += len(sel.checkpoints)
        hits += sum(bool(rub.get(cp)) for cp in sel.checkpoints)
    if sel.practice:
        need += 1
        hits += bool(base.get("practice"))
    return 100.0 * hits / need if need else 0.0


def _vals(sel: Selected, b: Mapping[str, Any] | None) -> dict[str, float]:
    if not b:
        return dict.fromkeys(DIMS, 0.0)
    return {"enough": _enough(sel, b), "fresh": float(b.get("fresh") or 0), "reliable": float(b.get("reliable") or 0)}


def _aggregate(acc: Mapping[str, list[tuple[Selected, dict[str, float], float]]]) -> dict[str, dict[str, Any]]:
    """各格：各维按权重加权平均，最差维定 score；必填且够不够为 0 的列进 required_missing。"""
    out: dict[str, dict[str, Any]] = {}
    for key, rows in acc.items():
        w = sum(wt for _, _, wt in rows)
        dims = {d: round(sum(v[d] * wt for _, v, wt in rows) / w, 2) for d in DIMS}
        worst = min(DIMS, key=lambda d: dims[d])
        out[key] = {**dims, "worst": worst, "score": dims[worst], "controls": len(rows),
                    "required_missing": sorted(s.id for s, v, _ in rows if s.required and v["enough"] == 0)}
    return out


def project(view: View, base: Mapping[str, Mapping[str, Any]], onto: Ontology) -> dict[str, dict[str, Any]]:
    """依据视角：把控制项底数按视图投影到统一控制域，只算主域。没有底数的控制项三维都按 0 计。"""
    acc: dict[str, list[tuple[Selected, dict[str, float], float]]] = {}
    for sel in view.controls:
        acc.setdefault(onto.controls[sel.id].domain_key, []).append((sel, _vals(sel, base.get(sel.id)), sel.weight))
    return _aggregate(acc)


def project_capability(view: View, base: Mapping[str, Mapping[str, Any]], onto: Ontology) -> dict[str, dict[str, Any]]:
    """能力视角（O4/O6）：同一份底数投影到能力项；能力项只算视图选中的控制项，权重 = 视图权重 × 映射强度
    （强度待法务前为空，按 1 计）。视图里没挂到任何能力项的控制项不出格子。"""
    picked = {s.id: s for s in view.controls}
    acc: dict[str, list[tuple[Selected, dict[str, float], float]]] = {}
    for node in onto.capabilities.values():
        for m in node.mounts:
            sel = picked.get(m.control)
            if sel is not None:
                acc.setdefault(node.id, []).append((sel, _vals(sel, base.get(sel.id)), sel.weight * (m.strength or 1)))
    return _aggregate(acc)


def heat(views: Mapping[str, View], base_fn: Callable[[set[str]], Mapping[str, Mapping[str, Any]]],
         onto: Ontology) -> dict[str, dict[str, dict[str, Any]]]:
    """产品 × 统一控制域：底数对所有视图的控制项并集只算一次，各产品共用同一份。"""
    ids = {s.id for v in views.values() for s in v.controls}
    base = base_fn(ids)
    return {code: project(v, base, onto) for code, v in views.items()}


def heat_by_view(views: Mapping[str, View], kinds: Mapping[str, str],
                 base_fn: Callable[[set[str]], Mapping[str, Mapping[str, Any]]],
                 onto: Ontology) -> dict[str, dict[str, Any]]:
    """6.9 第 3 条：按产品所选视角展开（kinds = 产品 → view_kind，缺省依据）；底数对并集只算一次，视角是投影。"""
    ids = {s.id for v in views.values() for s in v.controls}
    base = base_fn(ids)
    out: dict[str, dict[str, Any]] = {}
    for code, v in views.items():
        kind = CAPABILITY if kinds.get(code) == CAPABILITY else BASIS
        cells = project_capability(v, base, onto) if kind == CAPABILITY else project(v, base, onto)
        out[code] = {"view_kind": kind, "cells": cells}
    return out
