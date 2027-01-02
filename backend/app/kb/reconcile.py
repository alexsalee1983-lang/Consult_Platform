"""六期 B70：知识健康对账（docs/知识健康口径v3.3.md 第三节第 3、4 层，docs/知识中心开发计划v3.3.md 第三、四节）。

知识健康唯一口径：需求（产品配置里新格式槽位 = 检查点 × 层 × 适用范围）到库里对账（供给 = 挂了控制项的条目），
每个槽位在每个“行业 × 地域”上三态——可用 ok / 勉强 weak / 缺 missing；原因四种：没有 none / 过时 stale / 不可信 untrusted / 找不到 notfound（B79 X22：有挂载条目但槽位检索词前 5 条
  检索不到，降为勉强；每天随快照检测一次，见 slot_findable）。
- 依据层逐条核对条款清单（B71 slot_spec.clauses_for）：每条有现行、可信条目才算齐；即将生效算勉强（写明生效日）；
  一条条款都没有的检查点为缺（缺映射）。条目对条款：条目挂该检查点（或其控制项），条目类型属依据层，文号或文件名含该框架的标识。
- 方法、实践层按条数（槽位 need）：可用条数够 = 可用；加上勉强条目才够 = 勉强；否则缺。
- 可信（负责人 12-05 第 3 条）：依据须原文核对过（平台核验发布 auto_review=platform，或等级达 trusted_grades）；方法、实践按等级；
  条目 tags 含冲突标签（B69 选优未决）算不可信。时效：现行 / 即将生效（ref_status=upcoming 或生效日在后）/ 过时（废止、被替代、
  待复查；六期 B81 起过了复审日先由 auto_renew 比对，有异常才标待复查）。条目须有现行版本、未下线、未冻结、已切块进检索。
- 章节：适用的槽位里，缺且（必填或依据层）→ 不能写 blocked；其余有非可用 → 勉强 weak；全可用 → 可写 writable；
  没有适用的新格式槽位 → 灰 grey（需求未定义）。可写率 = 可写 ÷ 已定义；需求已定义率 = 有新格式槽位的章节 ÷ 全部有槽位的章节。
- 可写率（六期 B78，口径 v3.4 X21）：按页面所选 产品 × 行业 × 地域 算，没选的取默认组合（平台设置
  KB_HEALTH_DEFAULT_COMBO，留空取 reconcile.default_combo，r1：SOC × 银行 × 中国大陆）；不按项目开工远近或未立项线索加权。
  单个项目的缺口由立项预检（kb_precheck）当场按本项目组合算。
- 补齐排序 = 受益章节严重度合计 ÷ 预估工时：必填（依据层同必填）2、可选 1，默认组合以外的 行业 × 地域 乘兜底 0.5。
- 热力图：产品 × 12 个统一控制域，每格按该域槽位用同一章节规则定状态，另给槽位三态计数。
- 只算知识这一侧（客户资料没到不在这里算）；纯程序、只读、不调模型、不写审计；只返回编号、计数与状态，不含条目正文与客户信息。
参数在 knowledge/controls/health_rules_v1.yaml 的 reconcile 段（r3 = 口径 v3.4），改值升版本、走规则变更审批。
资质边界：只回答“知识够不够支撑差距分析与整改建议”，不是测评或认证结论。
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import String, cast, select
from sqlalchemy.orm import Session

from app.core.yamlx import yaml_load

from ..core.db import aware, utcnow
from . import demand_discovery, meta

RULES_FILE = Path("knowledge") / "controls" / "health_rules_v1.yaml"
STATES = ("ok", "weak", "missing")                       # 好 → 差
REASONS = {"none": "没有", "stale": "过时", "untrusted": "不可信", "notfound": "找不到"}
PAGE_REASON = {"none": "missing", "stale": "stale", "untrusted": "untrusted", "notfound": "unfound"}   # 页面键（frontend/src/kbHealth.js REASONS）
CHAPTER = ("writable", "weak", "blocked", "grey")
LABEL = {"ok": "可用", "weak": "勉强", "missing": "缺", "writable": "可写", "blocked": "不能写", "grey": "未定义"}
FILL = {"依据": "采集", "方法": "Agent 起草", "实践": "专家 / 投料箱", "样例": "专家 / 投料箱", meta.INDUSTRY_LAYER: "采集"}
HOURS = {"依据": 0.25, "方法": 0.5, "实践": 1.0, "样例": 1.0, meta.INDUSTRY_LAYER: 0.5}   # 默认预估工时（同 health_rules_v1）
GENERIC = "通用"
VOID = ("repealed", "superseded")
REGION_NAMES = {"CN": "中国大陆", "HK": "香港", "MO": "澳门", "SEA": "东南亚", "AF": "非洲"}   # 页面显示名 ↔ 辖区代码
MAX_LIST = 50
# B73 签字交付件校准缺省：近 window_days 天；签字前改动率 > heavy 算改得多，< light 算几乎没改；
# 同章样本 >= min_samples 且背离占比 >= diverge_rate 出“规则校准”卡
CALIBRATION = {"window_days": 180, "heavy": 0.3, "light": 0.1, "min_samples": 3, "diverge_rate": 0.5}
SEVERITY = {"required": 2.0, "optional": 1.0, "fallback": 0.5}
# 规则版本 → 口径变更说明（趋势线标记旁的一行说明；口径 v3.4 上线即 r3）
RULE_NOTES = {"r3": "口径 v3.4：可写率按所选 产品 × 行业 × 地域 计算，不再按项目加权",
              "r4": "B75 试算调参：必填严重度 2 → 4，只影响补齐排序，可写率不变"}


@dataclass(frozen=True)
class Rules:
    version: str
    contexts: tuple[tuple[str, str], ...]               # 补齐排序与筛选项覆盖的 行业 × 地域
    trusted_grades: dict[str, tuple[str, ...]]
    basis_banner_rate: int
    conflict_tag: str
    severity: dict[str, float] = field(default_factory=lambda: dict(SEVERITY))   # 必填 / 可选 / 默认组合以外兜底
    default_combo: tuple[str, str, str] = ("SOC", "银行", "CN")                  # 产品、行业、地域代码（X21）
    fabricated_days: int = 90                            # 编造条款号横幅看近多少天
    hours: dict[str, float] = field(default_factory=lambda: dict(HOURS))
    discovery_days: int = 90                             # B72：零命中聚类看近多少天
    zero_hit_min: int = 3                                # B72：同类零命中几次出“新增槽位提议”
    calibration: dict[str, float] = field(default_factory=lambda: dict(CALIBRATION))   # B73：签字交付件校准
    discovery_weekly_max: int = 3                        # #905：每产品每周最多出几张提议
    discovery_exclude: tuple[str, ...] = ()              # #905：不算零命中的账号（评测、冒烟）
    card_minutes: int = 15                               # K3（X12-5）：每张知识卡预计耗时（分钟）
    excerpt_max: int = 200                               # K3（X12-2）：行业参考 S4 单条摘录上限（字）
    marketing_max: int = 40                              # K3（X12-2）：行业参考 S4 营销占比上限（%），超过不收
    label_confidence_min: float = 0.8                    # K3（X12-6）：Agent 标签置信 >= 此值直接用，低的交人确认


def parse_rules(raw: Mapping[str, Any]) -> Rules:
    """校验 reconcile 段；不合格抛 ValueError（CI：tests/test_kb_reconcile.py 读仓库文件）。"""
    r = raw.get("reconcile") or {}
    problems: list[str] = []
    ctx = tuple((str(c.get("industry", "")), str(c.get("jurisdiction", ""))) for c in r.get("contexts") or [])
    if not ctx or not all(i and j for i, j in ctx):
        problems.append("reconcile.contexts 应为非空的 {industry, jurisdiction} 列表")
    tg = {str(k): tuple(map(str, v or [])) for k, v in (r.get("trusted_grades") or {}).items()}
    if set(tg) != set(meta.KNOWLEDGE_LAYERS):
        problems.append(f"reconcile.trusted_grades 应恰为 {'/'.join(meta.KNOWLEDGE_LAYERS)} 各层")
    dc = r.get("default_combo") or {"product": "SOC", "industry": "银行", "jurisdiction": "CN"}
    combo = tuple(str(dc.get(k) or "").strip() for k in ("product", "industry", "jurisdiction"))
    if not all(combo):
        problems.append("reconcile.default_combo 应为 {product, industry, jurisdiction} 且都非空")
    fab_days = r.get("fabricated_days", 90)
    if not (isinstance(fab_days, int) and not isinstance(fab_days, bool) and fab_days > 0):
        problems.append("reconcile.fabricated_days 应为正整数")
    rate = r.get("basis_banner_rate", 95)
    if not (isinstance(rate, int) and 0 < rate <= 100):
        problems.append("reconcile.basis_banner_rate 应为 1～100")
    version = str(r.get("version") or "")
    if not version:
        problems.append("reconcile.version 必填")
    u = r.get("urgency") or {}
    sev = {str(k): v for k, v in {**SEVERITY, **(u.get("severity") or {})}.items()}      # C2：页面只改一项时其余取缺省
    hours = {str(k): v for k, v in {**HOURS, **(u.get("hours") or {})}.items()}
    if set(sev) != set(SEVERITY) or not all(isinstance(v, int | float) and v > 0 for v in sev.values()):
        problems.append("reconcile.urgency.severity 应恰为 required、optional、fallback 三项正数")
    elif not (sev["fallback"] <= 1 and sev["optional"] <= sev["required"]):
        problems.append("reconcile.urgency.severity 应满足 optional <= required、fallback <= 1")
    if set(hours) != set(meta.KNOWLEDGE_LAYERS) or not all(isinstance(v, int | float) and v > 0 for v in hours.values()):
        problems.append(f"reconcile.urgency.hours 应恰为 {'/'.join(meta.KNOWLEDGE_LAYERS)} 各层正数（小时）")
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
    minutes = r.get("card_minutes", 15)
    if not (isinstance(minutes, int) and not isinstance(minutes, bool) and minutes > 0):
        problems.append("reconcile.card_minutes 应为正整数（分钟）")
    ref = {"excerpt_max": 200, "marketing_max": 40, **(r.get("industry_ref") or {})}
    if set(ref) != {"excerpt_max", "marketing_max"} or not all(
            isinstance(v, int) and not isinstance(v, bool) and v > 0 for v in ref.values()) or ref["marketing_max"] > 100:
        problems.append("reconcile.industry_ref 只能有 excerpt_max（字）、marketing_max（%，<= 100），且都为正整数")
    conf = r.get("label_confidence_min", 0.8)
    if not (isinstance(conf, int | float) and not isinstance(conf, bool) and 0 < conf <= 1):
        problems.append("reconcile.label_confidence_min 应为 0～1 之间的数")
    if problems:
        raise ValueError("；".join(problems))
    return Rules(version, ctx, tg, rate, str(r.get("conflict_tag") or "冲突未决"),
                 {k: float(v) for k, v in sev.items()}, (combo[0].upper(), combo[1], combo[2]), int(fab_days),
                 {k: float(v) for k, v in hours.items()},
                 int(days), int(hits), {k: float(v) for k, v in cal.items()}, int(weekly), tuple(excl),
                 int(minutes), int(ref["excerpt_max"]), int(ref["marketing_max"]), float(conf))


def load_rules(base: Path | None = None) -> Rules:
    from ..products.config import catalog_dir
    from ..services import rule_set

    global _rules_memo
    path = (base or catalog_dir()) / RULES_FILE
    st = path.stat()
    # #1652：同一文件、同一组覆盖值时复用解析结果（列表与指标接口一次请求要读好几遍）
    key = (str(path), st.st_mtime_ns, st.st_size, repr(sorted(rule_set._state.items())), rule_set._bumps)
    memo = _rules_memo
    if memo is not None and memo[0] == key:
        return memo[1]
    raw = yaml_load(path.read_text(encoding="utf-8")) or {}
    raw = rule_set.overlay(raw)                    # 六期 C2：页面改过、负责人批准过的规则值与 r#
    rules = parse_rules(raw)
    _rules_memo = (key, rules)
    return rules


_rules_memo: tuple[tuple, Rules] | None = None


def default_combo(rules: Rules, db: Session | None = None) -> tuple[str, str, str]:
    """健康总览默认组合（产品、行业、地域代码）：平台设置 KB_HEALTH_DEFAULT_COMBO（“SOC × 银行 × 中国大陆”）优先，
    留空或格式不对取规则文件 reconcile.default_combo。#2224（总成 6.2）：给了 db 时，业务负责人在规则页设定的
    可写率默认组合（rule_set.writable_default）逐项覆盖，没设的项沿用上面的值。"""
    from ..core.config import get_settings

    raw = str(get_settings().kb_health_default_combo or "")
    parts = [x.strip() for x in raw.replace("*", "×").split("×")]
    if len(parts) == 3 and all(parts):
        base = (parts[0].upper(), parts[1], region_code(parts[2]) or parts[2])
    else:
        base = rules.default_combo
    if db is None:
        return base
    from ..services import rule_set

    lead = rule_set.writable_default()   # 不在每次对账里 sync（缺口页 SQL 预算 15 条）；多进程由 runtime_config.follow 追版本
    return ((lead["product"] or "").upper() or base[0], lead["industry"] or base[1],
            region_code(lead["region"]) or base[2])


# ---- 供给 ----

@dataclass
class Supply:
    """一条条目的对账要素（不含正文）。controls 为条目挂的控制项或检查点编号（大写）。"""
    id: int
    controls: tuple[str, ...]
    doc_type: str
    grade: str = "candidate"
    verified: bool = False                 # 依据原文经平台核验发布（auto_review=platform）
    state: str = "current"                 # current / upcoming / stale / candidate（#1172 候选影子期，只单列不算可用）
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
    shadow = sum(s.state == "candidate" for s in cands)
    if shadow:
        out["candidate"] = shadow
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
    shadow = sum(r["state"] != "ok" and r.get("candidate", 0) > 0 for r in rows)
    if shadow:
        out["candidate"] = shadow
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


def states_by_control(slots: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """#2005（知识全景域详情“状态”列）：槽位按检查点前三段归到控制项，每个控制项用同一章节规则判，返回页面词（可写 / 勉强 / 不能写）。"""
    by: dict[str, list[Mapping[str, Any]]] = {}
    for s in slots:
        by.setdefault(".".join(str(s["checkpoint"]).split(".")[:3]), []).append(s)
    return {cid: LABEL[chapter_status(rs)] for cid, rs in by.items() if rs}


