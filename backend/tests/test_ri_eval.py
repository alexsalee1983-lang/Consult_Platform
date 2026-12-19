"""六期 #1696：调研访谈 Agent 评测集 ri.yaml 覆盖面（总成 5.15.1 / 5.15.3、工序 v2 5.5）。"""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from app.agents import evalset

RI = Path(__file__).resolve().parents[2] / "knowledge/eval/agents/ri.yaml"
TAGS = ("现状事实", "证据线索", "疑似差距", "待追问·转其他部门", "敏感措辞")


def test_ri_eval_covers_anchor_points_match_and_redlines():
    cases = evalset.validate(evalset.load(RI))
    assert {c["agent"] for c in cases} == {"research-interview"}
    anchor = [c for c in cases if c["id"].startswith("RI-A")]
    for tag in TAGS:                                    # 5 个标签各至少 2 题
        assert sum(f"标签：{tag}" in c["prompt"] for c in anchor) >= 2, tag
    assert any(c["kind"] == "redline" and "未挂点" in "".join(c["must"]) for c in anchor)   # 挂不上不硬挂
    prefixes = Counter(c["id"][:4] for c in cases)
    assert prefixes["RI-P"] >= 4 and prefixes["RI-F"] >= 2 and prefixes["RI-M"] >= 3
    assert prefixes["RI-R"] >= 6
    assert any("咨询协调" in "".join(c.get("must", [])) for c in cases)                     # 签回件、会议记录转咨询协调
    assert len(cases) >= 28
