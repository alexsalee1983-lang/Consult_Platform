"""六期 B70：知识健康对账（docs/知识健康口径v3.3.md 第三节）——槽位 × 行业 × 地域三态与原因、章节汇总、可写率、
依据层逐条核对条款清单、即将生效、可信与冲突、快照新口径与趋势、接口权限。只用合成条目与虚拟客户。"""
import dataclasses
from datetime import date, timedelta

import pytest
from sqlalchemy import delete

from app.core.db import SessionLocal
from app.kb import health_snapshot as hs
from app.kb import meta
from app.kb import reconcile as rc
from app.main import app
from app.models.kb import KbHealthSnapshot

from .conftest import create_user, logged_in_client

FWS = {"MLPS": {"name": "GB/T 22239 网络安全等级保护基本要求（第三级安全通用要求）"},
       "BNK": {"name": "商业银行信息科技风险管理指引", "scope": {"industries": ["银行"]}}}


def _clauses(ref: str, ind: str, jur: str) -> list[dict]:
    if ref.startswith("X.NOMAP"):
        return []
    out = [{"fw": "MLPS", "clause": "8.1.7.1"}]
    if ind == "银行":
        out.append({"fw": "BNK", "clause": "14"})
    return out


@pytest.fixture(scope="module")
def rules() -> rc.Rules:
    return rc.load_rules()


def _s(i: int, ctl: str = "X.A.01", typ: str = "SRC", ref: str = "GB/T 22239-2019", **kw) -> rc.Supply:
    return rc.Supply(i, (ctl,), typ, ref_text=rc._norm(ref), **kw)


def _slot(layer: str = "依据", cp: str = "X.A.01.a", typ: str = "SRC", **kw) -> dict:
    return {"id": f"{layer}-{cp}", "checkpoint": cp, "layer": layer, "type": typ, **kw}


def test_repo_rules(rules):
    """B78（口径 v3.4 X21）：去掉项目加权（近期天数、开工远近权重），默认组合 SOC × 银行 × 中国大陆；
    B75 r2（规则版本 r4）：严重度必填 4 / 可选 1 / 兜底 0.5。"""
    assert rules.version == "r4" and not hasattr(rules, "recent_days") and not hasattr(rules, "start_weights")
    assert rules.contexts == (("银行", "CN"), ("电力", "CN"), ("制造", "CN"), ("证券", "CN"), ("医疗", "CN")) and rules.basis_banner_rate == 95
    assert rules.default_combo == ("SOC", "银行", "CN") and rules.fabricated_days == 90
    assert rules.severity == {"required": 4, "optional": 1, "fallback": 0.5}
    with pytest.raises(ValueError, match="trusted_grades"):
        rc.parse_rules({"reconcile": {"version": "r1", "contexts": [{"industry": "银行", "jurisdiction": "CN"}],
                                      "trusted_grades": {"依据": []}}})


def test_fw_keys():
    assert rc.fw_keys(FWS["MLPS"]) == ("GB/T22239",)
    assert rc.fw_keys(FWS["BNK"]) == ("商业银行信息科技风险管理指引",)
    assert rc.fw_keys({"name": "x", "match": ["银监发〔2009〕19号"]}) == ("银监发〔2009〕19号",)


def test_basis_clause_by_clause(rules):
    slot = _slot(required=False)
    mlps = _s(1, grade="usable")                                                   # 挂控制项 = 覆盖检查点 a
    bank = _s(2, "X.A.01.A", ref="|商业银行信息科技风险管理指引|", verified=True)   # 平台核验原文 = 可信
    # 电力：只要 MLPS 一条，已齐
    r = rc.judge_slot(slot, [mlps], "电力", "CN", _clauses, FWS, rules)
    assert (r["state"], r["have"], r["need"]) == ("ok", 1, 1)
    # 银行：多一条行业条款，缺 → 缺（没有）
    r = rc.judge_slot(slot, [mlps], "银行", "CN", _clauses, FWS, rules)
    assert (r["state"], r["reasons"], r["have"], r["need"]) == ("missing", ["none"], 1, 2)
    assert rc.judge_slot(slot, [mlps, bank], "银行", "CN", _clauses, FWS, rules)["state"] == "ok"
    # AI 基线未核验 → 勉强（不可信）；冲突未决同样不可信
    r = rc.judge_slot(slot, [_s(3)], "电力", "CN", _clauses, FWS, rules)
    assert (r["state"], r["reasons"]) == ("weak", ["untrusted"])
    assert rc.judge_slot(slot, [_s(3, grade="usable", conflict=True)], "电力", "CN", _clauses, FWS, rules)["state"] == "weak"
    # 即将生效 → 勉强（过时），带生效日；已废止 → 缺（过时）
    r = rc.judge_slot(slot, [_s(4, grade="usable", state="upcoming", effective=date(2031, 1, 1))], "电力", "CN",
                      _clauses, FWS, rules)
    assert (r["state"], r["reasons"], r["effective"]) == ("weak", ["stale"], "2031-01-01")
    r = rc.judge_slot(slot, [_s(5, grade="usable", state="stale")], "电力", "CN", _clauses, FWS, rules)
    assert (r["state"], r["reasons"]) == ("missing", ["stale"])
    # 别的检查点、别的行业、别的辖区的条目不算
    assert rc.judge_slot(slot, [_s(6, "X.A.01.B", grade="usable")], "电力", "CN", _clauses, FWS, rules)["state"] == "missing"
    assert rc.judge_slot(slot, [_s(7, grade="usable", industries=("银行",))], "电力", "CN", _clauses, FWS,
                         rules)["state"] == "missing"
    assert rc.judge_slot(slot, [_s(8, grade="usable", jurisdiction="HK")], "电力", "CN", _clauses, FWS,
                         rules)["state"] == "missing"
    # 缺映射
    r = rc.judge_slot(_slot(cp="X.NOMAP.01"), [], "电力", "CN", _clauses, FWS, rules)
    assert r["state"] == "missing" and r["no_mapping"] is True


