"""六期 #1671（总成 6.7）：条目关系写入“取代”（A 取代 B）时，B 发布为已被替代、可写率原因“过时”，
复用 affected_items 返回受影响条目与槽位；重复建立幂等；非“取代”关系不触发。审计只记编号与关系类型。"""
import json
import uuid
from datetime import date

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import controls
from app.kb import reconcile as rc
from app.kb import review as rv
from app.kb.items import ItemMeta, VersionContent
from app.models import AuditLog, Job, KbItem, KbItemRelation, KbVersion

from .conftest import user_row

TAG = uuid.uuid4().hex[:6].upper()
CTL = f"SOC.T{TAG}.01"


@pytest.fixture(scope="module")
def people():
    return {k: user_row(r) for k, r in {"author": ("knowledge_expert",), "expert": ("knowledge_expert",),
                                        "admin": ("knowledge_admin",)}.items()}


def _publish(people, title: str, *, slot: str = "") -> str:
    # 标题、正文只用 ASCII：发布的条目留在共享库里，中文单字（如“甲”）会被 test_kb_search 的独特词 OR 检索命中
    with SessionLocal() as db:
        u = {k: db.merge(v) for k, v in people.items()}
        m = ItemMeta(layer="L3", domain="OPS", product="SOC", doc_type="MTD", stage="通用", capabilities=["管理"])
        c = VersionContent(title=title, body=f"## {title}\n\nsample body.", source_type="public",
                           source_detail="公开资料：示范")
        v = rv.new_item(db, u["author"], m, c)
        rv.submit(db, u["author"], v)
        rv.review(db, u["expert"], v, "content", "approve")
        rv.review(db, u["admin"], v, "compliance", "approve")
        item = db.get(KbItem, v.item_id)
        item.control_ids, item.slot = [CTL], slot
        db.commit()
        return item.doc_id


def _current(db, doc_id: str) -> KbVersion:
    item = db.scalar(select(KbItem).where(KbItem.doc_id == doc_id))
    return db.get(KbVersion, item.current_version_id)


def test_supersede_marks_old_item_and_returns_affected(people) -> None:
    new = _publish(people, f"S1671-NEW-{TAG}", slot="s.new")
    old = _publish(people, f"S1671-OLD-{TAG}", slot="s.old")
    with SessionLocal() as db:
        out = controls.relate_items(db, new, "取代", old, actor="ke1")
        assert out["created"] is True and out["superseded"] == old
        v = _current(db, old)
        assert v.ref_status == "superseded" and v.ref_replaced_by == new
        # 可写率原因“过时”：对账要素按 B70 唯一口径判 stale
        item = db.scalar(select(KbItem).where(KbItem.doc_id == old))
        assert rc.supply_of(item, v, date.today(), rc.load_rules()).state == "stale"
        assert rc.REASONS["stale"] == "过时"
        hit = {x["doc_id"]: x for x in out["items"]}
        assert hit[old]["slot"] == "s.old" and hit[old]["controls"] == [CTL]
        assert out["cells"] == [{"product": "SOC", "domain": "OPS"}]
        # 引用被取代条目的下游走 B59 降级链（后台任务）
        job = db.scalar(select(Job).where(Job.kind == "kb.basis_downgrade").order_by(Job.id.desc()))
        assert job is not None and old in json.dumps(job.payload, ensure_ascii=False)
        log = db.scalar(select(AuditLog).where(AuditLog.action == "kb.item_relation").order_by(AuditLog.id.desc()))
        d = json.loads(log.detail)
        assert d["from"] == new and d["to"] == old and d["relation"] == "取代" and d["superseded"] is True
        assert TAG not in log.detail.replace(new, "").replace(old, "")   # 不记标题原文
        vcount = db.query(KbVersion).filter(KbVersion.item_id == item.id).count()

        again = controls.relate_items(db, new, "取代", old, actor="ke1")   # 幂等：不再建关系、不再发新版本
        assert again["created"] is False
        assert db.query(KbItemRelation).filter(KbItemRelation.relation == "取代",
                                               KbItemRelation.to_item_id == item.id).count() == 1
        assert db.query(KbVersion).filter(KbVersion.item_id == item.id).count() == vcount


def test_other_relation_does_not_supersede(people) -> None:
    a = _publish(people, f"S1671-IMPL-{TAG}")
    b = _publish(people, f"S1671-IMPLD-{TAG}")
    with SessionLocal() as db:
        out = controls.relate_items(db, a, "实施", b, actor="ke1")
        assert out["created"] is True and out["superseded"] is None and out["items"] == []
        assert _current(db, b).ref_status != "superseded"


def test_bad_relation_rejected(people) -> None:
    a = _publish(people, f"S1671-A-{TAG}")
    with SessionLocal() as db:
        with pytest.raises(controls.ControlDataError):
            controls.relate_items(db, a, "等价", a, actor="ke1")
        with pytest.raises(controls.ControlDataError):
            controls.relate_items(db, a, "取代", a, actor="ke1")
        with pytest.raises(controls.ControlDataError):
            controls.relate_items(db, a, "取代", "KB-999999", actor="ke1")
