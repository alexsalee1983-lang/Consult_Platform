"""#2272 N5：知识流水线持续节拍与每日对账——五环节流入流出、连续 6 小时零流出告警、每日 09:00 日报、周计划按存量触发。"""
import json
import secrets
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app import worker
from app.core import audit
from app.core.db import SessionLocal
from app.kb import flow_beat as fb
from app.kb import gap_loop
from app.models import AuditLog, KbAlarm, KbDispatchPack, KbItem, KbReview, KbVersion

FUTURE = datetime(2099, 3, 1, 4, 0, tzinfo=timezone.utc)    # 远期时间窗：别的用例写的行都落在窗外


def _version(db, **kw) -> KbVersion:
    item = KbItem(doc_id=f"L1-TST-FLW-{secrets.token_hex(3)}", layer="L1", domain="TST", product="SOC",
                  doc_type="SRC", stage="通用", import_key=f"flw-{secrets.token_hex(3)}")
    v = KbVersion(version=1, status=kw.pop("status", "in_review"), title="虚拟办法 第一条", body="第一条 虚拟条款",
                  source_type="public", **kw)
    v.item = item
    db.add(item)
    db.add(v)
    db.flush()
    return v


def _flows(**out: int) -> dict:
    return {s: {"in": 1, "out": out.get(s, 1), "stock": 1} for s in fb.STAGES}


def test_flows_count_each_stage_in_window():
    t = FUTURE - timedelta(hours=1)
    with SessionLocal() as db:
        db.add(KbDispatchPack(code=f"T{secrets.token_hex(5)}", batch="2099-W09", urls=["https://a.example/1", "https://a.example/2"],
                              created_at=t))
        db.add(KbDispatchPack(code=f"T{secrets.token_hex(5)}", batch="2099-W09", status="passed",
                              urls=["https://a.example/3"] * 3, created_at=t - timedelta(days=9), returned_at=t))
        v = _version(db, created_at=t)
        db.add(KbReview(version_id=v.id, reviewer="agent:kb-reviewer", review_role="agent_fill", decision="approve", created_at=t))
        db.add(KbReview(version_id=v.id, reviewer="platform:disposition", review_role="disposition", decision="flag", created_at=t))
        c = _version(db, status="candidate", candidate_since=t, sample_state="passed", created_at=t - timedelta(days=9))
        db.add(KbReview(version_id=c.id, reviewer="agent:kb-sampler", review_role="sample_agent", decision="approve", created_at=t))
        _version(db, status="published", published_at=t, created_at=t - timedelta(days=9))
        db.commit()
        got = fb.flows(db, 6, now=FUTURE)
    assert got["collect"]["in"] == 2 and got["collect"]["out"] == 3
    assert got["ingest"]["in"] == 3 and got["ingest"]["out"] == 1
    assert got["review"]["in"] == 1 and got["review"]["out"] == 1          # 去向状态记录不算初审流出
    assert got["sample"]["in"] == 1 and got["sample"]["out"] == 1
    assert got["publish"]["in"] == 1 and got["publish"]["out"] == 1
    assert got["review"]["stock"] >= 1 and got["collect"]["stock"] >= 2
    assert set(got) == set(fb.STAGES)


def test_stalled_is_any_stage_with_zero_outflow():
    assert fb.stalled(_flows()) == []
    assert fb.stalled(_flows(sample=0, publish=0)) == ["sample", "publish"]


def test_sample_waiting_only_on_humans_is_not_stalled():
    """#2308（负责人 12-28）：抽检存量全是等知识专家人工抽检的（manual），单列“等人工”，不报停滞。"""
    fl = _flows(sample=0)
    fl["sample"].update(stock=5, manual=5)
    assert fb.stalled(fl) == []
    fl["sample"].update(stock=5, manual=3)                    # 还有 Agent 能抽的，零流出照报
    assert fb.stalled(fl) == ["sample"]


