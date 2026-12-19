"""六期 B79（X22）：槽位“找不到”——有挂载条目但槽位检索词前 5 条检索不到 → 勉强、原因“找不到”。"""
import secrets
from datetime import date

import pytest
from sqlalchemy import delete, select

from app.core.db import SessionLocal
from app.kb import health_snapshot as hs
from app.kb import reconcile as rc
from app.kb import review as rv
from app.kb import slot_findable as sf
from app.kb.items import ItemMeta, VersionContent
from app.models import User
from app.models.kb import KbHealthSnapshot

from .conftest import create_user
from .test_kb_reconcile import FWS, _clauses, _s, _slot


@pytest.fixture(scope="module")
def rules() -> rc.Rules:
    return rc.load_rules()


def _demand() -> rc.Demand:
    return rc.Demand("X", chapters={"X.D1.ch1": [_slot("方法", "X.A.01", "MTD", required=True, query="集中 日志")]},
                     all_chapters={"X.D1.ch1"})


def test_scan_only_mounted_and_not_in_top5():
    d = {"X": rc.Demand("X", chapters={"X.D1.ch1": [
        _slot("方法", "X.A.01", "MTD", query="找得到"),
        _slot("方法", "X.B.01", "MTD", query="找不到"),
        _slot("实践", "X.C.01", "PIT", query="库里没有"),
        _slot("方法", "X.D.01", "MTD"),                                   # 没写检索词不测
    ]})}
    sup = [_s(1, "X.A.01", "MTD"), _s(2, "X.B.01", "MTD"), _s(3, "X.D.01", "MTD")]
    calls: list[tuple[str, str, str]] = []

    def find(q: str, prod: str, typ: str) -> list[int]:
        calls.append((q, prod, typ))
        return {"找得到": [9, 8, 1], "找不到": [9, 8, 7, 6, 5]}.get(q, [])

    assert sf.scan(d, sup, find) == [rc.slot_key("X", "方法-X.B.01")]
    assert calls == [("找得到", "X", "MTD"), ("找不到", "X", "MTD")]       # 没挂载条目（原因已是“没有”）的不检索


def test_reconcile_marks_notfound_weak(rules):
    sup = [_s(3, typ="MTD", grade="usable")]
    dom = lambda ref: "GOV"  # noqa: E731
    r = rc.reconcile(_demand(), sup, "银行", "CN", _clauses, FWS, rules, dom)
    assert r["writable"] == 1 and r["chapter_list"][0]["slots"][0]["reasons"] == []
    r = rc.reconcile(_demand(), sup, "银行", "CN", _clauses, FWS, rules, dom,
                     frozenset({rc.slot_key("X", "方法-X.A.01")}))
    ch = r["chapter_list"][0]
    s = ch["slots"][0]
    assert (ch["status"], s["state"], s["reasons"], r["writable"]) == ("weak", "weak", ["notfound"], 0)
    assert r["cells"]["GOV"]["weak"] == 1
    assert rc._explain(s)["reason_text"] == "找不到" and rc._page_reason(s) == "unfound"


def test_mark_keeps_missing_and_merges_reasons():
    assert sf.mark({"state": "missing", "reasons": ["none"]}) == {"state": "missing", "reasons": ["none"]}
    assert sf.mark({"state": "weak", "reasons": ["untrusted"]})["reasons"] == ["notfound", "untrusted"]


def _publish(db, users, token: str, control: str) -> int:
    expert, expert2, admin = users
    v = rv.new_item(db, expert, ItemMeta(layer="L4", domain="OPS", product="GEN", doc_type="REF", stage="通用",
                                         capabilities=["运营"], visible_roles=["consultant"], control_ids=[control]),
                    VersionContent(title=f"找不到测试 {token}", body=f"## 检出样例 {token}\n\n{token} 应集中分析。",
                                   source_type="public", source_detail="公开资料", ref_document="找不到测试标准",
                                   ref_version="2019", ref_status="current"))
    rv.submit(db, expert, v)
    rv.review(db, expert2, v, "content", "approve")
    rv.review(db, admin, v, "compliance", "approve")
    db.refresh(v)
    return v.item_id


DAY = date(2032, 3, 1)


@pytest.fixture
def _clean():
    def wipe() -> None:
        with SessionLocal() as db:
            db.execute(delete(KbHealthSnapshot).where(KbHealthSnapshot.snap_date >= date(2032, 1, 1)))
            db.commit()
    wipe()   # #1709 分片：别的用例（如 test_kb_basis_downgrade）留下的 2032 年快照先清掉
    yield
    wipe()


def test_fulltext_top_items_and_latest_snapshot(_clean):
    names = [create_user(r)[0] for r in (("knowledge_expert",), ("knowledge_expert",), ("knowledge_admin",))]
    token = "ZBD" + secrets.token_hex(4).upper()
    with SessionLocal() as db:
        users = [db.scalar(select(User).where(User.username == n)) for n in names]
        item = _publish(db, users, token, f"B79-{secrets.token_hex(3).upper()}")
        assert sf.top_items(db, token, "GEN", "REF")[:1] == [item]
        assert item not in sf.top_items(db, token, "GEN", "MTD")             # 按条目类型过滤，与写稿检索一致
        assert sf.top_items(db, "  ", "GEN", "REF") == []

        key = rc.slot_key("SOC", "d5-x")
        hs.take(db, DAY, v33={"rules_version": "r2", "products": {}, "heat": {}, sf.KEY: [key]})
        assert sf.latest(db) == frozenset({key})
        assert rc.Engine(db).notfound == frozenset({key})                     # 页面读最近快照，不现查
        assert rc.Engine(db, notfound=()).notfound == frozenset()


def test_snapshot_data_carries_notfound(monkeypatch):
    monkeypatch.setattr(sf, "run", lambda db, eng: ["slot:SOC:x"])
    with SessionLocal() as db:
        data = rc.snapshot_data(db)
    assert data[sf.KEY] == ["slot:SOC:x"]
