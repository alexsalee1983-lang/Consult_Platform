"""六期 #2389：本体扩展点规则（总成 v3.5 6.9 第 6 条，AC-onto-07）虚拟样例与评测题校验。

校验：yaml 结构、样例与题一一对应、只含虚拟客户、资质用语为 0、无禁用旧词、每类一正一反、七期冻结项只作反例；
并用现有函数核 expect：新视角登记与“许可不清只收编号”、映射关系 / 强度 / 资质用语、未登记维度与标签拒收、
每个控制项只挂一个主域、控制项编号唯一与适用性维度、中枢只增不改、仓库扩展清单不预登记七期项。不改业务代码。
"""
from __future__ import annotations

import copy
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import delete, select

from app.core.db import SessionLocal
from app.core.yamlx import yaml_load
from app.kb import controls, ontology
from app.models import KbControl, KbControlCheckpoint
from app.products.config import catalog_dir
from app.project import quality
from tests.test_pack_terms import _banned, _hits

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "knowledge/samples/_extensions"
EVAL = ROOT / "knowledge/eval/extension_rules.yaml"
CUSTOMERS = {"BANK-A", "GRID-B", "MFG-C"}
HEAD_KEYS = {"sample", "client", "product", "check", "spec", "why"}
KINDS = {"view", "mapping", "dimension", "tag", "domain", "control"}
CHECKS = KINDS | {"frozen"}


def _samples() -> dict[str, dict]:
    out = {}
    for p in sorted(DIR.glob("ext-*.md")):
        _, head, body = p.read_text(encoding="utf-8").split("---\n", 2)
        h = yaml_load(head)
        assert set(h) == HEAD_KEYS and h["sample"] == p.stem, p.name
        assert "虚拟" in body and h["check"] in CHECKS and h["client"] in CUSTOMERS, p.name
        out[p.stem] = h
    return out


SS = _samples()
CASES = yaml_load(EVAL.read_text(encoding="utf-8"))


def _cases(*checks: str) -> list[tuple[dict, dict]]:
    return [(c, SS[c["sample"]]["spec"]) for c in CASES if c["check"] in checks]


def _ids(x: Any) -> str:
    return x.get("id", "") if isinstance(x, dict) else ""


def test_cases_and_samples_one_to_one() -> None:
    ids = [c["id"] for c in CASES]
    assert ids == [f"EXT-{i:02d}" for i in range(1, len(ids) + 1)]
    assert sorted(c["sample"] for c in CASES) == sorted(SS)
    assert {c["check"] for c in CASES} == CHECKS
    for c in CASES:
        assert set(c) == {"id", "check", "sample", "expect", "note"} and c["check"] == SS[c["sample"]]["check"], c["id"]
        assert c["note"].startswith("反例") is (not c["expect"]["ok"]), c["id"]


def test_each_kind_has_positive_and_negative_frozen_only_negative() -> None:
    for k in KINDS:
        oks = {c["expect"]["ok"] for c in CASES if c["check"] == k}
        assert oks == {True, False}, k
    frozen = [c for c in CASES if c["check"] == "frozen"]
    assert frozen and not any(c["expect"]["ok"] for c in frozen)
    assert {SS[c["sample"]]["spec"]["as"] for c in frozen} == {"view", "domain", "dimension", "tag"}


def test_text_virtual_no_qualification_no_banned() -> None:
    files = [*sorted(DIR.iterdir()), EVAL]
    for f in files:
        text = f.read_text(encoding="utf-8")
        assert quality.qualification_hits(text) == 0, f.name
        assert not any(w in text for w in controls.FORBIDDEN), f.name
    assert not _hits(files, _banned())


# ---- 求值：只调现有校验函数 ----

FW = {"EXTFW": {"name": "虚拟依据", "version": "2025"}}
BASE_CTL = {"id": "EXT.MON.01", "name": "监测覆盖（虚拟）", "product": "SOC", "domain": "监测"}


def _repo_ext() -> dict[str, Any]:
    return ontology._read_opt(catalog_dir() / ontology.EXTENSIONS_FILE)


