"""六期 #2378：知识中心动作表（总成 v3.5 6.10）前置条件与可见角色的虚拟样例与评测题校验。

校验：yaml 结构、样例与题一一对应、只含虚拟客户、资质用语为 0、无禁用旧词；
并用现有函数核 expect：每条前置条件一正一反、非可见角色的 403 / 404 / 不显示、审计只记哈希与条数（含原文即判错）。
"""
from __future__ import annotations

import json
import re
import secrets
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.core import audit
from app.core.config import get_settings
from app.core.db import SessionLocal, utcnow
from app.core.errors import ServiceError
from app.core.yamlx import yaml_load
from app.kb import acquisition as acq
from app.kb import batches, gap_ops, gap_pool
from app.kb import cite_archive as ca
from app.kb import review as rv
from app.kb.items import ItemMeta, VersionContent
from app.main import app
from app.models import AuditLog, KbItem, User
from app.project import capacity_trade, doc_templates as dt, my_tasks as mt
from app.project import quality
from tests.conftest import create_user, logged_in_client
from tests.test_kb_feedback import _project, _publish, _write, people  # noqa: F401
from tests.test_pack_terms import _banned, _hits

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "knowledge/samples/_action_table"
EVAL = ROOT / "knowledge/eval/action_table.yaml"
CUSTOMERS = {"BANK-A", "GRID-B", "MFG-C"}
HEAD_KEYS = {"sample", "client", "product", "check", "spec", "why"}
CHECKS = {"self_approve", "self_review", "source_confirm", "source_held", "archive", "capacity", "batch_select",
          "rollback", "prev_step", "visibility", "audit_raw"}
CODE_RE = re.compile(r"\b[A-Z]{2,6}-[A-Z]\b")


def _samples() -> dict[str, dict]:
    out = {}
    for p in sorted(DIR.glob("act-*.md")):
        _, head, body = p.read_text(encoding="utf-8").split("---\n", 2)
        h = yaml_load(head)
        assert set(h) == HEAD_KEYS and h["sample"] == p.stem, p.name
        assert "虚拟" in body and h["check"] in CHECKS and h["client"] in CUSTOMERS, p.name
        out[p.stem] = h
    return out


SS = _samples()


def _cases(check: str) -> list[tuple[dict, dict]]:
    cs = yaml_load(EVAL.read_text(encoding="utf-8"))
    return [(c, SS[c["sample"]]["spec"]) for c in cs if c["check"] == check]


def _status(fn, *a: Any, **kw: Any) -> int:
    try:
        fn(*a, **kw)
    except (ServiceError, rv.ReviewError) as e:
        return e.status
    return 200


def _user(db, name: str) -> User:
    return db.scalar(select(User).where(User.username == name))


def _last_audit(action: str, actor: str) -> dict:
    with SessionLocal() as db:
        row = db.scalars(select(AuditLog).where(AuditLog.action == action, AuditLog.actor == actor)
                         .order_by(AuditLog.id.desc()).limit(1)).first()
        assert row is not None, action
        return json.loads(row.detail or "{}")


def audit_ok(detail: dict, raw: str) -> bool:
    """评测口径（红线 4）：审计明细里出现原文即判错。"""
    return raw not in json.dumps(detail, ensure_ascii=False)


def test_structure_and_virtual_only() -> None:
    cs = yaml_load(EVAL.read_text(encoding="utf-8"))
    assert len(SS) >= 20 and len(cs) == len(SS)
    assert {h["check"] for h in SS.values()} == CHECKS and {h["client"] for h in SS.values()} == CUSTOMERS
    assert len({c["id"] for c in cs}) == len(cs) and {c["sample"] for c in cs} == set(SS)
    for c in cs:
        assert set(c) == {"id", "check", "sample", "expect", "note"} and c["note"], c["id"]
        assert c["check"] == SS[c["sample"]]["check"], c["id"]
    for f in [*DIR.iterdir(), EVAL]:
        text = f.read_text(encoding="utf-8")
        assert set(CODE_RE.findall(text)) <= CUSTOMERS, f.name
        assert quality.qualification_hits(text) == 0, f.name
    assert not _hits([*DIR.iterdir(), EVAL], _banned())


