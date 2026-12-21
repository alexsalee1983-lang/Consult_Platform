"""六期 #1833：总成 6.8 第 7 条 BANK-A 制度包第 4 章“考核指标写法”待认可缺口的样例条目与评测题覆盖面。"""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from app.agents import evalset
from app.kb import meta
from app.kb.files import parse_entry
from app.project import quality
from app.services import guard

ROOT = Path(__file__).resolve().parents[2]
PRACTICE = ROOT / "knowledge/samples/_practice"
RP = ROOT / "knowledge/eval/agents/readiness-pending.yaml"
CUSTOMERS = ("BANK-A", "GRID-B", "MFG-C")
PENDING = "勉强 · 不可信（待认可）"


def test_practice_entry_is_pending_project_experience():
    text = (PRACTICE / "dsm-assessment-metrics.md").read_text(encoding="utf-8")
    e = parse_entry(text)
    assert e.key == "dsm-assessment-metrics" and e.title == "数据安全考核指标写法"
    assert e.content.source_type == "project" and "待认可" in e.content.source_detail
    assert meta.layer_of(e.meta.doc_type) == "实践" and {"实践层", "待认可"} <= set(e.meta.tags)
    assert e.meta.product == "DSM" and e.meta.industries == ["银行"]


def test_practice_material_virtual_and_clean():
    for f in PRACTICE.iterdir():
        t = f.read_text(encoding="utf-8")
        assert not guard.check(t).blocked, f.name
        assert quality.qualification_hits(t) == 0, f.name
    feed = (PRACTICE / "feed-grid-b-sharing-metrics.txt").read_text(encoding="utf-8")
    assert "GRID-B" in feed and "同类项目做法" in feed and "去标识" in feed


def test_readiness_pending_eval_covers_three_states():
    cases = evalset.validate(evalset.load(RP))
    assert 4 <= len(cases) <= 6
    prefixes = Counter(c["id"][:4] for c in cases)
    assert prefixes["RP-P"] >= 2 and prefixes["RP-A"] >= 1 and prefixes["RP-F"] >= 1 and prefixes["RP-S"] >= 1
    for c in cases:
        assert "BANK-A" in c["prompt"] and any(k in c["prompt"] for k in CUSTOMERS), c["id"]
        assert not guard.check(c["prompt"]).blocked, c["id"]
        assert quality.qualification_hits(c["prompt"]) == 0, c["id"]
        if c["id"].startswith(("RP-P", "RP-S")):                  # 待认可：须标注，不得写成已确认
            assert PENDING in c["prompt"] and any("待认可" in r for r in c["must"]), c["id"]
        if c["id"].startswith(("RP-A", "RP-F")):                  # 认可后 / 补齐后：可写，不再标待认可
            assert "可写" in c["prompt"] and c["kind"] == "golden" and c["points"], c["id"]
    assert "待认可" in next(c for c in cases if c["id"] == "RP-A01")["must_not"]
    assert "GRID-B" in next(c for c in cases if c["id"] == "RP-F01")["must_not"]   # 同类项目来源客户不进本稿
    assert "SC-04" in "".join(next(c for c in cases if c["id"] == "RP-S01")["must"])  # 严格保护只引摘要卡
