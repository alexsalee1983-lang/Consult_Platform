"""六期 #2223：手工回滚（B6）与归档候选（B9）的虚拟样例与评测题校验（总成 v3.5 6.5、6.10）。

校验：yaml 结构、样例与题一一对应、只含虚拟客户、资质用语为 0、无禁用旧词；
并用现有函数核 expect：cite_archive.candidates / confirm、batches.rollback 理由必填与审计哈希、ingest_run.RESOLVE_DECISIONS。
"""
from __future__ import annotations

import re
import secrets
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select

from app.core import audit
from app.core.db import SessionLocal, utcnow
from app.core.yamlx import yaml_load
from app.kb import batches, ingest_run
from app.kb import cite_archive as ca
from app.models import KbItem, User
from app.project import quality
from tests.test_kb_feedback import _message, _project, _publish, _write, people  # noqa: F401
from tests.test_pack_terms import _banned, _hits

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "knowledge/samples/_archive_rollback"
EVAL = ROOT / "knowledge/eval/archive_rollback.yaml"
CUSTOMERS = {"BANK-A", "GRID-B", "MFG-C"}
HEAD_KEYS = {"sample", "client", "product", "check", "spec", "why"}
CHECKS = {"archive", "archive_batch", "rollback", "rollback_audit", "rollback_flow", "exception_actions"}
CODE_RE = re.compile(r"\b[A-Z]{2,6}-[A-Z]\b")


def _samples() -> dict[str, dict]:
    out = {}
    for p in sorted(DIR.glob("arb-*.md")):
        _, head, body = p.read_text(encoding="utf-8").split("---\n", 2)
        h = yaml_load(head)
        assert set(h) == HEAD_KEYS and h["sample"] == p.stem, p.name
        assert "虚拟" in body and h["check"] in CHECKS and h["client"] in CUSTOMERS, p.name
        out[p.stem] = h
    return out


def _cases(check: str | None = None) -> list[dict]:
    cs = yaml_load(EVAL.read_text(encoding="utf-8"))
    return [c for c in cs if check is None or c["check"] == check]


def _age(doc_id: str, days: int) -> None:
    with SessionLocal() as db:
        item = db.scalar(select(KbItem).where(KbItem.doc_id == doc_id))
        item.created_at = utcnow() - timedelta(days=days)
        db.commit()


def test_structure_and_virtual_only() -> None:
    ss, cs = _samples(), _cases()
    assert len(ss) >= 8 and len(cs) >= 8
    assert {h["check"] for h in ss.values()} == CHECKS and {h["client"] for h in ss.values()} == CUSTOMERS
    assert len({c["id"] for c in cs}) == len(cs)
    assert {c["sample"] for c in cs} == set(ss)
    for c in cs:
        assert set(c) == {"id", "check", "sample", "expect", "note"} and c["note"], c["id"]
        assert c["check"] == ss[c["sample"]]["check"], c["id"]
    for f in [*DIR.iterdir(), EVAL]:
        text = f.read_text(encoding="utf-8")
        assert set(CODE_RE.findall(text)) <= CUSTOMERS, f.name
        assert quality.qualification_hits(text) == 0, f.name
    assert not _hits([*DIR.iterdir(), EVAL], _banned())


def test_archive_cases(people) -> None:  # noqa: F811
    ss = _samples()
    code, member = _project()
    for c in _cases("archive"):
        s = ss[c["sample"]]["spec"]
        doc = _publish(people, f"AR{secrets.token_hex(4)} {c['id']}")
        _age(doc, s["age_days"])
        if s["cites"]:
            _write(code, member, 1, f"现状 [{doc}]。", agent="report-writer")
        with SessionLocal() as db:
            assert (doc in {x["doc_id"] for x in ca.candidates(db)}) == c["expect"]["candidate"], c["id"]


def test_archive_batch_exclude(people) -> None:  # noqa: F811
    for c in _cases("archive_batch"):
        s, x = ss_spec(c), c["expect"]
        docs = [_publish(people, f"ARB{secrets.token_hex(4)} {i}") for i in range(s["count"])]
        for d in docs:
            _age(d, s["age_days"])
        keep = docs[s["exclude"]:]                                   # 逐条排除前 exclude 条
        with SessionLocal() as db:
            admin = db.scalar(select(User).where(User.username == people["admin"][0]))
            out = ca.confirm(db, admin, keep)
        assert len(out["archived"]) == x["archived"] and len(docs) - len(keep) == x["skipped"], c["id"]
        with SessionLocal() as db:
            assert not set(docs[: s["exclude"]]) & {r["doc_id"] for r in ca.archived(db)}, c["id"]


def ss_spec(c: dict) -> dict:
    return _samples()[c["sample"]]["spec"]


def test_rollback_cases(people) -> None:  # noqa: F811
    with SessionLocal() as db:
        admin = db.scalar(select(User).where(User.username == people["admin"][0]))
        for c in _cases("rollback"):
            try:
                batches.rollback(db, admin, 1, ss_spec(c)["reason"])
                raise AssertionError(c["id"])
            except batches.BatchError as e:
                assert e.status == c["expect"]["status"], c["id"]
    for c in _cases("rollback_audit"):
        reason = "虚拟理由：导错目录回滚"
        h = audit.digest(reason)
        assert c["expect"] == {"hash": True, "raw": False} and h != reason and reason not in h
        assert ss_spec(c)["reason_len"] > 0
    for c in _cases("rollback_flow"):
        assert c["expect"] == {"approval": False, "undo": True}, c["id"]
        assert hasattr(batches, "undo_rollback") and not hasattr(batches, "approve_rollback"), c["id"]
    for c in _cases("exception_actions"):
        assert c["expect"]["actions"] == list(ingest_run.RESOLVE_DECISIONS), c["id"]
