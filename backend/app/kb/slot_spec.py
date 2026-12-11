"""六期知识中心 v3.3 第 1 波：槽位新格式校验（C10/B65）与依据条款清单（B71）。docs/知识健康口径v3.3.md 第三节第 1 层。

- 槽位新格式 = 检查点 × 知识层 × 适用范围（products/*.yaml 步骤 slots 写 checkpoint、layer、scope，config.parse_slots 管格式）；
  `check_slots` 再对照控制项清单（knowledge/controls/v0.yaml）核对：检查点存在、适用范围落在控制项的行业与辖区内，
  并按产品统计新、旧格式槽位数（完成标志：SOC、IRE 旧格式为 0 且无问题）。
- 依据条款清单 `basis_clauses`：由映射表（mappings_v0.yaml）穷举 检查点 × 行业 × 地域 对应的条款，逐条核对、不按条数；
  框架按 scope（辖区、行业、部署形态）筛，basis: false 的国际方法框架只作方法参考、不进清单；映射行可写 checkpoints 收窄到检查点，
  不写即覆盖该控制项全部检查点（挂载先到控制项，逐步细化）。适用却一条条款都没有的检查点报“缺映射”。
- 纯读文件，不连数据库、不调模型；B70 对账、kb-builder、采集按清单补都取这里。
资质边界：条款清单只用于差距分析定位依据，不代表测评或认证的判定。
"""
from __future__ import annotations

from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.core.yamlx import yaml_load

CONTROLS_FILE = Path("knowledge") / "controls" / "v0.yaml"
MAPPINGS_FILE = Path("knowledge") / "controls" / "mappings_v0.yaml"
GENERIC = "通用"
SCOPE_CTX = {"industries": "industry", "jurisdictions": "jurisdiction", "deployments": "deployment"}


def _read(path: Path) -> dict[str, Any]:
    return yaml_load(path.read_text(encoding="utf-8")) or {}


def _root(base: Path | None) -> Path:
    from ..products.config import catalog_dir

    return base or catalog_dir()


@lru_cache(maxsize=4)
def _load(root: Path) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    catalog, mappings = _read(root / CONTROLS_FILE), _read(root / MAPPINGS_FILE)
    return {str(c["id"]): c for c in catalog.get("controls") or []}, mappings


def _split(ref: str) -> tuple[str, str]:
    """SOC.ORG.01.a → (SOC.ORG.01, a)；SOC.ORG.01 → (SOC.ORG.01, '')。"""
    parts = ref.split(".")
    return (".".join(parts[:3]), parts[3]) if len(parts) == 4 else (ref, "")


def _checkpoint_ids(control: Mapping[str, Any]) -> list[str]:
    return [str(cp.get("id")) for cp in control.get("checkpoints") or []]


def control_applies(control: Mapping[str, Any], industry: str, jurisdiction: str) -> bool:
    """控制项在该行业 × 地域是否适用：industries 含“通用”或该行业；applicability 写了辖区的须落在内。"""
    inds = control.get("industries") or [GENERIC]
    if GENERIC not in inds and industry not in inds:
        return False
    app = control.get("applicability") or {}
    return not (app.get("industries") and industry not in app["industries"]) and not (
        app.get("jurisdictions") and jurisdiction not in app["jurisdictions"])


def _fw_in_scope(fw: Mapping[str, Any], ctx: Mapping[str, str]) -> bool:
    if fw.get("basis") is False:
        return False
    scope = fw.get("scope") or {}
    return all(ctx.get(SCOPE_CTX[k], "") in v for k, v in scope.items() if v and k in SCOPE_CTX)


