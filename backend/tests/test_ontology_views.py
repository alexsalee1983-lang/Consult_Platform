"""六期 O4、O6（#1584，总成 v3.5 6.9、6.0 第 2 条）：本体按视角聚合、扩展点校验、评分锚定迁为检查点下节点、
能力视角目录 v0（SOC、IRE，公司自写，只引 SOC-CMM 编号）。"""
from __future__ import annotations

import pytest

from app.kb import ontology


@pytest.fixture(scope="module")
def onto() -> ontology.Ontology:
    return ontology.load()


# ---- O6 能力视角目录 v0 ----

def test_capability_catalog_loaded_and_valid(onto: ontology.Ontology) -> None:
    assert ontology.validate() == []
    caps = onto.capabilities
    assert len(caps) >= 10
    assert all(n.id.startswith("CAP.") for n in caps.values())
    # 只挂中枢已有控制项，关系沿用 controls.RELATIONS；强度待法务答复（D5）前留空
    for n in caps.values():
        assert n.mounts, n.id
        for m in n.mounts:
            assert m.control in onto.controls, (n.id, m.control)
            assert m.strength is None or 1 <= m.strength <= 10


def test_capability_covers_every_soc_ire_control(onto: ontology.Ontology) -> None:
    covered = {m.control for n in onto.capabilities.values() for m in n.mounts}
    need = {c.id for c in onto.controls.values() if c.product in ("SOC", "IRE")}
    assert need - covered == set()


def test_capability_names_company_written_refs_only(onto: ontology.Ontology) -> None:
    # 许可不清只收编号：节点不带原文字段，名称为公司自写中文
    for n in onto.capabilities.values():
        assert n.name and not n.name.isascii(), n.id
        assert len(n.ref) <= 40


def test_capability_catalog_rejects_bad_rows() -> None:
    base = ontology.load()
    problems: list[str] = []
    ontology.parse_capabilities({"nodes": [
        {"id": "CAP.X.01", "name": "甲", "mounts": [{"control": "NOPE.X.01", "rel": "交集"}]},
        {"id": "CAP.X.02", "name": "乙", "mounts": [{"control": "SOC.ORG.01", "rel": "包含"}]},
        {"id": "CAP.X.03", "name": "丙", "mounts": [{"control": "SOC.ORG.01", "rel": "交集", "strength": 11}]},
        {"id": "CAP.X.04", "name": "满足等保的能力", "mounts": [{"control": "SOC.ORG.01", "rel": "交集"}]},
        {"id": "CAP.X.04", "name": "丁", "mounts": [{"control": "SOC.ORG.01", "rel": "交集"}]},
        {"id": "CAP.X.05", "name": "戊", "text": "原文", "mounts": [{"control": "SOC.ORG.01", "rel": "交集"}]},
    ]}, base, problems)
    joined = "\n".join(problems)
    for frag in ("NOPE.X.01", "包含", "强度", "满足等保", "重复", "text"):
        assert frag in joined, frag


# ---- O4 扩展点校验（6.9 第 6 条） ----

def test_extensions_registry_only_registered_dimensions() -> None:
    ext = {"dimensions": {"mtm": {"name": "管技营", "values": ["管理", "技术", "运营"]}},
           "tags": {"信创复测": {"name": "信创复测"}}}
    catalog = {"controls": [
        {"id": "A.X.01", "name": "甲", "product": "A", "domain": "d", "industries": [], "status": "draft",
         "attrs": {"mtm": "管理"}, "tags": ["信创复测"],
         "checkpoints": [{"id": "a", "objective": "o", "methods": ["examine"], "attrs": {"mtm": "技术"}}]},
        {"id": "A.X.02", "name": "乙", "product": "A", "domain": "d", "industries": [], "status": "draft",
         "attrs": {"mtm": "其他", "risk": "高"}, "tags": ["热点"], "threat": "T1",
         "checkpoints": [{"id": "a", "objective": "o", "methods": [], "attrs": {"risk": "高"}}]},
    ]}
    problems: list[str] = []
    ontology.check_extensions(catalog, ext, problems)
    joined = "\n".join(problems)
    assert "A.X.01" not in joined
    assert "其他" in joined and "risk" in joined and "热点" in joined and "threat" in joined
    assert "A.X.02.a" in joined


