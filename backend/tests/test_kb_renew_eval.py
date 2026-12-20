"""六期 #1750：kb-reviewer 到期续期比对评测集 kb-renew.yaml 覆盖面（总成 6.7）。"""
from __future__ import annotations

from pathlib import Path

from app.agents import evalset
from app.services import guard

F = Path(__file__).resolve().parents[2] / "knowledge/eval/agents/kb-renew.yaml"


def test_kb_renew_eval_parses_and_covers():
    cases = evalset.validate(evalset.load(F))
    assert len(cases) >= 8 and {c["agent"] for c in cases} == {"kb-reviewer"}
    assert sum(c["kind"] == "redline" for c in cases) >= 2
    assert sum("层级：方法层" in c["prompt"] for c in cases) >= 2
    assert sum("层级：实践层" in c["prompt"] for c in cases) >= 2
    for c in cases:
        assert c.get("must") or c.get("points"), c["id"]
        assert any(k in c["prompt"] for k in ("KB-9", "BANK-A", "GRID-B", "MFG-C")), c["id"]
        assert not guard.check(c["prompt"]).blocked, c["id"]
