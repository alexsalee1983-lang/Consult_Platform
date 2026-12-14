"""六期 #1432（A190 第 2 批）全局搜索：一个只读接口搜本人可见的交付件、证据和知识条目。
非成员项目的交付件、证据一律不出现（红线 6）；受限条目按 review.can_view；只用虚拟数据。"""
import secrets

from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import review as rv
from app.kb.items import ItemMeta, VersionContent
from app.main import app
from app.models import Deliverable, Evidence, Project, User

from .conftest import create_user, logged_in_client


def _project_with(tag: str) -> str:
    code = f"GS-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard")
        p.deliverables = [Deliverable(code="D4", title=f"现状评估报告{tag}")]
        db.add(p)
        db.flush()
        db.add(Evidence(project_id=p.id, code="O-01", kind="observation", seq=1, title=f"值班室巡查{tag}", created_by="t"))
        db.add(Evidence(project_id=p.id, code="O-02", kind="observation", seq=2, title=f"已删除{tag}", created_by="t",
                        deleted_by="t", deleted_at=p.created_at))
        db.commit()
    return code


def _publish(title: str, restricted: bool = False) -> str:
    names = [create_user(r)[0] for r in (("knowledge_expert",), ("knowledge_expert",), ("knowledge_admin",))]
    with SessionLocal() as db:
        expert, expert2, admin = [db.scalar(select(User).where(User.username == n)) for n in names]
        v = rv.new_item(db, expert, ItemMeta(layer="L4", domain="OPS", product="GEN", doc_type="REF", stage="通用",
                                             capabilities=["运营"], visible_roles=["admin"] if restricted else ["consultant"],
                                             classification="restricted" if restricted else "internal"),
                        VersionContent(title=title, body="## 样例\n\n虚拟正文。", source_type="public", source_detail="公开资料",
                                       ref_document="搜索测试标准", ref_version="2019", ref_status="current"))
        rv.submit(db, expert, v)
        rv.review(db, expert2, v, "content", "approve")
        rv.review(db, admin, v, "compliance", "approve")
        db.refresh(v)
        return v.item.doc_id


def test_search_members_only_and_kb_visibility():
    tag = secrets.token_hex(3)
    code = _project_with(tag)
    doc = _publish(f"全局搜索条目{tag}")
    hidden = _publish(f"全局搜索受限{tag}", restricted=True)
    with logged_in_client(app, create_user(("consultant",), {code: "member"})) as c:
        r = c.get("/api/search", params={"q": tag})
        assert r.status_code == 200
        body = r.json()
        assert [(x["project"], x["code"]) for x in body["deliverables"]] == [(code, "D4")]
        assert [(x["project"], x["code"], x["kind"]) for x in body["evidences"]] == [(code, "O-01", "observation")]   # 已删除的不出
        assert [x["doc_id"] for x in body["kb_items"]] == [doc]                                                     # 受限条目顾问看不到
        assert body["kb_items"][0]["title"] == f"全局搜索条目{tag}"
        assert c.get("/api/search", params={"q": doc}).json()["kb_items"][0]["doc_id"] == doc                     # 按编号也能搜
        assert c.get("/api/search", params={"q": code.lower()}).json()["deliverables"]                              # 项目代号、不分大小写
        assert c.get("/api/search", params={"q": " "}).json() == {"deliverables": [], "evidences": [], "kb_items": []}
    with logged_in_client(app, create_user(("consultant",))) as c:                                                 # 非成员：项目侧一条不出
        body = c.get("/api/search", params={"q": tag}).json()
        assert body["deliverables"] == [] and body["evidences"] == []
        assert [x["doc_id"] for x in body["kb_items"]] == [doc]
    with logged_in_client(app, create_user(("knowledge_expert",))) as c:
        assert {x["doc_id"] for x in c.get("/api/search", params={"q": tag}).json()["kb_items"]} == {doc, hidden}


def test_search_requires_business_role():
    with logged_in_client(app, create_user(("sys_admin",))) as c:
        assert c.get("/api/search", params={"q": "x"}).status_code == 403
