"""#1556：采集机变化监测记录（资料仓 sources/变化监测记录.csv）自动进缺口池。

有变化 → 正式来源白名单内的网址登记外部变化缺口、计划直接采集（进下一次 kb-acquire-dispatch）；
取不到 → 转需人工下载并按 HTTP 状态归类；白名单外、首次基线、汇总行、过期行不处理；同一天同一网址不重复登记。
"""
from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select

from app.cli import kb as kb_cli
from app.core.db import SessionLocal, utcnow
from app.kb import gap_pool, watch_feed
from app.models import AuditLog, KbGap, KbSource

TODAY = date(2026, 12, 16)
HOST = "https://wf.example.gov.sg"
IN1, IN2, IN3 = f"{HOST}/act/a", f"{HOST}/act/b", f"{HOST}/act/c"
OUT = "https://other.example.org/x"
HEADER = "日期,名称,原网址,结果,HTTP,sha256,上次sha256,清单\n"


def _csv(*rows: str) -> str:
    return HEADER + "".join(r + "\n" for r in rows)


SAMPLE = _csv(
    f"2026-12-16,示范法A,{IN1},有变化,200,{'a' * 64},{'b' * 64},batch1",
    f"2026-12-16,示范法B,{IN2},取不到,403,,{'c' * 64},batch1",
    f"2026-12-16,示范法C,{IN3},首次基线,200,{'d' * 64},,batch2",
    f"2026-12-16,外站,{OUT},有变化,200,{'e' * 64},{'f' * 64},batch2",
    f"2026-11-01,示范法A旧,{IN3},有变化,200,{'a' * 64},{'b' * 64},batch1",
    "2026-12-16,（汇总）,,未变 3、首次基线 1、有变化 2、取不到 1,,,,共 7",
    "坏行,,,,",
)


@pytest.fixture(autouse=True)
def clean():
    def wipe() -> None:
        with SessionLocal() as db:
            db.execute(delete(KbGap))
            db.execute(delete(KbSource).where(KbSource.url.like(f"{HOST}%")))
            db.commit()
    wipe()
    with SessionLocal() as db:
        now = utcnow()
        db.add(KbSource(code="SR-W0001", name="示范国法规在线", url=f"{HOST}/act/", host="wf.example.gov.sg",
                        license="政府公开文本", authority_kind="法律", authority_level=1, status="active",
                        publisher="示范国总检察署", created_by="t", created_at=now, updated_at=now))
        db.commit()
    yield
    wipe()


def test_parse_keeps_change_and_unreachable_within_window():
    rows = watch_feed.parse(SAMPLE, TODAY, days=7)
    assert [(r.url, r.result) for r in rows] == [(IN1, "changed"), (IN2, "unreachable"), (OUT, "changed")]
    assert rows[1].http == "403"
    assert watch_feed.parse(SAMPLE, TODAY, days=60)[-1].url == IN3      # 放宽窗口才收旧行
    assert watch_feed.parse("", TODAY) == []


def test_feed_registers_direct_and_manual():
    with SessionLocal() as db:
        out = watch_feed.feed(db, watch_feed.parse(SAMPLE, TODAY), actor="t")
        assert out == {"changed": 1, "manual": 1, "outside": 1, "duplicate": 0}
        g1 = db.scalar(select(KbGap).where(KbGap.gap_key == IN1))
        assert g1.status == "open" and g1.plan == "direct" and g1.kinds == {"external": 1}
        assert g1.events == ["watch-20261216"]
        g2 = db.scalar(select(KbGap).where(KbGap.gap_key == IN2))
        assert g2.plan == gap_pool.MANUAL and g2.manual_reason == "blocked"
        assert db.scalar(select(KbGap).where(KbGap.gap_key == OUT)) is None
        # 进下一次下发包
        assert [t["url"] for t in gap_pool.dispatch_package(db, actor="t")["tasks"]] == [IN1]
        a = db.scalars(select(AuditLog).where(AuditLog.action == "kb.gap.watch").order_by(AuditLog.id.desc())).first()
        assert a is not None and IN1 not in (a.detail or "") and "示范法" not in (a.detail or "")


def test_feed_is_idempotent_and_keeps_held_and_closed():
    with SessionLocal() as db:
        rows = watch_feed.parse(SAMPLE, TODAY)
        watch_feed.feed(db, rows, actor="t")
        n_audit = db.query(AuditLog).filter(AuditLog.action == "kb.gap.watch").count()
        again = watch_feed.feed(db, rows, actor="t")
        assert again == {"changed": 0, "manual": 0, "outside": 1, "duplicate": 2}
        assert db.query(AuditLog).filter(AuditLog.action == "kb.gap.watch").count() == n_audit   # 没登记不记审计
        g1 = db.scalar(select(KbGap).where(KbGap.gap_key == IN1))
        assert g1.kinds == {"external": 1}
        # 采集关闭后同一天的记录不重开；第二天再变化才重开
        gap_pool.close(db, IN1, "collected", actor="t")
        assert watch_feed.feed(db, rows, actor="t")["duplicate"] == 2
        nxt = watch_feed.parse(_csv(f"2026-12-17,示范法A,{IN1},有变化,200,{'1' * 64},{'a' * 64},batch1"),
                               date(2026, 12, 17))
        assert watch_feed.feed(db, nxt, actor="t")["changed"] == 1
        db.refresh(g1)
        assert g1.status == "open" and g1.plan == "direct" and g1.reopened == 1
        # 已转需人工下载的缺口，有变化不改回直接采集
        later = watch_feed.parse(_csv(f"2026-12-18,示范法B,{IN2},有变化,200,{'1' * 64},{'c' * 64},batch1"),
                                 date(2026, 12, 18))
        watch_feed.feed(db, later, actor="t")
        g2 = db.scalar(select(KbGap).where(KbGap.gap_key == IN2))
        assert g2.plan == gap_pool.MANUAL


def test_unreachable_network_error_is_other():
    with SessionLocal() as db:
        rows = watch_feed.parse(_csv(f"2026-12-16,示范法C,{IN3},取不到,0,,,batch2"), TODAY)
        watch_feed.feed(db, rows, actor="t")
        assert db.scalar(select(KbGap).where(KbGap.gap_key == IN3)).manual_reason == "other"


def test_cli(tmp_path, capsys):
    f = tmp_path / "变化监测记录.csv"
    f.write_text(SAMPLE, encoding="utf-8-sig")
    assert kb_cli.kb_watch_feed(SimpleNamespace(csv=str(f), days=7, today="2026-12-16")) == 0
    assert "有变化 1" in capsys.readouterr().out
    assert kb_cli.kb_watch_feed(SimpleNamespace(csv=str(tmp_path / "none.csv"), days=7, today="")) == 1
