"""六期知识中心 v3.3 第 1 波：槽位新格式（C10/B65）与依据条款清单（B71）。"""
from __future__ import annotations

import shutil
from pathlib import Path

import yaml

from app.kb import slot_spec
from app.products import config

REPO = config.catalog_dir()


def _parse(raw: list) -> tuple[tuple, list[str]]:
    out: list[str] = []
    return config.parse_slots(config._P("t", out), raw), out


def test_new_format_slot_parses() -> None:
    got, out = _parse([{"id": "d4-ch3-src", "chapter": "SOC.D4.ch3", "type": "SRC", "query": "安全监测 条款",
                        "checkpoint": "SOC.ORG.01.a", "layer": "依据", "scope": {"industries": ["银行"],
                                                                                  "jurisdictions": ["CN"]},
                        "required": True}])
    assert out == []
    assert got[0]["checkpoint"] == "SOC.ORG.01.a" and got[0]["layer"] == "依据"
    assert got[0]["scope"] == {"industries": ["银行"], "jurisdictions": ["CN"]}


def test_old_format_slot_unchanged() -> None:
    got, out = _parse([{"id": "a", "type": "MTD", "query": "q", "need": 2}])
    assert out == [] and "checkpoint" not in got[0] and "layer" not in got[0]


def test_new_format_errors() -> None:
    cases = [
        ({"checkpoint": "SOC.ORG.01"}, "layer"),                                   # 新格式缺层
        ({"checkpoint": "SOC.ORG.01", "layer": "实践"}, "不属于实践层"),            # MTD 不属于实践层
        ({"checkpoint": "soc-org", "layer": "方法"}, "checkpoint"),                # 编号格式
        ({"checkpoint": "SOC.ORG.01", "layer": "方法", "scope": {"行业": ["银行"]}}, "scope"),
        ({"checkpoint": "SOC.ORG.01", "layer": "方法", "scope": {"industries": "银行"}}, "scope"),
    ]
    for extra, word in cases:
        got, out = _parse([{"id": "a", "type": "MTD", "query": "q", **extra}])
        assert got == () and any(word in m for m in out), (extra, out)


def test_basis_clauses_bank_vs_power() -> None:
    bank = slot_spec.basis_clauses("SOC", "银行", "CN")
    power = slot_spec.basis_clauses("SOC", "电力", "CN")
    fws_bank = {c["fw"] for i in bank["items"] for c in i["clauses"]}
    fws_power = {c["fw"] for i in power["items"] for c in i["clauses"]}
    assert {"BNK_ITRM", "MLPS", "CSL"} <= fws_bank and not fws_bank & {"PWR_SCADA", "PWR_NSM", "MLPS_ICS"}
    assert {"PWR_SCADA", "MLPS_ICS"} <= fws_power and not fws_power & {"BNK_ITRM", "PBOC_IR"}
    # 国际方法框架只作参考、云扩展只在写了部署形态时进清单
    assert not (fws_bank | fws_power) & {"ISO27001", "CSF", "SP80061", "MLPS_CLOUD"}
    cloud = slot_spec.basis_clauses("SOC", "银行", "CN", deployment="云")
    assert any(c["fw"] == "MLPS_CLOUD" for i in cloud["items"] for c in i["clauses"])
    # 行业专属控制项：银行项不进电力清单，反之亦然；到检查点
    refs_bank = {i["checkpoint"] for i in bank["items"]}
    assert "SOC.BNK.04.a" in refs_bank and not any(r.startswith("SOC.PWR.") for r in refs_bank)
    assert bank["not_applicable"] > 0 and bank["clauses"] > 0
    # 海外辖区：中国大陆框架都不适用，检查点全部报缺映射（实情，不降口径）
    hk = slot_spec.basis_clauses("SOC", "银行", "HK")
    assert hk["clauses"] == 0 and len(hk["missing"]) == hk["checkpoints"] > 0


