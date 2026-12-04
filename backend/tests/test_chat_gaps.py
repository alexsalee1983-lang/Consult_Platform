"""六期 A87：顾问对话只读工具“查缺口”（客户提供 / 顾问或专家补 / Agent 自动补）与经验访谈题。

知识缺格与知识健康同一口径（readiness.matrix，等什么取 gap_route.WAITS）；Agent 自动补只给条数不列；严格档只列摘要卡项。
"""
from sqlalchemy import select

from app.agents import chat_help, chat_tools, tools
from app.core.db import SessionLocal
from app.kb import gap_route, readiness
from app.models import Project, User
from app.project import cards

from .conftest import create_user

AGENT = "consult-coordinator"


def _invoke(username: str, project: str, args: dict | None = None) -> dict:
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == username))
        return tools.invoke(db, u, AGENT, "help.gaps", args or {}, project)


def _slots(product: str) -> list[dict]:
    with SessionLocal() as db:
        m = readiness.matrix(db)
    return [s for es in m["evalsets"] if es["product"] == product for c in es["chapters"] for s in c["slots"]]


def test_offered_in_chat():
    with SessionLocal() as db:
        got = chat_tools.available(db, AGENT)
    assert "help.gaps" in got
    assert "help_gaps" in {s["function"]["name"] for s in chat_tools.schemas(got)}
    assert chat_tools.DISPLAY["help.gaps"] == "查缺口"


def test_three_buckets_same_as_knowledge_health():
    name, *_ = create_user(("consultant",), {"BANK-A": "member"})
    out = _invoke(name, "BANK-A")
    assert out["tier"] == "standard" and out["product"]
    assert out["client"]["items"] and all(x["item"] for x in out["client"]["items"])   # 产品资料清单
    slots = _slots(out["product"])
    waits = {gap_route.WAITS[k] for k in ("expert", "draft", "project")}
    know = [x for x in out["consultant"]["items"] if "wait" in x]
    assert len(know) == sum(s["wait"] not in ("", "auto") for s in slots) > 0
    assert {x["wait"] for x in know} <= waits                     # 自动获取中的不列
    assert out["agent"]["count"] == sum(s["wait"] == "auto" for s in slots)
    assert "soc-ransomware-playbook" in {x["item"] for x in know}  # 评测集故意缺的槽
    practice = [s["key"] for s in slots if s["tier"] == "practice" and s["wait"] == "expert"]   # 只有公司做法才访谈
    q = out["interview"]["questions"]
    assert [x["topic"] for x in q] == practice[:chat_help.INTERVIEW_MAX] and q
    assert out["interview"]["link"] == "/kb/intake"


def test_chapter_filter():
    name, *_ = create_user(("consultant",), {"BANK-A": "member"})
    out = _invoke(name, "BANK-A", {"chapter": "不存在的章"})
    assert not [x for x in out["consultant"]["items"] if "wait" in x] and out["agent"]["count"] == 0
    assert not out["interview"]["questions"]


def test_deliverable_filter_on_materials():
    name, *_ = create_user(("consultant",), {"BANK-A": "member"})
    out = _invoke(name, "BANK-A", {"deliverable": "d6"})
    assert out["client"]["items"] and all("D6" in x["deliverables"] for x in out["client"]["items"])


def test_strict_tier_lists_only_card_items():
    name, *_ = create_user(("consultant",), {"GRID-B": "member"})
    out = _invoke(name, "GRID-B")
    assert out["tier"] == "strict"
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == "GRID-B"))
        items = cards.card_items(db, p) or []
    assert [x["item"] for x in out["client"]["items"]] == items
    assert all("provider" not in x for x in out["client"]["items"])   # 不列现场资料