def test_flows_sample_counts_manual(monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "kb_sample_agent_src", True)
    monkeypatch.setattr(get_settings(), "kb_sample_agent_accuracy_min", 0.0)     # 别的用例留下的校准记录不影响
    with SessionLocal() as db:
        before = fb.flows(db, 6, now=FUTURE)["sample"]
        a = _version(db, status="candidate", sample_state="pending", auto_review="platform")
        b = _version(db, status="candidate", sample_state="pending", auto_review="agent")
        b.item.doc_type = "MTD"
        db.commit()
        got = fb.flows(db, 6, now=FUTURE)["sample"]
        db.delete(a)
        db.delete(b)
        db.commit()
    assert got["stock"] == before["stock"] + 2 and got["manual"] == before["manual"] + 1


@pytest.fixture
def no_card():
    with SessionLocal() as db:
        for a in db.scalars(select(KbAlarm).where(KbAlarm.kind == fb.ALARM_KIND, KbAlarm.status == "open")):
            a.status = "resolved"
        db.commit()
    yield


def test_watch_opens_one_card_then_resolves(monkeypatch, no_card):
    monkeypatch.setattr(fb, "flows", lambda db, hours, now=None: _flows(publish=0))
    with SessionLocal() as db:
        assert fb.watch(db, now=FUTURE)["stalled"] == ["publish"]
        fb.watch(db, now=FUTURE)
        cards = list(db.scalars(select(KbAlarm).where(KbAlarm.kind == fb.ALARM_KIND, KbAlarm.status == "open")))
        assert len(cards) == 1 and cards[0].counts["stages"] == ["发布"] and cards[0].count == 1
        monkeypatch.setattr(fb, "flows", lambda db, hours, now=None: _flows(publish=0, collect=0))
        fb.watch(db, now=FUTURE)
        db.refresh(cards[0])
        assert cards[0].count == 2 and cards[0].counts["stages"] == ["采集", "发布"]
        a = db.scalar(select(AuditLog).where(AuditLog.action == fb.STALL_ACTION).order_by(AuditLog.id.desc()).limit(1))
        assert a is not None and json.loads(a.detail)["stalled"] == ["collect", "publish"]
        monkeypatch.setattr(fb, "flows", lambda db, hours, now=None: _flows())
        assert fb.watch(db, now=FUTURE)["stalled"] == []
        db.refresh(cards[0])
        assert cards[0].status == "resolved" and cards[0].resolved_by == "platform"
    assert fb.ALARM_KIND in gap_loop.ALARM_KINDS                       # 知识管理员报警卡有中文名


def test_daily_report_once_per_beijing_day_after_nine(monkeypatch):
    monkeypatch.setattr(fb, "flows", lambda db, hours, now=None: _flows(sample=0))
    day = datetime(2099, 5, 6, tzinfo=timezone(timedelta(hours=8)))
    with SessionLocal() as db:
        assert fb.daily_report(db, now=day.replace(hour=8, minute=59)) is None       # 北京时间 09:00 前不报
        got = fb.daily_report(db, now=day.replace(hour=9, minute=1))
        assert got is not None and got["day"] == "2099-05-06" and got["stalled_6h"] == ["sample"]
        assert fb.daily_report(db, now=day.replace(hour=15)) is None                 # 同日只报一次
        a = db.scalar(select(AuditLog).where(AuditLog.action == fb.DAILY_ACTION).order_by(AuditLog.id.desc()).limit(1))
        assert a is not None and json.loads(a.detail)["flows"]["review"]["out"] == 1
        assert fb.daily_report(db, now=day.replace(hour=9) + timedelta(days=1)) is not None


@pytest.mark.parametrize(("pending", "direct", "waiting", "due"), [
    (False, 0, 5, True),              # 在途直接采集已消化、还有待排缺口 → 立刻排计划，不等一周
    (False, fb.gap_pool.DEFAULT_CAP, 5, False),   # 在途已满额 → 等采集机消化
    (False, 0, 0, False),             # 没有待排缺口
    (True, 0, 5, False),              # 已有没做完的计划任务
])
def test_plan_due_by_stock(pending, direct, waiting, due):
    assert fb.plan_due(pending=pending, direct=direct, waiting=waiting) is due