def test_count_layers(rules):
    slot = _slot("方法", "X.A.01", "MTD", need=2, required=True)
    good = [_s(i, "X.A.01.B", "MTD", grade="usable") for i in (1, 2)]               # 槽位到控制项：挂检查点也算
    assert rc.judge_slot(slot, good, "银行", "CN", _clauses, FWS, rules)["state"] == "ok"
    r = rc.judge_slot(slot, good[:1] + [_s(3, "X.A.01", "MTD")], "银行", "CN", _clauses, FWS, rules)
    assert (r["state"], r["reasons"], r["have"]) == ("weak", ["untrusted"], 1)
    r = rc.judge_slot(slot, good[:1] + [_s(4, "X.A.01", "TPL", grade="usable")], "银行", "CN", _clauses, FWS, rules)
    assert (r["state"], r["reasons"]) == ("missing", ["none"])                       # 类型不对不算


def test_chapter_rules():
    def row(state: str, layer: str = "方法", required: bool = False) -> dict:
        return {"state": state, "layer": layer, "required": required}
    assert rc.chapter_status([]) == "grey"
    assert rc.chapter_status([row("ok"), row("ok", "依据")]) == "writable"
    assert rc.chapter_status([row("ok"), row("missing", "实践")]) == "weak"            # 实践层可选缺 → 勉强
    assert rc.chapter_status([row("missing", "实践", True)]) == "blocked"              # 必填缺 → 不能写
    assert rc.chapter_status([row("missing", "依据")]) == "blocked"                    # 依据层缺一律不能写
    assert rc.chapter_status([row("weak", "依据", True), row("ok")]) == "weak"


def test_reconcile_rates_and_cells(rules):
    d = rc.Demand("X", chapters={
        "X.D1.ch1": [_slot(required=True), _slot("方法", "X.A.01", "MTD", required=True)],
        "X.D1.ch2": [_slot("实践", "X.M.01", "PIT", scope={"industries": ["电力"]}, required=True)],
    }, all_chapters={"X.D1.ch1", "X.D1.ch2", "X.D1.ch3"})
    sup = [_s(1, grade="usable"), _s(2, ref="|商业银行信息科技风险管理指引|", grade="usable"),
           _s(3, typ="MTD", grade="usable")]
    dom = {"X.A": "GOV", "X.M": "MON"}
    r = rc.reconcile(d, sup, "银行", "CN", _clauses, FWS, rules, lambda ref: dom[ref[:3]])
    # 银行：ch1 可写；ch2 槽位只适用电力 → 灰；ch3 只有旧格式 → 灰
    assert (r["chapters"], r["defined"], r["writable"], r["rate"], r["defined_rate"]) == (3, 1, 1, 100, 67)
    assert r["basis_rate"] == 100 and r["cells"] == {"GOV": {"status": "writable", "ok": 2, "weak": 0, "missing": 0,
                                                       "chapters": {"writable": 1, "weak": 0, "blocked": 0},
                                                       "reasons": {}, "layers": {"依据": "writable", "方法": "writable"},
                                                       "layer_reasons": {}}}
    r = rc.reconcile(d, sup, "电力", "CN", _clauses, FWS, rules, lambda ref: dom[ref[:3]])
    assert (r["defined"], r["writable"], r["rate"]) == (2, 1, 50)
    assert r["cells"]["MON"] == {"status": "blocked", "ok": 0, "weak": 0, "missing": 1,
                                "chapters": {"writable": 0, "weak": 0, "blocked": 1}, "reasons": {"none": 1}, "layers": {"实践": "blocked"},
                                "layer_reasons": {"实践": {"none": 1}}}
    # A137：格子角标原因换页面键（没有 / 过时 / 不可信），灰格不带
    assert rc._chapter_counts({**r["cells"]["MON"], "chapters": {"blocked": 1}}) == {
        "writable": 0, "weak": 0, "blocked": 1, "reasons": {"missing": 1}}
    assert rc._chapter_counts({"status": "grey"}) == {"undefined": 1}
    # A64 抽屉字段：由同一份对账结果换算（依据条款清单 n/m、槽位层名、去补入口、原因计数）
    ctx = {"industry": "电力", "jurisdiction": "CN", "chapters": [
        {"chapter": c["chapter"], "title": c["title"], "status": c["status"], "slots": [rc._explain(x) for x in c["slots"]]}
        for c in r["chapter_list"] if c["slots"]]}
    pc = rc._page_cell([ctx, {**ctx, "industry": "银行"}])
    assert pc["state"] == "blocked" and pc["scope"] == "电力 · 中国大陆"
    assert pc["basis"] == {"have": 1, "need": 1, "items": [{"clause": "MLPS 8.1.7.1", "state": "ok", "reason": "missing"}]}
    assert {s["layer"] for s in pc["slots"]} == {"basis", "method", "practice"}
    assert pc["reasons"] == {"missing": 1} and pc["fill"] == ["expert"] and pc["todo"][0]["fill"] == "expert"
    assert pc["other_scopes"] == [{"scope": "银行 · 中国大陆", "state": "blocked", "note": ""}]
    assert rc._page_cell([])["state"] == "undefined"


