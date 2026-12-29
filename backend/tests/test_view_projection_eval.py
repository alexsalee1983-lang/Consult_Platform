"""六期 #2392：视角投影（总成 v3.5 6.9 第 3 条，AC-onto-03）虚拟样例与评测题校验。

与既有 AC-onto-03 测试的差异：test_ontology_views.py 用合成小本体（A.X.*）核投影与回落，test_f10_acceptance_1875.py 用仓库目录核
“底数一次、挂到的能力项都算”。这里用仓库真实中枢控制项 + 样例自带的虚拟能力项，逐题核精确格子（含强度加权）、四种关系全收、
强度 0 / 11 与关系“相关”在投影场景里拒收、槽位多视角多节点与未登记视角、产品配置 view.view_kind 未登记拒收且热力回落依据。不改业务代码。
"""
from __future__ import annotations

import dataclasses
import re
from pathlib import Path
from typing import Any

import pytest

from app.core.yamlx import yaml_load
from app.kb import controls, ontology
from app.products import config
from app.project import quality
from tests.test_pack_terms import _banned, _hits

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "knowledge/samples/_views"
EVAL = ROOT / "knowledge/eval/view_projection.yaml"
CUSTOMERS = {"BANK-A", "GRID-B", "MFG-C"}
HEAD_KEYS = {"sample", "client", "product", "check", "spec", "why"}
CHECKS = {"project", "relation", "strength", "mount", "kind"}


def _samples() -> dict[str, dict]:
    out = {}
    for p in sorted(DIR.glob("vw-*.md")):
        _, head, body = p.read_text(encoding="utf-8").split("---\n", 2)
        h = yaml_load(head)
        assert set(h) == HEAD_KEYS and h["sample"] == p.stem, p.name
        assert "虚拟" in body and h["check"] in CHECKS and h["client"] in CUSTOMERS, p.name
        out[p.stem] = h
    return out


SS = _samples()
CASES = yaml_load(EVAL.read_text(encoding="utf-8"))


def test_cases_and_samples_one_to_one() -> None:
    ids = [c["id"] for c in CASES]
    assert ids == [f"VW-{i:02d}" for i in range(1, len(ids) + 1)]
    assert sorted(c["sample"] for c in CASES) == sorted(SS)
    for c in CASES:
        assert set(c) == {"id", "check", "sample", "expect", "note"} and c["check"] == SS[c["sample"]]["check"], c["id"]
        assert c["note"].startswith("反例") is (not c["expect"]["ok"]), c["id"]
    for k in CHECKS:
        assert {c["expect"]["ok"] for c in CASES if c["check"] == k} == {True, False}, k


def test_issue_negatives_present() -> None:
    """issue 要求的反例都在：关系“相关”、强度 0 与 11、未登记视角（七期冻结的威胁视角只作反例）。"""
    specs = [SS[c["sample"]]["spec"] for c in CASES if not c["expect"]["ok"]]
    mounts = [m for s in specs for n in s.get("caps") or [] for m in n["mounts"]]
    assert "相关" in {m["rel"] for m in mounts}
    assert {0, 11} <= {m.get("strength") for m in mounts}
    assert any(m["view"] == "威胁" for s in specs for m in s.get("slot_mounts") or [])
    assert any(s.get("product_view_kind") == "威胁" for s in specs)
    assert not any(SS[c["sample"]]["spec"].get("product_view_kind") == "威胁" for c in CASES if c["expect"]["ok"])
    assert "威胁" not in config.PRODUCT_VIEWS and "威胁" not in controls.VIEW_KINDS


def test_text_virtual_no_qualification_no_banned() -> None:
    files = [*sorted(DIR.iterdir()), EVAL]
    for f in files:
        text = f.read_text(encoding="utf-8")
        assert quality.qualification_hits(text) == 0, f.name
        assert not any(w in text for w in controls.FORBIDDEN), f.name
    assert not _hits(files, _banned())


# ---- 求值：只调现有校验与投影函数 ----

def _product_kind(kind: str, tmp: Path, problems: list[str]) -> str | None:
    src = (config.catalog_dir() / "products" / "soc.yaml").read_text(encoding="utf-8")
    text, n = re.subn(r"(?m)^(\s+view_kind:\s*)\S+", lambda m: m.group(1) + kind, src, count=1)
    assert n == 1
    (tmp / "soc.yaml").write_text(text, encoding="utf-8")
    p = config.parse_product(tmp / "soc.yaml", problems)
    return p.view_kind if p else None


def _run(spec: dict[str, Any], tmp: Path) -> tuple[list[str], dict[str, Any]]:
    problems: list[str] = []
    got: dict[str, Any] = {}
    onto = ontology.load()
    if "product_view_kind" in spec:
        got["product_kind"] = _product_kind(spec["product_view_kind"], tmp, problems)
    if "slot_mounts" in spec:
        fmt = config._mounts(config._P("槽位 s1", problems), spec["slot_mounts"])
        if fmt:
            ontology.check_mounts("SOC", {"deliverables": [{"code": "D1", "slots": [{"id": "s1", **fmt}]}]},
                                  onto, problems)
    if "caps" in spec:
        caps = ontology.parse_capabilities({"nodes": spec["caps"]}, onto, problems)
        onto = dataclasses.replace(onto, capabilities=caps)
    if "views" in spec:
        bad = len(problems)
        views = {k: ontology.parse_view(k, v, onto, problems) for k, v in spec["views"].items()}
        if len(problems) == bad:
            calls: list[set[str]] = []

            def base_fn(ids: set[str]) -> dict:
                calls.append(set(ids))
                return {k: v for k, v in spec["base"].items() if k in ids}

            got["heat"] = ontology.heat_by_view(views, spec.get("kinds") or {}, base_fn, onto)
            got["calls"] = calls
    return problems, got


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"])
def test_case(case: dict, tmp_path: Path) -> None:
    problems, got = _run(SS[case["sample"]]["spec"], tmp_path)
    exp = case["expect"]
    joined = "\n".join(problems)
    assert (not problems) is exp["ok"], joined
    if "msg" in exp:
        assert exp["msg"] in joined, joined
    if "product_kind" in exp:
        assert got["product_kind"] == exp["product_kind"]
    if "base_ids" in exp:                                       # 底数只在中枢算一次，对各产品视图控制项并集
        assert got["calls"] == [set(exp["base_ids"])]
    for prod, kind in (exp.get("view_kind") or {}).items():
        assert got["heat"][prod]["view_kind"] == kind, prod
    for prod, cells in (exp.get("cells") or {}).items():
        out = got["heat"][prod]["cells"]
        assert set(out) == set(cells), (prod, sorted(out))
        for key, fields in cells.items():
            assert {f: out[key][f] for f in fields} == fields, (prod, key)
    if not exp["ok"] and "cells" not in exp:
        assert "heat" not in got                                 # 拒收的不出热力格子
