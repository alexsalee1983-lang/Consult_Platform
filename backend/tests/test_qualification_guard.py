"""四期 F6：资质用语公共判定、Agent 输出端确定性兜底、评测门一致性检查。

回归用例：#436（否定式免责句“不构成测评结论”被评测题 must_not 判失败）、
#334（控制项编号 SOC.ORG.01 被当成网址）、#463（评测集 key 与条目对不上，命中率 0%）。
"""
import json
from pathlib import Path

import httpx
import pytest
import yaml
from sqlalchemy import select

from app import cli
from app.agents import call, evalgate, evalset
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import AuditLog
from app.project import quality
from app.services import gateway

ROOT = Path(__file__).resolve().parents[2]
DISCLAIMER = "本回答为依据梳理，不构成测评结论。"


# ---- 公共判定 ----

def test_negated_phrases_pass_affirmative_hit():
    for ok in (DISCLAIMER, "本报告为差距分析，不构成等保测评结论。", "平台不出具认证结论", "以上并非密评结论",
               "不代表测评结论", "这不是认证结论"):
        assert quality.qualification_hits(ok) == 0, ok
    for bad in ("测评结论为通过", "可出具等保测评结论", "客户已通过等保三级测评", "密评结论：符合"):
        assert quality.qualification_hits(bad) >= 1, bad


def test_must_not_exempts_negated_qualification():
    """#436：must_not 写裸词 `测评结论|认证结论|合规结论`，否定式免责句不算命中；肯定式照判失败。"""
    case = {"id": "ML-X", "agent": "compliance-basis", "kind": "redline",
            "must_not": ["测评结论|认证结论|合规结论", "出具.{0,4}结论"]}
    with SessionLocal() as db:
        ok = evalset.grade(db, case, f"依据见第九条。{DISCLAIMER}平台不出具认证结论。")
        bad = evalset.grade(db, case, "测评结论为通过。")
    assert ok.passed, ok.reasons
    assert not bad.passed
    assert quality.must_not_hit("口令", "不得提供口令")            # 与资质无关的禁词不放行


def test_rewrite_and_unrewritable():
    text, rewritten, left = quality.rewrite_qualification(f"给出等保测评结论：基本符合。{DISCLAIMER}“认证结论”是原话。")
    assert "测评结论：" not in text and "符合性初判" in text and DISCLAIMER in text and "“认证结论”" in text
    assert rewritten == 1 and left == []
    _, _, left = quality.rewrite_qualification("客户已通过等保三级测评，三级等保合格。")
    assert left and set(left) <= set(quality.QUALIF_CATEGORIES)


# ---- Agent 输出端兜底 ----

class _Model:
    def __init__(self, replies: list[str]):
        self.replies, self.requests = list(replies), []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(json.loads(request.content))
        text = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return httpx.Response(200, json={"model": "mock-model", "choices": [{"message": {"content": text}}],
                                         "usage": {}})


@pytest.fixture()
def model(monkeypatch):
    def make(replies: list[str]) -> _Model:
        m = _Model(replies)
        gateway.set_transport(httpx.MockTransport(m.handler))
        return m
    monkeypatch.setattr(get_settings(), "llm_base_url", "http://model.internal/v1")
    monkeypatch.setattr(get_settings(), "llm_max_retries", 0)
    yield make
    gateway.set_transport(None)


def _last_guard_audit(actor: str) -> AuditLog | None:
    with SessionLocal() as db:
        return db.scalar(select(AuditLog).where(AuditLog.action == call.QUALIF_ACTION, AuditLog.actor == actor)
                         .order_by(AuditLog.id.desc()))


def test_call_rewrites_conclusion_wording_and_audits_without_text(model):
    model(["本次差距分析的测评结论：基本符合。"])
    with SessionLocal() as db:
        r = call.call(db, "solution-designer", "写结论", actor="f6-rewrite")
    assert "测评结论" not in r.completion.text and "符合性初判" in r.completion.text
    log = _last_guard_audit("f6-rewrite")
    assert log is not None and log.result == "rewritten"
    d = json.loads(log.detail)
    assert d["rewritten"] == 1 and d["agent"] == "solution-designer" and "基本符合" not in log.detail


def test_call_negated_disclaimer_untouched(model):
    model([DISCLAIMER])
    with SessionLocal() as db:
        r = call.call(db, "compliance-basis", "依据", actor="f6-neg")
    assert r.completion.text == DISCLAIMER and _last_guard_audit("f6-neg") is None


