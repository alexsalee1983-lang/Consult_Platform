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
from app.services import jobs

from .conftest import create_user, logged_in_client

_PREVIOUS_ACCURACY = ingest_run.previous_accuracy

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


def _batch(tmp: Path, title: str, text: str, sha: str = "", url: str = "https://www.example.gov.cn/1"):
    tmp.mkdir(parents=True, exist_ok=True)
    text = text.replace("第一条 ", f"第一条 （{title}）", 1)
    data = text.encode()
    (tmp / "law.txt").write_bytes(data)
    sha = sha or hashlib.sha256(data).hexdigest()
    manifest = tmp / "list.csv"
    manifest.write_text(HEAD + f"law.txt,{title},示范令第1号,现行,{url},已下载,{sha}\n",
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


def test_eval_error_rolls_back_and_records(tmp_path, monkeypatch):
    """评测出错（如网关故障）不能留下“已发布却没评测”的批次：整批撤回、记审计、进例外清单。"""
    op, _ = _users()
    title = f"示范条例{uuid.uuid4().hex[:6]}"

    def boom(db, user, q):
        raise RuntimeError("网关不可用")

    monkeypatch.setattr(ingest_run, "evaluate", boom)
    with SessionLocal() as db:
        m, s = _batch(tmp_path, title, LAW)
        r = ingest_run.publish(db, db.merge(op), m, s, "evalerr", questions=_questions(tmp_path))
        assert r.status == "rolled_back" and "评测出错" in r.reason
        db.expire_all()
        vs = _versions(db, title)
        assert {v.status for v in vs} == {"in_review"} and all(v.item.current_version_id is None for v in vs)
        assert ingest_run.seen(db, r.batch)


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
        m2, s2 = _batch(tmp_path / "bad", bad, LAW, url="https://www.example.com/1")            # 来源不在白名单 → 转人工（#1986：sha 不一致改退回重采）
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
        # #2040：编号唯一、未处理、分组与 Agent 建议
        assert len({e["id"] for e in rows}) == len(rows) and all(e["done"] is False for e in rows)
        unsure = next(e for e in rows if e["kind"] == "unsure")
        assert unsure["id"] == f"V{target.id}" and unsure["group"] == "exc" and unsure["agent_advice"]
        rej_row = next(e for e in rows if e["kind"] == "batch_rejected")
        assert rej_row["group"] == "pack" and rej_row["id"].startswith("B-")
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


def _ret(root: Path, name: str) -> Path:
    d = root / name
    d.mkdir(parents=True)
    (d / "manifest.json").write_text(json.dumps({"n": uuid.uuid4().hex}))
    return d


def test_run_branches(tmp_path, monkeypatch):
    """run 的分支：缺清单出错、题集缺失出错、核对不过整批拒收（之后同批跳过）、无新资料、交给 publish。"""
    from types import SimpleNamespace

    from app.kb import gap_loop, gap_pool

    op, _ = _users()
    ok = SimpleNamespace(ok=True, problems=[], listing=set())
    with SessionLocal() as db:
        user = db.merge(op)
        empty = tmp_path / "none"
        empty.mkdir()
        assert ingest_run.run(db, user, empty, questions=None).status == "error"
        d = _ret(tmp_path, "q")
        r = ingest_run.run(db, user, d, questions=tmp_path / "missing.yaml")
        assert (r.status, r.exit_code) == ("error", 1) and "题集" in r.reason
        monkeypatch.setattr(gap_pool, "import_return",
                            lambda db, d, actor: (SimpleNamespace(ok=False, problems=["哈希不符"], listing=set()), 0))
        r = ingest_run.run(db, user, d, questions=None)
        assert (r.status, r.exit_code, r.problems) == ("rejected", 2, ["哈希不符"])
        assert ingest_run.run(db, user, d, questions=None).status == "skipped"   # 同一批次只处理一次
        monkeypatch.setattr(gap_pool, "import_return", lambda db, d, actor: (ok, 0))
        monkeypatch.setattr(gap_pool, "publish_manifest", lambda db, d, skip: (HEAD, []))
        assert ingest_run.run(db, user, _ret(tmp_path, "e"), questions=None).status == "empty"
        monkeypatch.setattr(gap_pool, "publish_manifest", lambda db, d, skip: (HEAD + "law.txt\n", []))
        seen: list = []
        monkeypatch.setattr(ingest_run, "publish", lambda db, u, m, s, b, questions: seen.append(
            (m.read_text(encoding="utf-8"), b)) or ingest_run.IngestResult(batch=b))
        d = _ret(tmp_path, "p")
        ingest_run.run(db, user, d, questions=None)
        assert seen == [(HEAD + "law.txt\n", ingest_run.batch_id(gap_loop.batch_ref(d)))]


def test_previous_accuracy_reads_last_published_batch(monkeypatch):
    from app.core import audit

    monkeypatch.setattr(ingest_run, "previous_accuracy", _PREVIOUS_ACCURACY)
    with SessionLocal() as db:
        audit.record(db, actor="t", action=ingest_run.ACTION, result="allowed", batch="G-p1", status="published",
                     accuracy=0.871)
        audit.record(db, actor="t", action=ingest_run.ACTION, result="allowed", batch="G-p2", status="empty",
                     accuracy=None)
        assert ingest_run.previous_accuracy(db) == 0.871
    assert ingest_run._detail(AuditLog(detail="不是 JSON")) == {}
    assert ingest_run._detail(AuditLog(detail="[1]")) == {}
    assert ingest_run.questions_path().name.endswith(".yaml")


def test_job_runs_pending_batches(tmp_path, monkeypatch):
    s = get_settings()
    op, _ = _users()
    root = tmp_path / "returns"
    _ret(root, "b1")
    monkeypatch.setattr(s, "kb_ingest_dir", "")
    with SessionLocal() as db:
        assert ingest_run.pending_dirs(db) == []
    monkeypatch.setattr(s, "kb_ingest_dir", str(root))
    monkeypatch.setattr(s, "kb_ingest_user", "nobody-" + uuid.uuid4().hex[:6])
    with SessionLocal() as db, pytest.raises(ingest_run.IngestError):
        ingest_run.run_pending(db)
    monkeypatch.setattr(s, "kb_ingest_user", op.username)
    ran: list = []
    monkeypatch.setattr(ingest_run, "run", lambda db, user, d, questions: ran.append(d.name) or
                        ingest_run.IngestResult(batch="G-" + d.name))
    ingest_run._job({}, None)
    assert ran == ["b1"]


def test_ingest_run_command(tmp_path, monkeypatch, capsys):
    from argparse import Namespace

    from app import cli

    s = get_settings()
    op, _ = _users()

    def args(**kw):
        base = {"as_user": op.username, "all": False, "batch": None, "no_eval": True, "questions": None}
        return Namespace(**{**base, **kw})

    assert cli.kb_ingest_run(args(as_user="nobody-" + uuid.uuid4().hex[:6])) == 1
    monkeypatch.setattr(s, "kb_ingest_dir", "")
    assert cli.kb_ingest_run(args(all=True)) == 1
    monkeypatch.setattr(s, "kb_ingest_dir", str(tmp_path / "empty"))
    (tmp_path / "empty").mkdir()
    assert cli.kb_ingest_run(args(all=True)) == 0
    assert "没有新的回传批次" in capsys.readouterr().out
    assert cli.kb_ingest_run(args(batch=str(tmp_path / "missing"))) == 1
    got: list = []
    monkeypatch.setattr(ingest_run, "run", lambda db, user, d, questions: got.append(questions) or ingest_run.IngestResult(
        batch="G-x", status=ingest_run.ROLLED_BACK, accuracy=0.5, previous=0.9, reason="下降", problems=["p1"]))
    q = _questions(tmp_path)
    assert cli.kb_ingest_run(args(batch=str(tmp_path), no_eval=False, questions=str(q))) == 3
    out = capsys.readouterr()
    assert "回归评测 50.0%（上一批 90.0%）" in out.out and "p1" in out.err and got == [q]


def test_ingest_exceptions_command(monkeypatch, capsys):
    from argparse import Namespace

    from app import cli

    monkeypatch.setattr(ingest_run, "exceptions", lambda db: [
        {"label": "整批撤回", "doc_id": "KB-1", "version": 2, "batch": "G-x"}, {"label": "整批拒收", "batch": "G-y"}])
    assert cli.kb_ingest_exceptions(Namespace()) == 0
    out = capsys.readouterr().out
    assert "KB-1\tv2\tG-x" in out and "共 2 项" in out


def test_my_tasks_ingest_exception_summary_card(tmp_path, monkeypatch):
    """#1249：例外清单并入“我的任务”——知识管理员一张汇总卡（例外与处置），知识专家不推；卡上只给类别计数。"""
    from app.core.permissions import KNOWLEDGE_ADMIN
    from app.project import my_tasks as mt

    op, _ = _users()
    bad = f"示范条例{uuid.uuid4().hex[:6]}"
    with SessionLocal() as db:
        m, s = _batch(tmp_path / "bad", bad, LAW, url="https://www.example.com/1")            # 核验失败 → 例外
        assert ingest_run.publish(db, db.merge(op), m, s, "card", questions=None).manual
    with SessionLocal() as db:
        admin = db.scalar(select(User).where(User.username == create_user((KNOWLEDGE_ADMIN,))[0]))
        cards = [t for t in mt.collect_items(db, admin) if t.kind == "ingest_exception"]
        assert len(cards) == 1 and cards[0].group == "exception" and cards[0].domain == "knowledge"
        assert "入库例外" in cards[0].title and "核验失败" in cards[0].situation and bad not in cards[0].situation
        assert not [t for t in mt.collect_items(db, db.merge(op)) if t.kind == "ingest_exception"]


def test_run_pending_isolates_batch_review_error(tmp_path, monkeypatch):
    """#1860：单批 ReviewError 不让整个任务失败——该批记 error 进例外清单（说明不丢），后面的批次照常发布；
    同一批次不再自动重跑，知识管理员在例外清单里重新提交后才再跑。"""
    from types import SimpleNamespace

    from app.kb import gap_pool
    from app.kb.review import ReviewError

    s = get_settings()
    op, _ = _users()
    monkeypatch.setattr(agent_sample, "enqueue", lambda *a: None)
    root = tmp_path / "returns"
    bad = _ret(root, "b1")
    title, later = f"示范条例{uuid.uuid4().hex[:6]}", f"示范条例{uuid.uuid4().hex[:6]}"
    good = _ret(root, "b2")
    _batch(bad, later, LAW2)
    _batch(good, title, LAW)
    csv = {d.name: (d / "list.csv").read_text(encoding="utf-8") for d in (bad, good)}
    monkeypatch.setattr(gap_pool, "import_return", lambda db, d, actor: (SimpleNamespace(ok=True, problems=[], listing=set()), 0))
    monkeypatch.setattr(gap_pool, "publish_manifest", lambda db, d, skip: (csv[d.name], []))
    real = autopublish.run
    fail = {"on": True}

    def flaky(db, user, manifest, src_dir, **kw):
        if fail["on"] and src_dir.name == "b1":
            raise ReviewError(409, "条目已被投毒事件 #7 冻结，处置完成前不能发布")
        return real(db, user, manifest, src_dir, **kw)

    monkeypatch.setattr(autopublish, "run", flaky)
    monkeypatch.setattr(ingest_run, "questions_path", lambda: None)
    monkeypatch.setattr(s, "kb_ingest_dir", str(root))
    monkeypatch.setattr(s, "kb_ingest_user", op.username)
    ingest_run._job({}, None)                                   # 任务本身不失败
    with SessionLocal() as db:
        assert [v.status for v in _versions(db, title)] and all(v.status == "published" for v in _versions(db, title))
        assert ingest_run.pending_dirs(db) == []                # 出错的批次已记档，不再每天自动重跑
        from app.kb import gap_loop
        b1 = ingest_run.batch_id(gap_loop.batch_ref(bad))
        assert ingest_run.run(db, db.merge(op), bad, questions=None).status == "skipped"
        row = next(e for e in ingest_run.exceptions(db) if e["kind"] == "batch_error")
        assert row["batch"] == b1 and "409" in row["reason"] and "投毒事件 #7 冻结" in row["reason"]
        assert row["label"] == "入库出错"
    from app.main import app
    expert = logged_in_client(app, create_user((KNOWLEDGE_EXPERT,)))
    admin = logged_in_client(app, create_user((KNOWLEDGE_ADMIN,)))
    try:
        assert expert.post("/api/kb/ingest/exceptions/retry", json={"batch": b1}).status_code == 403
        assert admin.post("/api/kb/ingest/exceptions/retry", json={"batch": "G-000000000000"}).status_code == 404
        r = admin.post("/api/kb/ingest/exceptions/retry", json={"batch": b1})
        assert r.status_code == 200, r.text
        job_id = r.json()["job_id"]
    finally:
        expert.close()
        admin.close()
    with SessionLocal() as db:
        assert json.loads(db.get(Job, job_id).payload) == {"retry": b1}
    fail["on"] = False
    ingest_run._job({"retry": b1}, None)
    with SessionLocal() as db:
        assert all(e["batch"] != b1 for e in ingest_run.exceptions(db) if e["kind"] == "batch_error")
        assert _versions(db, later) and all(v.status == "published" for v in _versions(db, later))
        assert ingest_run.run(db, db.merge(op), bad, questions=None, retry=True).status == "skipped"   # 已不是出错状态


def test_ac_kact_16_resolve_exceptions_audit_decision_and_doc_id(tmp_path, monkeypatch):
    """总成 6.10 AC-kact-16：例外清单逐条补来源 / 撤回 / 放行，只限知识管理员；审计记决定与条目编号，不记补的来源原文。"""
    op, _ = _users()
    monkeypatch.setattr(agent_sample, "enqueue", lambda *a: None)
    titles = [f"示范条例{uuid.uuid4().hex[:6]}" for _ in range(3)]
    with SessionLocal() as db:
        for i, t in enumerate(titles):                              # 核验失败 → 转人工，进例外清单
            m, s = _batch(tmp_path / str(i), t, LAW, url="https://www.example.com/1")
            ingest_run.publish(db, db.merge(op), m, s, f"k16-{i}", questions=None)
        ok = f"示范条例{uuid.uuid4().hex[:6]}"
        m, s = _batch(tmp_path / "ok", ok, LAW)
        ingest_run.publish(db, db.merge(op), m, s, "k16-ok", questions=None)
        unsure = next(v for v in _versions(db, ok) if v.status == "published")
        unsure.sample_state = "pending"
        db.add(KbReview(version_id=unsure.id, reviewer=agent_sample.REVIEWER, review_role=agent_sample.ROLE,
                        decision="flag", comment="Agent 抽检：拿不准，转人工抽检"))
        db.commit()
        ids = {t: _versions(db, t)[0].id for t in titles}
        docs = {t: _versions(db, t)[0].item.doc_id for t in titles}
        unsure_id, unsure_doc = unsure.id, unsure.item.doc_id
        normal = next(v for v in _versions(db, ok) if v.id != unsure_id).id
    from app.main import app
    admin = logged_in_client(app, create_user((KNOWLEDGE_ADMIN,)))
    expert = logged_in_client(app, create_user((KNOWLEDGE_EXPERT,)))
    url = "/api/kb/ingest/exceptions/{}/resolve".format
    secret = "示范来源补充说明"
    try:
        assert expert.post(url(ids[titles[0]]), json={"decision": "release"}).status_code == 403   # 只限知识管理员
        assert admin.post(url(normal), json={"decision": "release"}).status_code == 404            # 不在例外清单
        assert admin.post(url(ids[titles[0]]), json={"decision": "source"}).status_code == 422     # 补来源要写来源
        assert admin.post(url(unsure_id), json={"decision": "source", "source": secret}).status_code == 422
        r = admin.post(url(ids[titles[0]]), json={"decision": "source", "source": secret, "ref_code": "示范令第2号"})
        assert r.status_code == 200 and r.json()["status"] == "published"
        assert admin.post(url(ids[titles[1]]), json={"decision": "withdraw"}).json()["status"] == "rejected"
        assert admin.post(url(ids[titles[2]]), json={"decision": "release"}).json()["status"] == "published"
        assert admin.post(url(unsure_id), json={"decision": "release"}).json()["status"] == "published"
        assert admin.post(url(ids[titles[1]]), json={"decision": "release"}).status_code == 404    # 处理过就出清单
        left = {e.get("version_id") for e in admin.get("/api/kb/ingest/exceptions").json()["items"]}
    finally:
        admin.close()
        expert.close()
    assert not left & {*ids.values(), unsure_id}
    with SessionLocal() as db:
        v = db.get(KbVersion, ids[titles[0]])
        assert (v.source_detail, v.ref_code) == (secret, "示范令第2号")
        assert db.get(KbVersion, unsure_id).sample_state == "passed"
        logs = list(db.scalars(select(AuditLog).where(AuditLog.action == ingest_run.RESOLVE).order_by(AuditLog.id)))
    got = [(json.loads(a.detail)["decision"], json.loads(a.detail)["doc_id"]) for a in logs[-4:]]
    assert got == [("source", docs[titles[0]]), ("withdraw", docs[titles[1]]), ("release", docs[titles[2]]),
                   ("release", unsure_doc)]
    assert all(secret not in (a.detail or "") for a in logs)


def test_2040_batch_confirm_return_exceptions(tmp_path, monkeypatch):
    """#2040 例外清单批量条：确认 = 放行、退回 = 撤回，逐条走 resolve；批次例外与不在清单的跳过并说明，只限知识管理员。"""
    op, _ = _users()
    monkeypatch.setattr(agent_sample, "enqueue", lambda *a: None)
    titles = [f"示范条例{uuid.uuid4().hex[:6]}" for _ in range(3)]
    with SessionLocal() as db:
        for i, t in enumerate(titles):
            m, s = _batch(tmp_path / str(i), t, LAW, url="https://www.example.com/1")
            ingest_run.publish(db, db.merge(op), m, s, f"k2040-{i}", questions=None)
        ids = [_versions(db, t)[0].id for t in titles]
        listed = {e["id"] for e in ingest_run.exceptions(db)}
    assert {f"V{i}" for i in ids} <= listed
    from app.main import app
    admin = logged_in_client(app, create_user((KNOWLEDGE_ADMIN,)))
    expert = logged_in_client(app, create_user((KNOWLEDGE_EXPERT,)))
    url = "/api/kb/ingest/exceptions/batch"
    try:
        assert expert.post(url, json={"action": "confirm", "ids": [f"V{ids[0]}"]}).status_code == 403
        assert admin.post(url, json={"action": "archive", "ids": [f"V{ids[0]}"]}).status_code == 422
        r = admin.post(url, json={"action": "confirm", "ids": [f"V{ids[0]}", f"V{ids[1]}", "B-x"]}).json()
        assert r["done"] == [f"V{ids[0]}", f"V{ids[1]}"] and [x["id"] for x in r["skipped"]] == ["B-x"]
        r = admin.post(url, json={"action": "return", "ids": [f"V{ids[2]}", f"V{ids[0]}"]}).json()
        assert r["done"] == [f"V{ids[2]}"] and r["skipped"][0]["id"] == f"V{ids[0]}"   # 已处理的出清单，跳过
    finally:
        admin.close()
        expert.close()
    with SessionLocal() as db:
        assert [db.get(KbVersion, i).status for i in ids] == ["published", "published", "rejected"]


def test_2091_batch_ids_limit_and_non_version_skipped():
    """#2091 批量条边界：ids 超 50 条或为空拒绝（422）；恰 50 条且全非版本编号时全部进 skipped，重复编号只算一次。"""
    from app.main import app
    admin = logged_in_client(app, create_user((KNOWLEDGE_ADMIN,)))
    url = "/api/kb/ingest/exceptions/batch"
    try:
        assert admin.post(url, json={"action": "confirm", "ids": [f"V{i}" for i in range(51)]}).status_code == 422
        assert admin.post(url, json={"action": "confirm", "ids": []}).status_code == 422
        r = admin.post(url, json={"action": "return", "ids": [f"B-{i}" for i in range(50)]})
        assert r.status_code == 200 and r.json()["done"] == [] and len(r.json()["skipped"]) == 50
        r = admin.post(url, json={"action": "return", "ids": ["B-x", "B-x", "V99999999"]}).json()
        assert [x["id"] for x in r["skipped"]] == ["B-x", "V99999999"]
    finally:
        admin.close()


def test_run_pending_isolates_batch_integrity_error(tmp_path, monkeypatch):
    """#1941：单批撞唯一约束（IntegrityError）同样按批次隔离：该批记 error 进例外清单，说明只带约束名、不带 SQL 原文，
    会话回滚后照常可用，后面的批次照常发布，整个任务不失败。"""
    from types import SimpleNamespace

    from sqlalchemy.exc import IntegrityError

    from app.kb import gap_loop, gap_pool

    s = get_settings()
    op, _ = _users()
    monkeypatch.setattr(agent_sample, "enqueue", lambda *a: None)
    root = tmp_path / "returns"
    bad = _ret(root, "b1")
    title, later = f"示范条例{uuid.uuid4().hex[:6]}", f"示范条例{uuid.uuid4().hex[:6]}"
    good = _ret(root, "b2")
    _batch(bad, later, LAW2)
    _batch(good, title, LAW)
    csv = {d.name: (d / "list.csv").read_text(encoding="utf-8") for d in (bad, good)}
    monkeypatch.setattr(gap_pool, "import_return", lambda db, d, actor: (SimpleNamespace(ok=True, problems=[], listing=set()), 0))
    monkeypatch.setattr(gap_pool, "publish_manifest", lambda db, d, skip: (csv[d.name], []))
    real = autopublish.run
    orig = SimpleNamespace(diag=SimpleNamespace(constraint_name="uq_kb_items_demo"))

    def flaky(db, user, manifest, src_dir, **kw):
        if src_dir.name == "b1":
            raise IntegrityError("INSERT INTO kb_items (title) VALUES (%(t)s)", {"t": "机密原文"}, orig)
        return real(db, user, manifest, src_dir, **kw)

    monkeypatch.setattr(autopublish, "run", flaky)
    monkeypatch.setattr(ingest_run, "questions_path", lambda: None)
    monkeypatch.setattr(s, "kb_ingest_dir", str(root))
    monkeypatch.setattr(s, "kb_ingest_user", op.username)
    ingest_run._job({}, None)                                   # 任务本身不失败
    with SessionLocal() as db:
        assert [v.status for v in _versions(db, title)] and all(v.status == "published" for v in _versions(db, title))
        assert ingest_run.pending_dirs(db) == []
        b1 = ingest_run.batch_id(gap_loop.batch_ref(bad))
        row = next(e for e in ingest_run.exceptions(db) if e["kind"] == "batch_error" and e["batch"] == b1)
        assert "IntegrityError" in row["reason"] and "uq_kb_items_demo" in row["reason"]
        assert "机密原文" not in row["reason"] and "INSERT" not in row["reason"]


def test_why_integrity_error_without_constraint_name():
    """#1941：拿不到约束名（如 SQLite）时只记类型。"""
    from sqlalchemy.exc import IntegrityError

    e = IntegrityError("INSERT INTO t VALUES (1)", {}, Exception("UNIQUE constraint failed: t.x"))
    assert ingest_run._why(e) == "IntegrityError"


def test_resolve_publish_failure_leaves_no_approve(tmp_path, monkeypatch):
    """#1923：发布被真实拦截（冻结，拦截审计会提交会话）时不残留 approve 和来源说明，拦截审计照记，重试只一条 approve。"""
    from app.kb import review
    op, _ = _users()
    monkeypatch.setattr(agent_sample, "enqueue", lambda *a: None)
    title = f"示范条例{uuid.uuid4().hex[:6]}"
    with SessionLocal() as db:
        m, s = _batch(tmp_path, title, LAW, url="https://www.example.com/1")
        ingest_run.publish(db, db.merge(op), m, s, "k1923", questions=None)
        vid = _versions(db, title)[0].id

    def approves(db):
        return len(list(db.scalars(select(KbReview).where(KbReview.version_id == vid, KbReview.decision == "approve"))))

    with SessionLocal() as db:
        base = approves(db)
        v = db.get(KbVersion, vid)
        doc_id = v.item.doc_id
        v.item.frozen_by = 1
        db.commit()
        with pytest.raises(review.ReviewError):
            ingest_run.resolve(db, v, "admin1", "source", source="示范来源", ref_code="示范令第9号")
    with SessionLocal() as db:
        assert approves(db) == base
        v = db.get(KbVersion, vid)
        assert v.status == "in_review" and v.source_detail != "示范来源" and v.ref_code != "示范令第9号"
        blocked = [a for a in db.scalars(select(AuditLog).where(AuditLog.action == "kb.publish",
                                                                AuditLog.result == "blocked"))
                   if doc_id in (a.detail or "") and "frozen" in (a.detail or "")]
        assert blocked                              # 拦截审计不丢
        v.item.frozen_by = None
        db.commit()
    with SessionLocal() as db:
        assert ingest_run.resolve(db, db.get(KbVersion, vid), "admin1", "source", source="示范来源") == "published"
        assert approves(db) == base + 1


def test_resolve_publish_crash_rolls_back_approve(tmp_path, monkeypatch):
    """#1923：发布前检查已过、发布中途出错（切块失败）时整体回滚，不残留 approve 和来源说明，重试只一条 approve。"""
    from app.kb import review
    op, _ = _users()
    monkeypatch.setattr(agent_sample, "enqueue", lambda *a: None)
    title = f"示范条例{uuid.uuid4().hex[:6]}"
    with SessionLocal() as db:
        m, s = _batch(tmp_path, title, LAW, url="https://www.example.com/1")
        ingest_run.publish(db, db.merge(op), m, s, "k1923b", questions=None)
        vid = _versions(db, title)[0].id

    def approves(db):
        return len(list(db.scalars(select(KbReview).where(KbReview.version_id == vid, KbReview.decision == "approve"))))

    real = review.make_chunks

    def crash(db, v):
        raise RuntimeError("切块失败")

    monkeypatch.setattr(review, "make_chunks", crash)
    with SessionLocal() as db:
        base = approves(db)
        with pytest.raises(RuntimeError):
            ingest_run.resolve(db, db.get(KbVersion, vid), "admin1", "source", source="示范来源", ref_code="示范令第9号")
    with SessionLocal() as db:
        assert approves(db) == base
        v = db.get(KbVersion, vid)
        assert v.status == "in_review" and v.source_detail != "示范来源" and v.ref_code != "示范令第9号"
    monkeypatch.setattr(review, "make_chunks", real)
    with SessionLocal() as db:
        assert ingest_run.resolve(db, db.get(KbVersion, vid), "admin1", "source", source="示范来源") == "published"
        assert approves(db) == base + 1


def test_worker_scan_enqueues_new_return_within_cycle(tmp_path, monkeypatch):
    """#1928：回传即排——worker 周期扫描（不等每日）见到新批次就排 kb.ingest_run，走日常道；
    已有没做完的不重复排；处理过的批次（含出错进例外清单的）不再自动排。"""
    from app import worker
    from app.services import jobs

    s = get_settings()
    root = tmp_path / "returns"
    (root / "2026-12-22").mkdir(parents=True)
    (root / "2026-12-22" / "manifest.json").write_text(json.dumps({"files": []}))
    monkeypatch.setattr(s, "kb_ingest_dir", str(root))
    monkeypatch.setattr(s, "kb_ingest_user", "someone")
    assert s.kb_ingest_scan_seconds == 900                             # 默认 15 分钟
    with SessionLocal() as db:
        for j in db.scalars(select(Job).where(Job.kind == ingest_run.JOB)):
            j.status = "done"
        db.commit()

    def queued() -> list[Job]:
        with SessionLocal() as db:
            return list(db.scalars(select(Job).where(Job.kind == ingest_run.JOB, Job.status == jobs.QUEUED)))

    worker._scan_ingest()
    assert len(queued()) == 1
    assert ingest_run.JOB not in jobs.long_kinds()                     # 走日常道
    worker._scan_ingest()
    assert len(queued()) == 1                                          # 已有没做完的不重复排

    from app.kb import gap_loop
    batch = ingest_run.batch_id(gap_loop.batch_ref(root / "2026-12-22"))
    with SessionLocal() as db:
        for j in db.scalars(select(Job).where(Job.kind == ingest_run.JOB)):
            j.status = "failed"
        ingest_run._record(db, "someone", ingest_run.IngestResult(batch=batch, status="error", reason="X"))
        db.commit()
    worker._scan_ingest()
    assert queued() == []                                              # 出错批次进例外清单，不自动重试


def test_daily_no_longer_enqueues_ingest():
    """#1928：入库排队从每日任务移到周期扫描。"""
    import inspect

    from app import worker

    assert "ingest_run" not in inspect.getsource(worker._daily)


def test_run_pending_caps_batches_and_budget(tmp_path, monkeypatch):
    """#2560：单轮限批数、限用时，到了就不再开新批次，剩下的留待下一轮，不整轮撞超时失败。"""
    s = get_settings()
    op, _ = _users()
    root = tmp_path / "returns"
    for n in ("b1", "b2", "b3"):
        _ret(root, n)
    monkeypatch.setattr(s, "kb_ingest_dir", str(root))
    monkeypatch.setattr(s, "kb_ingest_user", op.username)
    ran: list = []
    monkeypatch.setattr(ingest_run, "run", lambda db, user, d, questions: ran.append(d.name) or
                        ingest_run.IngestResult(batch="G-" + d.name))
    with SessionLocal() as db:
        assert len(ingest_run.run_pending(db, max_batches=2)) == 2
        assert ran == ["b1", "b2"]
        ran.clear()
        assert ingest_run.run_pending(db, budget_seconds=0) == []          # 用时已到：一批都不开
        assert ran == []
    seen: dict = {}

    def fake(db, retry="", **kw):
        seen.update(kw)
        return []
    monkeypatch.setattr(ingest_run, "run_pending", fake)
    ingest_run._job({}, None)
    assert seen["max_batches"] == ingest_run.MAX_BATCHES_PER_RUN
    assert 0 < seen["budget_seconds"] < jobs.job_timeout(ingest_run.JOB)
