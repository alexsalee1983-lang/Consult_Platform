"""六期 B57：少量试写校准（docs/知识中心整体架构.md 12.1、12.3、12.4）——每月从最近一份每日快照抽绿格、红格，
经 agent-eval 试写 D4 对应章节打分；绿格写不好、红格写得好记偏差，汇总成可信门槛调整建议，生成规则变更待审卡给
咨询业务负责人；批准也不自动改阈值；结果只存数值、格子编号、规则版本、快照编号。只用虚拟客户与合成快照，试写打桩。"""
import json
from datetime import date, timedelta

from sqlalchemy import select

from app.agents.evalset import CaseResult
from app.core.db import SessionLocal
from app.kb import health_snapshot as hs
from app.kb import reconcile as rc
from app.kb import trial_calibration as tc
from app.main import app
from app.models import AuditLog, Job, User
from app.project import my_tasks as mt

from .conftest import create_user, logged_in_client

CFG = tc.load_config()


def _v33() -> dict:
    heat = {"SOC": {f"G{i}": {"status": "writable"} for i in range(5)}
            | {f"R{i}": {"status": "blocked"} for i in range(5)} | {"W0": {"status": "weak"}, "N0": {"status": "grey"}}}
    return {"rules_version": "r1", "recent_days": 90, "products": {"SOC": {"basis": "default", "rate": 50}},
            "heat": heat}


def _snap(db, day: date):
    snap, _ = hs.take(db, day=day, v33=_v33())
    return snap


def _fake(scores: dict[str, int | None]):
    """按颜色打桩试写得分：G* 绿格、R* 红格；None = 调用失败（不判）。"""
    def ev(db, cases):
        out = []
        for c in cases:
            s = scores[c["domain"][0]]
            r = CaseResult(id=c["id"], agent=c["agent"], product=c["product"], kind="golden",
                           status="error" if s is None else "ok")
            r.points = (0, 0) if s is None else (s, 100)
            out.append(r)
        return out, False
    return ev


def test_config_and_sample_is_stable():
    assert CFG["green"] == 3 and CFG["red"] == 3 and CFG["agent"] == "compliance-basis" and CFG["poor"] < CFG["good"]
    with SessionLocal() as db:
        snap = _snap(db, date(2091, 3, 1))
        a, b = tc.sample(snap, CFG), tc.sample(snap, CFG)
    assert a == b and len(a) == 6
    assert sorted(c[2] for c in a) == ["blocked"] * 3 + ["writable"] * 3          # 勉强、灰格不抽
    assert {c[1][0] for c in a if c[2] == "writable"} == {"G"}


def test_score_and_judge():
    ok = CaseResult(id="x", agent="a", product="SOC", kind="golden", points=(3, 4))
    assert tc.score(ok) == 75
    ok.fabricated = ["GB/T 1 第 9 条"]
    assert tc.score(ok) == 0                                          # 编造条款号记 0
    assert tc.score(CaseResult(id="x", agent="a", product="SOC", kind="golden", status="error")) is None
    assert tc.judge("writable", 40, CFG) == "lenient" and tc.judge("writable", 60, CFG) == "ok"
    assert tc.judge("blocked", 90, CFG) == "strict" and tc.judge("blocked", 60, CFG) == "ok"
    assert tc.judge("writable", None, CFG) is None


def test_suggest():
    rules = rc.load_rules()
    cells = [["SOC", f"G{i}", "writable", 10, "lenient"] for i in range(3)]
    s = tc.suggest(cells, rules, CFG)
    assert s and all(x["proposed"] != x["current"] and x["reason"] for x in s)
    assert all(x["key"].startswith("reconcile.trusted_grades.") and "依据" not in x["key"] for x in s)
    assert any("usable" not in x["proposed"] for x in s)                        # 绿格写不好 → 收紧
    loose = tc.suggest([["SOC", f"R{i}", "blocked", 95, "strict"] for i in range(3)], rules, CFG)
    assert loose and all("candidate" in x["proposed"] for x in loose)           # 红格写得好 → 放宽
    assert tc.suggest([["SOC", "G0", "writable", 90, "ok"]] * 3, rules, CFG) == []


