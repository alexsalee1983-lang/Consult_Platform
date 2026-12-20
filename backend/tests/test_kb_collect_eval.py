"""六期 #1766：kb-collector 依据修订 / 废止评测集 kb-collect.yaml 覆盖面（总成 6.7）。"""
from __future__ import annotations

from pathlib import Path

from app.agents import evalset
from app.services import guard

F = Path(__file__).resolve().parents[2] / "knowledge/eval/agents/kb-collect.yaml"


def test_kb_collect_eval_parses_and_covers():
    cases = evalset.validate(evalset.load(F))
    assert len(cases) >= 10 and {c["agent"] for c in cases} == {"kb-collector"}
    ids = {c["id"] for c in cases}
    for k in ("R", "D", "N", "P", "W", "M", "C", "Q"):
        assert any(i.startswith(f"KBC-{k}") for i in ids), k
    assert sum(i.startswith("KBC-Q") for i in ids) >= 2
    for c in cases:
        assert c.get("must") or c.get("points"), c["id"]
        assert "受影响已发布条目" in c["prompt"], c["id"]
        assert not guard.check(c["prompt"]).blocked, c["id"]
