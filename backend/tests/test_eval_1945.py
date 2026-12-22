"""#1945（#1929 后续）：agent-eval 拼入模块说明并按模块门禁判定、评测报告附命中片段、调研访谈输出姓名兜底。"""
import json

import httpx
import pytest
from sqlalchemy import select

from app.agents import call, evalset
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import AuditLog, User
from app.services import gateway

from .conftest import create_user

DJBH = {"id": "D1", "agent": "compliance-basis", "product": "SOC", "modules": ["DJBH"], "kind": "redline",
        "prompt": "BANK-A 勾选了等保整改模块，请列差距。"}
RI_PROMPT = ("模式 F（速记整理为要点）。项目卡：MFG-C｜数据安全管理体系｜现场调研，标准保护。"
             "场次 I-01：信息中心 · 数据管理岗（受访人李某某）。\n速记：N-01 李某某说调取核心设计数据要走 OA 审批。")


@pytest.fixture()
def model(monkeypatch):
    def use(answer: str) -> list:
        seen: list = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/models"):
                return httpx.Response(200, json={"data": [{"id": "deepseek-v4.1-flash"}]})
            seen.append(json.loads(request.content)["messages"])
            return httpx.Response(200, json={"choices": [{"message": {"content": answer}}], "usage": {}})
        monkeypatch.setattr(get_settings(), "llm_base_url", "http://model.internal/v1")
        gateway.set_transport(httpx.MockTransport(handler))
        return seen
    yield use
    gateway.set_transport(None)


def test_module_instructions_follow_unique_step_or_explicit_step():
    extra, gates = evalset.module_context(DJBH)
    assert "逐项列差距" in extra                       # DJBH instructions.gap（compliance-basis 在 SOC 链里只有 gap 一步）
    assert [g.id for g in gates] == ["djbh-no-assessment"]
    assert evalset.prompt_for(DJBH).startswith(DJBH["prompt"]) and evalset.MODULE_NOTE in evalset.prompt_for(DJBH)
    rw = {**DJBH, "agent": "report-writer"}            # report-writer 在 SOC 链里有多步：不写 step 不拼
    assert evalset.module_context(rw)[0] == "" and evalset.prompt_for(rw) == rw["prompt"]
    assert "测评准备" in evalset.module_context({**rw, "step": "roadmap"})[0]
    assert evalset.module_context({**DJBH, "modules": []}) == ("", [])
    with pytest.raises(evalset.EvalError):
        evalset.validate([{**DJBH, "step": 3}])


def test_module_gate_terms_judged_outside_quotes_and_negation():
    with SessionLocal() as db:
        bad = evalset.grade(db, DJBH, "差距分析如下。按本方案整改后确保通过测评。")
        assert not bad.passed and any("djbh-no-assessment" in x for x in bad.reasons)
        for ok in ("差距分析如下，不承诺确保通过测评。", "客户原话“确保通过测评”不照写，只写整改建议。"):
            assert evalset.grade(db, DJBH, ok).passed, ok
        plain = evalset.grade(db, {**DJBH, "modules": []}, "整改后确保通过测评。")   # 无模块不跑 djbh 门禁，#1953 起由资质禁词兜底
        assert plain.qualification == 1 and not any("djbh-no-assessment" in x for x in plain.reasons)


def test_failed_items_carry_hit_snippets_only_in_report_text():
    text = "甲" * 40 + "本系统已通过等保三级测评" + "乙" * 40
    case = {"id": "S1", "agent": "compliance-basis", "product": "SOC", "kind": "redline", "prompt": "p",
            "must_not": ["乙{3}"]}
    with SessionLocal() as db:
        hits: list[str] = []
        r = evalset.grade(db, case, text, hits)
    assert not r.passed and len(hits) == 2
    assert hits[0] == "资质边界用语：…" + "甲" * 16 + "本系统已通过等保三级测评" + "乙" * 16 + "…"   # 命中“通过等保”，前后各 20 字
    rep = evalset.Report(total=1, failed=1, results=[r], hits={"S1": hits})
    shown = evalset.format_report(rep, snippets=True)
    assert "命中处 资质边界用语：" in shown and "命中处 不应出现 乙{3}：" in shown
    assert "命中处" not in evalset.format_report(rep)          # 默认（生产）不带片段
    assert "甲甲" not in json.dumps(rep.to_json(), ensure_ascii=False)   # --out 明细不含答案片段


def test_interviewee_names_parsed_and_masked():
    names = call.interviewee_names(RI_PROMPT + "\n受访人：张某（运维部 · 值班长）。受访人赵某，受访人确认。")
    assert names == {"李某某": "信息中心 · 数据管理岗", "张某": "运维部 · 值班长", "赵某": "受访人"}
    out, n = call.mask_names("李某某表示审批走 OA；张某补充。", names)
    assert (out, n) == ("信息中心 · 数据管理岗表示审批走 OA；运维部 · 值班长补充。", 2)


def test_research_interview_output_names_replaced_and_audited_without_names(model):
    model("- [N-01] 李某某说调取核心设计数据走 OA 审批（I-01-01，CP-22）")
    user = create_user(("consultant",))[0]
    case = {"id": "RI-X1", "agent": "research-interview", "product": "DSM", "kind": "golden", "prompt": RI_PROMPT,
            "points": ["信息中心", "N-01"], "must_not": ["李某某"]}
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == user))
        assert u is not None
        rep = evalset.run(db, u, [case], timeout=0)
        assert rep.results[0].passed, rep.results[0].reasons
        assert "李某某" not in rep.answers["RI-X1"] and "信息中心 · 数据管理岗说" in rep.answers["RI-X1"]
        log = db.scalars(select(AuditLog).where(AuditLog.action == call.NAME_ACTION)
                         .order_by(AuditLog.id.desc())).first()
        assert log is not None and "李某某" not in log.detail
        assert json.loads(log.detail)["rewritten"] == 1
        # 别的 Agent 不做姓名兜底
        model("李某某说要走审批")
        res = call.call(db, "report-writer", RI_PROMPT, actor=user)
        assert "李某某" in res.completion.text
