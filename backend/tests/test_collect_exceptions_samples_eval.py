"""六期 #2239：采集与例外卡四类（整包拒收 / 连续 3 次失败 / 付费标准 / 需求未定义）虚拟样例与评测题校验（总成 v3.5 6.5）。

只调本地函数：acquisition.verify_return、url_streak.note / cards（审计只记哈希与原因类别）、gap_purchase.is_standard、
reconcile.chapter_status；不调模型与外网。
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from pathlib import Path

from app.core.db import SessionLocal
from app.core.yamlx import yaml_load
from app.kb import acquisition as acq
from app.kb import gap_purchase, ingest_run, url_streak
from app.kb import reconcile as rc
from app.models import AuditLog, KbGap
from app.project import quality
from sqlalchemy import select
from tests.test_pack_terms import _banned, _hits

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "knowledge/samples/_collect"
EVAL = ROOT / "knowledge/eval/collect_exceptions.yaml"
CUSTOMERS = {"BANK-A", "GRID-B", "MFG-C"}
HEAD_KEYS = {"sample", "client", "check", "spec", "why"}
CHECKS = {"offlist", "streak", "purchase", "undefined"}
TAB = "来源与采集"      # 总成 6.5：四类卡落知识运营对应页签那一行（需求未定义落“需求定义”卡）


def _samples() -> dict[str, dict]:
    out = {}
    for p in sorted(DIR.glob("cx-*.md")):
        _, head, body = p.read_text(encoding="utf-8").split("---\n", 2)
        h = yaml_load(head)
        assert set(h) == HEAD_KEYS and h["sample"] == p.stem, p.name
        assert "虚拟" in body and h["check"] in CHECKS and h["client"] in CUSTOMERS, p.name
        out[p.stem] = h
    return out


def _cases() -> list[dict]:
    return yaml_load(EVAL.read_text(encoding="utf-8"))


def test_structure_and_coverage():
    ss, cs = _samples(), _cases()
    assert len(ss) == len(cs) == 10 and {c["sample"] for c in cs} == set(ss)
    assert len({c["id"] for c in cs}) == len(cs)
    assert {h["check"] for h in ss.values()} == CHECKS
    pos = {ss[c["sample"]]["check"] for c in cs if c["expect"].get("card") or c["expect"].get("rejected")
           or c["expect"].get("chapter") == "grey"}
    assert pos == CHECKS                                    # 四类各至少 1 正例
    seqs = [ss[c["sample"]]["spec"]["seq"] for c in cs if ss[c["sample"]]["check"] == "streak"]
    assert ["fail", "fail"] in seqs and any("ok" in s for s in seqs)   # 失败 2 次与成功清零两个反例


def test_offlist_rejects_whole_pack(tmp_path):
    for c in (x for x in _cases() if _samples()[x["sample"]]["check"] == "offlist"):
        spec, e = _samples()[c["sample"]]["spec"], c["expect"]
        b = tmp_path / c["id"]
        b.mkdir()
        rows = []
        for i, url in enumerate(spec["urls"]):
            data = f"虚拟正文 {i}".encode()
            (b / f"f{i}.pdf").write_bytes(data)
            rows.append({"file": f"f{i}.pdf", "url": url, "sha256": hashlib.sha256(data).hexdigest()})
        (b / "manifest.json").write_text(json.dumps({"files": rows}), encoding="utf-8")
        r = acq.verify_return(b, tuple(spec["whitelist"]))
        assert (not r.ok) is e["rejected"], c["id"]
        assert sorted({p.split(":")[0] for p in r.problems}) == sorted(e["problems"]), c["id"]
        if e["rejected"]:                                    # 问题只给类别与文件名，不含网址；卡落下发包那一行
            assert all("http" not in p for p in r.problems)
            assert ingest_run.EXCEPTION_GROUPS[e["kind"]] == "pack" and e["tab"] == TAB
            assert ingest_run.AGENT_ADVICE[e["kind"]] in e["actions"]


def test_streak_cards_and_audit_without_raw_url():
    for c in (x for x in _cases() if _samples()[x["sample"]]["check"] == "streak"):
        spec, e = _samples()[c["sample"]]["spec"], c["expect"]
        url = f"https://pub-a.example.gov.cn/law/{c['id']}-{uuid.uuid4().hex[:8]}.pdf"
        h = url_streak.url_hash(url)
        with SessionLocal() as db:
            for step in spec["seq"]:
                if step == "fail":
                    url_streak.note(db, [], [(url, "timeout")])
                else:
                    url_streak.note(db, [url], [])
            mine = [r for r in url_streak.cards(db) if r["url_hash"] == h]
            assert bool(mine) is e["card"], c["id"]
            assert url_streak.streaks(db).get(h, {"count": 0})["count"] == e["count"], c["id"]
            if e["card"]:
                row = mine[0]
                assert set(row) >= set(e["fields"]) and row["count"] == 3 and row["reason"] == "timeout"
                assert url not in json.dumps(row, ensure_ascii=False) and "example" not in json.dumps(row)
                assert ingest_run.EXCEPTION_GROUPS[e["kind"]] == "pack" and e["tab"] == TAB
                assert ingest_run.AGENT_ADVICE[e["kind"]] in e["actions"]
            logs = [a.detail or "" for a in db.scalars(select(AuditLog).where(AuditLog.action.in_((url_streak.FAIL, url_streak.OK))))
                    if h in (a.detail or "")]
            assert logs and all("example" not in d and "http" not in d for d in logs), c["id"]


def test_purchase_card_only_for_standard():
    for c in (x for x in _cases() if _samples()[x["sample"]]["check"] == "purchase"):
        spec, e = _samples()[c["sample"]]["spec"], c["expect"]
        assert gap_purchase.is_standard(KbGap(need=spec["need"], gap_key=spec["gap_key"])) is e["card"], c["id"]
        if e["card"]:
            assert list(gap_purchase.CHOICES.values()) == e["actions"] and e["tab"] == TAB
            assert acq.MANUAL_REASONS[gap_purchase.REASON]


def test_undefined_is_grey():
    for c in (x for x in _cases() if _samples()[x["sample"]]["check"] == "undefined"):
        spec, e = _samples()[c["sample"]]["spec"], c["expect"]
        slots = [{"state": "ok", "required": True, "layer": "方法"}] * spec["slots"]
        assert rc.chapter_status(slots) == e["chapter"], c["id"]
        if "page" in e:
            assert rc.PAGE_STATE[e["chapter"]] == e["page"]


def test_virtual_and_terms_clean():
    files = [*DIR.iterdir(), EVAL]
    text = "".join(p.read_text(encoding="utf-8") for p in files)
    assert not _hits(files, _banned())
    assert quality.qualification_hits(text) == 0
    assert not (set(re.findall(r"\b[A-Z]{2,6}-[A-Z]\b", text)) - CUSTOMERS)