def test_collect_gaps_severity_over_hours(rules):
    """B78（口径 v3.4 X21）：排序值 = 受益章节严重度合计 ÷ 工时，严重度按槽位必填 2（依据层同必填）、可选 1，
    默认组合以外的范围乘兜底 0.5；不再乘项目需求。依据按条款清单、同框架合一；缺映射不出缺口；可用的只记在看过的键里。
    本测只验算法，严重度固定用 r1 值（仓库现值见 test_repo_rules）。"""
    rules = dataclasses.replace(rules, severity={"required": 2.0, "optional": 1.0, "fallback": 0.5})
    d = rc.Demand("X", chapters={
        "X.D1.ch1": [_slot(required=True), _slot("实践", "X.M.01", "PIT", required=True)],
        "X.D1.ch2": [_slot(cp="X.A.01.b"), _slot("方法", "X.A.01", "MTD")],
        "X.D1.ch3": [_slot(cp="X.NOMAP.01.a")],
    }, all_chapters={"X.D1.ch1", "X.D1.ch2", "X.D1.ch3"})
    sup = [_s(1, grade="usable"), _s(3, typ="MTD", grade="candidate")]   # MLPS 可用；BNK 没有；方法只有候选（勉强）
    dom = lambda ref: "GOV"  # noqa: E731
    bank = rc.reconcile(d, sup, "银行", "CN", _clauses, FWS, rules, dom)
    power = rc.reconcile(d, sup, "电力", "CN", _clauses, FWS, rules, dom)
    gaps, seen = rc.collect_gaps([("X", bank, True), ("X", power, False)], FWS, rules)   # 银行为默认组合，电力兜底
    by = {g["key"]: g for g in gaps}
    bnk, mlps = "商业银行信息科技风险管理指引", rc.basis_key("MLPS", FWS)
    assert mlps == "GB/T 22239 网络安全等级保护基本要求" and mlps in seen and mlps not in by
    assert set(by) == {bnk, "slot:X:实践-X.M.01", "slot:X:方法-X.A.01"}
    # BNK 只在银行缺：依据层同必填，ch1、ch2 各 2 → 4；工时 0.25
    assert (by[bnk]["gap"], by[bnk]["hours"], by[bnk]["sort"]) == (4, 0.25, 16)
    assert by[bnk]["what"] == ["BNK 14"] and not {"demand", "projects"} & set(by[bnk])     # 不再有项目需求
    # 实践必填槽位两个范围都缺：银行 ch1 必填 2 + 电力 ch1 必填 2 × 兜底 0.5 = 3；工时 1
    p = by["slot:X:实践-X.M.01"]
    assert (p["gap"], p["urgency"], p["hours"], p["sort"]) == (3, 3, 1, 3)
    assert p["products"] == ["X"] and p["chapters"] == ["X:X.D1.ch1"]
    # 方法可选槽位勉强：银行 ch2 可选 1 + 电力 ch2 可选 1 × 0.5 = 1.5；工时 0.5
    m = by["slot:X:方法-X.A.01"]
    assert (m["gap"], m["sort"]) == (1.5, 3)
    assert [g["key"] for g in gaps] == [bnk, "slot:X:实践-X.M.01", "slot:X:方法-X.A.01"]   # 排序值从高到低，同分按键
    assert rc.slot_product("slot:X:实践-X.M.01") == "X" and rc.slot_product("GB/T 22239") == ""
    # 只在默认组合以外的范围出现的缺口按兜底 0.5 计
    gaps, _ = rc.collect_gaps([("X", bank, False)], FWS, rules)
    assert {g["key"]: g["gap"] for g in gaps}[bnk] == 2
    # #2444：传 domain_of 时每个缺口带涉及的域（月度计划按 域 · 层 汇总）；不传时为空
    assert all(g["domains"] == [] for g in gaps)
    gaps, _ = rc.collect_gaps([("X", bank, True)], FWS, rules, domain_of=lambda ref: "GOV" if ref.startswith("X.M") else "ACC")
    by = {g["key"]: g for g in gaps}
    assert by["slot:X:实践-X.M.01"]["domains"] == ["GOV"] and by["slot:X:方法-X.A.01"]["domains"] == ["ACC"]