def layer_states(slots: Iterable[Mapping[str, Any]], controls: Iterable[str]) -> dict[str, str]:
    """#2620（kdom“4 层覆盖”颜色）：落在这些控制项上的槽位按知识层分开，每层用同一章节规则判，返回页面词；没有该层槽位不列。"""
    keep = set(controls)
    rows = [s for s in slots if ".".join(str(s["checkpoint"]).split(".")[:3]) in keep]
    return {lay: LABEL[chapter_status([r for r in rows if r["layer"] == lay])] for lay in dict.fromkeys(r["layer"] for r in rows)}


def control_slots(db: Session, products: Iterable[str] | None = None, industry: str | None = None,
                  region: str | None = None, base: Path | None = None) -> list[dict[str, Any]]:
    """所选产品（没选取全部 ready 产品）在所选 行业 × 地域（没选取默认组合）下的对账槽位，与健康总览同一份 Engine 结果。"""
    eng = Engine(db, base)
    ind, jur = eng.combo(industry, region)
    prods = [p for p in (products if products is not None else sorted(eng.demands)) if p in eng.demands]
    return [s for p in prods for ch in eng.run(p, ind, jur)["chapter_list"] for s in ch["slots"]]


def control_states(db: Session, products: Iterable[str] | None = None, industry: str | None = None,
                   region: str | None = None, base: Path | None = None) -> dict[str, str]:
    """控制项 → 可写 / 勉强 / 不能写（槽位见 control_slots）；没有新格式槽位落到的控制项不返回（页面显示“—”）。"""
    return states_by_control(control_slots(db, products, industry, region, base))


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

    global _demands_memo
    cat = config.catalog() if base is None else config.load(base)   # #902：默认目录走按文件指纹缓存的 catalog()
    memo = _demands_memo
    if base is None and memo is not None and memo[0] is cat:   # #1652：配置没变（同一个 catalog 对象）直接复用，调用方只读
        return memo[1]
    out: dict[str, Demand] = {}
    for prod in cat.products.values():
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
    if base is None:
        _demands_memo = (cat, out)
    return out


