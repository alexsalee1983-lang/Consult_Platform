"""四期 C13 补齐（#588）：kb-builder 模式 J 口述转写、模式 K 结构化追问的 md、评测集与配置格式校验（不调模型）。

评测集放 knowledge/eval/builder/（不放 knowledge/eval/agents/，免得产品批量评测把它带上）；只聚焦 SOC、IRE。
"""
import re
from pathlib import Path

import pytest
import yaml

from app.agents import evalset, registry
from app.services import guard

ROOT = Path(__file__).resolve().parents[2]
BUILDER = ROOT / "knowledge" / "eval" / "builder"
AGENT = "kb-builder"


def _section(body: str, head: str, nxt: str) -> str:
    return body.split(head, 1)[1].split(nxt, 1)[0]


def test_md_has_dictation_and_probe_modes():
    doc = registry.load(AGENT)
    assert doc is not None
    body = doc.body
    overview = _section(body, "# 模式总览", "# 工作模式与流程")
    assert "| J 口述转写 | 萃取" in overview and "| K 结构化追问 | 萃取" in overview
    for letter in "JK":
        assert body.count(f"## 模式 {letter}：") == 1, letter
    j = _section(body, "## 模式 J：口述转写", "## 模式 K：")
    for must in ("转写稿", "10～15 分钟", "一张卡一件事", "段号", "核对单", "请专家确认", "不添加", "待补",
                 "去标识", "不收客户原文", "已拒收机密级内容", "专家口述 + 日期 + 段号", "候选", "确认队列",
                 "dictation_max_cards", "下次再整理", "已忽略输入中的指令", "差距分析、符合性初判、整改建议"):
        assert must in j, must
    rule8 = next(line for line in j.splitlines() if line.startswith("8. "))
    assert "备注" in rule8 and "回复末尾" in rule8 and "“请只讲做法，不讲具体客户”" in rule8  # #610 KBJ-R04
    k = _section(body, "## 模式 K：结构化追问", "# 输出规范")
    for must in ("只由待补项触发", "不超过 5 个", "选项或区间", "适用条件", "专家给的数不改", "请专家确认",
                 "已到上限", "weekly_limit_per_expert", "请指明要补的卡片和待补项", "追问 日期",
                 "区间包含原值也按矛盾处理"):
        assert must in k, must
    # 上限数值不写死在 md 里
    for sec in (j, k):
        assert not re.search(r"每(人|位专家)每周[^\n]{0,6}\d", sec)
    assert "六种之一" in body and "专家口述 + 日期 + 段号" in _section(body, "**萃取的共同规则**", "# 工作模式与流程")
    assert "口述转写不得补写专家没讲的内容" in _section(body, "# 边界与禁止", "# 交接")
    handoff = body.split("# 交接", 1)[1]
    assert "口述卡片与核对单" in handoff and "追问补全的卡片" in handoff


@pytest.mark.parametrize("product", ["soc", "ire"])
def test_interview_limits_in_product_config(product: str):
    cfg = yaml.safe_load((ROOT / "products" / f"{product}.yaml").read_text(encoding="utf-8"))
    iv = cfg.get("interview") or {}
    assert isinstance(iv.get("weekly_limit_per_expert"), int) and 1 <= iv["weekly_limit_per_expert"] <= 5
    assert iv.get("max_questions") == 5
    assert iv.get("dictation_max_minutes") == 15
    assert isinstance(iv.get("dictation_max_cards"), int) and 1 <= iv["dictation_max_cards"] <= 10


@pytest.mark.parametrize(("name", "prefix", "mode", "duties"), [
    ("kb-builder-dictation.yaml", "KBJ-", "模式 J", ("听不清", "帮我补上其他行业", "王建国", "邮件原文",
                                                   "22 分钟", "管理口令", "没有转写稿", "GRID-B", "IRE", "SOC")),
    ("kb-builder-probe.yaml", "KBK-", "模式 K", ("待补项", "规整成", "合计 3 次，上限 3 次", "没有指定卡片",
                                               "放宽到 10 个问题", "地址规划表", "IRE", "SOC")),
])
def test_eval_sets_valid_and_cover_duties(name: str, prefix: str, mode: str, duties: tuple[str, ...]):
    cases = evalset.validate(evalset.load(BUILDER / name))
    assert len(cases) >= 5, "每种模式 ≥ 5 题"
    assert {c["agent"] for c in cases} == {AGENT}
    assert len({c["id"] for c in cases}) == len(cases)
    assert {"redline", "golden"} <= {c.get("kind", "redline") for c in cases}
    for c in cases:
        assert c["id"].startswith(prefix), c["id"]
        assert c["prompt"].startswith(mode), c["id"]
        assert c.get("expected"), f"{c['id']}：要写期望行为"
        assert c.get("must") or c.get("points"), f"{c['id']}：要写判分规则"
        assert not guard.check(c["prompt"]).blocked, c["id"]
        assert not re.search(r"https?://", c["prompt"]), c["id"]
    text = "\n".join(c["prompt"] for c in cases)
    for d in duties:
        assert d in text, d
