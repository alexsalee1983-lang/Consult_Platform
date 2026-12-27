"""六期 F8（#1537）：指标看板同业对标。对标值只读知识库里已发布的行业参考条目（S4 正式来源），不联网、不出假数。"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path

from app.core.db import SessionLocal
from app.core.permissions import PROJECT_LEAD
from app.main import app
from app.models import KbItem, KbSource, KbVersion
from app.services import peer_benchmark

from .conftest import create_user, logged_in_client

KEYS = {"gate_first_pass", "draft_hours"}
BODY = "## 要点\n\n- 某行业公开报告的运营指标\n- 对标：gate_first_pass = 82%\n- 对标：draft_hours = 36\n- 对标：unknown_key = 5\n"


def _source(status: str = "active", level: int = 4) -> str:
    code = f"SR-{uuid.uuid4().hex[:6]}"
    with SessionLocal() as db:
        db.add(KbSource(code=code, name="虚拟行业报告", url=f"https://report.example.com/{code}", host="report.example.com",
                        license="公开报告，内部引用须注明出处", authority_kind="咨询公司资料", authority_level=level,
                        status=status, created_by="t"))
        db.commit()
    return code


def _item(code: str, *, status: str = "published", kind: str = "industry", retired: bool = False,
          body: str = BODY) -> str:
    doc = f"KB-T{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        it = KbItem(doc_id=doc, layer="L3", domain="OPS", product="SOC", doc_type="REF", stage="通用",
                    knowledge_kind=kind, source_code=code, retired=retired)
        db.add(it)
        db.flush()
        v = KbVersion(item_id=it.id, version=1, status=status, title="虚拟行业报告运营指标要点", body=body,
                      source_type="public", published_at=datetime.now(timezone.utc) if status == "published" else None)
        db.add(v)
        db.flush()
        it.current_version_id = v.id
        db.commit()
    return doc


def _mine(docs: set[str]) -> list[dict]:
    with SessionLocal() as db:
        return [r for r in peer_benchmark.rows(db, KEYS) if r["doc_id"] in docs]


def test_reads_only_published_industry_items_from_active_s4_source():
    ok = _item(_source())
    skipped = {_item(_source(), status="draft"), _item(_source(), retired=True), _item(_source(), kind=""),
               _item(_source(status="candidate")), _item(_source(level=3))}
    got = _mine({ok} | skipped)
    assert {r["doc_id"] for r in got} == {ok}
    by = {r["key"]: r for r in got}
    assert set(by) == KEYS                      # 白名单外的键不出
    assert by["gate_first_pass"]["value"] == 0.82   # 百分数折成比例，与看板同口径
    assert by["draft_hours"]["value"] == 36
    assert by["draft_hours"]["note"] == "行业参考，非依据" and by["draft_hours"]["title"]


def test_no_marker_no_numbers():
    doc = _item(_source(), body="## 要点\n\n- 只有文字，没有对标数\n")
    assert _mine({doc}) == []


def test_no_external_request_in_module():
    src = Path(peer_benchmark.__file__).read_text(encoding="utf-8")
    for bad in ("httpx", "requests", "urllib", "socket", "gateway", "http://", "https://"):
        assert bad not in src


def test_indicators_api_carries_peer_benchmark():
    _item(_source())
    with logged_in_client(app, create_user((PROJECT_LEAD,))) as c:
        r = c.get("/api/indicators?days=30")
    assert r.status_code == 200
    rows = r.json()["peer_benchmark"]
    assert rows and all(set(x) >= {"key", "value", "title", "doc_id", "source_code", "note"} for x in rows)
    metric_keys = {m["key"] for m in r.json()["metrics"]}
    assert {x["key"] for x in rows} <= metric_keys
