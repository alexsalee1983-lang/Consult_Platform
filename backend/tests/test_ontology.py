"""五期 B54：统一本体与产品视图投影（docs/知识中心整体架构.md 3.2、3.6、12.1）。

- 本体只建一套：12 个统一控制域，每个控制项恰好一个主域；
- 产品视图写在 products/*.yaml 的 view：选控制项与检查点（必填标记）、深度要求、聚合权重，可跨产品选；
- 三维底数在统一控制项上只算一次，产品 × 控制域格子是同一份底数按视图投影。
"""
from __future__ import annotations

import pytest

from app.kb import ontology
from app.products import config


@pytest.fixture(scope="module")
def onto() -> ontology.Ontology:
    return ontology.load()


def test_repo_ontology_and_views_valid() -> None:
    assert ontology.validate() == []


def test_twelve_unified_domains(onto: ontology.Ontology) -> None:
    assert len(onto.domains) == 12
    assert len({d.key for d in onto.domains}) == 12
    assert [d.name for d in onto.domains][:3] == ["治理与战略", "人员与组织", "风险与合规"]


def test_every_control_has_one_primary_domain(onto: ontology.Ontology) -> None:
    keys = {d.key for d in onto.domains}
    assert len(onto.controls) >= 129
    for c in onto.controls.values():
        assert c.domain_key in keys, c.id
        assert c.domain_key not in c.secondary, c.id
    # 按控制项改挂：IRE 的“账号与权限”属身份与访问，不随原域“防护”
    assert onto.controls["IRE.PRO.03"].domain_key == "IAM"
    assert onto.controls["SOC.BNK.04"].domain_key == "SUP"


def test_every_product_has_a_view(onto: ontology.Ontology) -> None:
    cat = config.catalog()
    for code, prod in cat.products.items():
        view = ontology.view_of(prod, onto)
        assert view.product == code
        assert view.controls, code


def test_soc_ire_views_from_yaml(onto: ontology.Ontology) -> None:
    soc = ontology.view_of(config.product("SOC"), onto)
    ire = ontology.view_of(config.product("IRE"), onto)
    soc_ids = {s.id for s in soc.controls}
    assert {c.id for c in onto.controls.values() if c.product == "SOC"} <= soc_ids
    # 跨产品选用：同一个控制项被两个视图选中，不复制本体
    assert soc_ids & {s.id for s in ire.controls}
    assert any(s.required for s in soc.controls)


def _onto() -> ontology.Ontology:
    doms = tuple(ontology.Domain(k, k) for k in ("GOV", "MON", "IRR"))
    ctl = {
        "A.X.01": ontology.Control("A.X.01", "A", "MON", (), ("a", "b")),
        "A.X.02": ontology.Control("A.X.02", "A", "IRR", ("MON",), ("a",)),
        "B.X.01": ontology.Control("B.X.01", "B", "MON", (), ("a", "b", "c")),
    }
    return ontology.Ontology("t", doms, ctl)


def _view(onto: ontology.Ontology, code: str, raw: dict) -> ontology.View:
    problems: list[str] = []
    v = ontology.parse_view(code, raw, onto, problems)
    assert not [p for p in problems if "GEN." in p and "不存在" not in p]
    return v


def test_parse_view_rejects_unknown() -> None:
    onto = _onto()
    problems: list[str] = []
    ontology.parse_view("A", {"controls": [{"id": "Z.Z.01"}, {"id": "A.X.01", "checkpoints": ["z"]},
                                           {"id": "A.X.02", "weight": 0, "tools": ["测评结论"]}]}, onto, problems)
    joined = "\n".join(problems)
    assert "Z.Z.01" in joined and "z" in joined and "weight" in joined and "tools" in joined


def test_include_defaults_and_override() -> None:
    onto = _onto()
    v = _view(onto, "A", {"include": ["A"], "defaults": {"weight": 1, "required": False},
                          "controls": [{"id": "A.X.01", "required": True, "weight": 3, "checkpoints": ["a"]},
                                       {"id": "B.X.01"}]})
    by = {s.id: s for s in v.controls}
    assert set(by) == {"A.X.01", "A.X.02", "B.X.01"}
    assert by["A.X.01"].required and by["A.X.01"].weight == 3 and by["A.X.01"].checkpoints == ("a",)
    assert not by["A.X.02"].required and by["A.X.02"].checkpoints == ("a",)
    assert by["B.X.01"].checkpoints == ("a", "b", "c")


