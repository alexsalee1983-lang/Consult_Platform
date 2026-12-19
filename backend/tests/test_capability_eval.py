"""六期 6.9（#1699）：能力视角评测题 knowledge/eval/capability_view.yaml 逐题回归（程序判定，不调模型）。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from app.kb import ontology

EVAL = Path(__file__).resolve().parents[2] / "knowledge" / "eval" / "capability_view.yaml"
CASES: list[dict[str, Any]] = yaml.safe_load(EVAL.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def onto() -> ontology.Ontology:
    return ontology.load()


def test_eval_set_shape() -> None:
    ids = [c["id"] for c in CASES]
    assert len(ids) == len(set(ids)) and 6 <= len(ids) <= 10
    products = [c["product"] for c in CASES]
    assert products.count("SOC") == products.count("IRE")
    assert all(any(v in c["scenario"] for v in ("BANK-A", "GRID-B", "MFG-C")) for c in CASES)


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_capability_eval_case(case: dict[str, Any], onto: ontology.Ontology) -> None:
    caps = onto.capabilities
    if case["kind"] == "expand":
        assert {m.control for m in caps[case["capability"]].mounts} == set(case["expect"])
    elif case["kind"] == "locate":
        hit = {n.id for n in caps.values() if any(m.control == case["control"] for m in n.mounts)}
        assert hit == set(case["expect"])
    else:
        problems: list[str] = []
        view = ontology.parse_view(case["product"], {"controls": [{"id": c} for c in case["controls"]]}, onto, problems)
        assert problems == []
        cells = ontology.project_capability(view, {}, onto)
        assert {k: v["controls"] for k, v in cells.items()} == case["expect"]
