"""六期 A248（#1605，总成 v3.5 2.12 ①）：全局时点——平台以服务器北京时间为“今天”。

逾期、今日场次、倒计时、截止一律由这里算，不各页手写、不用进程本地时区的 date.today()。库里无时区的时间按 UTC。
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

BJ = timezone(timedelta(hours=8))


def now(at: datetime | None = None) -> datetime:
    t = at or datetime.now(timezone.utc)
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(BJ)


def today(at: datetime | None = None) -> date:
    return now(at).date()
