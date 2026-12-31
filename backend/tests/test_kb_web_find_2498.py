"""六期 #2498：知识侧联网搜索补缺口、时效监测与原文核对（负责人 12-30“同意”）。

模型服务用 httpx.MockTransport 模拟（返回虚拟 search_results），只用虚拟机构与虚拟网址。
"""
from __future__ import annotations

import json
import secrets
import uuid
from datetime import date, timedelta

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal, utcnow
from app.kb import agent_sample, gap_pool, source_fill, sources, web_find
from app.kb import disposition as dp
from app.models import AuditLog, KbGap, KbItem, KbReview, KbSource, KbVersion
from app.services import gateway

HOST = "https://wf2498.example.gov.cn"
OFFICIAL_URL = f"{HOST}/law/xn-{uuid.uuid4().hex[:6]}.html"


class Model:
    def __init__(self) -> None:
        self.results: list[dict] = []
        self.questions: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        ws = body.get("web_search") or {}
        if ws.get("enabled"):
            self.questions.append(body["messages"][-1]["content"])
        res = self.results if ws.get("enabled") else []
        return httpx.Response(200, json={"model": body["model"], "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                                         "choices": [{"message": {"content": "{}", "search_results": res}}]})


@pytest.fixture
def src():
    code = f"SR-W{secrets.token_hex(2).upper()}"
    with SessionLocal() as db:
        if db.scalar(select(KbSource).where(KbSource.url == f"{HOST}/")) is None:
            db.add(KbSource(code=code, name="示范部公开法规库（虚拟）", url=f"{HOST}/", host="wf2498.example.gov.cn",
                            license="公开发布", authority_kind="法律", authority_level=1, status="active",
                            created_by="t"))
            db.commit()
    yield


@pytest.fixture
def model(monkeypatch, src):
    monkeypatch.setenv("LLM_BASE_URL", "http://llm.test/v1")
    monkeypatch.setenv("LLM_WEB_SEARCH", "true")
    get_settings.cache_clear()
    m = Model()
    gateway.set_transport(httpx.MockTransport(m.handler))
    yield m
    gateway.set_transport(None)
    get_settings.cache_clear()


def _v(ref: str, status: str = "in_review", **kw) -> KbVersion:
    item = KbItem(doc_id=f"L1-TST-WF-{secrets.token_hex(3)}", layer="L1", domain="TST", product="SOC", doc_type="SRC",
                  stage="通用", import_key=f"wf-{secrets.token_hex(3)}")
    v = KbVersion(version=1, status=status, title="虚拟办法 第一条", body="第一条 虚拟条款", source_type="public",
                  ref_document=ref, **kw)
    v.item = item
    return v


def _make(db, v: KbVersion, fill: dict | None = None) -> int:
    db.add(v.item)
    db.flush()
    v.item_id = v.item.id
    db.add(v)
    db.flush()
    if fill is not None:
        db.add(KbReview(version_id=v.id, reviewer=source_fill.REVIEWER, review_role=source_fill.ROLE,
                        decision="flag", comment="虚拟", findings=fill))
    db.commit()
    return v.id


# ---- 第 4 点：来源分级 ----

def test_source_tier(src):
    with SessionLocal() as db, sources.official_whitelist(gap_pool.whitelist(db)):
        assert web_find.source_tier(f"{HOST}/a.html") == web_find.OFFICIAL
        assert web_find.source_tier("https://www.example.gov.cn/b") == web_find.OFFICIAL
        assert web_find.source_tier("https://xiehui.example.org.cn/jd") == web_find.INDUSTRY
        assert web_find.source_tier("https://news.example.com/x") == web_find.EXCLUDED
        assert web_find.source_tier("https://random-blog.example.org/x") == web_find.EXCLUDED
        assert web_find.source_tier("https://www.owasp.org/x") == web_find.INDUSTRY
        assert web_find.source_tier("ftp://x.gov.cn/a") == web_find.EXCLUDED


# ---- 开关关着：不发请求 ----

def test_disabled_is_noop(monkeypatch, src):
    monkeypatch.setenv("LLM_WEB_SEARCH", "false")
    get_settings.cache_clear()
    seen: list[int] = []
    gateway.set_transport(httpx.MockTransport(lambda r: seen.append(1) or httpx.Response(500)))
    try:
        with SessionLocal() as db:
            assert web_find.fill_gaps(db) == {"asked": 0, "found": 0}
            assert web_find.watch(db, date(2027, 1, 4))["topics"] == 0
            assert web_find.cross_check(db, _v("虚拟办法")) == {}
    finally:
        gateway.set_transport(None)
        get_settings.cache_clear()
    assert not seen


# ---- 第 1 点：原件找不到先搜官方原文网址 ----

def test_no_source_found_by_search_goes_refetch(model):
    ref = f"虚拟联网办法{uuid.uuid4().hex[:6]}"
    url = f"{HOST}/law/{uuid.uuid4().hex[:6]}.html"
    model.results = [{"url": "https://news.example.com/a", "title": ref}, {"url": url, "title": f"《{ref}》全文"}]
    with SessionLocal() as db:
        vid = _make(db, _v(ref), {"source_fill": {"stuck": ["missing"]}})
        out = dp.execute(db, "platform")
        assert db.get(KbVersion, vid).status == "in_review"
        st = dp.state(db, vid)
        assert st["kind"] == dp.REFETCH and st["web_url"] == url and st["web_tried"] == 1 and st.get("refetch_at")
        gap = db.scalar(select(KbGap).where(KbGap.gap_key == url))
        assert gap is not None and f"refetch-{vid}" in gap.events
        assert out["web_found"] >= 1
        assert any(ref in q for q in model.questions)
        n = len(model.questions)
        dp.execute(db, "platform")                       # 第二轮：同一版本不再搜，仍在重采
        assert dp.state(db, vid)["kind"] == dp.REFETCH
        assert not any(ref in q for q in model.questions[n:])
        # 重采超期：已搜过，不再搜，按 12-25 拍板驳回下线
        r = dp._state_row(db, vid)
        st = dp.state(db, vid)
        r.findings = {"disposition": {**st, "refetch_at": (utcnow() - timedelta(days=9)).isoformat(),
                                      "refetch_tick": (utcnow() - timedelta(hours=1)).isoformat()}}
        db.commit()
        n = len(model.questions)
        dp.execute(db, "platform")
        assert db.get(KbVersion, vid).status == "rejected"
        assert not any(ref in q for q in model.questions[n:])
        a = db.scalars(select(AuditLog).where(AuditLog.action == "gateway.web_search").order_by(AuditLog.id.desc())).first()
        assert ref not in (a.detail or "")


def test_no_source_not_found_rejected_as_before(model):
    ref = f"虚拟找不到办法{uuid.uuid4().hex[:6]}"
    model.results = [{"url": "https://blog.example.com/a", "title": ref}]
    with SessionLocal() as db:
        vid = _make(db, _v(ref), {"source_fill": {"stuck": ["missing"]}})
        dp.execute(db, "platform")
        assert db.get(KbVersion, vid).status == "rejected"
        assert dp.state(db, vid)["web_tried"] == 1
        assert db.scalar(select(KbGap).where(KbGap.gap_key == ref)) is not None      # 照旧回流缺口池


def test_refetch_expired_searches_once_for_new_url(model):
    ref = f"虚拟重采办法{uuid.uuid4().hex[:6]}"
    old_url = f"{HOST}/old/{uuid.uuid4().hex[:6]}.html"
    new_url = f"{HOST}/new/{uuid.uuid4().hex[:6]}.html"
    model.results = [{"url": new_url, "title": ref}]
    with SessionLocal() as db:
        vid = _make(db, _v(ref, source_detail=f"原网址 {old_url}"), {"source_fill": {"stuck": ["missing"]}})
        dp.execute(db, "platform")                       # 有白名单原网址：先照旧重采原网址，不搜
        st = dp.state(db, vid)
        assert st["kind"] == dp.REFETCH and "web_tried" not in st
        r = dp._state_row(db, vid)
        r.findings = {"disposition": {**st, "refetch_at": (utcnow() - timedelta(days=9)).isoformat(),
                                      "refetch_tick": (utcnow() - timedelta(hours=1)).isoformat()}}
        db.commit()
        dp.execute(db, "platform")                       # 超期：搜到新网址，重采计时重新起算
        assert db.get(KbVersion, vid).status == "in_review"
        st = dp.state(db, vid)
        assert st["web_url"] == new_url and st["web_tried"] == 1
        assert dp._age(st, "refetch_at", utcnow()) < 1
        assert db.scalar(select(KbGap).where(KbGap.gap_key == new_url)) is not None


# ---- 第 1 点：缺口清单 ----

def test_fill_gaps_sets_official_source_url(model):
    key = f"GB/T 9{secrets.randbelow(99999):05d}-2026"
    gone = f"GB/T 8{secrets.randbelow(99999):05d}-2026"
    url = f"{HOST}/std/{uuid.uuid4().hex[:6]}.html"
    model.results = [{"url": "https://vendor.example.com/x", "title": key}, {"url": url, "title": key}]
    with SessionLocal() as db:
        old = utcnow() - timedelta(days=3650)
        for g in db.scalars(select(KbGap).where(KbGap.status == "open", KbGap.source_url == "")):
            g.updated_at = utcnow()                      # 本测试的缺口排在最前
        db.add(KbGap(gap_key=key, kinds={"external": 1}, events=["t1"], plan="confirm", opened_at=old, updated_at=old))
        db.add(KbGap(gap_key=gone, kinds={"external": 1}, events=["t2"], plan=gap_pool.UNAVAILABLE, attempts=3,
                     unavailable_at=old, opened_at=old, updated_at=old))
        db.commit()
        out = web_find.fill_gaps(db)
        assert out["found"] >= 2
        a = db.scalar(select(KbGap).where(KbGap.gap_key == key))
        b = db.scalar(select(KbGap).where(KbGap.gap_key == gone))
        assert a.source_url == url and a.source_via == "web"
        assert b.source_url == url and b.plan == "" and b.attempts == gap_pool.MAX_ATTEMPTS - 1
        assert gap_pool.target(a) == url


# ---- 第 2 点：时效监测 ----

def test_watch_records_new_marks_recheck_counts_drafts_and_runs_weekly(model):
    ref = f"虚拟监测管理办法{uuid.uuid4().hex[:6]}"
    new_url = f"{HOST}/new/{uuid.uuid4().hex[:6]}.html"
    model.results = [
        {"url": new_url, "title": "虚拟数据安全新规发布"},
        {"url": f"{HOST}/fz/{uuid.uuid4().hex[:6]}.html", "title": f"关于废止《{ref}》的公告"},
        {"url": f"{HOST}/zq/{uuid.uuid4().hex[:6]}.html", "title": "虚拟条例（征求意见稿）"},
        {"url": "https://xiehui.example.org.cn/jd", "title": "解读"},
        {"url": "https://media.example.com/n", "title": "新闻"},
    ]
    with SessionLocal() as db:
        v = _v(ref, status="published")
        vid = _make(db, v)
        v.item.current_version_id = vid
        db.commit()
        out = web_find.watch(db, date(2027, 1, 4), topics=("数据安全",), force=True)
        assert out["drafts"] == 1 and out["industry"] == 1 and out["excluded"] == 1
        assert out["rechecked"] == 1 and out["new"] == 2
        assert db.get(KbVersion, vid).recheck_state == "pending"
        gap = db.scalar(select(KbGap).where(KbGap.gap_key == new_url))
        assert gap is not None and "lifecycle" in gap.kinds
        assert web_find.watch(db, date(2027, 1, 5)).get("skipped")        # 6 天内跑过即跳过
        a = db.scalars(select(AuditLog).where(AuditLog.action == web_find.WATCH_ACTION)
                       .order_by(AuditLog.id.desc())).first()
        assert ref not in (a.detail or "")


# ---- 第 3 点：抽检交叉核对 ----

def test_cross_check_feeds_sample_message(model):
    ref = f"虚拟核对办法{uuid.uuid4().hex[:6]}"
    url = f"{HOST}/law/{uuid.uuid4().hex[:6]}.html"
    model.results = [{"url": url, "title": ref}]
    with SessionLocal() as db:
        v = _v(ref, status="published", source_detail=f"原网址 {HOST}/law/x.html")
        _make(db, v)
        web = web_find.cross_check(db, v)
        assert web == {"searched": True, "found": True, "same_host": True, "url": url}
        msg = agent_sample._message(db, v, web)
        assert "网络参考，不作依据" in msg and url in msg
        model.results = []
        assert "没有搜到" in agent_sample._message(db, v, web_find.cross_check(db, v))
