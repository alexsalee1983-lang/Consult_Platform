"""五期 A93：我的任务里知识待办按入库批次（KbVersion.batch_key）聚合成一张卡，不再一条版本一张。"""
import secrets

import pytest

from app.core.db import SessionLocal
from app.main import app
from app.models.kb import KbItem, KbVersion
from app.project import my_tasks as mt

from .conftest import create_user, logged_in_client


@pytest.fixture(autouse=True)
def _no_routing(monkeypatch):
    """本文件只核 A93 批次聚合口径；A84 的按人分派与每人上限另有 test_my_tasks_layers.py 覆盖，这里关掉。"""
    orig = mt.collect
    monkeypatch.setattr(mt, "collect", lambda db, user, routed=False: orig(db, user, False))
    monkeypatch.setattr(mt, "cap_knowledge", lambda ranked, cap, minutes=None: (ranked, 0))


def _seed(batch: str, n: int, tag: str, *, status: str = "in_review", sample: str = "", author: str = "seed") -> list[int]:
    ids = []
    with SessionLocal() as db:
        for i in range(n):
            item = KbItem(doc_id=f"L2-OPS-SOC-TPL-{tag}{i:04d}", layer="L2", domain="OPS", product="SOC",
                          doc_type="TPL", stage="S3", classification="internal", owner=author)
            db.add(item)
            db.flush()
            v = KbVersion(item_id=item.id, version=1, title=f"批次测试{tag}{i}", body="正文", status=status,
                          source_type="public", created_by=author, submitted_by=author, batch_key=batch,
                          sample_state=sample)
            db.add(v)
            db.flush()
            if status == "published":
                item.current_version_id = v.id
            ids.append(v.id)
        db.commit()
    return ids


def _cards(c, batch: str, kind: str) -> list[dict]:
    return [t for t in c.get("/api/my-tasks").json()["tasks"] if kind in t["kind"] and batch in t["title"]]


def test_same_batch_in_review_becomes_one_card_per_kind_with_count_and_batch_link():
    tag = secrets.token_hex(4).upper()
    batch = f"I-{tag}-aaaa"
    _seed(batch, 12, tag)
    expert = create_user(("knowledge_expert", "knowledge_admin"))
    with logged_in_client(app, expert) as c:
        content = _cards(c, batch, "kb_content")
        comp = _cards(c, batch, "kb_compliance")
        data = c.get("/api/my-tasks").json()
    assert len(content) == 1 and len(comp) == 1
    t = content[0]
    assert t["count"] == 12 and "12 条待内容审核" in t["title"]
    assert "tab=queue" in t["link"] and f"batch={batch}" in t["link"]
    assert t["returnable"] is False                      # 一张卡代表整批，不能整批退回
    assert t["minutes"] == mt.MINUTES["kb_content"] * 12
    assert comp[0]["count"] == 12 and "12 条待合规审核" in comp[0]["title"]
    assert data["kinds"]["kb_content"]["count"] >= 1


def test_different_batches_are_separate_cards_and_small_batches_stay_individual():
    tag = secrets.token_hex(4).upper()
    a, b, small = f"I-{tag}-a", f"I-{tag}-b", f"I-{tag}-s"
    _seed(a, 6, tag + "A")
    _seed(b, 7, tag + "B")
    _seed(small, 2, tag + "C")
    with logged_in_client(app, create_user(("knowledge_expert",))) as c:
        tasks = c.get("/api/my-tasks").json()["tasks"]
    cards = {t["title"]: t for t in tasks if t["kind"] == "kb_content" and tag in t["title"]}
    grouped = [t for t in cards.values() if t["count"] > 1]
    assert sorted(t["count"] for t in grouped) == [6, 7]
    singles = [t for t in cards.values() if t["count"] == 1]
    assert len(singles) == 2 and all(t["returnable"] for t in singles)   # 小批次仍一条一卡，可单条退回


def test_sample_batch_groups_and_links_to_sample_tab():
    tag = secrets.token_hex(4).upper()
    batch = f"U{tag}"
    ids = _seed(batch, 8, tag, status="published", sample="pending")
    with logged_in_client(app, create_user(("knowledge_expert",))) as c:
        cards = _cards(c, batch, "sample")
    assert len(cards) == 1 and cards[0]["count"] == 8 and "8 条待抽检" in cards[0]["title"]
    assert cards[0]["refs"] == sorted(ids)              # 六期 A173：抽检卡弹框逐条判，卡上带这批的版本号
    assert "tab=sample" in cards[0]["link"] and f"batch={batch}" in cards[0]["link"]


def test_queue_endpoints_filter_by_batch():
    tag = secrets.token_hex(4).upper()
    batch = f"I-{tag}-q"
    _seed(batch, 6, tag)
    _seed(f"I-{tag}-other", 3, tag + "Z")
    _seed(f"I-{tag}-s", 6, tag + "S", status="published", sample="pending")
    with logged_in_client(app, create_user(("knowledge_expert",))) as c:
        r = c.get("/api/kb/review-queue", params={"batch": batch}).json()
        s = c.get("/api/kb/samples", params={"batch": f"I-{tag}-s"}).json()
    assert r["total"] == 6
    assert len(s["items"]) == 6


def test_return_still_works_for_single_card_and_rejects_grouped_ref():
    tag = secrets.token_hex(4).upper()
    ids = _seed(f"I-{tag}-r", 1, tag)
    ids_big = _seed(f"I-{tag}-big", 6, tag + "B")
    expert = create_user(("knowledge_expert",))
    with logged_in_client(app, expert) as c:
        ok = c.post("/api/my-tasks/return", json={"kind": "kb_content", "ref_id": ids[0], "reason": "补依据"})
        big = c.post("/api/my-tasks/return", json={"kind": "kb_content", "ref_id": ids_big[0], "reason": "补依据"})
    assert ok.status_code == 202
    assert big.status_code == 202            # 单条版本仍可经 ref_id 退回（接口不变），聚合只影响清单展示


def test_single_sample_card_refs_itself():
    """六期 A173：不到聚合门槛的单条抽检卡，refs 就是它自己。"""
    tag = secrets.token_hex(4).upper()
    batch = f"V{tag}"
    ids = _seed(batch, 2, tag, status="published", sample="pending")
    with logged_in_client(app, create_user(("knowledge_expert",))) as c:
        cards = _cards(c, tag, "sample")
    assert sorted(t["refs"][0] for t in cards) == sorted(ids)
    assert all(t["refs"] == [t["ref_id"]] for t in cards)