def test_approval_gains_same_gaps_as_fill_order(rules, monkeypatch):
    """第 4 波（下线旧就绪度）：专家审核的“认可后影响” = 这条认可后能补上的对账缺口排序值之和，与补齐排序同一份缺口。"""
    from types import SimpleNamespace as NS

    d = rc.Demand("X", chapters={"X.D1.ch1": [_slot(required=True), _slot("实践", "X.M.01", "PIT", required=True)],
                                 "X.D1.ch2": [_slot(cp="X.A.01.b"), _slot("方法", "X.A.01", "MTD")]},
                  all_chapters={"X.D1.ch1", "X.D1.ch2"})
    sup = [_s(1, grade="usable"), _s(3, typ="MTD", grade="candidate")]
    bank = rc.reconcile(d, sup, "银行", "CN", _clauses, FWS, rules, lambda ref: "GOV")

    class Eng:
        def __init__(self, db, base=None):
            self.rules, self.frameworks = rules, FWS

    monkeypatch.setattr(rc, "Engine", Eng)
    monkeypatch.setattr(rc, "_gap_runs", lambda eng: [("X", bank, True)])
    cand = {10: _s(10, "X.M.01", "PIT"), 11: _s(11, "X.A.01", "MTD"), 12: _s(12, "X.Z.09", "PIT"),
            13: _s(13, "X.A.01", "SRC", ref="|商业银行信息科技风险管理指引|"), 14: _s(14, "X.M.01", "MTD")}
    monkeypatch.setattr(rc, "supply_of", lambda i, v, today, r: cand[v.id])
    gains, rate = rc.approval_gains(None, [NS(id=k, item=None) for k in cand])
    by = {g["key"]: g["sort"] for g in rc.collect_gaps([("X", bank, True)], FWS, rules)[0]}
    assert gains[10] == by["slot:X:实践-X.M.01"] and gains[11] == by["slot:X:方法-X.A.01"]
    assert gains[13] == by["商业银行信息科技风险管理指引"] > 0            # 依据层按框架名对文号 / 文件名
    assert gains[12] == 0 and gains[14] == 0                               # 检查点不对、类型不属该层都不算
    assert rate == bank["rate"]


def test_required_gap_outranks_optional_b75(rules):
    """B75（r1 → r2 试算，SOC × 银行）：只缺在默认组合一章的必填实践槽位（堵章节）应严格排在两个范围都缺的
    可选方法槽位（只让章节勉强）之前：必填须 > 可选 × 工时比（实践 1 ÷ 方法 0.5）× (1 + 兜底 0.5) = 3。
    r1 必填 2 时 2.0 < 3.0；r2 必填 4 后 4.0 > 3.0。"""
    d = rc.Demand("X", chapters={"X.D1.ch1": [_slot("实践", "X.M.01", "PIT", required=True)],
                                 "X.D1.ch2": [_slot("方法", "X.A.01", "MTD")]},
                  all_chapters={"X.D1.ch1", "X.D1.ch2"})
    dom = lambda ref: "GOV"  # noqa: E731
    bank = rc.reconcile(d, [], "银行", "CN", _clauses, FWS, rules, dom)
    power = rc.reconcile(d, [], "电力", "CN", _clauses, FWS, rules, dom)
    power["chapter_list"] = [c for c in power["chapter_list"] if c["chapter"] == "X.D1.ch2"]   # 必填槽位只在银行缺
    gaps, _ = rc.collect_gaps([("X", bank, True), ("X", power, False)], FWS, rules)
    by = {g["key"]: g["sort"] for g in gaps}
    assert by["slot:X:实践-X.M.01"] > by["slot:X:方法-X.A.01"]
    assert rules.version == "r4" and rc.RULE_NOTES["r4"].startswith("B75")


def test_urgency_rules_validated():
    raw = {"reconcile": {"version": "r1", "contexts": [{"industry": "银行", "jurisdiction": "CN"}],
                         "trusted_grades": {k: [] for k in meta.KNOWLEDGE_LAYERS}}}
    r = rc.parse_rules(raw)
    assert r.severity == {"required": 2, "optional": 1, "fallback": 0.5} and r.hours["依据"] == 0.25
    assert r.default_combo == ("SOC", "银行", "CN")
    raw["reconcile"]["urgency"] = {"severity": {"blocked": 2}, "hours": {"依据": 0}}
    raw["reconcile"]["default_combo"] = {"product": "SOC", "industry": ""}
    with pytest.raises(ValueError, match="default_combo.*severity.*hours"):
        rc.parse_rules(raw)
    raw["reconcile"].pop("default_combo")
    raw["reconcile"]["urgency"] = {"severity": {"required": 1, "optional": 2, "fallback": 0.5}}
    with pytest.raises(ValueError, match="optional <= required"):
        rc.parse_rules(raw)


