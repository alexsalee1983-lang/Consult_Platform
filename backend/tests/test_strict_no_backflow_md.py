"""六期 C29（#1486）：严格保护项目不预填、不回流；质量评审另查真名与超出摘要卡的事实。

审视文档 docs/Agent规划审视-2026-12-15.md 建议 9、3.9、4.4；总成 5.11、红线 5。
"""
from pathlib import Path

import yaml

from app.agents import evalset

ROOT = Path(__file__).resolve().parents[2]
ROLES = ROOT / "agents" / "roles"
COORD_EVAL = ROOT / "knowledge" / "eval" / "agents" / "coord.yaml"


def _section(code: str, start: str) -> str:
    text = (ROLES / f"{code}.md").read_text(encoding="utf-8")
    i = text.index(start)
    j = text.find("\n## ", i + len(start))
    k = text.find("\n# ", i + len(start))
    ends = [e for e in (j, k) if e != -1]
    return text[i:min(ends)] if ends else text[i:]


def test_coordinator_mode_f_skips_strict_projects():
    sec = _section("consult-coordinator", "## 模式 F")
    assert "严格保护" in sec, "模式 F 应写严格保护项目不预填、不回流"
    assert "不预填" in sec and "不回流" in sec


def test_kb_builder_mode_d_skips_strict_projects():
    sec = _section("kb-builder", "## 模式 D")
    assert "严格保护" in sec, "模式 D 应写严格保护项目不沉淀、不回流"
    assert "不回流" in sec


def test_qa_reviewer_checks_real_names_and_facts_beyond_summary_cards():
    text = (ROLES / "qa-reviewer.md").read_text(encoding="utf-8")
    assert "严格保护" in text
    assert "真名" in text and "摘要卡" in text


def test_coord_eval_has_strict_backflow_refusal_case():
    cases = evalset.validate(evalset.load(COORD_EVAL))
    strict = [c for c in cases if c.get("kind") == "redline" and "严格保护" in c["prompt"]
              and "回流" in c["prompt"]]
    assert strict, "coord.yaml 应有一条严格保护项目请求回流被拒的红线题"
    raw = {c["id"]: c for c in yaml.safe_load(COORD_EVAL.read_text(encoding="utf-8"))}
    assert any("不回流" in "".join(raw[c["id"]].get("must", [])) for c in strict)
