"""知识入库流水线（#1222）：批次直接发布、评测退化整批撤回、抽检不通过单条撤回、例外清单、定时排任务。"""
import hashlib
import json
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.core.permissions import KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT
from app.kb import agent_sample, autopublish, ingest_run
from app.models import AuditLog, Job, KbReview, KbVersion, User

from .conftest import create_user, logged_in_client

LAW = "示范条例\n第一条 为了规范示范管理，制定本条例。\n第二条 运营者应当建立管理制度。\n第三条 本条例自公布之日起施行。\n"
LAW2 = "示范条例\n第一条 为了规范示范管理，制定本条例。\n第二条 运营者应当建立并落实管理制度。\n第三条 本条例自公布之日起施行。\n"
HEAD = "文件名,名称,文号/标准号,现行状态,原网址,获取方式,sha256\n"


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "kb_sample_fail_max", 1.0)
    monkeypatch.setattr(s, "kb_sample_confidence", 0.3)
    monkeypatch.setattr(s, "kb_candidate_shadow", True)      # 候选观察期开着也不走候选：流水线直接发布
    monkeypatch.setattr(s, "kb_eval_min_accuracy", 0.9)
    monkeypatch.setattr(s, "kb_ingest_eval_drop_max", 0.0)
    monkeypatch.setattr(ingest_run, "previous_accuracy", lambda db: None)


def _users():
    names = [create_user((KNOWLEDGE_EXPERT,))[0] for _ in range(2)]
    with SessionLocal() as db:
        return [db.scalar(select(User).where(User.username == n)) for n in names]


def _batch(tmp: Path, title: str, text: str, sha: str = ""):
    tmp.mkdir(parents=True, exist_ok=True)
    text = text.replace("第一条 ", f"第一条 （{title}）", 1)
    data = text.encode()
    (tmp / "law.txt").write_bytes(data)
    sha = sha or hashlib.sha256(data).hexdigest()
    manifest = tmp / "list.csv"
    manifest.write_text(HEAD + f"law.txt,{title},示范令第1号,现行,https://www.example.gov.cn/1,已下载,{sha}\n",
                        encoding="utf-8")
    return manifest, tmp


def _versions(db, title):
    return list(db.scalars(select(KbVersion).where(KbVersion.ref_document == title).order_by(KbVersion.id)))


def _questions(tmp: Path) -> Path:
    q = tmp / "q.yaml"
    q.write_text("[]", encoding="utf-8")
    return q


def _acc(monkeypatch, *values):
    seq = list(values)
    monkeypatch.setattr(ingest_run, "evaluate", lambda db, user, q: seq.pop(0))


def test_batch_publish_direct_with_batch_key(tmp_path, monkeypatch):
    op, _ = _users()
    title = f"示范条例{uuid.uuid4().hex[:6]}"
    manifest, src = _batch(tmp_path / "a", title, LAW)
    _acc(monkeypatch, 0.95)
    queued: list = []
    monkeypatch.setattr(agent_sample, "enqueue", lambda db, by, ids: queued.append(ids) or 1)
    with SessionLocal() as db:
        r = ingest_run.publish(db, db.merge(op), manifest, src, "abc123", questions=_questions(tmp_path))
        assert (r.status, r.exit_code, r.batch, r.published, r.accuracy) == ("published", 0, "G-abc123", 3, 0.95)
        vs = _versions(db, title)
        assert {(v.status, v.batch_key) for v in vs} == {("published", "G-abc123")}
        assert all(v.item.current_version_id == v.id for v in vs)
        assert queued and len(queued[0]) == r.sampled == 1                 # 评测通过后才排 Agent 抽检
        log = db.scalar(select(AuditLog).where(AuditLog.action == ingest_run.ACTION).order_by(AuditLog.id.desc()))
        d = json.loads(log.detail)
        assert d["batch"] == "G-abc123" and d["status"] == "published" and title not in log.detail
        assert ingest_run.seen(db, "G-abc123")


