"""三期 B25②：缺口池表 kb_gaps（知识区 k0019）、每周计划任务、关闭率与平均关闭时长。"""
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import delete, select

from app.core.db import SessionLocal
from app.kb import gap_pool
from app.kb.acquisition import Signal
from app.models import AuditLog, KbGap, KbSource
from app.services import jobs

TODAY = date(2026, 12, 7)


@pytest.fixture(autouse=True)
def clean():
    with SessionLocal() as db:
        db.execute(delete(KbGap))
        db.execute(delete(KbSource).where(KbSource.url.like("https://gp.example.gov.cn/%")))
        db.commit()
    yield


def _active_source(db, url: str) -> None:
    now = datetime.now(timezone.utc)
    db.add(KbSource(code=f"SR-G{uuid4().hex[:8]}", name="测试来源", url=url, host="gp.example.gov.cn",
                    license="公开发布", authority_kind="法律", authority_level=1, status="active",
                    created_by="t", created_at=now, updated_at=now))
    db.commit()


def test_record_merges_and_dedupes_events():
    with SessionLocal() as db:
        gap_pool.record(db, [Signal("GB/T 22239", "external", "EV-1", impact=3, authority=2),
                             Signal("GB/T 22239", "usage", "EV-2", impact=8, due=date(2026, 12, 20))])
        gap_pool.record(db, [Signal("GB/T 22239", "external", "EV-1")])       # 同一事件不重复计
        g = db.scalar(select(KbGap).where(KbGap.gap_key == "GB/T 22239"))
        assert g.status == "open" and g.events == ["EV-1", "EV-2"]
        assert g.kinds == {"external": 1, "usage": 1} and g.impact == 8 and g.authority == 2
        assert g.due == date(2026, 12, 20)


def test_record_rejects_raw_text_in_event_ref():
    with SessionLocal() as db, pytest.raises(ValueError):
        gap_pool.record(db, [Signal("K1", "usage", "客户说他们的口令是 abc")])


def test_run_week_plans_by_whitelist_threshold_and_cap():
    url = "https://gp.example.gov.cn/law-1"
    with SessionLocal() as db:
        _active_source(db, "https://gp.example.gov.cn/")
        gap_pool.record(db, [Signal(url, "external", "EV-10", impact=5, authority=1),
                             Signal("GB/T 99999", "external", "EV-11", impact=1),
                             Signal("GB/T 88888", "usage", "EV-12", impact=1),
                             Signal("GB/T 77777", "business", "EV-13", impact=0)])
        out = gap_pool.run_week(db, TODAY, thresholds={"usage": 2}, cap=1)   # #2246：cap 只限来源确认，直接采集不占
        assert out == {"direct": 1, "confirm": 1, "deferred": 1, "waiting": 1}
        plans = {g.gap_key: g.plan for g in db.scalars(select(KbGap))}
        assert plans[url] == "direct" and plans["GB/T 88888"] == "waiting"
        assert sorted(plans.values()) == ["confirm", "deferred", "direct", "waiting"]
        assert all(g.planned_at is not None and g.score >= 0 for g in db.scalars(select(KbGap)))
        detail = db.scalars(select(AuditLog.detail).where(AuditLog.action == "kb.gap.week")).all()
        assert detail and all("GB/T" not in d and "gp.example" not in d for d in detail)  # 审计只记数量


def test_close_reopen_and_stats():
    with SessionLocal() as db:
        gap_pool.record(db, [Signal("K-A", "usage", "E1"), Signal("K-B", "usage", "E2"), Signal("K-C", "usage", "E3")])
        t0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
        for k in ("K-A", "K-B", "K-C"):
            db.scalar(select(KbGap).where(KbGap.gap_key == k)).opened_at = t0
        db.commit()
        gap_pool.close(db, "K-A", "published", now=t0 + timedelta(days=2))
        gap_pool.close(db, "K-B", "dropped", now=t0 + timedelta(days=4))
        with pytest.raises(ValueError):
            gap_pool.close(db, "K-C", "随便写")
        with pytest.raises(LookupError):
            gap_pool.close(db, "K-A", "published")                       # 已关闭的不能再关
        s = gap_pool.stats(db)
        assert s["total"] == 3 and s["closed"] == 2 and s["open"] == 1
        assert s["close_rate"] == pytest.approx(2 / 3, abs=1e-3) and s["avg_close_days"] == pytest.approx(3.0)
        assert s["by_reason"] == {"published": 1, "dropped": 1}
        gap_pool.record(db, [Signal("K-A", "external", "E9")])           # 关闭后又来新信号：重新打开
        g = db.scalar(select(KbGap).where(KbGap.gap_key == "K-A"))
        assert g.status == "open" and g.closed_at is None and g.reopened == 1 and g.close_reason == ""


