"""六期 C10/B65（#751）：SOC、IRE 槽位全部改 v3.3 新格式（checkpoint × layer × scope），
通用项补挂银行、电力规定（映射第八批），依据条款清单按行业分开。格式与对照由 config.parse_slots、kb/slot_spec 管，
这里只核内容：v0、待专家复核。资质边界：条款清单只用于差距分析定位依据。"""
from __future__ import annotations

import pytest

from app.kb import meta, slot_spec
from app.products import config


def _slots(code: str) -> list[dict]:
    prod = config.load().products[code]
    return [s for step in prod.chain for s in step.slots]


@pytest.mark.parametrize("code", ["SOC", "IRE"])
def test_all_slots_new_format(code: str) -> None:
    problems, stats = slot_spec.check_slots()
    assert problems == []
    slots = _slots(code)
    assert stats[code] == {"new": len(slots), "old": 0}
    for s in slots:
        assert s["checkpoint"].startswith(code + "."), s["id"]
        assert s["type"] in meta.KNOWLEDGE_LAYERS[s["layer"]], s["id"]
        if s["layer"] == "依据":   # 依据层只在国内银行、电力项目里按映射穷举条款
            assert s["scope"] == {"industries": ["银行", "电力"], "jurisdictions": ["CN"]}, s["id"]


@pytest.mark.parametrize("code", ["SOC", "IRE"])
def test_industry_slots_scoped(code: str) -> None:
    """行业控制项上的槽位只适用于该行业；通用槽位不写行业以外的范围。"""
    for s in _slots(code):
        inds = s.get("scope", {}).get("industries", [])
        if ".BNK." in s["checkpoint"]:
            assert inds == ["银行"], s["id"]
        elif ".PWR." in s["checkpoint"]:
            assert inds == ["电力"], s["id"]


def test_industry_method_slots_present() -> None:
    soc = {s["id"]: s for s in _slots("SOC")}
    ire = {s["id"]: s for s in _slots("IRE")}
    assert soc["d3-ch3-bnk"]["checkpoint"] == "SOC.BNK.01" and soc["d5-ch2-pwr"]["checkpoint"] == "SOC.PWR.01"
    assert ire["d6-ch1-bnk"]["checkpoint"] == "IRE.BNK.03" and ire["d6-ch1-pwr"]["checkpoint"] == "IRE.PWR.03"


@pytest.mark.parametrize("ref, bank_fw, power_fw", [
    ("SOC.PRC.02.a", "BNK_ITRM", "PWR_NSM"),
    ("IRE.RPT.02.a", "PBOC_IR", "PWR_NSM"),
])
def test_generic_controls_carry_industry_basis(ref: str, bank_fw: str, power_fw: str) -> None:
    """第八批：同一通用检查点，银行项目列银行规定、电力项目列电力规定，互不串。"""
    bank = {c["fw"] for c in slot_spec.clauses_for(ref, "银行", "CN")}
    power = {c["fw"] for c in slot_spec.clauses_for(ref, "电力", "CN")}
    assert bank_fw in bank and bank_fw not in power
    assert power_fw in power and power_fw not in bank


@pytest.mark.parametrize("code, industry", [("SOC", "银行"), ("SOC", "电力"), ("IRE", "银行"), ("IRE", "电力")])
def test_basis_clause_lists_differ_by_industry(code: str, industry: str) -> None:
    r = slot_spec.basis_clauses(code, industry, "CN")
    other = slot_spec.basis_clauses(code, "电力" if industry == "银行" else "银行", "CN")
    assert r["checkpoints"] > 0 and r["clauses"] > 0
    fws = {c["fw"] for i in r["items"] for c in i["clauses"]}
    assert fws != {c["fw"] for i in other["items"] for c in i["clauses"]}
