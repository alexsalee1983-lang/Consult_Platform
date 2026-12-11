"""三期 B19 第二步、五期 B33：控制项映射 v0 的格式自检（knowledge/controls/mappings_v0.yaml）。

B33（控制项中枢 v1）只补 SOC、IRE 四格用到的框架：第七批国家层面依据（法、条例、办法、预案、三项国标），
国标只写条款号与自写理由（决策记录 2026-11-28）；第九批（六期 #903）DSM、ISO、NSG 只挂国家层面依据（含数据安全法 DSL）与等保，
不要求 ISO 27001、CSF 逐项映射，暂缺的列在 PR 里。

只校验结构和条款号是否存在于对应框架版本，不校验映射对错（内容待产品专家复核）。
关系类型与强度取值参照 NIST IR 8477、SCF STRM，与 C12 用同一套取值（三期计划第八节第 1 条）。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
CATALOG = ROOT / "knowledge" / "controls" / "v0.yaml"
MAPPINGS = ROOT / "knowledge" / "controls" / "mappings_v0.yaml"

RELATIONS = {"等价", "子集", "超集", "交集"}
# 资质边界：映射理由不得出现结论性用语
FORBIDDEN = ("测评结论", "密评结论", "认证结论", "通过测评", "符合认证要求", "可通过审核", "满足等保", "符合等保", "达到三级")

# ISO/IEC 27001:2022 附录 A：5.1～5.37、6.1～6.8、7.1～7.14、8.1～8.34
ISO_ANNEX_A = {f"A.{t}.{n}" for t, top in ((5, 37), (6, 8), (7, 14), (8, 34)) for n in range(1, top + 1)}
# 正文条款（管理体系要求）
ISO_BODY = {"4.1", "4.2", "4.3", "4.4", "5.1", "5.2", "5.3", "6.1", "6.2", "6.3",
            "7.1", "7.2", "7.3", "7.4", "7.5", "8.1", "8.2", "8.3", "9.1", "9.2", "9.3", "10.1", "10.2"}

# NIST CSF 2.0：类别 → 最大子类编号；WITHDRAWN 为 2.0 中已撤销的编号
CSF_MAX = {
    "GV.OC": 5, "GV.RM": 7, "GV.RR": 4, "GV.PO": 2, "GV.OV": 3, "GV.SC": 10,
    "ID.AM": 8, "ID.RA": 10, "ID.IM": 4,
    "PR.AA": 6, "PR.AT": 2, "PR.DS": 11, "PR.PS": 6, "PR.IR": 4,
    "DE.CM": 9, "DE.AE": 8,
    "RS.MA": 5, "RS.AN": 8, "RS.CO": 3, "RS.MI": 2,
    "RC.RP": 6, "RC.CO": 4,
}
CSF_WITHDRAWN = {
    "ID.AM-06", "PR.DS-03", "PR.DS-04", "PR.DS-05", "PR.DS-06", "PR.DS-07", "PR.DS-08", "PR.DS-09",
    "DE.CM-04", "DE.CM-05", "DE.CM-07", "DE.CM-08", "DE.AE-01", "DE.AE-05",
    "RS.AN-01", "RS.AN-02", "RS.AN-04", "RS.AN-05", "RS.CO-01", "RC.CO-01", "RC.CO-02",
}
# 等保 2.0（GB/T 22239-2019）第三级安全通用要求：8.1.<层面>.<控制点>，层面 → 控制点数
MLPS_L3 = {1: 10, 2: 3, 3: 6, 4: 11, 5: 4, 6: 4, 7: 5, 8: 4, 9: 10, 10: 14}
# 第三级工业控制系统安全扩展要求：8.5.<层面>.<控制点>（物理环境 1、通信网络 2、区域边界 3、计算环境 1、建设管理 2）
MLPS_ICS_L3 = {1: 1, 2: 2, 3: 3, 4: 1, 5: 2}
MLPS_ICS_RE = re.compile(r"^8\.5\.(\d)\.(\d)$")
# 只要求电力行业项（*.PWR.*）映射工控扩展；其余框架每项都要映射
# 第三级云计算安全扩展要求：8.2.<层面>.<控制点>（物理环境 1、通信网络 1、区域边界 3、计算环境 7、管理中心 1、建设管理 2、运维管理 1）
MLPS_CLOUD_L3 = {1: 1, 2: 1, 3: 3, 4: 7, 5: 1, 6: 2, 7: 1}
MLPS_CLOUD_RE = re.compile(r"^8\.2\.(\d)\.(\d)$")
# 云扩展只映射与云上系统直接相关的项；云与容器监测必须映射，电力生产控制区项不映射
CLOUD_REQUIRED = {"SOC.TEC.08"}
# 行业条款（第六批）：框架 → 该规定的条数上限（条款号为“第 N 条”的 N）；银行项只挂银行规定，电力项只挂电力规定
BNK_FW = {"BNK_ITRM": 76, "BNK_BCM": 99, "BNK_OUTS": 46, "PBOC_IR": 33}
PWR_FW = {"PWR_SCADA": 37, "PWR_NSM": 35}
INDUSTRY_FW = BNK_FW | PWR_FW
# 第七批（B33）国家层面依据：条数上限（条款号为“第 N 条”的 N）或章节号集合（来源原文 / 标准目次，不收正文）
NATIONAL_ART = {"CSL": 81, "CII_REG": 51, "CAC_IR": 14, "DSL": 55, "NDSR": 64}  # NDSR：网络数据安全管理条例 64 条
NIRP_SECTIONS = {"1", "1.4", "2", "3", "3.1", "3.2", "3.3", "3.4", "4", "4.1", "4.2", "4.3", "5",
                 "6", "6.1", "6.2", "6.3", "6.4", "6.5", "7", "7.1", "7.2"}
GBT_SECTIONS = {
    "GBT20986": {"5", "6"},  # 第 5 章分类、第 6 章分级，只到章
    "GBT38645": {"4", "5", "6", "7", "8", "9"},  # 只到章
    "GBT39204": {"4", "5", "6.1", "6.2", "6.3", "6.4"} | {f"7.{n}" for n in range(1, 11)}
                | {"8.1", "8.2", "9.1", "9.2", "9.3"} | {f"10.{n}" for n in range(1, 5)} | {f"11.{n}" for n in range(1, 5)},
}
NATIONAL_FW = set(NATIONAL_ART) | {"NIRP"} | set(GBT_SECTIONS)
OPTIONAL_FW = {"MLPS_ICS", "SP80061", "MLPS_CLOUD"} | set(INDUSTRY_FW) | NATIONAL_FW
MAPPED_PRODUCTS = {"SOC", "IRE"}  # B33 只补 SOC、IRE 四格
BASIS_ONLY_PRODUCTS = {"DSM", "ISO", "NSG"}  # 第九批：只挂国家依据与等保，不要求全框架
# 第十批（六期 #1241 B33）：ISO 产品补 ISO 27001、NSG 产品补 CSF 2.0（方法框架，basis: false），每项都要映射
METHOD_FW = {"ISO": "ISO27001", "NSG": "CSF"}
# SP 800-61r3 只用于事件响应：IRE 全部映射，SOC 只映射处置、复盘、手册
SP61_SOC = {"SOC.PRC.02", "SOC.PRC.05", "SOC.PRC.08"}
MLPS_RE = re.compile(r"^8\.1\.(\d{1,2})\.(\d{1,2})$")
CSF_RE = re.compile(r"^(GV|ID|PR|DE|RS|RC)\.[A-Z]{2}-\d{2}$")


def _valid_clause(fw: str, clause: str) -> bool:
    if fw == "ISO27001":
        return clause in ISO_ANNEX_A or clause in ISO_BODY
    if fw in ("CSF", "SP80061"):  # SP 800-61r3 的建议按 CSF 2.0 子类组织
        if not CSF_RE.match(clause) or clause in CSF_WITHDRAWN:
            return False
        cat, num = clause.split("-")
        return cat in CSF_MAX and 1 <= int(num) <= CSF_MAX[cat]
    if fw == "MLPS":
        mm = MLPS_RE.match(clause)
        return bool(mm) and int(mm[1]) in MLPS_L3 and 1 <= int(mm[2]) <= MLPS_L3[int(mm[1])]
    if fw == "MLPS_CLOUD":
        mm = MLPS_CLOUD_RE.match(clause)
        return bool(mm) and int(mm[1]) in MLPS_CLOUD_L3 and 1 <= int(mm[2]) <= MLPS_CLOUD_L3[int(mm[1])]
    if fw in INDUSTRY_FW:
        return clause.isdigit() and 1 <= int(clause) <= INDUSTRY_FW[fw]
    if fw in NATIONAL_ART:
        return clause.isdigit() and 1 <= int(clause) <= NATIONAL_ART[fw]
    if fw == "NIRP":
        return clause in NIRP_SECTIONS
    if fw in GBT_SECTIONS:
        return clause in GBT_SECTIONS[fw]
    if fw == "MLPS_ICS":
        mm = MLPS_ICS_RE.match(clause)
        return bool(mm) and int(mm[1]) in MLPS_ICS_L3 and 1 <= int(mm[2]) <= MLPS_ICS_L3[int(mm[1])]
    return False


@pytest.fixture(scope="module")
def data() -> tuple[dict, dict]:
    catalog = yaml.safe_load(CATALOG.read_text(encoding="utf-8"))
    mappings = yaml.safe_load(MAPPINGS.read_text(encoding="utf-8"))
    return catalog, mappings


def test_header(data: tuple[dict, dict]) -> None:
    catalog, m = data
    assert m["catalog_version"] == catalog["version"]
    assert m["status"] == "draft"
    assert m["expert_review"] == "pending"
    assert set(m["frameworks"]) == {"ISO27001", "CSF", "MLPS", "MLPS_ICS", "SP80061", "MLPS_CLOUD"} | set(INDUSTRY_FW) | NATIONAL_FW
    for fw in m["frameworks"].values():
        assert fw["name"] and fw["version"]


def test_every_control_mapped_to_each_framework(data: tuple[dict, dict]) -> None:
    catalog, m = data
    ids = {c["id"] for c in catalog["controls"] if c["product"] in MAPPED_PRODUCTS}
    basis_only = {c["id"] for c in catalog["controls"] if c["product"] in BASIS_ONLY_PRODUCTS}
    assert set(m["mappings"]) - basis_only == ids, "映射表与清单编号不一致"
    assert set(m["mappings"]) & basis_only, "第九批 DSM、ISO、NSG 映射缺失"
    for cid, rows in m["mappings"].items():
        if cid in basis_only:
            extra = {METHOD_FW[cid.split(".")[0]]} if cid.split(".")[0] in METHOD_FW else set()
            assert all(r["fw"] in NATIONAL_FW | {"MLPS"} | extra for r in rows), cid
            continue
        for fw in set(m["frameworks"]) - OPTIONAL_FW:
            assert any(r["fw"] == fw for r in rows), f"{cid} 缺 {fw} 映射"


def test_rows_well_formed(data: tuple[dict, dict]) -> None:
    _, m = data
    for cid, rows in m["mappings"].items():
        seen: set[tuple[str, str]] = set()
        for r in rows:
            assert set(r) == {"fw", "clause", "rel", "strength", "why"}, (cid, r)
            assert r["fw"] in m["frameworks"], (cid, r)
            assert _valid_clause(r["fw"], str(r["clause"])), (cid, r["clause"])
            assert r["rel"] in RELATIONS, (cid, r)
            assert isinstance(r["strength"], int) and 1 <= r["strength"] <= 10, (cid, r)
            assert r["rel"] != "等价" or r["strength"] >= 8, f"{cid}：等价映射强度应 ≥8"
            assert 2 <= len(r["why"]) <= 40, (cid, r["why"])
            assert not any(w in r["why"] for w in FORBIDDEN), (cid, r["why"])
            key = (r["fw"], str(r["clause"]))
            assert key not in seen, f"{cid} 重复映射 {key}"
            seen.add(key)


def test_clause_validator_rejects_bad_ids() -> None:
    assert _valid_clause("ISO27001", "A.5.24")
    assert not _valid_clause("ISO27001", "A.5.38")
    assert not _valid_clause("ISO27001", "A.12.4.1")  # 2013 版编号
    assert _valid_clause("CSF", "DE.AE-02")
    assert not _valid_clause("CSF", "DE.CM-04")  # 2.0 已撤销
    assert not _valid_clause("CSF", "RS.MA-06")
    assert not _valid_clause("CSF", "DE.DP-01")  # 1.1 类别
    assert _valid_clause("MLPS", "8.1.4.1")
    assert _valid_clause("MLPS", "8.1.10.14")
    assert not _valid_clause("MLPS", "8.1.10.15")
    assert not _valid_clause("MLPS", "8.1.2.4")
    assert not _valid_clause("MLPS", "7.1.4.1")  # 第二级
    assert not _valid_clause("MLPS", "8.5.1.1")  # 扩展要求另批


def test_power_controls_mapped_to_ics_extension(data: tuple[dict, dict]) -> None:
    """电力行业项都要有工控扩展映射，确实无对应控制点的写进 ics_not_applicable 并说明理由。"""
    _, m = data
    na = m.get("ics_not_applicable", {})
    for cid, rows in m["mappings"].items():
        has = any(r["fw"] == "MLPS_ICS" for r in rows)
        if ".PWR." in cid:
            assert has != (cid in na), f"{cid}：工控扩展映射与不适用说明须二选一"
        else:
            assert not has, f"{cid}：工控扩展只用于电力行业项"
    for cid, why in na.items():
        assert ".PWR." in cid and cid in m["mappings"], cid
        assert 4 <= len(why) <= 40 and not any(w in why for w in FORBIDDEN), (cid, why)


def test_ics_clause_validator() -> None:
    assert _valid_clause("MLPS_ICS", "8.5.2.1")
    assert _valid_clause("MLPS_ICS", "8.5.3.3")
    assert not _valid_clause("MLPS_ICS", "8.5.4.2")
    assert not _valid_clause("MLPS_ICS", "8.5.6.1")
    assert not _valid_clause("MLPS_ICS", "8.1.2.1")


def test_sp80061_scope(data: tuple[dict, dict]) -> None:
    """SP 800-61r3：IRE 每项都要映射；SOC 只限处置、复盘、手册三项。"""
    _, m = data
    for cid, rows in m["mappings"].items():
        has = any(r["fw"] == "SP80061" for r in rows)
        if cid.startswith("IRE."):
            assert has, f"{cid} 缺 SP 800-61r3 映射"
        else:
            assert has == (cid in SP61_SOC), f"{cid}：SP 800-61r3 映射范围不对"


def test_sp80061_clauses_also_in_csf(data: tuple[dict, dict]) -> None:
    """r3 按 CSF 2.0 子类挂接：同一控制项挂的 r3 子类必须也出现在它的 CSF 映射里（自查补漏）。"""
    _, m = data
    for cid, rows in m["mappings"].items():
        csf = {r["clause"] for r in rows if r["fw"] == "CSF"}
        sp = {r["clause"] for r in rows if r["fw"] == "SP80061"}
        assert sp <= csf, f"{cid}：r3 挂接 {sorted(sp - csf)} 未见于 CSF 映射"


def test_sp80061_clause_validator() -> None:
    assert _valid_clause("SP80061", "RS.MA-04")
    assert not _valid_clause("SP80061", "RS.AN-01")  # 2.0 已撤销
    assert not _valid_clause("SP80061", "3.2.4")  # r2 章节号


def test_cloud_extension_scope(data: tuple[dict, dict]) -> None:
    """云扩展：云与容器监测必须映射；电力行业项（生产控制区不上云）不映射；至少覆盖 10 项。"""
    _, m = data
    mapped = {cid for cid, rows in m["mappings"].items() if any(r["fw"] == "MLPS_CLOUD" for r in rows)}
    assert CLOUD_REQUIRED <= mapped
    assert not {cid for cid in mapped if ".PWR." in cid}
    assert len(mapped) >= 10


def test_cloud_clause_validator() -> None:
    assert _valid_clause("MLPS_CLOUD", "8.2.4.7")
    assert _valid_clause("MLPS_CLOUD", "8.2.6.2")
    assert not _valid_clause("MLPS_CLOUD", "8.2.4.8")
    assert not _valid_clause("MLPS_CLOUD", "8.2.2.2")
    assert not _valid_clause("MLPS_CLOUD", "8.2.8.1")
    assert not _valid_clause("MLPS_CLOUD", "8.5.2.1")


def test_industry_controls_mapped_to_own_industry(data: tuple[dict, dict]) -> None:
    """行业项至少 2 条本行业规定，且不挂别的行业的规定。通用项可挂行业规定（第八批，知识健康 v3.3：
    框架标了 industries，B71 只在该行业项目的条款清单里列出），见 test_slots_v33。"""
    _, m = data
    for cid, rows in m["mappings"].items():
        fws = [r["fw"] for r in rows if r["fw"] in INDUSTRY_FW]
        if ".BNK." in cid:
            assert sum(f in BNK_FW for f in fws) >= 2, cid
            assert not [f for f in fws if f in PWR_FW], cid
        elif ".PWR." in cid:
            assert sum(f in PWR_FW for f in fws) >= 2, cid
            assert not [f for f in fws if f in BNK_FW], cid


def test_industry_clause_validator() -> None:
    assert _valid_clause("BNK_BCM", "99")
    assert _valid_clause("PWR_SCADA", "1")
    assert not _valid_clause("PBOC_IR", "34")
    assert not _valid_clause("PWR_NSM", "0")
    assert not _valid_clause("BNK_OUTS", "第十条")
    assert not _valid_clause("BNK_ITRM", "8.1.2.1")


# B33 第七批：这些控制项必须挂上指定的国家层面依据（四格交付件依据类章节直接引用）
NATIONAL_REQUIRED = {
    "IRE.RPT.02": {"CAC_IR", "CSL"},
    "IRE.GOV.03": {"GBT20986", "NIRP"},
    "IRE.GOV.02": {"GBT38645", "NIRP"},
    "IRE.GOV.01": {"CAC_IR"},
    "IRE.RSP.01": {"CSL", "GBT39204"},
    "SOC.PRC.01": {"GBT20986"},
    "SOC.PRC.05": {"GBT38645"},
    "SOC.TEC.05": {"CSL"},
    "SOC.PRC.03": {"GBT39204"},
}


def test_national_basis_coverage(data: tuple[dict, dict]) -> None:
    """第七批：SOC、IRE 控制项至少 95% 挂了国家层面依据（验收第 2 条依据类槽位 ≥95% 的支撑），指定项挂指定依据。"""
    _, m = data
    soc_ire = {cid: rows for cid, rows in m["mappings"].items() if cid.split(".")[0] in MAPPED_PRODUCTS}
    covered = [cid for cid, rows in soc_ire.items() if any(r["fw"] in NATIONAL_FW for r in rows)]
    assert len(covered) / len(soc_ire) >= 0.95, sorted(set(soc_ire) - set(covered))
    for cid, need in NATIONAL_REQUIRED.items():
        have = {r["fw"] for r in m["mappings"][cid]}
        assert need <= have, f"{cid} 缺 {sorted(need - have)}"


def test_national_clause_validator() -> None:
    assert _valid_clause("CAC_IR", "4")
    assert not _valid_clause("CAC_IR", "15")
    assert _valid_clause("CII_REG", "51")
    assert not _valid_clause("CII_REG", "第十八条")
    assert _valid_clause("CSL", "81")
    assert not _valid_clause("CSL", "82")
    assert _valid_clause("DSL", "21") and not _valid_clause("DSL", "56")
    assert _valid_clause("NDSR", "64") and not _valid_clause("NDSR", "65")
    assert _valid_clause("NIRP", "6.2")
    assert not _valid_clause("NIRP", "6.6")
    assert _valid_clause("GBT39204", "11.4")
    assert not _valid_clause("GBT39204", "11.5")
    assert not _valid_clause("GBT20986", "5.2.3")  # 只到章，不写细目
    assert not _valid_clause("GBT38645", "10")


def test_files_import_into_control_hub() -> None:
    """清单与映射原样经 controls.import_catalog() 校验并导入（中枢 v1 种子数据），重复导入不新增；不提交。"""
    from app.core.db import SessionLocal
    from app.kb import controls

    catalog = yaml.safe_load(CATALOG.read_text(encoding="utf-8"))
    mappings = yaml.safe_load(MAPPINGS.read_text(encoding="utf-8"))
    s = SessionLocal()
    try:
        controls.import_catalog(s, catalog, mappings)
        again = controls.import_catalog(s, catalog, mappings)
        assert again == {"controls": 0, "checkpoints": 0, "mappings": 0, "frameworks": 0}
    finally:
        s.rollback()
        s.close()


def test_iso_nsg_method_framework_coverage(data: tuple[dict, dict]) -> None:
    """第十批：ISO 每项挂 ISO 27001（附录 A 或正文条款），NSG 每项挂 CSF 2.0 子类；DSM 不挂方法框架。"""
    catalog, m = data
    for c in catalog["controls"]:
        fw = METHOD_FW.get(c["product"])
        if fw is None:
            continue
        rows = m["mappings"].get(c["id"], [])
        assert any(r["fw"] == fw for r in rows), f"{c['id']} 缺 {fw} 映射"
    for cid, rows in m["mappings"].items():
        if cid.startswith("DSM."):
            assert not any(r["fw"] in {"ISO27001", "CSF"} for r in rows), cid


def test_dsm_ndsr_coverage(data: tuple[dict, dict]) -> None:
    """B34 第 4 步：DSM 每项挂《网络数据安全管理条例》条号（条号经资料仓 src-a93c37ec 原文核对）。"""
    catalog, m = data
    dsm = [c["id"] for c in catalog["controls"] if c["product"] == "DSM"]
    assert dsm
    missing = [cid for cid in dsm if not any(r["fw"] == "NDSR" for r in m["mappings"].get(cid, []))]
    assert not missing, missing
    assert m["frameworks"]["NDSR"].get("basis", True) is not False  # 行政法规属依据层
