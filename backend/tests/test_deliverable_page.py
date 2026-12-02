"""五期 A55：交付件页四样统一——改法分两类（工具类只读、文稿类可改标人工定稿）与组件页签由产品配置驱动。

依据 docs/交付链人机分工与页面.md 第一节；配置字段 deliverables[].edit（doc 文稿类 / tool 工具类，缺省 doc）。
"""
from pathlib import Path

import pytest
import yaml

from app.main import app
from app.products import config as product_config

from .conftest import create_user, logged_in_client
from .test_deliverables import _base, _new_project

REPO = Path(__file__).resolve().parents[2]
PRODUCTS = ["soc", "ire", "dsm", "iso", "nsg"]


@pytest.mark.parametrize("stem", PRODUCTS)
def test_edit_class_in_config(stem: str) -> None:
    """D2 全部、D3 事实表是工具类（只读）；D1、D4～D8 是文稿类（可改稿）。五个产品同一骨架。"""
    prod = product_config.parse_product(REPO / "products" / f"{stem}.yaml", [])
    assert prod is not None
    edit = {d.code: d.edit for d in prod.deliverables}
    assert edit["D2"] == "tool" and edit["D3"] == "tool"
    assert all(v == "doc" for k, v in edit.items() if k not in ("D2", "D3"))


def test_edit_class_rejects_unknown(tmp_path: Path) -> None:
    data = yaml.safe_load((REPO / "products" / "soc.yaml").read_text(encoding="utf-8"))
    data["deliverables"][0]["edit"] = "free"
    f = tmp_path / "soc.yaml"
    f.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    out: list[str] = []
    product_config.parse_product(f, out)
    assert any("edit" in x for x in out)


@pytest.fixture()
def proj():
    code = _new_project()
    user = create_user(("consultant",), {code: "member"})
    c = logged_in_client(app, user)
    yield code, c
    c.__exit__(None, None, None)


def test_detail_carries_edit_class_and_tabs(proj):
    code, c = proj
    d4 = c.get(_base(code, "D4")).json()
    assert d4["edit"] == "doc"
    tabs = d4["tabs"]
    assert [t["format"] for t in tabs] == ["docx", "xlsx", "pptx"]   # Word / Excel / PPT 固定顺序
    word, excel, ppt = tabs
    assert word["label"] == "现状评估报告 · Word" and word["view"] == "doc"
    assert excel["view"] == "findings" and "发现表" in excel["label"] and excel["label"].endswith("Excel")
    assert ppt["label"] == "分析汇报 PPT" and ppt["view"] == "slides"
    assert set(word) == {"format", "label", "view", "components"}
    d3 = c.get(_base(code, "D3")).json()
    assert d3["edit"] == "tool"
    # 平台内部组件（format: platform）不出页签
    d1 = c.get(_base(code, "D1")).json()
    assert all(t["format"] != "platform" for t in d1["tabs"])
    assert all("项目定制项清单" not in t["label"] for t in d1["tabs"])


def test_section_row_marks_human_final(proj):
    code, c = proj
    assert c.put(f"{_base(code)}/outline", json={"titles": ["现状概述"]}).status_code == 200
    assert c.get(_base(code)).json()["sections"][0]["human_final"] is False
    assert c.put(f"{_base(code)}/sections/1", json={"body": "BANK-A 值班交接为纸质记录 [O-01]。"}).status_code == 201
    assert c.get(_base(code)).json()["sections"][0]["human_final"] is True
