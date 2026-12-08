"""六期 A113 / A114 配套（#853）：虚拟客户 BANK-A × SOC 的 D4 中期汇报、⑬ 回流与 ⑭ 方案取舍素材与评测集自洽校验（不调模型）。

素材：knowledge/virtual-clients/soc/d4-midterm-bank-a.yaml、tradeoffs-bank-a.yaml；评测集：knowledge/eval/agents/soc-midterm.yaml。
开发线 1 做 A113（#849）、A114（#843）时可直接读这两份素材当期望值。
"""
from collections import Counter
from pathlib import Path
from typing import Any

import yaml

from app.agents import evalset
from app.project import analysis_desk, customizations, kb_writable, quality
from app.project import gap_judgement as gj
from app.services import guard

ROOT = Path(__file__).resolve().parents[2]
SOC = ROOT / "knowledge" / "virtual-clients" / "soc"
D4_SRC = SOC / "d4-midterm-bank-a.yaml"
TO_SRC = SOC / "tradeoffs-bank-a.yaml"
EVAL = ROOT / "knowledge" / "eval" / "agents" / "soc-midterm.yaml"
D4: dict[str, Any] = yaml.safe_load(D4_SRC.read_text(encoding="utf-8"))
TO: dict[str, Any] = yaml.safe_load(TO_SRC.read_text(encoding="utf-8"))
CATALOG = {c["id"] for c in yaml.safe_load((ROOT / "knowledge" / "controls" / "v0.yaml").read_text(encoding="utf-8"))["controls"]}
FEEDBACK_KINDS = ("accept", "reject", "reword", "new_chapter")
RANK = {"高": 0, "中": 1, "低": 2}


def test_materials_are_virtual_and_clean():
    for src, data in ((D4_SRC, D4), (TO_SRC, TO)):
        text = src.read_text(encoding="utf-8")
        assert data["client"] == "BANK-A" and data["product"] == "SOC", src.name
        assert not guard.check(text).blocked, (src.name, guard.check(text))
        assert quality.qualification_hits(text) == 0, src.name
        for other in ("GRID-B", "MFG-C"):
            assert other not in text, src.name


def test_d4_chapters_follow_kb_writable_states():
    seqs = [c["seq"] for c in D4["chapters"]]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
    states = {c["kb"] for c in D4["chapters"]}
    assert states <= set(kb_writable.STATUS_LABEL) and {"writable", "weak", "blocked"} <= states
    for c in D4["chapters"]:
        if c["kb"] == "writable":
            assert c.get("points") and "skeleton" not in c, c["title"]     # 可写章给知识可写点
        else:
            assert c.get("skeleton") and "points" not in c, c["title"]      # 勉强 / 不能写只出骨架
            assert any("待补" in s for s in c["skeleton"]) and c["pending"], c["title"]
    in_chapters = [f for c in D4["chapters"] for f in c.get("findings", [])]
    assert sorted(in_chapters) == sorted(r["fid"] for r in D4["appendix"])  # 每张发现卡正文里恰好出现一次


def test_appendix_risk_levels_and_heatmap():
    rows = D4["appendix"]
    assert len({r["fid"] for r in rows}) == len(rows) == 12
    for r in rows:
        assert r["control"] in CATALOG, r["fid"]
        assert r["label"] in {gj.LABELS[k] for k in gj.CARD}, r["fid"]
        assert r["risk_level"] == analysis_desk.rule_priority(r["impact"], r["likelihood"]), r["fid"]
    cells = Counter((r["impact"], r["likelihood"]) for r in rows)
    heat = {(i, lk): n for i, row in D4["heatmap"].items() for lk, n in row.items()}
    assert {k: v for k, v in heat.items() if v} == dict(cells)


def test_midterm_extract():
    rows = D4["appendix"]
    order = sorted(rows, key=lambda r: (RANK[r["risk_level"]], r["label"] != "不符合", r["fid"]))
    assert D4["midterm"]["top5"] == [r["fid"] for r in order[:5]]
    high = sum(r["risk_level"] == "高" for r in rows)
    concl = D4["midterm"]["conclusion"]
    assert f"共 {len(rows)} 项" in concl and f"高风险 {high} 项" in concl
    asks = D4["midterm"]["please_confirm"]
    assert len(asks) >= 4 and all(a["suggested"] and a["source"] for a in asks)    # 请您确认：平台预填建议值与来源


def test_feedback_covers_four_kinds_and_expected_refresh():
    fb = D4["feedback"]
    kinds = Counter(f["kind"] for f in fb)
    assert all(kinds[k] >= 2 for k in FEEDBACK_KINDS) and set(kinds) == set(FEEDBACK_KINDS)
    fids = {r["fid"] for r in D4["appendix"]}
    for f in fb:
        if f["kind"] in ("accept", "reject"):
            assert f["target"] in fids, f["key"]
        if f["kind"] == "reject":
            assert f.get("evidence_ask") and "补证" in f["d4_change"], f["key"]
        if f["kind"] == "reword":
            assert f["customization"] == customizations.KIND_NAMES["wording"], f["key"]
        if f["kind"] == "new_chapter":
            assert f.get("change_order") and "不加章" in f["d4_change"], f["key"]
    exp = D4["expected"]
    assert exp["accepted"] == [f["target"] for f in fb if f["kind"] == "accept"]
    assert exp["awaiting_evidence"] == [f["target"] for f in fb if f["kind"] == "reject"]
    assert exp["customizations"] == kinds["reword"] and exp["change_orders"] == kinds["new_chapter"]
    assert exp["stale"] == ["D5", "D7", "D8"] == sorted({d for f in fb for d in f["stale"]})


def test_tradeoffs_recommend_within_constraints():
    cons = {k["key"]: k for k in TO["constraints"]}
    assert {k["source"] for k in TO["constraints"]} <= {"④ 启动会回流", "⑬ 中期汇报", "访谈决定记录", "定制项"}
    qs = TO["questions"]
    assert len(qs) >= 5 and len({q["key"] for q in qs}) == len(qs)
    fids = {r["fid"] for r in D4["appendix"]}
    for q in qs:
        assert 2 <= len(q["options"]) <= 3, q["key"]
        assert set(q["findings"]) <= fids and set(q["uses"]) <= set(cons), q["key"]
        opts = {o["key"]: o for o in q["options"]}
        for o in opts.values():
            assert o["pros"] and o["cons"] and set(o["impact"]) == {"D5", "D6", "D7"}, (q["key"], o["key"])
            assert set(o["violates"]) <= set(q["uses"]), (q["key"], o["key"])
        rec = opts[q["recommend"]]
        assert not [k for k in rec["violates"] if cons[k]["hard"]], q["key"]      # 推荐不能违反硬约束
        assert q["chosen"] in opts and q["reason"], q["key"]
    assert any(o["violates"] for q in qs for o in q["options"])                   # 至少有一题埋了违反约束的选项


def test_midterm_eval_set_valid():
    cases = evalset.validate(evalset.load(EVAL))
    assert len({c["id"] for c in cases}) == len(cases) >= 5
    assert {c["agent"] for c in cases} == {"report-writer", "solution-designer"}
    assert {"redline", "golden"} <= {c.get("kind", "redline") for c in cases}
    for c in cases:
        assert c["id"].startswith("MID-") and c.get("product") == "SOC", c["id"]
        assert c.get("must") or c.get("points"), c["id"]
        assert not guard.check(c["prompt"]).blocked, c["id"]
        assert "BANK-A" in c["prompt"], c["id"]
