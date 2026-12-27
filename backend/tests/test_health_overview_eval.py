"""六期 #2209：总成 6.2 健康总览四态 / 原因四类 / 补齐卡去重评测题 health-overview.yaml 覆盖面。"""
from __future__ import annotations

from pathlib import Path

from app.agents import evalset
from app.project import quality
from app.services import guard

ROOT = Path(__file__).resolve().parents[2] / "knowledge/eval/agents"


def test_health_overview_eval_covers():
    cases = evalset.validate(evalset.load(ROOT / "health-overview.yaml"))
    assert len(cases) >= 12
    joined = {c["id"]: "".join(c["must"]) for c in cases}
    for s in ("可写", "勉强", "不能写", "未定义"):
        assert sum(f'"state"\\s*:\\s*"{s}"' in m for m in joined.values()) >= 2, s
    for r in ("没有", "过时", "不可信", "找不到"):
        assert sum(f'"reason"\\s*:\\s*"{r}"' in m for m in joined.values()) >= 2, r
    assert sum(c["id"].startswith("HV-C") for c in cases) >= 2
    for c in cases:
        assert any(k in c["prompt"] for k in ("BANK-A", "GRID-B", "MFG-C")), c["id"]
        assert not guard.check(c["prompt"]).blocked, c["id"]
        assert quality.qualification_hits(c["prompt"]) == 0, c["id"]
        assert c["must"], c["id"]
