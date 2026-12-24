"""六期 B85（#1539）：专家认可后补清单。清单只含三类需认可条目；派卡遵守每周容量；认可后从清单消失。"""
import uuid

from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import backfill_list as bl
from app.kb import golden_nominate
from app.kb import review as rv
from app.kb.items import ItemMeta, VersionContent, create_item
from app.main import app
from app.models import KbReview, KbVersion, User

from .conftest import create_user, logged_in_client


def _user(*roles: str) -> User:
    name = create_user(roles)[0]
    with SessionLocal() as db:
        return db.scalar(select(User).where(User.username == name))


def _submit(author: User, kind: str, doc_type: str, source_type: str = "expert") -> int:
    with SessionLocal() as db:
        author = db.merge(author)
        m = ItemMeta(layer="L2", domain="OPS", product="SOC", doc_type=doc_type, stage="设计", capabilities=["运营"],
                     knowledge_kind=kind, industries=["通用"])
        c = VersionContent(title=f"后补示范{uuid.uuid4().hex[:6]}", body="示范正文（虚拟客户 BANK-A）。",
                           source_type=source_type, source_detail="专家萃取：示范")
        v = create_item(db, m, c, created_by=author.username)
        v.deid_status = "virtual"
        db.commit()
        rv.submit(db, author, v)
        db.add(KbReview(version_id=v.id, reviewer="agent:kb-reviewer", review_role="agent", decision="approve",
                        comment="依据：示范", findings={}))
        db.commit()
        return v.id


def _row(key: str, minutes: int = 3, assignee: str = "", authors: tuple[str, ...] = ()) -> dict:
    return {"key": key, "kind": "practice", "minutes": minutes, "assignee": assignee, "authors": list(authors)}


def test_kind_only_three_expert_kinds():
    class Item:
        def __init__(self, k: str, t: str) -> None:
            self.knowledge_kind, self.doc_type = k, t

    class V:
        def __init__(self, k: str, t: str, s: str = "expert") -> None:
            self.item, self.source_type = Item(k, t), s

    assert bl.kind_of(V("practice", "TPL")) == "practice"
    assert bl.kind_of(V("golden", "GLD")) == "golden"
    assert bl.kind_of(V("practice", "BMK")) == "benchmark"
    assert bl.kind_of(V("practice", "BMK", "public")) is None    # 公开来源基准数据不进
    assert bl.kind_of(V("", "MTD")) is None
    assert bl.kind_of(V("industry", "BMK")) is None


def test_plan_respects_weekly_capacity_and_authors():
    rows = [_row("a", 400, "e1"), _row("b", 400, "e1"), _row("c", 400, "e1"),   # e1 已派三张，只装得下两张
            _row("d", 300, authors=("e2",)), _row("e", 300)]
    out = bl.plan(rows, ["e1", "e2"], 960)
    by = {r["key"]: r for r in out["rows"]}
    assert [by[k]["week"] for k in "abc"] == ["本周", "本周", bl.OVERFLOW]
    assert by["d"]["assignee"] == "e1"                     # 作者不派给本人
    assert by["e"]["assignee"] == "e2" and by["e"]["week"] == "本周"
    assert by["d"]["week"] == bl.OVERFLOW                  # e1 已排 800，再 300 超 960
    for e in out["experts"]:
        assert e["planned_minutes"] <= 960
    assert out["queued"] == 2 and out["this_week"] == 3 and not out["done"]
    assert bl.plan([], ["e1"], 960)["done"]


def test_list_three_kinds_and_disappears_after_approval(monkeypatch):
    monkeypatch.setattr(golden_nominate, "cards", lambda db: [
        {"ref_id": 987654, "slot": "SOC.D4.ch1", "title": "黄金样例认可：SOC.D4.ch1（示范）", "created_at": None}])
    author, expert, admin = _user("knowledge_expert"), _user("knowledge_expert"), _user("knowledge_admin")
    ids = {"practice": _submit(author, "practice", "TPL"), "benchmark": _submit(author, "practice", "BMK"),
           "golden": _submit(author, "golden", "GLD"), "plain": _submit(author, "", "MTD", "public")}
    with SessionLocal() as db:
        rows = {r["key"]: r for r in bl.entries(db)}
    assert {rows[f"v{ids[k]}"]["kind"] for k in ("practice", "benchmark", "golden")} == {"practice", "benchmark", "golden"}
    assert f"v{ids['plain']}" not in rows
    assert rows["g987654"]["kind"] == "golden"
    assert {r["kind"] for r in rows.values()} <= set(bl.KINDS)
    assert "body" not in rows[f"v{ids['practice']}"]

    with SessionLocal() as db:
        v = db.get(KbVersion, ids["practice"])
        rv.review(db, db.merge(expert), v, "content", "approve")
        if v.status == "in_review":
            rv.review(db, db.merge(admin), v, "compliance", "approve")
        keys = {r["key"] for r in bl.entries(db)}
    assert f"v{ids['practice']}" not in keys and f"v{ids['benchmark']}" in keys


def test_api_roles():
    c = logged_in_client(app, create_user(("knowledge_expert",)))
    r = c.get("/api/kb/backfill")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["week_minutes"] == 960 and set(d["kinds"]) == {"practice", "golden", "benchmark", "baseline"}
    c.close()
    c = logged_in_client(app, create_user(("consultant",)))
    assert c.get("/api/kb/backfill").status_code == 403
    c.close()
