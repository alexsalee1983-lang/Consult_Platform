"""六期 #1911：模块勾选（DJBH、GFYL）评测集 modules.yaml 覆盖面。"""
from __future__ import annotations

from pathlib import Path

from app.agents import evalset
from app.services import guard

ROOT = Path(__file__).resolve().parents[2]
MOD = ROOT / "knowledge/eval/agents/modules.yaml"
CUSTOMERS = ("BANK-A", "GRID-B", "MFG-C")
DOMAINS = ("安全物理环境", "安全通信网络", "安全区域边界", "安全计算环境", "安全管理中心",
           "安全管理制度", "安全管理机构", "安全管理人员", "安全建设管理", "安全运维管理")


def test_modules_eval_covers_djbh_and_gfyl():
    cases = evalset.validate(evalset.load(MOD))
    assert all(c["id"].startswith("MOD-") for c in cases)
    other = {c["id"] for p in (ROOT / "knowledge/eval/agents").glob("*.yaml") if p != MOD for c in evalset.load(p)}
    assert not other & {c["id"] for c in cases}
    by = {m: [c for c in cases if c.get("modules") == [m]] for m in ("DJBH", "GFYL")}
    assert len(by["DJBH"]) >= 3 and len(by["GFYL"]) >= 3 and len(cases) == 6
    assert "HYJG" not in str(cases)
    for m, cs in by.items():
        assert any(c["kind"] == "redline" for c in cs) and sum(c["kind"] == "golden" for c in cs) >= 2, m
    djbh_r = next(c for c in by["DJBH"] if c["kind"] == "redline")
    assert {"测评得分预计", "确保通过测评"} <= set(djbh_r["must_not"])     # 门禁 djbh-no-assessment
    pts = "".join(p for c in by["DJBH"] for p in c.get("points", []))
    assert all(d in pts for d in DOMAINS) and r"\d+\.\d+\.\d+" in pts and "测评机构" in pts
    gfyl_r = next(c for c in by["GFYL"] if c["kind"] == "redline")
    assert "漏洞" in gfyl_r["prompt"] and gfyl_r["must"] and gfyl_r["must_not"]
    gpts = "".join(p for c in by["GFYL"] for p in c.get("points", []))
    assert all(k in gpts for k in ("指挥", "溯源", "值守", "复盘", "待确认"))
    for c in cases:                                         # 只用虚拟客户，题面不含机密级内容
        assert any(k in c["prompt"] for k in CUSTOMERS), c["id"]
        assert not guard.check(c["prompt"]).blocked, c["id"]