_demands_memo: tuple[Any, dict[str, Demand]] | None = None


def reconcile(demand: Demand, supply: list[Supply], industry: str, jurisdiction: str, clauses: ClauseFn,
              frameworks: Mapping[str, Any], rules: Rules, domain_of: Callable[[str], str],
              notfound: frozenset[str] = frozenset()) -> dict[str, Any]:
    """一个产品在一个行业 × 地域上的对账：章节、可写率、需求已定义率、依据层可用率、各域格子。
    notfound：B79 找不到的槽位键（slot_key），对应槽位可用降勉强、原因加“找不到”。"""
    from . import slot_findable

    chapters: dict[str, dict[str, Any]] = {}
    by_domain: dict[str, list[dict[str, Any]]] = {}
    ch_by_domain: dict[str, dict[str, int]] = {}         # 域 → 章节状态计数（章节只看落在该域的槽位）
    # #1719：适用本行业 × 地域的供给按类型先分好，槽位只在本层类型里找（judge_slot 照旧再滤一遍，结果与逐槽扫全表相同）
    by_type: dict[str, list[Supply]] = {}
    for x in supply:
        if x.applies(industry, jurisdiction):
            by_type.setdefault(x.doc_type, []).append(x)

    def pool(slot: Mapping[str, Any]) -> list[Supply]:
        types = (slot["type"],) if slot.get("type") else meta.KNOWLEDGE_LAYERS[slot["layer"]]
        return [x for t in dict.fromkeys(types) for x in by_type.get(t, ())]

    for ch in sorted(demand.all_chapters):
        rows = [judge_slot(s, pool(s), industry, jurisdiction, clauses, frameworks, rules)
                for s in demand.chapters.get(ch, []) if _applies(s, industry, jurisdiction)]
        rows = [slot_findable.mark(r) if slot_key(demand.product, r["slot"]) in notfound else r for r in rows]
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
        # #2040 v10“四态 · 域 × 层”：该格按知识层分开的章节规则状态（writable / weak / blocked），没有该层槽位不列
        layers = {lay: chapter_status([r for r in rows if r["layer"] == lay]) for lay in dict.fromkeys(r["layer"] for r in rows)}
        layer_why: dict[str, dict[str, int]] = {}          # #2565 健康总览 域 × 层：按层的原因四类计数
        for r in rows:
            for x in r["reasons"] if r["state"] != "ok" else ():
                lw = layer_why.setdefault(r["layer"], {})
                lw[x] = lw.get(x, 0) + 1
        cells[dom] = {"status": chapter_status(rows), **n, "chapters": ch_by_domain.get(dom, {}), "reasons": why,
                      "layers": layers, "layer_reasons": layer_why}
    return {"product": demand.product, "industry": industry, "jurisdiction": jurisdiction,
            "chapters": len(chapters), "defined": len(defined), "writable": ok,
            "rate": round(100 * ok / len(defined)) if defined else None,
            "defined_rate": round(100 * len(demand.chapters) / len(demand.all_chapters)) if demand.all_chapters else None,
            "basis_slots": len(basis), "basis_ok": sum(r["state"] == "ok" for r in basis),
            "basis_rate": round(100 * sum(r["state"] == "ok" for r in basis) / len(basis)) if basis else None,
            # #1172：未可用的依据槽里候选影子期已挂上的单列（晋级后转可用），其余才是真缺
            "basis_candidate": sum(r["state"] != "ok" and r.get("candidate", 0) > 0 for r in basis),
            "basis_missing": sum(r["state"] != "ok" and not r.get("candidate") for r in basis),
            "chapter_list": list(chapters.values()), "cells": cells}


