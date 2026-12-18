"""服务产品、模块与行业包配置：读取和校验（二期 A1，格式见 docs/接口约定.md 第二、三节；行业包三期，第九节）。

配置放在仓库根目录的 products/*.yaml、modules/*.yaml、industries/*.yaml（镜像内 /srv/...），与 Agent md 一样版本化，
改配置走 PR、负责人审批（决策记录 2026-11-14）。本模块只读文件、不连数据库；立项快照（A3）和交付链（A4）在此之上。

规则：
1. 校验只报问题清单，不抛到一半；`validate()` 返回空列表才算通过（CI：tests/test_product_config.py）。
2. 门禁规则只能从 GATE_KINDS 里选类型、填参数，配置里不能写代码。
3. 提示词模板只允许 TEMPLATE_VARS 里的变量，平台固定的输出规则、严格保护规则、资质边界说明不进配置。
4. 配置里的文字都要过机密级检测（`guard.check`）：配置进仓库，不得含口令、IP 等机密级内容，也不写客户信息。
5. 配置版本 = 解析后内容规范化 JSON 的 sha256 前 12 位（改注释、空行不改版本）。
"""
from __future__ import annotations

import copy
import functools
import hashlib
import json
import re
import string
import threading
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import yaml

from app.core.yamlx import yaml_load

from ..core.config import get_settings
from ..kb import meta
from ..services import guard

PRODUCT_CODE = re.compile(r"^[A-Z]{2,6}$")
MODULE_CODE = re.compile(r"^[A-Z0-9][A-Z0-9-]{1,7}$")
DELIVERABLE_CODE = re.compile(r"^D([1-9][0-9]?)$")
STEP_KEY = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
GATE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
STATUSES = ("ready", "draft")
EXPERT_REVIEWS = ("pending", "done")   # 专家复核：pending 公开方法版待专家复核（缺省），done 已复核（决策记录 2026-11-18）
STAGES = tuple(s for s in meta.STAGES if s != "通用")
LEVELS = ("blocking", "major")
TEMPLATE_VARS = frozenset({"product_name", "domains", "frameworks", "basis", "number", "modules",
                           "module_instructions"})
GATE_KINDS = ("coverage", "required_sections", "forbidden_terms", "min_sources")
RULES_DIR = "rules"
INDUSTRY_CODE = re.compile(r"^[A-Z][A-Z0-9]{1,7}$")
INDUSTRY_LEVELS = ("L0", "L1", "L2", "L3")   # 4A v4.0 §2.4：L0 依据 → L1 题与术语 → L2 判断规则与黄金样例 → L3 行业基准


@dataclass(frozen=True)
class Deliverable:
    code: str
    title: str
    stage: str
    client_facing: bool
    outline: tuple[str, ...] = ()
    review_profile: str = "full"     # 审阅级（#1489）：sign 签 / review 审 / glance 看 / exempt 免；旧名 full=签、light=审
    edit: str = "doc"                # 改法（五期 A55）：doc 文稿类可改稿、标人工定稿 / tool 工具类只读，改生成依据再生成


REVIEW_PROFILES = ("full", "light", "sign", "review", "glance", "exempt")
EDIT_CLASSES = ("doc", "tool")


def parse_review_profile(v: object) -> tuple[str, str]:
    """交付件的评审档案；返回（档案，问题说明），缺省 full。"""
    if v is None or v == "":
        return "full", ""
    if v not in REVIEW_PROFILES:
        return "full", f"review_profile {v!r} 应为 {'/'.join(REVIEW_PROFILES)} 之一"
    return str(v), ""


@dataclass(frozen=True)
class Step:
    key: str
    number: int
    name: str
    agent: str
    inputs: tuple[str, ...]
    output: str                 # 空 = 产出存运行记录
    query: str
    instruction: str
    slots: tuple[dict[str, Any], ...] = ()   # 三期 A12：本步的知识槽位（parse_slots）


@dataclass(frozen=True)
class Gate:
    id: str
    kind: str
    deliverable: str            # forbidden_terms 可为空（全部交付件）
    level: str
    message: str
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Ask:
    """五期 A56“只有你知道的”：要人补的一项（inputs.ask[]）。profile=true 的进项目画像，立项与 D1 一次收齐；
    to 为 交付件编号 → 写进正文哪一章（空串 = 不限章），起草这些交付件时自动带入。"""
    key: str
    label: str
    hint: str
    required: bool
    profile: bool
    to: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Product:
    code: str
    name: str
    domain: str
    status: str
    modules: tuple[str, ...]
    deliverables: tuple[Deliverable, ...]
    domains: tuple[str, ...]
    frameworks: tuple[str, ...]
    basis: tuple[str, ...]
    chain: tuple[Step, ...]
    gates: tuple[Gate, ...]
    card_items: tuple[str, ...]
    version: str
    raw: dict[str, Any]
    # 行业依据（二期 B2 补充）：项目行业 → 依据查询要加权的标准号或法规名，例如 银行: [JR/T 0071-2020]
    industry_basis: dict[str, tuple[str, ...]] = field(default_factory=dict)
    # 成熟度初判（二期 A10）：false 时驾驶舱只给符合性条和风险矩阵，不给能力域分数（数据安全产品）
    maturity_scores: bool = True
    expert_review: str = "pending"
    asks: tuple[Ask, ...] = ()        # 五期 A56：只有你知道的（inputs.ask）
    view_kind: str = "依据"           # 六期 O5：view.view_kind，热力与可写率按哪个视角展开（PRODUCT_VIEWS）

    def deliverable(self, code: str) -> Deliverable | None:
        return next((d for d in self.deliverables if d.code == code), None)


@dataclass(frozen=True)
class Module:
    code: str
    name: str
    status: str
    products: tuple[str, ...]
    sections: dict[str, dict[str, tuple[str, ...]]]
    frameworks: tuple[str, ...]
    basis: tuple[str, ...]
    instructions: dict[str, str]
    gates: tuple[Gate, ...]
    card_items: tuple[str, ...]
    kb_tags: tuple[str, ...]
    version: str
    raw: dict[str, Any]
    expert_review: str = "pending"


