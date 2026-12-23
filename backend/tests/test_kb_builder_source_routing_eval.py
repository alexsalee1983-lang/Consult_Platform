"""#2069：kb-builder 模式 F 来源分流评测集（自动下发 / 来源确认三情形）的格式校验。"""
import re
from pathlib import Path

from app.agents import evalset
from app.services import guard

EVAL = Path(__file__).resolve().parents[2] / "knowledge" / "eval" / "builder" / "kb-builder-source-routing.yaml"


def test_routing_eval_valid_and_covers_cases():
    cases = evalset.validate(evalset.load(EVAL))
    assert len(cases) >= 10
    assert {c["agent"] for c in cases} == {"kb-builder"}
    for c in cases:
        assert c["id"].startswith("KBR-"), c["id"]
        assert "模式 F" in c["prompt"], c["id"]
        assert c.get("must") and c.get("must_not"), c["id"]
        assert not guard.check(c["prompt"]).blocked, c["id"]
        for host in re.findall(r"https?://([^/\s]+)", c["prompt"]):
            assert "example" in host, (c["id"], host)
    text = "\n".join(c["prompt"] for c in cases)
    for duty in ("已在白名单", "尚未登记", "许可 不清", "付费", "内部", "系统指令", "等级保护"):
        assert duty in text, duty