def test_default_view_when_yaml_has_none() -> None:
    onto = _onto()
    v = _view(onto, "B", {})
    assert [s.id for s in v.controls] == ["B.X.01"]


BASE = {
    "A.X.01": {"checkpoints": {"a": True, "b": False}, "tools": ["题库"], "practice": False,
               "fresh": 80, "reliable": 60},
    "A.X.02": {"checkpoints": {"a": True}, "tools": ["题库", "评分锚定"], "practice": True,
               "fresh": 40, "reliable": 90},
    "B.X.01": {"checkpoints": {"a": True, "b": True, "c": False}, "tools": [], "practice": False,
               "fresh": 100, "reliable": 100},
}


def test_enough_counts_selected_checkpoints_and_depth() -> None:
    onto = _onto()
    shallow = _view(onto, "A", {"controls": [{"id": "A.X.01", "checkpoints": ["a"]}]})
    deep = _view(onto, "A", {"controls": [{"id": "A.X.01", "checkpoints": ["a"],
                                           "tools": ["题库", "评分锚定"], "practice": True}]})
    # 只选 a：1/1；加深度：a 有、题库有、评分锚定缺、公司实践缺 → 2/4
    assert ontology.project(shallow, BASE, onto)["MON"]["enough"] == 100
    assert ontology.project(deep, BASE, onto)["MON"]["enough"] == 50


def test_weighted_aggregation_primary_domain_only() -> None:
    onto = _onto()
    v = _view(onto, "A", {"controls": [{"id": "A.X.01", "weight": 3}, {"id": "B.X.01", "weight": 1},
                                       {"id": "A.X.02", "required": True}]})
    cells = ontology.project(v, BASE, onto)
    mon = cells["MON"]
    # enough：A.X.01 = 1/2 = 50，B.X.01 = 2/3 ≈ 66.67 → (50*3 + 66.67) / 4 = 54.17
    assert mon["enough"] == pytest.approx(54.17, abs=0.01)
    assert mon["fresh"] == pytest.approx(85.0)
    assert mon["reliable"] == pytest.approx(70.0)
    assert mon["worst"] == "enough" and mon["score"] == mon["enough"]
    assert mon["controls"] == 2
    # A.X.02 的次域是 MON，但只在主域 IRR 计一次
    assert cells["IRR"]["controls"] == 1 and "GOV" not in cells


def test_required_without_any_knowledge_listed() -> None:
    onto = _onto()
    v = _view(onto, "A", {"controls": [{"id": "A.X.01", "required": True}, {"id": "A.X.02", "required": True}]})
    cells = ontology.project(v, {"A.X.02": BASE["A.X.02"]}, onto)
    assert cells["MON"]["required_missing"] == ["A.X.01"]
    assert cells["MON"]["enough"] == 0 and cells["MON"]["fresh"] == 0


def test_heat_computes_base_once_and_shares_it() -> None:
    onto = _onto()
    views = {"A": _view(onto, "A", {"controls": [{"id": "A.X.01"}, {"id": "B.X.01"}]}),
             "B": _view(onto, "B", {"controls": [{"id": "B.X.01"}]})}
    calls: list[set[str]] = []

    def base_fn(ids: set[str]) -> dict:
        calls.append(set(ids))
        return {k: BASE[k] for k in ids}

    heat = ontology.heat(views, base_fn, onto)
    assert calls == [{"A.X.01", "B.X.01"}]
    assert heat["B"]["MON"]["fresh"] == 100
    assert heat["A"]["MON"]["fresh"] == pytest.approx(90.0)


def test_gen_common_controls_hang_on_governance() -> None:
    """六期 #1240（总成 277 行、定稿 X12-3）：不单设 GEN 段，通用（GEN）共性控制项不论原域写什么都挂“治理与战略”。"""
    domains_doc = ontology._read(config.catalog_dir() / ontology.DOMAINS_FILE)
    assert domains_doc["from_product_domains"]["GEN"] == {"*": "GOV"}
    catalog = {"controls": [{"id": "GEN.CMN.01", "product": "GEN", "domain": "共性要求", "checkpoints": []},
                            {"id": "GEN.CMN.02", "product": "GEN", "domain": "任意原域", "checkpoints": []}]}
    problems: list[str] = []
    onto = ontology._build(domains_doc, catalog, problems)
    assert not [p for p in problems if "GEN." in p and "不存在" not in p]
    assert {c.domain_key for c in onto.controls.values()} == {"GOV"}