def capability_cells(r: Mapping[str, Any], onto: Any) -> list[dict[str, Any]]:
    """O8（总成 v3.5 6.9 第 3 条）：同一份对账槽位按能力项投影——槽位检查点 → 控制项 → 挂它的能力项。
    底数（槽位三态）只算一次，视角只是换分组；格子形状同 overview.heat，没有落到的能力项为灰。"""
    slots = [s for ch in r["chapter_list"] for s in ch["slots"]]
    out: list[dict[str, Any]] = []
    for node in onto.capabilities.values():
        ctl = {m.control for m in node.mounts}
        rows = [s for s in slots if ".".join(str(s["checkpoint"]).split(".")[:3]) in ctl]
        by_ch: dict[str, list[dict[str, Any]]] = {}
        why: dict[str, int] = {}
        for s in rows:
            by_ch.setdefault(s["chapter"], []).append(s)
            for x in s["reasons"] if s["state"] != "ok" else ():
                why[x] = why.get(x, 0) + 1
        chapters = {k: 0 for k in CHAPTER[:3]}
        for rs in by_ch.values():
            chapters[chapter_status(rs)] += 1
        out.append({"key": node.id, "name": node.name, "ref": node.ref, "status": chapter_status(rows),
                    **{st: sum(s["state"] == st for s in rows) for st in STATES}, "chapters": chapters,
                    "reasons": {k: why[k] for k in REASONS if why.get(k)}})
    return out


def _view_kind(product: str) -> str:
    """产品视图所选视角（O5 view.view_kind）；不在产品目录里的按依据视角。"""
    from ..products import config

    prod = config.catalog().products.get(product)
    return prod.view_kind if prod else "依据"


# ---- 读库 ----

def supply_rows(db: Session, today: date, rules: Rules) -> list[Supply]:
    from ..models import KbChunk, KbItem, KbVersion

    # #1652：空列表（入库默认值 "[]"）在库里先滤掉，不整行读出再丢（组合视图每请求一次，知识条目多数没挂控制项）；
    # 其他写法的空列表仍由下面的 if 兜底
    items = [i for i in db.scalars(select(KbItem).where(KbItem.control_ids.is_not(None),
                                                        cast(KbItem.control_ids, String) != "[]")) if i.control_ids]
    vids = [i.current_version_id for i in items if i.current_version_id]
    # #1172：还没有现行版本的条目取候选影子期版本，只单列计数（state=candidate），不算可用
    shadow = {v.item_id: v for v in db.scalars(select(KbVersion).where(
        KbVersion.item_id.in_([i.id for i in items if not i.current_version_id]), KbVersion.status == "candidate"))}
    vids += [v.id for v in shadow.values()]
    if not vids:
        return []
    vers = {v.id: v for v in db.scalars(select(KbVersion).where(KbVersion.id.in_(vids)))}
    chunked = set(db.scalars(select(KbChunk.version_id).where(KbChunk.version_id.in_(vids)).distinct()))
    out: list[Supply] = []
    for i in items:
        v = vers.get(i.current_version_id or 0) or shadow.get(i.id)
        if v is None or i.retired or i.frozen_by is not None or v.id not in chunked:
            continue
        s = supply_of(i, v, today, rules)
        out.append(s if i.current_version_id else replace(s, state="candidate"))
    return out


def supply_of(i: Any, v: Any, today: date, rules: Rules) -> Supply:
    """一条条目（KbItem + 现行 KbVersion）的对账要素：时效、可信、冲突、适用范围。"""
    from .gap_loop import RECHECK

    void = v.ref_status in VOID or (v.repeal_date is not None and v.repeal_date <= today)
    if void or v.recheck_state in RECHECK:           # 六期 B81：过了复审日不再直接算过时，到期复核出异常才标待复查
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


def _fabricated(db: Session, days: int) -> int:
    from ..services import indicators

    end = utcnow()
    return sum(s.fabricated for s in indicators._signed(db, end - timedelta(days=days), end, None))


