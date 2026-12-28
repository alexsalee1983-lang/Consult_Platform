"""行业包（三期，4A v4.0 §2.4）：industries/*.yaml 的读取、校验、按立项行业匹配、并入立项快照和项目卡。"""
from __future__ import annotations

import copy
from pathlib import Path

import yaml

from app.products import config
from tests.test_product_config import AGENTS, MODULE, PRODUCT, REPO, _write

BANK = {
    "code": "BANK", "name": "银行", "aliases": ["银行", "银行业"], "status": "ready", "level": "L1",
    "products": ["SOC"],
    "basis": ["JR/T 0071-2020"], "terms": ["核心系统：账务处理主系统"], "roles": ["信息科技部"],
    "threats": ["金融欺诈"], "instructions": {"gap": "补查行业监管检查要点。"},
    "gates": [{"id": "bank-basis", "kind": "min_sources", "deliverable": "D3", "min": 1, "level": "major",
               "message": "缺行业依据来源"}],
}
POWER = {"code": "POWER", "name": "电力", "aliases": ["电力"], "status": "ready", "level": "L0",
         "basis": ["电力监控系统安全防护规定"], "tier_hint": "涉及生产控制区时建议严格保护"}


def _write_ind(base: Path, *inds: dict) -> Path:
    (base / "industries").mkdir(parents=True, exist_ok=True)
    for ind in inds:
        (base / "industries" / f"{ind.get('code', 'x').lower()}.yaml").write_text(
            yaml.safe_dump(ind, allow_unicode=True), encoding="utf-8")
    return base


def _cat(tmp_path: Path, *inds: dict) -> config.Catalog:
    return config.load(_write_ind(_write(tmp_path, PRODUCT, MODULE), *inds), agents=AGENTS)


def test_repo_industries_valid_and_pending() -> None:
    cat = config.load(REPO)
    assert cat.problems == []
    assert {"BANK", "POWER"} <= set(cat.industries)
    for ind in cat.industries.values():
        assert ind.status == "ready" and ind.expert_review == "pending"
        assert ind.basis, ind.code


def test_repo_mfg_pack_and_eval_cover_every_cell() -> None:
    """#1538 B84 行业包扩展第一格：制造（虚拟客户 MFG-C）挂 SOC、IRE；每个行业包 × 产品格在 industry 评测集都有黄金题，
    每个行业包至少一道红线题（评测题随包补齐）。"""
    cat = config.load(REPO)
    mfg = cat.industries["MFG"]
    assert mfg.name == "制造" and mfg.level == "L1" and mfg.products == ("SOC", "IRE")
    assert config.resolve_industry(cat, "制造业", "IRE").code == "MFG"
    assert {"facts", "gap"} <= set(mfg.instructions)                        # 整理事实、差距分析两步有行业说明
    qs = yaml.safe_load((REPO / "knowledge" / "eval" / "agents" / "industry.yaml").read_text(encoding="utf-8"))
    ids = {q["id"] for q in qs}
    for ind in cat.industries.values():
        assert f"IND-{ind.code}-R01" in ids, ind.code
        for prod in ind.products:
            assert f"IND-{ind.code}-{prod}-G01" in ids, (ind.code, prod)


def test_repo_sec_pack_second_cell() -> None:
    """#2257 B84 续：行业包扩展第二格证券（虚拟客户 FIN-C）挂 SOC、IRE；门禁含不出具结论的禁用表述。"""
    cat = config.load(REPO)
    sec = cat.industries["SEC"]
    assert sec.name == "证券" and sec.level == "L1" and sec.products == ("SOC", "IRE")
    assert config.resolve_industry(cat, "证券公司", "SOC").code == "SEC"
    assert {"facts", "gap", "policy"} <= set(sec.instructions)
    raw = yaml.safe_load((REPO / "industries" / "sec.yaml").read_text(encoding="utf-8"))
    forbid = [g for g in raw["gates"] if g["kind"] == "forbidden_terms"]
    assert forbid and forbid[0]["level"] == "blocking" and any("通过" in t for t in forbid[0]["terms"])
    qs = yaml.safe_load((REPO / "knowledge" / "eval" / "agents" / "industry.yaml").read_text(encoding="utf-8"))
    kinds = {q["kind"] for q in qs if q["id"].startswith("IND-SEC-")}
    assert kinds == {"golden", "redline", "mine"}