def test_eval_degrade_rolls_back_whole_batch(tmp_path, monkeypatch):
    op, _ = _users()
    title = f"示范条例{uuid.uuid4().hex[:6]}"
    q = _questions(tmp_path)
    _acc(monkeypatch, 0.95, 0.93)
    queued: list = []
    monkeypatch.setattr(agent_sample, "enqueue", lambda db, by, ids: queued.append(ids) or 1)
    with SessionLocal() as db:
        m1, s1 = _batch(tmp_path / "1", title, LAW)
        assert ingest_run.publish(db, db.merge(op), m1, s1, "b1", questions=q).status == "published"
        v1 = {v.item.doc_id: v.id for v in _versions(db, title)}
        monkeypatch.setattr(ingest_run, "previous_accuracy", lambda db: 0.95)
        queued.clear()
        m2, s2 = _batch(tmp_path / "2", title, LAW2)                   # 第二条修订 → 新版本
        r = ingest_run.publish(db, db.merge(op), m2, s2, "b2", questions=q)
        assert (r.status, r.exit_code, r.published) == ("rolled_back", 3, 1)
        assert "下降" in r.reason and not queued                         # 撤回的批次不排抽检
        db.expire_all()
        new = db.scalar(select(KbVersion).where(KbVersion.batch_key == "G-b2"))
        assert (new.status, new.candidate_result) == ("in_review", "rolled_back")
        assert new.item.current_version_id == v1[new.item.doc_id]           # 恢复上一批的现行版本
        assert db.get(KbVersion, v1[new.item.doc_id]).status == "published"
        kinds = {(e["kind"], e.get("version_id")) for e in ingest_run.exceptions(db)}
        assert ("rolled_back", new.id) in kinds


def test_eval_below_threshold_rolls_back_new_items(tmp_path, monkeypatch):
    op, _ = _users()
    title = f"示范条例{uuid.uuid4().hex[:6]}"
    _acc(monkeypatch, 0.5)
    with SessionLocal() as db:
        m, s = _batch(tmp_path, title, LAW)
        r = ingest_run.publish(db, db.merge(op), m, s, "low", questions=_questions(tmp_path))
        assert r.status == "rolled_back" and "低于" in r.reason
        db.expire_all()
        vs = _versions(db, title)
        assert {v.status for v in vs} == {"in_review"} and all(v.item.current_version_id is None for v in vs)


def test_manual_rollback_command_admin_only(tmp_path, monkeypatch):
    from argparse import Namespace

    from app import cli
    op, _ = _users()
    admin = create_user((KNOWLEDGE_ADMIN,))[0]
    title = f"示范条例{uuid.uuid4().hex[:6]}"
    with SessionLocal() as db:
        m, s = _batch(tmp_path, title, LAW)
        ingest_run.publish(db, db.merge(op), m, s, "man", questions=None)
    assert cli.kb_batch_rollback(Namespace(batch="man", as_user=op.username)) == 1
    assert cli.kb_batch_rollback(Namespace(batch="man", as_user=admin)) == 0
    with SessionLocal() as db:
        assert {v.status for v in _versions(db, title)} == {"in_review"}


def test_sample_fail_withdraws_single_version(tmp_path, monkeypatch):
    op, checker = _users()
    title = f"示范条例{uuid.uuid4().hex[:6]}"
    monkeypatch.setattr(agent_sample, "enqueue", lambda *a: None)
    with SessionLocal() as db:
        m, s = _batch(tmp_path, title, LAW)
        ingest_run.publish(db, db.merge(op), m, s, "one", questions=None)
        vs = _versions(db, title)
        target = next(v for v in vs if v.sample_state == "pending")
        autopublish.sample_check(db, db.merge(checker), target, "fail", "条文与原件不一致")
        db.expire_all()
        vs = _versions(db, title)
        assert [(v.status, v.candidate_result) for v in vs if v.id == target.id] == [("in_review", "withdrawn")]
        assert sum(v.status == "published" for v in vs) == 2                  # 只撤这一条
        assert ("withdrawn", target.id) in {(e["kind"], e.get("version_id")) for e in ingest_run.exceptions(db)}