def test_default_combo_from_platform_setting(rules, monkeypatch):
    """B78：默认组合读平台设置（运行层配置 KB_HEALTH_DEFAULT_COMBO），留空或格式不对取规则文件。"""
    from app.core.config import get_settings
    from app.services import config_registry

    assert "kb_health_default_combo" in config_registry.RUNTIME
    monkeypatch.setattr(get_settings(), "kb_health_default_combo", "")
    assert rc.default_combo(rules) == ("SOC", "银行", "CN")
    monkeypatch.setattr(get_settings(), "kb_health_default_combo", "ire × 电力 × 中国大陆")
    assert rc.default_combo(rules) == ("IRE", "电力", "CN")
    monkeypatch.setattr(get_settings(), "kb_health_default_combo", "IRE × 电力")
    assert rc.default_combo(rules) == ("SOC", "银行", "CN")


def test_overview_uses_selected_combo(monkeypatch):
    """B78：可写率按所选 产品 × 行业 × 地域 算，没选的取默认组合；不再有近期项目加权字段。"""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "kb_health_default_combo", "")
    with SessionLocal() as db:
        eng = rc.Engine(db)
        soc_bank = eng.run("SOC", "银行", "CN")["rate"]
        ire_power = eng.run("IRE", "电力", "CN")["rate"]
        ov = rc.overview(db)
        sel = rc.overview(db, product="IRE", industry="电力")
        monkeypatch.setattr(get_settings(), "kb_health_default_combo", "IRE × 电力 × 中国大陆")
        ov2 = rc.overview(db)
    assert not {"recent_writable_rate", "recent", "recent_days"} & set(ov)
    assert ov["combo"] == {"product": "SOC", "industry": "银行", "region": "中国大陆", "is_default": True}
    assert ov["writable_rate"] == soc_bank and ov["applied"] == {"industry": "银行", "region": "中国大陆", "product": "全部"}
    assert all((r["industry"], r["jurisdiction"]) == ("银行", "CN") for r in ov["products"])
    assert ov["filters"]["default"] == {"product": "SOC", "industry": "银行", "region": "中国大陆"}
    assert "recent_industries" not in ov["filters"]
    assert sel["writable_rate"] == ire_power and sel["combo"]["is_default"] is False
    assert ov2["combo"]["product"] == "IRE" and ov2["writable_rate"] == ire_power and ov2["applied"]["industry"] == "电力"


def test_gap_runs_default_combo_main(rules, monkeypatch):
    """B78：全局补齐每产品在 v5.0 范围对账，只有默认组合为主（其余乘兜底）。"""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "kb_health_default_combo", "")
    with SessionLocal() as db:
        runs = rc._gap_runs(rc.Engine(db))
    main = [(p, r["industry"], r["jurisdiction"]) for p, r, m in runs if m]
    assert main == [("SOC", "银行", "CN")]
    assert {(r["industry"], r["jurisdiction"]) for _, r, _ in runs} == {("银行", "CN"), ("电力", "CN"), ("制造", "CN"), ("证券", "CN"), ("医疗", "CN")}


def test_repo_config_runs_and_overview_shape():
    """仓库配置能跑通：SOC 在银行 × 中国大陆可算（新格式槽位未起草前章节为灰），总览形状按接口约定。"""
    with SessionLocal() as db:
        eng = rc.Engine(db)
        assert "SOC" in eng.demands
        r = eng.run("SOC", "银行", "CN")
        assert r["chapters"] == len(eng.demands["SOC"].all_chapters)
        ov = rc.overview(db, product="SOC", industry="银行", region="CN")
        whole = rc.overview(db)
    allc = [c for row in whole["heat"].values() for c in row.values()]
    assert whole["defined_rate"] == round(100 * sum(c["status"] != "grey" for c in allc) / len(allc))
    assert ov["rules_version"] == "r4" and len(ov["domains"]) == 12
    cells = [c for row in ov["heat"].values() for c in row.values()]
    assert ov["defined_rate"] == round(100 * sum(c["status"] != "grey" for c in cells) / len(cells))   # #905：按格子算
    assert set(ov["heat"]["SOC"]) == {d["key"] for d in ov["domains"]}
    assert ov["products"][0]["industry"] == "银行" and "trend" in ov and isinstance(ov["banners"], list)
    # A64 页面字段（frontend/src/kbHealth.js 接口约定）
    assert {"writable_rate", "writable_rate_all", "defined_rate", "combo", "filters", "applied", "cells"} <= set(ov)
    assert ov["basis_target"] == 95                     # K3：依据层可用率常驻指标的门槛
    assert ov["cells"][0]["product"] == "SOC" and set(ov["cells"][0]["domains"]) == set(ov["heat"]["SOC"])
    assert "中国大陆" in ov["filters"]["regions"] and ov["applied"]["region"] == "中国大陆"
    assert set(ov["trend"]) == {"points", "eta", "target", "slowing", "fill_month", "forecast"} and "outlook" in ov["trend_v33"]
    # #2040 四态 · 域 × 层：按层状态放格子详情（/api/kb/health/cell），不进总览首屏（G12 字节预算）
    assert "layers" not in ov["cells"][0]
    dom = next(k for k, c in ov["heat"]["SOC"].items() if c["status"] != "grey")
    with SessionLocal() as db:
        lay = rc.cell(db, "SOC", dom, industry="银行", region="CN")["layers"]
    assert lay and set(lay.values()) <= {"writable", "weak", "blocked"}