def _raises(fn: Any) -> str:
    try:
        fn()
    except controls.ControlDataError as e:
        return str(e)
    return ""


def _view(spec: Mapping[str, Any]) -> list[str]:
    if "framework" in spec:
        err = _raises(lambda: controls._validate_mappings(set(), {"frameworks": {"EXTVW": spec["framework"]}}))
        return [err] if err else []
    problems: list[str] = []
    ontology.parse_capabilities({"nodes": [spec["node"]]}, ontology.load(), problems)
    return problems


def _mapping(spec: Mapping[str, Any]) -> list[str]:
    if "batch" in spec:                         # #2390：映射批次作者不能自审、新视角须业务负责人批
        roles = {k: set(v) for k, v in spec["roles"].items()}
        err = _raises(lambda: controls.check_batch_approval({"frameworks": FW, "batch": spec["batch"]},
                                                            actor=spec["actor"], known=set(spec["known"]), roles=roles))
        return [err] if err else []
    row = {"fw": "EXTFW", **spec["row"]}
    if "why_forbidden" in spec:
        row["why"] = f"对应条款，{controls.FORBIDDEN[spec['why_forbidden']]}"
    err = _raises(lambda: controls._validate_mappings({BASE_CTL["id"]}, {"frameworks": FW,
                                                                         "mappings": {BASE_CTL["id"]: [row]}}))
    return [err] if err else []


TODAY = date(2026, 12, 1)         # 标签有效期按固定日期判，题目结论不随运行日期变化；spec.today 可覆盖


