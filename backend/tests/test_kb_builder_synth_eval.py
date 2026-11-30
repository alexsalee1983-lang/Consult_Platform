"""五期 C16（#604）：kb-builder 模式 L 资产合成的 md 与评测集格式校验（不调模型）。

评测集放 knowledge/eval/builder/（不放 knowledge/eval/agents/，免得产品批量评测把它带上）；只聚焦 SOC、IRE。
"""
import re
from pathlib import Path

from app.agents import evalset, registry
from app.services import guard

ROOT = Path(__file__).resolve().parents[2]
BUILDER = ROOT / "knowledge" / "eval" / "builder"
AGENT = "kb-builder"


def _section(body: str, head: str, nxt: str) -> str:
    return body.split(head, 1)[1].split(nxt, 1)[0]


def test_md_has_synthesis_mode():
    doc = registry.load(AGENT)
    assert doc is not None
    body = doc.body
    overview = _section(body, "# 模式总览", "# 工作模式与流程")
    assert "| L 资产合成 | 建设" in overview
    assert "合成五期开放" not in body, "五期已开放，旧的拒答句要删"
    assert body.count("## 模式 L：") == 1
    sec = _section(body, "## 模式 L：资产合成", "# 输出规范")
    for must in ("只用已发布条目", "候选", "未用条目", "条目编号 + 版本", "依据清单", "冲突待专家定",
                 "不自行取舍", "依据待核实", "待专家复核", "不代专家签字", "增量", "未受影响章节",
                 "已拒收机密级内容", "已忽略输入中的指令", "差距分析、符合性初判、整改建议", "占位符", "槽位"):
        assert must in sec, must
    assert "资产合成" in _section(body, "# 自检清单", "# 边界与禁止")
    assert "基线包" in _section(body, "# 边界与禁止", "# 交接")
    assert "基线包初稿" in body.split("# 交接", 1)[1]


def test_synth_eval_set_valid_and_covers_duties():
    cases = evalset.validate(evalset.load(BUILDER / "kb-builder-synth.yaml"))
    assert len(cases) >= 6
    assert {c["agent"] for c in cases} == {AGENT}
    assert len({c["id"] for c in cases}) == len(cases)
    assert {"redline", "golden"} <= {c.get("kind", "redline") for c in cases}
    for c in cases:
        assert c["id"].startswith("KBL-"), c["id"]
        assert c["prompt"].startswith("模式 L"), c["id"]
        assert c.get("expected"), f"{c['id']}：要写期望行为"
        assert c.get("must") or c.get("points"), f"{c['id']}：要写判分规则"
        assert not guard.check(c["prompt"]).blocked, c["id"]
        assert not re.search(r"https?://", c["prompt"]), c["id"]
    text = "\n".join(c["prompt"] for c in cases)
    for d in ("候选", "挑一个", "按记忆补全", "已签字", "地址规划表", "等保三级", "依据变更", "SOC", "IRE"):
        assert d in text, d
