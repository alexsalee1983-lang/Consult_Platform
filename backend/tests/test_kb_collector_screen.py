"""六期 G3（#1239）：采集初筛在平台内经网关（红线 2）——知识采集 Agent 接到入库流水线（gap_pool.publish_manifest）。

- 回传批次过了程序核对后、出入库清单前交 kb-collector 初筛；判“丢弃”的不进清单，“入队 / 候选”照常入库。
- 没接模型、模型出错、返回无法解析：全部放行（初筛不是安全关），审计记状态。
- 页面正文只交给网关，审计只记条目数、丢弃数和 sha256，不记标题、正文和理由。
"""
import csv
import hashlib
import io
import json

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.kb import collector_screen, gap_pool
from app.models import AuditLog
from app.services import gateway

from .test_kb_gap_pool import GP, _planned_direct, clean  # noqa: F401  (clean 是 autouse fixture：清缺口和测试来源)

PAGES = {"a.html": b"<html><title>\xe7\xa4\xba\xe8\x8c\x83\xe5\x8a\x9e\xe6\xb3\x95</title><body>"
                   b"\xe8\xbf\x90\xe8\x90\xa5\xe8\x80\x85\xe5\xba\x94\xe5\xbd\x93\xe5\xbc\x80\xe5\xb1\x95\xe7\x9b\x91\xe6\xb5\x8b"
                   b"</body></html>",
         "b.html": b"<html><title>\xe4\xbc\x9a\xe8\xae\xae\xe6\x96\xb0\xe9\x97\xbb</title><body>news</body></html>"}


def _batch(tmp_path):
    b = tmp_path / "batch"
    b.mkdir()
    files = []
    for name, data in PAGES.items():
        (b / name).write_bytes(data)
        files.append({"file": name, "sha256": hashlib.sha256(data).hexdigest(), "url": GP + "law/" + name})
    (b / "manifest.json").write_text(json.dumps({"files": files}), encoding="utf-8")
    return b


class _Model:
    def __init__(self, reply: str | None):
        self.reply, self.requests = reply, []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "light-model"}]})
        self.requests.append(json.loads(request.content))
        if self.reply is None:
            return httpx.Response(500, json={"error": "down"})
        return httpx.Response(200, json={"choices": [{"message": {"content": self.reply}}], "usage": {}})


@pytest.fixture()
def model(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_max_retries", 0)

    def use(reply: str | None) -> _Model:
        m = _Model(reply)
        monkeypatch.setattr(get_settings(), "llm_base_url", "http://model.internal/v1")
        gateway.set_transport(httpx.MockTransport(m.handler))
        return m
    yield use
    gateway.set_transport(None)
    gateway._model_down.clear()


def _files(text: str) -> list[str]:
    return [r["文件名"] for r in csv.DictReader(io.StringIO(text))]


def _last_log(db) -> dict:
    log = db.scalar(select(AuditLog).where(AuditLog.action == "kb.collector_screen").order_by(AuditLog.id.desc()))
    assert log is not None
    assert "示范办法" not in log.detail and "运营者" not in log.detail and "无关" not in log.detail
    return json.loads(log.detail)


def test_drop_suggestion_is_left_out(tmp_path, model):
    reply = json.dumps({"items": [
        {"no": 1, "relevance": "高", "novelty": "新增", "suggest": "入队", "reason": "规定监测要求", "anomaly": ""},
        {"no": 2, "relevance": "低", "novelty": "无关", "suggest": "丢弃", "reason": "会议新闻，无关", "anomaly": ""},
        {"no": 9, "suggest": "丢弃", "reason": "批外序号忽略"}]}, ensure_ascii=False)
    m = model(reply)
    with SessionLocal() as db:
        _planned_direct(db)
        text, unmatched = gap_pool.publish_manifest(db, _batch(tmp_path))
        detail = _last_log(db)
    assert _files(text) == ["a.html"] and unmatched == []
    sent = m.requests[0]["messages"]
    assert "知识采集员" in sent[0]["content"] and "只输出一个 JSON 对象" in sent[0]["content"]
    assert "运营者应当开展监测" in sent[-1]["content"] and "<body>" not in sent[-1]["content"]
    assert (detail["items"], detail["dropped"], detail["status"]) == (2, 1, "ok")
    assert detail["dropped_sha256"] == [hashlib.sha256(PAGES["b.html"]).hexdigest()]


@pytest.mark.parametrize("reply", [None, "不是 JSON"])
def test_model_failure_lets_all_through(tmp_path, model, reply):
    model(reply)
    with SessionLocal() as db:
        _planned_direct(db)
        text, _ = gap_pool.publish_manifest(db, _batch(tmp_path))
        detail = _last_log(db)
    assert _files(text) == ["a.html", "b.html"]
    assert detail["status"] == "failed" and detail["dropped"] == 0


def test_demo_mode_and_switch_off(tmp_path, monkeypatch):
    with SessionLocal() as db:
        _planned_direct(db)
        text, _ = gap_pool.publish_manifest(db, _batch(tmp_path))          # 没接模型：演示模式，全部放行
        assert _files(text) == ["a.html", "b.html"] and _last_log(db)["status"] == "skipped"
        monkeypatch.setattr(get_settings(), "kb_collector_screen", False)
        before = db.scalar(select(AuditLog.id).where(AuditLog.action == "kb.collector_screen")
                           .order_by(AuditLog.id.desc()))
        (tmp_path / "batch" / "manifest.json").touch()
        text, _ = gap_pool.publish_manifest(db, tmp_path / "batch")
        after = db.scalar(select(AuditLog.id).where(AuditLog.action == "kb.collector_screen")
                          .order_by(AuditLog.id.desc()))
    assert _files(text) == ["a.html", "b.html"] and before == after       # 关掉不调 Agent


def test_excerpt_strips_markup_and_skips_binaries(tmp_path):
    p = tmp_path / "x.html"
    p.write_text("<script>alert(1)</script><p>第一条&nbsp;总则</p>", encoding="utf-8")
    assert collector_screen.excerpt(p) == "第一条 总则"
    q = tmp_path / "y.pdf"
    q.write_bytes(b"%PDF")
    assert collector_screen.excerpt(q).startswith("未给出（.pdf")
