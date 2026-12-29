"""六期 #2402：对账一致性（总成 v3.5 6.9，AC-kpano-12、AC-health-11、AC-kfeed-09）虚拟样例与评测题校验。

与既有测试的差异：test_f10_acceptance_1835.py 用仓库真实配置核 AC-health-11、test_f10_acceptance_1869.py 只核“现在最缺”≤3，
KbPanorama.test.jsx 用前端桩核 AC-kpano-12 的环。这里用虚拟槽位与条目跑 reconcile() 逐题核精确计数：本域章节计数只看落在本域的槽位、
灰格、找不到降勉强；热力图格 = 格子抽屉 = 缺口三处四态四类一致；“现在最缺”排除投料不能补与已关闭、按紧迫度再按项目数取前 3。不改业务代码。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import delete

from app.core.db import SessionLocal
from app.core.yamlx import yaml_load
from app.kb import controls, intake
from app.kb import reconcile as rc
from app.models import KbGap
from app.project import quality
from tests.test_pack_terms import _banned, _hits

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "knowledge/samples/_recon"
EVAL = ROOT / "knowledge/eval/recon_align.yaml"
CUSTOMERS = {"BANK-A", "GRID-B", "MFG-C"}
HEAD_KEYS = {"sample", "client", "product", "check", "spec", "why"}
CHECKS = {"ring", "cell", "wanted"}
FOUR_STATES = {"writable", "weak", "blocked", "undefined"}
PAGE_REASONS = {"missing", "stale", "untrusted", "unfound"}


def _samples() -> dict[str, dict]:
    out = {}
    for p in sorted(DIR.glob("rc-*.md")):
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
    assert ids == [f"RC-{i:02d}" for i in range(1, len(ids) + 1)]
    assert sorted(c["sample"] for c in CASES) == sorted(SS)
    for c in CASES:
        assert set(c) == {"id", "check", "sample", "expect", "note"} and c["check"] == SS[c["sample"]]["check"], c["id"]
    for k in CHECKS:                                             # 每类至少一条反例 / 陷阱
        assert any(c["note"].startswith("反例") for c in CASES if c["check"] == k), k
        assert any(not c["note"].startswith("反例") for c in CASES if c["check"] == k), k


def test_text_virtual_no_qualification_no_banned() -> None:
    files = [*sorted(DIR.iterdir()), EVAL]
    for f in files:
        text = f.read_text(encoding="utf-8")
        assert quality.qualification_hits(text) == 0, f.name
        assert not any(w in text for w in controls.FORBIDDEN), f.name
    assert not _hits(files, _banned())


# ---- 求值：只调现有对账与缺口函数 ----

def _dom(cp: str) -> str:
    return cp.split(".")[1]


def _recon(spec: dict[str, Any]) -> dict[str, Any]:
    d = rc.Demand("SOC")
    for ch in spec["chapters"]:
        d.all_chapters.add(ch["ch"])
        d.titles[ch["ch"]] = "虚拟章"
        d.chapters[ch["ch"]] = [dict(s) for s in ch["slots"]]
    supply = [rc.Supply(id=s["id"], controls=tuple(s["controls"]), doc_type=s["doc_type"], grade=s["grade"],
                        state=s["state"]) for s in spec["supply"]]
    nf = frozenset(rc.slot_key("SOC", x) for x in spec.get("notfound") or [])
    return rc.reconcile(d, supply, "银行", "CN", lambda *a: [], {}, rc.load_rules(), _dom, nf)


def _heat(r: dict[str, Any], dom: str) -> dict[str, Any]:
    """同 overview() 的热力图格形状：本域没有槽位给灰格。"""
    c = r["cells"].get(dom)
    if c is None:
        return {"status": "grey"}
    return {"status": c["status"], "chapters": {k: c["chapters"].get(k, 0) for k in rc.CHAPTER[:3]},
            "reasons": {k: c["reasons"][k] for k in rc.REASONS if c["reasons"].get(k)}}


def _drawer(r: dict[str, Any], dom: str) -> dict[str, Any]:
    """同 cell() 组 contexts 再交 _page_cell()。"""
    chs = []
    for ch in r["chapter_list"]:
        slots = [s for s in ch["slots"] if _dom(s["checkpoint"]) == dom]
        if slots:
            chs.append({"chapter": ch["chapter"], "title": ch["title"], "status": ch["status"],
                        "slots": [rc._explain(s) for s in slots]})
    return rc._page_cell([{"industry": "银行", "jurisdiction": "CN", "chapters": chs}])


def _ring(case: dict, spec: dict, exp: dict) -> None:
    dom = spec["domain"]
    r = _recon(spec)
    h = _heat(r, dom)
    counts = rc._chapter_counts(h)
    counts.pop("reasons", None)
    assert counts == exp["counts"]
    assert rc._domain_rate(h) == exp["rate"]
    mine = [s for ch in r["chapter_list"] for s in ch["slots"] if _dom(s["checkpoint"]) == dom]
    assert rc.states_by_control(mine) == exp["controls"]
    # 同一对账：逐章只看本域槽位重数一遍，与热力图格计数相同（领域页环与健康总览本域取同一份）
    again = {k: 0 for k in rc.CHAPTER[:3]}
    for ch in r["chapter_list"]:
        rs = [s for s in ch["slots"] if _dom(s["checkpoint"]) == dom]
        if rs:
            again[rc.chapter_status(rs)] += 1
    if "undefined" not in counts:
        assert again == counts
    if "reasons" in exp:
        assert rc._chapter_counts(h)["reasons"] == exp["reasons"]
    for ch, st in (exp.get("whole") or {}).items():
        assert next(c["status"] for c in r["chapter_list"] if c["chapter"] == ch) == st


def _cell(case: dict, spec: dict, exp: dict) -> None:
    dom = spec["domain"]
    r = _recon(spec)
    h = _heat(r, dom)
    heat = rc.PAGE_STATE[h["status"]]
    d = _drawer(r, dom)
    assert {heat, d["state"]} <= FOUR_STATES
    assert set(d["reasons"]) <= PAGE_REASONS
    gaps, _ = rc.collect_gaps([("SOC", r, True)], {}, rc.load_rules())
    mine = {s["slot"] for ch in r["chapter_list"] for s in ch["slots"] if _dom(s["checkpoint"]) == dom}
    got = {}
    for g in gaps:                                               # 缺口与补齐里本格（本域槽位）的缺口
        st = rc.gap_status(g)
        assert set(st["reasons"]) <= set(rc.REASONS)
        if g["key"].rsplit(":", 1)[1] in mine:
            got[g["key"].rsplit(":", 1)[1]] = [st["status_label"], st["reason_label"], st["endorse_pending"]]
    assert heat == exp["heat"]
    assert got == exp["gaps"]
    if heat in ("weak", "blocked"):                              # 缺口与补齐的状态与热力图格同档（本域只有一章时逐条相同）
        assert {v[0] for v in got.values()} == {rc.LABEL[heat]}
    assert d["state"] == exp["drawer"] == heat, (d["state"], heat)
    assert d["reasons"] == exp["reasons"]
    by = {s["title"]: s for s in d["slots"]}
    for sid, why in exp["slots"].items():
        assert (by[sid]["state"] if why == "ok" else by[sid]["reason"]) == why, sid


def _wanted(case: dict, spec: dict, exp: dict) -> None:
    with SessionLocal() as db:
        db.execute(delete(KbGap))
        db.add_all([KbGap(gap_key=g["key"], need=g["need"], status=g["status"], score=g["score"], demand=g["demand"])
                    for g in spec["gaps"]])
        db.flush()
        out = intake.wanted(db)
        db.rollback()
    assert len(out) <= intake.WANTED_MAX == 3
    assert [x["key"] for x in out] == exp["keys"]
    assert all(x["need"] in intake.WANTED_NEEDS for x in out)


RUN = {"ring": _ring, "cell": _cell, "wanted": _wanted}


def _params() -> list[Any]:
    out = []
    for c in CASES:
        gap = c["expect"].get("known_gap")
        marks = [pytest.mark.xfail(strict=True, reason=f"已登记缺陷 {gap}")] if gap else []
        out.append(pytest.param(c, id=c["id"], marks=marks))
    return out


@pytest.mark.parametrize("case", _params())
def test_case(case: dict) -> None:
    RUN[case["check"]](case, SS[case["sample"]]["spec"], case["expect"])