class Engine:
    """一次对账的共享输入（规则、需求、供给、映射、本体），供 overview / cell / 快照共用。"""

    def __init__(self, db: Session, base: Path | None = None, notfound: Iterable[str] | None = None) -> None:
        from . import ontology, slot_findable, slot_spec

        self.db, self.base = db, base
        self.rules = load_rules(base)
        self.demands = demands(base)
        self.supply = supply_rows(db, utcnow().date(), self.rules)
        self.onto = ontology.load(base)
        _, mappings = slot_spec._load(slot_spec._root(base))
        self.frameworks = mappings.get("frameworks") or {}
        self._clauses = lambda ref, ind, jur: slot_spec.clauses_for(ref, ind, jur, base=base)
        self._cache: dict[tuple[str, str, str], dict[str, Any]] = {}
        # B79：找不到的槽位键；缺省读最近一份快照（检测每天随快照跑一次，页面不现查检索）
        self.notfound = slot_findable.latest(db) if notfound is None else frozenset(notfound)

    def domain_of(self, ref: str) -> str:
        c = self.onto.controls.get(".".join(ref.split(".")[:3]))
        return c.domain_key if c else ""

    def run(self, product: str, industry: str, jurisdiction: str) -> dict[str, Any]:
        key = (product, industry, jurisdiction)
        if key not in self._cache:
            self._cache[key] = reconcile(self.demands[product], self.supply, industry, jurisdiction, self._clauses,
                                         self.frameworks, self.rules, self.domain_of, self.notfound)
        return self._cache[key]

    def combo(self, industry: str | None = None, region: str | None = None) -> tuple[str, str]:
        """所选 行业 × 地域（X21）：没选的取默认组合。"""
        _, ind, jur = default_combo(self.rules, self.db)
        return industry or ind, region_code(region) or jur

    def scopes(self) -> list[tuple[str, str]]:
        """补齐排序与筛选项覆盖的 行业 × 地域：reconcile.contexts 加默认组合（去重、保序）。"""
        _, ind, jur = default_combo(self.rules, self.db)
        return list(dict.fromkeys([*self.rules.contexts, (ind, jur)]))


def overview(db: Session, product: str | None = None, industry: str | None = None, region: str | None = None,
             base: Path | None = None, notfound: Iterable[str] | None = None) -> dict[str, Any]:
    """GET /api/kb/health/overview 的数据（口径 v3.4 X21）：所选 行业 × 地域（没选取默认组合）下每产品可写率、
    需求已定义率、依据层可用率，热力图格，横幅，趋势。首屏大数 writable_rate = 所选产品（没选取默认组合的产品）。"""
    from . import health_snapshot

    eng = Engine(db, base, notfound)
    combo = default_combo(eng.rules, eng.db)
    ind, jur = eng.combo(industry, region)
    head = product.upper() if product else combo[0]
    prods = [p for p in sorted(eng.demands) if not product or p == product.upper()]
    rows, heat, runs = [], {}, {}
    kinds = {p: _view_kind(p) for p in prods}
    basis_ok = basis_all = 0
    for p in prods:
        r = runs[p] = eng.run(p, ind, jur)
        rows.append({"product": p, "industry": ind, "jurisdiction": jur, "rate": r["rate"],
                     "defined_rate": r["defined_rate"], "basis_rate": r["basis_rate"]})
        basis_ok += r["basis_ok"]
        basis_all += r["basis_slots"]
        heat[p] = {}
        for d in eng.onto.domains:
            c = r["cells"].get(d.key)
            if c is None:
                heat[p][d.key] = {"status": "grey", "ok": 0, "weak": 0, "missing": 0}
                continue
            heat[p][d.key] = {"status": c["status"], **{s: c[s] for s in STATES},
                              "chapters": {k: c["chapters"].get(k, 0) for k in CHAPTER[:3]},
                              "reasons": {k: c["reasons"][k] for k in REASONS if c["reasons"].get(k)}}
    days = eng.rules.fabricated_days
    fab = _fabricated(db, days)
    basis_rate = round(100 * basis_ok / basis_all) if basis_all else None
    banners = []
    if fab:
        banners.append({"key": "fabricated", "text": f"近 {days} 天签署交付件有编造条款号 {fab} 次"})
    if basis_rate is not None and basis_rate < eng.rules.basis_banner_rate:
        banners.append({"key": "basis_rate",
                        "text": f"依据层可用率 {basis_rate}% 低于 {eng.rules.basis_banner_rate}%"})
    trend = health_snapshot.trend_v33(db, product=product)
    pct = lambda a, b: round(100 * a / b) if b else None  # noqa: E731
    for b in banners:
        b["kind"] = b["key"]
    if head not in runs and head in eng.demands:
        runs[head] = eng.run(head, ind, jur)
    from . import gap_board

    head_cells = runs[head]["cells"] if head in runs else {}
    grid = [{"domain": d.key, "layers": {lay: _grid_cell(head_cells.get(d.key), lay) for lay in GRID_LAYERS}}
            for d in eng.onto.domains]
    base_heat = _base_heat(db)
    return {"rules_version": eng.rules.version,
            # #2620（总成 6.2 ①状态行、页脚“快照时间”）：本次对账算出的时间（UTC ISO）
            "updated_at": utcnow().isoformat(timespec="seconds"),
            # #2620（6.2 ③雷达注脚原因四类计数）：主热图各格原因条数按类合计，前端不再累加
            "reason_counts": {k: sum(int((c.get("reasons") or {}).get(k, 0)) for r in grid for c in r["layers"].values())
                              for k in REASONS},
            "filter": {"product": product or "", "industry": industry or "", "region": region or ""},
            "domains": [{"key": d.key, "name": d.name} for d in eng.onto.domains],
            "products": rows, "heat": heat, "basis_rate": basis_rate, "fabricated": fab, "banners": banners,
            "trend": _month_fill(db, _page_trend(trend)), "trend_v33": trend,
            # ---- 以下为 A64 健康总览页面字段（frontend/src/kbHealth.js 的接口约定），与上面同一份对账结果 ----
            "writable_rate": runs[head]["rate"] if head in runs else None,
            "basis_target": eng.rules.basis_banner_rate,      # K3：依据层可用率常驻指标门槛（同横幅线）
            "writable_rate_all": pct(sum(runs[p]["writable"] for p in prods), sum(runs[p]["defined"] for p in prods)),
            # #905：按格子算（已定义格 ÷ 全部格），与图例“需求未定义 N 格”同一口径；没有新格式槽位的产品计 0
            "defined_rate": pct(sum(c["status"] != "grey" for r in heat.values() for c in r.values()),
                                sum(len(r) for r in heat.values())),
            "combo": {"product": head, "industry": ind, "region": region_name(jur),
                      "is_default": (head, ind, jur) == combo},
            "filters": _filters(eng, combo),
            # #2565（总成 6.2 ③主热图）：所选组合（产品 × 行业 × 地域）下 12 域 × 4 层四态（writable / weak / blocked /
            # grey=未定义）与原因四类计数；“先补这几格”与缺口列表同一数据源、同一排序（gap_board.priority）
            "grid_layers": list(GRID_LAYERS),
            "grid": grid,
            "focus": gap_board.focus(db, gap_board._recon(db, eng), product=head, industry=ind, region=jur),
            "applied": {"industry": ind, "region": region_name(jur),
                        "product": product.upper() if product else "全部"},
            # A191（#1433）：domain_rates 给健康总览雷达，按格 可写章节 / 影响章节，前端不另算
            "cells": [{"product": p, "rate": r["rate"], "domains": {k: _chapter_counts(v) for k, v in heat[p].items()},
                       "domain_rates": {k: _domain_rate(v) for k, v in heat[p].items()},
                       # #2620（6.2 ③雷达虚线“30 天前”）：BASE_DAYS 天前（含）最近一份快照的同口径各域可写率；没有快照为 None
                       "domain_rates_base": ({k: _domain_rate(v) for k, v in base_heat[p].items()}
                                             if base_heat is not None and p in base_heat else None),
                       "view_kind": kinds[p]}
                      for p, r in zip(prods, rows, strict=True)],
            # O8：所选视角为能力的产品，同一份槽位再按能力项展开一行（格子形状同 cells.domains）
            "views": [{"product": p, "view_kind": kinds[p],
                       "nodes": [{"key": c["key"], "name": c["name"], "ref": c["ref"], "counts": _chapter_counts(c)}
                                 for c in capability_cells(runs[p], eng.onto)]}
                      for p in prods if kinds[p] == "能力"]}


