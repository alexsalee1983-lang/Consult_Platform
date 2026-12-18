"""六期 O5（#1584，总成 6.9 第 2、3 条）：产品视图 view.view_kind（依据 / 能力，SOC、IRE 选能力视角）与槽位多值 mounts
（一个槽位可挂多个视角的多个节点）。格式由 config.parse_product / parse_slots 校验。"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from app.products import config

ROOT = Path(__file__).resolve().parents[2] / "products"


def _slot(**extra: object) -> tuple[tuple[dict, ...], list[str]]:
    out: list[str] = []
    raw = [{"id": "s1", "type": "MTD", "query": "检索词", **extra}]
    return config.parse_slots(config._P("t", out), raw), out


def test_catalog_views() -> None:
    cat = config.load()
    assert cat.products["SOC"].view_kind == "能力" and cat.products["IRE"].view_kind == "能力"
    assert cat.products["DSM"].view_kind == "依据"   # 未写 = 依据视角


def test_mounts_multi_value() -> None:
    slots, out = _slot(mounts=[{"view": "能力", "node": "CAP.SOC.01"}, {"view": "依据", "node": "SOC.PRC.02.a"}])
    assert out == []
    assert slots[0]["mounts"] == [{"view": "能力", "node": "CAP.SOC.01"}, {"view": "依据", "node": "SOC.PRC.02.a"}]


def test_no_mounts_key_unchanged() -> None:
    slots, out = _slot()
    assert out == [] and "mounts" not in slots[0]


@pytest.mark.parametrize("mounts", [
    "CAP.SOC.01",                                                   # 不是列表
    [{"view": "威胁", "node": "T1"}],                               # 七期视角，六期不收
    [{"view": "能力"}],                                             # 缺节点
    [{"view": "能力", "node": "含 空格"}],                          # 节点编号不合法
    [{"view": "能力", "node": "C1"}, {"view": "能力", "node": "C1"}],   # 重复
    [{"view": "能力", "node": f"C{i}"} for i in range(config.MAX_SLOT_MOUNTS + 1)],
])
def test_bad_mounts_rejected(mounts: object) -> None:
    slots, out = _slot(mounts=mounts)
    assert slots == () and out and "mounts" in out[0]


def _write_product(tmp_path: Path, view: object) -> list[str]:
    data = yaml.safe_load((ROOT / "soc.yaml").read_text(encoding="utf-8"))
    data["view"]["view_kind"] = view
    path = tmp_path / "soc.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    out: list[str] = []
    config.parse_product(path, out)
    return out


def test_bad_product_view_rejected(tmp_path: Path) -> None:
    assert any("view_kind" in m for m in _write_product(tmp_path, "威胁"))
    assert not any("view_kind" in m for m in _write_product(tmp_path, "依据"))
