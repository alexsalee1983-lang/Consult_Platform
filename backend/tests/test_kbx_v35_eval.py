"""六期 #1778：kb-builder v0.10.0 评测集 kbx-v35.yaml 覆盖面。"""
from __future__ import annotations

from pathlib import Path

from app.agents import evalset
from app.services import guard

F = Path(__file__).resolve().parents[2] / "knowledge/eval/agents/kbx-v35.yaml"


def test_kbx_v35_eval_parses_and_covers():
    cases = evalset.validate(evalset.load(F))
    assert len(cases) >= 10 and {c["agent"] for c in cases} == {"kb-builder"}
    ids = {c["id"] for c in cases}
    assert all(i.startswith("KBV-") for i in ids)
    assert sum(c["kind"] == "redline" for c in cases) >= 5
    assert sum(c["kind"] == "golden" for c in cases) >= 5
    for c in cases:
        assert c.get("must") or c.get("points"), c["id"]
        assert "http" not in c["prompt"].lower(), c["id"]
        assert not guard.check(c["prompt"]).blocked, c["id"]