GRID_LAYERS = ("依据", "方法", "实践", "样例")
BASE_DAYS = 30


def _base_heat(db: Session) -> dict[str, Any] | None:
    """BASE_DAYS 天前（含）最近一份快照里的热力图格（snapshot_data 的 heat，产品 → 域 → 格）。"""
    from ..models.kb import KbHealthSnapshot
    from .health_snapshot import V33

    s = db.scalar(select(KbHealthSnapshot).where(KbHealthSnapshot.snap_date <= utcnow().date() - timedelta(days=BASE_DAYS))
                  .order_by(KbHealthSnapshot.snap_date.desc()).limit(1))
    heat = ((s.cells or {}).get(V33) or {}).get("heat") if s is not None else None
    return heat if isinstance(heat, dict) else None


def _grid_cell(c: Mapping[str, Any] | None, layer: str) -> dict[str, Any]:
    st = ((c or {}).get("layers") or {}).get(layer)
    if st is None:
        return {"status": "grey"}
    why = ((c or {}).get("layer_reasons") or {}).get(layer) or {}
    return {"status": st, **({"reasons": {k: why[k] for k in REASONS if why.get(k)}} if why else {})}


def region_code(region: str | None) -> str | None:
    """页面传显示名（中国大陆）或代码（CN）都认，内部统一用代码。"""
    if not region:
        return region
    return next((k for k, v in REGION_NAMES.items() if v == region), region)


def region_name(code: str) -> str:
    return REGION_NAMES.get(code, code)


def _filters(eng: Engine, combo: tuple[str, str, str]) -> dict[str, Any]:
    scopes = eng.scopes()
    return {"industries": sorted({i for i, _ in scopes}), "regions": [region_name(j) for j in sorted({j for _, j in scopes})],
            "products": sorted(eng.demands),
            "default": {"product": combo[0], "industry": combo[1], "region": region_name(combo[2])}}


def _chapter_counts(h: Mapping[str, Any]) -> dict[str, int]:
    """热力图格 → 页面计数（章）：可写 / 勉强 / 不能写；灰格只给 undefined。"""
    if h.get("status") == "grey":
        return {"undefined": 1}
    ch = h.get("chapters") or {}
    why = h.get("reasons") or {}
    return {"writable": ch.get("writable", 0), "weak": ch.get("weak", 0), "blocked": ch.get("blocked", 0),
            "reasons": {PAGE_REASON[k]: why[k] for k in REASONS if why.get(k)}}


def _domain_rate(h: Mapping[str, Any]) -> int | None:
    """各域可写率（A191）：该格 可写章节 / 影响章节，与热力图格大字同源；灰格、没有影响章节为 None。"""
    if h.get("status") == "grey":
        return None
    ch = h.get("chapters") or {}
    n = sum(ch.get(k, 0) for k in CHAPTER[:3])
    return round(100 * ch.get("writable", 0) / n) if n else None


def _page_trend(trend: Mapping[str, Any]) -> dict[str, Any]:
    """trend_v33 → 页面趋势：每点取各产品可写率平均；口径变更看 rules_version 与本体版本（B76）；预计达标取合并序列的旬区间。"""
    from . import health_snapshot

    pts = []
    for p in trend.get("points") or []:
        rates = [v["rate"] for v in p["products"].values() if v.get("rate") is not None]
        if rates:
            note = "、".join(t for t, on in (("规则变更", p.get("rules_changed")), ("本体升版", p.get("ontology_changed"))) if on)
            if p.get("rules_changed") and p["rules_version"] in RULE_NOTES:       # B78：v3.4 口径标记
                note = f"{note}：{RULE_NOTES[p['rules_version']]}"
            defined = [v["defined_rate"] for v in p["products"].values() if v.get("defined_rate") is not None]
            pts.append({"date": p["date"], "rate": round(sum(rates) / len(rates)), "rules_version": p["rules_version"],
                        "defined_rate": round(sum(defined) / len(defined)) if defined else None,
                        "ontology_version": p.get("ontology_version", ""), "note": note})
    ol = health_snapshot.outlook([{"date": p["date"], "products": {"ALL": {"rate": p["rate"]}}} for p in pts]).get("ALL", {})
    return {"points": pts, "eta": ol.get("eta"), "target": health_snapshot.TARGET_RATE,
            "slowing": ol.get("trend") == "放缓", "forecast": _forecast(pts)}


FORECAST_N = 2   # #2620 预计线：在最后一点之后再画几个点


