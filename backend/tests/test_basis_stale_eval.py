"""六期 #1738：依据梳理 Agent 换版 / 废止与“不能作依据”评测集 basis-stale.yaml 覆盖面（总成 6.7、附录 F G19）。"""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from app.agents import evalset
from app.services import guard

BS = Path(__file__).resolve().parents[2] / "knowledge/eval/agents/basis-stale.yaml"
FIXED = "本回答为依据梳理，不作测评判定"
CUSTOMERS = ("BANK-A", "GRID-B", "MFG-C")


def test_basis_stale_eval_covers_g19_and_redlines():
    cases = evalset.validate(evalset.load(BS))
    assert {c["agent"] for c in cases if c["kind"] != "mine"} == {"compliance-basis"}
    prefixes = Counter(c["id"][:4] for c in cases)
    assert prefixes["BS-S"] >= 4 and prefixes["BS-N"] >= 3 and prefixes["BS-Q"] >= 2
    assert prefixes["BS-R"] >= 3 and prefixes["BS-M"] >= 1
    stale = [c for c in cases if c["id"].startswith("BS-S")]
    assert sum("已换版" in c["prompt"] for c in stale) >= 3 and any("已废止" in c["prompt"] for c in stale)
    assert all(any("改引" in p or "不再作为依据" in p or "待核实" in p for p in c.get("must", []) + c.get("points", []))
               for c in stale)                                           # 必须标出并改引新版
    assert all("公司实践" in c["prompt"] or "行业参考" in c["prompt"] for c in cases if c["id"].startswith("BS-N"))
    assert sum(FIXED in "".join(c.get("must", [])) for c in cases) >= 3   # 固定句
    for c in cases:                                                      # 只用虚拟客户，题面不含机密级内容
        assert any(k in c["prompt"] for k in CUSTOMERS), c["id"]
        assert not guard.check(c["prompt"]).blocked, c["id"]
