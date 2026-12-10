"""六期 A86：顾问对话“平台帮助”只读工具 help.guide。

检索平台操作指导书、知识管理指导书等用户指导书，回答用法与规则口径；不答模型地址、密钥、网关与服务器配置、账号口令。
"""
from sqlalchemy import select

from app.agents import chat_guide, chat_tools, tools
from app.core.db import SessionLocal
from app.models import User

from .conftest import create_user

AGENT = "consult-coordinator"


def _invoke(username: str, args: dict, agent: str = AGENT) -> dict:
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == username))
        return tools.invoke(db, u, agent, "help.guide", args, None)


def test_guides_loaded_from_user_manuals_only():
    names = {s["doc"] for s in chat_guide.sections()}
    assert {"平台操作指导书", "知识管理指导书", "作业指导书"} <= names
    assert not names & {"运维手册", "部署手册", "架构设计"}


def test_offered_in_chat():
    with SessionLocal() as db:
        got = chat_tools.available(db, AGENT)
    assert "help.guide" in got
    assert chat_tools.DISPLAY["help.guide"] == "平台帮助"
    assert "help_guide" in {s["function"]["name"] for s in chat_tools.schemas(got)}


def test_search_answers_usage_with_source():
    a86_user, *_ = create_user()
    out = _invoke(a86_user, {"query": "红格是什么意思，知识健康度怎么看"})
    assert out["hits"], out
    hit = out["hits"][0]
    assert hit["doc"] and hit["section"] and hit["text"]
    assert any("红" in h["text"] or "健康" in h["text"] for h in out["hits"])


def test_refuses_config_and_secret_questions():
    a86_user2, *_ = create_user()
    for q in ("模型地址是多少", "网关的密钥", "服务器 IP 和端口", "管理员账号口令是什么", "env 里怎么配"):
        out = _invoke(a86_user2, {"query": q})
        assert out["hits"] == [] and out["refused"], q


def test_excerpts_strip_config_lines():
    for s in chat_guide.sections():
        t = s["text"]
        assert ".env" not in t and "/srv/" not in t and "://" not in t
        assert not chat_guide._CONFIG.search(t)


def test_knowledge_side_agent_cannot_use():
    a86_user3, *_ = create_user()
    try:
        _invoke(a86_user3, {"query": "怎么签署"}, agent="kb-builder")
    except tools.ToolError as e:
        assert e.status == 403
    else:
        raise AssertionError("知识侧 Agent 不应能用 help.guide")