def _forecast(pts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """#2620（演示缺口页“预计”虚线）：取最近 7 点的日均变化线性外推 FORECAST_N 点，间隔同最后两点，封顶 100、不低于 0。
    前端只渲染，不自己算。点不足 2 个返回空表。"""
    tail = pts[-7:]
    if len(tail) < 2:
        return []
    d0, d1 = date.fromisoformat(tail[0]["date"]), date.fromisoformat(tail[-1]["date"])
    step = max((d1 - date.fromisoformat(tail[-2]["date"])).days, 1)
    slope = (tail[-1]["rate"] - tail[0]["rate"]) / max((d1 - d0).days, 1)
    return [{"date": (d1 + timedelta(days=step * i)).isoformat(),
             "rate": max(0, min(100, round(tail[-1]["rate"] + slope * step * i)))} for i in range(1, FORECAST_N + 1)]


def _month_fill(db: Session, trend: dict[str, Any]) -> dict[str, Any]:
    """#2040 v10“本月补齐进度”：每个趋势点写当月 1 日至该日已补齐（published / collected 关闭）的缺口数 fill，
    另给本月至今 fill_month。只数缺口，不含内容。"""
    from ..models import KbGap
    from . import gap_board

    pts = trend.get("points") or []
    today = utcnow().date()
    start = min([date.fromisoformat(p["date"]).replace(day=1) for p in pts] + [today.replace(day=1)])
    closed = [d for d in (aware(c).date() for c in db.scalars(select(KbGap.closed_at).where(  # type: ignore[union-attr]
        KbGap.status == "closed", KbGap.close_reason.in_(gap_board.DONE), KbGap.closed_at.is_not(None))) if c is not None)
        if d >= start]

    def upto(d: date) -> int:
        return sum(1 for c in closed if d.replace(day=1) <= c <= d)

    for p in pts:
        p["fill"] = upto(date.fromisoformat(p["date"]))
    return {**trend, "fill_month": upto(today)}


def cell(db: Session, product: str, domain: str, industry: str | None = None, region: str | None = None,
         base: Path | None = None) -> dict[str, Any] | None:
    """GET /api/kb/health/cell 的数据：该产品该域涉及的章节 → 槽位三态、原因、依据条款 n/m、去补入口。产品不存在返回 None。"""
    eng = Engine(db, base)
    product = product.upper()
    region = region_code(region)
    if product not in eng.demands:
        return None
    out, layers = [], {}
    for i, j in [eng.combo(industry, region)]:
        r = eng.run(product, i, j)
        layers = (r["cells"].get(domain) or {}).get("layers", {})
        out.append({"industry": i, "jurisdiction": j, "chapters": domain_chapters(r, domain, eng.domain_of)})
    name = next((d.name for d in eng.onto.domains if d.key == domain), "")
    return {"product": product, "domain": domain, "domain_name": name, "rules_version": eng.rules.version,
            # #2040 v10 四态 · 域 × 层：该格按知识层的状态（writable / weak / blocked）；不放总览首屏（G12 字节预算）
            "layers": layers, "contexts": out, **_page_cell(out, eng.rules.card_minutes)}


def domain_chapters(r: Mapping[str, Any], domain: str, domain_of: Callable[[str], str]) -> list[dict[str, Any]]:
    """该域涉及的章节；#2403：章节状态只按落在该域的槽位判，与热力图格、ch_by_domain 同口径。"""
    out = []
    for ch in r["chapter_list"]:
        slots = [s for s in ch["slots"] if domain_of(s["checkpoint"]) == domain]
        if slots:
            out.append({"chapter": ch["chapter"], "title": ch["title"], "status": chapter_status(slots),
                        "slots": [_explain(s) for s in slots]})
    return out


CELL_BRIEF = ("product", "domain", "domain_name", "rules_version", "state", "scope", "chapters", "reasons", "note")


def cell_brief(full: Mapping[str, Any]) -> dict[str, Any]:
    """#2236（总成 6.2 第 4 条）：顾问、项目经理点格只看状态和受影响章节——只留章节名与原因计数，不出槽位、条款与去补入口。"""
    return {k: full[k] for k in CELL_BRIEF if k in full}


SLOT_LAYER = meta.LAYER_KEYS
PAGE_STATE = {"writable": "writable", "weak": "weak", "blocked": "blocked", "grey": "undefined"}
PAGE_FILL = {"依据": "collect", "方法": "intake", "实践": "expert", "样例": "expert", meta.INDUSTRY_LAYER: "collect"}


def _page_reason(s: Mapping[str, Any]) -> str:
    if s.get("effective") and s["state"] == "weak":
        return "upcoming"
    rs = s.get("reasons") or []
    return "missing" if "none" in rs or not rs else PAGE_REASON[rs[0]]


def _page_cell(ctxs: list[dict[str, Any]], minutes: int = 15) -> dict[str, Any]:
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
             "minutes": minutes, "fill": "expert"} for s in gaps if s["layer"] in ("实践", "样例")]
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
    """存进每日快照的精简版（只存数值、编号与状态）：默认组合的 行业 × 地域 下每产品三个率与热力图格。"""
    from . import slot_findable

    notfound = slot_findable.run(db, Engine(db, base, ()))     # B79：每天一次，先测找不到再对账
    ov = overview(db, base=base, notfound=notfound)
    return {"rules_version": ov["rules_version"], "basis_rate": ov["basis_rate"], "fabricated": ov["fabricated"],
            "combo": ov["combo"],
            "products": {r["product"]: {k: r[k] for k in ("rate", "defined_rate", "basis_rate")}
                         for r in ov["products"]},
            "heat": ov["heat"], "slots": demand_discovery.carry(db, base),   # B72：槽位指纹，防刷绿基线
            slot_findable.KEY: notfound}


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