@dataclass(frozen=True)
class Industry:
    """行业包（三期，4A v4.0 §2.4）：与产品、模块并列的配置维度，立项时按项目行业匹配、并入快照。"""
    code: str
    name: str
    aliases: tuple[str, ...]          # 立项时填的行业文字（精确匹配；“A/B”任一部分对上即可）
    status: str
    level: str
    products: tuple[str, ...]         # 空 = 所有产品适用
    basis: tuple[str, ...]            # 行业依据：检索加权、差距分析
    terms: tuple[str, ...]            # 术语与系统名
    roles: tuple[str, ...]            # 组织惯例：常见受访角色
    threats: tuple[str, ...]          # 威胁画像
    instructions: dict[str, str]      # 按步骤键追加的行业说明
    gates: tuple[Gate, ...]
    tier_hint: str                    # 立项提示（如“涉及生产控制区时建议严格保护”）
    version: str
    raw: dict[str, Any]
    expert_review: str = "pending"
    kb_tags: tuple[str, ...] = ()     # 检索加权标签，并入快照 kb_tags（同模块）


@dataclass
class Catalog:
    products: dict[str, Product] = field(default_factory=dict)
    modules: dict[str, Module] = field(default_factory=dict)
    industries: dict[str, Industry] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)


def catalog_dir() -> Path:
    """products/、modules/ 所在目录：配置项 catalog_dir；留空时依次找 /srv（镜像内）和仓库根目录。"""
    configured = get_settings().catalog_dir
    if configured:
        return Path(configured)
    return _default_dir()


@functools.cache
def _default_dir() -> Path:
    """#1652：没配置时的目录按进程算一次（Path.resolve 和 is_dir 每次都碰文件系统，列表接口逐项目调用）。"""
    for candidate in (Path("/srv"), Path(__file__).resolve().parents[3]):
        if (candidate / "products").is_dir():
            return candidate
    return Path("/srv")


def content_version(data: Any) -> str:
    canon = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()[:12]


# ---- 小工具：取字段并记录问题 ----

class _P:
    def __init__(self, where: str, out: list[str]):
        self.where, self.out = where, out

    def add(self, msg: str) -> None:
        self.out.append(f"{self.where}：{msg}")

    def text(self, d: dict, key: str, required: bool = True, max_len: int = 200) -> str:
        v = d.get(key)
        if v is None or v == "":
            if required:
                self.add(f"缺少 {key}")
            return ""
        if not isinstance(v, str):
            self.add(f"{key} 应为文字")
            return ""
        v = v.strip()
        if len(v) > max_len:
            self.add(f"{key} 超过 {max_len} 字")
        return v

    def texts(self, d: dict, key: str, required: bool = False) -> tuple[str, ...]:
        v = d.get(key)
        if v is None:
            if required:
                self.add(f"缺少 {key}")
            return ()
        if not isinstance(v, list) or not all(isinstance(x, str) and x.strip() for x in v):
            self.add(f"{key} 应为非空文字的列表")
            return ()
        if len(set(v)) != len(v):
            self.add(f"{key} 有重复项")
        return tuple(x.strip() for x in v)


def _template_vars(tpl: str) -> set[str] | None:
    try:
        return {f for _, f, _, _ in string.Formatter().parse(tpl) if f is not None}
    except ValueError:
        return None


def _check_template(p: _P, label: str, tpl: str) -> None:
    names = _template_vars(tpl)
    if names is None:
        p.add(f"{label} 的花括号不成对（字面花括号写成 {{{{ }}}}）")
        return
    bad = sorted(n for n in names if n not in TEMPLATE_VARS)
    if bad:
        p.add(f"{label} 用了不允许的变量：{'、'.join(bad) or '空变量 {}'}")


