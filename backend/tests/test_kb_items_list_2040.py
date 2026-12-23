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
        rows = {i["doc_id"]: i for i in r.json()}
        assert set(rows) == {h.doc_id for h in hits}
        one = rows[hits[0].doc_id]
        assert one["citations"] == 0 and one["archive_candidate"] is False   # 新建条目不满 180 天，不是归档候选
        assert one["state"] == "现行" and one["superseded"] is False
        assert one["source"].startswith(("专家萃取", "项目沉淀", "公开资料", "公司内部制度改造"))
        p2 = c.get("/api/kb/items", params={"q": tag, "limit": 2, "offset": 2})
        assert p2.headers["X-Total-Count"] == "3" and len(p2.json()) == 1
        assert c.get("/api/kb/items", params={"limit": 501}).status_code == 422
        assert c.get("/api/kb/items", params={"q": tag, "offset": 9}).json() == []
    finally:
        c.close()