def _copy_repo(tmp_path: Path) -> Path:
    for d in ("products", "modules", "industries"):
        if (REPO / d).is_dir():
            shutil.copytree(REPO / d, tmp_path / d)
    shutil.copytree(REPO / "knowledge" / "controls", tmp_path / "knowledge" / "controls")
    return tmp_path


def test_missing_mapping_and_checkpoint_narrowing(tmp_path: Path) -> None:
    root = _copy_repo(tmp_path)
    mp = root / "knowledge" / "controls" / "mappings_v0.yaml"
    data = yaml.safe_load(mp.read_text(encoding="utf-8"))
    data["mappings"]["SOC.ORG.01"] = [{"fw": "ISO27001", "clause": "A.5.2", "rel": "交集", "strength": 7, "why": "x"}]
    data["mappings"]["SOC.ORG.02"] = [{"fw": "MLPS", "clause": "8.1.8.3", "rel": "交集", "strength": 7, "why": "x",
                                       "checkpoints": ["a"]}]
    mp.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    r = slot_spec.basis_clauses("SOC", "银行", "CN", base=root)
    assert {"SOC.ORG.01.a", "SOC.ORG.01.b", "SOC.ORG.01.c"} <= set(r["missing"])   # 只有国际框架 = 缺映射
    assert "SOC.ORG.02.a" not in r["missing"] and "SOC.ORG.02.b" in r["missing"]     # 映射收窄到检查点 a


def test_check_slots_against_catalog(tmp_path: Path) -> None:
    root = _copy_repo(tmp_path)
    problems, stats = slot_spec.check_slots(root)
    assert problems == [] and stats["SOC"]["old"] == 0 and stats["IRE"]["old"] == 0   # #751：SOC、IRE 全部新格式
    before = stats["SOC"]["new"]
    p = root / "products" / "soc.yaml"
    data = yaml.safe_load(p.read_text(encoding="utf-8"))
    step = next(s for s in data["chain"] if s.get("slots"))
    replaced = len(step["slots"])
    step["slots"] = [
        {"id": "ok", "type": "SRC", "query": "q", "checkpoint": "SOC.BNK.04.a", "layer": "依据",
         "scope": {"industries": ["银行"], "jurisdictions": ["CN"]}},
        {"id": "nocp", "type": "MTD", "query": "q", "checkpoint": "SOC.ORG.01.z", "layer": "方法"},
        {"id": "noctl", "type": "MTD", "query": "q", "checkpoint": "SOC.ORG.99", "layer": "方法"},
        {"id": "ind", "type": "PIT", "query": "q", "checkpoint": "SOC.BNK.04", "layer": "实践",
         "scope": {"industries": ["电力"], "jurisdictions": ["HK"]}},
    ]
    p.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    problems, stats = slot_spec.check_slots(root)
    text = "\n".join(problems)
    assert stats["SOC"]["new"] == before - replaced + 4
    assert "没有检查点 z" in text and "SOC.ORG.99 不在控制项清单" in text
    assert "适用行业 ['电力']" in text and "适用辖区 ['HK']" in text
    assert " ok：" not in text


def test_repo_slots_and_mappings_clean() -> None:
    problems, _ = slot_spec.check_slots()
    assert problems == []


def test_cli_commands(tmp_path: Path, capsys) -> None:
    import argparse
    import json

    from app import cli

    out = tmp_path / "c.json"
    assert cli.kb_basis_clauses(argparse.Namespace(product="IRE", industry="电力", jurisdiction="CN",
                                                   deployment="", out=str(out))) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["checkpoints"] > 0
    assert cli.kb_slot_check(argparse.Namespace(strict=None)) == 0
    assert cli.kb_slot_check(argparse.Namespace(strict=["SOC", "IRE"])) == 0   # #751：SOC、IRE 旧格式为 0
    assert "SOC：新格式" in capsys.readouterr().out


def test_framework_scope_key_checked() -> None:
    import pytest

    from app.kb import controls

    with pytest.raises(controls.ControlDataError, match="适用范围维度未知"):
        controls._validate_mappings(set(), {"frameworks": {"X": {"name": "x", "version": "1", "scope": {"行业": []}}}})
