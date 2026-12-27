# ruff: noqa: F811  (fixtures batch_root、kb_admin 从 test_kb_batches 导入复用)
"""六期 #1689（v10 走查后续）：缺口需求定义、缺口批量转派 / 退回、知识批次回滚。只用虚拟缺口键与样例条目。"""
import json
import secrets
from datetime import date

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import batches, gap_board, gap_plan, labels
from app.main import app
from app.models import AuditLog, KbGap, KbItem
from app.models.kb import KbHealthSnapshot
from app.services import storage

from .conftest import create_user, logged_in_client
from .test_kb_batches import _drain, batch_root, kb_admin  # noqa: F401


@pytest.fixture
def fake_storage(monkeypatch):
    objs: dict[str, bytes] = {}
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "put", lambda area, key, data, content_type="": objs.__setitem__(f"{area}:{key}", data))
    return objs


def _gap(**kw) -> int:
    with SessionLocal() as db:
        g = KbGap(gap_key=f"g1689-{secrets.token_hex(4)}", status="open", kinds={"business": 1}, **kw)
        db.add(g)
        db.commit()
        return g.id


def _audits(action: str) -> list[dict]:
    with SessionLocal() as db:
        return [json.loads(a.detail) for a in db.scalars(select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.id))]


# ---- 需求定义 ----

def test_define_turns_gap_to_agent_draft_and_keeps_it_there(kb_admin, fake_storage):
    c, _ = kb_admin
    gid = _gap(route="extract", assignee="vx_1689")
    ask = "给出改造前准备的 5 个步骤，每步对应依据条款"
    r = c.post(f"/api/kb/gaps/{gid}/define", json={"ask": ask, "scoring": "new"})
    assert r.status_code == 200, r.text
    assert r.json()["fix"] == "Agent 起草"
    with SessionLocal() as db:
        g = db.get(KbGap, gid)
        assert (g.route, g.assignee) == ("draft", "") and g.kinds["define"] == 1
        assert gap_board.owner(g) == "agent"
        gap_plan.route(db, date(2026, 12, 19))                   # 每周去向计划不把它改回派人
        assert db.get(KbGap, gid).route == "draft"
    saved = json.loads(fake_storage[f"knowledge:gap-req/{gid}.json"])
    assert saved["ask"] == ask and saved["scoring"] == "new"
    d = next(a for a in _audits("kb.gap_define") if a["gap"] == gid)
    assert d["ask_len"] == len(ask) and ask not in json.dumps(d, ensure_ascii=False)   # 审计不记原文


@pytest.mark.parametrize(("body", "status"), [
    ({"ask": "  "}, 400),
    ({"ask": "写清步骤", "scoring": "other"}, 400),
    ({"ask": "管理口令 password=Abc12345!"}, 400),              # 机密级不收
])
def test_define_rejects_bad_input(kb_admin, fake_storage, body, status):
    c, _ = kb_admin
    gid = _gap()
    assert c.post(f"/api/kb/gaps/{gid}/define", json=body).status_code == status
    assert not fake_storage


def test_define_unknown_or_closed_gap_404(kb_admin, fake_storage):
    c, _ = kb_admin
    gid = _gap()
    with SessionLocal() as db:
        db.get(KbGap, gid).status = "closed"
        db.commit()
    assert c.post(f"/api/kb/gaps/{gid}/define", json={"ask": "x"}).status_code == 404
    assert c.post("/api/kb/gaps/99999999/define", json={"ask": "x"}).status_code == 404


@pytest.mark.parametrize("roles", [("knowledge_expert",), ("project_lead",)])
def test_gap_ops_only_knowledge_admin(roles):
    gid = _gap()
    c = logged_in_client(app, create_user(roles))
    try:
        assert c.post(f"/api/kb/gaps/{gid}/define", json={"ask": "x"}).status_code == 403
        assert c.post("/api/kb/gaps/batch", json={"ids": [gid], "action": "return", "reason": "x"}).status_code == 403
        assert c.get("/api/kb/gaps/assignees").status_code == 403
    finally:
        c.__exit__(None, None, None)


# ---- 批量转派 / 退回 ----