def test_beat_plan_enqueues_gap_week_when_due(monkeypatch):
    monkeypatch.setattr(fb, "_plan_stock", lambda db: (False, 0, 3))
    with SessionLocal() as db:
        jid = fb.beat_plan(db)
        assert jid is not None
        monkeypatch.setattr(fb, "_plan_stock", lambda db: (True, 0, 3))
        assert fb.beat_plan(db) is None


def test_worker_hourly_beat_calls_tick_and_swallows_errors(monkeypatch):
    calls = []
    monkeypatch.setattr(fb, "tick", lambda db: calls.append(1) or {})
    worker._kb_flow()
    monkeypatch.setattr(fb, "tick", lambda db: 1 / 0)
    worker._kb_flow()                  # 出错只记日志，不打断 worker 循环
    assert calls == [1]


def test_flows_calibration_waits_on_humans(monkeypatch):
    """#2331：校准抽中（Agent 结论待知识专家复核）的候选单列“等人工”，不计 Agent 抽检停滞。"""
    from app.core.config import get_settings
    from app.kb import agent_sample
    monkeypatch.setattr(get_settings(), "kb_sample_agent_src", True)
    monkeypatch.setattr(get_settings(), "kb_sample_agent_accuracy_min", 0.0)
    with SessionLocal() as db:
        before = fb.flows(db, 6, now=FUTURE)["sample"]
        a = _version(db, status="candidate", sample_state="pending", auto_review="platform")
        a.reviews.append(KbReview(reviewer=agent_sample.REVIEWER, review_role=agent_sample.ROLE, decision="approve",
                                  comment="校准抽中", findings={"verdict": "passed", "calibration": True}))
        db.commit()
        got = fb.flows(db, 6, now=FUTURE)["sample"]
        for r in list(a.reviews):
            db.delete(r)
        db.delete(a)
        db.commit()
    assert got["stock"] == before["stock"] + 1 and got["manual"] == before["manual"] + 1
    assert got["calib"] == before["calib"] + 1


# ---- #2345：停滞告警带上可能的配置原因（只出提示，不读正文） ----

HINT_AT = datetime(2097, 6, 1, tzinfo=timezone.utc)      # 另一个远期窗口：不与上面用例写的下发包重叠


def test_hints_name_missing_config(monkeypatch, tmp_path):
    from app.core.config import get_settings

    s = get_settings()
    monkeypatch.setattr(s, "kb_ingest_dir", "")
    monkeypatch.setattr(s, "kb_batch_dir", str(tmp_path / "empty"))
    (tmp_path / "empty").mkdir()
    with SessionLocal() as db:
        got = fb.hints(db, ["collect", "ingest", "review"], now=HINT_AT)
    assert any("kb_acquire_sync" in h for h in got)          # 近 24 小时没出下发包
    assert any("KB_INGEST_DIR" in h for h in got)
    assert any("KB_DOWNLOADS_DIR" in h for h in got)          # 下载目录没有清单
    (tmp_path / "empty" / "m.csv").write_text("x", encoding="utf-8")
    monkeypatch.setattr(s, "kb_ingest_dir", str(tmp_path))
    with SessionLocal() as db:
        db.add(KbDispatchPack(code=f"T{secrets.token_hex(5)}", batch="2099-W09", urls=["https://a.example/1"],
                              created_at=HINT_AT - timedelta(hours=2)))
        db.commit()
        assert fb.hints(db, ["collect", "ingest"], now=HINT_AT) == []
        assert fb.hints(db, [], now=HINT_AT) == []


