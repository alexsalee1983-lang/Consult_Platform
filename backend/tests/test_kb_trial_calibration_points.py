"""六期 B57 配合（线 2，#892）：试写校准按统一控制域的评分要点（health_rules_v1.yaml reconcile.trial.domain_points）
与虚拟客户试写回归题（knowledge/eval/trial_samples.yaml）。SOC、IRE 涉及的每个统一主域 3～5 条要点、1～2 道题；
没配要点的域用通用 points 兜底；只用虚拟客户，题面守资质边界。"""
import re
from collections import Counter
from pathlib import Path

from app.agents import evalset
from app.kb import ontology
from app.kb import trial_calibration as tc
from app.services import guard

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "knowledge" / "eval" / "trial_samples.yaml"
CFG = tc.load_config(ROOT)
DOMAIN_POINTS: dict = CFG.get("domain_points") or {}
CLIENTS = ("BANK-A", "GRID-B", "MFG-C")
QUAL = re.compile(r"测评结论|认证结论|密评结论|通过(等保|测评|认证)|符合等保")


def _domains() -> set[str]:
    onto = ontology.load(ROOT)
    return {c.domain_key for c in onto.controls.values() if c.product in ("SOC", "IRE")}


def test_every_soc_ire_domain_has_3_to_5_valid_points():
    doms = _domains()
    assert doms and doms <= set(DOMAIN_POINTS), sorted(doms - set(DOMAIN_POINTS))
    known = {d.key for d in ontology.load(ROOT).domains}
    for d, pts in DOMAIN_POINTS.items():
        assert d in known, d
        assert 3 <= len(pts) <= 5, d
        for p in pts:
            re.compile(p)
        joined = " ".join(pts)
        assert "依据" in joined and "整改" in joined, d       # 依据可引、整改建议有出处是每域必查
    assert len(CFG["points"]) == 4                            # 通用四项保留兜底


def test_case_uses_domain_points_and_falls_back_to_generic():
    hit = tc._case(("SOC", "MON", "writable"), CFG, {"MON": "安全监测与运营"})
    assert hit["points"] == list(DOMAIN_POINTS["MON"])
    miss = tc._case(("ISO", "HST", "blocked"), CFG, {})
    assert miss["points"] == list(CFG["points"])
    assert tc._case(("SOC", "MON", "writable"), {**tc.DEFAULT}, {})["points"] == tc.DEFAULT["points"]


def test_trial_samples_cover_each_domain_with_virtual_clients():
    cases = evalset.validate(evalset.load(SAMPLES))
    per = Counter(c["domain"] for c in cases)
    assert set(per) == _domains(), sorted(set(per) ^ _domains())
    assert all(1 <= n <= 2 for n in per.values()), per
    for c in cases:
        assert c["kind"] == "golden" and c["agent"] == CFG["agent"] and c["product"] in ("SOC", "IRE"), c["id"]
        assert c["id"].startswith(f"TRIAL-{c['product']}-{c['domain']}-"), c["id"]
        assert c["points"] == DOMAIN_POINTS[c["domain"]], c["id"]     # 题与配置同一份要点
        assert any(x in c["prompt"] for x in CLIENTS), c["id"]
        assert not QUAL.search(c["prompt"].replace("不出具测评或认证结论", "")) and "差距分析" in c["prompt"], c["id"]
        assert not guard.check(c["prompt"]).blocked, c["id"]
    assert {x for c in cases for x in CLIENTS if x in c["prompt"]} == set(CLIENTS)