def test_batch_reassign_to_expert(kb_admin):
    c, _ = kb_admin
    expert = create_user(("knowledge_expert",))[0]
    a, b = _gap(route="extract", assignee="vx_old"), _gap(route="solicit")
    people = c.get("/api/kb/gaps/assignees").json()["people"]
    assert any(p["username"] == expert and "知识专家" in p["roles"] for p in people)
    r = c.post("/api/kb/gaps/batch", json={"ids": [a, b, 99999999], "action": "reassign", "to": expert})
    assert r.status_code == 200, r.text
    assert r.json() == {"done": sorted([a, b]), "skipped": [99999999]}
    with SessionLocal() as db:
        assert {db.get(KbGap, a).assignee, db.get(KbGap, b).assignee} == {expert}


def test_batch_reassign_rejects_non_reviewer(kb_admin):
    c, _ = kb_admin
    consultant = create_user(("consultant",))[0]
    gid = _gap()
    assert c.post("/api/kb/gaps/batch", json={"ids": [gid], "action": "reassign", "to": consultant}).status_code == 400
    assert c.post("/api/kb/gaps/batch", json={"ids": [gid], "action": "reassign", "to": "no_such"}).status_code == 400


def test_batch_return_needs_reason_and_clears_assignee(kb_admin):
    c, _ = kb_admin
    gid = _gap(route="extract", assignee="vx_back")
    assert c.post("/api/kb/gaps/batch", json={"ids": [gid], "action": "return", "reason": " "}).status_code == 400
    reason = "这题问法不对，先补需求定义"
    r = c.post("/api/kb/gaps/batch", json={"ids": [gid], "action": "return", "reason": reason})
    assert r.status_code == 200 and r.json()["done"] == [gid]
    with SessionLocal() as db:
        g = db.get(KbGap, gid)
        assert g.assignee == "" and "vx_back" in g.passed
    d = [a for a in _audits("kb.gap_batch") if a["op"] == "return"][-1]
    assert d["reason_len"] == len(reason) and reason not in json.dumps(d, ensure_ascii=False)
    assert c.post("/api/kb/gaps/batch", json={"ids": [gid], "action": "archive"}).status_code == 400


# ---- 回滚批次 ----

def test_rollback_archives_created_items_rescores_and_can_undo(batch_root, kb_admin):
    _, tag = batch_root
    c, _ = kb_admin
    job_id = c.post("/api/kb/batches", json={"kind": "import", "path": "2026-11-samples"}).json()["job_id"]
    _drain()
    listed = next(b for b in c.get("/api/kb/batches").json() if b["job_id"] == job_id)
    assert listed["rollback"] is True and listed["rolled_back"] is False
    assert c.post(f"/api/kb/batches/{job_id}/rollback", json={"reason": " "}).status_code == 400

    reason = "评测发现依据层引用错位"
    r = c.post(f"/api/kb/batches/{job_id}/rollback", json={"reason": reason})
    assert r.status_code == 200, r.text
    assert r.json()["withdrawn"] == 10
    with SessionLocal() as db:
        item = db.scalar(select(KbItem).where(KbItem.import_key == f"{tag}-soc-night-duty"))
        assert item.id in labels.archived_ids(db)
        assert db.scalar(select(KbHealthSnapshot).where(KbHealthSnapshot.snap_date == date.today())) is not None
    d = next(a for a in _audits(batches.ROLLBACK_ACTION) if a["job_id"] == job_id)
    assert d["count"] == 10 and reason not in json.dumps(d, ensure_ascii=False)
    listed = next(b for b in c.get("/api/kb/batches").json() if b["job_id"] == job_id)
    assert listed["rolled_back"] is True
    assert c.post(f"/api/kb/batches/{job_id}/rollback", json={"reason": reason}).status_code == 409

    r = c.post(f"/api/kb/batches/{job_id}/rollback/undo")
    assert r.status_code == 200 and r.json()["restored"] == 10
    with SessionLocal() as db:
        assert item.id not in labels.archived_ids(db)
    assert next(b for b in c.get("/api/kb/batches").json() if b["job_id"] == job_id)["rolled_back"] is False
    assert c.post(f"/api/kb/batches/{job_id}/rollback/undo").status_code == 404


def test_rollback_unknown_or_eval_batch_404(batch_root, kb_admin):
    c, _ = kb_admin
    job_id = c.post("/api/kb/batches", json={"kind": "eval", "path": "eval/samples.yaml"}).json()["job_id"]
    _drain()
    assert c.post(f"/api/kb/batches/{job_id}/rollback", json={"reason": "x"}).status_code == 404
    assert c.post("/api/kb/batches/99999999/rollback", json={"reason": "x"}).status_code == 404
