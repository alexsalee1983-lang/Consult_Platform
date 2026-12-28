"""四期 F2③：v4.0 验收口径（经验萃取跳过率、四格分列、四格可写率，v3.3 第 4 波起取 B70 对账）。"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import Project
from app.services import indicators_v4

from .test_indicators import NOW, _sign
from .test_kb_citations import library  # noqa: F401


def _p(db, industry: str, service: str = "SOC 运营体系设计") -> Project:
    p = Project(code=f"V4-{secrets.token_hex(3).upper()}", service=service, industry=industry, tier="standard")
    db.add(p)
    db.flush()
    return p


def _fake_catalog():
    from types import SimpleNamespace as N
    prods = {c: N(code=c, status=st) for c, st in (("SOC", "ready"), ("ABC", "ready"), ("XYZ", "draft"))}
    inds = {"BANK": N(code="BANK", name="银行", aliases=("银行", "商业银行"), status="ready", products=()),
            "GOV": N(code="GOV", name="政务", aliases=("政务", "政府"), status="ready", products=("ABC",)),
            "MED": N(code="MED", name="医疗", aliases=("医疗",), status="draft", products=())}
    return N(products=prods, industries=inds)


def test_grids_follow_catalog(monkeypatch):
    """B53：格子 = 产品目录 ready 产品 × 已配置 ready 行业（行业限定了产品的只配那些产品）；配置读不出来退回四格。"""
    monkeypatch.setattr(indicators_v4, "_catalog", _fake_catalog)
    assert [g["key"] for g in indicators_v4.grid_rows()] == ["ABC·银行", "ABC·政务", "SOC·银行"]
    monkeypatch.setattr(get_settings(), "kb_writable_targets", "ABC·政务=0.5,IRE·电力=0.6")
    assert indicators_v4.targets() == {"ABC·政务": 0.5}                    # 目标认所有已配置格子，没配置的格不认
    with SessionLocal() as db:
        assert indicators_v4.grid_of(db, _p(db, "政府", "ABC 新产品")) == "ABC·政务"   # 行业别名取行业配置
        assert indicators_v4.grid_of(db, _p(db, "商业银行", "ABC 新产品")) == "ABC·银行"
        assert indicators_v4.grid_of(db, _p(db, "政务")) == indicators_v4.OTHER      # SOC 没配政务
        db.rollback()
    rows = {r["key"]: r for r in indicators_v4.writable_grids({"ABC·政务": (0.4, 3)})}
    assert rows["ABC·政务"]["status"] == "below" and rows["SOC·银行"]["status"] == "na"
    monkeypatch.setattr(indicators_v4, "_catalog", lambda: None)
    assert [g["key"] for g in indicators_v4.grid_rows()] == ["SOC·银行", "SOC·电力", "IRE·银行", "IRE·电力"]


def test_grids_from_repo_catalog():
    """仓库配置：银行、电力、制造（#1538 B84）、证券（#2257）、医疗（#2287）行业包限定 SOC、IRE，格子按配置得出；#2334 B34 银行、电力再挂 ISO、DSM、NSG（制造、证券、医疗不挂的产品不出格）。"""
    keys = {g["key"] for g in indicators_v4.grid_rows()}
    assert keys == {"SOC·银行", "SOC·电力", "SOC·制造", "SOC·证券", "SOC·医疗", "IRE·银行", "IRE·电力", "IRE·制造", "IRE·证券", "IRE·医疗",
                    "ISO·银行", "ISO·电力", "DSM·银行", "DSM·电力", "NSG·银行", "NSG·电力"}


def test_grid_of_project():
    with SessionLocal() as db:
        assert indicators_v4.grid_of(db, _p(db, "银行")) == "SOC·银行"
        assert indicators_v4.grid_of(db, _p(db, "电力", "IRE 应急响应")) == "IRE·电力"
        assert indicators_v4.grid_of(db, _p(db, "证券公司")) == "SOC·证券"        # #2257：FIN-C 的行业
        assert indicators_v4.grid_of(db, _p(db, "医院")) == "SOC·医疗"            # #2287：HLTH-D 的行业
        assert indicators_v4.grid_of(db, _p(db, "保险")) == indicators_v4.OTHER
        assert indicators_v4.grid_of(db, _p(db, "制造业")) == "SOC·制造"          # #1538：MFG-C 的行业
        db.rollback()


def test_grid_of_industry_aliases():
    # 试用机实际行业取值（#591 验收核对）：城商行、银行-金融、银行/金融、电网 都应归到对应格
    with SessionLocal() as db:
        for raw in ("城商行", "农商行", "银行-金融", "银行/金融", " 银行 "):
            assert indicators_v4.grid_of(db, _p(db, raw)) == "SOC·银行", raw
        assert indicators_v4.grid_of(db, _p(db, "电网", "IRE 应急响应")) == "IRE·电力"
        assert indicators_v4.grid_of(db, _p(db, "电信")) == indicators_v4.OTHER
        assert indicators_v4.grid_of(db, _p(db, "医疗")) == "SOC·医疗"           # #2287 起医疗有行业包
        assert indicators_v4.grid_of(db, _p(db, "教育")) == indicators_v4.OTHER
        db.rollback()