def test_repo_extensions_registry_exists(onto: ontology.Ontology) -> None:
    from app.products.config import catalog_dir

    assert (catalog_dir() / ontology.EXTENSIONS_FILE).is_file()


def test_mount_nodes_must_exist(onto: ontology.Ontology) -> None:
    raw = {"deliverables": [{"code": "D1", "slots": [
        {"id": "s1", "mounts": [{"view": "依据", "node": "SOC.ORG.01"}, {"view": "依据", "node": "SOC.ORG.01.a"},
                                {"view": "能力", "node": next(iter(onto.capabilities))}]},
        {"id": "s2", "mounts": [{"view": "依据", "node": "SOC.ZZZ.99"}, {"view": "能力", "node": "CAP.NOPE.01"}]},
    ]}]}
    problems: list[str] = []
    ontology.check_mounts("SOC", raw, onto, problems)
    joined = "\n".join(problems)
    assert "s1" not in joined
    assert "SOC.ZZZ.99" in joined and "CAP.NOPE.01" in joined


# ---- O4 评分锚定迁为检查点下节点 ----

def _small() -> ontology.Ontology:
    doms = tuple(ontology.Domain(k, k) for k in ("GOV", "MON"))
    ctl = {"A.X.01": ontology.Control("A.X.01", "A", "MON", (), ("a", "b")),
           "A.X.02": ontology.Control("A.X.02", "A", "GOV", (), ("a",))}
    caps = {"CAP.T.01": ontology.CapNode("CAP.T.01", "监测", "Services 1",
                                         (ontology.CapMount("A.X.01", "交集", None),)),
            "CAP.T.02": ontology.CapNode("CAP.T.02", "治理", "",
                                         (ontology.CapMount("A.X.01", "交集", None),
                                          ontology.CapMount("A.X.02", "子集", None)))}
    return ontology.Ontology("t", doms, ctl, caps)


def test_rubric_not_a_tool_any_more() -> None:
    assert "评分锚定" not in ontology.TOOLS
    onto = _small()
    problems: list[str] = []
    v = ontology.parse_view("A", {"controls": [{"id": "A.X.01", "rubric": True, "tools": ["题库"]}]}, onto, problems)
    assert problems == []
    assert v.controls[0].rubric is True and v.controls[0].tools == ("题库",)
    # 旧写法 tools 里的“评分锚定”按要求评分标准节点读，不再算判断工具
    legacy = ontology.parse_view("A", {"controls": [{"id": "A.X.01", "tools": ["题库", "评分锚定"]}]}, onto, problems)
    assert problems == []
    assert legacy.controls[0].rubric is True and legacy.controls[0].tools == ("题库",)


def test_rubric_counted_per_checkpoint_node() -> None:
    onto = _small()
    v = ontology.parse_view("A", {"controls": [{"id": "A.X.01", "rubric": True}]}, onto, [])
    base = {"A.X.01": {"checkpoints": {"a": True, "b": True}, "rubrics": {"a": True}, "fresh": 50, "reliable": 50}}
    # 检查点 a、b 都有；评分标准节点只有 a → 3/4
    assert ontology.project(v, base, onto)["MON"]["enough"] == 75


# ---- O4 按视角聚合（6.9 第 3 条：底数只在中枢算一次，视角是投影） ----

