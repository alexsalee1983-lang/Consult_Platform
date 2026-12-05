"""六期 #751 C10/B65：SOC、IRE 槽位 v3.3 新格式（检查点 × 知识层 × 适用范围；依据层留条款清单）。

只校验配置内容（产品配置 slots、控制项清单、映射表），不依赖数据库。条款清单的穷举写法与 B71 约定一致：
依据层槽位在每个“行业 × 地域”上 = 槽位检查点所属控制项（按控制项适用范围过滤）× 映射里
框架类型等于槽位类型、框架地域与行业落在该格里的条款。B71 程序由开发线 1 实现，这里的 `clause_list` 是参照实现。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
CATALOG = ROOT / "knowledge" / "controls" / "v0.yaml"
MAPPINGS = ROOT / "knowledge" / "controls" / "mappings_v0.yaml"
PRODUCTS = ("soc", "ire")

LAYER_OF_TYPE = {
    "SRC": "依据", "REF": "依据", "ENF": "依据",
    "MTD": "方法", "TPL": "方法", "MAP": "方法", "BMK": "方法", "POL": "方法", "RAR": "方法", "GLS": "方法",
    "PIT": "实践", "GLD": "实践", "CAS": "实践", "OBJ": "实践",
}
BASIS_KINDS = {"SRC", "REF"}                       # 条款清单只出法规（SRC）与标准（REF）；ENF 执法案例不进清单
JURISDICTIONS = {"CN", "INTL"}                     # INTL：国际框架，不属任何辖区，槽位写 INTL 才纳入清单
INDUSTRIES = {"通用", "银行", "电力"}
GRID = [("银行", "CN"), ("电力", "CN")]           # v5.0 范围：银行、电力 × 中国大陆


@pytest.fixture(scope="module")
def ctx() -> dict[str, Any]:
    catalog = yaml.safe_load(CATALOG.read_text(encoding="utf-8"))
    mappings = yaml.safe_load(MAPPINGS.read_text(encoding="utf-8"))
    products = {p: yaml.safe_load((ROOT / "products" / f"{p}.yaml").read_text(encoding="utf-8")) for p in PRODUCTS}
    return {"controls": {c["id"]: c for c in catalog["controls"]}, "mappings": mappings, "products": products}


def _slots(prod: dict) -> list[dict]:
    return [s for step in prod["chain"] for s in step.get("slots") or []]


def _control_scope(c: dict) -> tuple[set[str], set[str]]:
    app = c.get("applicability") or {}
    inds = set(app.get("industries") or c.get("industries") or ["通用"])
    return inds, set(app.get("jurisdictions") or [])


def _in_scope(inds: set[str], jurs: set[str], industry: str, region: str) -> bool:
    return ("通用" in inds or industry in inds) and (not jurs or region in jurs)


def expand(ctx: dict, selectors: list[str]) -> list[tuple[str, str]]:
    """检查点选择器 → (控制项, 检查点) 列表：`SOC:*` 全产品、`SOC:域名` 一个域、`SOC.ORG.01` 一个控制项、`SOC.ORG.01.a` 一个检查点。"""
    out: list[tuple[str, str]] = []
    for sel in selectors:
        if ":" in sel:
            prod, dom = sel.split(":", 1)
            ctrls = [c for c in ctx["controls"].values() if c["product"] == prod and dom in ("*", c["domain"])]
            out += [(c["id"], cp["id"]) for c in ctrls for cp in c["checkpoints"]]
        elif sel in ctx["controls"]:
            out += [(sel, cp["id"]) for cp in ctx["controls"][sel]["checkpoints"]]
        else:
            cid, cp = sel.rsplit(".", 1)
            assert cid in ctx["controls"] and cp in {x["id"] for x in ctx["controls"][cid]["checkpoints"]}, sel
            out.append((cid, cp))
    return out


def clause_list(ctx: dict, slot: dict, industry: str, region: str) -> set[tuple[str, str, str]]:
    """B71 参照：依据层槽位在 行业 × 地域 上的条款清单 {(控制项, 框架, 条款)}；挂载先到控制项，检查点共用控制项的条款。"""
    fws = ctx["mappings"]["frameworks"]
    out: set[tuple[str, str, str]] = set()
    for cid in {c for c, _ in expand(ctx, slot.get("checkpoints") or [])}:
        if not _in_scope(*_control_scope(ctx["controls"][cid]), industry, region):
            continue
        for r in ctx["mappings"]["mappings"].get(cid, []):
            fw = fws[r["fw"]]
            if fw["kind"] != slot["type"] or region not in fw["jurisdictions"]:
                continue
            if fw.get("industries") and industry not in fw["industries"]:
                continue
            out.add((cid, r["fw"], str(r["clause"])))
    return out


def test_frameworks_tagged(ctx: dict) -> None:
    """每个框架标类型（SRC 法规 / REF 标准）、地域；行业规定标行业，其余不标（= 不限）。"""
    for code, fw in ctx["mappings"]["frameworks"].items():
        assert fw.get("kind") in BASIS_KINDS, code
        assert fw.get("jurisdictions") and set(fw["jurisdictions"]) <= JURISDICTIONS, code
        if code.startswith(("BNK_", "PBOC_")):
            assert fw.get("industries") == ["银行"], code
        elif code.startswith("PWR_"):
            assert fw.get("industries") == ["电力"], code
        else:
            assert "industries" not in fw, code


def test_industry_controls_scoped_to_cn(ctx: dict) -> None:
    """SOC、IRE 行业项写明适用范围（行业 + 中国大陆）；通用项不限地域。"""
    for cid, c in ctx["controls"].items():
        if c["product"] not in ("SOC", "IRE"):
            continue
        inds, jurs = _control_scope(c)
        if ".BNK." in cid or ".PWR." in cid:
            assert inds == {"银行" if ".BNK." in cid else "电力"} and jurs == {"CN"}, cid
        else:
            assert inds == {"通用"} and not jurs, cid


@pytest.mark.parametrize("product", PRODUCTS)
def test_slots_new_format(ctx: dict, product: str) -> None:
    """每个槽位：层与类型一致；适用范围合法；检查点选择器都能解析到控制项清单；依据层留条款清单位置。"""
    prod = ctx["products"][product]
    code = prod["code"]
    slots = _slots(prod)
    assert slots
    for s in slots:
        where = f"{product} {s['id']}"
        assert s.get("layer") == LAYER_OF_TYPE[s["type"]], where
        scope = s.get("scope") or {}
        assert set(scope) == {"industries", "jurisdictions"}, where
        assert scope["industries"] and set(scope["industries"]) <= INDUSTRIES, where
        assert set(scope["jurisdictions"]) <= JURISDICTIONS, where
        assert not ("通用" in scope["industries"] and len(scope["industries"]) > 1), where
        sel = s.get("checkpoints")
        if sel is not None:
            assert isinstance(sel, list) and sel, where
            assert all(x.startswith(code) for x in sel), where
            assert expand(ctx, sel), where
        if s["layer"] == "依据":
            assert s.get("clauses") == "mappings", where
            assert sel, f"{where}：依据层槽位须挂检查点"
            assert scope == {"industries": ["银行", "电力"], "jurisdictions": ["CN"]}, where
        else:
            assert "clauses" not in s, where
        if scope["industries"] != ["通用"]:   # 行业专属槽位只挂本行业或通用检查点
            for cid, _ in expand(ctx, sel or []):
                assert _control_scope(ctx["controls"][cid])[0] & (set(scope["industries"]) | {"通用"}), where


@pytest.mark.parametrize("product", PRODUCTS)
def test_basis_clause_lists(ctx: dict, product: str) -> None:
    """B71 参照：依据层槽位在 银行、电力 × 中国大陆 每格条款清单非空；行业规定不串行业；同一槽位银行、电力依据不同。"""
    basis = [s for s in _slots(ctx["products"][product]) if s["layer"] == "依据"]
    assert basis
    for s in basis:
        lists = {g: clause_list(ctx, s, *g) for g in GRID}
        for (ind, reg), cl in lists.items():
            assert cl, f"{product} {s['id']} {ind}×{reg} 条款清单为空"
            other = "PWR_" if ind == "银行" else ("BNK_", "PBOC_")
            assert not [x for x in cl if x[1].startswith(other)], f"{s['id']} {ind} 串了别的行业规定"
            assert all(fw not in ("ISO27001", "CSF", "SP80061") for _, fw, _ in cl), s["id"]
    src = [s for s in basis if s["type"] == "SRC"]
    assert src
    for s in src:
        assert clause_list(ctx, s, "银行", "CN") != clause_list(ctx, s, "电力", "CN"), s["id"]


@pytest.mark.parametrize("product", ["SOC", "IRE"])
def test_generic_controls_carry_industry_basis(ctx: dict, product: str) -> None:
    """v3.3：同一检查点在银行、电力项目里可对应不同依据——每个产品的通用项都挂了银行和电力规定。"""
    fws = ctx["mappings"]["frameworks"]
    for ind in ("银行", "电力"):
        hit = {cid for cid, rows in ctx["mappings"]["mappings"].items()
               if cid.startswith(product + ".") and ".BNK." not in cid and ".PWR." not in cid
               and any(ind in (fws[r["fw"]].get("industries") or []) for r in rows)}
        assert len(hit) >= 4, f"{product} 通用项挂{ind}规定只有 {sorted(hit)}"


def test_industry_specific_slots(ctx: dict) -> None:
    """同一章节在银行、电力项目里要的方法不同：至少一组按行业分开的槽位。"""
    for product in PRODUCTS:
        inds = {i for s in _slots(ctx["products"][product]) for i in s["scope"]["industries"] if s["layer"] != "依据"}
        assert {"银行", "电力"} <= inds, product
