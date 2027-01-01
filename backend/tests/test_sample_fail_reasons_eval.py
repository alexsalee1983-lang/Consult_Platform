"""六期 #2472（支撑 #2347）：依据原文 Agent 抽检不通过原因分类回归题校验。

只调本地函数 agent_sample._clean 与 defect_estimate.reasons，造内存对象，不连库、不调网络与模型。
#2507：stage: draft 的起草端题喂虚拟原件行给 sources 切条函数（机械切分，不调模型）；pending 题现状必不符合预期。
原因编码以代码为准：agent_sample.CHECKS 五项 + defect_estimate.HUMAN / UNCLASSIFIED。
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from app.core.yamlx import yaml_load
import pytest

from app.kb import agent_sample, defect_estimate, sources
from app.models import KbReview, KbVersion
from app.project import quality
from app.services import guard
from tests.test_pack_terms import _banned, _hits

ROOT = Path(__file__).resolve().parents[2]
EVAL = ROOT / "knowledge/eval/sample_fail_reasons.yaml"
EXTRA = {"HUMAN": defect_estimate.HUMAN, "UNCLASSIFIED": defect_estimate.UNCLASSIFIED}
CODES = {**{k: agent_sample.CHECKS[k] for k in agent_sample.CHECKS}, **EXTRA}


def _all() -> list[dict]:
    return yaml_load(EVAL.read_text(encoding="utf-8"))


def _cases() -> list[dict]:
    return [c for c in _all() if c.get("stage") != "draft"]


def _drafts() -> list[dict]:
    return [c for c in _all() if c.get("stage") == "draft"]


def _agent_output(a: dict) -> dict:
    fail = a.get("fail") or {}
    checks = {k: {"pass": k not in fail, "reason": fail.get(k, "通过")} for k in agent_sample.CHECKS}
    return {"checks": checks, "verdict": a["verdict"], "problem": a.get("problem", "")}


def _version(case: dict) -> tuple[KbVersion, str, str]:
    """按题造版本：人工抽检题不挂 Agent 记录；Agent 题按规整后的结论挂一条抽检记录（failed→reject）。"""
    v = KbVersion(sample_state="failed")
    if case.get("human"):
        return v, "failed", ""
    verdict, checks, problem = agent_sample._clean(_agent_output(case["agent"]))
    if verdict == "failed":
        v.reviews.append(KbReview(reviewer=agent_sample.REVIEWER, review_role=agent_sample.ROLE, decision="reject",
                                  comment=problem, findings={"checks": checks, "problem": problem}))
    return v, verdict, problem


def test_structure_and_per_reason_counts():
    assert len({c["id"] for c in _all()}) == len(_all())
    cases = _cases()
    for c in cases:
        assert set(c["expect"]["reasons"]) <= set(CODES), c["id"]
        assert c["clause"]["doc"].startswith("虚拟"), c["id"]
    single = Counter(c["expect"]["reasons"][0] for c in cases if len(c["expect"]["reasons"]) == 1)
    for k in agent_sample.CHECKS:                          # 五个核对项每类 2～3 题
        assert 2 <= single[k] <= 3, k
    assert single["HUMAN"] >= 1 and single["UNCLASSIFIED"] >= 1


def test_expect_matches_functions():
    for c in _cases():
        v, verdict, problem = _version(c)
        e = c["expect"]
        assert verdict == e["verdict"], c["id"]
        got = defect_estimate.reasons(v) if verdict == "failed" else []
        assert got == [CODES[r] for r in e["reasons"]], c["id"]
        if "contains" in e:
            assert e["contains"] in problem, c["id"]


def test_virtual_clean_no_confidential():
    text = EVAL.read_text(encoding="utf-8")
    assert not _hits([EVAL], _banned())
    assert quality.qualification_hits(text) == 0
    assert not guard.check(text).blocked
    assert not re.findall(r"\b[A-Z]{2,6}-[A-Z]\b", text)          # 不写客户代号以外的编号


def _draft_got(c: dict) -> dict:
    fn, lines = c["fn"], c["lines"]
    if fn == "split_law":
        return {"pieces": [f"{p.clause}|{p.text}" for p in sources.split_law(sources._body(lines))]}
    if fn == "split_long":
        return {"parts": sources.split_long(lines[0], c["size"])}
    if fn == "join":
        return {"text": sources._join(lines)}
    if fn == "running":     # #2527 D6：每项是一页 PDF 的文字
        pdf = sources.parse.ParsedDoc(kind="pdf", sections=[sources.parse.Section(f"第 {i} 页", t)
                                                             for i, t in enumerate(lines, 1)])
        return {"lines": sources._lines(pdf)}
    if fn == "cut_tail":    # #2527 D4
        return {"truncated": sum(sources.cut_tail(ln) for ln in lines)}
    if fn == "page_no":
        return {"text": sources._PAGE_NO.sub("", lines[0])}
    if fn == "guard":
        return {"blocked": any(guard.check(ln).blocked for ln in lines)}
    if fn == "status":
        return {"current": any(sources.STATUS.get(ln) == "current" for ln in lines)}
    raise AssertionError(f"未知 fn：{fn}")


def test_draft_side_cases():
    drafts = _drafts()
    reasons = {r for c in drafts for r in c["reason"].split("+")}
    assert set(agent_sample.CHECKS) | {"UNCLASSIFIED"} <= reasons      # 五项 + 未归类各至少一道起草端题
    for c in drafts:
        assert c["reason"].split("+")[0] in CODES, c["id"]
        got = _draft_got(c)
        if c.get("pending"):
            assert got != c["expect"], f"{c['id']} 已符合预期：{c['pending']} 已落地，去掉 pending"
        else:
            assert got == c["expect"], c["id"]


@pytest.mark.parametrize("cid", ["SD-S2"])
def test_pending_gap_is_documented(cid: str):
    doc = (ROOT / "docs/抽检不通过原因回流起草端.md").read_text(encoding="utf-8")
    assert cid in doc
