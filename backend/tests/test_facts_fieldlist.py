"""六期 A234（#1534）：规则与阈值 › 产品与模块配置显示全景字段清单（产品 × 9 维度）与产品基线。

- /api/catalog/products 每个产品带 facts（9 维度字段数与字段名，与 products/facts/catalog.yaml 一致，按 products 过滤）
  和 baselines（问卷、资料清单、观察清单，版本随产品配置）。
- 字段清单改动由知识管理员提议，出一张负责人审批卡（只采纳不自动生效）；其他角色 403；理由过机密级检测。
"""
import pytest
from sqlalchemy import delete

from app.core.db import SessionLocal
from app.main import app
from app.models import RuntimeConfigItem, RuntimeConfigVersion
from app.project import facts
from app.services import rule_set, runtime_config
from .conftest import create_user, logged_in_client

URL = "/api/settings/rules/fieldlist"


@pytest.fixture(autouse=True)
def _clean():
    def wipe():
        with SessionLocal() as db:
            db.execute(delete(RuntimeConfigItem))
            db.execute(delete(RuntimeConfigVersion))
            db.commit()
        runtime_config.reset_process_state()

    wipe()
    yield
    wipe()


def _products() -> list[dict]:
    c = logged_in_client(app, create_user(("project_lead",)))
    try:
        return c.get("/api/catalog/products").json()
    finally:
        c.__exit__(None, None, None)


def test_catalog_products_carry_fieldlist_matrix() -> None:
    ps = {p["code"]: p for p in _products()}
    dims = facts.dimensions()
    for code in ("DSM", "SOC"):
        m = ps[code]["facts"]
        assert [d["key"] for d in m] == [d.key for d in dims] and len(m) == 9
        for got, d in zip(m, dims, strict=True):
            want = [f.label for f in d.fields if not f.products or code in f.products]
            assert got["name"] == d.name and got["count"] == len(want) and got["fields"] == want
    client = lambda code: next(d for d in ps[code]["facts"] if d["key"] == "client")   # noqa: E731
    assert "核心业务系统与数据目录" in client("DSM")["fields"]
    assert "核心业务系统与数据目录" not in client("SOC")["fields"]
    assert ps["DSM"]["facts_total"] == sum(d["count"] for d in ps["DSM"]["facts"])


def test_catalog_products_carry_baselines() -> None:
    dsm = next(p for p in _products() if p["code"] == "DSM")
    b = {x["kind"]: x for x in dsm["baselines"]}
    assert list(b) == ["问卷", "资料清单", "观察清单"]
    assert all(x["version"] == dsm["version"] for x in b.values())
    assert b["资料清单"]["items"] == 7 and b["资料清单"]["required"] == 4
    assert b["问卷"]["items"] == 30


def test_fieldlist_propose_makes_lead_card() -> None:
    km, lead, pm = (create_user(r) for r in (("knowledge_admin",), ("project_lead",), ("consultant",)))
    ck, cl, cp = (logged_in_client(app, u) for u in (km, lead, pm))
    try:
        body = {"product": "DSM", "dimension": "constraints", "reason": "BANK-A 复盘：约束维度加“上线窗口”字段"}
        assert cl.post(URL, json=body).status_code == 403
        assert cp.post(URL, json=body).status_code == 403
        assert ck.post(URL, json={**body, "dimension": "nope"}).status_code == 422
        assert ck.post(URL, json={**body, "product": "XYZ"}).status_code == 422
        assert ck.post(URL, json={**body, "reason": "口令 password=Abc12345!"}).status_code == 422
        r = ck.post(URL, json=body)
        assert r.status_code == 201, r.text
        assert ck.post(URL, json=body).json()["created"] is False     # 同一提议不重复出卡
        with SessionLocal() as db:
            cards = rule_set.pending_cards(db)
        card = next(c for c in cards if c["id"] == r.json()["id"])
        assert card["kind"] == "template" and "全景字段清单" in card["items"][0]["label"]
        assert "约束" in card["items"][0]["label"] and card["requested_by"] == km[0]
    finally:
        for c in (ck, cl, cp):
            c.__exit__(None, None, None)