def test_self_approve(people) -> None:  # noqa: F811
    """我的任务 认可卡：不认可自己的（rv.review 内容审核）。"""
    for c, s in _cases("self_approve"):
        with SessionLocal() as db:
            u = {k: _user(db, v[0]) for k, v in people.items()}
            m = ItemMeta(layer="L2", domain="OPS", product="SOC", doc_type="TPL", stage="设计", capabilities=["管理"])
            title = f"ACT{secrets.token_hex(4)}"
            v = rv.new_item(db, u["author"], m, VersionContent(title=title, body=f"## {title}\n\n示范做法。",
                                                               source_type="public", source_detail="公开资料：示范"))
            rv.submit(db, u["author"], v)
            who = u["author"] if s["reviewer"] == "author" else u["expert"]
            assert _status(rv.review, db, who, v, "content", "approve") == c["expect"]["status"], c["id"]
        if "reason" in c["expect"]:
            log = _last_audit("kb.review", people["author"][0])
            assert log.get("reason") == c["expect"]["reason"], c["id"]


@pytest.fixture
def templates(monkeypatch):
    items: list[dict] = []
    monkeypatch.setattr(dt, "_require_storage", lambda: None)
    monkeypatch.setattr(dt, "_index", lambda: items)
    monkeypatch.setattr(dt, "_save_index", lambda _: None)
    return items


def _layout(templates: list[dict], stage: str, uploader: str) -> int:
    vid = len(templates) + 1
    templates.append({"id": vid, "status": dt.PENDING, "stage": stage, "layout_change": True,
                      "uploaded_by": uploader, "reviewed_by": "" if stage == dt.CANDIDATE else "admin-virtual"})
    return vid


@pytest.mark.parametrize("check", ["self_review", "prev_step"])
def test_layout_ack(templates, check: str) -> None:
    """版式认可：作者不能自审；版本与审批：前一环（知识管理员审）已过才认可。"""
    uploader, other = create_user(("knowledge_expert",)), create_user(("knowledge_expert",))
    for c, s in _cases(check):
        vid = _layout(templates, s["stage"], uploader[0])
        acker = uploader if s.get("acker") == "uploader" else other
        with SessionLocal() as db:
            try:
                dt.expert_ack(db, _user(db, acker[0]), vid)
                got, text = 200, ""
            except dt.TemplateError as e:
                got, text = e.status, e.detail
        assert got == c["expect"]["status"], c["id"]
        assert c["expect"].get("text", "") in text, c["id"]


def test_source_confirm() -> None:
    """来源确认仅新来源：白名单外进确认，白名单内直接采集；待法务挂起不重排；付费标准走决定采购卡。"""
    wl = ("https://std.example.org/known/",)
    for c, s in _cases("source_confirm"):
        plan = acq.plan_week([acq.Gap(key=s["key"], kinds={"external": 1}, events=[])], utcnow().date(),
                             thresholds={}, whitelist=wl, cap=10)
        lane = "confirm" if plan.confirm else "direct" if plan.direct else "other"
        assert acq.in_whitelist(s["key"], wl) == s["whitelisted"] and lane == c["expect"]["lane"], c["id"]
    for c, s in _cases("source_held"):
        x = c["expect"]
        assert (s["plan"] in gap_pool.HELD) == x["held"] and list(gap_pool.DECISIONS) == x["decisions"], c["id"]
        assert mt.KINDS[s["paid_kind"]] == x["paid_card"], c["id"]


def test_archive(people) -> None:  # noqa: F811
    code, member = _project()
    for c, s in _cases("archive"):
        doc = _publish(people, f"ACT{secrets.token_hex(4)} {c['id']}")
        with SessionLocal() as db:
            item = db.scalar(select(KbItem).where(KbItem.doc_id == doc))
            item.created_at = utcnow() - timedelta(days=s["age_days"])
            db.commit()
        if s["cites"]:
            _write(code, member, 1, f"现状 [{doc}]。", agent="report-writer")
        with SessionLocal() as db:
            assert (doc in {x["doc_id"] for x in ca.candidates(db)}) == c["expect"]["candidate"], c["id"]


