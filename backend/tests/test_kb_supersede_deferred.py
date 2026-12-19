"""#1717（#1695 后续）：条目“取代”关系推迟到取代方发布（审核通过）后生效。
草稿导入后旧条目仍为已发布；审核退回后旧条目不变；发布后旧条目才变为已被替代。只用虚拟数据。"""
import uuid

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import controls, importer
from app.kb import review as rv
from app.kb.items import ItemMeta, VersionContent
from app.models import KbItem, KbItemRelation, KbVersion

from .conftest import user_row

TAG = uuid.uuid4().hex[:6].upper()
HEAD = ("layer: L3\ndomain: OPS\nproduct: SOC\ndoc_type: MTD\nstage: 通用\ncapabilities: [管理]\n"
        "source_type: public\nsource_detail: 公开资料：示范\n")


@pytest.fixture(scope="module")
def people():
    return {k: user_row(r) for k, r in {"author": ("knowledge_expert",), "expert": ("knowledge_expert",),
                                        "admin": ("knowledge_admin",)}.items()}


def _publish(people, title: str) -> str:
    with SessionLocal() as db:
        u = {k: db.merge(v) for k, v in people.items()}
        m = ItemMeta(layer="L3", domain="OPS", product="SOC", doc_type="MTD", stage="通用", capabilities=["管理"])
        c = VersionContent(title=title, body=f"## {title}\n\nsample body.", source_type="public",
                           source_detail="公开资料：示范")
        v = rv.new_item(db, u["author"], m, c)
        rv.submit(db, u["author"], v)
        rv.review(db, u["expert"], v, "content", "approve")
        rv.review(db, u["admin"], v, "compliance", "approve")
        return db.get(KbItem, v.item_id).doc_id


def _status(db, doc_id: str) -> tuple[str, str]:
    db.expire_all()
    item = db.scalar(select(KbItem).where(KbItem.doc_id == doc_id))
    cur = db.get(KbVersion, item.current_version_id)
    return cur.status, cur.ref_status


def _import(people, tmp_path, name: str, old: str, *, submit: bool):
    key = f"d1717-{name}-{TAG.lower()}"
    (tmp_path / f"{name}.md").write_text(
        f"---\nkey: {key}\ntitle: D1717-{name.upper()}-{TAG}\n{HEAD}relations:\n  - {{relation: 取代, to: {old}}}\n"
        f"---\n## {name}\n\nsample body {name}.\n", encoding="utf-8")
    with SessionLocal() as db:
        user = db.merge(people["author"])
        (r,) = [x for x in importer.import_dir(db, user, tmp_path, submit=submit) if x.key == key]
        return r


def test_draft_import_keeps_old_published_then_publish_supersedes(people, tmp_path) -> None:
    old = _publish(people, f"D1717-OLD1-{TAG}")
    r = _import(people, tmp_path, "a", old, submit=True)
    assert r.action == "created" and "本条发布后对方才降为已被替代" in r.message
    with SessionLocal() as db:
        assert _status(db, old)[0] == "published" and _status(db, old)[1] != "superseded"
        src = db.scalar(select(KbItem).where(KbItem.doc_id == r.doc_id))
        dst = db.scalar(select(KbItem).where(KbItem.doc_id == old))
        assert db.scalar(select(KbItemRelation.id).where(KbItemRelation.from_item_id == src.id,
                                                         KbItemRelation.to_item_id == dst.id)) is not None
        u = {k: db.merge(v) for k, v in people.items()}
        v = db.get(KbVersion, r.version_id)
        rv.review(db, u["expert"], v, "content", "approve")
        rv.review(db, u["admin"], v, "compliance", "approve")
        assert db.get(KbVersion, r.version_id).status == "published"
        status, ref = _status(db, old)
        assert status == "published" and ref == "superseded"
        item = db.scalar(select(KbItem).where(KbItem.doc_id == old))
        assert db.get(KbVersion, item.current_version_id).ref_replaced_by == r.doc_id


def test_rejected_draft_leaves_old_unchanged(people, tmp_path) -> None:
    old = _publish(people, f"D1717-OLD2-{TAG}")
    r = _import(people, tmp_path, "b", old, submit=True)
    with SessionLocal() as db:
        before = _status(db, old)
        assert before[1] != "superseded"
        u = {k: db.merge(v) for k, v in people.items()}
        rv.review(db, u["expert"], db.get(KbVersion, r.version_id), "content", "reject", "退回：示范")
        assert db.get(KbVersion, r.version_id).status == "rejected"
        assert _status(db, old) == before


def test_unsubmitted_draft_and_manual_relation_on_unpublished_source_deferred(people, tmp_path) -> None:
    old = _publish(people, f"D1717-OLD3-{TAG}")
    r = _import(people, tmp_path, "c", old, submit=False)
    with SessionLocal() as db:
        assert _status(db, old)[1] != "superseded"
        again = controls.relate_items(db, r.doc_id, "取代", old, actor="ke1")   # 管理员接口同样推迟
        assert again["pending"] is True and again["superseded"] is None
        assert _status(db, old)[1] != "superseded"
