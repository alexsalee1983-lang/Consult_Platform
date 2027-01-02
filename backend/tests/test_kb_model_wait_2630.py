"""#2630（#2609 平台侧 A/B）：
A. 模型不可用类临时卡点重排满仍未过的，不走在审超时 / 停滞驳回，模型恢复后自动重排；超时驳回只留给内容问题。
B. 补全前对整份来源（原件）跑一次机密级预检，命中按来源整批标记、合并提示；审计只记类别与哈希，不记原文。
"""
import json
import secrets
from datetime import timedelta

from sqlalchemy import select

from app.core.db import SessionLocal, utcnow
from app.kb import agent_review as ar
from app.kb import autopublish
from app.kb import disposition as dp
from app.kb import source_fill
from app.models import AuditLog, Job, KbItem, KbReview, KbVersion
from app.services import gateway, jobs

from .test_kb_source_fill import GOOD, SECRET, _batch, _fill, _job_payload, _model, _op, _versions  # noqa: F401
from .test_kb_source_fill import _env  # noqa: F401  (autouse 夹具：模型地址、自动发布开关)

NOW = "2027-01-02T00:00:00+00:00"                     # #2343 修复之后记的卡点
MODEL = [{"source_fill": {"stuck": ["agent"], "done": ["模型调用失败"], "attempt": 9, "at": NOW}}]


def _ago(days: float) -> str:
    return (utcnow() - timedelta(days=days)).isoformat()


def _v(doc_type: str = "SRC", ref: str = "") -> KbVersion:
    item = KbItem(doc_id=f"L1-TST-MW-{secrets.token_hex(3)}", layer="L1", domain="TST", product="SOC",
                  doc_type=doc_type, stage="通用", import_key=f"mw-{secrets.token_hex(3)}")
    v = KbVersion(version=1, status="in_review", title="虚拟办法 第一条", body="第一条 虚拟条款", source_type="public",
                  ref_document=ref or f"虚拟办法{secrets.token_hex(3)}")
    v.item = item
    return v


def _make(db, v: KbVersion, fill: dict | None = None, state: dict | None = None) -> int:
    db.add(v.item)
    db.flush()
    v.item_id = v.item.id
    db.add(v)
    db.flush()
    if fill is not None:
        db.add(KbReview(version_id=v.id, reviewer=source_fill.REVIEWER, review_role=source_fill.ROLE,
                        decision="flag", comment="虚拟", findings=fill))
    if state is not None:
        db.add(KbReview(version_id=v.id, reviewer=dp.REVIEWER, review_role=dp.ROLE, decision="flag", comment="虚拟",
                        findings={"disposition": state}))
    db.commit()
    return v.id


# ---- A. 模型不可用类：不驳回，等模型恢复后自动重排 ----

def test_src_model_class_after_put_back_waits_for_model_not_rejected():
    st = {"kind": dp.AGENT, "since": _ago(10), dp.EXHAUSTED_RETRY: 1, "retry_at": _ago(1)}
    d = dp.classify(_v(), MODEL, [source_fill.REVIEWER], st)
    assert d.kind == dp.AGENT and d.reason == dp.MODEL_WAIT and "模型恢复" in d.why


def test_definite_failure_still_rejected_after_put_back():
    bad = [{"source_fill": {"stuck": ["agent"], "done": ["Agent 返回格式无法解析"], "attempt": 9,
                            "at": "2026-12-20T00:00:00"}}]
    st = {"kind": dp.AGENT, "since": _ago(1), dp.EXHAUSTED_RETRY: 1, "retry_at": _ago(1)}
    d = dp.classify(_v(), bad, [source_fill.REVIEWER], st)
    assert d.kind == dp.REJECT and d.reason == dp.RETRY_FAILED


def test_non_src_model_class_after_put_back_waits(monkeypatch):
    monkeypatch.setattr(ar, "eligible", lambda v: True)
    failed = [{"agent": "failed", "note": "模型调用失败", "at": NOW}]
    st = {"kind": dp.AGENT, "since": _ago(10), "agent_retry": dp.AGENT_RETRY, dp.EXHAUSTED_RETRY: 1,
          "retry_at": _ago(1)}
    d = dp.classify(_v(doc_type="REF", ref="虚拟依据"), [], [ar.REVIEWER], st, agent_rows=failed)
    assert d.kind == dp.AGENT and d.reason == dp.MODEL_WAIT


def test_temp_card_not_escalated_to_stale_manual_while_model_down():
    """临时卡点（模型调用失败、未满重排次数）排了多天没进展：不转“停滞人工卡”（那条路到期会驳回），改等模型恢复重排。"""
    rows = [{"source_fill": {"stuck": ["agent"], "done": ["模型调用失败"], "attempt": 1, "at": NOW}}]
    d = dp.classify(_v(), rows, [source_fill.REVIEWER], {"kind": dp.AGENT, "since": _ago(5)})
    assert d.kind == dp.AGENT and d.reason == dp.MODEL_WAIT


