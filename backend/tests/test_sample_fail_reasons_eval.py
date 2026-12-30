"""六期 #2472（支撑 #2347）：依据原文 Agent 抽检不通过原因分类回归题校验。

只调本地函数 agent_sample._clean 与 defect_estimate.reasons，造内存对象，不连库、不调网络与模型。
原因编码以代码为准：agent_sample.CHECKS 五项 + defect_estimate.HUMAN / UNCLASSIFIED。
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from app.core.yamlx import yaml_load
from app.kb import agent_sample, defect_estimate
from app.models import KbReview, KbVersion
from app.project import quality
from app.services import guard
from tests.test_pack_terms import _banned, _hits

ROOT = Path(__file__).resolve().parents[2]
EVAL = ROOT / "knowledge/eval/sample_fail_reasons.yaml"
EXTRA = {"HUMAN": defect_estimate.HUMAN, "UNCLASSIFIED": defect_estimate.UNCLASSIFIED}
CODES = {**{k: agent_sample.CHECKS[k] for k in agent_sample.CHECKS}, **EXTRA}


def _cases() -> list[dict]:
    return yaml_load(EVAL.read_text(encoding="utf-8"))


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
    cases = _cases()
    assert len({c["id"] for c in cases}) == len(cases)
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
