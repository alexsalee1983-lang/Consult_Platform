"""六期 #2220：知识全景条目详情与热力、映射口径的虚拟样例与评测题校验（总成 v3.5 6.1、6.10，AC-kpano-09）。

只校验内容：yaml 结构、样例与题一一对应、只出现虚拟客户代号、不含术语表禁用旧词、资质用语为 0；
并用现有函数核 expect：doc_code.law_version、条目详情接口（state / reference / citations）、panorama.aggregate。
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from app.core.yamlx import yaml_load
from app.kb import doc_code, ontology
from app.kb import panorama as pn
from app.main import app
from app.project import quality
from tests.conftest import create_user, logged_in_client
from tests.test_f10_acceptance_1837 import _item
from tests.test_kb_feedback import _message, _project
from tests.test_pack_terms import _banned, _hits

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "knowledge/samples/_panorama"
EVAL = ROOT / "knowledge/eval/panorama_detail.yaml"
CUSTOMERS = {"BANK-A", "GRID-B", "MFG-C"}
HEAD_KEYS = {"sample", "client", "product", "check", "spec", "why"}
CHECKS = {"version", "state", "cited", "heat", "mapping"}
CODE_RE = re.compile(r"\b[A-Z]{2,6}-[A-Z]\b")
STATE_KEYS = ("layer", "doc_type", "kind", "source_type", "ref_document", "ref_status", "ref_replaced_by", "ref_code", "auto_review")
TODAY = date(2026, 12, 26)


def _samples() -> dict[str, dict]:
    out = {}
    for p in sorted(DIR.glob("pano-*.md")):
        _, head, body = p.read_text(encoding="utf-8").split("---\n", 2)
        h = yaml_load(head)
        assert set(h) == HEAD_KEYS and h["sample"] == p.stem, p.name
        assert "虚拟" in body and h["check"] in CHECKS and h["client"] in CUSTOMERS, p.name
        out[p.stem] = h
    return out


def _cases(check: str | None = None) -> list[dict]:
    cs = yaml_load(EVAL.read_text(encoding="utf-8"))
    return [c for c in cs if check is None or c["check"] == check]


def test_structure_and_virtual_only() -> None:
    ss, cs = _samples(), _cases()
    assert len(ss) >= 10 and len(cs) >= 10
    assert {h["check"] for h in ss.values()} == CHECKS and {h["client"] for h in ss.values()} == CUSTOMERS
    assert len({c["id"] for c in cs}) == len(cs)
    assert {c["sample"] for c in cs} == set(ss)                            # 样例与题一一对应
    for c in cs:
        assert set(c) == {"id", "check", "sample", "expect", "note"} and c["note"], c["id"]
        assert c["check"] == ss[c["sample"]]["check"], c["id"]
    for f in [*DIR.iterdir(), EVAL]:
        text = f.read_text(encoding="utf-8")
        assert set(CODE_RE.findall(text)) <= CUSTOMERS, f.name
        assert quality.qualification_hits(text) == 0, f.name
    assert not _hits([*DIR.iterdir(), EVAL], _banned())


def test_version_cases() -> None:
    ss = _samples()
    for c in _cases("version"):
        assert doc_code.law_version(ss[c["sample"]]["spec"]["head"]) == c["expect"]["label"], c["id"]


def test_state_and_cited_cases() -> None:
    ss = _samples()
    ids: dict[str, str] = {}
    for c in _cases("state"):
        spec = ss[c["sample"]]["spec"]
        assert set(spec) <= set(STATE_KEYS), c["id"]
        ids[c["id"]], _ = _item(**spec)
    with logged_in_client(app, create_user(("consultant",))) as cl:
        for c in _cases("state"):
            got, x = cl.get(f"/api/kb/items/{ids[c['id']]}").json(), c["expect"]
            assert (got["state"], got["reference"], got["citations"]) == (x["state"], x["reference"], x["citations"]), c["id"]
    for c in _cases("cited"):
        n = ss[c["sample"]]["spec"]["chat_cites"]
        doc, _ = _item(layer="L4", doc_type="SRC", source_type="public", auto_review="platform")
        code, member = _project()
        for _ in range(n):
            _message(code, member, [doc])
        with logged_in_client(app, create_user(("consultant",))) as cl:
            assert cl.get(f"/api/kb/items/{doc}").json()["citations"] == c["expect"]["citations"], c["id"]


def test_heat_and_mapping_cases() -> None:
    ss, onto = _samples(), ontology.load()
    dom = onto.controls["SOC.ORG.01"].domain_key
    for c in _cases("heat"):
        s, x = ss[c["sample"]]["spec"], c["expect"]
        row = pn.Row(doc_id="KB-HEAT-000001", title="虚拟条目", doc_type=s["doc_type"], kind=s["kind"],
                     controls=tuple(s["controls"]), industries=("通用",), jurisdiction="CN", created=date(2026, 6, 1),
                     level="S1", version=1, review_date=None, restricted=False, visible_roles=("consultant",))
        out = pn.aggregate([row], onto, pn.mappings_doc(), today=TODAY)
        cell = next(d for d in out["domains"] if d["key"] == dom)["cells"]
        assert pn.layer_of(s["doc_type"], s["kind"]) == x["layer"] and cell[x["layer"]] == x["cell"], c["id"]
        assert sum(cell.values()) == x["cell"], c["id"]                      # 只落一层，不串层
    for c in _cases("mapping"):
        x, out = c["expect"], pn.aggregate([], onto, pn.mappings_doc(), today=TODAY)
        assert len(out["domains"]) == x["domains"] and out["layers"] == x["layers"], c["id"]
        assert [g["key"] for g in out["coverage"]] == [*x["groups"], "UNMAPPED"], c["id"]   # #2620 末尾“未映射”段
        assert all(0 <= g["rate"] <= 100 for g in out["coverage"]), c["id"]
