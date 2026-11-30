"""五期 C17：改稿蒸馏规则草稿（products/revision_rules/*.yaml）。

规则由 F4 改稿与驳回特征（含 A35② 在线改稿意图）归纳，先标“待专家认可”，专家认可（status 改为“已认可”）后
才进起草提示；草稿不进提示，规则不受 F4 挖掘开关影响（规则文本不含项目数据）。
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.products import config
from app.project import revision_features as rf
from tests.test_runs import _note, _run, _work, model, proj  # noqa: F401


def test_repo_rules_valid_and_all_pending():
    base = config.catalog_dir()
    assert rf.validate_rules(base) == []
    for code in ("SOC", "IRE"):
        rules = rf.load_rules(code, base)
        assert len(rules) >= 8, code
        assert {r["status"] for r in rules} == {"待专家认可"}, code


def test_pending_rules_not_in_prompt():
    with SessionLocal() as db:
        for d in ("D3", "D4", "D5", "D6", "D7", "D8"):
            assert rf.prompt_hint(db, d, "SOC") == ""
            assert rf.prompt_hint(db, d, "IRE") == ""


def _write(base: Path, code: str, rules: list[dict]) -> None:
    (base / "products" / "revision_rules").mkdir(parents=True, exist_ok=True)
    (base / "products" / "revision_rules" / f"{code.lower()}.yaml").write_text(
        yaml.safe_dump({"product": code, "rules": rules}, allow_unicode=True), encoding="utf-8")


def _rule(i: str, d: str, status: str, text: str) -> dict:
    return {"id": i, "deliverable": d, "signal": "fact", "rule": text, "basis": "测试", "status": status}


@pytest.fixture()
def tmp_catalog(tmp_path, monkeypatch):
    real = config.catalog_dir()
    (tmp_path / "products").mkdir()
    for f in (real / "products").glob("*.yaml"):
        (tmp_path / "products" / f.name).write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(get_settings(), "catalog_dir", str(tmp_path))
    return tmp_path


def test_approved_rules_enter_prompt_by_product_and_deliverable(tmp_catalog):
    _write(tmp_catalog, "SOC", [_rule("SOC-R01", "D4", "已认可", "现状判断挂证据编号"),
                                _rule("SOC-R02", "*", "已认可", "称呼统一按项目卡"),
                                _rule("SOC-R03", "D4", "待专家认可", "草稿规则不进提示")])
    assert rf.validate_rules(tmp_catalog) == []
    with SessionLocal() as db:
        hint = rf.prompt_hint(db, "D4", "SOC")
        assert "现状判断挂证据编号" in hint and "称呼统一按项目卡" in hint and "草稿规则" not in hint
        assert "现状判断" not in rf.prompt_hint(db, "D5", "SOC") and "称呼统一" in rf.prompt_hint(db, "D5", "SOC")
        assert rf.prompt_hint(db, "D4", "IRE") == ""
        assert rf.prompt_hint(db, "D4") == ""


def test_validate_rejects_bad_rules(tmp_catalog):
    _write(tmp_catalog, "SOC", [_rule("SOC-R01", "D99", "已认可", "x"),
                                {**_rule("SOC-R01", "D4", "通过", "出具测评结论"), "signal": "other"},
                                _rule("IRE-R01", "D4", "已认可", "口令 password=Abc12345!x 写进剧本")])
    problems = "\n".join(rf.validate_rules(tmp_catalog))
    for want in ("D99", "重复", "通过", "other", "测评结论", "机密级", "前缀"):
        assert want in problems, want


def test_approved_rule_reaches_chain_prompt(proj, model, monkeypatch):  # noqa: F811
    """回归（CI #608）：交付链起草步骤按项目配置快照取产品（Project 没有 product 字段），已认可规则进起草提示。"""
    rules = {"SOC": [_rule("SOC-R01", "D5", "已认可", "设计目标逐条对应差距编号")]}
    monkeypatch.setattr(rf, "load_rules", lambda product, base=None: rules.get(product, []))
    code, c = proj
    _note(c, code)
    r = c.post(f"/api/projects/{code}/runs")
    assert r.status_code == 202, r.text
    _work()
    assert _run(c, code, r.json()["id"])["status"] == "done"
    assert "设计目标逐条对应差距编号" in model.prompt("起草 D5")
    assert "设计目标逐条对应差距编号" not in model.prompt("起草 D8")