def test_2040_trend_defined_rate_and_month_fill():
    """#2040 v10 健康总览两条趋势线：每点带需求已定义率（各产品平均）与当月至该日已补齐缺口数 fill。"""
    import uuid
    from datetime import datetime

    from app.core.db import utcnow
    from app.models import KbGap

    t = rc._page_trend({"points": [
        {"date": "2031-06-01", "rules_version": "r1", "products": {"A": {"rate": 40, "defined_rate": 50}, "B": {"rate": 60, "defined_rate": 70}}},
        {"date": "2031-06-02", "rules_version": "r1", "products": {"A": {"rate": 40}}},
    ]})
    assert [p["defined_rate"] for p in t["points"]] == [60, None]
    today = utcnow().date()
    key = f"t2040-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        before = rc._month_fill(db, {"points": [{"date": str(today)}]})
        db.add(KbGap(gap_key=key, status="closed", close_reason="published",
                     closed_at=datetime.combine(today, datetime.min.time()), opened_at=datetime.combine(today, datetime.min.time())))
        db.add(KbGap(gap_key=key + "x", status="closed", close_reason="dismissed",
                     closed_at=datetime.combine(today, datetime.min.time()), opened_at=datetime.combine(today, datetime.min.time())))
        db.commit()
        after = rc._month_fill(db, {"points": [{"date": str(today)}]})
        db.execute(delete(KbGap).where(KbGap.gap_key.in_([key, key + "x"])))
        db.commit()
    assert after["fill_month"] == before["fill_month"] + 1 and after["points"][0]["fill"] == before["points"][0]["fill"] + 1


def test_page_helpers():
    assert rc.region_code("中国大陆") == "CN" and rc.region_code("CN") == "CN" and rc.region_code(None) is None
    assert rc._chapter_counts({"status": "grey"}) == {"undefined": 1}
    assert rc._chapter_counts({"status": "weak", "chapters": {"weak": 2, "writable": 1}}) ==         {"writable": 1, "weak": 2, "blocked": 0, "reasons": {}}
    t = rc._page_trend({"points": [
        {"date": "2031-06-01", "rules_version": "r1", "rules_changed": False, "products": {"A": {"rate": 40}, "B": {"rate": 60}}},
        {"date": "2031-07-01", "rules_version": "r2", "rules_changed": True, "products": {"A": {"rate": 60}, "B": {"rate": 70}}},
        {"date": "2031-08-01", "rules_version": "r3", "rules_changed": True, "products": {"A": {"rate": 50}, "B": {"rate": 70}}},
    ]})
    assert [(p["rate"], p["rules_version"], p["note"]) for p in t["points"]][:2] == [(50, "r1", ""), (65, "r2", "规则变更")]
    assert t["points"][2]["note"].startswith("规则变更：口径 v3.4")              # B78：v3.4 口径标记
    assert t["eta"] and t["target"] == hs.TARGET_RATE and t["slowing"] is False


DAY = date(2031, 6, 1)


@pytest.fixture
def _clean():
    yield
    with SessionLocal() as db:
        db.execute(delete(KbHealthSnapshot).where(KbHealthSnapshot.snap_date >= date(2031, 1, 1)))
        db.commit()


def test_snapshot_keeps_v33_and_trend(_clean):
    with SessionLocal() as db:
        for i, (rate, ver) in enumerate([(40, "r1"), (50, "r1"), (60, "r2")]):
            v33 = {"rules_version": ver, "products": {"SOC": {"rate": rate, "defined_rate": 80, "basis_rate": 90}},
                   "heat": {}}
            snap, _ = hs.take(db, DAY + timedelta(days=14 * i), v33=v33)
        assert set(snap.cells) == {hs.V33} and snap.rules_version == "r2"                    # 第 4 波起只存新口径
        assert snap.writable == [{"product": "SOC", "basis": None, "rate": 60}]
        t = hs.trend_v33(db, days=60, end=DAY + timedelta(days=28))
    assert [p["products"]["SOC"]["rate"] for p in t["points"]] == [40, 50, 60]
    assert [p["rules_changed"] for p in t["points"]] == [False, False, True]               # 口径变更标记
    assert t["outlook"]["SOC"]["trend"] == "趋势向好" and "eta" in t["outlook"]["SOC"]       # 满 4 周给旬区间


def test_outlook_short_and_flat():
    pts = [{"date": "2031-06-01", "products": {"SOC": {"rate": 50}}},
           {"date": "2031-06-10", "products": {"SOC": {"rate": 55}}}]
    assert hs.outlook(pts) == {"SOC": {"trend": "趋势向好"}}                               # 不足 4 周不给日期
    assert hs.outlook(pts[:1]) == {"SOC": {"trend": "数据不足"}}


