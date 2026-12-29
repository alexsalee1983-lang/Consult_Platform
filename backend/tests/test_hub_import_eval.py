"""六期 #2398：中枢导入幂等与 basis 标记（AC-onto-01）、能力视角目录校验与未登记视角拒收（AC-onto-02）虚拟样例与评测题校验。

与既有测试的差异：test_kb_control_hub.py / test_kb_ontology_views.py 用合成 TST/TSO 编号核一次导入，这里按样例逐题核两次导入的
新增条数、再导入改内容不覆盖、方法参考与能力目录 basis=false、视角目录只列两个视角；能力视角按样例自带的虚拟能力项与仓库目录核
未登记字段、英文名称、覆盖缺口。不改业务代码。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import delete, select

from app.core.db import SessionLocal
from app.core.yamlx import yaml_load
from app.kb import controls, ontology
from app.models import KbControl, KbControlCheckpoint, KbControlMapping, KbFramework
from app.project import quality
from tests.test_pack_terms import _banned, _hits

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "knowledge/samples/_hub"
EVAL = ROOT / "knowledge/eval/hub_import.yaml"
CUSTOMERS = {"BANK-A", "GRID-B", "MFG-C"}
HEAD_KEYS = {"sample", "client", "product", "check", "spec", "why"}
CHECKS = {"import", "capability", "view"}


def _samples() -> dict[str, dict]:
    out = {}
    for p in sorted(DIR.glob("hb-*.md")):
        _, head, body = p.read_text(encoding="utf-8").split("---\n", 2)
        h = yaml_load(head)
        assert set(h) == HEAD_KEYS and h["sample"] == p.stem, p.name
        assert "虚拟" in body and h["check"] in CHECKS and h["client"] in CUSTOMERS, p.name
        out[p.stem] = h
    return out


SS = _samples()
CASES = yaml_load(EVAL.read_text(encoding="utf-8"))


def test_cases_and_samples_one_to_one() -> None:
    ids = [c["id"] for c in CASES]
    assert ids == [f"HB-{i:02d}" for i in range(1, len(ids) + 1)]
    assert sorted(c["sample"] for c in CASES) == sorted(SS)
    for c in CASES:
        assert set(c) == {"id", "check", "sample", "expect", "note"} and c["check"] == SS[c["sample"]]["check"], c["id"]
        assert c["note"].startswith("反例") is (not c["expect"]["ok"]), c["id"]
    for k in CHECKS:
        assert {c["expect"]["ok"] for c in CASES if c["check"] == k} == {True, False}, k


def test_issue_points_present() -> None:
    """AC-onto-01 要点：重复导入、再导入改内容、ISO 27001 / CSF 位置 basis=false；AC-onto-02 要点：威胁视角只作反例。"""
    ok = [c for c in CASES if c["expect"]["ok"]]
    assert any("again" in SS[c["sample"]]["spec"] and "kept" in c["expect"] for c in ok)
    basis = next(c["expect"]["basis"] for c in ok if "basis" in c["expect"])
    assert {k for k, (_, b) in basis.items() if not b} >= {"VHBISO", "VHBCSF", "VHBCMM"}
    assert any(b for _, b in basis.values())
    threat = [fw for c in CASES for fw in (SS[c["sample"]]["spec"].get("mappings") or {}).get("frameworks", {}).values()
              if fw.get("view_kind") == "威胁"]
    assert threat and all(not c["expect"]["ok"] for c in CASES
                          if "威胁" in json.dumps(SS[c["sample"]]["spec"], ensure_ascii=False))
    assert "威胁" not in controls.VIEW_KINDS


def test_text_virtual_no_qualification_no_banned() -> None:
    files = [*sorted(DIR.iterdir()), EVAL]
    for f in files:
        text = f.read_text(encoding="utf-8")
        assert quality.qualification_hits(text) == 0, f.name
        assert not any(w in text for w in controls.FORBIDDEN), f.name
    assert not _hits(files, _banned())


# ---- 求值：只调现有导入、视角目录与能力目录校验 ----

@pytest.fixture()
def db():
    s = SessionLocal()
    yield s
    s.rollback()
    ids = select(KbControl.id).where(KbControl.code.like("VHB.%"))
    s.execute(delete(KbControlMapping).where(KbControlMapping.control_id.in_(ids)))
    s.execute(delete(KbControlCheckpoint).where(KbControlCheckpoint.control_id.in_(ids)))
    s.execute(delete(KbControl).where(KbControl.code.like("VHB.%")))
    s.execute(delete(KbFramework).where(KbFramework.code.like("VHB%")))
    s.commit()
    s.close()


def _import(db, spec: dict[str, Any], exp: dict[str, Any]) -> list[str]:
    try:
        first = controls.import_catalog(db, spec["catalog"], spec.get("mappings"))
        db.commit()
        again_in = spec.get("again") or spec
        again = controls.import_catalog(db, again_in["catalog"], again_in.get("mappings"))
        db.commit()
    except controls.ControlDataError as e:
        assert db.scalar(select(KbControl.id).where(KbControl.code.like("VHB.%"))) is None   # 拒收一条不进中枢
        return [str(e)]
    if "first" in exp:
        assert (first, again) == (exp["first"], exp["again"])
    for code, (kind, basis) in (exp.get("basis") or {}).items():
        fw = db.scalar(select(KbFramework).where(KbFramework.code == code))
        assert (fw.view_kind, fw.basis) == (kind, basis), code
    for code, (name, objective) in (exp.get("kept") or {}).items():
        c = db.scalar(select(KbControl).where(KbControl.code == code))
        cps = db.scalars(select(KbControlCheckpoint.objective).where(KbControlCheckpoint.control_id == c.id)).all()
        assert (c.name, list(cps)) == (name, [objective]), code
    if "views" in exp:
        got = {v["kind"]: sorted(f["code"] for f in v["frameworks"] if f["code"].startswith("VHB"))
               for v in controls.view_catalog(db)}
        assert got == exp["views"]
    return []


def _capability(spec: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    onto = ontology.load()
    if spec.get("repo"):
        doc = yaml_load((ROOT / ontology.CAPABILITY_FILE).read_text(encoding="utf-8"))
        drop = spec.get("drop_control")
        if drop:
            doc["nodes"] = [{**n, "mounts": [m for m in n["mounts"] if m["control"] != drop]} for n in doc["nodes"]]
            doc["nodes"] = [n for n in doc["nodes"] if n["mounts"]]
    else:
        doc = {"nodes": spec["caps"]}
    caps = ontology.parse_capabilities(doc, onto, problems)
    for n in caps.values():                     # 同 test_capability_names_company_written_refs_only 口径
        if not n.name or n.name.isascii():
            problems.append(f"能力视角 {n.id}：名称须为公司自写中文")
        if len(n.ref) > 40:
            problems.append(f"能力视角 {n.id}：ref 只收编号")
    if spec.get("repo"):                        # 同 test_capability_covers_every_soc_ire_control 口径
        covered = {m.control for n in caps.values() for m in n.mounts}
        need = {c.id for c in onto.controls.values() if c.product in ("SOC", "IRE")}
        problems += [f"能力视角未覆盖 {c}" for c in sorted(need - covered)]
    return problems


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"])
def test_case(case: dict, db) -> None:
    spec, exp = SS[case["sample"]]["spec"], case["expect"]
    problems = _capability(spec) if case["check"] == "capability" else _import(db, spec, exp)
    joined = "\n".join(problems)
    assert (not problems) is exp["ok"], joined
    if "msg" in exp:
        assert exp["msg"] in joined, joined