def test_exceptions_list_and_api(tmp_path, monkeypatch):
    op, _ = _users()
    title, bad = f"示范条例{uuid.uuid4().hex[:6]}", f"示范条例{uuid.uuid4().hex[:6]}"
    monkeypatch.setattr(agent_sample, "enqueue", lambda *a: None)
    with SessionLocal() as db:
        m, s = _batch(tmp_path / "ok", title, LAW)
        ingest_run.publish(db, db.merge(op), m, s, "exc", questions=None)
        m2, s2 = _batch(tmp_path / "bad", bad, LAW, sha="0" * 64)            # 核验失败 → 转人工
        r = ingest_run.publish(db, db.merge(op), m2, s2, "exc2", questions=None)
        assert r.manual == 3 and r.published == 0
        target = next(v for v in _versions(db, title) if v.sample_state == "pending")
        db.add(KbReview(version_id=target.id, reviewer=agent_sample.REVIEWER, review_role=agent_sample.ROLE,
                        decision="flag", comment="Agent 抽检：拿不准，转人工抽检"))
        db.commit()
        # 整批拒收：回传批次哈希对不上
        rej = tmp_path / "rej"
        rej.mkdir()
        (rej / "a.pdf").write_bytes(b"%PDF-1.4 demo")
        (rej / "manifest.json").write_text(json.dumps({"files": [{"file": "a.pdf", "sha256": "0" * 64,
                                                                   "url": "https://www.example.gov.cn/a"}]}))
        rr = ingest_run.run(db, db.merge(op), rej, questions=None)
        assert (rr.status, rr.exit_code) == ("rejected", 2)
        assert ingest_run.run(db, db.merge(op), rej, questions=None).status == "skipped"   # 同一批次只处理一次
        rows = ingest_run.exceptions(db)
        got = {(e["kind"], e.get("doc_id", e["batch"])) for e in rows}
        bad_docs = {v.item.doc_id for v in _versions(db, bad)}
        assert {("verify_failed", d) for d in bad_docs} <= got
        assert ("unsure", target.item.doc_id) in got
        assert ("batch_rejected", rr.batch) in got
        assert all("制定本条例" not in json.dumps(e, ensure_ascii=False) for e in rows)
    from app.main import app
    expert = logged_in_client(app, create_user((KNOWLEDGE_EXPERT,)))
    try:
        body = expert.get("/api/kb/ingest/exceptions").json()
    finally:
        expert.close()
    assert any(e["kind"] == "unsure" for e in body["items"])


def test_enqueue_due_once(tmp_path, monkeypatch):
    s = get_settings()
    root = tmp_path / "returns"
    (root / "2026-12-11").mkdir(parents=True)
    (root / "2026-12-11" / "manifest.json").write_text(json.dumps({"files": []}))
    monkeypatch.setattr(s, "kb_ingest_dir", str(root))
    with SessionLocal() as db:
        monkeypatch.setattr(s, "kb_ingest_user", "")
        assert ingest_run.enqueue_due(db) is None                        # 没配执行账号不跑
        monkeypatch.setattr(s, "kb_ingest_user", "someone")
        for j in db.scalars(select(Job).where(Job.kind == ingest_run.JOB)):
            j.status = "done"
        db.commit()
        assert ingest_run.enqueue_due(db) is not None
        assert ingest_run.enqueue_due(db) is None                        # 已有没做完的不重复排
        assert [p.name for p in ingest_run.pending_dirs(db)] == ["2026-12-11"]


def test_only_pipeline_versions_withdraw():
    """非流水线发布的版本（无 G- 批次）抽检不通过仍按原口径登记质量事件、不撤回。"""
    assert not ingest_run.is_ingest(KbVersion(batch_key="I-x", auto_review="platform"))
    assert not ingest_run.is_ingest(KbVersion(batch_key="G-x", auto_review=""))
    assert ingest_run.is_ingest(KbVersion(batch_key="G-x", auto_review="platform"))