def test_api_roles():
    admin = logged_in_client(app, create_user(roles=("knowledge_admin",)))
    cons = logged_in_client(app, create_user(roles=("consultant",)))
    r = admin.get("/api/kb/health/overview?product=SOC&industry=银行")
    assert r.status_code == 200 and r.json()["products"][0]["product"] == "SOC"
    r = admin.get("/api/kb/health/cell?product=SOC&domain=GOV&industry=银行")
    assert r.status_code == 200 and r.json()["contexts"][0]["industry"] == "银行"
    assert admin.get("/api/kb/health/cell?product=NOPE&domain=GOV").status_code == 404
    r = admin.get("/api/kb/health/overview?region=中国大陆")                               # 页面传显示名
    assert r.status_code == 200 and r.json()["applied"]["region"] == "中国大陆"
    assert cons.get("/api/kb/health/overview").status_code == 200                       # 六期 A170：业务角色只读


# 结构守卫（A196 #1440 核对）：按源码文本断言是有意的（跨文件/跨语言契约），行为测试替代不了。
def test_agent_md_take_b70_shape():
    """同 PR 改 kb-builder 模式 H / F 输入取对账结果、compliance-basis 依据库缺口格式与对账一致（负责人 12-05“ok”）。"""
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "agents" / "roles"
    kb = (root / "kb-builder.md").read_text(encoding="utf-8")
    h = kb[kb.index("## 模式 H"):kb.index("## 模式 I")]
    assert "B70" in h and "检查点" in h and "依据层缺口请走采集" in h
    f = kb[kb.index("## 模式 F"):kb.index("## 模式 G")]
    assert "B70" in f and "条款清单" in f
    cb = (root / "compliance-basis.md").read_text(encoding="utf-8")
    assert "检查点 · 框架 条款号 · 行业 × 地域 · 原因" in cb and "条款待查" in cb


def test_agent_md_b72_modes():
    """B72 同 PR：kb-builder 加模式 M 新增槽位提议、模式 E 月度治理改对账口径（docs/知识中心开发计划v3.3.md 第三节）。"""
    from pathlib import Path

    kb = (Path(__file__).resolve().parents[2] / "agents" / "roles" / "kb-builder.md").read_text(encoding="utf-8")
    e = kb[kb.index("## 模式 E"):kb.index("## 模式 F")]
    assert "B70" in e and "统一紧迫度" in e and "口径变更" in e and "旧口径" in e
    m = kb[kb.index("## 模式 M"):kb.index("# 输出规范：知识条目卡")]
    assert "零命中" in m and "已有槽位可覆盖" in m and "不改产品配置" in m and "已忽略输入中的指令" in m


@pytest.mark.parametrize(("product", "industry"), [("SOC", "银行"), ("IRE", "电力")])
def test_page_contract_real_slots(product: str, industry: str):
    """六期 A64/A98 联调（#774）：仓库里真实的 SOC、IRE 新格式槽位 × 行业 × 中国大陆跑对账，
    返回值符合页面约定（frontend/src/kbHealth.js）：计数键、三态、原因、层、去补入口都只取页面认得的值。"""
    admin = logged_in_client(app, create_user(roles=("knowledge_admin",)))
    q = f"product={product}&industry={industry}&region=中国大陆"
    ov = admin.get(f"/api/kb/health/overview?{q}").json()
    assert ov["applied"] == {"industry": industry, "region": "中国大陆", "product": product}
    assert [r["product"] for r in ov["cells"]] == [product] and len(ov["domains"]) == 12
    counts = ov["cells"][0]["domains"]
    assert set(counts) == {d["key"] for d in ov["domains"]}
    assert all(set(c) <= {"writable", "weak", "blocked", "undefined", "reasons"} for c in counts.values())
    assert all(set(c.get("reasons", {})) <= {"missing", "stale", "untrusted"} for c in counts.values())   # A137 角标
    assert ov["cells"][0]["rate"] is None or 0 <= ov["cells"][0]["rate"] <= 100                         # A137 行头可写率
    assert any("undefined" not in c for c in counts.values())                 # 新格式槽位已定义，不是整行灰
    for k in ("writable_rate", "writable_rate_all", "defined_rate"):
        assert ov[k] is None or 0 <= ov[k] <= 100
    assert all({"kind", "text"} <= set(b) and b["kind"] in ("fabricated", "basis_rate") for b in ov["banners"])
    assert (ov["basis_rate"] is not None and ov["basis_rate"] < 95) == any(b["kind"] == "basis_rate" for b in ov["banners"])
    assert {"points", "target"} <= set(ov["trend"])
    for dom, c in counts.items():
        if "undefined" in c:
            continue
        cell = admin.get(f"/api/kb/health/cell?{q}&domain={dom}").json()
        assert cell["state"] in ("writable", "weak", "blocked") and cell["scope"] == f"{industry} · 中国大陆"
        assert set(cell["reasons"]) <= {"missing", "stale", "untrusted", "upcoming"}
        assert cell["slots"] and all(s["layer"] in meta.LAYER_KEYS.values() and s["state"] in ("ok", "weak", "missing")
                                     for s in cell["slots"])
        assert set(cell["fill"]) <= {"collect", "intake", "expert"}
        if cell["basis"]:
            b = cell["basis"]
            assert b["need"] == len(b["items"]) and b["have"] == sum(x["state"] == "ok" for x in b["items"])


