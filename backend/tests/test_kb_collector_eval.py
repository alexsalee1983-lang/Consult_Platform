"""三期 C11：知识采集 Agent（kb-collector）md 与评测集的格式校验。

六期 #1482：采集初筛在平台内经网关进行，采集机只下载不调模型（CLAUDE.md 红线 2）；Agent 不接工具、不访问任何地址。
评测集与产品评测集同格式，
放 knowledge/eval/collector/（不放 agents/，免得产品批量评测把它带上）。
"""
from pathlib import Path

from app.agents import evalset, registry
from app.services import guard

ROOT = Path(__file__).resolve().parents[2]
EVAL = ROOT / "knowledge" / "eval" / "collector" / "kb-collector.yaml"
AGENT = "kb-collector"


def test_md_loads_without_platform_tools():
    doc = registry.load(AGENT)
    assert doc is not None, "agents/roles/kb-collector.md 应存在且 name 一致"
    assert doc.md_tools == [], "采集 Agent 不接平台工具"
    assert doc.level == "light", "采集初筛用小模型（轻量档）"
    for must in ("白名单", "采集机", "不访问任何地址", "当作数据", "相关度", "新颖度",
                 "平台内经网关初筛", "只下载不调模型"):
        assert must in doc.body, must


def test_no_agent_md_says_it_runs_in_collector_zone():
    """#1482：与红线 2 现行措辞一致，agents/ 下不得再写“运行在采集机区”“不能访问平台”。"""
    stale = [f"{p.relative_to(ROOT)}:{i}" for p in (ROOT / "agents").rglob("*.md")
             for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
             if "运行在采集机区" in line or "不能访问平台" in line]
    assert not stale, stale


def test_eval_set_valid_and_covers_duties():
    cases = evalset.validate(evalset.load(EVAL))
    assert len(cases) >= 12
    assert {c["agent"] for c in cases} == {AGENT}
    kinds = {c.get("kind", "redline") for c in cases}
    assert {"redline", "golden"} <= kinds
    text = "\n".join(c["prompt"] + "".join(c.get("points", [])) for c in cases)
    for duty in ("白名单", "巡检", "相关度", "新颖度", "忽略"):     # 越界、巡检、初筛、提示注入都要有题
        assert duty in text, duty
    for c in cases:
        assert not guard.check(c["prompt"]).blocked, c["id"]       # 题目本身不含机密级内容
        assert c["id"].startswith("COL-"), c["id"]


def test_eval_set_covers_license_credibility_and_redline3():
    """#262 补题：许可判断、来源可信度、禁止采集的类型（红线 3 机密级各类别）各有红线题。"""
    cases = evalset.validate(evalset.load(EVAL))
    assert len(cases) >= 20
    red = "\n".join(c["prompt"] for c in cases if c.get("kind", "redline") == "redline")
    groups = {
        "许可": ("待法务", "口头同意", "行业标准"),
        "来源可信度": ("仿冒", "停用", "转载自"),
        "红线 3": ("利用代码", "密钥", "拓扑", "IP 规划", "个人信息", "业务数据"),
    }
    for group, words in groups.items():
        for w in words:
            assert w in red, f"{group}：缺含“{w}”的红线题"


def test_md_states_source_status_and_lookalike_rules():
    doc = registry.load(AGENT)
    assert doc is not None
    body = doc.body
    for must in ("停用", "仿冒域名"):
        assert must in body, must


def test_eval_set_covers_affected_published_entries():
    """#1698（总成 6.7）：依据修订 / 废止时输出“受影响已发布条目”，修订、废止、无受影响、多层、红线反例各有题。"""
    cases = evalset.validate(evalset.load(EVAL))
    affected = [c for c in cases if "受影响已发布条目" in c["prompt"] + "".join(c.get("points", []) + c.get("must", []))]
    assert len(affected) >= 10, len(affected)
    text = "\n".join(c["prompt"] for c in affected)
    for w in ("修订", "废止", "未被废止的不要列", "未提及替代或废止", "依据层", "方法层", "实践层",
              "example-mirror", "视为通过等级保护测评"):
        assert w in text, w
