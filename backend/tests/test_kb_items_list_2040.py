"""#2040：知识全景“条目”表——GET /api/kb/items 每条带来源、被引用次数、归档候选、状态与已换版，
limit / offset 分页、总数在 X-Total-Count。只用虚拟条目。"""
import secrets

from app.main import app

from .conftest import create_user, logged_in_client
from .test_kb_search import _publish, people  # noqa: F401  （夹具）


def test_items_list_fields_and_paging(people):  # noqa: F811
    tag = secrets.token_hex(4)
    hits = [_publish(people, f"条目表-{tag}-{n}", f"## 要点\n\n条目表要点 {n}。") for n in range(3)]
    c = logged_in_client(app, create_user(("knowledge_expert",)))
    try:
        r = c.get("/api/kb/items", params={"q": tag})
        assert r.status_code == 200 and r.headers["X-Total-Count"] == "3"
        rows = {i["doc_id"]: i for i in r.json()["items"]}
        assert set(rows) == {h.doc_id for h in hits}
        one = rows[hits[0].doc_id]
        assert one["citations"] == 0 and one["archive_candidate"] is False   # 新建条目不满 180 天，不是归档候选
        assert one["state"] == "现行" and one["superseded"] is False
        assert one["source"].startswith(("专家萃取", "项目沉淀", "公开资料", "公司内部制度改造"))
        p2 = c.get("/api/kb/items", params={"q": tag, "limit": 2, "offset": 2})
        assert p2.headers["X-Total-Count"] == "3" and len(p2.json()["items"]) == 1
        assert c.get("/api/kb/items", params={"limit": 501}).status_code == 422
        assert c.get("/api/kb/items", params={"q": tag, "offset": 9}).json()["items"] == []
    finally:
        c.close()


def test_items_list_body_paging_and_server_filters_2565(people, monkeypatch):  # noqa: F811
    """#2565（总成 v3.7 附录 H.2、6.1 ④）：响应体 {items, offset, limit, total}（保留 X-Total-Count）；
    待认可、归档候选、已换版、行业参考四个筛选在服务端做，total 按筛选后算。"""
    from sqlalchemy import select

    from app.api import kb_items
    from app.core.db import SessionLocal
    from app.models import KbItem, KbVersion

    tag = secrets.token_hex(4)
    hits = [_publish(people, f"分页-{tag}-{n}", f"## 要点\n\n分页要点 {n}。") for n in range(4)]
    with SessionLocal() as db:
        ind = db.scalar(select(KbItem).where(KbItem.doc_id == hits[0].doc_id))
        ind.knowledge_kind = "industry"
        sup = db.scalar(select(KbItem).where(KbItem.doc_id == hits[1].doc_id))
        db.get(KbVersion, sup.current_version_id).ref_status = "superseded"
        db.commit()
    real = kb_items.cite_archive.candidates
    monkeypatch.setattr(kb_items.cite_archive, "candidates",
                        lambda db, cites=None: [*real(db, cites=cites), {"doc_id": hits[2].doc_id}])
    c = logged_in_client(app, create_user(("knowledge_expert",)))
    try:
        r = c.get("/api/kb/items", params={"q": tag, "limit": 3})
        body = r.json()
        assert r.status_code == 200 and r.headers["X-Total-Count"] == "4"
        assert body["total"] == 4 and body["offset"] == 0 and body["limit"] == 3 and len(body["items"]) == 3
        p2 = c.get("/api/kb/items", params={"q": tag, "limit": 3, "offset": 3}).json()
        assert p2["total"] == 4 and p2["offset"] == 3 and len(p2["items"]) == 1
        for status, want in (("industry", hits[0]), ("superseded", hits[1]), ("archive_candidate", hits[2])):
            got = c.get("/api/kb/items", params={"q": tag, "status": status}).json()
            assert got["total"] == 1 and [i["doc_id"] for i in got["items"]] == [want.doc_id], status
        assert c.get("/api/kb/items", params={"q": tag, "status": "pending_approval"}).json()["total"] == 0
        assert c.get("/api/kb/items", params={"q": tag, "status": "bogus"}).status_code == 422
    finally:
        c.close()