def test_watch_logs_and_records_hints(monkeypatch, caplog, no_card):
    monkeypatch.setattr(fb, "flows", lambda db, hours, now=None: {s: {"in": 0, "out": 0, "stock": 0} for s in fb.STAGES})
    monkeypatch.setattr(fb, "hints", lambda db, bad, now=None: ["示例提示"])
    with SessionLocal() as db:
        got = fb.watch(db, now=FUTURE)
    assert got["hints"] == ["示例提示"]
    assert any("示例提示" in r.getMessage() for r in caplog.records)


def test_recent_reports_latest_per_day_newest_first():
    """#2350：kb-flow --daily N 读最近 N 份日报，结果单脚本据此判连续达标。"""
    days = ["2098-01-01", "2098-01-02", "2098-01-02", "2098-01-03"]
    with SessionLocal() as db:
        for i, d in enumerate(days):
            audit.record(db, actor="platform", action=fb.DAILY_ACTION, result="allowed",
                         day=d, flows=_flows(publish=i), stalled_6h=[])
        db.commit()
        got = [r for r in fb.recent_reports(db, 50) if r["day"].startswith("2098-")]
    assert [r["day"] for r in got] == ["2098-01-03", "2098-01-02", "2098-01-01"]
    assert got[1]["flows"]["publish"]["out"] == 2                     # 同日取最后一份


def test_recent_reports_stops_at_n_and_cli_prints(capsys):
    """#2350：只取 n 份；kb-flow --daily 文本与 JSON 两种输出，有日报返回 0。"""
    from app.cli import main as cli_main
    with SessionLocal() as db:
        audit.record(db, actor="platform", action=fb.DAILY_ACTION, result="allowed",
                     day="2099-12-30", flows=_flows(publish=7), stalled_6h=[])
        db.commit()
        assert len(fb.recent_reports(db, 1)) == 1
    assert cli_main(["kb-flow", "--daily", "1"]) == 0
    assert "出 " in capsys.readouterr().out
    assert cli_main(["kb-flow", "--daily", "1", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out.strip().splitlines()[-1])["reports"]) == 1

# ---- #2349：终态流量口径（发布 + 驳回 + 重提），补全 / 抽检覆盖旧行刷新 created_at 不再虚高 ----

TERM_AT = datetime(2096, 7, 1, 4, 0, tzinfo=timezone.utc)   # 又一个远期窗口：不与上面用例重叠


def test_terminal_counts_published_rejected_resubmitted():
    t = TERM_AT - timedelta(hours=1)
    old = TERM_AT - timedelta(days=9)
    with SessionLocal() as db:
        before = fb.terminal(db, TERM_AT - timedelta(hours=6), TERM_AT)
        _version(db, status="published", published_at=t, created_at=old)
        r = _version(db, status="rejected", created_at=old)
        db.add(KbReview(version_id=r.id, reviewer="agent:kb-reviewer", review_role="agent", decision="reject", created_at=t))
        nv = _version(db, status="in_review", submitted_at=t, created_at=t)
        nv.version = 2                                              # 驳回后改了再建新版本提交 = 重提
        # 重扫：补全覆盖旧行刷新 created_at，旧口径会数进 handled15m / 初审流出，终态不算
        s = _version(db, status="in_review", submitted_at=old, created_at=old)
        db.add(KbReview(version_id=s.id, reviewer="agent:kb-reviewer", review_role="agent_fill", decision="approve", created_at=t))
        db.commit()
        got = fb.terminal(db, TERM_AT - timedelta(hours=6), TERM_AT)
    assert got["published"] == before["published"] + 1
    assert got["rejected"] == before["rejected"] + 1
    assert got["resubmitted"] == before["resubmitted"] + 1
    assert got["total"] == got["published"] + got["rejected"] + got["resubmitted"]


