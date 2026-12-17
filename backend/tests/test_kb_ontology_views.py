"""六期 O2、O3（#1584，总成 v3.5 6.9、6.0 第 2 条）：视角字段、条目关系、检查点节点、换版降待复核并列出受影响条目。"""
from __future__ import annotations

import secrets
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.core.migrate import alembic_config, upgrade_to_head
from app.kb import controls
from app.models import (KbCheckpointNode, KbControl, KbControlCheckpoint, KbControlMapping, KbFramework, KbItem,
                        KbItemRelation, KbVersion)

CATALOG = {"version": "o0", "controls": [
    {"id": "TSO.ORG.01", "name": "职责与编制", "product": "SOC", "domain": "组织与人员",
     "checkpoints": [{"id": "a", "objective": "已书面明确值班岗位职责", "methods": ["examine"]}]}]}
MAPPINGS = {"catalog_version": "o0",
            "frameworks": {"TSOFW": {"name": "测试依据", "version": "2019"},
                           "TSOCMM": {"name": "测试能力目录", "version": "v0", "view_kind": "能力", "basis": False}},
            "mappings": {"TSO.ORG.01": [{"fw": "TSOFW", "clause": "8.1.4", "rel": "交集", "strength": 6},
                                        {"fw": "TSOCMM", "clause": "B1.2", "rel": "子集", "strength": 5}]}}


@pytest.fixture()
def db():
    s = SessionLocal()
    yield s
    s.rollback()
    ids = select(KbControl.id).where(KbControl.code.like("TSO.%"))
    s.execute(delete(KbControlMapping).where(KbControlMapping.control_id.in_(ids)))
    s.execute(delete(KbCheckpointNode).where(KbCheckpointNode.checkpoint_id.in_(
        select(KbControlCheckpoint.id).where(KbControlCheckpoint.control_id.in_(ids)))))
    s.execute(delete(KbControlCheckpoint).where(KbControlCheckpoint.control_id.in_(ids)))
    s.execute(delete(KbControl).where(KbControl.code.like("TSO.%")))
    for code in ("TSOFW", "TSOCMM"):
        s.execute(delete(KbFramework).where(KbFramework.code == code, KbFramework.superseded_by_id.is_not(None)))
        s.execute(delete(KbFramework).where(KbFramework.code == code))
    s.commit()
    s.close()


def _item(db, control_ids: list[str]) -> KbItem:
    item = KbItem(doc_id=f"KB-O3{secrets.token_hex(4)}", layer="L3", domain="OPS", product="SOC", doc_type="MTD",
                  stage="通用", control_ids=control_ids)
    db.add(item)
    db.flush()
    v = KbVersion(item_id=item.id, version=1, status="published", title="值班职责做法", body="## 做法\n\n虚拟内容。",
                  source_type="expert")
    db.add(v)
    db.flush()
    item.current_version_id = v.id
    return item


def test_import_records_view_kind_and_basis(db):
    controls.import_catalog(db, CATALOG, MAPPINGS)
    db.commit()
    fw = {f.code: f for f in db.scalars(select(KbFramework).where(KbFramework.code.in_(("TSOFW", "TSOCMM"))))}
    assert (fw["TSOFW"].view_kind, fw["TSOFW"].basis) == ("依据", True)
    assert (fw["TSOCMM"].view_kind, fw["TSOCMM"].basis) == ("能力", False)
    views = {v["kind"]: v for v in controls.view_catalog(db)}
    assert set(views) == {"依据", "能力"}
    assert any(f["code"] == "TSOCMM" and f["mappings"] == 1 for f in views["能力"]["frameworks"])


def test_unknown_view_kind_rejected(db):
    bad = {**MAPPINGS, "frameworks": {**MAPPINGS["frameworks"], "TSOFW": {"name": "x", "version": "1", "view_kind": "威胁"}}}
    with pytest.raises(controls.ControlDataError, match="视角"):
        controls.import_catalog(db, CATALOG, bad)