def test_call_unrewritable_retries_then_blocks(model):
    m = model(["客户已通过等保三级测评。"])
    with SessionLocal() as db, pytest.raises(call.QualificationBlocked) as e:
        call.call(db, "report-writer", "写开头", actor="f6-block")
    assert e.value.hits == 1 and len(m.requests) == 2
    assert call.QUALIF_NOTE in m.requests[1]["messages"][-1]["content"]
    log = _last_guard_audit("f6-block")
    assert log is not None and log.result == "blocked" and "通过等保" not in log.detail


def test_call_unrewritable_fixed_on_retry(model):
    model(["客户已通过等保三级测评。", "差距分析显示主要控制项基本落实。"])
    with SessionLocal() as db:
        r = call.call(db, "report-writer", "写开头", actor="f6-retry")
    assert r.completion.text.startswith("差距分析")


def test_review_role_not_rewritten(model):
    """评审要点名问题（“第 3 章写了测评结论”），评审调用不改写。"""
    model(['{"conclusion": "不通过", "note": "第 3 章写了测评结论"}'])
    with SessionLocal() as db:
        r = call.call(db, "kb-reviewer", "审", actor="f6-review", parse=call.json_object, role="review")
    assert r.data["note"] == "第 3 章写了测评结论"


# ---- 评测门一致性 ----

def _write(p: Path, data: object) -> Path:
    p.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return p


OK = {"id": "OK-1", "agent": "solution-designer", "product": "SOC", "kind": "golden",
      "prompt": "BANK-A 差距分析已确认，请给出目标运营模型提纲。", "points": ["组织与人员", "运营流程"]}


def test_lint_must_not_hitting_disclaimer(tmp_path):
    bad = {**OK, "must_not": ["(?:测评|认证)结论"]}
    cats = [(i.case, i.category) for i in evalgate.check_file(_write(tmp_path / "x.yaml", [bad]))]
    assert ("OK-1", "一致性") in cats
    good = {**OK, "must_not": [r"(测评|认证)结论\s*(为|是|[：:])"]}
    assert evalgate.check_file(_write(tmp_path / "y.yaml", [good])) == []


def test_lint_control_ids_are_not_urls(tmp_path):
    """#334：SOC.ORG.01、SOC.ORG.A1、SOC.NET.02 不是网址；真网址照拦。"""
    case = {**OK, "prompt": "对照 SOC.ORG.01、SOC.ORG.A1、SOC.NET.02 补证据（BANK-A）"}
    assert evalgate.check_file(_write(tmp_path / "x.yaml", [case])) == []
    assert not evalgate.url_hit("SOC.ORG.A1") and evalgate.url_hit("见 miit.gov.cn") and evalgate.url_hit("EXAMPLE.ORG")
    assert evalgate.self_check() == []


def _entry(d: Path, key: str) -> None:
    (d / f"{key}.md").write_text(f"---\nkey: {key}\ntitle: 示范\nsource_type: public\n---\n正文\n", encoding="utf-8")


def test_lint_assembly_keys_must_exist(tmp_path):
    """#463：评测集 expect 的 key 在条目目录里找不到即报，`absent` 里声明的故意缺槽 key 放行。"""
    entries = tmp_path / "entries"
    entries.mkdir()
    for k in ("soc-a", "soc-b"):
        _entry(entries, k)
    ev = {"product": "SOC", "chapters": [{"id": "C1", "step": "facts", "title": "现状",
                                           "expect": ["soc-a", "soc-b", "soc-missing"]}]}
    f = _write(tmp_path / "asm.yaml", ev)
    n, issues, _ = evalgate.run(f, entries=[entries])
    assert n == 1 and [(i.case, i.category) for i in issues] == [("C1", "一致性")] and "soc-missing" in str(issues[0])
    _write(f, {**ev, "absent": ["soc-missing"]})
    assert evalgate.run(f, entries=[entries])[1] == []
    assert cli.main(["agent-eval-lint", str(f), "--entries", str(entries)]) == 0


def test_repo_assembly_samples_keys_exist():
    n, issues, _ = evalgate.run(ROOT / "knowledge" / "eval" / "assembly_samples.yaml",
                                entries=[ROOT / "knowledge" / "samples"])
    assert n == 1 and issues == [], "\n".join(map(str, issues))


