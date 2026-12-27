"""六期 #2231（总成 6.5）：同一公开资料网址采集失败连续 3 次出例外卡，成功一次清零。全部虚拟数据。

计数按网址摘要哈希（审计 kb.gap.url_fail / kb.gap.url_ok 只记哈希与原因类别，不记网址原文）；
例外卡走 ingest_run.exceptions 既有通道（类别 url_failed）。
"""
import hashlib
import json
import uuid

import pytest
from sqlalchemy import delete, select

from app.core.db import SessionLocal, utcnow
from app.kb import gap_pool, ingest_run, url_streak
from app.models import AuditLog, KbSource

HOST = "u2231.example.gov.cn"
GP = f"https://{HOST}/law/"
URL = ""   # 每个用例换一个网址（审计只追加不删，用例之间靠网址哈希隔离）


@pytest.fixture(autouse=True)
def clean():
    global URL
    URL = GP + f"flaky-{uuid.uuid4().hex[:8]}.pdf"

    def wipe() -> None:
        with SessionLocal() as db:
            db.execute(delete(KbSource).where(KbSource.host == HOST))
            db.commit()

    wipe()
    with SessionLocal() as db:
        now = utcnow()
        db.add(KbSource(code="SR-U2231", name="示范部法规库（虚拟）", url=GP, host=HOST, license="公开发布",
                        authority_kind="法律", authority_level=1, status="active", created_by="t",
                        created_at=now, updated_at=now))
        db.commit()
    yield
    wipe()


def _fail(tmp_path, n: int, url: str = "") -> None:
    url = url or URL
    b = tmp_path / f"fail{n}"
    b.mkdir()
    (b / "manifest.json").write_text(json.dumps({"files": [], "failed": [{"url": url, "reason": "timed out"}]}),
                                     encoding="utf-8")
    with SessionLocal() as db:
        gap_pool.import_return(db, b)


def _ok(tmp_path, url: str = "") -> None:
    url = url or URL
    b = tmp_path / "ok"
    b.mkdir()
    data = "示范条例（虚拟）正文".encode()
    (b / "flaky.pdf").write_bytes(data)
    (b / "manifest.json").write_text(json.dumps({"files": [{"file": "flaky.pdf", "url": url,
                                                            "sha256": hashlib.sha256(data).hexdigest()}]}),
                                     encoding="utf-8")
    with SessionLocal() as db:
        report, _ = gap_pool.import_return(db, b)
        assert report.ok


def _cards(db, url: str = "") -> list[dict]:
    h = url_streak.url_hash(url or URL)
    return [r for r in ingest_run.exceptions(db) if r["kind"] == "url_failed" and r["url_hash"] == h]


def _audits(db, action: str) -> list[str]:
    h = url_streak.url_hash(URL)
    return [a.detail or "" for a in db.scalars(select(AuditLog).where(AuditLog.action == action)) if h in (a.detail or "")]


def test_third_consecutive_failure_raises_card_without_raw_url(tmp_path):
    _fail(tmp_path, 1)
    _fail(tmp_path, 2)
    with SessionLocal() as db:
        assert _cards(db) == []
    _fail(tmp_path, 3)
    with SessionLocal() as db:
        cards = _cards(db)
        assert len(cards) == 1
        c = cards[0]
        assert c["count"] == 3 and c["url_hash"] == url_streak.url_hash(URL)
        assert c["label"] == ingest_run.EXCEPTION_KINDS["url_failed"] and c["agent_advice"]
        assert c["reason"] == "timeout" and c["id"].startswith("B-")
        assert URL not in json.dumps(c, ensure_ascii=False) and HOST not in json.dumps(c, ensure_ascii=False)
        details = _audits(db, url_streak.FAIL)
        assert len(details) == 3 and all(HOST not in d for d in details)


def test_one_success_clears_streak(tmp_path):
    for n in range(3):
        _fail(tmp_path, n)
    _ok(tmp_path)
    with SessionLocal() as db:
        assert _cards(db) == []
        assert len(_audits(db, url_streak.OK)) == 1
    _fail(tmp_path, 9)
    with SessionLocal() as db:
        assert _cards(db) == []                      # 清零后重新从 1 计
        assert url_streak.streaks(db)[url_streak.url_hash(URL)]["count"] == 1


def test_success_without_prior_failure_writes_no_audit(tmp_path):
    _ok(tmp_path)
    with SessionLocal() as db:
        assert _audits(db, url_streak.OK) == []


def test_counts_are_per_url(tmp_path):
    _fail(tmp_path, 1)
    _fail(tmp_path, 2)
    other = GP + f"other-{uuid.uuid4().hex[:8]}.pdf"
    _fail(tmp_path, 3, other)
    with SessionLocal() as db:
        assert _cards(db) == [] and _cards(db, other) == []