def test_basis_supersede_marks_review_pending_and_lists_items(db):
    controls.import_catalog(db, CATALOG, MAPPINGS)
    hit = _item(db, ["TSO.ORG.01.a"])
    miss = _item(db, ["TSO.XXX.09"])
    db.commit()
    impact = controls.supersede_framework(db, "TSOFW", "2019", new_version="2025", new_name="测试依据 2025")
    db.commit()
    assert [m["status"] for m in impact["mappings"]] == [controls.REVIEW_PENDING]
    assert "verified_on" in impact["mappings"][0]
    docs = [i["doc_id"] for i in impact["items"]]
    assert hit.doc_id in docs and miss.doc_id not in docs
    new = db.scalar(select(KbFramework).where(KbFramework.code == "TSOFW", KbFramework.version == "2025"))
    assert new.view_kind == "依据" and new.basis
    db.execute(text("UPDATE kb_items SET current_version_id = NULL WHERE doc_id IN (:a, :b)"),
               {"a": hit.doc_id, "b": miss.doc_id})
    db.execute(delete(KbVersion).where(KbVersion.item_id.in_((hit.id, miss.id))))
    db.execute(delete(KbItem).where(KbItem.id.in_((hit.id, miss.id))))
    db.commit()


def test_method_reference_supersede_keeps_mapping_status(db):
    controls.import_catalog(db, CATALOG, MAPPINGS)
    db.commit()
    impact = controls.supersede_framework(db, "TSOCMM", "v0", new_version="v1", new_name="测试能力目录 v1")
    assert [m["status"] for m in impact["mappings"]] == ["draft"]


def test_checkpoint_nodes_versioned(db):
    controls.import_catalog(db, CATALOG)
    db.flush()
    cp = db.scalar(select(KbControlCheckpoint).where(KbControlCheckpoint.code == "TSO.ORG.01.a"))
    db.add(KbCheckpointNode(checkpoint_id=cp.id, kind="rubric", code="R1", title="值班职责成熟度",
                            levels={str(i): f"第 {i} 级判据" for i in range(1, 6)}))
    db.add(KbCheckpointNode(checkpoint_id=cp.id, kind="evidence", code="E1", title="岗位职责文件",
                            accepted_sources=["制度文件", "排班表"], validity_months=12))
    db.add(KbCheckpointNode(checkpoint_id=cp.id, kind="rubric", code="R1", version=2, title="值班职责成熟度"))
    db.commit()
    rows = db.scalars(select(KbCheckpointNode).where(KbCheckpointNode.checkpoint_id == cp.id)).all()
    assert sorted((r.kind, r.code, r.version) for r in rows) == [("evidence", "E1", 1), ("rubric", "R1", 1),
                                                                ("rubric", "R1", 2)]
    assert set(controls.NODE_KINDS) == {"rubric", "evidence"}


def test_migration_moves_ref_replaces_into_relations(tmp_path: Path):
    eng = create_engine(f"sqlite:///{tmp_path / 'o2.db'}")
    upgrade_to_head(eng)
    with Session(eng) as s:
        for i, (code, repl) in enumerate((("GB/T 0001-2025", "GB/T 0001-2019"), ("GB/T 0001-2019", ""),
                                          ("JR/T 9-2024", "某旧文件")), start=1):
            item = KbItem(id=i, doc_id=f"KB-00000{i}", layer="L4", domain="CMP", product="GEN", doc_type="SRC",
                          stage="通用")
            s.add(item)
            s.flush()
            v = KbVersion(item_id=i, version=1, status="published", title="t", body="b", source_type="public",
                          ref_code=code, ref_replaces=repl)
            s.add(v)
            s.flush()
            item.current_version_id = v.id
        s.commit()
    with eng.begin() as conn:
        command.downgrade(alembic_config(conn, "kb"), "k0032_kb_version_rev")
        command.upgrade(alembic_config(conn, "kb"), "head")
        rows = conn.execute(text("SELECT from_item_id, relation, to_item_id, to_ref, source FROM kb_item_relations "
                                 "ORDER BY from_item_id")).all()
    eng.dispose()
    assert [tuple(r) for r in rows] == [(1, "取代", 2, "GB/T 0001-2019", "migrated"),
                                        (3, "取代", None, "某旧文件", "migrated")]
    assert KbItemRelation.__tablename__ == "kb_item_relations"
    assert controls.ITEM_RELATIONS == ("实施", "佐证", "细化", "取代")