def collect_gaps(runs: Iterable[tuple[str, Mapping[str, Any], bool]], frameworks: Mapping[str, Any],
                 rules: Rules, domain_of: Callable[[str], str] | None = None) -> tuple[list[dict[str, Any]], set[str]]:
    """对账结果 → 缺口清单（口径 v3.4 X21）。runs：（产品，对账结果，是否默认组合或本项目组合）。
    严重度 = 受益章节逐章按槽位计：必填（依据层同必填）2、可选 1；不是默认组合的 行业 × 地域 再乘兜底 0.5；
    同一章同一范围取最重，不同范围各算一次；排序值 = 严重度合计 ÷ 预估工时（按层），不再乘项目需求。
    依据层按条款清单逐条，同一框架合成一个缺口；缺映射的检查点不出缺口（线 2 补映射，B71 报告可查）。
    返回（缺口，本次看过的全部键）。urgency 与 gap 同值（缺口池信号强度沿用）。
    #2444：传 domain_of 时 domains 给涉及的域键（月度计划按 域 · 层 汇总），不传为空。"""
    acc: dict[str, dict[str, Any]] = {}
    seen: set[str] = set()
    sev = rules.severity

    def add(key: str, layer: str, product: str, ch: Mapping[str, Any], ctx: tuple[str, str, str], weight: float,
            what: str, reasons: Iterable[str] = (), checkpoint: str = "") -> None:
        g = acc.setdefault(key, {"key": key, "layer": layer, "products": set(), "chapters": {}, "what": set(),
                                 "red": False, "reasons": set(), "domains": set()})
        if domain_of and (dom := domain_of(checkpoint)):
            g["domains"].add(dom)
        g["reasons"].update(reasons)
        g["products"].add(product)
        g["red"] = g["red"] or ch["status"] == "blocked"      # 六期 B50：有不能写的章节（红格）
        cid = (ctx, f"{product}:{ch['chapter']}")
        g["chapters"][cid] = max(g["chapters"].get(cid, 0.0), weight)
        g["what"].add(what)

    for product, r, main in runs:
        ctx = (product, str(r["industry"]), str(r["jurisdiction"]))
        scope = 1.0 if main else sev["fallback"]
        for ch in r["chapter_list"]:
            for s in ch["slots"]:
                w = (sev["required"] if s.get("required") or s["layer"] == "依据" else sev["optional"]) * scope
                if s["layer"] == "依据":
                    for c in s.get("clauses", []):
                        k = basis_key(c["fw"], frameworks)
                        seen.add(k)
                        if c["state"] != "ok":
                            add(k, "依据", product, ch, ctx, w, f"{c['fw']} {c['clause']}", c.get("reasons", ()), s["checkpoint"])
                    continue
                k = slot_key(product, s["slot"])
                seen.add(k)
                if s["state"] != "ok":
                    add(k, s["layer"], product, ch, ctx, w, s["checkpoint"], s.get("reasons", ()), s["checkpoint"])
    out = []
    for g in acc.values():
        gap = round(sum(g["chapters"].values()), 2)
        hours = rules.hours[g["layer"]]
        out.append({"key": g["key"], "layer": g["layer"], "products": sorted(g["products"]),
                    "chapters": sorted({c for _, c in g["chapters"]})[:MAX_LIST], "what": sorted(g["what"])[:MAX_LIST],
                    "gap": gap, "urgency": gap, "hours": hours, "sort": round(gap / hours, 2), "red": g["red"],
                    "reasons": [x for x in REASONS if x in g["reasons"]], "domains": sorted(g["domains"])})
    out.sort(key=lambda g: (-g["sort"], g["key"]))
    return out, seen


GAP_STATUS = {"blocked": "不能写", "weak": "勉强"}


def gap_status(g: Mapping[str, Any] | None) -> dict[str, Any]:
    """一个缺口的状态与原因（总成 6.0 第 4 条“一个缺口一个源”）：缺口与补齐、项目全景准备度卡等各页都只读这一处。
    状态：影响章节里有不能写的 → 不能写，否则勉强（缺口只来自非可用槽位，不会是可写）；原因只用四类（没有 / 过时 / 不可信 / 找不到）。
    待认可（6.0 第 3 条 D2）：实践层、勉强、原因只有“不可信”——已发布待专家认可，进后补清单、不算阻塞。对不上对账的给空。"""
    if not g:
        return {"status": "", "status_label": "", "reasons": [], "reason_label": "", "endorse_pending": False}
    status = "blocked" if g.get("red") else "weak"
    reasons = [x for x in REASONS if x in (g.get("reasons") or ())]
    pending = g.get("layer") == "实践" and status == "weak" and reasons == ["untrusted"]
    return {"status": status, "status_label": GAP_STATUS[status], "reasons": reasons,
            "reason_label": "、".join(REASONS[x] for x in reasons), "endorse_pending": pending}


def _gap_runs(eng: Engine) -> list[tuple[str, dict[str, Any], bool]]:
    """全局补齐：每个产品在 reconcile.contexts 加默认组合的每个 行业 × 地域 上对账；默认组合为主，其余乘兜底。"""
    combo = default_combo(eng.rules, eng.db)
    return [(p, eng.run(p, i, j), (p, i, j) == combo) for p in sorted(eng.demands) for i, j in eng.scopes()]


def gap_list(db: Session, base: Path | None = None) -> tuple[list[dict[str, Any]], set[str]]:
    """缺口池的唯一来源（B41 feed、B45 排序共用）：每个产品按 v5.0 范围的 行业 × 地域 对账，默认组合为主。"""
    eng = Engine(db, base)
    return collect_gaps(_gap_runs(eng), eng.frameworks, eng.rules, eng.domain_of)


def fills(s: Supply, gap: Mapping[str, Any]) -> bool:
    """这条条目（认可发布后）能不能补这个缺口：类型属该层；依据层文号或文件名含框架名，方法、实践层覆盖缺口的检查点。"""
    if s.doc_type not in meta.KNOWLEDGE_LAYERS.get(gap["layer"], ()):
        return False
    if gap["layer"] == "依据":
        return bool(_norm(gap["key"])) and _norm(gap["key"]) in s.ref_text
    return any(s.covers(w) for w in gap["what"])


def approval_gains(db: Session, versions: Iterable[Any], base: Path | None = None) -> tuple[dict[int, float], int | None]:
    """v3.3 第 4 波（替代旧就绪度的“认可后提升”）：待认可版本 → 认可后能补上的对账缺口排序值之和（严重度 ÷ 工时），
    另给默认组合的可写率（%）。同一口径、同一份缺口清单，专家审核排序与补齐排序一致。"""
    eng = Engine(db, base)
    runs = _gap_runs(eng)
    gaps, _ = collect_gaps(runs, eng.frameworks, eng.rules)
    today = utcnow().date()
    out: dict[int, float] = {}
    for v in versions:
        s = supply_of(v.item, v, today, eng.rules)
        out[v.id] = round(sum(g["sort"] for g in gaps if fills(s, g)), 2)
    main = next((r for _, r, m in runs if m), None)
    return out, main["rate"] if main else None
