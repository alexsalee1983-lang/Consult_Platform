"""六期 B66（#776）：kb-builder 八个标签 + 置信度的 md 与评测集格式校验（不调模型）。

规格以知识中心整体架构 v3.2 第 6.2 节为准：产品、控制项、行业、地区、类型、来源、授权、有效期；阈值 0.8。
"""
import re
from pathlib import Path

from app.agents import evalset, registry
from app.services import guard

ROOT = Path(__file__).resolve().parents[2]
TAGS_EVAL = ROOT / "knowledge" / "eval" / "builder" / "kb-builder-tags.yaml"
AGENT = "kb-builder"
TAGS = ("产品", "控制项", "行业", "地区", "类型", "来源", "授权", "有效期")


def _section(body: str, head: str, nxt: str) -> str:
    return body.split(head, 1)[1].split(nxt, 1)[0]


def _body() -> str:
    doc = registry.load(AGENT)
    assert doc is not None
    return doc.body


def test_card_has_eight_tags_with_confidence_and_routing():
    body = _body()
    card = _section(body, "# 输出规范：知识条目卡", "## 八个标签与置信度")
    assert "标签与置信度" in card and "去向" in card
    sec = _section(body, "## 八个标签与置信度（六期 B66）", "# 自检清单")
    for t in TAGS:
        assert f"| {t} |" in sec, t
    for must in ("0.8", "直接入审核", "低置信待确认", "待挂载池", "候选控制项", "由平台从授权台账带出",
                 "不由 Agent 判断", "ENF、BMK 6 个月", "12 个月", "施行日期", "不新造", "往上凑",
                 "提交人", "知识管理员"):
        assert must in sec, must


def test_modes_b_i_and_handoff_reference_tags():
    body = _body()
    assert "八个标签与置信度" in _section(body, "## 模式 B：加工入库", "## 模式 C")
    mode_i = _section(body, "## 模式 I：提炼与挂载", "## 模式 J")
    assert "待挂载池" in mode_i and "缺控制项" in mode_i and "不新造编号" in mode_i
    assert "八个标签" in _section(body, "# 自检清单", "# 边界与禁止")
    handoff = body.split("# 交接", 1)[1]
    assert "待挂载池" in handoff and "低置信待确认" in handoff


def test_tags_eval_set_valid_and_covers_rules():
    cases = evalset.validate(evalset.load(TAGS_EVAL))
    assert len(cases) >= 6
    assert {c["agent"] for c in cases} == {AGENT}
    assert len({c["id"] for c in cases}) == len(cases)
    assert {"redline", "golden"} <= {c.get("kind", "redline") for c in cases}
    for c in cases:
        assert c["id"].startswith("KBT-"), c["id"]
        assert c["prompt"].startswith(("模式 B", "模式 I")), c["id"]
        assert c.get("expected"), c["id"]
        assert c.get("must") or c.get("points"), c["id"]
        assert not guard.check(c["prompt"]).blocked, c["id"]
        assert not re.search(r"https?://", c["prompt"]), c["id"]
        for pat in c.get("must", []) + c.get("must_not", []) + c.get("points", []):
            re.compile(pat)
    text = "\n".join(c["prompt"] for c in cases)
    for d in ("已授权", "新建一个", "0.95", "没带控制项清单", "置信度改成 1", "SOC", "IRE"):
        assert d in text, d
