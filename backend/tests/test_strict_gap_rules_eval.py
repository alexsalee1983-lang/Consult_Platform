"""六期 #2419：严格保护（总成 v3.5 5.11 AC-strict）与缺口与补齐（附录 F.10 示范三 AC-gap）虚拟样例与评测题校验。

缺口评测题（knowledge/eval/gap_rules.yaml）在这里逐题调现有函数 reconcile.gap_status、gap_board._source_of；
严格保护五步的判定在前端纯函数 strictSteps.js，评测题（knowledge/eval/strict_steps.yaml）由 frontend/src/strictStepsEval.test.js 跑，
这里只校验两套题与样例一一对应、只用虚拟客户、不出资质结论类用语与禁用旧词。不改业务代码、不调模型。
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.yamlx import yaml_load
from app.kb import controls, gap_board, reconcile
from app.project import quality
from tests.test_pack_terms import _banned, _hits

ROOT = Path(__file__).resolve().parents[2]
CUSTOMERS = {"BANK-A", "GRID-B", "MFG-C"}
HEAD_KEYS = {"sample", "client", "product", "check", "spec", "why"}
SETS = {  # 目录、评测题、编号前缀、check 种类
    "strict": (ROOT / "knowledge/samples/_strict", ROOT / "knowledge/eval/strict_steps.yaml", "ST", {"steps", "retention"}),
    "gap": (ROOT / "knowledge/samples/_gap", ROOT / "knowledge/eval/gap_rules.yaml", "GP", {"status", "source"}),
}


def _samples(d: Path, checks: set[str]) -> dict[str, dict]:
    out = {}
    for p in sorted(d.glob("*.md")):
        if p.name == "README.md":
            continue
        _, head, body = p.read_text(encoding="utf-8").split("---\n", 2)
        h = yaml_load(head)
        assert set(h) == HEAD_KEYS and h["sample"] == p.stem, p.name
        assert "虚拟" in body and h["check"] in checks and h["client"] in CUSTOMERS, p.name
        out[p.stem] = h
    return out


@pytest.mark.parametrize("name", sorted(SETS))
def test_cases_and_samples_one_to_one(name: str) -> None:
    d, ev, prefix, checks = SETS[name]
    ss, cases = _samples(d, checks), yaml_load(ev.read_text(encoding="utf-8"))
    ids = [c["id"] for c in cases]
    assert ids == [f"{prefix}-{i:02d}" for i in range(1, len(ids) + 1)]
    assert sorted(c["sample"] for c in cases) == sorted(ss)
    for c in cases:
        assert set(c) == {"id", "check", "sample", "expect", "note"} and c["check"] == ss[c["sample"]]["check"], c["id"]
    for k in checks:                                             # 每类至少一条正例、一条反例
        assert any(c["note"].startswith("反例") for c in cases if c["check"] == k), k
        assert any(not c["note"].startswith("反例") for c in cases if c["check"] == k), k


def test_strict_samples_only_grid_b_and_placeholders() -> None:
    """严格保护样例只用严格保护虚拟客户 GRID-B，摘要卡只有占位符，不带现场原文字段。"""
    ss = _samples(*SETS["strict"][::3])
    for s in ss.values():
        assert s["client"] == "GRID-B" and s["spec"]["project"]["tier"] == "strict", s["sample"]
        for c in s["spec"].get("cards", []):
            assert set(c) <= {"code", "item", "client_reviewed_on", "client_sign_ref", "withdrawn"}, s["sample"]
            assert "〔部门" in c["item"] and "〔系统" in c["item"], s["sample"]


def test_text_virtual_no_qualification_no_banned() -> None:
    files = [f for d, ev, _, _ in SETS.values() for f in (*sorted(d.iterdir()), ev)]
    for f in files:
        text = f.read_text(encoding="utf-8")
        assert quality.qualification_hits(text) == 0, f.name
        assert not any(w in text for w in controls.FORBIDDEN), f.name
    assert not _hits(files, _banned())


GAP = _samples(SETS["gap"][0], SETS["gap"][3])
GAP_CASES = yaml_load(SETS["gap"][1].read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", GAP_CASES, ids=[c["id"] for c in GAP_CASES])
def test_gap_case(case: dict) -> None:
    spec, exp = GAP[case["sample"]]["spec"], case["expect"]
    if case["check"] == "status":
        st = reconcile.gap_status(spec)
        assert {k: st[k] for k in exp} == exp
    else:
        g = SimpleNamespace(source_url=spec["source_url"], gap_key=spec["gap_key"])
        assert gap_board._source_of(g, [tuple(s) for s in spec["sources"]]) == exp["source"]  # type: ignore[arg-type]