def test_weekly_job_registered_and_runs():
    assert gap_pool.JOB_KIND in jobs.registered()
    with SessionLocal() as db:
        gap_pool.record(db, [Signal("K-J", "usage", "E1")])   # 业务需求缺口只认对账（六期 B70），这里用使用信号
    gap_pool._job({"today": TODAY.isoformat(), "cap": 10_000}, None)   # 共享库里别的测试留下的缺口不挤占名额
    with SessionLocal() as db:
        assert db.scalar(select(KbGap).where(KbGap.gap_key == "K-J")).plan == "confirm"


# ③ 下发包导出 / 回传批次导入（CLI kb-acquire-dispatch、kb-acquire-import）
import hashlib  # noqa: E402
import json  # noqa: E402

from app import cli  # noqa: E402

GP = "https://gp.example.gov.cn/"


def _planned_direct(db) -> str:
    _active_source(db, GP)
    url = GP + "law/1.html"
    gap_pool.record(db, [Signal(url, "external", "EV-D1", impact=5)])
    gap_pool.record(db, [Signal("GB/T 99999", "usage", "EV-D2")])          # 不是网址 → 来源确认，不下发
    gap_pool.run_week(db, TODAY)
    return url


def test_dispatch_package_only_direct_whitelisted(tmp_path):
    with SessionLocal() as db:
        url = _planned_direct(db)
        pkg = gap_pool.dispatch_package(db)
        assert [t["url"] for t in pkg["tasks"]] == [url]
        assert set(pkg) == {"format", "tasks"}
        a = db.scalar(select(AuditLog).where(AuditLog.action == "kb.gap.dispatch").order_by(AuditLog.id.desc()))
        assert a is not None and json.loads(a.detail)["tasks"] == 1
    out = tmp_path / "pkg.json"
    assert cli.main(["kb-acquire-dispatch", "--out", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["tasks"][0]["url"] == url


def _batch(tmp_path, url: str, *, tamper: bool = False, extra: bool = False):
    b = tmp_path / "batch"
    b.mkdir()
    (b / "a.html").write_bytes(b"<html>public</html>")
    digest = hashlib.sha256(b"<html>public</html>").hexdigest()
    if tamper:
        (b / "a.html").write_bytes(b"changed")
    if extra:
        (b / "x.bin").write_bytes(b"?")
    (b / "manifest.json").write_text(json.dumps({"files": [{"file": "a.html", "sha256": digest, "url": url}]}),
                                     encoding="utf-8")
    return b


def test_import_rejects_bad_batch_and_records_categories_only(tmp_path):
    with SessionLocal() as db:
        url = _planned_direct(db)
    b = _batch(tmp_path, url, tamper=True, extra=True)
    assert cli.main(["kb-acquire-import", str(b)]) == 2
    with SessionLocal() as db:
        a = db.scalar(select(AuditLog).where(AuditLog.action == "kb.gap.return").order_by(AuditLog.id.desc()))
        assert a.result == "blocked" and json.loads(a.detail)["problems"] == {"extra": 1, "sha256": 1}
        assert "a.html" not in a.detail
        assert db.scalar(select(KbGap).where(KbGap.gap_key == url)).status == "open"


def test_import_rejects_offlist_url(tmp_path):
    with SessionLocal() as db:
        _planned_direct(db)
    b = _batch(tmp_path, "https://evil.example.com/a.html")
    assert cli.main(["kb-acquire-import", str(b)]) == 2


def test_import_ok_closes_collected_gaps(tmp_path):
    with SessionLocal() as db:
        url = _planned_direct(db)
    b = _batch(tmp_path, url)
    assert cli.main(["kb-acquire-import", str(b)]) == 0                  # 不带 --manifest：只核对、关缺口
    with SessionLocal() as db:
        g = db.scalar(select(KbGap).where(KbGap.gap_key == url))
        assert g.status == "closed" and g.close_reason == "collected"
        a = db.scalar(select(AuditLog).where(AuditLog.action == "kb.gap.return").order_by(AuditLog.id.desc()))
        assert a.result == "allowed" and json.loads(a.detail)["files"] == 1 and json.loads(a.detail)["closed"] == 1


def test_publish_manifest_built_from_registry_and_unmatched_listed(tmp_path):
    import csv
    import io

    with SessionLocal() as db:
        url = _planned_direct(db)
        src = db.scalar(select(KbSource).where(KbSource.url == GP))
        src.publisher = "虚拟发布机关"
        db.commit()
        b = _batch(tmp_path, url)
        text, unmatched = gap_pool.publish_manifest(db, b)
    rows = list(csv.DictReader(io.StringIO(text)))
    assert unmatched == []
    assert rows == [{"文件名": "a.html", "名称": "测试来源", "文号/标准号": "", "版本": "", "发布机关": "虚拟发布机关", "原网址": url,
                     "现行状态": "现行", "获取方式": "已下载",
                     "sha256": hashlib.sha256(b"<html>public</html>").hexdigest()}]


def test_publish_manifest_skips_files_without_registered_source(tmp_path):
    with SessionLocal() as db:
        _planned_direct(db)
        src = db.scalar(select(KbSource).where(KbSource.url == GP))
        src.status = "candidate"                                    # 候选来源不算登记，不能自动入库
        db.commit()
        text, unmatched = gap_pool.publish_manifest(db, _batch(tmp_path, GP + "law/1.html"))
    assert unmatched == ["a.html"] and text.count("\n") == 1          # 只有表头


def test_import_auto_manifest_needs_as_and_hands_csv_to_publish(tmp_path, monkeypatch):
    with SessionLocal() as db:
        url = _planned_direct(db)
    b = _batch(tmp_path, url)
    assert cli.main(["kb-acquire-import", str(b), "--auto-manifest"]) == 1
    seen: dict = {}

    def fake_publish(args):
        seen["csv"] = open(args.manifest, encoding="utf-8").read()
        seen["dir"] = args.dir
        return 0

    monkeypatch.setattr(cli.kb, "kb_source_publish", fake_publish)
    assert cli.main(["kb-acquire-import", str(b), "--auto-manifest", "--as", "kbadmin"]) == 0
    assert "测试来源" in seen["csv"] and seen["dir"] == str(b)


def test_weekly_job_patrols_active_sources_into_dispatch():
    """正式来源每周自动登记定时巡检缺口，白名单内直接进下发包；同一周重复跑不重复计，采集关闭后下周再开。"""
    with SessionLocal() as db:
        _active_source(db, GP)
        db.add(KbSource(code="SR-G9998", name="试用来源", url="https://gp.example.gov.cn/trial/", host="gp.example.gov.cn",
                        license="公开发布", authority_kind="法律", authority_level=1, status="trial", created_by="t"))
        db.commit()
    gap_pool._job({"today": TODAY.isoformat()}, None)
    gap_pool._job({"today": TODAY.isoformat()}, None)          # 同一周再跑一次
    with SessionLocal() as db:
        g = db.scalar(select(KbGap).where(KbGap.gap_key == GP))
        assert g is not None and g.plan == "direct" and g.kinds == {"schedule": 1}
        assert db.scalar(select(KbGap).where(KbGap.gap_key.like("%/trial/%"))) is None   # 只巡检正式来源
        assert [t["url"] for t in gap_pool.dispatch_package(db)["tasks"] if t["url"].startswith(GP)] == [GP]
        gap_pool.close(db, GP, "collected")
    gap_pool._job({"today": TODAY.isoformat()}, None)          # 本周已采集，不再打开
    with SessionLocal() as db:
        assert db.scalar(select(KbGap.status).where(KbGap.gap_key == GP)) == "closed"
    gap_pool._job({"today": (TODAY + timedelta(days=7)).isoformat()}, None)   # 下周再巡检
    with SessionLocal() as db:
        g = db.scalar(select(KbGap).where(KbGap.gap_key == GP))
        assert g.status == "open" and g.plan == "direct" and g.reopened == 1



def test_first_collect_only_never_seen_sources():
    """立即全量（负责人 11-27）：只给从没登记过缺口的正式来源记首采信号，已采过、已关闭的不重开；白名单内首采都排进 direct（#2246 起不占 cap）。"""
    with SessionLocal() as db:
        gap_pool.first_collect(db, TODAY, cap=2000)      # 先消化其他测试留下的正式来源，下面只数本测试的
        for k in db.scalars(select(KbGap.gap_key).where(KbGap.status == "open")).all():
            gap_pool.close(db, k, "collected")            # 关掉它们，免得和本测试的缺口抢 cap
        for i in range(3):
            _active_source(db, f"https://gp.example.gov.cn/new{i}/")
        _active_source(db, "https://gp.example.gov.cn/old/")
        gap_pool.record(db, [Signal("https://gp.example.gov.cn/old/", "schedule", "EV-OLD")])
        gap_pool.close(db, "https://gp.example.gov.cn/old/", "collected")
        out = gap_pool.first_collect(db, TODAY, cap=2)
        assert out["new"] == 3 and out["direct"] >= 3
        plans = sorted(db.scalars(select(KbGap.plan).where(KbGap.gap_key.like("https://gp.example.gov.cn/new%"))).all())
        assert plans == ["direct"] * 3     # 只数本测试的：直接采集不占 cap=2（#2246），三条都排进
        old = db.scalar(select(KbGap).where(KbGap.gap_key == "https://gp.example.gov.cn/old/"))
        assert old.status == "closed"
        assert gap_pool.first_collect(db, TODAY, cap=2000)["new"] == 0      # 再跑不重复登记
    from app import cli
    assert cli.main(["kb-acquire-now", "--cap", "5"]) == 0


def test_recent_returns_lists_batch_ref_counts_and_result(tmp_path):
    """#978 AD18：来源与采集页“最近采集批次”只给批次哈希前缀、条数、核对结果，不给文件名与网址。"""
    from app.core.permissions import KNOWLEDGE_ADMIN
    from app.kb import gap_loop
    from app.main import app

    from .conftest import create_user, logged_in_client

    with SessionLocal() as db:
        url = _planned_direct(db)
    (tmp_path / "ok").mkdir()
    (tmp_path / "bad").mkdir()
    ok = _batch(tmp_path / "ok", url)
    bad = _batch(tmp_path / "bad", url, tamper=True, extra=True)
    assert cli.main(["kb-acquire-import", str(ok)]) == 0
    assert cli.main(["kb-acquire-import", str(bad)]) == 2
    with SessionLocal() as db:
        rows = gap_pool.recent_returns(db)
    assert rows[0]["batch"] == gap_loop.batch_ref(bad) and rows[0]["ok"] is False and rows[0]["problems"] == 2
    assert rows[1]["batch"] == gap_loop.batch_ref(ok) and rows[1]["ok"] is True
    assert rows[1]["files"] == 1 and rows[1]["closed"] == 1
    c = logged_in_client(app, create_user((KNOWLEDGE_ADMIN,)))
    r = c.get("/api/kb/sources/returns")
    assert r.status_code == 200, r.text
    assert r.json()[0]["batch"] == rows[0]["batch"] and "a.html" not in r.text and url not in r.text


def test_import_ok_drops_batch_from_return_stuck_card(tmp_path):
    """#2541：重传（清单变了）或删掉 .fail 行后重导，脚本里失败次数已归零、不会再记 ok；
    导入成功时平台自己把这一批从“回传批次连续失败”卡上去掉，卡上没批次了就关卡。核对没过的不动卡。"""
    from app.kb import gap_loop
    from app.models import KbAlarm

    with SessionLocal() as db:
        for a in db.scalars(select(KbAlarm).where(KbAlarm.kind == "return_stuck", KbAlarm.status == "open")):
            a.status = "resolved"
        db.commit()
        url = _planned_direct(db)
        card = gap_loop.return_stuck(db, "batch", ok=False)
        gap_loop.return_stuck(db, "other-p01", ok=False)
        card_id = card.id
    bad = tmp_path / "bad"
    bad.mkdir()
    assert cli.main(["kb-acquire-import", str(_batch(bad, url, tamper=True))]) == 2
    with SessionLocal() as db:
        assert db.get(KbAlarm, card_id).batches == ["batch", "other-p01"]
    assert cli.main(["kb-acquire-import", str(_batch(tmp_path, url))]) == 0
    with SessionLocal() as db:
        a = db.get(KbAlarm, card_id)
        assert a.status == "open" and a.batches == ["other-p01"]
        gap_loop.return_stuck(db, "other-p01", ok=True)
        assert db.get(KbAlarm, card_id).status == "resolved"
