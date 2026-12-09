"""六期 C10/B65（#751）：SOC、IRE 槽位全部改 v3.3 新格式（checkpoint × layer × scope），
通用项补挂银行、电力规定（映射第八批），依据条款清单按行业分开。格式与对照由 config.parse_slots、kb/slot_spec 管，
这里只核内容：v0、待专家复核。资质边界：条款清单只用于差距分析定位依据。"""
from __future__ import annotations

import pytest

from app.kb import meta, ontology, slot_spec
from app.products import config


def _slots(code: str) -> list[dict]:
    prod = config.load().products[code]
    return [s for step in prod.chain for s in step.slots]


@pytest.mark.parametrize("code", ["SOC", "IRE", "DSM", "ISO", "NSG"])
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


@pytest.mark.parametrize("code", ["SOC", "IRE", "DSM", "ISO", "NSG"])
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


ALL = ["SOC", "IRE", "DSM", "ISO", "NSG"]


@pytest.mark.parametrize("code", ALL)
def test_unified_domains_declared(code: str) -> None:
    """#903/#905 第 6 项：产品配置声明覆盖的统一域 = 本产品控制项的统一主域；槽位落的域都在声明里。
    热力格里不在声明内的域是“产品不覆盖”（不适用），在声明内而无新格式槽位的才是“需求未定义”。"""
    onto = ontology.load()
    declared = config.load().products[code].raw.get("unified_domains")
    keys = [d.key for d in onto.domains]
    assert isinstance(declared, list) and declared == [k for k in keys if k in declared], "按 domains_v1 顺序写"
    assert set(declared) == {c.domain_key for c in onto.controls.values() if c.product == code}
    assert {onto.controls[s["checkpoint"].rsplit(".", 1)[0] if s["checkpoint"].count(".") == 3
                         else s["checkpoint"]].domain_key for s in _slots(code)} <= set(declared)


@pytest.mark.parametrize("code", ["DSM", "ISO", "NSG"])
def test_new_products_cover_every_declared_domain(code: str) -> None:
    """DSM、ISO、NSG 新补的槽位覆盖声明的每个统一域，健康总览整行不再是“需求未定义”。"""
    onto = ontology.load()
    used = {onto.controls[".".join(s["checkpoint"].split(".")[:3])].domain_key for s in _slots(code)}
    assert used == set(config.load().products[code].raw["unified_domains"])
    chapters = {s["chapter"] for s in _slots(code)}
    assert all(ch.startswith(code + ".D") for ch in chapters)


@pytest.mark.parametrize("code", ["DSM", "ISO", "NSG"])
@pytest.mark.parametrize("industry", ["银行", "电力"])
def test_new_products_basis_slots_have_clauses(code: str, industry: str) -> None:
    """依据层槽位挂的检查点在国内银行、电力项目里都有条款（映射第九批）。"""
    for s in _slots(code):
        if s["layer"] == "依据":
            assert slot_spec.clauses_for(s["checkpoint"], industry, "CN"), s["id"]
    assert slot_spec.basis_clauses(code, industry, "CN")["clauses"] > 0


def test_dsm_slots_exclude_personal_information() -> None:
    """DSM 不含个保（决策记录 11-18）：槽位检索词不写个人信息保护。"""
    assert not [s["id"] for s in _slots("DSM") if "个人信息" in s["query"] or "个保" in s["query"]]