def test_heat_by_view_projects_capability_nodes() -> None:
    onto = _small()
    views = {"A": ontology.parse_view("A", {"include": ["A"]}, onto, []),
             "B": ontology.parse_view("B", {"controls": [{"id": "A.X.01"}]}, onto, [])}
    calls: list[set[str]] = []

    def base_fn(ids: set[str]) -> dict:
        calls.append(ids)
        return {"A.X.01": {"checkpoints": {"a": True, "b": True}, "fresh": 80, "reliable": 60},
                "A.X.02": {"checkpoints": {"a": False}, "fresh": 40, "reliable": 100}}

    out = ontology.heat_by_view(views, {"A": "能力", "B": "依据"}, base_fn, onto)
    assert len(calls) == 1 and calls[0] == {"A.X.01", "A.X.02"}
    assert out["B"]["view_kind"] == "依据" and set(out["B"]["cells"]) == {"MON"}
    a = out["A"]
    assert a["view_kind"] == "能力" and set(a["cells"]) == {"CAP.T.01", "CAP.T.02"}
    assert a["cells"]["CAP.T.01"]["enough"] == 100
    # CAP.T.02：A.X.01 够 100、A.X.02 够 0 → 50；最差维 enough
    assert a["cells"]["CAP.T.02"]["enough"] == 50 and a["cells"]["CAP.T.02"]["worst"] == "enough"
    assert a["cells"]["CAP.T.02"]["controls"] == 2


def test_view_kind_unknown_falls_back_to_basis() -> None:
    onto = _small()
    views = {"A": ontology.parse_view("A", {"include": ["A"]}, onto, [])}
    out = ontology.heat_by_view(views, {}, lambda ids: {}, onto)
    assert out["A"]["view_kind"] == "依据"


def test_role_dimensions_default_owner_corroborate() -> None:
    """#2445（负责人 01-01 选 A）：分工的默认主责 / 默认印证走扩展点登记的角色型维度——
    role 单值、roles 列表，取值为非空角色名（不限枚举，产品访谈角色名由线2 补）；Agent 标注同样写 value + confidence。"""
    ext = ontology._read_opt(ontology._root(None) / ontology.EXTENSIONS_FILE) if hasattr(ontology, "_root") else None
    ext = {"dimensions": {"default_owner": {"name": "默认主责", "kind": "role"},
                          "corroborate": {"name": "默认印证", "kind": "roles"}}}
    ok = {"id": "A.X.01", "name": "甲", "product": "A", "domain": "d", "industries": [], "status": "draft",
          "attrs": {"default_owner": "安全运营", "corroborate": {"value": ["人力资源", "管理层"], "confidence": 0.9}},
          "checkpoints": []}
    bad = {"id": "A.X.02", "name": "乙", "product": "A", "domain": "d", "industries": [], "status": "draft",
           "attrs": {"default_owner": ["两个", "主责"], "corroborate": ["", "x"]}, "checkpoints": []}
    problems: list[str] = []
    ontology.check_extensions({"controls": [ok, bad]}, ext, problems)
    joined = "\n".join(problems)
    assert "A.X.01" not in joined
    assert "A.X.02：属性 default_owner" in joined and "A.X.02：属性 corroborate" in joined
    assert ontology.effective_attrs(ok["attrs"]) == {"default_owner": "安全运营", "corroborate": ["人力资源", "管理层"]}


def test_repo_registers_role_dimensions() -> None:
    from pathlib import Path

    ext = ontology._read_opt(Path(__file__).resolve().parents[2] / ontology.EXTENSIONS_FILE)
    dims = ext.get("dimensions") or {}
    assert dims["default_owner"]["kind"] == "role" and dims["corroborate"]["kind"] == "roles"


def test_repo_controls_have_default_owner_and_corroborate() -> None:
    """#2549（#2445 方案 A 内容）：本体每个控制项都写默认主责 / 默认印证（人写，直接生效），
    取值只用所属产品访谈角色（inputs.personas.role），印证不含主责、不重复；本体校验零问题。"""
    from app.products import config

    assert ontology.validate() == []
    products = {c.upper(): p for c, p in config.catalog().products.items()}
    controls = ontology._read(config.catalog_dir() / ontology.CONTROLS_FILE)["controls"]
    assert controls
    for c in controls:
        cid = c["id"]
        prod = products[c["product"]]
        roles = {str(p.get("role")) for p in ((prod.raw or {}).get("inputs") or {}).get("personas") or []}
        attrs = ontology.effective_attrs(c.get("attrs") or {})
        owner, corr = attrs.get("default_owner"), attrs.get("corroborate")
        assert owner in roles, (cid, owner)
        assert corr and set(corr) <= roles and owner not in corr and len(set(corr)) == len(corr), (cid, corr)