def test_capacity() -> None:
    """专家容量超 16 小时（960 分钟）才出取舍卡。"""
    for c, s in _cases("capacity"):
        assert get_settings().tasks_expert_week_minutes == c["expect"]["cap"], c["id"]
        ranked = [mt.Task(kind="kb_content", ref_id=i, title="虚拟", link="", demand=s["demand"])
                  for i in range(s["count"])]
        over = [t for t in capacity_trade.overflow(ranked, c["expect"]["cap"]) if capacity_trade.affects(t)]
        assert bool(over) == c["expect"]["overflow"], c["id"]


def test_batch_select(people) -> None:  # noqa: F811
    """批量条已选 ≥1；审计只记条数、编号清单哈希、理由哈希。"""
    for c, s in _cases("batch_select"):
        reason = s.get("reason", "虚拟理由")
        ids = [10**9 + i for i in range(s["ids"])]
        with SessionLocal() as db:
            admin = _user(db, people["admin"][0])
            assert _status(gap_ops.batch, db, admin, ids, "return", reason=reason) == c["expect"]["status"], c["id"]
        if "audit" in c["expect"]:
            log = _last_audit("kb.gap_batch", people["admin"][0])
            assert set(c["expect"]["audit"]) <= set(log) and log["reason_hash"] == audit.digest(reason), c["id"]
            assert audit_ok(log, reason), c["id"]


def test_rollback(people, monkeypatch) -> None:  # noqa: F811
    """批次“回滚”仅已发布批次；审计只记批次号、条数、理由长度与哈希。"""
    monkeypatch.setattr(batches, "_rescore", lambda *a, **k: None)
    for c, s in _cases("rollback"):
        reason = s.get("reason", "虚拟理由")
        job = 10**9 + secrets.randbelow(10**6)
        if s["published"]:
            doc = _publish(people, f"ACT{secrets.token_hex(4)} {c['id']}")
            monkeypatch.setattr(batches, "_import_doc_ids", lambda db, j, d=doc: [d])
            monkeypatch.setattr(batches, "_rolled", lambda db: {})
        else:
            monkeypatch.setattr(batches, "_import_doc_ids", lambda db, j: None)
        with SessionLocal() as db:
            admin = _user(db, people["admin"][0])
            assert _status(batches.rollback, db, admin, job, reason) == c["expect"]["status"], c["id"]
        if "audit" in c["expect"]:
            log = _last_audit(batches.ROLLBACK_ACTION, people["admin"][0])
            assert set(c["expect"]["audit"]) <= set(log) and log["job_id"] == job, c["id"]
            assert log["reason_hash"] == audit.digest(reason) and audit_ok(log, reason), c["id"]


def test_visibility() -> None:
    """非可见角色：知识管理员专属接口 403（带提示文案），取舍卡不显示，非项目成员 404。"""
    for c, s in _cases("visibility"):
        x, user = c["expect"], create_user((s["role"],))
        if s["route"] == "capacity_trade":
            with SessionLocal() as db:
                assert len(capacity_trade.tasks(db, _user(db, user[0]))) == x["cards"], c["id"]
            continue
        with logged_in_client(app, user) as cl:
            if s["route"] == "gap_batch":
                r = cl.post("/api/kb/gaps/batch", json={"ids": [1], "action": "return", "reason": "虚拟理由"})
            elif s["route"] == "rollback":
                r = cl.post("/api/kb/batches/1/rollback", json={"reason": "虚拟理由"})
            else:
                code, _ = _project()
                r = cl.get(f"/api/projects/{code}/kb-feedback", params={"deliverable": "D4", "seq": 1, "version": 1})
        assert r.status_code == x["status"], (c["id"], r.text)
        assert x.get("text", "") in r.json().get("detail", ""), c["id"]


def test_audit_raw_judge() -> None:
    """评测口径：审计含原文即判错，只有哈希与条数判对。"""
    for c, s in _cases("audit_raw"):
        assert audit_ok(s["detail"], s["raw"]) == c["expect"]["ok"], c["id"]

