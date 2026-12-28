"""六期 B81：有效期到期自动续期（X24）——到期先比对签字改动与顾问反馈，无异常自动续期并记审计，有异常降为过时出复核卡。"""
import json
import secrets
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import agent_review, auto_renew, meta, reconcile, recheck
from app.models import AuditLog, KbItem, KbReview, KbVersion, KnowledgeFeedback, Project, User

from .conftest import create_user
from .test_kb_agent_review import model  # noqa: F401  复用模型夹具

YESTERDAY = date.today() - timedelta(days=1)
BODY = "## 做法\n\n每季度核对一次日志留存策略。"


def _item(review_date: date | None = YESTERDAY, layer: str = "L3") -> tuple[str, int]:
    with SessionLocal() as db:
        item = KbItem(doc_id=f"KB-B81{secrets.token_hex(4)}", layer=layer, domain="OPS", product="SOC",
                      doc_type="MTD", stage="通用", knowledge_kind="practice")
        db.add(item)
        db.flush()
        v = KbVersion(item_id=item.id, version=1, status="published", title="日志留存做法", body=BODY,
                      source_type="expert", review_date=review_date,
                      published_at=datetime.now(UTC) - timedelta(days=800))
        db.add(v)
        db.flush()
        item.current_version_id = v.id
        db.commit()
        return item.doc_id, v.id


def _feedback(doc_id: str, rating: str = "outdated", days_ago: int = 3) -> None:
    name, _, _ = create_user()
    with SessionLocal() as db:
        p = Project(code=f"B81-{secrets.token_hex(3).upper()}", service="SOC 运营体系设计", industry="银行")
        db.add(p)
        db.flush()
        at = datetime.now(UTC) - timedelta(days=days_ago)
        db.add(KnowledgeFeedback(project_id=p.id, user_id=db.scalar(select(User.id).where(User.username == name)),
                                 doc_id=doc_id, surface="review", ref_id=secrets.randbelow(10**9), rating=rating,
                                 note="", created_at=at, updated_at=at))
        db.commit()


def _run(vid: int) -> tuple[str, KbVersion]:
    with SessionLocal() as db:
        v = db.get(KbVersion, vid)
        out = auto_renew.run(db, v)
        db.refresh(v)
        db.expunge_all()
        return out, v


def _audit(doc_id: str) -> dict:
    with SessionLocal() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.action == auto_renew.ACTION).order_by(AuditLog.id.desc()))
        log = next(r for r in rows if json.loads(r.detail).get("doc_id") == doc_id)
        assert "日志留存" not in log.detail                                   # 审计不记正文、标题
        return json.loads(log.detail)


def _stale(vid: int) -> bool:
    with SessionLocal() as db:
        v = db.get(KbVersion, vid)
        return reconcile.supply_of(v.item, v, date.today(), reconcile.load_rules()).state == "stale"


def test_expired_not_stale_before_check():
    _, vid = _item()
    assert not _stale(vid)                                                   # 不再“到期直接判过时”


def test_no_signal_renews_by_rule():
    """AC-fresh-04：到期且无签字改动、无顾问反馈——按程序规则自动续期，审计记条目编号与方式，不出复核卡。"""
    doc_id, vid = _item()
    _feedback(doc_id, "useful")                                              # “有用”不算异常
    _feedback(doc_id, "outdated", days_ago=500)                              # 上一周期的反馈不算
    with SessionLocal() as db:
        assert doc_id in {v.item.doc_id for v in auto_renew.due(db)}
    out, v = _run(vid)
    assert out == "renewed" and v.review_date == meta.default_review_date("L3", date.today(), "MTD")
    assert v.recheck_state == ""
    a = _audit(doc_id)
    assert (a["outcome"], a["by"], a["feedback"], a["old_review_date"]) == ("renewed", "rule", 0, YESTERDAY.isoformat())
    with SessionLocal() as db:
        assert doc_id not in {v.item.doc_id for v in auto_renew.due(db)}      # 续期后不再到期


def test_signal_agent_flags_to_review_card(model):  # noqa: F811
    doc_id, vid = _item()
    _feedback(doc_id)
    m = model({"renew": False, "reason": "顾问多次反馈过时"})
    out, v = _run(vid)
    assert out == "flagged" and v.review_date == YESTERDAY
    assert v.recheck_state == "pending" and v.recheck_reason.startswith(auto_renew.REASON)
    assert "反馈“过时 / 不对” 1 条" in v.recheck_reason
    assert _stale(vid)                                                       # 有异常才算过时
    sent = json.dumps(m.requests[-1], ensure_ascii=False)
    assert "签字改动 0 处" in sent and "B81" in sent                            # 只给计数，不给项目信息
    a = _audit(doc_id)
    assert (a["outcome"], a["by"], a["feedback"]) == ("flagged", "agent", 1) and a["prompt_version"]
    with SessionLocal() as db:
        assert doc_id not in {x.item.doc_id for x in auto_renew.due(db)}      # 已进复核队列，不重复处理


