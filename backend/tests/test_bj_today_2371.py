"""issue 2371（总成 2.12 第 1 条）：逾期、今日场次、倒计时、截止一律按服务器北京时间算（app.core.clock），不各处手写 date.today()。"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from app.core import clock
from app.project import my_tasks, research

APP = Path(__file__).resolve().parents[1] / "app"
# 项目交付侧（项目区、接口、代理、后台任务）一律不得用进程本地时区的 date.today()；知识区、运维命令另议
SCAN = [APP / "project", APP / "api", APP / "core" / "proxy.py", APP / "worker.py"]
ALLOW: set[str] = set()          # 白名单：确需本地日期的写 "相对 app 的路径:行内容片段"，并在旁边注明理由
BARE = re.compile(r"(?<![\w.])date\.today\(\)")


def _files() -> list[Path]:
    return [f for s in SCAN for f in ([s] if s.is_file() else sorted(s.rglob("*.py")))]


def test_no_bare_date_today_in_delivery_side() -> None:
    hits = [f"{f.relative_to(APP).as_posix()}:{n}" for f in _files()
            for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1)
            if BARE.search(line.split("#", 1)[0]) and f"{f.relative_to(APP).as_posix()}:{line.strip()}" not in ALLOW]
    assert hits == [], f"改用 app.core.clock.today()（北京时间）：{hits}"


class _Frozen(datetime):
    at = datetime(2026, 12, 28, 16, 30, tzinfo=timezone.utc)   # UTC 16:30 = 北京 12-29 00:30

    @classmethod
    def now(cls, tz=None):  # type: ignore[override]
        return cls.at if tz else cls.at.replace(tzinfo=None)


@pytest.fixture
def frozen(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock, "datetime", _Frozen)


def test_clock_is_beijing_next_day_after_utc_1600(frozen: None) -> None:
    assert clock.today() == date(2026, 12, 29)
    assert research.bj_today() == date(2026, 12, 29)             # 旧位置保留，同一口径


def test_my_tasks_overdue_and_layer_use_beijing_day(frozen: None) -> None:
    due_utc_today = my_tasks.Task(kind="selfeval", ref_id=1, title="自评", link="/x", due=date(2026, 12, 28))
    due_bj_today = my_tasks.Task(kind="selfeval", ref_id=2, title="自评", link="/x", due=date(2026, 12, 29))
    assert due_utc_today.overdue_on(clock.today())                # UTC 还是 28 日，北京已过 28 日：逾期
    ranked = {t.ref_id: t.layer for t in my_tasks.rank([due_utc_today, due_bj_today], my_tasks.Weights(1, 1, 10))}
    assert ranked[2] == "today"                                   # 北京今天到期：今天必须（按 UTC 会落到“本周”）
