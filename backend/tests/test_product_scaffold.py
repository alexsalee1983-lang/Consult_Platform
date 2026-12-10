"""六期 A19 产品工厂第二刀：product-new 脚手架（docs/产品工厂范围稿.md 3.2）。只用虚拟产品 XYZ，全部写在 tmp_path。"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from app.cli import main as cli_main
from app.core.config import get_settings
from app.products import config, readiness, scaffold

from .test_product_outputs import check_outputs


def _new(base: Path) -> list[Path]:
    return scaffold.new("XYZ", name="虚拟产品 XYZ", domain="GOV", base=base)


def test_scaffold_passes_catalog_check_as_draft(tmp_path: Path) -> None:
    written = _new(tmp_path)
    rel = {p.relative_to(tmp_path).as_posix() for p in written}
    assert rel == {"products/xyz.yaml", "products/contract/xyz.yaml",
                   "knowledge/question_bank/xyz.yaml", "knowledge/virtual-clients/xyz/README.md"}
    cat = config.load(tmp_path)
    assert cat.problems == []
    prod = cat.products["XYZ"]
    assert (prod.status, prod.expert_review, prod.domain) == ("draft", "pending", "GOV")
    assert [d.code for d in prod.deliverables] == [f"D{i}" for i in range(1, 9)]
    assert prod.chain and all(s.agent for s in prod.chain)
    check_outputs(yaml.safe_load((tmp_path / "products" / "xyz.yaml").read_text(encoding="utf-8")), "xyz")


def test_scaffold_then_readiness_lists_todo(tmp_path: Path) -> None:
    """骨架生成后就绪自检：配置与输出包已过；占位文件算缺；元数据登记、Agent 段、控制项要人补。"""
    _new(tmp_path)
    cat = config.load(tmp_path)
    got = {i.name: i for i in readiness.check(cat.products["XYZ"], base=tmp_path, problems=cat.problems)}
    assert got["配置校验"].ok and got["输出包"].ok
    for name in ("知识元数据登记", "Agent 产品段", "控制项", "调研题库", "合同检查", "虚拟客户素材"):
        assert not got[name].ok, name
    assert any("占位" in m for m in got["调研题库"].missing)
    assert any("占位" in m for m in got["合同检查"].missing)
    assert any("占位" in m for m in got["虚拟客户素材"].missing)


def test_filled_material_replaces_placeholder(tmp_path: Path) -> None:
    _new(tmp_path)
    vc = tmp_path / "knowledge" / "virtual-clients" / "xyz"
    (vc / "notes-01-负责人.md").write_text("虚拟客户纪要\n", encoding="utf-8")
    (tmp_path / "products" / "contract" / "xyz.yaml").write_text("product: XYZ\nquestions: []\n", encoding="utf-8")
    cat = config.load(tmp_path)
    got = {i.name: i for i in readiness.check(cat.products["XYZ"], base=tmp_path, problems=cat.problems)}
    assert got["虚拟客户素材"].ok and got["合同检查"].ok
    assert not got["调研题库"].ok


@pytest.mark.parametrize(("code", "domain", "why"), [
    ("xyz", "GOV", "代号"), ("GEN", "GOV", "GEN"), ("XYZ", "ABC", "domain"),
])
def test_scaffold_rejects_bad_input(tmp_path: Path, code: str, domain: str, why: str) -> None:
    with pytest.raises(ValueError, match=why):
        scaffold.new(code, name="虚拟产品", domain=domain, base=tmp_path)
    assert not (tmp_path / "products").exists()


def test_scaffold_never_overwrites(tmp_path: Path) -> None:
    (tmp_path / "knowledge" / "question_bank").mkdir(parents=True)
    keep = tmp_path / "knowledge" / "question_bank" / "xyz.yaml"
    keep.write_text("product: XYZ\n", encoding="utf-8")
    with pytest.raises(ValueError, match="已存在"):
        _new(tmp_path)
    assert keep.read_text(encoding="utf-8") == "product: XYZ\n"
    assert not (tmp_path / "products" / "xyz.yaml").exists()


def test_cli_product_new(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(get_settings(), "catalog_dir", str(tmp_path))
    assert cli_main(["product-new", "XYZ", "--name", "虚拟产品 XYZ", "--domain", "GOV"]) == 0
    out = capsys.readouterr().out
    assert "products/xyz.yaml" in out and "draft" in out
    assert "app/kb/meta.py" in out and "agents/roles" in out      # 不自动改的两处，打印成手工清单
    assert "缺 [必需] 调研题库" in out                                # 紧接着跑就绪自检
    assert cli_main(["product-new", "XYZ", "--name", "虚拟产品 XYZ", "--domain", "GOV"]) == 1
    assert "已存在" in capsys.readouterr().err
