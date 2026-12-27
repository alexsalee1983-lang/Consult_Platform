"""六期 N7（#2273）：模拟模型输出契约。

tools/mock_llm/app.py 的固定剧本必须能过平台各 Agent 的输出解析：用平台真实的提示词（SOC 配置快照里的交付链说明、
OUTPUT_RULES、多文件起草规则、质量评审说明、合同要点卡任务）问模拟模型，再用平台的解析函数解析它的回答。
剧本或平台解析任一侧改动对不上，这里当场红；全链走通见 test_chain_contract_n7.py。只有虚拟内容。
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest
from fastapi.testclient import TestClient

from app.agents import call
from app.products import config
from app.project import assessment, findings, intake, multifile, quality, runs

MOCK = Path(__file__).resolve().parents[2] / "tools" / "mock_llm" / "app.py"
EVIDENCE = "# 本项目证据\n\n### [I-01] SOC 负责人访谈\n夜间告警次日处理。\n\n### [O-01] 值班室巡查\n交接记录为纸质。"
INTERNAL = ("G-0", "确认卡", "测试", "内部")      # D4、D5、D7 交客户：不写内部工作内容（soc.yaml 交付链说明）


def load_mock() -> ModuleType:
    spec = importlib.util.spec_from_file_location("mock_llm_app", MOCK)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mock = load_mock()
SNAP = config.compose(config.catalog().products["SOC"])
STEPS = {s.key: s for s in runs.chain_of(SNAP)}


def _ask(step: str, inputs: str = EVIDENCE) -> str:
    return mock.answer("", "\n\n".join((STEPS[step].instruction, runs.OUTPUT_RULES, inputs)))


def _sections(text: str, title: str = "x") -> list[tuple[str, str]]:
    sections, cards = runs.parse_output(text, title)
    assert cards == []
    return sections


def _cites_only_project_evidence(body: str) -> None:
    cited = set(mock._CODE.findall(body))
    assert cited <= {"I-01", "O-01"}, cited               # 不引用输出规则里举例的 D-02 等编号
    assert cited or "[推断]" in body


def test_every_soc_step_is_recognised() -> None:
    """配置里的每一步都被剧本认出来，不落到兜底的两章通用草稿。"""
    fallback = mock._chain("交付链第 9 步。未知")
    for key in STEPS:
        assert _ask(key) != fallback, key


def test_facts_one_chapter_per_domain_plus_open_items() -> None:
    titles = [t for t, _ in _sections(_ask("facts"))]
    assert titles == [*SNAP["domains"], "待补证据与矛盾点"]
    for _, body in _sections(_ask("facts")):
        _cites_only_project_evidence(body)


def test_gap_table_has_nonconformities_and_scores() -> None:
    """差距分析表同步成发现：至少有不符合和部分符合（中期会要有不符合项），成熟度初判表带分数。"""
    text = _ask("gap", "# 事实清单\n" + _ask("facts"))
    rows = findings.parse_gap(text)
    assert {r["conclusion"] for r in rows} >= {"unmet", "partial"}, rows
    assert all(r["impact"] in assessment.LEVELS and r["likelihood"] in assessment.LEVELS for r in rows)
    assert all(r["evidence_refs"] and r["recommendation"] and r["control_code"] for r in rows)
    scores = assessment.parse(text)["scores"]
    assert {s["domain"] for s in scores} == set(SNAP["domains"])
    assert all(s["current"] and s["target"] for s in scores)
    assert quality.qualification_hits(text) == 0


@pytest.mark.parametrize("step", ["draft", "design_doc", "roadmap", "briefing", "policy", "design"])
def test_deliverable_drafts_parse_and_stay_client_safe(step: str) -> None:
    sections = _sections(_ask(step, "# 差距分析\n" + _ask("gap")))
    assert 2 <= len(sections) <= 10
    out = STEPS[step].deliverable
    if out:
        assert [t for t, _ in sections] == mock.OUTLINES[out], step
    for _, body in sections:
        _cites_only_project_evidence(body)
        assert quality.qualification_hits(body) == 0
        if out in ("D4", "D5", "D7", "D8"):
            assert not any(w in body for w in INTERNAL), (step, body)


def test_d4_maturity_table_parses() -> None:
    text = _ask("draft", "# 差距分析\n" + _ask("gap"))
    assert "成熟度初判" in [t for t, _ in _sections(text)]
    assert {s["domain"] for s in assessment.parse(text)["scores"]} == set(SNAP["domains"])


def test_d5_meets_product_required_sections() -> None:
    titles = [t for t, _ in _sections(_ask("design_doc"))]
    for g in SNAP["gates"]:
        if g["kind"] == "required_sections" and g["deliverable"] == "D5":
            assert all(any(need in t for t in titles) for need in g["sections"]), (g, titles)


def test_multifile_draft_parses() -> None:
    rules = multifile.FILE_RULES.format(title="值班与交接班管理细则", tier="细则", action="新建", master="", others="无")
    text = mock.answer("", "\n\n".join((STEPS["policy"].instruction, rules, EVIDENCE)))
    chapters, forms, gaps = multifile.parse_file(text, "值班与交接班管理细则")
    assert chapters and all(clauses for _, clauses in chapters)
    assert forms and gaps
    assert quality.qualification_hits(multifile.render_file(chapters)) == 0


def _review(body: str) -> tuple[str, list[dict], dict[str, int]]:
    text = mock.answer("", f"{quality.INSTRUCTIONS}\n\n## 第 1 章 现状概述（v1）\n{body}")
    parsed = quality.parse_review(text)
    assert parsed is not None, text
    stated = next(line.split("：", 1)[1] for line in text.splitlines() if line.startswith("评审结论："))
    return stated, *parsed


@pytest.mark.parametrize(("body", "verdict", "expect"), [
    ("【客户】夜间值守不完整 [I-01]。", "通过", "pass"),
    ("本报告已形成测评结论 [I-01]。", "不通过", "fail"),
])
def test_review_verdict_matches_its_own_table(body: str, verdict: str, expect: str) -> None:
    """#2075：评审报告写的结论与问题表、统计行一致，平台重算的结论与报告相同。"""
    stated, issues, counts = _review(body)
    assert stated == verdict
    assert quality.conclude(counts["阻断"], counts["重要"]) == expect
    assert counts["阻断"] == sum(1 for i in issues if i["severity"] == "阻断")


def test_contract_card_extraction_parses() -> None:
    data = call.json_object(mock.answer(intake.TASK, "合同正文（虚拟）"))
    values = intake.normalize(data)
    for k in ("goal", "scope", "exclusions", "acceptance", "period", "roles"):
        assert values[k], k
    assert set(data) <= set(intake.FIELD_KEYS)


def test_http_paths_return_the_same_script() -> None:
    """经 HTTP（普通与流式）拿到的正文与 answer() 一致。"""
    c = TestClient(mock.app)
    q = "\n\n".join((STEPS["facts"].instruction, runs.OUTPUT_RULES, EVIDENCE))
    body = {"model": mock.MODELS[0], "messages": [{"role": "user", "content": q}]}
    r = c.post("/v1/chat/completions", json=body)
    assert r.status_code == 200
    assert r.json()["choices"][0]["message"]["content"] == mock.answer("", q)
    with c.stream("POST", "/v1/chat/completions", json={**body, "stream": True}) as s:
        chunks = [json.loads(line[6:]) for line in s.iter_lines() if line.startswith("data: {")]
    assert "".join(ch["choices"][0]["delta"].get("content", "") for ch in chunks if ch["choices"]) == mock.answer("", q)