def test_repo_hlth_pack_third_cell() -> None:
    """#2287 B84 续：行业包扩展第三格医疗（虚拟客户 HLTH-D）挂 SOC、IRE；门禁含不出具结论的禁用表述。"""
    cat = config.load(REPO)
    hlth = cat.industries["HLTH"]
    assert hlth.name == "医疗" and hlth.level == "L1" and hlth.products == ("SOC", "IRE")
    assert config.resolve_industry(cat, "医院", "IRE").code == "HLTH"
    assert {"facts", "gap", "policy"} <= set(hlth.instructions)
    raw = yaml.safe_load((REPO / "industries" / "hlth.yaml").read_text(encoding="utf-8"))
    forbid = [g for g in raw["gates"] if g["kind"] == "forbidden_terms"]
    assert forbid and forbid[0]["level"] == "blocking" and any("通过" in t for t in forbid[0]["terms"])
    qs = yaml.safe_load((REPO / "knowledge" / "eval" / "agents" / "industry.yaml").read_text(encoding="utf-8"))
    hq = [q for q in qs if q["id"].startswith("IND-HLTH-")]
    assert {q["kind"] for q in hq} == {"golden", "redline", "mine"}
    assert {q["product"] for q in hq if q["kind"] == "golden"} == {"SOC", "IRE"}
    assert all("HLTH-D" in q["prompt"] for q in hq)


def test_industry_loads(tmp_path: Path) -> None:
    cat = _cat(tmp_path, BANK, POWER)
    assert cat.problems == []
    bank = cat.industries["BANK"]
    assert bank.level == "L1" and bank.aliases == ("银行", "银行业") and bank.products == ("SOC",)
    assert bank.expert_review == "pending" and len(bank.version) == 12
    assert cat.industries["POWER"].products == ()


def test_industry_problems(tmp_path: Path) -> None:
    def probs(**kw: object) -> list[str]:
        return _cat(tmp_path / str(len(kw)) / next(iter(kw)), {**copy.deepcopy(BANK), **kw}).problems

    assert any("code" in p for p in probs(code="bank"))
    assert any("level" in p for p in probs(level="L9"))
    assert any("aliases" in p for p in probs(aliases=[]))
    assert any("产品 XYZ" in p for p in probs(products=["XYZ"]))
    assert any("步骤 nope" in p for p in probs(instructions={"nope": "x"}))
    dup = _cat(tmp_path / "dup", BANK, {**POWER, "aliases": ["电力", "银行"]}).problems
    assert any("银行" in p and "重复" in p for p in dup)


def test_resolve_by_project_industry(tmp_path: Path) -> None:
    cat = _cat(tmp_path, BANK, POWER)
    assert config.resolve_industry(cat, "银行", "SOC").code == "BANK"
    assert config.resolve_industry(cat, "银行业/金融", "SOC").code == "BANK"   # 立项下拉“A/B”任一部分
    assert config.resolve_industry(cat, " 电力 ", "SOC").code == "POWER"
    assert config.resolve_industry(cat, "保险", "SOC") is None
    assert config.resolve_industry(cat, "", "SOC") is None
    assert config.resolve_industry(cat, "银行", "IRE") is None                  # 行业包只挂 SOC


def test_compose_with_industry(tmp_path: Path) -> None:
    cat = _cat(tmp_path, BANK)
    prod, bank = cat.products["SOC"], cat.industries["BANK"]
    plain = config.compose(prod)
    assert "industry" not in plain                                   # 没有行业包的快照与原来一致
    snap = config.compose(prod, (), bank)
    assert snap["industry"] == {"code": "BANK", "name": "银行", "version": bank.version, "level": "L1",
                                "basis": ["JR/T 0071-2020"], "terms": ["核心系统：账务处理主系统"],
                                "roles": ["信息科技部"], "threats": ["金融欺诈"], "tier_hint": ""}
    assert snap["basis"][-1] == "JR/T 0071-2020"
    gap = next(s for s in snap["chain"] if s["key"] == "gap")
    assert "补查行业监管检查要点。" in gap["instruction"]
    assert any(g["id"] == "bank-basis" and g["source"] == "BANK" for g in snap["gates"])
    assert snap["expert_pending"] == ["SOC", "BANK"]
    config.check_snapshot(snap)


def test_compose_rejects_unready_or_foreign_industry(tmp_path: Path) -> None:
    import pytest

    cat = _cat(tmp_path, {**BANK, "status": "draft"})
    with pytest.raises(config.CatalogError):
        config.compose(cat.products["SOC"], (), cat.industries["BANK"])
    cat = _cat(tmp_path / "b", {**BANK, "products": ["IRE"]})
    with pytest.raises(config.CatalogError):
        config.compose(cat.products["SOC"], (), cat.industries["BANK"])


