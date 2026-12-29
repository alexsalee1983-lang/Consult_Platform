"""六期 #2408：入库链路与 Agent 区隔（总成 v3.5 6.5 AC-kchain-05、AC-kchain-12，6.8 AC-kdeliv-06/07）虚拟样例与评测题校验。

与既有测试的差异：test_f10_acceptance_1874.py 直接写数值断言；这里把同一批规则做成 knowledge/eval 评测题 + 虚拟样例，
逐题调现有函数（autopublish.stop_rule、golden_nominate.hint_check、tools.violates_hard_rule），不改业务代码、不调模型。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app.agents import tools
from app.core.config import get_settings
from app.core.yamlx import yaml_load
from app.kb import autopublish, controls
from app.kb import golden_nominate as gn
from app.project import quality
from tests.test_pack_terms import _banned, _hits

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "knowledge/samples/_kchain"
EVAL = ROOT / "knowledge/eval/kchain_rules.yaml"
CUSTOMERS = {"BANK-A", "GRID-B", "MFG-C"}
HEAD_KEYS = {"sample", "client", "product", "check", "spec", "why"}
CHECKS = {"pause", "golden", "agent"}


def _samples() -> dict[str, dict]:
    out = {}
    for p in sorted(DIR.glob("kc-*.md")):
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
    assert ids == [f"KC-{i:02d}" for i in range(1, len(ids) + 1)]
    assert sorted(c["sample"] for c in CASES) == sorted(SS)
    for c in CASES:
        assert set(c) == {"id", "check", "sample", "expect", "note"} and c["check"] == SS[c["sample"]]["check"], c["id"]
    for k in CHECKS:                                             # 每类至少一条反例
        assert any(c["note"].startswith("反例") for c in CASES if c["check"] == k), k
        assert any(not c["note"].startswith("反例") for c in CASES if c["check"] == k), k


def test_text_virtual_no_qualification_no_banned() -> None:
    files = [*sorted(DIR.iterdir()), EVAL]
    for f in files:
        text = f.read_text(encoding="utf-8")
        assert quality.qualification_hits(text) == 0, f.name
        assert not any(w in text for w in controls.FORBIDDEN), f.name
    assert not _hits(files, _banned())


def test_pause_window_is_twenty() -> None:
    assert autopublish.RECENT_SAMPLES == 20 and get_settings().kb_sample_fail_max == 0.10


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_case(case: dict) -> None:
    spec, exp = SS[case["sample"]]["spec"], case["expect"]
    if case["check"] == "pause":
        limit = get_settings().kb_sample_fail_max                # 阈值取配置（默认 10%）
        assert autopublish.stop_rule(spec["checked"], spec["failed"], limit) is exp["pause"]
    elif case["check"] == "golden":
        kind, why = gn.hint_check(spec["text"])
        assert kind == exp["kind"]
        if "contains" in exp:
            assert exp["contains"] in why
    else:
        msg = tools.violates_hard_rule(spec["side"], spec["zone"], spec["access"])
        assert (msg is not None) is exp["denied"]
        if exp["denied"]:
            assert msg == exp["msg"]
