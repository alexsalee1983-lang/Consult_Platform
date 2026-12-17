"""#1556：采集机变化监测结果自动进缺口池（负责人 12-16）。

采集机 collector/watch.py 每天把“首次基线 / 有变化 / 取不到”追加到资料仓 sources/变化监测记录.csv
（列：日期,名称,原网址,结果,HTTP,sha256,上次sha256,清单）。本模块只读其中近 days 天的“有变化”“取不到”行：
- 有变化：正式来源白名单内的网址登记外部变化缺口（事件编号 watch-<日期>），计划直接采集，进下一次 kb-acquire-dispatch；
  已转需人工下载 / 已上传 / 暂无可用来源的缺口只记信号，不改回直接采集。
- 取不到：同样登记信号后转需人工下载，原因按 HTTP 状态归类（acquisition.manual_reason，网络错误为 other）。
- 白名单外网址不登记；同一网址同一天的事件已登记过（含已关闭的缺口）不重复，可整表反复读。
名称、sha256 不入库；审计只记各类数量，没有登记时不记。
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..models import KbGap, KbSource
from . import acquisition as acq
from . import gap_pool

RESULTS = {"有变化": "changed", "取不到": "unreachable"}
DEFAULT_DAYS = 7


@dataclass(frozen=True)
class WatchRow:
    day: date
    url: str
    result: str          # changed / unreachable
    http: str

    @property
    def event_ref(self) -> str:
        return f"watch-{self.day:%Y%m%d}"


def parse(text: str, today: date, *, days: int = DEFAULT_DAYS) -> list[WatchRow]:
    """只留近 days 天、结果为有变化或取不到、网址为 http(s) 的行；坏行、汇总行、首次基线跳过。"""
    out: list[WatchRow] = []
    since = today - timedelta(days=days)
    for r in csv.DictReader(io.StringIO(text.lstrip("﻿"))):
        result = RESULTS.get((r.get("结果") or "").strip())
        url = (r.get("原网址") or "").strip()
        if result is None or not url.startswith(("http://", "https://")) or len(url) > acq.URL_MAX:
            continue
        try:
            day = date.fromisoformat((r.get("日期") or "").strip())
        except ValueError:
            continue
        if since <= day <= today:
            out.append(WatchRow(day, url, result, (r.get("HTTP") or "").strip()))
    return out


def _authority(db: Session, url: str) -> int:
    hits = [s for s in db.scalars(select(KbSource).where(KbSource.status == "active"))
            if acq.in_whitelist(url, (s.url,))]
    return (max(hits, key=lambda s: len(s.url)).authority_level or 3) if hits else 3


def feed(db: Session, rows: list[WatchRow], *, actor: str = "platform") -> dict[str, int]:
    wl = gap_pool.whitelist(db)
    out = {"changed": 0, "manual": 0, "outside": 0, "duplicate": 0}
    reasons: dict[str, int] = {}
    for w in rows:
        if not acq.in_whitelist(w.url, wl):
            out["outside"] += 1
            continue
        row = db.scalar(select(KbGap).where(KbGap.gap_key == w.url))
        if row is not None and w.event_ref in (row.events or []):
            out["duplicate"] += 1
            continue
        gap_pool.record(db, [acq.Signal(w.url, "external", w.event_ref, authority=_authority(db, w.url))])
        row = db.scalar(select(KbGap).where(KbGap.gap_key == w.url, KbGap.status == "open"))
        if row is None or row.plan in gap_pool.HELD:
            continue
        if w.result == "changed":
            row.plan = "direct"
            db.commit()
            out["changed"] += 1
        else:
            reason = acq.manual_reason(f"HTTP {w.http}")
            gap_pool.mark_manual(db, w.url, reason, actor=actor)
            reasons[reason] = reasons.get(reason, 0) + 1
            out["manual"] += 1
    if out["changed"] or out["manual"]:
        audit.record(db, actor=actor, action="kb.gap.watch", result="allowed", changed=out["changed"],
                     manual=out["manual"], outside=out["outside"], reasons=reasons)
    return out