def _gates(p: _P, raw: Any, base: Path) -> tuple[Gate, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        p.add("gates 应为列表")
        return ()
    out, seen = [], set()
    for i, g in enumerate(raw):
        gp = _P(f"{p.where} gates[{i}]", p.out)
        if not isinstance(g, dict):
            gp.add("应为对象")
            continue
        gid = gp.text(g, "id")
        if gid and not GATE_ID.match(gid):
            gp.add(f"id {gid!r} 只能用小写字母、数字和连字符")
        if gid in seen:
            gp.add(f"id {gid} 重复")
        seen.add(gid)
        kind = gp.text(g, "kind")
        if kind and kind not in GATE_KINDS:
            gp.add(f"kind {kind!r} 不在 {'/'.join(GATE_KINDS)} 里")
        level = gp.text(g, "level")
        if level and level not in LEVELS:
            gp.add(f"level {level!r} 应为 blocking 或 major")
        message = gp.text(g, "message")
        dcode = gp.text(g, "deliverable", required=kind != "forbidden_terms")
        params: dict[str, Any] = {}
        if kind == "coverage":
            items = gp.texts(g, "items")
            fname = gp.text(g, "items_file", required=False)
            if bool(items) == bool(fname):
                gp.add("coverage 要写 items 或 items_file 其中一个")
            if fname:
                items = _items_file(gp, base, fname)
            params["items"] = list(items)
        elif kind == "required_sections":
            params["sections"] = list(gp.texts(g, "sections", required=True))
        elif kind == "forbidden_terms":
            params["terms"] = list(gp.texts(g, "terms", required=True))
        elif kind == "min_sources":
            m = g.get("min")
            if not isinstance(m, int) or isinstance(m, bool) or m < 1:
                gp.add("min_sources 的 min 应为正整数")
                m = 1
            params["min"] = m
        out.append(Gate(gid, kind, dcode, level, message, params))
    return tuple(out)


def _items_file(p: _P, base: Path, fname: str) -> tuple[str, ...]:
    rules = (base / RULES_DIR).resolve()
    path = (rules / fname).resolve()
    if rules not in path.parents:
        p.add(f"items_file 只能指向 {RULES_DIR}/ 下的文件")
        return ()
    if not path.is_file():
        p.add(f"items_file {fname} 不存在")
        return ()
    items = tuple(ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()
                  if ln.strip() and not ln.lstrip().startswith("#"))
    if not items:
        p.add(f"items_file {fname} 是空的")
    return items


def _read_yaml(path: Path, out: list[str]) -> dict | None:
    try:
        data = yaml_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        out.append(f"{path.name}：读不出来（{type(e).__name__}）")
        return None
    if not isinstance(data, dict):
        out.append(f"{path.name}：顶层应为对象")
        return None
    return data


def _strings(data: Any) -> list[str]:
    if isinstance(data, str):
        return [data]
    if isinstance(data, dict):
        return [s for v in data.values() for s in _strings(v)] + [k for k in data if isinstance(k, str)]
    if isinstance(data, list):
        return [s for v in data for s in _strings(v)]
    return []


def _guard(p: _P, data: dict) -> None:
    found: set[str] = set()
    for s in _strings(data):
        r = guard.check(s)
        if r.blocked:
            found |= {f.label for f in r.findings}
    kinds = sorted(found)
    if kinds:
        p.add(f"含机密级内容（{'、'.join(kinds)}），配置里不得出现")


def parse_product(path: Path, out: list[str], agents: set[str] | None = None) -> Product | None:
    data = _read_yaml(path, out)
    if data is None:
        return None
    p = _P(path.name, out)
    _guard(p, data)
    code = p.text(data, "code")
    if code and not PRODUCT_CODE.match(code):
        p.add(f"code {code!r} 应为 2～6 位大写字母")
    if code and path.stem != code.lower():
        p.add(f"文件名应为 {code.lower()}.yaml")
    if code == "GEN":
        p.add("GEN 是通用知识的元数据取值，不能作为产品")
    name = p.text(data, "name", max_len=64)
    domain = p.text(data, "domain")
    if domain and domain not in meta.DOMAINS:
        p.add(f"domain {domain!r} 不是知识库一级目录代号（{'/'.join(meta.DOMAINS)}）")
    status = p.text(data, "status")
    if status and status not in STATUSES:
        p.add(f"status {status!r} 应为 ready 或 draft")
    expert_review = _expert_review(p, data)
    if status == "ready" and code and code not in meta.PRODUCTS:
        p.add(f"产品 {code} 还没登记到知识元数据（app/kb/meta.py PRODUCTS，同步公共规范第 7 节），不能设为 ready")
    modules = p.texts(data, "modules")
    # 六期 O5（总成 6.9 第 2 条）：产品视图 view 里写 view_kind 选展开视角，缺省依据视角；view 其余键由 kb/ontology 校验
    view_raw = data.get("view")
    view_kind = view_raw.get("view_kind", "依据") if isinstance(view_raw, dict) else "依据"
    if view_kind not in PRODUCT_VIEWS:
        p.add(f"view.view_kind {view_kind!r} 应为 {'/'.join(PRODUCT_VIEWS)}")

    deliverables: list[Deliverable] = []
    raw_d = data.get("deliverables")
    if not isinstance(raw_d, list) or not raw_d:
        p.add("deliverables 应为非空列表")
        raw_d = []
    for i, d in enumerate(raw_d):
        dp = _P(f"{path.name} deliverables[{i}]", out)
        if not isinstance(d, dict):
            dp.add("应为对象")
            continue
        dcode = dp.text(d, "code")
        m = DELIVERABLE_CODE.match(dcode) if dcode else None
        if dcode and (not m or int(m.group(1)) != i + 1):
            dp.add(f"编号应为 D{i + 1}（从 D1 起连续）")
        title = dp.text(d, "title", max_len=128)
        stage = dp.text(d, "stage", required=status == "ready")
        if stage and stage not in STAGES:
            dp.add(f"stage {stage!r} 应为 {'/'.join(STAGES)} 之一")
        cf = d.get("client_facing")
        if not isinstance(cf, bool):
            dp.add("client_facing 应为 true 或 false")
            cf = True
        outline = dp.texts(d, "outline")
        if any(len(t) > 60 for t in outline):
            dp.add("outline 的章节标题不超过 60 字")
        profile, why = parse_review_profile(d.get("review_profile"))
        if why:
            dp.add(why)
        edit = d.get("edit") or "doc"
        if edit not in EDIT_CLASSES:
            dp.add(f"edit {edit!r} 应为 {'/'.join(EDIT_CLASSES)} 之一")
            edit = "doc"
        deliverables.append(Deliverable(dcode, title, stage, cf, outline, profile, str(edit)))
    dcodes = {d.code for d in deliverables}

    base_raw = data.get("baseline") or {}
    if not isinstance(base_raw, dict):
        p.add("baseline 应为对象")
        base_raw = {}
    bp = _P(f"{path.name} baseline", out)
    domains = bp.texts(base_raw, "domains", required=status == "ready")
    frameworks = bp.texts(base_raw, "frameworks")
    basis = bp.texts(base_raw, "basis")
    maturity_scores = base_raw.get("maturity_scores", True)
    if not isinstance(maturity_scores, bool):
        bp.add("maturity_scores 应为 true 或 false")
        maturity_scores = True
    industry_basis: dict[str, tuple[str, ...]] = {}
    ib_raw = base_raw.get("industry_basis") or {}
    if not isinstance(ib_raw, dict):
        bp.add("industry_basis 应为对象（行业 → 依据列表）")
        ib_raw = {}
    for ind, refs in ib_raw.items():
        if not isinstance(ind, str) or not ind.strip() or len(ind.strip()) > 32:
            bp.add(f"industry_basis 的行业 {ind!r} 应为不超过 32 字的文字（同立项时填的行业）")
            continue
        if not isinstance(refs, list) or not refs:
            bp.add(f"industry_basis 的行业 {ind} 应对应非空的依据列表")
            continue
        got = _P(f"{path.name} baseline industry_basis {ind}", out).texts({"basis": refs}, "basis", required=True)
        if got:
            industry_basis[ind.strip()] = got

    chain: list[Step] = []
    raw_c = data.get("chain")
    if raw_c is None:
        raw_c = []
    if not isinstance(raw_c, list):
        p.add("chain 应为列表")
        raw_c = []
    if status == "ready" and not raw_c:
        p.add("ready 的产品至少要有一个交付链步骤")
    keys: list[str] = []
    for i, s in enumerate(raw_c):
        sp = _P(f"{path.name} chain[{i}]", out)
        if not isinstance(s, dict):
            sp.add("应为对象")
            continue
        key = sp.text(s, "key")
        if key and not STEP_KEY.match(key):
            sp.add(f"key {key!r} 只能用小写字母、数字和下划线，字母开头")
        if key in keys:
            sp.add(f"key {key} 重复")
        number = s.get("number")
        if not isinstance(number, int) or isinstance(number, bool) or not 1 <= number <= 20:
            sp.add("number 应为 1～20 的整数")
            number = 0
        sname = sp.text(s, "name", max_len=40)
        agent = sp.text(s, "agent")
        if agent and agents is not None and agent not in agents:
            sp.add(f"agent {agent} 没有对应的 agents/roles/{agent}.md")
        inputs = sp.texts(s, "inputs", required=True)
        for inp in inputs:
            if inp == "evidence" or inp in dcodes:
                continue
            if inp.startswith("run:") and inp[4:] in keys:
                continue
            sp.add(f"inputs 里的 {inp!r} 应为 evidence、本产品的交付件编号或前面步骤的 run:<key>")
        output = s.get("output") or ""
        if not isinstance(output, str) or (output and output not in dcodes):
            sp.add(f"output {output!r} 不是本产品的交付件编号")
            output = ""
        query = sp.text(s, "query", max_len=200)
        instruction = sp.text(s, "instruction", max_len=4000)
        _check_template(sp, "query", query)
        _check_template(sp, "instruction", instruction)
        slots = parse_slots(sp, s.get("slots"))
        keys.append(key)
        chain.append(Step(key, number, sname, agent, inputs, output, query, instruction, slots))
    numbers = [s.number for s in chain]
    if numbers != sorted(numbers):
        p.add("chain 的 number 应按顺序递增")

    gates = _gates(_P(path.name, out), data.get("gates"), path.parent)
    for g in gates:
        if g.deliverable and g.deliverable not in dcodes:
            out.append(f"{path.name} gates {g.id}：deliverable {g.deliverable} 不是本产品的交付件编号")
    strict = data.get("strict") or {}
    if not isinstance(strict, dict):
        p.add("strict 应为对象")
        strict = {}
    card_items = _P(f"{path.name} strict", out).texts(strict, "card_items")
    return Product(code, name, domain, status, modules, tuple(deliverables), domains, frameworks, basis,
                   tuple(chain), gates, card_items, content_version(data), data, industry_basis, maturity_scores,
                   expert_review, _asks(_P(f"{path.name} inputs.ask", out), data.get("inputs"), deliverables),
                   view_kind if view_kind in PRODUCT_VIEWS else "依据")


ASK_KEY = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
MAX_ASKS = 20


def _asks(p: _P, inputs: Any, deliverables: list[Deliverable]) -> tuple[Ask, ...]:
    """五期 A56：inputs.ask 与 C21 产品输入同一节；每项写进哪个交付件的哪一章由 to 声明，章名须在该交付件大纲里。"""
    raw = inputs.get("ask") if isinstance(inputs, dict) else None
    if raw is None:
        return ()
    if not isinstance(raw, list) or len(raw) > MAX_ASKS:
        p.add(f"应为列表，最多 {MAX_ASKS} 项")
        return ()
    outlines = {d.code: d.outline for d in deliverables}
    out: list[Ask] = []
    for i, a in enumerate(raw):
        ap = _P(f"{p.where}[{i}]", p.out)
        if not isinstance(a, dict):
            ap.add("应为对象")
            continue
        key = str(a.get("key") or "")
        if not ASK_KEY.match(key) or any(x.key == key for x in out):
            ap.add(f"key {key!r} 应为小写字母开头的英文标识且不重复")
        label, hint = ap.text(a, "label", max_len=32), ap.text(a, "hint", required=False)
        to = a.get("to")
        if not isinstance(to, dict) or not to:
            ap.add("缺少 to（交付件编号 → 写进哪一章）")
            to = {}
        pairs = []
        for dcode, sec in to.items():
            sec = str(sec or "")
            if dcode not in outlines:
                ap.add(f"to 里的 {dcode!r} 不是本产品的交付件编号")
            elif sec and outlines[dcode] and sec not in outlines[dcode]:
                ap.add(f"to.{dcode} 的章 {sec!r} 不在该交付件大纲里")
            pairs.append((str(dcode), sec))
        for flag in ("required", "profile"):
            if not isinstance(a.get(flag, False), bool):
                ap.add(f"{flag} 应为 true / false")
        out.append(Ask(key, label, hint, bool(a.get("required")), bool(a.get("profile")), tuple(pairs)))
    return tuple(out)


SLOT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$")
MAX_SLOTS, MAX_SLOT_NEED, MAX_SLOT_MOUNTS = 12, 5, 8
# 六期 O5（总成 6.9）：视角取值同 kb/controls.VIEW_KINDS（依据 / 能力；其他视角七期冻结，六期不收）
PRODUCT_VIEWS = ("依据", "能力")
MOUNT_NODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$")


def parse_slots(p: _P, raw: Any) -> tuple[dict[str, Any], ...]:
    """步骤的知识槽位（三期 A12；C10 槽位规格写进产品配置前可不写）。每个槽位：
    id（本步内唯一）、type（条目类型，meta.DOC_TYPES 的键）、query（检索词）、need（所需条数 1～5，默认 1）、
    required（必需槽位库里没有时发“知识不足”卡，默认否）；可选 chapter（C10 章节槽位键）、expert_review（pending / done）；
    六期 v3.3 新格式另写 checkpoint、layer、scope（_slot_v33）。"""
    if raw is None:
        return ()
    if not isinstance(raw, list) or len(raw) > MAX_SLOTS:
        p.add(f"slots 应为不超过 {MAX_SLOTS} 个槽位的列表")
        return ()
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for i, r in enumerate(raw):
        sp = _P(f"{p.where} slots[{i}]", p.out)
        if not isinstance(r, dict):
            sp.add("应为对象")
            continue
        sid, typ, query = sp.text(r, "id", max_len=40), sp.text(r, "type", max_len=8), sp.text(r, "query")
        need, req = r.get("need", 1), r.get("required", False)
        bad = len(p.out)
        if sid and (not SLOT_ID.match(sid) or sid in seen):
            sp.add(f"id {sid!r} 只能用字母、数字、- 和 _，且本步内不重复")
        if typ and typ not in meta.DOC_TYPES:
            sp.add(f"type {typ!r} 不是条目类型（{'/'.join(meta.DOC_TYPES)}）")
        if not isinstance(need, int) or isinstance(need, bool) or not 1 <= need <= MAX_SLOT_NEED:
            sp.add(f"need 应为 1～{MAX_SLOT_NEED} 的整数")
        if not isinstance(req, bool):
            sp.add("required 应为 true 或 false")
        extra: dict[str, Any] = {}
        if "chapter" in r:   # C10 章节槽位键，与知识条目的 slot 同一写法（例 SOC.D5.ch2）
            chapter = r["chapter"]
            if not isinstance(chapter, str) or not meta.SLOT_RE.match(chapter):
                sp.add(f"chapter {chapter!r} 应为章节槽位键（例 SOC.D5.ch2）")
            else:
                extra["chapter"] = chapter
        extra.update(_slot_v33(sp, r, typ))
        if "mounts" in r:
            extra.update(_mounts(sp, r["mounts"]))
        if "expert_review" in r:   # C10 槽位规格逐条待专家勾选
            if r["expert_review"] not in EXPERT_REVIEWS:
                sp.add(f"expert_review {r['expert_review']!r} 应为 pending 或 done")
            else:
                extra["expert_review"] = str(r["expert_review"])
        seen.add(sid)
        if sid and typ and query and len(p.out) == bad:
            out.append({"id": sid, "type": typ, "query": query, "need": need, "required": req, **extra})
    return tuple(out)


CHECKPOINT_RE = re.compile(r"^[A-Z]{2,4}\.[A-Z]{2,4}\.\d{2}(\.[a-z])?$")   # 控制项（SOC.ORG.01）或检查点（SOC.ORG.01.a）
SCOPE_KEYS = ("industries", "jurisdictions")


def _mounts(sp: _P, raw: Any) -> dict[str, Any]:
    """六期 O5：槽位多值挂载 mounts = [{view, node}]，一个槽位可挂多个视角的多个节点（6.9 第 3 条）；
    节点是否存在由视角目录核对（O6），这里只核格式与去重。"""
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_SLOT_MOUNTS:
        sp.add(f"mounts 应为 1～{MAX_SLOT_MOUNTS} 个 {{view, node}} 的列表")
        return {}
    got: list[dict[str, str]] = []
    for m in raw:
        ok = isinstance(m, dict) and set(m) == {"view", "node"} and m["view"] in PRODUCT_VIEWS
        if not ok or not isinstance(m["node"], str) or not MOUNT_NODE.match(m["node"]):
            sp.add(f"mounts 项 {m!r} 应为 {{view: {'/'.join(PRODUCT_VIEWS)}, node: 节点编号}}")
            return {}
        item = {"view": m["view"], "node": m["node"]}
        if item in got:
            sp.add(f"mounts 项 {m['view']}:{m['node']} 重复")
            return {}
        got.append(item)
    return {"mounts": got}


def _slot_v33(sp: _P, r: dict[str, Any], typ: str) -> dict[str, Any]:
    """六期 v3.3 槽位新格式（检查点 × 层 × 适用范围）：写了 checkpoint 即为新格式，须同时写 layer，type 须属于该层；
    scope 可选（industries、jurisdictions 列表，空 = 随控制项）。检查点是否存在、适用范围是否落在控制项内由 kb/slot_spec 核对。"""
    if "checkpoint" not in r and "layer" not in r and "scope" not in r:
        return {}
    out: dict[str, Any] = {}
    cp, layer, scope = r.get("checkpoint"), r.get("layer"), r.get("scope") or {}
    if not isinstance(cp, str) or not CHECKPOINT_RE.match(cp):
        sp.add(f"checkpoint {cp!r} 应为控制项或检查点编号（例 SOC.ORG.01 或 SOC.ORG.01.a）")
    else:
        out["checkpoint"] = cp
    if layer not in meta.KNOWLEDGE_LAYERS:
        sp.add(f"layer {layer!r} 应为 {'/'.join(meta.KNOWLEDGE_LAYERS)}")
    else:
        out["layer"] = layer
        if typ and typ not in meta.KNOWLEDGE_LAYERS[layer]:
            sp.add(f"type {typ!r} 不属于{layer}层（{'/'.join(meta.KNOWLEDGE_LAYERS[layer])}）")
    if not isinstance(scope, dict) or set(scope) - set(SCOPE_KEYS) or not all(
            isinstance(v, list) and all(isinstance(x, str) and x for x in v) for v in scope.values()):
        sp.add("scope 应为 {industries: [...], jurisdictions: [...]}")
    else:
        out["scope"] = {k: list(v) for k, v in scope.items() if v}
    return out


def _expert_review(p: _P, data: dict[str, Any]) -> str:
    value = data.get("expert_review", "pending")
    if value not in EXPERT_REVIEWS:
        p.add(f"expert_review {value!r} 应为 pending 或 done")
        return "pending"
    return str(value)


def parse_module(path: Path, out: list[str]) -> Module | None:
    data = _read_yaml(path, out)
    if data is None:
        return None
    p = _P(path.name, out)
    _guard(p, data)
    code = p.text(data, "code")
    if code and not MODULE_CODE.match(code):
        p.add(f"code {code!r} 应为 2～8 位大写字母、数字和连字符")
    if code and path.stem != code.lower():
        p.add(f"文件名应为 {code.lower()}.yaml")
    name = p.text(data, "name", max_len=64)
    status = p.text(data, "status")
    if status and status not in STATUSES:
        p.add(f"status {status!r} 应为 ready 或 draft")
    expert_review = _expert_review(p, data)
    products = p.texts(data, "products", required=True)
    adds = data.get("adds") or {}
    if not isinstance(adds, dict):
        p.add("adds 应为对象")
        adds = {}
    ap = _P(f"{path.name} adds", out)
    sections: dict[str, dict[str, tuple[str, ...]]] = {}
    raw_s = adds.get("sections") or {}
    if not isinstance(raw_s, dict):
        ap.add("sections 应为 {产品: {交付件: [章节]}}")
        raw_s = {}
    for prod, per in raw_s.items():
        if not isinstance(per, dict):
            ap.add(f"sections.{prod} 应为 {{交付件: [章节]}}")
            continue
        sections[str(prod)] = {str(d): _P(f"{path.name} adds.sections.{prod}", out).texts(per, d, required=True)
                               for d in per}
    raw_i = adds.get("instructions") or {}
    if not isinstance(raw_i, dict) or not all(isinstance(v, str) for v in raw_i.values()):
        ap.add("instructions 应为 {步骤键: 说明文字}")
        raw_i = {}
    instructions = {str(k): v.strip() for k, v in raw_i.items()}
    for k, v in instructions.items():
        _check_template(ap, f"instructions.{k}", v)
    gates = _gates(ap, adds.get("gates"), path.parent.parent / "products")
    return Module(code, name, status, products, sections, ap.texts(adds, "frameworks"), ap.texts(adds, "basis"),
                  instructions, gates, ap.texts(adds, "card_items"), ap.texts(adds, "kb_tags"),
                  content_version(data), data, expert_review)


INDUSTRY_MERGED_MODULES = ("HYJG",)   # 已冻结、内容并入行业包的模块（负责人 2026-11-18）


def parse_industry(path: Path, out: list[str]) -> Industry | None:
    data = _read_yaml(path, out)
    if data is None:
        return None
    p = _P(path.name, out)
    _guard(p, data)
    code = p.text(data, "code")
    if code and not INDUSTRY_CODE.match(code):
        p.add(f"code {code!r} 应为 2～8 位大写字母和数字、字母开头")
    if code and path.stem != code.lower():
        p.add(f"文件名应为 {code.lower()}.yaml")
    name = p.text(data, "name", max_len=32)
    status = p.text(data, "status")
    if status and status not in STATUSES:
        p.add(f"status {status!r} 应为 ready 或 draft")
    level = p.text(data, "level")
    if level and level not in INDUSTRY_LEVELS:
        p.add(f"level {level!r} 应为 {'/'.join(INDUSTRY_LEVELS)}")
    aliases = p.texts(data, "aliases", required=True)
    if data.get("aliases") == []:
        p.add("aliases 至少写一个立项行业的写法")
    for a in aliases:
        if len(a) > 32 or "/" in a:
            p.add(f"aliases 的 {a!r} 应为不超过 32 字、不含“/”的文字")
    raw_i = data.get("instructions") or {}
    if not isinstance(raw_i, dict) or not all(isinstance(v, str) for v in raw_i.values()):
        p.add("instructions 应为 {步骤键: 说明文字}")
        raw_i = {}
    instructions = {str(k): v.strip() for k, v in raw_i.items()}
    for k, v in instructions.items():
        _check_template(p, f"instructions.{k}", v)
    gates = _gates(p, data.get("gates"), path.parent.parent / "products")
    return Industry(code, name, aliases, status, level, p.texts(data, "products"),
                    p.texts(data, "basis", required=True), p.texts(data, "terms"), p.texts(data, "roles"),
                    p.texts(data, "threats"), instructions, gates, p.text(data, "tier_hint", required=False),
                    content_version(data), data, _expert_review(p, data), p.texts(data, "kb_tags"))


def _known_agents() -> set[str] | None:
    from ..agents import registry

    roles = registry.agents_dir() / "roles"
    if not roles.is_dir():
        return None
    return {f.stem for f in roles.glob("*.md")}


def load(base: Path | None = None, agents: set[str] | None = None) -> Catalog:
    """读 base/products 和 base/modules 下全部配置并做交叉校验；问题记在 Catalog.problems。"""
    base = base or catalog_dir()
    cat = Catalog()
    if agents is None:
        agents = _known_agents()
    for path in sorted((base / "products").glob("*.yaml")):
        prod = parse_product(path, cat.problems, agents)
        if prod is not None and prod.code:
            if prod.code in cat.products:
                cat.problems.append(f"{path.name}：产品代号 {prod.code} 重复")
            cat.products[prod.code] = prod
    for path in sorted((base / "modules").glob("*.yaml")):
        mod = parse_module(path, cat.problems)
        if mod is not None and mod.code:
            if mod.code in cat.modules:
                cat.problems.append(f"{path.name}：模块代号 {mod.code} 重复")
            cat.modules[mod.code] = mod
    for path in sorted((base / "industries").glob("*.yaml")):
        ind = parse_industry(path, cat.problems)
        if ind is not None and ind.code:
            if ind.code in cat.industries:
                cat.problems.append(f"{path.name}：行业包代号 {ind.code} 重复")
            cat.industries[ind.code] = ind
    _cross_check(cat)
    _cross_check_industries(cat)
    return cat


def _cross_check_industries(cat: Catalog) -> None:
    out = cat.problems
    owner: dict[str, str] = {}
    for ind in cat.industries.values():
        where = f"行业包 {ind.code}"
        for a in ind.aliases:
            if a in owner and owner[a] != ind.code:
                out.append(f"{where}：行业写法 {a} 与行业包 {owner[a]} 重复")
            owner.setdefault(a, ind.code)
        for pc in ind.products:
            if pc not in cat.products:
                out.append(f"{where}：没有产品 {pc}")
        prods = [cat.products[pc] for pc in (ind.products or tuple(cat.products)) if pc in cat.products]
        step_keys = {s.key for prod in prods for s in prod.chain}
        for k in ind.instructions:
            if step_keys and k not in step_keys:
                out.append(f"{where}：instructions 的步骤 {k} 在适用产品的交付链里都没有")
        dcodes = {d.code for prod in prods for d in prod.deliverables}
        for g in ind.gates:
            if g.deliverable and dcodes and g.deliverable not in dcodes:
                out.append(f"{where} gates {g.id}：适用产品都没有交付件 {g.deliverable}")


def _cross_check(cat: Catalog) -> None:
    out = cat.problems
    for prod in cat.products.values():
        for mc in prod.modules:
            mod = cat.modules.get(mc)
            if mod is None:
                out.append(f"产品 {prod.code}：模块 {mc} 没有配置文件")
            elif prod.code not in mod.products:
                out.append(f"产品 {prod.code} 列了模块 {mc}，但模块的 products 没有 {prod.code}")
    for mod in cat.modules.values():
        where = f"模块 {mod.code}"
        for pc in mod.products:
            prod = cat.products.get(pc)
            if prod is None:
                if not PRODUCT_CODE.match(pc):
                    out.append(f"{where}：products 里的 {pc!r} 不是产品代号")
                continue
            if mod.code not in prod.modules:
                out.append(f"{where} 声明可挂 {pc}，但产品 {pc} 的 modules 没有 {mod.code}")
        for pc, per in mod.sections.items():
            if pc not in mod.products:
                out.append(f"{where}：sections 里的 {pc} 不在模块的 products 里")
                continue
            prod = cat.products.get(pc)
            for dcode in per:
                if prod is not None and prod.deliverable(dcode) is None:
                    out.append(f"{where}：产品 {pc} 没有交付件 {dcode}")
        step_keys = {s.key for pc in mod.products if pc in cat.products for s in cat.products[pc].chain}
        for k in mod.instructions:
            if step_keys and k not in step_keys:
                out.append(f"{where}：instructions 的步骤 {k} 在所挂产品的交付链里都没有")
        dcodes = {d.code for pc in mod.products if pc in cat.products for d in cat.products[pc].deliverables}
        for g in mod.gates:
            if g.deliverable and dcodes and g.deliverable not in dcodes:
                out.append(f"{where} gates {g.id}：所挂产品都没有交付件 {g.deliverable}")


def validate(base: Path | None = None) -> list[str]:
    return load(base).problems


# ---- 运行时读取（带缓存，文件变了自动重新读） ----

DEFAULT_PRODUCT = "SOC"   # 一期项目的产品；A3 起立项必须选产品、运行时读项目快照


class CatalogError(RuntimeError):
    """配置缺失或有问题。消息只写类别，给运维看；详情用 catalog-check。"""


_lock = threading.Lock()
_cache: tuple[tuple, Catalog] | None = None
STAMP_TTL = 3.0   # 秒；TTL 内不再 glob+stat 配置目录（#1422 走查 R4），按文件指纹判断变更的语义不变
_stamp_memo: tuple[str, float, tuple] | None = None


def _stamp(base: Path) -> tuple:
    global _stamp_memo
    now = time.monotonic()
    memo = _stamp_memo
    if STAMP_TTL > 0 and memo is not None and memo[0] == str(base) and now - memo[1] < STAMP_TTL:
        return memo[2]
    files = [*sorted((base / "products").glob("*.yaml")), *sorted((base / "modules").glob("*.yaml")),
             *sorted((base / "industries").glob("*.yaml")),
             *sorted((base / "products" / RULES_DIR).glob("*"))]
    stamp = (str(base), *((f.name, (st := f.stat()).st_mtime_ns, st.st_size) for f in files))
    _stamp_memo = (str(base), now, stamp)
    return stamp


def catalog() -> Catalog:
    global _cache
    base = catalog_dir()
    stamp = _stamp(base)
    with _lock:
        if _cache is not None and _cache[0] == stamp:
            return _cache[1]
    cat = load(base)
    with _lock:
        _cache = (stamp, cat)
    return cat


def product(code: str) -> Product:
    """取一个可用（ready）的产品配置；整套配置有问题时一律拒绝，不带病运行。"""
    cat = catalog()
    if cat.problems:
        raise CatalogError(f"服务产品配置有 {len(cat.problems)} 个问题，请运行 python -m app.cli catalog-check")
    prod = cat.products.get(code)
    if prod is None or prod.status != "ready":
        raise CatalogError(f"服务产品 {code} 没有可用的配置")
    return prod


def render(template: str, prod: Product, step_number: int = 0, module_names: tuple[str, ...] = (),
           module_instructions: str = "") -> str:
    """填提示词模板（变量见 TEMPLATE_VARS）；没有变量的模板原样返回。"""
    if not _template_vars(template):
        return template
    return template.format(product_name=prod.name, domains="、".join(prod.domains),
                           frameworks="、".join(prod.frameworks), basis="、".join(prod.basis), number=step_number,
                           modules="、".join(module_names), module_instructions=module_instructions)


# ---- 立项快照（二期 A4；表 project_configs 在 A3，docs/接口约定.md 第四节） ----

SNAPSHOT_FORMAT = 1


def _merged(*lists: tuple[str, ...]) -> list[str]:
    out: list[str] = []
    for xs in lists:
        out += [x for x in xs if x not in out]
    return out


def _gate_dict(g: Gate, source: str) -> dict[str, Any]:
    return {"id": g.id, "kind": g.kind, "deliverable": g.deliverable, "level": g.level, "message": g.message,
            "source": source, **copy.deepcopy(g.params)}


OUTLINE_HINT = "{code} 必须包含这些章节（按这个顺序，章节标题保留这些字样，可在章下细分）：{titles}。"


def _module_section_gates(m: Module, product_code: str) -> list[dict[str, Any]]:
    """模块给本产品追加的章节自动成为必备章节门禁（模块已自写同一交付件的 required_sections 时不重复）。"""
    own = {g.deliverable for g in m.gates if g.kind == "required_sections"}
    return [{"id": f"{m.code.lower()}-sections-{dcode.lower()}", "kind": "required_sections", "deliverable": dcode,
             "level": "blocking", "message": f"勾选了{m.name}模块，{dcode} 缺少模块追加的章节", "source": m.code,
             "sections": list(titles)}
            for dcode, titles in m.sections.get(product_code, {}).items() if titles and dcode not in own]


def resolve_industry(cat: Catalog, industry: str, product_code: str) -> Industry | None:
    """按立项填的行业文字找适用的行业包（ready、适用本产品）；“A/B”写法任一部分对上即可，找不到返回 None。"""
    text = (industry or "").strip()
    if not text:
        return None
    for key in [text, *(x.strip() for x in text.split("/"))]:
        for ind in cat.industries.values():
            if key in ind.aliases and ind.status == "ready" and (not ind.products or product_code in ind.products):
                return ind
    return None


def compose(prod: Product, modules: tuple[Module, ...] | list[Module] = (),
            industry: Industry | None = None) -> dict[str, Any]:
    """产品 + 所选模块合并成完整配置（立项快照的 snapshot 字段）。

    快照自足：任务说明和检索词已填好变量，coverage 清单已展开，之后改配置文件不影响它。
    模块的追加说明填进 {module_instructions}；模板里没有这个变量时拼在末尾。模块不能挂本产品、不是 ready 抛 CatalogError。
    """
    if prod.status != "ready":
        raise CatalogError(f"产品 {prod.code} 还不是 ready")
    mods = tuple(modules)
    for m in mods:
        if m.status != "ready":
            raise CatalogError(f"模块 {m.code} 还不是 ready")
        if m.code not in prod.modules or prod.code not in m.products:
            raise CatalogError(f"模块 {m.code} 不能挂在产品 {prod.code} 上")
    if len({m.code for m in mods}) != len(mods):
        raise CatalogError("模块重复")
    if industry is not None and (industry.status != "ready"
                                 or (industry.products and prod.code not in industry.products)):
        raise CatalogError(f"行业包 {industry.code} 不能用于产品 {prod.code}")
    merged = replace(prod, frameworks=tuple(_merged(prod.frameworks, *(m.frameworks for m in mods))),
                     basis=tuple(_merged(prod.basis, *(m.basis for m in mods), industry.basis if industry else ())))
    names = tuple(m.name for m in mods)
    # hyjg 并入行业包（三期 A11）：勾了行业监管模块且行业包命中时，模块说明改按行业包依据查
    merges = [m.code for m in mods if m.code in INDUSTRY_MERGED_MODULES] if industry is not None else []
    outlines = {d.code: _merged(d.outline, *(m.sections.get(prod.code, {}).get(d.code, ()) for m in mods))
                for d in prod.deliverables}
    chain = []
    for s in prod.chain:
        adds = [m.instructions[s.key] for m in mods if m.instructions.get(s.key)]
        if industry is not None and industry.instructions.get(s.key):
            adds.append(industry.instructions[s.key])
        if merges and any(m.code in merges and m.instructions.get(s.key) for m in mods):
            adds.append(f"行业监管已并入行业包“{industry.name}”：适用的行业监管文件先查 {'、'.join(industry.basis)}"
                        "（依据只来自知识库，未入库的标【依据待核实】）。")
        extra = "\n".join(adds)
        extra = render(extra, merged, s.number, names) if extra else ""
        text = render(s.instruction, merged, s.number, names, extra)
        if extra and "module_instructions" not in (_template_vars(s.instruction) or set()):
            text = f"{text}\n{extra}"
        if outlines.get(s.output):
            text = f"{text}\n{OUTLINE_HINT.format(code=s.output, titles='、'.join(outlines[s.output]))}"
        chain.append({"key": s.key, "number": s.number, "name": s.name, "agent": s.agent, "inputs": list(s.inputs),
                      "output": s.output, "query": render(s.query, merged, s.number, names, ""),
                      "instruction": text, **({"slots": [dict(x) for x in s.slots]} if s.slots else {})})
    chain = parallel_after_d5(chain)
    deliverables = [{"code": d.code, "title": d.title, "stage": d.stage, "client_facing": d.client_facing,
                     "outline": outlines[d.code], "review_profile": d.review_profile} for d in prod.deliverables]
    snap: dict[str, Any] = {
        "format": SNAPSHOT_FORMAT,
        "product": prod.code, "product_name": prod.name, "product_version": prod.version,
        "modules": [{"code": m.code, "name": m.name, "version": m.version} for m in mods],
        "deliverables": deliverables,
        "domains": list(prod.domains), "frameworks": list(merged.frameworks), "basis": list(merged.basis),
        "industry_basis": {k: list(v) for k, v in prod.industry_basis.items()},
        "maturity_scores": prod.maturity_scores,
        "chain": chain,
        "gates": [_gate_dict(g, prod.code) for g in prod.gates]
                 + [_gate_dict(g, m.code) for m in mods for g in m.gates]
                 + [g for m in mods for g in _module_section_gates(m, prod.code)]
                 + [_gate_dict(g, industry.code) for g in (industry.gates if industry else ())],
        "card_items": _merged(prod.card_items, *(m.card_items for m in mods)),
        "kb_tags": _merged(*(m.kb_tags for m in mods), industry.kb_tags if industry else ()),
        "expert_pending": [x.code for x in (prod, *mods, *([industry] if industry else []))
                           if x.expert_review != "done"],
    }
    if industry is not None:   # 没有行业包时不加这个键，旧快照与原来逐字一致
        snap["industry"] = {"code": industry.code, "name": industry.name, "version": industry.version,
                            "level": industry.level, "basis": list(industry.basis), "terms": list(industry.terms),
                            "roles": list(industry.roles), "threats": list(industry.threats),
                            "tier_hint": industry.tier_hint}
        if merges:
            snap["industry"]["merges"] = merges
    return snap


def compose_codes(product_code: str, module_codes: tuple[str, ...] | list[str] = (),
                  industry: str = "") -> dict[str, Any]:
    """按代号从当前配置合并（立项时用）；industry 为立项填的行业文字，有适用的行业包就并入（三期）。"""
    cat = catalog()
    prod = product(product_code)
    missing = [c for c in module_codes if c not in cat.modules]
    if missing:
        raise CatalogError(f"没有模块 {'、'.join(missing)}")
    return compose(prod, [cat.modules[c] for c in module_codes], resolve_industry(cat, industry, prod.code))


def parallel_after_d5(chain: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """五期 A68（docs/交付链人机分工与页面.md 第七节 7）：D6、D7 都只依赖 D5，D5 之后同批起草。
    写 D6 的步骤排到写 D5 的步骤之后（编号不改，只调先后），D6、D7 的输入补 D5（非主输入，没正文时略过）。
    D6 多文件时由 multifile 后台逐份起草，交付链不等它、直接起草 D7。只影响新组的快照，已有项目的运行不受影响。"""
    at = {s["output"]: i for i, s in enumerate(chain) if s["output"]}
    if "D5" not in at:
        return chain
    out = list(chain)
    if "D6" in at and at["D6"] < at["D5"]:
        d6 = out.pop(at["D6"])
        out.insert(next(i for i, s in enumerate(out) if s["output"] == "D5") + 1, d6)
    return [{**s, "inputs": [*s["inputs"], "D5"]} if s["output"] in ("D6", "D7") and "D5" not in s["inputs"] else s
            for s in out]


def check_snapshot(snap: Any) -> dict[str, Any]:
    """读快照前核对格式；运行时只认 compose 产出的结构。"""
    if not isinstance(snap, dict) or snap.get("format") != SNAPSHOT_FORMAT or not isinstance(snap.get("chain"), list):
        raise CatalogError("项目配置快照格式不对")
    return snap
