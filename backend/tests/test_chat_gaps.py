"""六期 A87：顾问对话只读工具“查缺口”（客户提供 / 顾问或专家补 / Agent 自动补）与经验访谈题。

知识缺口与知识健康同一口径（v3.3 第 4 波起取 B70 对账，旧就绪度已下线）；依据层由 Agent 自动采集只给条数不列；严格档只列摘要卡项。
"""
import pytest
from sqlalchemy import select

from app.agents import chat_tools, tools
from app.core.db import SessionLocal
from app.kb import reconcile
from app.models import Project, User
from app.project import cards

from .conftest import create_user

AGENT = "consult-coordinator"


def _invoke(username: str, project: str, args: dict | None = None) -> dict:
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == username))
        return tools.invoke(db, u, AGENT, "help.gaps", args or {}, project)


def _slot(layer: str, title: str, state: str = "missing", required: bool = False) -> dict:
    return {"slot": title, "title": title, "checkpoint": "X.A.01", "layer": layer, "required": required, "state": state}


RUN = {"chapter_list": [
    {"chapter": "SOC.D5.org", "title": "组织与人员", "status": "blocked", "slots": [
        _slot("依据", "等保条款", required=True), _slot("方法", "值班表模板", "weak"), _slot("实践", "勒索处置做法"),
        _slot("实践", "已可用做法", "ok")]},
    {"chapter": "SOC.D5.alert", "title": "告警分级", "status": "weak", "slots": [_slot("依据", "行业指引", "weak")]}]}


@pytest.fixture
def fake_run(monkeypatch):
    calls = []
    monkeypatch.setattr(reconcile.Engine, "run", lambda self, p, i, j: calls.append((p, i, j)) or RUN)
    return calls


def test_offered_in_chat():
    with SessionLocal() as db:
        got = chat_tools.available(db, AGENT)
    assert "help.gaps" in got
    assert "help_gaps" in {s["function"]["name"] for s in chat_tools.schemas(got)}
    assert chat_tools.DISPLAY["help.gaps"] == "查缺口"


def test_three_buckets_same_as_knowledge_health(fake_run):
    name, *_ = create_user(("consultant",), {"BANK-A": "member"})
    out = _invoke(name, "BANK-A")
    assert out["tier"] == "standard" and out["product"]
    assert fake_run and fake_run[0][0] == out["product"] and fake_run[0][2] == "CN"    # 产品 × 项目行业 × 中国大陆
    assert out["client"]["items"] and all(x["item"] for x in out["client"]["items"])   # 产品资料清单
    know = [x for x in out["consultant"]["items"] if "wait" in x]
    assert [(x["item"], x["kind"], x["wait"], x["state"]) for x in know] == [
        ("值班表模板", "模板与基线", "Agent 起草", "勉强"), ("勒索处置做法", "公司实践", "专家 / 投料箱", "缺")]
    assert know[0]["chapter"] == "SOC.D5.org 组织与人员" and know[0]["link"].startswith("/kb/intake?topic=")
    assert out["agent"]["count"] == 2 and "2 项" in out["agent"]["note"]               # 依据层只给条数
    q = out["interview"]["questions"]
    assert [x["topic"] for x in q] == ["勒索处置做法"]                                  # 只有公司做法才访谈
    assert out["interview"]["link"] == "/kb/intake"


def test_chapter_filter(fake_run):
    name, *_ = create_user(("consultant",), {"BANK-A": "member"})
    out = _invoke(name, "BANK-A", {"chapter": "不存在的章"})
    assert not [x for x in out["consultant"]["items"] if "wait" in x] and out["agent"]["count"] == 0
    assert not out["interview"]["questions"]
    out = _invoke(name, "BANK-A", {"chapter": "告警"})
    assert out["agent"]["count"] == 1 and not [x for x in out["consultant"]["items"] if "wait" in x]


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
