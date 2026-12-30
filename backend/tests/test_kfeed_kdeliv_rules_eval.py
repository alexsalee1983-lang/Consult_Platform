"""六期 #2446：投料箱（总成 v3.5 6.4 AC-kfeed）与交付对接写签分离（6.8 AC-kdeliv-08）虚拟样例与评测题校验。

写签分离评测题（knowledge/eval/kdeliv_rules.yaml）在这里逐题调现有函数 quality.writers；
投料箱的判定在前端纯函数 KbIntake.intakeSummary / stepOf，评测题（knowledge/eval/kfeed_rules.yaml）由
frontend/src/pages/kfeedRulesEval.test.jsx 跑，这里只校验两套题与样例一一对应、只用虚拟客户、不出资质结论类用语与禁用旧词。
不改业务代码、不调模型。
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.yamlx import yaml_load
from app.kb import controls
from app.project import quality
from tests.test_pack_terms import _banned, _hits

ROOT = Path(__file__).resolve().parents[2]
CUSTOMERS = {"BANK-A", "GRID-B", "MFG-C"}
HEAD_KEYS = {"sample", "client", "product", "check", "spec", "why"}
SETS = {  # 目录、评测题、编号前缀、check 种类
    "kfeed": (ROOT / "knowledge/samples/_kfeed", ROOT / "knowledge/eval/kfeed_rules.yaml", "KF", {"summary", "step"}),
    "kdeliv": (ROOT / "knowledge/samples/_kdeliv", ROOT / "knowledge/eval/kdeliv_rules.yaml", "KD", {"writers"}),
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


def test_kfeed_summary_parts_sum_to_rows() -> None:
    """进展汇总题自洽（AC-kfeed-11）：三段之和等于总数，总数等于样例行数。"""
    ss = _samples(SETS["kfeed"][0], SETS["kfeed"][3])
    for c in yaml_load(SETS["kfeed"][1].read_text(encoding="utf-8")):
        if c["check"] == "summary":
            e = c["expect"]
            assert e["published"] + e["busy"] + e["rejected"] == e["total"] == len(ss[c["sample"]]["spec"]["ups"]), c["id"]


def test_text_virtual_no_qualification_no_banned() -> None:
    files = [f for d, ev, _, _ in SETS.values() for f in (*sorted(d.iterdir()), ev)]
    for f in files:
        text = f.read_text(encoding="utf-8")
        assert quality.qualification_hits(text) == 0, f.name
        assert not any(w in text for w in controls.FORBIDDEN), f.name
    assert not _hits(files, _banned())


KDELIV = _samples(SETS["kdeliv"][0], SETS["kdeliv"][3])
KDELIV_CASES = yaml_load(SETS["kdeliv"][1].read_text(encoding="utf-8"))


def _deliverable(spec: dict) -> SimpleNamespace:
    return SimpleNamespace(sections=[SimpleNamespace(
        current_version=s["current_version"], versions=[SimpleNamespace(**v) for v in s["versions"]])
        for s in spec["sections"]])


@pytest.mark.parametrize("case", KDELIV_CASES, ids=[c["id"] for c in KDELIV_CASES])
def test_kdeliv_case(case: dict) -> None:
    spec, exp = KDELIV[case["sample"]]["spec"], case["expect"]
    drafters, last = quality.writers(_deliverable(spec))  # type: ignore[arg-type]
    assert (sorted(drafters), sorted(last)) == (exp["drafters"], exp["last"])
    assert (spec["reviewer"] in drafters | last) is exp["blocked"]