def test_run_records_numbers_only_and_card_does_not_change_rules(monkeypatch):
    monkeypatch.setattr(tc, "_evaluate", _fake({"G": 20, "R": 60}))           # 绿格全写不好
    before = rc.load_rules()
    with SessionLocal() as db:
        snap = _snap(db, date(2091, 3, 2))
        out = tc.run(db, snap=snap)
        assert out["deviated"] == 3 and out["snapshot_id"] == snap.id and out["rules_version"] == "r1"
        row = db.scalar(select(AuditLog).where(AuditLog.action == tc.ACTION).order_by(AuditLog.id.desc()).limit(1))
        detail = json.loads(row.detail)
        assert detail["snapshot_id"] == snap.id and len(detail["cells"]) == 6 and detail["suggestions"]
        assert not any(k in detail for k in ("answers", "text", "prompt"))     # 红线 4：不存试写原文
        db.refresh(snap)
        assert snap.cells[tc.SNAP_KEY]["deviated"] == 3                      # 校准结果与规则版本记进快照
        ref = out["ref_id"]
        lead = create_user(roles=("project_lead",))
        user = db.scalar(select(User).where(User.username == lead[0]))
        cards = [t for t in mt.collect(db, user) if t.kind == tc.KIND and t.ref_id == ref]
        assert len(cards) == 1 and cards[0].group == "approve" and "规则变更" in cards[0].title
        assert cards[0].link == f"/kb/card/trial?ref={ref}"                        # 六期 A156：负责人审批抽屉直达

    expert = logged_in_client(app, create_user(roles=("knowledge_expert",)))
    body = expert.get("/api/kb/health/trial").json()
    assert body["last"]["deviated"] >= 0 and any(c["ref_id"] == ref for c in body["cards"])
    # #2455 v10 校准行“偏差 x%（阈值 5%）”：偏差占比按 偏差格 / 判过格 算，阈值取 reconcile.trial.warn_rate（默认 5）
    last = body["last"]
    assert last["rate"] == round(last["deviated"] * 100 / last["judged"], 1) and body["threshold"] == 5
    ok = {"decision": "accept", "reason": "偏差可信，按建议收紧"}
    assert expert.post(f"/api/kb/health/trial/{ref}", json=ok).status_code == 403
    c = logged_in_client(app, lead)
    assert c.post(f"/api/kb/health/trial/{ref}", json={"decision": "maybe", "reason": "理由"}).status_code == 422
    assert c.post(f"/api/kb/health/trial/{ref}", json={"decision": "accept"}).status_code == 422   # A156：批准/驳回都要写理由
    assert c.post(f"/api/kb/health/trial/{ref}", json={"decision": "accept", "reason": "口令 Abc@12345"}).status_code == 422
    assert c.post(f"/api/kb/health/trial/{ref}", json=ok).status_code == 200
    with SessionLocal() as db:
        row = db.scalar(select(AuditLog).where(AuditLog.action == tc.DECIDE_ACTION).order_by(AuditLog.id.desc()).limit(1))
        d = json.loads(row.detail)
        assert d["reason_len"] == len(ok["reason"]) and ok["reason"] not in row.detail   # 红线 4：只记长度
    assert c.post(f"/api/kb/health/trial/{ref}", json={**ok, "decision": "dismiss"}).status_code == 404
    assert all(x["ref_id"] != ref for x in c.get("/api/kb/health/trial").json()["cards"])
    assert rc.load_rules() == before                                         # 批准也不自动改阈值


def test_no_deviation_no_card(monkeypatch):
    monkeypatch.setattr(tc, "_evaluate", _fake({"G": 90, "R": None}))       # 红格调用失败不判
    with SessionLocal() as db:
        out = tc.run(db, snap=_snap(db, date(2091, 3, 3)))
        assert out["deviated"] == 0 and out["suggestions"] == [] and out["judged"] == 3
        assert all(c["ref_id"] != out["ref_id"] for c in tc.cards(db))


def test_skip_without_snapshot_or_model(monkeypatch):
    monkeypatch.setattr(hs, "latest_id", lambda db: None)
    with SessionLocal() as db:
        n = db.query(AuditLog).filter(AuditLog.action == tc.ACTION).count()
        assert tc.run(db) == {"skipped": "no_snapshot"}
        monkeypatch.setattr(tc, "_evaluate", lambda db, cases: ([], True))
        assert tc.run(db, snap=_snap(db, date(2091, 3, 4))) == {"skipped": "demo"}
        assert db.query(AuditLog).filter(AuditLog.action == tc.ACTION).count() == n


def test_enqueue_monthly(monkeypatch):
    with SessionLocal() as db:
        for j in db.scalars(select(Job).where(Job.kind == tc.JOB_KIND)):
            db.delete(j)
        db.commit()
        monkeypatch.setattr(tc, "last_run", lambda db: None)
        first = tc.enqueue_due(db)
        assert first is not None and tc.enqueue_due(db) is None                # 没做完的不重复排
        db.delete(db.get(Job, first))
        db.commit()
        monkeypatch.setattr(tc, "last_run", lambda db: date.today() - timedelta(days=3))
        assert tc.enqueue_due(db) is None                                    # 一个月内跑过不再排
        monkeypatch.setattr(tc, "last_run", lambda db: date.today() - timedelta(days=CFG["interval_days"] + 1))
        assert tc.enqueue_due(db) is not None
