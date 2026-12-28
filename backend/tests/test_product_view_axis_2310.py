"""#2310（总成 6.6 第 6 条、6.1）：产品页页头标视角（能力 / 依据），并作知识全景热力的默认展开轴。
SOC、IRE 配能力视角，DSM 等维持依据视角；取值走产品配置（products/*.yaml view.view_kind），非法值被拒。只用虚拟数据。"""
from pathlib import Path

import pytest
import yaml

from app.main import app
from app.products import config

from .conftest import create_user, logged_in_client

AXIS = {"SOC": "能力", "IRE": "能力", "DSM": "依据"}


def test_product_page_returns_view_axis() -> None:
    with logged_in_client(app, create_user(("consultant",))) as c:
        for code, kind in AXIS.items():
            r = c.get(f"/api/kb/products/{code}")
            assert r.status_code == 200, code
            assert r.json()["view_kind"] == kind, code


def test_panorama_default_axis_follows_product() -> None:
    with logged_in_client(app, create_user(("consultant",))) as c:
        for code, kind in AXIS.items():
            p = c.get("/api/kb/panorama", params={"view": "product", "product": code}).json()
            assert p["view_kind"] == kind, code
            assert ("capabilities" in p) == (kind == "能力"), code


@pytest.mark.parametrize("bad", ["威胁", "capability", 1])
def test_illegal_view_axis_rejected(tmp_path: Path, bad: object) -> None:
    root = Path(__file__).resolve().parents[2] / "products"
    data = yaml.safe_load((root / "dsm.yaml").read_text(encoding="utf-8"))
    data.setdefault("view", {})["view_kind"] = bad
    path = tmp_path / "dsm.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    out: list[str] = []
    config.parse_product(path, out)
    assert any("view_kind" in m for m in out)
