"""六期 #2421：产品页（总成 v3.5 6.6 AC-kprod）与起草依据齐（附录 F.10 AC-draft-basis）虚拟样例与评测题校验。

产品页评测题（knowledge/eval/kprod_rules.yaml）在这里逐题调现有函数 product_page._slots、_sample、pending_candidates；
起草依据齐的判定在前端纯函数 draftBasis.js / gate0.fillLink，评测题（knowledge/eval/draft_basis.yaml）由
frontend/src/components/draftBasisEval.test.jsx 跑，这里只校验两套题与样例一一对应、只用虚拟客户、不出资质结论类用语与禁用旧词。
不改业务代码、不调模型。
"""
from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from app.core.db import SessionLocal
from app.core.yamlx import yaml_load
from app.kb import controls, ontology, product_page
from app.project import quality
from app.services import owner_gate
from tests.test_pack_terms import _banned, _hits

ROOT = Path(__file__).resolve().parents[2]
CUSTOMERS = {"BANK-A", "GRID-B", "MFG-C"}
HEAD_KEYS = {"sample", "client", "product", "check", "spec", "why"}
SETS = {  # 目录、评测题、编号前缀、check 种类
    "kprod": (ROOT / "knowledge/samples/_kprod", ROOT / "knowledge/eval/kprod_rules.yaml", "KP", {"slots", "sample", "candidate"}),
    "draftbasis": (ROOT / "knowledge/samples/_draftbasis", ROOT / "knowledge/eval/draft_basis.yaml", "DB", {"basis"}),
}


def _samples(d: Path, checks: set[str]) -> dict[str, dict]:
    out = {}
    for p in sorted(d.glob("*.md")):
        if p.name == "README.md":
            continue
        _, head, body = p.read_text(encoding="utf-8").split("---\n", 2)
        h = yaml_load(head)
        assert set(h) == HEAD_KEYS and h["sample"] == p.stem, p.name
        assert "虚拟" in body and h["check"] in checks and h["client"] in CUSTOMERS, p.name
        out[p.stem] = h
    return out


@pytest.mark.parametrize("name", sorted(SETS))
def test_cases_and_samples_one_to_one(name: str) -> None:
    d, ev, prefix, checks = SETS[name]
    ss, cases = _samples(d, checks), yaml_load(ev.read_text(encoding="utf-8"))
    ids = [c["id"] for c in cases]
    assert ids == [f"{prefix}-{i:02d}" for i in range(1, len(ids) + 1)]
    assert sorted(c["sample"] for c in cases) == sorted(ss)
    for c in cases:
        assert set(c) == {"id", "check", "sample", "expect", "note"} and c["check"] == ss[c["sample"]]["check"], c["id"]
    for k in checks:                                             # 每类至少一条正例、一条反例
        assert any(c["note"].startswith("反例") for c in cases if c["check"] == k), k
        assert any(not c["note"].startswith("反例") for c in cases if c["check"] == k), k


def test_draft_basis_both_outcomes_and_all_roles() -> None:
    """依据齐评测题：放行与拦截都有；拦截题覆盖顾问、知识专家、知识管理员三种去向。"""
    cases = yaml_load(SETS["draftbasis"][1].read_text(encoding="utf-8"))
    ss = _samples(SETS["draftbasis"][0], SETS["draftbasis"][3])
    blocked = [c for c in cases if not c["expect"]["ok"]]
    assert blocked and len(blocked) < len(cases)
    assert all(set(c["expect"]) == {"ok", "missing", "tip", "to"} for c in blocked)
    roles = {r for c in blocked for r in ss[c["sample"]]["spec"]["roles"]}
    assert {"consultant", "knowledge_expert", "knowledge_admin"} <= roles


def test_text_virtual_no_qualification_no_banned() -> None:
    files = [f for d, ev, _, _ in SETS.values() for f in (*sorted(d.iterdir()), ev)]
    for f in files:
        text = f.read_text(encoding="utf-8")
        assert quality.qualification_hits(text) == 0, f.name
        assert not any(w in text for w in controls.FORBIDDEN), f.name
    assert not _hits(files, _banned())


KPROD = _samples(SETS["kprod"][0], SETS["kprod"][3])
KPROD_CASES = yaml_load(SETS["kprod"][1].read_text(encoding="utf-8"))


def _view(spec: dict) -> ontology.View:
    return ontology.View(product="SOC", controls=tuple(
        ontology.Selected(id=c["id"], required=True, weight=1.0, checkpoints=tuple(c["checkpoints"]), tools=(), practice=False)
        for c in spec["controls"]))


@pytest.mark.parametrize("case", KPROD_CASES, ids=[c["id"] for c in KPROD_CASES])
def test_kprod_case(case: dict) -> None:
    spec, exp = KPROD[case["sample"]]["spec"], case["expect"]
    if case["check"] == "slots":
        slots = product_page._slots(_view(spec), spec["raw"], spec["have"])
        assert [s["status"] for s in slots] == exp["status"]
        assert [s["questions"] for s in slots] == exp["questions"]
        assert [s["objective"] for s in slots] == exp["objective"]
        assert (sum(1 for s in slots if s["questions"]), len(slots)) == (exp["covered"], exp["total"])
    elif case["check"] == "sample":
        got = product_page._sample(spec["file"], spec["pack"])
        assert {k: got[k] for k in exp} == exp and set(got) == {"key", "title", "source", "purpose"}
        assert not any(w in str(v) for v in got.values() for w in ("None", "undefined", "NaN", "null"))
    else:                                                          # 同一会话内造待审卡、计数后回滚，不留数据
        with SessionLocal() as db:
            before = product_page.pending_candidates(db, spec["code"])
            for t in spec["targets"]:
                owner_gate.propose_template(db, "test", uuid.uuid4().hex[:16], {
                    "target": t, "trigger": "依据变了", "kind": "题库", "draft": "虚拟草稿", "basis": [], "agent": ""})
            db.flush()
            got = product_page.pending_candidates(db, spec["code"]) - before
            db.rollback()
        assert got == exp["count"]