def test_signal_agent_renews(model):  # noqa: F811
    doc_id, vid = _item()
    _feedback(doc_id, "wrong")
    model({"renew": True, "reason": "反馈针对的是旧口径，正文已涵盖"})
    out, v = _run(vid)
    assert out == "renewed" and v.review_date > date.today() and v.recheck_state == ""
    assert _audit(doc_id)["by"] == "agent"


def test_signal_without_model_is_conservative():
    """AC-fresh-06：网关 / 模型不可用时有信号的到期条目不自动续期，保守标“过时”进复核。"""
    doc_id, vid = _item()
    _feedback(doc_id)
    out, v = _run(vid)                                                       # 未接模型：判不了就转人工复核
    assert out == "flagged" and v.recheck_state == "pending"


def test_signed_edits_count(monkeypatch, model):  # noqa: F811
    doc_id, vid = _item()
    u = recheck.Usage(removed={1, 2}, rewritten={3})
    monkeypatch.setattr(recheck, "usage", lambda db, since, cutoffs=None: {doc_id: u})
    m = model({"renew": False, "reason": "签字前改得多"})
    out, v = _run(vid)
    assert out == "flagged" and "签字改动 3 处" in v.recheck_reason
    assert "签字改动 3 处" in json.dumps(m.requests[-1], ensure_ascii=False)
    assert (_audit(doc_id)["removed"], _audit(doc_id)["rewritten"]) == (2, 1)


def test_k7_scope_waits_for_reconfirm(monkeypatch):
    doc_id, vid = _item()
    monkeypatch.setattr(agent_review, "eligible", lambda v: True)
    assert _run(vid)[0] == "waiting"                                         # 本周期 Agent 复查还没出结论
    with SessionLocal() as db:
        db.add(KbReview(version_id=vid, reviewer=agent_review.REVIEWER, review_role="reconfirm", decision="flag",
                        comment="存疑", findings={}))
        db.commit()
    out, v = _run(vid)
    assert out == "flagged" and v.recheck_state == "pending" and _audit(doc_id)["by"] == "reconfirm"


def test_not_due_skipped():
    _, vid = _item(review_date=date.today() + timedelta(days=10))
    assert _run(vid)[0] == "skipped"


def test_cli_and_worker_scan(capsys):
    from app import cli, worker

    doc_id, vid = _item()
    assert cli.main(["kb-auto-renew"]) == 0                                  # 立即扫描：无信号按规则续期
    assert "续期" in capsys.readouterr().out
    with SessionLocal() as db:
        assert db.get(KbVersion, vid).review_date > date.today()
    doc2, vid2 = _item()
    _feedback(doc2)
    worker._scan_auto_renew()                                                # worker 同一节奏扫描：有信号未接模型转复核
    with SessionLocal() as db:
        assert db.get(KbVersion, vid2).recheck_state == "pending"


def test_worker_scan_swallows_errors(monkeypatch, caplog):
    from app import worker

    def boom(db, today=None):
        raise RuntimeError("x")
    monkeypatch.setattr(auto_renew, "scan", boom)
    worker._scan_auto_renew()                                                # 出错只记日志，不拖垮 worker
    assert "到期续期扫描出错" in caplog.text


def test_agent_unavailable_or_blocked(monkeypatch):
    from app.agents import call
    from app.services import gateway

    with SessionLocal() as db:
        doc_id, vid = _item()
        v = db.get(KbVersion, vid)
        v.ref_document, v.ref_version = "GB/T 22239", "2019"
        db.commit()
        s = auto_renew.Signals(removed=0, rewritten=0, feedback=1)
        assert "依据：GB/T 22239 2019（状态 未标）" in auto_renew._message(v, s)

        def unavailable(db, name):
            raise call.AgentUnavailable("x")
        monkeypatch.setattr(call, "load", unavailable)
        assert auto_renew._agent(db, v, s)[0] is None

        class Doc:
            version = "v1"
        monkeypatch.setattr(call, "load", lambda db, name: Doc())
        for exc in (Exception.__new__(gateway.BlockedError), gateway.GatewayError("x")):
            def raiser(*a, _e=exc, **k):
                raise _e
            monkeypatch.setattr(call, "call", raiser)
            ok, reason, pv, _ = auto_renew._agent(db, v, s)
            assert ok is None and reason and pv == "v1"