def test_fabricated_by_grid(library):  # noqa: F811
    with SessionLocal() as db:
        bank, grid = _p(db, "银行"), _p(db, "电力", "IRE 应急响应")
        _sign(db, bank, "D5", [("现状", "依据《示范引用法》第九条。")], ["submit", "sign"])
        _sign(db, grid, "D5", [("现状", "依据《示范引用法》第一条。")], ["submit", "sign"])
        rep = indicators_v4.by_grid(db, NOW - timedelta(days=1), NOW, project_ids=[bank.id, grid.id])
        db.rollback()
    rows = {r["key"]: r for r in rep}
    assert rows["SOC·银行"]["fabricated_clauses"] == 1 and rows["SOC·银行"]["signed"] == 1
    assert rows["IRE·电力"]["fabricated_clauses"] == 0 and rows["IRE·电力"]["signed"] == 1
    soc_grid = rows["SOC·电力"]
    assert soc_grid["signed"] == 0 and soc_grid["fabricated_clauses"] == 0
    # 发布数按全库时间窗统计（PG 共享库可能有其他用例的已发布版本），只断言口径自洽
    assert (soc_grid["auto_publish_rate"] is None) == (soc_grid["published"] == 0)


def test_item_applies():
    f = indicators_v4.item_applies
    assert f("SOC", ["银行"], "SOC·银行") and not f("SOC", ["银行"], "SOC·电力")
    assert f("GEN", ["通用"], "IRE·电力") and f("IRE", [], "IRE·银行")
    assert not f("SOC", ["通用"], "IRE·银行")


def test_skip_rate_threshold():
    s = indicators_v4.skip_status({"answered": 6, "skipped": 4})
    assert s["value"] == 0.4 and s["status"] == "breach" and s["threshold"] == 0.3
    assert indicators_v4.skip_status({"answered": 7, "skipped": 3})["status"] == "ok"
    none = indicators_v4.skip_status({"answered": 0, "skipped": 0})
    assert none["value"] is None and none["status"] == "na"


def test_writable_grids_uncalibrated_and_target(monkeypatch):
    rates = {"SOC·银行": (0.6, 5), "SOC·电力": (0.6, 5), "IRE·电力": (0.2, 2), "IRE·银行": (None, 0)}
    monkeypatch.setattr(get_settings(), "kb_writable_targets", "")
    rows = {r["key"]: r for r in indicators_v4.writable_grids(rates)}
    assert rows["SOC·银行"]["rate"] == 0.6 and rows["SOC·银行"]["chapters"] == 5
    assert rows["SOC·银行"]["target"] is None and rows["SOC·银行"]["status"] == "uncalibrated"
    assert rows["SOC·银行"]["label"] == "未校准"
    assert rows["IRE·银行"]["rate"] is None and rows["IRE·银行"]["status"] == "na"
    monkeypatch.setattr(get_settings(), "kb_writable_targets", "SOC·银行=0.7, IRE-电力=0.1,坏=x")
    rows = {r["key"]: r for r in indicators_v4.writable_grids(rates)}
    assert rows["SOC·银行"]["target"] == 0.7 and rows["SOC·银行"]["gap"] == -0.1
    assert rows["SOC·银行"]["status"] == "below"
    assert rows["IRE·电力"]["target"] == 0.1 and rows["IRE·电力"]["status"] == "ok"


def test_grid_rates_from_reconcile():
    """四格可写率与 B70 对账同一口径（同产品 × 行业 × 中国大陆）。"""
    from app.kb import reconcile

    with SessionLocal() as db:
        rates = indicators_v4.grid_rates(db)
        r = reconcile.Engine(db).run("SOC", "银行", "CN")
    assert rates["SOC·银行"][1] == r["defined"]
    assert rates["SOC·银行"][0] == (None if r["rate"] is None else round(r["rate"] / 100, 4))


def test_summary_shape_and_api(library):  # noqa: F811
    with SessionLocal() as db:
        rep = indicators_v4.summary(db, datetime(2001, 1, 1, tzinfo=timezone.utc),
                                    datetime(2001, 2, 1, tzinfo=timezone.utc), project_ids=[])
    assert set(rep) == {"extraction_skip", "grids", "writable_grids"}
    assert len(rep["grids"]) == 16 and len(rep["writable_grids"]) == 16   # #1538 制造、#2257 证券、#2287 医疗各两格，#2334 B34 六格
    from .conftest import create_user, logged_in_client
    from app.main import app
    lead = create_user(("consultant", "project_lead"), {})
    with logged_in_client(app, lead) as c:
        body = c.get("/api/indicators?days=30").json()
        # #2290：看板不用的可写率格（看知识健康）和格子的产品、行业、自动发布数不进接口，CLI 报告仍有
        assert set(body["v4"]) == {"extraction_skip", "grids"}
        assert all(set(g) == {"key", "signed", "fabricated_clauses", "published", "auto_publish_rate"}
                   for g in body["v4"]["grids"]) and len(body["v4"]["grids"]) == len(rep["grids"])
        m = {x["key"]: x for x in body["metrics"]}
        assert all("redline" not in x for x in m.values())       # 看板不用；服务层 compute 仍有
        assert all(x.get("note", "x") and x.get("detail", {"x": 1}) for x in m.values())   # 空说明、空明细不出


def test_cli_v4(capsys):
    from app import cli
    assert cli.main(["indicators", "--days", "30", "--v4"]) == 0
    out = capsys.readouterr().out
    assert "经验萃取跳过率" in out and "SOC·银行" in out and "IRE·电力" in out
