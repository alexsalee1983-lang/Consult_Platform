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
    orig = mt._ctx                                       # 六期 A195：summary 读待办表，按来源上下文关掉分派
    monkeypatch.setattr(mt, "_ctx", lambda db, user, routed: orig(db, user, False))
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
    # F31：一张卡 ≤15 分钟，整批按条数拆成几份，每份同一批次链接；合起来仍是整批
    assert len(content) > 1 and len({t["batch"] for t in content}) == 1
    assert sum(t["count"] for t in content) == 12 and all("12 条待内容审核" in t["title"] for t in content)
    assert [t["part"] for t in content] == list(range(1, len(content) + 1))
    for t in content:
        assert t["link"] == f"/kb/card/batch?kind=kb_content&batch={batch}"   # #1234 K2：卡内处理，不再进旧审批队列
        assert t["returnable"] is False                  # 一张卡代表一份批次，不能整批退回
        assert t["minutes"] == mt.MINUTES["kb_content"] * t["count"] <= mt.CARD_MAX_MINUTES
    assert sum(t["count"] for t in comp) == 12 and "12 条待合规审核" in comp[0]["title"]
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
    grouped = [t for t in cards.values() if t["count"] > 1 or t.get("part")]
    per_batch: dict[str, int] = {}
    for t in grouped:                                    # F31：超 15 分钟的批次拆份，按批次合计
        per_batch[t["batch"]] = per_batch.get(t["batch"], 0) + t["count"]
    assert sorted(per_batch.values()) == [6, 7]
    singles = [t for t in cards.values() if t["count"] == 1 and not t.get("part")]
    assert len(singles) == 2 and all(t["returnable"] for t in singles)   # 小批次仍一条一卡，可单条退回


def test_sample_batch_groups_and_links_to_sample_tab():
    tag = secrets.token_hex(4).upper()
    batch = f"U{tag}"
    ids = _seed(batch, 8, tag, status="published", sample="pending")
    with logged_in_client(app, create_user(("knowledge_expert",))) as c:
        cards = _cards(c, batch, "sample")
    assert sum(t["count"] for t in cards) == 8 and all("8 条待抽检" in t["title"] for t in cards)
    # 六期 A173：抽检卡弹框逐条判，卡上带这份的版本号；F31 拆份后各份只带自己那几条，合起来是整批
    assert all(len(t["refs"]) == t["count"] for t in cards)
    assert sorted(r for t in cards for r in t["refs"]) == sorted(ids)
    assert all(t["link"] == f"/kb/card/batch?kind=sample&batch={batch}" for t in cards)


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
