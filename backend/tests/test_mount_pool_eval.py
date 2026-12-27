"""六期 #2213：待挂载池 60 天与本体变更提议的虚拟样例与评测题校验（总成 v3.5 6.5 第 5 步、6.10 动作表）。

只校验内容：yaml 结构、样例与题对应、只出现虚拟客户代号、不含术语表禁用旧词、资质用语为 0；
并用 link_pool 现有函数在测试库上核 expect（auto 自动挂、expire 降普通参考、cluster 出卡门槛、self-review 作者不能自审）。
"""
from __future__ import annotations

import re
from pathlib import Path

from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.yamlx import yaml_load
from app.kb import controls, link_pool
from app.models import KbItem, KbItemLabel, User
from app.project import quality
from tests.test_kb_link_pool import RULE_BODY, _card, _codes, _doc, _flagged
from tests.test_pack_terms import _banned, _hits
from tests.conftest import create_user

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "knowledge/samples/_mount"
EVAL = ROOT / "knowledge/eval/mount_pool.yaml"
CUSTOMERS = {"BANK-A", "GRID-B", "MFG-C"}
HEAD_KEYS = {"sample", "client", "product", "check", "slot", "entries", "days", "rule_body", "why"}
CHECKS = {"auto", "expire", "cluster", "self-review"}
CODE_RE = re.compile(r"\b[A-Z]{2,6}-[A-Z]\b")
BODY = "## 做法\n\n交接班时核对告警工单是否闭环。"


def _samples() -> dict[str, dict]:
    out = {}
    for p in sorted(DIR.glob("mp-*.md")):
        _, head, body = p.read_text(encoding="utf-8").split("---\n", 2)
        h = yaml_load(head)
        assert set(h) == HEAD_KEYS and h["sample"] == p.stem, p.name
        assert "虚拟" in body and h["check"] in CHECKS and h["client"] in CUSTOMERS, p.name
        out[p.stem] = h
    return out


def _cases() -> list[dict]:
    return yaml_load(EVAL.read_text(encoding="utf-8"))


def _seed(h: dict) -> list[str]:
    x = _codes()[h["slot"]]
    body = RULE_BODY if h["rule_body"] else BODY
    return [_flagged([(x, "低" if h["check"] in ("auto", "expire") else "中")], body=body, days=h["days"])
            for _ in range(h["entries"])]


def _label_source(db, key: str) -> str | None:
    it = db.scalar(select(KbItem).where(KbItem.import_key == key))
    return db.scalar(select(KbItemLabel.source).where(KbItemLabel.item_id == it.id, KbItemLabel.kind == "control"))


def test_structure_and_virtual_only() -> None:
    ss, cs = _samples(), _cases()
    assert 4 <= len(ss) <= 6 and len(cs) >= 8
    assert {h["check"] for h in ss.values()} == CHECKS and {h["client"] for h in ss.values()} == CUSTOMERS
    assert len({h["slot"] for h in ss.values()}) == len(ss)                # 各样例候选互不相同，不串类
    assert len({c["id"] for c in cs}) == len(cs)
    assert {c["sample"] for c in cs} == set(ss)                            # 样例与题一一对应
    for c in cs:
        assert set(c) == {"id", "check", "sample", "expect", "note"} and c["note"], c["id"]
        assert c["check"] == ss[c["sample"]]["check"], c["id"]
    for f in [*DIR.iterdir(), EVAL]:
        text = f.read_text(encoding="utf-8")
        assert set(CODE_RE.findall(text)) <= CUSTOMERS, f.name
        assert quality.qualification_hits(text) == 0, f.name
    assert not _hits([*DIR.iterdir(), EVAL], _banned())
    assert link_pool.POOL_DAYS == 60 and link_pool.CLUSTER_MIN == 3         # 样例口径与平台常量一致


def test_auto_cases() -> None:
    ss = _samples()
    for c in [c for c in _cases() if c["check"] == "auto"]:
        h, x = ss[c["sample"]], c["expect"]
        assert h["days"] < link_pool.POOL_DAYS and x["linked"] is True
        key, = _seed(h)
        with SessionLocal() as db:
            assert _doc(key) in {e["doc_id"] for e in link_pool.pool(db)}, c["id"]       # 先在池里（60 天内）
            link_pool.relink(db, force=True)
            it = db.scalar(select(KbItem).where(KbItem.import_key == key))
            assert bool(it.control_ids) is x["linked"] and _label_source(db, key) == x["source"], c["id"]
            assert (_doc(key) in {e["doc_id"] for e in link_pool.pool(db)}) is x["in_pool"], c["id"]


def test_expire_cases() -> None:
    ss = _samples()
    for c in [c for c in _cases() if c["check"] == "expire"]:
        h, x = ss[c["sample"]], c["expect"]
        assert h["days"] > link_pool.POOL_DAYS
        key, = _seed(h)
        with SessionLocal() as db:
            doc = _doc(key)
            assert (doc in {e["doc_id"] for e in link_pool.pool(db)}) is x["in_pool"], c["id"]
            assert (doc in {e["doc_id"] for e in link_pool.expired(db)}) is x["reference"], c["id"]
            link_pool.relink(db, force=True)
            it = db.scalar(select(KbItem).where(KbItem.import_key == key))
            assert bool(it.control_ids) is x["linked"] and not it.retired, c["id"]      # 不再自动挂，条目仍在库
            assert link_pool.expire(db) >= 1
            assert (link_pool.expire(db) == 0) is x["audited_once"], c["id"]


def test_cluster_cases() -> None:
    ss = _samples()
    for c in [c for c in _cases() if c["check"] == "cluster"]:
        h, x = ss[c["sample"]], c["expect"]
        _seed(h)
        card = _card(_codes()[h["slot"]])
        assert (card is not None) is x["card"], c["id"]
        assert (card["size"] if card else 0) == x["size"], c["id"]


def test_self_review_cases() -> None:
    ss = _samples()
    cs = [c for c in _cases() if c["check"] == "self-review"]
    h = ss[cs[0]["sample"]]
    x = _codes()[h["slot"]]
    with SessionLocal() as db:
        controls.import_files(db)
    _seed(h)
    card = _card(x)
    assert card is not None and card["size"] == 3
    with SessionLocal() as db:
        author = db.scalar(select(User).where(User.username == create_user(("knowledge_expert",))[0]))
        r = link_pool.decide(db, author, card["ref_id"], "accept", "核对交接班告警工单闭环记录")
        cp = r["checkpoint"]
        for c in cs:
            e = c["expect"]
            assert cp in {y["checkpoint"] for y in link_pool.checks(db)}, c["id"]
            try:
                link_pool.check(db, db.merge(author), cp, True)
                status = 200
            except link_pool.PoolError as err:
                status = err.status
            assert status == e["author_status"], c["id"]
            if e.get("still_pending_after_refusal"):
                assert cp in {y["checkpoint"] for y in link_pool.checks(db)}, c["id"]
        other = db.scalar(select(User).where(User.username == create_user(("knowledge_admin",))[0]))
        assert link_pool.check(db, other, cp, True)["ok"] is all(c["expect"]["other_ok"] for c in cs)
        assert cp not in {y["checkpoint"] for y in link_pool.checks(db)}