def _ext_catalog(spec: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    ctl: dict[str, Any] = {**BASE_CTL, "checkpoints": [{"id": "a", "objective": "o", "methods": ["examine"]}]}
    if "attrs" in spec:
        (ctl["checkpoints"][0] if spec.get("on") == "checkpoint" else ctl)["attrs"] = spec["attrs"]
    ctl.update(spec.get("field") or {})
    if "tags" in spec:
        ctl["tags"] = spec["tags"]
    reg = _repo_ext()
    if "registry" in spec:
        reg = {"dimensions": spec["registry"]} if "attrs" in spec or "field" in spec else {"tags": spec["registry"]}
    return {"controls": [ctl]}, reg


def _extensions(spec: Mapping[str, Any]) -> list[str]:
    cat, reg = _ext_catalog(spec)
    problems: list[str] = []
    ontology.check_extensions(cat, reg, problems, date.fromisoformat(spec["today"]) if "today" in spec else TODAY)
    return problems


def _domain(spec: Mapping[str, Any]) -> tuple[list[str], ontology.Ontology]:
    repo = ontology._read(catalog_dir() / ontology.DOMAINS_FILE)
    doc = {"version": "v1", "domains": [*repo["domains"], *([spec["extra_domain"]] if "extra_domain" in spec else [])],
           "from_product_domains": {"SOC": {"*": "MON"}}, "overrides": spec.get("overrides") or {},
           "secondary": spec.get("secondary") or {}}
    problems: list[str] = []
    onto = ontology._build(doc, {"controls": [{**BASE_CTL, "product": spec["product"]}]}, problems)
    return problems, onto


def _control(spec: Mapping[str, Any]) -> list[str]:
    if "reduce" in spec:                        # #2390：删减或降级须产品专家认可
        r = spec["reduce"]
        err = _raises(lambda: controls.check_reduction(r["action"], product=BASE_CTL["product"], actor=r["actor"],
                                                       approver=r["approver"], reason=r["reason"],
                                                       experts=spec["experts"]))
        return [err] if err else []
    cat = {"version": "x0", "controls": copy.deepcopy(spec["controls"])}
    if "objective_forbidden" in spec:
        cat["controls"][0]["checkpoints"][0]["objective"] = f"已明确职责，{controls.FORBIDDEN[spec['objective_forbidden']]}"
    err = _raises(lambda: controls._validate_controls(cat))
    return [err] if err else []


def _check(exp: Mapping[str, Any], problems: list[str]) -> None:
    joined = "\n".join(problems)
    assert (not problems) is exp["ok"], joined
    if "msg" in exp:
        assert exp["msg"] in joined, joined


EVAL_FN = {"view": _view, "mapping": _mapping, "dimension": _extensions, "tag": _extensions,
           "control": _control, "domain": lambda s: _domain(s)[0]}


@pytest.mark.parametrize("case,spec", [x for x in _cases(*KINDS, "frozen")
                                       if "rename" not in x[1]], ids=_ids)
def test_rule(case: dict, spec: dict) -> None:
    kind = spec["as"] if case["check"] == "frozen" else case["check"]
    _check(case["expect"], EVAL_FN[kind](spec))
    if kind == "domain" and case["expect"]["ok"]:
        c = _domain(spec)[1].controls[BASE_CTL["id"]]
        assert c.domain_key == case["expect"]["primary"] and list(c.secondary) == case["expect"]["secondary"]
        assert c.domain_key not in c.secondary                           # 每个控制项只挂一个主域


@pytest.mark.parametrize("case,spec", [x for x in _cases("dimension") if "sample" in x[0]["expect"]], ids=_ids)
def test_attr_confidence_triage(case: dict, spec: dict) -> None:
    """#2390：Agent 标注取值置信 ≥0.8 直接用，<0.8 转知识专家抽检、不进生效取值。"""
    cat, _ = _ext_catalog(spec)
    tri = ontology.attr_triage(cat)
    assert len(tri["sample"]) == case["expect"]["sample"] and len(tri["use"]) == 1 - case["expect"]["sample"]
    node = cat["controls"][0]["checkpoints"][0] if spec.get("on") == "checkpoint" else cat["controls"][0]
    assert ("effort" in ontology.effective_attrs(node["attrs"])) is (case["expect"]["sample"] == 0)


def test_tag_expiry_and_not_in_writable_numerator() -> None:
    """#2390：标签到期当天仍有效、次日自动失效；控制项标签不进本体 Control（B70 可写率读不到，不进分子）。"""
    ext = {"tags": {"季度专项": {"expires": "2026-06-30"}, "常设": {}}}
    assert ontology.active_tags(["季度专项", "常设", "未登记"], ext, date(2026, 6, 30)) == ["季度专项", "常设"]
    assert ontology.active_tags(["季度专项", "常设"], ext, date(2026, 7, 1)) == ["常设"]
    assert "tags" not in ontology.Control.__dataclass_fields__


@pytest.fixture()
def db():
    s = SessionLocal()
    yield s
    s.rollback()
    ids = select(KbControl.id).where(KbControl.code.like("EXT.%"))
    s.execute(delete(KbControlCheckpoint).where(KbControlCheckpoint.control_id.in_(ids)))
    s.execute(delete(KbControl).where(KbControl.code.like("EXT.%")))
    s.commit()
    s.close()


def test_hub_append_only(db) -> None:
    [(case, spec)] = [x for x in _cases("control") if "rename" in x[1]]
    cat = {"version": "x0", "controls": copy.deepcopy(spec["controls"])}
    controls.import_catalog(db, cat)
    db.commit()
    cat["controls"][0]["name"] = spec["rename"]
    cat["controls"][0]["checkpoints"][0]["objective"] = "改写后的目标"
    again = controls.import_catalog(db, cat)
    db.commit()
    exp = case["expect"]
    assert again["controls"] == again["checkpoints"] == exp["added"]
    row = db.scalar(select(KbControl).where(KbControl.code == cat["controls"][0]["id"]))
    assert row.name == exp["name"]
    cp = db.scalar(select(KbControlCheckpoint).where(KbControlCheckpoint.control_id == row.id))
    assert cp.objective == spec["controls"][0]["checkpoints"][0]["objective"]


def test_repo_registry_reserves_no_frozen_items() -> None:
    """第 7 条七期冻结：仓库扩展清单不预登记管技营维度、热点与信创复测标签；统一控制域仍为 12 个。"""
    ext = _repo_ext()
    assert "mtm" not in (ext.get("dimensions") or {})
    assert not {"热点", "信创复测"} & set(ext.get("tags") or {})
    assert len(ontology.load().domains) == 12
    assert "威胁" not in controls.VIEW_KINDS
