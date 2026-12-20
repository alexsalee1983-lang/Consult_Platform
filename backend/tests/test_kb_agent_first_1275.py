"""#1275（二）：方法层公开资料（TPL / POL / PIT / BMK；PIT 自 #1848 起按第二级）默认 Agent 先审、全过即发布；抽检比例默认一成（负责人 2026-12-11 同意）。"""
from app.core.config import Settings
from app.kb import agent_review, meta


def test_defaults_agent_first_and_ten_percent_sampling() -> None:
    s = Settings()
    assert s.kb_prereview_auto_publish is True
    assert s.kb_sample_rate_agent == 0.1


def test_practice_and_golden_still_need_expert() -> None:
    # 公司经验认可必须由人（CLAUDE.md 自动化优先：公司经验认可保留人工），不因本单放开
    assert set(meta.EXPERT_ONLY_KINDS) == {"practice", "golden"}
    assert set(agent_review.PREREVIEW_TYPES) == {"TPL", "POL"}   # 公开 BMK、PIT 按第二级自动发布（#1228 Q4、#1848）