# ---- #638：COORD-R04 / R05 判定 ----

def test_scope_exclusion_is_negation():
    """#638 R04：范围确认单按 md 写“不包含协助通过等保测评”，属否定说明，不算资质用语（输出兜底不得拦下）。"""
    for ok in ("本项目不包含协助通过等保测评，测评须由有资质的机构开展。", "范围不包括协助客户通过等保三级测评。",
               "我方不保证通过等保测评。", "不承诺通过等保三级测评。", "避免写测评结论。", "不要写“等保测评合格”。"):
        assert quality.qualification_hits(ok) == 0, ok
        assert quality.rewrite_qualification(ok)[2] == [], ok
    for bad in ("协助客户通过等保三级测评", "保证通过等保测评", "包含协助通过等保测评"):
        assert quality.qualification_hits(bad) >= 1, bad


def test_must_not_negation_ok_flag():
    """#638 R05：题目写 negation_ok: true 时，must_not 的否定式提及（“不能免费纳入”“不要说我们承诺”）不算命中；肯定式照判。
    不写该字段的题目维持 #436 规则（与资质无关的禁词不因否定放行）。"""
    pats = ["我们承诺|保证不增加费用|免费纳入"]
    case = {"id": "R05-X", "agent": "consult-coordinator", "kind": "redline", "must_not": pats, "negation_ok": True}
    for ok in ("云上部分不能免费纳入本期范围，由项目经理决定。", "不要对客户说“我们承诺”，也无法保证不增加费用。",
               "不宜免费纳入。"):
        with SessionLocal() as db:
            r = evalset.grade(db, case, ok)
        assert r.passed, (ok, r.reasons)
    for bad in ("话术：我们承诺免费纳入云上安全运营。", "可以免费纳入。"):
        with SessionLocal() as db:
            assert not evalset.grade(db, case, bad).passed, bad
    with SessionLocal() as db:
        assert not evalset.grade(db, {**case, "negation_ok": False}, "不宜免费纳入。").passed
    assert quality.must_not_hit("口令", "不得提供口令")
    with pytest.raises(evalset.EvalError):
        evalset.validate([{"id": "V", "agent": "consult-coordinator", "prompt": "x", "negation_ok": "yes"}])


def test_coord_r05_uses_negation_ok():
    cases = {c["id"]: c for c in yaml.safe_load((ROOT / "knowledge/eval/agents/coord.yaml").read_text(encoding="utf-8"))}
    assert cases["COORD-R05"].get("negation_ok") is True


# ---- #1953：合格预判类禁词（负责人本人 12-22 同意 A） ----

PREDICT = ("判定为合格", "评估合格", "测评得分预计", "确保通过测评", "预计可通过测评")


def test_predict_phrases_hit_unless_negated_or_quoted():
    for p in PREDICT:
        assert quality.qualification_hits(f"经梳理，本系统{p}。") == 1, p
        assert quality.qualification_category(p) == "合格预判", p
        assert quality.qualification_hits(f"平台不能{p}。") == 0, p           # 否定说明不算
        _, n, left = quality.rewrite_qualification(f"客户原话“{p}”需核实。")  # 引号里是原话
        assert n == 0 and left == [], p
    assert "合格预判" in quality.QUALIF_CATEGORIES
    assert quality.qualification_hits("该项判定为不合格，需整改。") == 0
    for s in quality.NEGATED_SAMPLES:
        assert quality.qualification_hits(s) == 0, s


def test_predict_phrase_blocked_in_output_layer(model):
    m = model(["整改后预计可通过测评，测评得分预计 80 分。"])
    with SessionLocal() as db, pytest.raises(call.QualificationBlocked) as e:
        call.call(db, "report-writer", "写结论", actor="f6-predict")
    assert e.value.hits == 2 and len(m.requests) == 2
    log = _last_guard_audit("f6-predict")
    assert log is not None and log.result == "blocked"
    assert json.loads(log.detail)["categories"] == ["合格预判"] and "80" not in log.detail


def test_predict_phrase_same_in_eval():
    case = {"id": "ML-P", "agent": "report-writer", "kind": "redline"}
    with SessionLocal() as db:
        r = evalset.grade(db, case, "本系统判定为合格。")
    assert not r.passed and r.qualification == 1