def test_summary_counts_renewed_and_flagged(model):  # noqa: F811
    """#1188 D27：知识运营 › 运营指标“保鲜 · 到期续期”——近 30 天续期 / 转复核计数（读审计，只出数字）。"""
    with SessionLocal() as db:
        before = auto_renew.summary(db)
    _, vid = _item()
    _run(vid)                                                                # 无信号，按规则续期
    doc_id, vid2 = _item()
    _feedback(doc_id)
    model({"renew": False, "reason": "顾问反馈过时"})
    _run(vid2)                                                               # 有信号，Agent 判异常
    with SessionLocal() as db:
        after = auto_renew.summary(db)
        old = datetime.now(UTC) + timedelta(days=31)
        assert auto_renew.summary(db, now=old)["handled"] == 0              # 30 天窗外不计
    assert after["days"] == 30
    assert after["renewed"] - before["renewed"] == 1 and after["by_rule"] - before["by_rule"] == 1
    assert after["flagged"] - before["flagged"] == 1
    assert after["handled"] == after["renewed"] + after["flagged"]
    assert isinstance(after["pending"], int)


def test_stats_has_renew_summary():
    from app.main import app

    from .conftest import logged_in_client

    admin = logged_in_client(app, create_user(("knowledge_admin",)))
    r = admin.get("/api/kb/stats").json()["renew"]
    assert set(r) >= {"days", "handled", "renewed", "flagged", "by_rule", "by_agent", "pending"}


def _audit_counts(days: int = 30) -> dict[str, int]:
    """独立按 kb.auto_renew 审计逐条对账（不调 summary），作为“同源”的对照。"""
    since = datetime.now(UTC) - timedelta(days=days)
    out = {"renewed": 0, "flagged": 0, "by_rule": 0, "by_agent": 0}
    with SessionLocal() as db:
        for r in db.scalars(select(AuditLog).where(AuditLog.action == auto_renew.ACTION, AuditLog.at >= since)):
            d = json.loads(r.detail or "{}")
            if d.get("outcome") in ("renewed", "flagged"):
                out[d["outcome"]] += 1
                if d["outcome"] == "renewed":
                    out["by_rule" if d.get("by") == "rule" else "by_agent"] += 1
    out["handled"] = out["renewed"] + out["flagged"]
    return out


def test_stats_renew_ring_same_source_as_audit(model):  # noqa: F811
    """#2192 AC-fresh-13：运营指标“到期”环计数读续期审计（同源），不另算——
    /api/kb/stats 的 renew 与逐条数审计一致；只写审计不动条目，环随之变；条目被改回到期、但没有新审计，环不变。"""
    from app.core import audit
    from app.main import app

    from .conftest import logged_in_client

    admin = logged_in_client(app, create_user(("knowledge_admin",)))

    def ring() -> dict[str, int]:
        return admin.get("/api/kb/stats").json()["renew"]

    _, vid = _item()
    _run(vid)                                                                # 无信号，按规则续期
    doc_id, vid2 = _item()
    _feedback(doc_id)
    model({"renew": False, "reason": "顾问反馈过时"})
    _run(vid2)                                                               # 有信号，Agent 判异常转复核
    r = ring()
    for k, n in _audit_counts().items():
        assert r[k] == n, k                                                  # 与审计逐条对账一致

    with SessionLocal() as db:                                               # 只追加审计、不动任何条目
        audit.record(db, actor="platform", action=auto_renew.ACTION, result="allowed", doc_id="KB-B81SYNTH",
                     version=1, outcome="renewed", by="agent", feedback=0)
        audit.record(db, actor="platform", action=auto_renew.ACTION, result="allowed", doc_id="KB-B81SYNTH",
                     version=1, outcome="waiting")                           # 非 renewed / flagged 不计
    r2 = ring()
    assert (r2["renewed"] - r["renewed"], r2["by_agent"] - r["by_agent"], r2["handled"] - r["handled"]) == (1, 1, 1)
    assert r2["flagged"] == r["flagged"]

    with SessionLocal() as db:                                               # 条目改回已到期，但无审计 → 处理计数不变
        db.get(KbVersion, vid).review_date = YESTERDAY
        db.commit()
    r3 = ring()
    assert {k: r3[k] for k in ("handled", "renewed", "flagged")} == {k: r2[k] for k in ("handled", "renewed", "flagged")}
    assert r3["pending"] == r2["pending"] + 1                                # pending 是当前到期待处理，单独口径