def test_content_stale_still_escalates():
    rows = [{"source_fill": {"stuck": [], "filled": ["code"]}}]                 # 自动发布停滞（非模型类）照旧升级
    d = dp.classify(_v(), rows, [source_fill.REVIEWER], {"kind": dp.AUTO, "since": _ago(5)})
    assert d.kind == dp.MANUAL and d.reason == "stale"


def _fill_jobs_for(db, vid: int) -> int:
    return sum(1 for j in db.scalars(select(Job).where(Job.kind == "kb.agent_review"))
               if json.loads(j.payload or "{}").get("version_id") == vid)


def test_execute_model_wait_requeues_only_when_model_up(monkeypatch):
    monkeypatch.setattr(ar, "eligible", lambda v: True)
    down = [True]
    monkeypatch.setattr(gateway, "unavailable", lambda probe=True: down[0])
    monkeypatch.setattr(jobs, "outage_waiting", lambda db: False)
    st = {"kind": dp.AGENT, "since": _ago(10), "agent_retry": dp.AGENT_RETRY, dp.EXHAUSTED_RETRY: 1,
          "retry_at": _ago(1)}
    with SessionLocal() as db:
        vid = _make(db, _v(doc_type="REF", ref="虚拟依据"), state=st)
        db.add(KbReview(version_id=vid, reviewer=ar.REVIEWER, review_role=ar.ROLE, decision="flag", comment="虚拟",
                        findings={"agent": "failed", "note": "模型调用失败", "at": NOW}))
        db.commit()
        out = dp.execute(db, "platform")
        assert db.get(KbVersion, vid).status == "in_review" and _fill_jobs_for(db, vid) == 0   # 模型不可用：只等
        assert out["auto_drain_by"][dp.MODEL_WAIT] >= 1 and out["model_down"] is True
        down[0] = False
        dp.execute(db, "platform")
        assert db.get(KbVersion, vid).status == "in_review" and _fill_jobs_for(db, vid) == 1   # 恢复：自动重排
        s = dp.state(db, vid)
        assert s["model_retry"] == 1 and s.get("model_at")
        dp.execute(db, "platform")                                              # RETRY_HOURS 内不重复排
        assert _fill_jobs_for(db, vid) == 1


def test_execute_src_model_wait_requeues_fill(monkeypatch):
    called = []
    monkeypatch.setattr(source_fill, "enqueue_daily", lambda db: called.append(1) or 1)
    monkeypatch.setattr(gateway, "unavailable", lambda probe=True: False)
    monkeypatch.setattr(jobs, "outage_waiting", lambda db: False)
    st = {"kind": dp.AGENT, "since": _ago(10), dp.EXHAUSTED_RETRY: 1, "retry_at": _ago(1)}
    with SessionLocal() as db:
        vid = _make(db, _v(), MODEL[0], st)
        dp.execute(db, "platform")
        assert db.get(KbVersion, vid).status == "in_review" and called
        f = db.scalar(select(KbReview.findings).where(KbReview.version_id == vid,
                                                      KbReview.review_role == source_fill.ROLE))
        assert f["source_fill"]["requeue"] is True


# ---- B. 补全前整份来源机密级预检 ----

def test_precheck_marks_whole_source_and_merges_hint(tmp_path, monkeypatch):
    """补全前对整份来源先跑 guard（各路径都跑，含核验已全过不交 Agent 的），命中整批标记，不发模型。"""
    m = _model(GOOD)
    manifest, src, title = _batch(tmp_path)
    real = source_fill._text
    with SessionLocal() as db:
        autopublish.run(db, _op(db), manifest, src)
        # 入库之后才注入命中（模拟 #2629 入库预检之前就已在审的积压）
        monkeypatch.setattr(source_fill, "_text", lambda d, data: real(d, data) + SECRET)
        n0 = db.scalar(select(AuditLog.id).order_by(AuditLog.id.desc()).limit(1)) or 0
        assert source_fill.run(db, _job_payload(db))["manual"] == 3
        vs = _versions(db, title)
        sfs = [_fill(db, v).findings["source_fill"] for v in vs]
        assert all(sf["stuck"] == ["confidential"] and sf["precheck"] == 1 and sf["batch"] == 3 for sf in sfs)
        assert len({sf["src"] for sf in sfs}) == 1 and not m.requests
        a = db.scalar(select(AuditLog).where(AuditLog.id > n0, AuditLog.action == "kb.source_fill"))
        assert "IP 地址" in (a.detail or "") and "10.20.30.40" not in (a.detail or "")
        # 去向：按来源整批驳回，合并成一条提示
        got = dp.disposition_all(db)
        ds = [got[v.id] for v in vs]
        assert {d.kind for d in ds} == {dp.REJECT} and {d.reason for d in ds} == {dp.SOURCE_CONF}
        assert all("同一原件 3 条" in d.why for d in ds)
        s = dp.summary(db)
        assert s["confidential_by_source"][sfs[0]["src"]] == 3
        dp.execute(db, "platform")
        assert {db.get(KbVersion, v.id).status for v in vs} == {"rejected"}
        lines = dp.check(db)
        assert any("机密级" in x and "原件" in x for x in lines)
        assert "10.20.30.40" not in json.dumps(lines, ensure_ascii=False)
