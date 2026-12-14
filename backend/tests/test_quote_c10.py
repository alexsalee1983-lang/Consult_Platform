"""六期 #1090 C10：立项页报价估算（只作对照），偏差超 15% 提示项目经理。"""
import secrets

import pytest

from app.core.permissions import PROJECT_LEAD
from app.main import app
from app.project import intake, quote

from .conftest import create_user, logged_in_client


def test_parse_amount_tier_scale():
    assert quote.parse_amount("合同总价 48 万元") == 48
    assert quote.parse_amount("¥1,200,000 元") == 120
    assert quote.parse_amount("1.2亿") == 12000
    assert quote.parse_amount("合同未写明") is None
    assert quote.parse_tier("标准") == "standard" and quote.parse_tier("deep") == "deep"
    assert quote.parse_tier("标准或深度") is None and quote.parse_tier("") is None
    assert quote.parse_tier("轻量") is None and quote.parse_tier("lite") is None   # A193：轻量档不做（#1228 Q2）
    assert quote.parse_scale("机构 3 家 · 系统 23 个 · 受访部门 6 个") == {"orgs": 3, "systems": 23, "depts": 6}
    assert quote.parse_scale("") == {}


def _f(**kw):
    return {k: {"value": v, "state": "verified"} for k, v in kw.items()}


def test_estimate_deviation_and_alert():
    scale = "机构 3 家 · 系统 23 个 · 受访部门 6 个"
    e = quote.estimate(_f(consult_tier="标准", scale=scale, amount="48 万元"))
    assert e["factor"] == 1.38 and e["days"] == 97 and e["est_amount"] == 48.5
    assert not e["alert"] and e["text"] == "约 97 人日 · 与合同金额偏差 +1%"
    low = quote.estimate(_f(consult_tier="标准", scale=scale, amount="80 万元"))
    assert low["alert"] and low["deviation"] < -0.15 and "档位与合同不符" in low["text"] and "−" in low["text"]
    high = quote.estimate(_f(consult_tier="深度", scale=scale, amount="48 万元"))
    assert high["alert"] and high["deviation"] > 0.15
    nomoney = quote.estimate(_f(consult_tier="标准"))
    assert nomoney["days"] == 70 and nomoney["deviation"] is None and not nomoney["alert"] and "无法对照" in nomoney["text"]
    assert quote.estimate(_f(amount="48 万元")) is None                         # 没选档位不出估算


def test_product_override():
    e = quote.estimate(_f(consult_tier="标准", amount="100 万"),
                       {"base_days": {"standard": 100}, "day_rate": 1, "threshold": 0.2, "rev": "r2", "bogus": 9})
    assert e["days"] == 100 and e["deviation"] == 0 and e["threshold"] == 0.2 and e["rev"] == "r2"


@pytest.fixture()
def lead():
    c = logged_in_client(app, create_user((PROJECT_LEAD,)))
    yield c
    c.close()


def test_intake_overview_carries_quote(lead):
    code = f"QT-{secrets.token_hex(3).upper()}"
    r = lead.post("/api/projects", json={"code": code, "tier": "strict", "product": "SOC", "industry": "银行/金融",
                                         "intake": True})
    assert r.status_code == 201, r.text
    st = lead.get(f"/api/projects/{code}/intake").json()
    assert st["quote"] is None
    assert {"amount", "consult_tier", "scale"} <= {f["key"] for f in st["fields"]}
    fields = {k: {"value": "", "state": "unstated"} for k in intake.FIELD_KEYS}
    fields.update(_f(consult_tier="深度", amount="48 万元", scale="机构 3 家 · 系统 23 个 · 受访部门 6 个"))
    assert lead.put(f"/api/projects/{code}/intake/card", json={"fields": fields, "checked": False}).status_code == 200
    q = lead.get(f"/api/projects/{code}/intake").json()["quote"]
    assert q["tier_name"] == "深度" and q["alert"] and q["note"].startswith("只作对照")