def clauses_for(ref: str, industry: str, jurisdiction: str, *, deployment: str = "",
                base: Path | None = None) -> list[dict[str, Any]]:
    """某控制项或检查点在该行业 × 地域的依据条款清单（控制项不适用时为空）。"""
    controls, mappings = _load(_root(base))
    cid, cp = _split(ref)
    control = controls.get(cid)
    if control is None or not control_applies(control, industry, jurisdiction):
        return []
    fws = mappings.get("frameworks") or {}
    ctx = {"industry": industry, "jurisdiction": jurisdiction, "deployment": deployment}
    out = []
    for r in (mappings.get("mappings") or {}).get(cid) or []:
        fw = fws.get(r.get("fw")) or {}
        if not _fw_in_scope(fw, ctx) or (cp and r.get("checkpoints") and cp not in r["checkpoints"]):
            continue
        out.append({"fw": r["fw"], "framework": fw.get("name", ""), "version": str(fw.get("version", "")),
                    "clause": str(r["clause"]), "rel": r.get("rel", ""), "strength": r.get("strength", 0)})
    return out


def basis_clauses(product: str, industry: str, jurisdiction: str, *, deployment: str = "",
                  base: Path | None = None) -> dict[str, Any]:
    """B71：产品 × 行业 × 地域的依据条款清单，到检查点；缺映射的单列。"""
    root = _root(base)
    controls, _ = _load(root)
    items, missing, skipped = [], [], 0
    for cid, c in controls.items():
        if c.get("product") != product:
            continue
        if not control_applies(c, industry, jurisdiction):
            skipped += len(_checkpoint_ids(c))
            continue
        for cp in _checkpoint_ids(c):
            ref = f"{cid}.{cp}"
            clauses = clauses_for(ref, industry, jurisdiction, deployment=deployment, base=root)
            items.append({"checkpoint": ref, "control": cid, "name": c.get("name", ""), "clauses": clauses})
            if not clauses:
                missing.append(ref)
    return {"product": product, "industry": industry, "jurisdiction": jurisdiction, "deployment": deployment,
            "checkpoints": len(items), "clauses": sum(len(i["clauses"]) for i in items),
            "missing": missing, "not_applicable": skipped, "items": items}


def check_slots(base: Path | None = None) -> tuple[list[str], dict[str, dict[str, int]]]:
    """槽位新格式对照控制项清单的问题清单与按产品统计（new 新格式 / old 旧格式）。格式错误由 config.validate 报。"""
    from ..products import config

    root = _root(base)
    controls, mappings = _load(root)
    problems: list[str] = []
    for cid, rows in (mappings.get("mappings") or {}).items():
        known = _checkpoint_ids(controls.get(cid) or {})
        for r in rows:
            bad = [x for x in r.get("checkpoints") or [] if x not in known]
            if bad:
                problems.append(f"映射 {cid} → {r.get('fw')} {r.get('clause')}：检查点 {bad} 不存在")
    stats: dict[str, dict[str, int]] = {}
    for prod in config.load(root).products.values():
        st = stats.setdefault(prod.code, {"new": 0, "old": 0})
        for step in prod.chain:
            for s in step.slots:
                where = f"{prod.code} {step.key} 槽位 {s['id']}"
                if "checkpoint" not in s:
                    st["old"] += 1
                    continue
                st["new"] += 1
                cid, cp = _split(s["checkpoint"])
                c = controls.get(cid)
                if c is None:
                    problems.append(f"{where}：控制项 {cid} 不在控制项清单里")
                    continue
                if cp and cp not in _checkpoint_ids(c):
                    problems.append(f"{where}：{cid} 没有检查点 {cp}")
                inds = c.get("industries") or [GENERIC]
                bad = [x for x in s.get("scope", {}).get("industries", []) if GENERIC not in inds and x not in inds]
                if bad:
                    problems.append(f"{where}：适用行业 {bad} 超出控制项 {cid} 的行业 {inds}")
                jur = (c.get("applicability") or {}).get("jurisdictions") or []
                badj = [x for x in s.get("scope", {}).get("jurisdictions", []) if jur and x not in jur]
                if badj:
                    problems.append(f"{where}：适用辖区 {badj} 超出控制项 {cid} 的辖区 {jur}")
    return problems, stats