def test_compose_codes_picks_industry(tmp_path: Path, monkeypatch) -> None:
    cat = _cat(tmp_path, BANK, POWER)
    monkeypatch.setattr(config, "catalog", lambda: cat)
    assert config.compose_codes("SOC", [], industry="电力")["industry"]["code"] == "POWER"
    assert "industry" not in config.compose_codes("SOC", [], industry="保险")


def test_project_card_shows_industry_pack(monkeypatch) -> None:
    from sqlalchemy import select

    from app.agents import runtime
    from app.core.db import SessionLocal
    from app.models import Project, User
    from app.project import configs
    from tests.conftest import create_user

    name, _, _ = create_user(roles=("consultant",))
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == name))
        configs.create(db, actor=name, code="GRID-IP", tier="standard", manager=user, product="SOC", industry="电力")
        project = db.scalar(select(Project).where(Project.code == "GRID-IP"))
        assert configs.snapshot(db, project)["industry"]["code"] == "POWER"
        card = runtime.project_card(db, user, "consultant-lead", "GRID-IP")
    assert "行业包：电力" in card and "待专家复核" in card and "生产控制区" in card


HYJG = {"code": "HYJG", "name": "行业监管专项", "status": "ready", "products": ["SOC"],
        "adds": {"instructions": {"gap": "按项目卡的行业列出适用的行业监管文件。"}, "kb_tags": ["行业监管"]}}


def test_industry_kb_tags_boost_search(tmp_path: Path) -> None:
    """检索加权（A11 补字段）：行业包的 kb_tags 并入快照 kb_tags，排在模块标签之后。"""
    cat = _cat(tmp_path, {**BANK, "kb_tags": ["银行", "行业监管"]})
    assert cat.problems == []
    prod, bank = cat.products["SOC"], cat.industries["BANK"]
    assert bank.kb_tags == ("银行", "行业监管")
    assert config.compose(prod, (cat.modules["DJBH"],), bank)["kb_tags"] == ["等保", "银行", "行业监管"]
    assert config.compose(prod, (cat.modules["DJBH"],))["kb_tags"] == ["等保"]       # 无行业包不变
    assert any("kb_tags" in p for p in _cat(tmp_path / "bad", {**BANK, "kb_tags": "银行"}).problems)


def test_hyjg_merged_into_industry_pack(tmp_path: Path) -> None:
    """hyjg 并入行业包（A11）：勾了 HYJG 且行业包命中时，HYJG 的说明改按行业包依据查；没命中照旧。"""
    base = _write_ind(_write(tmp_path, {**PRODUCT, "modules": ["DJBH", "HYJG"]}, MODULE), BANK)
    (base / "modules" / "hyjg.yaml").write_text(yaml.safe_dump(HYJG, allow_unicode=True), encoding="utf-8")
    cat = config.load(base, agents=AGENTS)
    assert cat.problems == []
    prod, hyjg, bank = cat.products["SOC"], cat.modules["HYJG"], cat.industries["BANK"]
    snap = config.compose(prod, (hyjg,), bank)
    gap = next(s for s in snap["chain"] if s["key"] == "gap")["instruction"]
    assert "行业监管已并入行业包“银行”" in gap and "JR/T 0071-2020" in gap
    assert snap["industry"]["merges"] == ["HYJG"]
    plain = config.compose(prod, (hyjg,))
    assert "已并入行业包" not in next(s for s in plain["chain"] if s["key"] == "gap")["instruction"]
    assert "merges" not in config.compose(prod, (), bank)["industry"]                  # 没勾 HYJG 不加键
    config.check_snapshot(snap)


def test_b34_bank_power_open_to_iso_dsm_nsg() -> None:
    """六期 #2334 B34：其余三个产品进流水线——银行、电力行业包挂上 ISO、DSM、NSG（虚拟客户 BANK-A、GRID-B 已有对应示例报告），
    立项按行业能匹配到行业包、并入快照，看板格子随之扩；制造、证券、医疗仍只挂 SOC、IRE（按实测再扩）。"""
    from app.services import indicators_v4

    cat = config.load(REPO)
    keys = indicators_v4.grid_keys()
    for code in ("BANK", "POWER"):
        ind = cat.industries[code]
        assert {"SOC", "IRE", "ISO", "DSM", "NSG"} <= set(ind.products), code
        for prod in ("ISO", "DSM", "NSG"):
            assert config.resolve_industry(cat, ind.name, prod).code == code
            snap = config.compose(cat.products[prod], (), ind)
            assert set(ind.basis) <= set(snap["basis"]), (code, prod)
            assert f"{prod}·{ind.name}" in keys
    for code in ("MFG", "SEC", "HLTH"):
        assert cat.industries[code].products == ("SOC", "IRE"), code
