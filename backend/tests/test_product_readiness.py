"""六期 A19 产品工厂第一刀：就绪自检（docs/产品工厂范围稿.md 3.1）。只用虚拟产品 XYZ。"""
from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from app.cli import main as cli_main
from app.core.permissions import PROJECT_LEAD
from app.kb import meta
from app.main import app
from app.products import config, readiness

from .conftest import create_user, logged_in_client

REQUIRED = {"配置校验", "知识元数据登记", "Agent 产品段", "控制项", "调研题库", "合同检查", "输出包", "虚拟客户素材"}


def _xyz() -> config.Product:
    """仓库 SOC 配置换成虚拟代号 XYZ：outputs、交付件齐全，其余文件都还没有。"""
    soc = config.load().products["SOC"]
    return dataclasses.replace(soc, code="XYZ", name="虚拟产品 XYZ", status="draft")


def _agents(tmp: Path, codes: tuple[str, ...]) -> Path:
    d = tmp / "agents"
    (d / "roles").mkdir(parents=True)
    body = "".join(f"## 产品：{c}\n内容\n\n" for c in codes)
    (d / "roles" / "report-writer.md").write_text("# 报告\n\n" + body, encoding="utf-8")
    (d / "roles" / "kb-curator.md").write_text("# 无产品段的角色不要求\n", encoding="utf-8")
    return d


def _by_name(items: list[readiness.Item]) -> dict[str, readiness.Item]:
    return {i.name: i for i in items}


def test_yaml_only_product_reports_each_gap(tmp_path: Path) -> None:
    """只有 yaml 的 XYZ：Agent 产品段、题库、合同检查、虚拟客户素材、控制项、元数据登记逐项报缺。"""
    items = readiness.check(_xyz(), base=tmp_path, agents=_agents(tmp_path, ("SOC",)), problems=[])
    got = _by_name(items)
    assert REQUIRED <= set(got)
    assert all(got[n].level == "必需" for n in REQUIRED)
    for name in ("知识元数据登记", "Agent 产品段", "控制项", "调研题库", "合同检查", "虚拟客户素材"):
        assert not got[name].ok, name
        assert got[name].missing, name
    assert "report-writer.md" in got["Agent 产品段"].missing
    assert "kb-curator.md" not in got["Agent 产品段"].missing
    assert "knowledge/question_bank/xyz.yaml" in got["调研题库"].missing
    assert "products/contract/xyz.yaml" in got["合同检查"].missing
    assert got["配置校验"].ok and got["输出包"].ok
    s = readiness.summary(items)
    assert s["total"] == len(items) and s["passed"] < s["total"] and s["required_ok"] is False
    assert {m["name"] for m in s["missing"]} >= {"调研题库", "合同检查"}


def test_filled_product_passes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(meta.PRODUCTS, "XYZ", "虚拟产品 XYZ")
    (tmp_path / "knowledge" / "controls").mkdir(parents=True)
    (tmp_path / "knowledge" / "controls" / "v0.yaml").write_text(
        "controls:\n- {id: XYZ.ORG.01, product: XYZ, name: 组织}\n", encoding="utf-8")
    (tmp_path / "knowledge" / "question_bank").mkdir()
    (tmp_path / "knowledge" / "question_bank" / "xyz.yaml").write_text("questions: []\n", encoding="utf-8")
    (tmp_path / "products" / "contract").mkdir(parents=True)
    (tmp_path / "products" / "contract" / "xyz.yaml").write_text("{}\n", encoding="utf-8")
    (tmp_path / "knowledge" / "virtual-clients" / "xyz").mkdir(parents=True)
    (tmp_path / "knowledge" / "virtual-clients" / "xyz" / "notes-01.md").write_text("虚拟\n", encoding="utf-8")
    from app.core.config import get_settings
    s = get_settings()
    monkeypatch.setattr(s, "kb_signoff_owners", "XYZ:zj9")
    monkeypatch.setattr(s, "kb_writable_targets", "XYZ·银行=0.7")
    monkeypatch.setattr(s, "baseline_projects", "XYZ-BASE")
    from app.services import automation_ledger, indicators_v4
    monkeypatch.setattr(indicators_v4, "PRODUCTS", (*indicators_v4.PRODUCTS, "XYZ"))
    monkeypatch.setattr(automation_ledger, "LIFETIME_PRODUCTS", (*automation_ledger.LIFETIME_PRODUCTS, "XYZ"))
    items = readiness.check(_xyz(), base=tmp_path, agents=_agents(tmp_path, ("SOC", "XYZ")), problems=[])
    assert [i.name for i in items if not i.ok] == []
    assert readiness.summary(items) == {"passed": len(items), "total": len(items), "required_ok": True, "missing": []}


def test_outputs_and_catalog_problems(tmp_path: Path) -> None:
    prod = _xyz()
    raw = dict(prod.raw, outputs={k: v for k, v in prod.raw["outputs"].items() if k not in ("D3", "closeout")})
    items = _by_name(readiness.check(dataclasses.replace(prod, raw=raw), base=tmp_path,
                                     agents=_agents(tmp_path, ("XYZ",)), problems=["xyz.yaml：缺 name"]))
    assert not items["输出包"].ok and set(items["输出包"].missing) == {"D3", "closeout"}
    assert not items["配置校验"].ok and items["配置校验"].missing == ["xyz.yaml：缺 name"]


def test_repo_products_required_all_pass() -> None:
    """仓库现有产品的必需项全部通过（防退化）；运行层配置只是建议。"""
    cat = config.load()
    assert cat.products
    for code, prod in cat.products.items():
        items = readiness.check(prod, problems=cat.problems)
        bad = [(i.name, i.missing) for i in items if i.level == "必需" and not i.ok]
        assert bad == [], code


def test_cli_product_check(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli_main(["product-check", "SOC"]) == 0
    out = capsys.readouterr().out
    assert "SOC" in out and "必需项全部通过" in out
    assert cli_main(["product-check"]) == 0
    assert cli_main(["product-check", "XYZ"]) == 1


def test_catalog_products_returns_readiness() -> None:
    c = logged_in_client(app, create_user((PROJECT_LEAD,)))
    try:
        ps = c.get("/api/catalog/products").json()
    finally:
        c.__exit__(None, None, None)
    soc = next(p for p in ps if p["code"] == "SOC")
    r = soc["readiness"]
    assert r["total"] >= len(REQUIRED) and 0 <= r["passed"] <= r["total"] and r["required_ok"] is True
    assert all({"name", "level", "missing"} <= set(m) for m in r["missing"])


def test_hardcoded_defaults_reported_as_suggestion(tmp_path: Path) -> None:
    """范围稿 3.3：代码里写死 SOC/IRE 的默认值不覆盖新产品时，以“建议”项报出位置，不影响必需项。"""
    got = _by_name(readiness.check(_xyz(), base=tmp_path, agents=_agents(tmp_path, ("XYZ",)), problems=[]))
    item = got["代码内写死的产品默认值"]
    assert item.level == "建议" and not item.ok
    assert any("indicators_v4.py" in m for m in item.missing)
    assert any("automation_ledger.py" in m for m in item.missing)
    soc = _by_name(readiness.check(config.load().products["SOC"], problems=[]))["代码内写死的产品默认值"]
    assert soc.ok and soc.missing == []
    ire = _by_name(readiness.check(config.load().products["IRE"], problems=[]))["代码内写死的产品默认值"]
    assert [m for m in ire.missing if "indicators_v4.py" in m] == []
    assert any("automation_ledger.py" in m for m in ire.missing)
