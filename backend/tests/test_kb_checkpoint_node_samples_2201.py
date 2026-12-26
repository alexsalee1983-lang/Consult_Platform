"""#2201（AC-onto-06）：检查点下评分标准与证据项节点的虚拟示范 + 平台回归题 N001～N008（程序判定，不调模型）。"""
from __future__ import annotations

import re
from pathlib import Path

import yaml
from sqlalchemy import delete, select

from app.core.db import SessionLocal
from app.kb import controls, ontology
from app.kb import review as rv
from app.kb.items import ItemMeta, VersionContent, create_item
from app.models import KbCheckpointNode, KbControl, KbControlCheckpoint, User

from .conftest import create_user

REPO = Path(__file__).resolve().parents[2]
SAMPLES = REPO / "knowledge" / "samples" / "_checkpoint_nodes"
QUESTIONS = REPO / "knowledge" / "eval" / "checkpoint_nodes.yaml"
VIRTUAL = {"BANK-A", "GRID-B", "MFG-C"}


def _load(p: Path) -> dict:
    return yaml.safe_load(p.read_text(encoding="utf-8"))


def _import(db) -> dict[str, KbControlCheckpoint]:
    controls.import_catalog(db, _load(SAMPLES / "catalog.yaml"))
    db.flush()
    cps = {c.code: c for c in db.scalars(select(KbControlCheckpoint).where(KbControlCheckpoint.code.like("DEMO.%")))}
    for n in _load(SAMPLES / "nodes.yaml")["nodes"]:
        db.add(KbCheckpointNode(checkpoint_id=cps[n["checkpoint"]].id, kind=n["kind"], code=n["code"],
                                version=n["version"], title=n["title"], levels=n.get("levels") or {},
                                accepted_sources=n.get("accepted_sources") or [],
                                validity_months=n.get("validity_months"), status=n["status"]))
    db.commit()
    return cps


def _cleanup(db) -> None:
    db.rollback()
    ids = select(KbControl.id).where(KbControl.code.like("DEMO.%"))
    db.execute(delete(KbCheckpointNode).where(KbCheckpointNode.checkpoint_id.in_(
        select(KbControlCheckpoint.id).where(KbControlCheckpoint.control_id.in_(ids)))))
    db.execute(delete(KbControlCheckpoint).where(KbControlCheckpoint.control_id.in_(ids)))
    db.execute(delete(KbControl).where(KbControl.code.like("DEMO.%")))
    db.commit()


def _golden_public_status(db) -> int:
    author = db.merge(db.scalar(select(User).where(User.username == create_user(("knowledge_expert",))[0])))
    m = ItemMeta(layer="L2", domain="OPS", product="SOC", doc_type="GLD", stage="设计", capabilities=["运营"])
    c = VersionContent(title="示范黄金样例（公开来源）", body="## 做法\n\n虚拟内容。", source_type="public",
                       source_detail="公开资料：示范")
    v = create_item(db, m, c, created_by=author.username)
    v.deid_status = "not_needed"
    db.commit()
    try:
        rv.submit(db, author, v)
    except rv.ReviewError as e:
        return e.status
    return 0


def test_checkpoint_node_samples_and_regression_questions():
    qs = _load(QUESTIONS)
    assert len(qs) >= 6 and len({q["id"] for q in qs}) == len(qs)
    assert all(q.get("id") and q.get("scenario") and q.get("expect") for q in qs)
    raw = (SAMPLES / "nodes.yaml").read_text(encoding="utf-8") + (SAMPLES / "catalog.yaml").read_text(encoding="utf-8")
    with SessionLocal() as db:
        try:
            _import(db)
            rows = db.scalars(select(KbCheckpointNode).join(KbControlCheckpoint).where(
                KbControlCheckpoint.code.like("DEMO.%"))).all()
            cp_code = {c.id: c.code for c in db.scalars(select(KbControlCheckpoint))}
            for q in qs:
                e, chk = q["expect"], q["check"]
                if chk == "versions_coexist":
                    vs = sorted(r.version for r in rows if cp_code[r.checkpoint_id] == e["checkpoint"]
                                and r.code == e["code"])
                    assert vs == e["versions"], q["id"]
                elif chk == "rubric_levels_1_to_5":
                    rub = [r for r in rows if r.kind == "rubric"]
                    assert len(rub) == e["rubric_nodes"], q["id"]
                    for r in rub:
                        assert sorted(r.levels) == ["1", "2", "3", "4", "5"] and all(r.levels.values()), (q["id"], r.code)
                        assert not any(w in " ".join(r.levels.values()) for w in controls.FORBIDDEN)
                elif chk == "evidence_fields":
                    ev = [r for r in rows if r.kind == "evidence"]
                    assert len(ev) == e["evidence_nodes"], q["id"]
                    assert all(r.accepted_sources and isinstance(r.validity_months, int) and r.validity_months > 0
                               for r in ev), q["id"]
                elif chk == "rubric_view_missing":
                    has = {cp_code[r.checkpoint_id] for r in rows if r.kind == "rubric" and r.status == "approved"}
                    cps = tuple(sorted(cp_code[r.checkpoint_id] for r in rows if r.kind == "evidence"))
                    cps = tuple(dict.fromkeys(cps))
                    assert set(e["missing"]) == set(cps) - has and set(e["present"]) <= has, q["id"]
                    sel = ontology.Selected("DEMO", True, 1.0, cps, (), False, rubric=True)
                    base = {"checkpoints": dict.fromkeys(cps, True), "rubrics": dict.fromkeys(has, True)}
                    assert ontology._enough(sel, base) == e["enough_pct"], q["id"]
                elif chk == "rubric_not_tool":
                    assert "评分锚定" not in ontology.TOOLS
                    assert sorted(controls.NODE_KINDS) == e["kinds"], q["id"]
                elif chk == "golden_rejects_public":
                    assert _golden_public_status(db) == e["status"], q["id"]
                elif chk == "virtual_only":
                    found = set(re.findall(r"\b[A-Z]{3,5}-[A-Z]\b", raw))
                    assert found <= VIRTUAL and set(e["clients"]) <= found, q["id"]
                    assert not re.search(r"\d{1,3}(\.\d{1,3}){3}|口令|密码\s*[:：]", raw), q["id"]
                elif chk == "current_version_approved":
                    appr = [r.version for r in rows if cp_code[r.checkpoint_id] == e["checkpoint"]
                            and r.code == e["code"] and r.status == "approved"]
                    assert max(appr) == e["current"], q["id"]
                else:
                    raise AssertionError(f"未知判定 {chk}")
        finally:
            _cleanup(db)