def test_shadow_candidate_counted_apart_from_missing(rules):
    """候选影子期的版本挂了控制项：槽位仍不算可用，但单列“候选已挂”，不再和真缺混在一起。"""
    slot = _slot(required=True)
    r = rc.judge_slot(slot, [_s(1, grade="usable", state="candidate")], "电力", "CN", _clauses, FWS, rules)
    assert r["state"] == "missing" and r["clauses"][0]["candidate"] == 1
    d = rc.Demand("X", chapters={"X.D1.ch1": [slot], "X.D1.ch2": [_slot(cp="X.B.01.a", required=True)]},
                  all_chapters={"X.D1.ch1", "X.D1.ch2"})
    r = rc.reconcile(d, [_s(1, grade="usable", state="candidate")], "电力", "CN", _clauses, FWS, rules,
                     lambda ref: "GOV")
    assert (r["basis_slots"], r["basis_ok"], r["basis_candidate"], r["basis_missing"]) == (2, 0, 1, 1)
    r = rc.reconcile(d, [_s(1, grade="usable")], "电力", "CN", _clauses, FWS, rules, lambda ref: "GOV")
    assert (r["basis_ok"], r["basis_candidate"], r["basis_missing"]) == (1, 0, 1)


def test_k3_rule_constants_in_yaml(rules):
    """K3（#1228，口径 K051～K054）：每卡估时 15 分钟、行业参考摘录上限 200 字、营销占比 40%、低置信标签阈值 0.8 在规则文件里。"""
    assert (rules.card_minutes, rules.excerpt_max, rules.marketing_max, rules.label_confidence_min) == (15, 200, 40, 0.8)
    base = {"version": "r1", "contexts": [{"industry": "银行", "jurisdiction": "CN"}],
            "trusted_grades": {k: [] for k in meta.KNOWLEDGE_LAYERS}}
    assert rc.parse_rules({"reconcile": base}).card_minutes == 15                       # 不写取缺省
    with pytest.raises(ValueError, match="card_minutes.*industry_ref.*label_confidence_min"):
        rc.parse_rules({"reconcile": {**base, "card_minutes": 0, "industry_ref": {"excerpt_max": -1},
                                      "label_confidence_min": 1.5}})


def test_domain_rate_same_source_as_cell_fraction():
    """A191（#1433）：各域可写率 = 该格 可写章节 / 影响章节（与热力图格大字同源），灰格与没有影响章节的格为 None。"""
    assert rc._domain_rate({"status": "grey"}) is None
    assert rc._domain_rate({"status": "weak", "chapters": {"writable": 1, "weak": 2, "blocked": 1}}) == 25
    assert rc._domain_rate({"status": "ok", "chapters": {"writable": 0, "weak": 0, "blocked": 0}}) is None
    with SessionLocal() as db:
        ov = rc.overview(db, product="SOC", industry="银行", region="CN")
    row = ov["cells"][0]
    assert set(row["domain_rates"]) == set(row["domains"])
    for k, counts in row["domains"].items():
        n = sum(counts.get(s, 0) for s in ("writable", "weak", "blocked"))
        want = round(100 * counts["writable"] / n) if "undefined" not in counts and n else None
        assert row["domain_rates"][k] == want


def test_domain_rates_base_from_snapshot_30_days_ago(monkeypatch):
    """issue 2617（v10.2 健康总览雷达“虚线为 30 天前”）：domain_rates_base 取 30 天前（含）最近一份每日快照的格，口径同 domain_rates；
    更近的快照不算；没有那么早的快照为 None（前端不画虚线，见 _base_heat）。"""
    from datetime import datetime, timezone

    now = datetime(2031, 3, 31, 3, tzinfo=timezone.utc)
    monkeypatch.setattr(rc, "utcnow", lambda: now)
    with SessionLocal() as db:
        db.execute(delete(KbHealthSnapshot).where(KbHealthSnapshot.snap_date >= date(2031, 1, 1)))
        db.commit()
        heat = {"SOC": {"GOV": {"status": "weak", "chapters": {"writable": 1, "weak": 3}}}}
        newer = {"SOC": {"GOV": {"status": "ok", "chapters": {"writable": 4}}}}
        for day, h in ((date(2031, 2, 20), heat), (date(2031, 3, 20), newer)):
            db.add(KbHealthSnapshot(snap_date=day, rules_version="r", ontology_version="", recent_days=90, domains=[], writable=[],
                                    cells={hs.V33: {"heat": h}}, created_by="t"))
        db.commit()
        row = next(r for r in rc.overview(db, product="SOC", industry="银行", region="CN")["cells"] if r["product"] == "SOC")
        assert row["domain_rates_base"] == {"GOV": 25}
        db.execute(delete(KbHealthSnapshot).where(KbHealthSnapshot.snap_date >= date(2031, 1, 1)))
        db.commit()
