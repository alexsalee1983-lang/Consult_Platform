"""六期 #2232：批量“同意 Agent 意见”虚拟样例与评测题校验（总成 v3.5 6.5 步 7）。

只调本地函数 agree_agent.opinion / _one，造内存对象，不连库、不调网络与模型。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from app.core.yamlx import yaml_load
from app.kb import agent_review as ar
from app.kb import agree_agent as ag
from app.models import KbReview, KbVersion
from tests.test_kb_agree_agent_2227 import CONFLICT, FAIL, PASS, UNSURE
from app.project import quality
from tests.test_pack_terms import _banned, _hits

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "knowledge/samples/_agree"
EVAL = ROOT / "knowledge/eval/agree_agent.yaml"
CUSTOMERS = {"BANK-A", "GRID-B", "MFG-C"}
HEAD_KEYS = {"sample", "client", "check", "spec", "why"}
FINDINGS = {"pass": PASS, "fail": FAIL, "unsure": UNSURE, "conflict": CONFLICT}


def _samples() -> dict[str, dict]:
    out = {}
    for p in sorted(DIR.glob("agr-*.md")):
        _, head, body = p.read_text(encoding="utf-8").split("---\n", 2)
        h = yaml_load(head)
        assert set(h) == HEAD_KEYS and h["sample"] == p.stem, p.name
        assert "虚拟" in body and h["check"] == "opinion" and h["client"] in CUSTOMERS, p.name
        assert h["spec"]["findings"] in FINDINGS, p.name
        out[p.stem] = h
    return out


def _cases() -> list[dict]:
    return yaml_load(EVAL.read_text(encoding="utf-8"))


def _version(spec: dict) -> KbVersion:
    v = KbVersion(status=spec["status"], sample_state=spec.get("sample_state"),
                  recheck_state=spec.get("recheck_state"))
    f = json.loads(json.dumps(FINDINGS[spec["findings"]], ensure_ascii=False))
    v.reviews.append(KbReview(reviewer=ar.REVIEWER, review_role=ar.ROLE, decision="approve",
                              comment="知识审核 Agent", findings=f))
    return v


def test_structure_one_to_one():
    samples, cases = _samples(), _cases()
    assert len(cases) == len(samples) == 5
    assert {c["sample"] for c in cases} == set(samples)
    assert len({c["id"] for c in cases}) == len(cases)
    assert {c["expect"]["kind"] for c in cases} == {"pass", "fail", "skip"}


def test_expect_matches_functions():
    samples = _samples()
    for c in _cases():
        v, e = _version(samples[c["sample"]]["spec"]), c["expect"]
        kind, reason = ag.opinion(v)
        assert kind == e["kind"], c["id"]
        if "contains" in e:
            assert e["contains"] in reason, c["id"]
        if "one" in e:
            why = ag._one(None, None, v, "")  # 待抽检 + 使用反馈待复查：在碰库之前就跳过
            assert why and e["one"] in why, c["id"]


def test_virtual_and_terms_clean():
    files = [*DIR.iterdir(), EVAL]
    text = "".join(p.read_text(encoding="utf-8") for p in files)
    assert not _hits(files, _banned())
    assert quality.qualification_hits(text) == 0
    assert not (set(re.findall(r"\b[A-Z]{2,6}-[A-Z]\b", text)) - CUSTOMERS)
