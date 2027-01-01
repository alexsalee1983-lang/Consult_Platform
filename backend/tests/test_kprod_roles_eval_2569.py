"""六期 #2569：产品页“分工”页签回归评测题（knowledge/eval/roles_rules.yaml）。
逐题调现有 product_page._roles，断言默认主责 / 默认印证取自本体控制项 attrs，来源标“本体”。不调模型。"""
from __future__ import annotations

from pathlib import Path

import pytest

from app.core.yamlx import yaml_load
from app.kb import ontology, panorama as pn, product_page
from app.products import config

CASES = yaml_load((Path(__file__).resolve().parents[2] / "knowledge/eval/roles_rules.yaml").read_text(encoding="utf-8"))


def test_cases_cover_all_products_and_ids_sequential() -> None:
    assert [c["id"] for c in CASES] == [f"RL-{i:02d}" for i in range(1, len(CASES) + 1)] and 5 <= len(CASES) <= 10
    assert {c["product"] for c in CASES} == {"SOC", "IRE", "DSM", "ISO", "NSG"}


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_roles_from_ontology(case: dict) -> None:
    prod = config.catalog().products[case["product"]]
    view = ontology.view_of(prod, ontology.load())
    rows = {r["control"]: r for r in product_page._roles(view, pn.catalog(), [], [])}
    row = rows[case["control"]]
    assert row["source"] == "本体" and row["lead"] == case["lead"] and row["witness"] == case["witness"], case["id"]