def test_rescan_only_is_stalled_by_terminal_flow(no_card):
    """只有补全 / 抽检重扫（kb_reviews 行刷新）、6 小时零发布零驳回零重提 → 报停滞（终态）。"""
    at = TERM_AT + timedelta(days=30)
    with SessionLocal() as db:
        s = _version(db, status="in_review", submitted_at=at - timedelta(days=9), created_at=at - timedelta(days=9))
        db.add(KbReview(version_id=s.id, reviewer="agent:kb-reviewer", review_role="agent_fill", decision="approve",
                        created_at=at - timedelta(hours=1)))
        db.commit()
        got = fb.watch(db, now=at)
        card = db.scalar(select(KbAlarm).where(KbAlarm.kind == fb.ALARM_KIND, KbAlarm.status == "open").limit(1))
    assert got["flows"]["review"]["out"] >= 1                   # 旧口径看着“在动”
    assert "terminal" in got["stalled"]
    assert card is not None and "终态" in card.counts["stages"]


def test_stalled_terminal_zero():
    assert fb.stalled(_flows(terminal=0)) == ["terminal"]


def test_daily_report_logs_published_24h(monkeypatch, caplog):
    import logging
    caplog.set_level(logging.INFO, logger=fb.__name__)
    monkeypatch.setattr(fb, "flows", lambda db, hours, now=None: _flows())
    monkeypatch.setattr(fb, "terminal", lambda db, since, now: {"published": 3, "rejected": 2, "resubmitted": 1, "total": 6})
    day = datetime(2096, 9, 6, 9, 30, tzinfo=timezone(timedelta(hours=8)))
    with SessionLocal() as db:
        got = fb.daily_report(db, now=day)
    assert got is not None and got["terminal_24h"]["published"] == 3
    assert any("published_24h=3 rejected_24h=2 resubmitted_24h=1" in r.getMessage() for r in caplog.records)


def test_probe_reports_published_24h_not_handled15m():
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[2] / "scripts"
    probe = (root / "kb_rate_probe.sh").read_text(encoding="utf-8")
    post = (root / "kb_rate_post.sh").read_text(encoding="utf-8")
    assert "handled15m={" not in probe and "published_24h" in probe and "published_at" in probe
    line = ("2096-07-01T04:00:00+0800 in_review=5 published=9 manual_open=1 published_24h=3 rejected_24h=2 "
            "resubmitted_24h=1 candidate=4 sample_pending=2")
    pat = re.search(r"grep -Evq '(\^\[0-9T:\+-\]\+ \(.*\)\$)'", post).group(1)
    assert re.fullmatch(pat.replace("[0-9T:+-]", r"[0-9T:+\-]"), line)


def test_probe_reports_return_stuck_for_heartbeat():
    """#2514：探针行尾带 return_stuck 报警卡（#2511：12-27 起开着 4 天无人看到），贴帖白名单与探针自检都放行。"""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[2] / "scripts"
    probe = (root / "kb_rate_probe.sh").read_text(encoding="utf-8")
    post = (root / "kb_rate_post.sh").read_text(encoding="utf-8")
    assert "kind='return_stuck' and status='open'" in probe and "return_stuck_h=" in probe
    base = ("2096-07-01T04:00:00+0800 in_review=5 published=9 manual_open=1 published_24h=3 rejected_24h=2 "
            "resubmitted_24h=1 candidate=4 sample_pending=2")
    pat = re.search(r"grep -Evq '(\^\[0-9T:\+-\]\+ \(.*\)\$)'", post).group(1).replace("[0-9T:+-]", r"[0-9T:+\-]")
    for line in (base, base + " return_stuck=1 return_stuck_h=96", base + " return_stuck=0 return_stuck_h=0"):
        assert re.fullmatch(pat, line), line
    assert not re.fullmatch(pat, base + " return_stuck=x")
    self_check = re.search(r"grep -Eq '\^(in_review=.*)\$'; then", probe).group(1)
    assert re.fullmatch(self_check, base.split(" ", 1)[1] + " return_stuck=1 return_stuck_h=96")
    assert not re.fullmatch(self_check, base.split(" ", 1)[1])
