"""六期 #2231（总成 6.5）：同一公开资料网址采集失败连续 3 次出例外卡给知识管理员，成功一次清零。

计数不建表：回传核对（gap_pool._import_checked）对 manifest.failed 的每个网址记一条审计 kb.gap.url_fail，
曾失败过的网址再采到时记一条 kb.gap.url_ok（清零点）；按审计顺序回放即得每个网址当前的连续失败次数。
审计只记网址摘要哈希（sha256 前 16 位）与原因类别，不记网址原文。
例外卡复用例外清单（ingest_run.exceptions，类别 url_failed），只给哈希、次数、原因类别与最近时间。
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..models import AuditLog

FAIL = "kb.gap.url_fail"
OK = "kb.gap.url_ok"
THRESHOLD = 3
WINDOW_DAYS = 365          # 回放窗口：一年内的失败 / 成功记录


def url_hash(url: str) -> str:
    return hashlib.sha256(url.strip().encode("utf-8")).hexdigest()[:16]


def streaks(db: Session) -> dict[str, dict[str, Any]]:
    """每个网址哈希当前的连续失败：count、最近失败时间 at、最近原因类别 reason；清零的不返回。"""
    out: dict[str, dict[str, Any]] = {}
    since = utcnow() - timedelta(days=WINDOW_DAYS)
    for a in db.scalars(select(AuditLog).where(AuditLog.action.in_((FAIL, OK)), AuditLog.at >= since)
                        .order_by(AuditLog.id)):
        try:
            d = json.loads(a.detail or "{}")
        except ValueError:
            continue
        h = str(d.get("url_hash", "")) if isinstance(d, dict) else ""
        if not h:
            continue
        if a.action == OK:
            out.pop(h, None)
            continue
        s = out.setdefault(h, {"count": 0})
        s.update(count=s["count"] + 1, at=a.at, reason=str(d.get("reason", "")))
    return out


def note(db: Session, ok_urls: Iterable[str], failed: Iterable[tuple[str, str]], *, actor: str = "platform") -> None:
    """记一批回传的结果。failed：(网址, 原因类别)；ok_urls 只给曾在连续失败中的网址记清零。"""
    pending = {h for h, s in streaks(db).items() if s["count"]}
    for url in sorted(set(ok_urls)):
        h = url_hash(url)
        if h in pending:
            audit.record(db, actor=actor, action=OK, result="allowed", url_hash=h)
            pending.discard(h)
    for url, reason in failed:
        audit.record(db, actor=actor, action=FAIL, result="blocked", url_hash=url_hash(url), reason=reason)


def cards(db: Session) -> list[dict[str, Any]]:
    """连续失败满 THRESHOLD 次的网址（例外清单行，不含网址原文）。"""
    return [{"batch": h, "url_hash": h, "count": s["count"], "reason": s["reason"],
             "at": s["at"].isoformat() if s.get("at") else ""}
            for h, s in sorted(streaks(db).items(), key=lambda kv: -kv[1]["count"]) if s["count"] >= THRESHOLD]
