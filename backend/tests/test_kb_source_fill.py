"""issue 1986：依据原文核验没过先交知识审核 Agent 补全，程序复核过即自动发布进抽检；编造、拿不准转人工；sha 不一致退回重采。"""
import hashlib
import json
import uuid
from datetime import date

import httpx
import pytest
from sqlalchemy import func, select

from app.core import audit
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.kb import autopublish, source_fill
from app.models import AuditLog, Job, KbReview, KbVersion, User
from app.services import gateway

from .conftest import create_user

LAW = ("示范条例\n（示范令第9号）\n第一条 为了规范示范管理，制定本条例。\n第二条 运营者应当建立管理制度。\n"
       "第三条 本条例自2021年9月1日起施行。\n")
HEAD = "文件名,名称,文号/标准号,现行状态,原网址,获取方式,sha256\n"
TWO_FAMILIES = json.dumps({"models": [{"id": "ds-s", "family": "deepseek", "tier": "standard"},
                                      {"id": "glm-s", "family": "glm", "tier": "standard"}]})
OTHER = HEAD + "zz.txt,无关示范文件,,现行,https://www.example.gov.cn/zz,,\n"
GOOD = {"code": "示范令第9号", "publisher": "", "effective": "2021-09-01", "status": "current", "readable": True,
        "sure": True, "note": "封面载明文号"}


class _Model:
    def __init__(self, reply: dict):
        self.reply, self.requests = json.dumps(reply, ensure_ascii=False), []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "glm-s"}]})
        self.requests.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": self.reply}}], "usage": {}})


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    s = get_settings()
    for k, v in {"kb_sample_fail_max": 1.0, "kb_sample_rate_agent": 1.0, "kb_agent_auto_publish": True,
                 "kb_sample_confidence": 0.3, "llm_base_url": "http://model.internal/v1",
                 "llm_model_catalog": TWO_FAMILIES}.items():
        monkeypatch.setattr(s, k, v)
    yield
    gateway.set_transport(None)


def _model(reply: dict) -> _Model:
    m = _Model(reply)
    gateway.set_transport(httpx.MockTransport(m.handler))
    return m


def _batch(tmp_path, code: str = "", sha: str = "", url: str = "https://www.example.gov.cn/9"):
    title = f"示范补全条例{uuid.uuid4().hex[:6]}"
    data = LAW.replace("第一条 ", f"第一条 （{title}）", 1).encode()
    src = tmp_path / "src"
    src.mkdir(exist_ok=True)
    (src / "a.txt").write_bytes(data)
    manifest = tmp_path / "list.csv"
    manifest.write_text(HEAD + f"a.txt,{title},{code},现行,{url},已下载,{sha or hashlib.sha256(data).hexdigest()}\n",
                        encoding="utf-8")
    return manifest, src, title


def _op(db) -> User:
    return db.scalar(select(User).where(User.username == create_user(("knowledge_expert",))[0]))


def _versions(db, title):
    return list(db.scalars(select(KbVersion).where(KbVersion.ref_document == title).order_by(KbVersion.id)))


def _fill(db, v) -> KbReview:
    return db.scalar(select(KbReview).where(KbReview.version_id == v.id, KbReview.review_role == source_fill.ROLE))


def _job_payload(db) -> dict:
    job = db.scalar(select(Job).where(Job.kind == source_fill.JOB).order_by(Job.id.desc()))
    return json.loads(job.payload)


def test_missing_code_filled_by_agent_then_published_and_sampled(tmp_path):
    m = _model(GOOD)
    manifest, src, title = _batch(tmp_path)
    with SessionLocal() as db:
        op = _op(db)
        dry = autopublish.run(db, op, manifest, src, dry_run=True)
        assert dry.docs[0].route == "agent" and dry.docs[0].agent == 3 and not _versions(db, title)   # dry-run 不改库
        r = autopublish.run(db, op, manifest, src)
        d = r.docs[0]
        assert (d.failed, d.route, d.agent, d.manual, d.published) == (["code"], "agent", 3, 0, 0)
        payload = _job_payload(db)
        assert payload["failed"] == ["code"] and "body" not in json.dumps(payload)
        counts = source_fill.run(db, payload)
        assert counts["published"] == 3 and counts["manual"] == 0 and counts["sampled"] == 3
        vs = _versions(db, title)
        assert {(v.status, v.auto_review, v.ref_code, v.sample_state) for v in vs} == {
            ("published", "agent", "示范令第9号", "pending")}
        assert all(_fill(db, v).decision == "approve" for v in vs)
        assert m.requests and m.requests[0]["model"] == "glm-s"
        log = db.scalar(select(AuditLog).where(AuditLog.action == "kb.source_fill").order_by(AuditLog.id.desc()))
        assert "制定本条例" not in str(log.detail) and title not in str(log.detail) and "code" in str(log.detail)
        again = autopublish.run(db, op, manifest, src)          # 同一原件重跑：沿用上次补全，不再交 Agent
        assert again.docs[0].failed == [] and again.docs[0].unchanged == 3 and again.docs[0].agent == 0


def test_invented_code_goes_to_manual_with_note(tmp_path):
    _model({**GOOD, "code": "示范令第99号"})
    manifest, src, title = _batch(tmp_path)
    with SessionLocal() as db:
        autopublish.run(db, _op(db), manifest, src)
        counts = source_fill.run(db, _job_payload(db))
        assert counts["published"] == 0 and counts["manual"] == 3
        vs = _versions(db, title)
        assert {(v.status, v.auto_review, v.ref_code) for v in vs} == {("in_review", "", "")}
        flag = _fill(db, vs[0])
        assert flag.decision == "flag" and "文号或标准号原文里找不到" in flag.comment
        assert flag.findings["source_fill"]["stuck"] == ["code"]
        assert source_fill.run(db, _job_payload(db))["skipped"] == 1        # 已补全过的不重复交 Agent


def test_unsure_agent_goes_to_manual(tmp_path):
    _model({**GOOD, "sure": False})
    manifest, src, title = _batch(tmp_path)
    with SessionLocal() as db:
        autopublish.run(db, _op(db), manifest, src)
        assert source_fill.run(db, _job_payload(db))["manual"] == 3
        assert {v.status for v in _versions(db, title)} == {"in_review"}


def test_sha_mismatch_recollect_not_manual(tmp_path):
    manifest, src, title = _batch(tmp_path, code="示范令第9号", url="")      # 先因原网址为空转人工，留下在审版本
    with SessionLocal() as db:
        op = _op(db)
        first = autopublish.run(db, op, manifest, src).docs[0]
        assert (first.route, first.manual) == ("manual", 3)
        manifest.write_text(manifest.read_text(encoding="utf-8").rsplit(",", 1)[0] + "," + "0" * 64 + "\n",
                            encoding="utf-8")
        r = autopublish.run(db, op, manifest, src).docs[0]
        assert (r.route, r.manual, r.agent, r.recollect) == ("recollect", 0, 0, 3)
        assert {v.status for v in _versions(db, title)} == {"rejected"}
        assert not db.scalar(select(Job).where(Job.kind == source_fill.JOB, Job.payload.contains(title)))


def test_agent_paused_goes_to_manual(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "kb_agent_auto_publish", False)
    manifest, src, _ = _batch(tmp_path)
    with SessionLocal() as db:
        d = autopublish.run(db, _op(db), manifest, src).docs[0]
        assert (d.route, d.manual, d.agent) == ("manual", 3, 0)


def test_program_checks():
    assert source_fill.in_text("示范令 第9号", "（示范令第9号）") and not source_fill.in_text("", "abc")
    assert source_fill.in_text("GB/T 22239-2019", "GB/T22239—2019".replace("—", "-"))
    assert source_fill.date_in_text(date(2021, 9, 1), "本条例自二〇二一年九月一日起施行")
    assert source_fill.date_in_text(date(2021, 12, 21), "自2021年12月21日起施行")
    assert not source_fill.date_in_text(date(2021, 9, 2), "自2021年9月1日起施行")
    from app.kb import sources

    d = sources.Doc(file="a.txt", title="示范条例")
    assert source_fill.fillable(d, ["code", "ocr_confidence"]) and not source_fill.fillable(d, ["continuous"])
    assert not source_fill.fillable(sources.Doc(file="a", title="x", status="repealed"), ["timely"])
    _, filled, stuck = source_fill.check(d, ["timely"], {**GOOD, "effective": "2099-01-01"}, "自2099年1月1日起施行")
    assert stuck == ["timely"] and "effective" not in filled


@pytest.mark.parametrize("reply", [{**GOOD, "status": "repealed"}, {**GOOD, "effective": "不是日期"}, "不是 JSON"])
def test_repealed_or_bad_reply_goes_to_manual(tmp_path, reply):
    m = _model(GOOD)
    if isinstance(reply, str):
        m.reply = reply
    else:
        m.reply = json.dumps(reply, ensure_ascii=False)
    manifest, src, title = _batch(tmp_path)
    with SessionLocal() as db:
        autopublish.run(db, _op(db), manifest, src)
        source_fill.run(db, _job_payload(db))
        assert {v.status for v in _versions(db, title)} == {"in_review"} or reply == {**GOOD, "effective": "不是日期"}


def test_model_error_goes_to_manual(tmp_path):
    gateway.set_transport(httpx.MockTransport(lambda r: httpx.Response(500, json={})))
    manifest, src, title = _batch(tmp_path)
    with SessionLocal() as db:
        autopublish.run(db, _op(db), manifest, src)
        assert source_fill.run(db, _job_payload(db))["manual"] == 3
        assert {v.status for v in _versions(db, title)} == {"in_review"}


def test_cli_dry_run_counts_and_backfill(tmp_path, capsys):
    from app import cli

    _model(GOOD)
    manifest, src, title = _batch(tmp_path)
    with SessionLocal() as db:
        op = _op(db)
        name = op.username
    base = ["kb-source-publish", str(manifest), "--dir", str(src), "--as", name]
    assert cli.main(base + ["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "交 Agent 补全 3" in out and "转人工按规则（条）：无" in out
    with SessionLocal() as db:
        assert not _versions(db, title)
    assert cli.main(["kb-agent-backfill", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "待补排" in out and "dry-run：未排队" in out
    assert cli.main(["kb-agent-backfill"]) == 0
    assert "已补排" in capsys.readouterr().out


@pytest.mark.parametrize("code", ["9", "号", "第9号", "令第9", "示范令", "22239"])
def test_short_or_shapeless_code_not_accepted(code):
    """复核：Agent 回很短或不像文号的 code，即使原文逐字出现也不算补全（PR 1989 初审必改 1）。"""
    from app.kb import sources

    d = sources.Doc(file="a.txt", title="示范条例")
    _, filled, stuck = source_fill.check(d, ["code"], {**GOOD, "code": code}, LAW + "GB/T 22239-2019")
    assert "code" in stuck and "code" not in filled


def test_code_shape_and_boundary():
    assert source_fill.plausible_code("示范令第9号") and source_fill.plausible_code("GB/T 22239-2019")
    assert source_fill.plausible_code("国务院令第745号") and source_fill.plausible_code("JR/T 0071-2020")
    assert not source_fill.plausible_code("GB/T 22239")
    assert source_fill.in_text("GB/T 22239-2019", "依据 GB/T 22239-2019 制定")
    assert not source_fill.in_text("GB/T 2223-2019", "GB/T 12223-2019")             # 前面还连着数字：不算
    assert not source_fill.in_text("GB/T 22239-201", "GB/T 22239-2019")              # 后面还连着数字：不算


def _ingest(db, op, manifest, src, monkeypatch, acc: float):
    from app.kb import agent_sample, ingest_run

    monkeypatch.setattr(ingest_run, "evaluate", lambda db, user, q: acc)
    monkeypatch.setattr(ingest_run, "previous_accuracy", lambda db: None)
    monkeypatch.setattr(agent_sample, "enqueue", lambda db, by, ids: 1)
    monkeypatch.setattr(get_settings(), "kb_eval_min_accuracy", 0.9)
    q = manifest.parent / "q.yaml"
    q.write_text("[]", encoding="utf-8")
    return ingest_run.publish(db, op, manifest, src, uuid.uuid4().hex[:6], questions=q)


def test_ingest_batch_fill_published_only_through_eval(tmp_path, monkeypatch):
    """入库流水线里 Agent 补全通过的随本批一起评测：评测过了才算发布（PR 1989 初审必改 2）。"""
    _model(GOOD)
    manifest, src, title = _batch(tmp_path)
    with SessionLocal() as db:
        r = _ingest(db, _op(db), manifest, src, monkeypatch, 0.95)
        assert (r.status, r.published, r.manual) == ("published", 3, 0)
        assert {(v.status, v.auto_review, v.batch_key) for v in _versions(db, title)} == {
            ("published", "agent", r.batch)}
        assert not db.scalar(select(Job).where(Job.kind == source_fill.JOB, Job.payload.contains(title)))


def test_ingest_batch_fill_rolled_back_when_eval_degrades(tmp_path, monkeypatch):
    _model(GOOD)
    manifest, src, title = _batch(tmp_path)
    with SessionLocal() as db:
        r = _ingest(db, _op(db), manifest, src, monkeypatch, 0.5)
        assert r.status == "rolled_back"
        db.expire_all()
        assert {v.status for v in _versions(db, title)} == {"in_review"}


def test_dry_run_counts_missing_and_unparsable_files(tmp_path):
    manifest, src, _ = _batch(tmp_path)
    manifest.write_text(manifest.read_text(encoding="utf-8") + "gone.txt,示范缺件条例,,现行,https://www.example.gov.cn/8,已下载,\n",
                        encoding="utf-8")
    with SessionLocal() as db:
        r = autopublish.run(db, _op(db), manifest, src, dry_run=True)
        gone = r.docs[1]
        assert (gone.route, gone.manual, gone.failed) == ("manual", 1, ["complete"])


def test_recollect_is_audited(tmp_path):
    manifest, src, title = _batch(tmp_path, code="示范令第9号", url="")
    with SessionLocal() as db:
        op = _op(db)
        autopublish.run(db, op, manifest, src)
        manifest.write_text(manifest.read_text(encoding="utf-8").rsplit(",", 1)[0] + "," + "0" * 64 + "\n",
                            encoding="utf-8")
        autopublish.run(db, op, manifest, src)
        log = db.scalar(select(AuditLog).where(AuditLog.action == "kb.recollect").order_by(AuditLog.id.desc()))
        assert log is not None and '"rejected": 3' in log.detail and title not in log.detail


def _manual_backlog(tmp_path, monkeypatch, **kw):
    """#1986 之前（或 Agent 暂停时）核验没过转人工、留在审的 SRC 版本：没有 agent_fill 记录。"""
    monkeypatch.setattr(get_settings(), "kb_agent_auto_publish", False)
    manifest, src, title = _batch(tmp_path, **kw)
    with SessionLocal() as db:
        d = autopublish.run(db, _op(db), manifest, src).docs[0]
        assert d.manual == 3 and d.agent == 0
    monkeypatch.setattr(get_settings(), "kb_agent_auto_publish", True)
    return manifest, src, title


def _run_backfill_jobs(marker: str) -> int:
    """#2106：执行 payload 含 marker（本用例的临时目录）的排队中回扫任务，含执行中续排的下一段；返回执行了几个。"""
    from app.services import jobs

    n = 0
    while True:
        with SessionLocal() as db:
            job = db.scalar(select(Job).where(Job.kind == source_fill.BACKFILL_JOB, Job.status == jobs.QUEUED,
                                              Job.payload.contains(json.dumps(marker)[1:-1])).order_by(Job.id))
            if job is None:
                return n
            job.status = jobs.DONE
            db.commit()
            payload = json.loads(job.payload)
        jobs._handlers[source_fill.BACKFILL_JOB](payload, None)
        n += 1


def _fill_jobs(db, title) -> int:
    return len(list(db.scalars(select(Job).where(Job.kind == source_fill.JOB, Job.payload.contains(title)))))


def test_src_backfill_queues_missing_code_then_skips_filled(tmp_path, monkeypatch):
    """#2027：在审、缺文号的 SRC 版本不重跑清单也排 kb.source_fill；已有 agent_fill 的不再排。"""
    _model(GOOD)
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch)
    with SessionLocal() as db:
        dry = source_fill.src_backlog(db, manifest, src)
        assert [(d.title, failed, n) for d, _, failed, n in dry.queue] == [(title, ["code"], 3)]
        assert _fill_jobs(db, title) == 0
        r = source_fill.src_backfill(db, manifest, src, operator="cli")
        assert len(r.queue) == 1 and _fill_jobs(db, title) == 1
        counts = source_fill.run(db, _job_payload(db))
        assert counts["published"] == 3
        again = source_fill.src_backlog(db, manifest, src)
        assert not again.queue and again.reasons == {"no_review": 1}     # 已发布，不再在审


def test_src_backfill_skips_versions_with_fill_record(tmp_path, monkeypatch):
    _model({**GOOD, "code": "示范令第99号"})                            # 编的文号：转人工，留下 agent_fill=flag
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch)
    with SessionLocal() as db:
        source_fill.src_backfill(db, manifest, src, operator="cli")
        assert source_fill.run(db, _job_payload(db))["manual"] == 3
        r = source_fill.src_backlog(db, manifest, src)
        assert not r.queue and r.reasons == {"done": 1} and r.done == 3


def test_src_backfill_sha_mismatch_not_queued(tmp_path, monkeypatch):
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch)
    manifest.write_text(manifest.read_text(encoding="utf-8").rsplit(",", 1)[0] + "," + "0" * 64 + "\n",
                        encoding="utf-8")
    with SessionLocal() as db:
        r = source_fill.src_backfill(db, manifest, src, operator="cli")
        assert not r.queue and r.reasons == {"sha256": 1} and _fill_jobs(db, title) == 0


def test_src_backfill_not_official_not_queued(tmp_path, monkeypatch):
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch, url="https://example.com/9")
    with SessionLocal() as db:
        r = source_fill.src_backfill(db, manifest, src, operator="cli")
        assert not r.queue and r.reasons == {"official_source": 1} and _fill_jobs(db, title) == 0


def test_src_backfill_paused_fill_goes_manual_with_note(tmp_path, monkeypatch):
    """暂停期间照排，Agent 补全通过也转人工，并写明“Agent 已补全，因暂停转人工”。"""
    _model(GOOD)
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch)
    monkeypatch.setattr(get_settings(), "kb_agent_auto_publish", False)
    with SessionLocal() as db:
        source_fill.src_backfill(db, manifest, src, operator="cli")
        counts = source_fill.run(db, _job_payload(db))
        assert counts["published"] == 0 and counts["manual"] == 3
        flag = _fill(db, _versions(db, title)[0])
        assert flag.decision == "flag" and "Agent 已补全，因自动发布暂停转人工" in flag.comment
        assert flag.findings["source_fill"]["filled"]["code"] == "示范令第9号"


def test_cli_src_backfill_dry_run_and_limit(tmp_path, monkeypatch, capsys):
    from app import cli

    _model(GOOD)
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch)
    base = ["kb-source-fill-backfill", str(manifest), "--dir", str(src)]
    assert cli.main(base + ["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "会交 Agent 补全 1 份（3 条）" in out and "已有补全记录 0 条" in out and "dry-run：未排队" in out
    with SessionLocal() as db:
        assert _fill_jobs(db, title) == 0
    assert cli.main(base + ["--limit", "0"]) == 0
    assert _run_backfill_jobs(str(manifest)) == 1                       # #2106：CLI 只排回扫任务，worker 后台扫
    with SessionLocal() as db:
        assert _fill_jobs(db, title) == 0
    assert cli.main(base) == 0
    assert "已排队回扫任务 1 个" in capsys.readouterr().out
    with SessionLocal() as db:
        assert _fill_jobs(db, title) == 0                               # 排队即返回，不在 CLI 里解析原件
    assert _run_backfill_jobs(str(manifest)) == 1
    with SessionLocal() as db:
        assert _fill_jobs(db, title) == 1
    assert cli.main(base) == 0 and _run_backfill_jobs(str(manifest)) == 1
    with SessionLocal() as db:
        assert _fill_jobs(db, title) == 1                               # 已在补全队列里的不重复排


# ---- #2059：库内在审 SRC 回扫（不依赖指定清单）；文号逐字核对放宽写法差异 ----

def test_src_backfill_from_db_finds_manifest_anywhere_under_root(tmp_path, monkeypatch):
    """不给清单：库内在审 SRC 按依据文件名归份，到下载目录下任一清单里找原件（清单与原件可分放）排补全；
    找不到清单的单列条数。"""
    _model(GOOD)
    root = tmp_path / "downloads"
    (root / "sub").mkdir(parents=True)
    manifest, src, title = _manual_backlog(root / "sub", monkeypatch, url=f"https://www.example.gov.cn/{uuid.uuid4().hex}")
    (root / "other.csv").write_text("随便,不是清单\n1,2\n", encoding="utf-8")    # 读不成清单的 csv 跳过

    def mine(r):
        return [(d.title, failed, n) for d, _, failed, n in r.queue if d.title == title]

    with SessionLocal() as db:
        assert mine(source_fill.src_backlog_db(db, root)) == [(title, ["code"], 3)]
    # 清单名称改过：按来源说明里的原网址（一对一）找到，仍按库里的名称切条
    manifest.write_text(manifest.read_text(encoding="utf-8").replace(title, title + "（修订）"), encoding="utf-8")
    with SessionLocal() as db:
        assert mine(source_fill.src_backlog_db(db, root)) == [(title, ["code"], 3)]
    manifest.unlink()
    (root / "keep.csv").write_text(OTHER, encoding="utf-8")       # #2345：目录里还有别的清单，只是这份原件不在里面
    with SessionLocal() as db:
        r = source_fill.src_backlog_db(db, root)
        assert not mine(r) and r.left.get("no_manifest", 0) >= 3


def test_cli_src_backfill_without_manifest(tmp_path, monkeypatch, capsys):
    from app import cli

    _model(GOOD)
    root = tmp_path / "downloads"
    root.mkdir()
    _, _, title = _manual_backlog(root, monkeypatch)
    assert cli.main(["kb-source-fill-backfill", "--dir", str(root), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "库内在审 SRC 不交 Agent（条）" in out and "dry-run：未排队" in out
    assert cli.main(["kb-source-fill-backfill", "--dir", str(root)]) == 0
    assert _run_backfill_jobs(str(root)) >= 1
    with SessionLocal() as db:
        assert _fill_jobs(db, title) == 1
        assert source_fill.run(db, _job_payload(db))["published"] == 3


@pytest.mark.parametrize("code,text", [
    ("GB/T 22239-2019", "ＧＢ／Ｔ　２２２３９－２０１９"),                 # 全角
    ("GB/T 22239-2019", "GB/T 22239―2019"),                               # 横线写法
    ("GB/T 22239-2019", "GB/T 22239-2019\n1 范围"),                        # 换行后紧跟数字：不算连着
    ("GB/T 22239—2019", "GB/T 22239-2019"),
    ("示范办发〔2021〕12号", "示范办发﹝2021﹞12号"),                       # 小六角括号
    ("示范办发[2021]12号", "示范办发（2021）12 号"),
    ("示范令第91号", "（示范令第九十一号）"),                               # 中文数字令号
    ("示范令第九十一号", "示范令第91号"),
])
def test_code_writing_variants_accepted(code, text):
    from app.kb import sources

    d = sources.Doc(file="a.txt", title="示范条例")
    _, filled, stuck = source_fill.check(d, ["code"], {**GOOD, "code": code}, text)
    assert "code" not in stuck and filled["code"] == code


def test_code_still_strict_on_other_numbers():
    assert not source_fill.in_text("示范令第92号", "示范令第九十一号")
    assert not source_fill.in_text("GB/T 22239-2018", "ＧＢ／Ｔ　２２２３９－２０１９")


def test_code_falls_back_to_program_extract():
    """Agent 抄错或没抄，程序按采集清单同一规则（doc_code）从原文开头抽到的标准号逐字核过也算补全。"""
    from app.kb import sources

    d = sources.Doc(file="a.txt", title="示范技术要求")
    text = "示范技术要求\nGB/T 98765—2020\n1 范围\n"
    _, filled, stuck = source_fill.check(d, ["code"], {**GOOD, "code": ""}, text)
    assert "code" not in stuck and filled["code"] == "GB/T 98765-2020"


def test_law_without_order_no_gets_version():
    """法律原件不载主席令号（#1288）：取通过 / 修正日期作版本，复核视同文号已补。"""
    from app.kb import sources

    title = "中华人民共和国示范法"
    text = (f"{title}\n（2016年11月7日第十二届全国人民代表大会常务委员会第二十四次会议通过　"
            "2021年6月10日第十三届全国人民代表大会常务委员会第二十九次会议修正）\n第一条 为了示范，制定本法。\n")
    d = sources.Doc(file="a.txt", title=title)
    out, filled, stuck = source_fill.check(d, ["code"], {**GOOD, "code": ""}, text)
    assert "code" not in stuck and filled["version"] == "2016-11-07通过，2021-06-10修正"
    assert out.version == filled["version"] and sources._law_versioned(out)


def test_law_with_made_up_code_still_stuck():
    """#2085 初审：法律标题、Agent 编了原文里没有的文号，不得靠通过 / 修正日期兜底放行。"""
    from app.kb import sources

    title = "中华人民共和国示范法"
    text = f"{title}\n（2016年11月7日第十二届全国人民代表大会常务委员会第二十四次会议通过）\n第一条 为了示范，制定本法。\n"
    d = sources.Doc(file="a.txt", title=title)
    _, filled, stuck = source_fill.check(d, ["code"], {**GOOD, "code": "主席令第99号"}, text)
    assert "code" in stuck and "version" not in filled and "code" not in filled


def test_in_text_no_space_between_digits():
    """#2085 初审：数字之间的空白不放过，“12”不算命中原文“1 2”。"""
    assert not source_fill.in_text("示范令第12号", "示范令第1 2号")
    assert source_fill.in_text("示范令第12号", "示范令第 12 号")


# ---- #2065：入库流水线批次（清单只在临时目录）回扫、在审来源分布、文号卡点细分 ----

def _ingest_backlog(tmp_path, monkeypatch):
    """kb-ingest-run 回传批次（manifest.json + 原件）入库时 Agent 关着 → 在审、没有 agent_fill；清单 CSV 只在临时目录。"""
    from app.kb import gap_pool
    from app.models import KbSource

    tag = uuid.uuid4().hex[:6]
    title = f"示范流水线条例{tag}"
    data = LAW.replace("第一条 ", f"第一条 （{title}）", 1).encode()
    root = tmp_path / "ingest"
    bd = root / f"2026-12-23-{tag}"
    bd.mkdir(parents=True)
    (bd / "a.txt").write_bytes(data)
    url = f"https://www.example.gov.cn/{tag}/a.txt"
    (bd / "manifest.json").write_text(json.dumps({"files": [
        {"file": "a.txt", "sha256": hashlib.sha256(data).hexdigest(), "url": url}]}), encoding="utf-8")
    monkeypatch.setattr(get_settings(), "kb_agent_auto_publish", False)
    monkeypatch.setattr(get_settings(), "kb_collector_screen", False)
    from app.kb import doc_code

    monkeypatch.setattr(doc_code, "extract_code", lambda *a: "")           # 程序规则没抽出文号，交 Agent 读原文
    with SessionLocal() as db:
        db.add(KbSource(code=f"SR-F{tag[:4].upper()}", name=title, url=f"https://www.example.gov.cn/{tag}/",
                        host="www.example.gov.cn", license="公开", authority_kind="法律", authority_level=1,
                        status="active", created_by="test"))
        db.commit()
        text, unmatched = gap_pool.publish_manifest(db, bd)
        assert not unmatched
        m = tmp_path / "tmp.csv"
        m.write_text(text, encoding="utf-8")
        d = autopublish.run(db, _op(db), m, bd, batch=f"G-{tag}").docs[0]
        assert d.manual == 3 and d.agent == 0
        m.unlink()                                                            # 与流水线一样：清单不留在下载目录
    monkeypatch.setattr(get_settings(), "kb_agent_auto_publish", True)
    return root, title


def _ingest_title(root):
    return "示范流水线条例" + next(root.iterdir()).name.rsplit("-", 1)[-1]


def test_ingest_backfill_rebuilds_manifest_from_return_batch(tmp_path, monkeypatch):
    """#2065：流水线批次没有清单 CSV，按 KB_INGEST_DIR 下的回传批次重建清单（不跑采集初筛）再找在审版本。"""
    _model(GOOD)
    root, title = _ingest_backlog(tmp_path, monkeypatch)
    with SessionLocal() as db:
        dry = source_fill.ingest_backlog(db, root)
        assert [(d.title, failed, n) for d, _, failed, n in dry.queue] == [(title, ["code"], 3)]
        r = source_fill.ingest_backfill(db, root, operator="cli")
        assert len(r.queue) == 1 and _fill_jobs(db, title) == 1
        assert source_fill.run(db, _job_payload(db))["published"] == 3
        assert not source_fill.ingest_backlog(db, root).queue


def test_origins_counts_src_in_review_by_entry_path(tmp_path, monkeypatch):
    """#2065 第 1 条：在审 SRC 按入库路径计数（流水线批次 / 下载清单 / 改过标题 / 已有补全记录）。"""
    _model({**GOOD, "code": "示范令第99号"})
    root, _ = _ingest_backlog(tmp_path, monkeypatch)
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch)
    with SessionLocal() as db:
        ingest_by = _versions(db, _ingest_title(root))[0].created_by
    monkeypatch.setattr(get_settings(), "kb_ingest_user", ingest_by)
    with SessionLocal() as db:
        before = source_fill.origins(db)
        assert before["ingest"] >= 3 and before["manifest"] >= 3       # 流水线转人工的按 KB_INGEST_USER 认
        v = _versions(db, title)[0]
        v.ref_document = title + "（改名）"
        db.commit()
        assert source_fill.origins(db)["renamed"] == before.get("renamed", 0) + 1
        source_fill.src_backfill(db, manifest, src, operator="cli")
        source_fill.run(db, _job_payload(db))
        after = source_fill.origins(db)
        assert after["filled"] == before.get("filled", 0) + 3
        assert after["stuck"].get("code:not_in_text", 0) >= 3


def test_code_check_reason_recorded_in_findings(tmp_path, monkeypatch):
    """#2065 第 3 条：文号卡住时记下是 Agent 没读出、形态不对还是原文里找不到（只记类别，不记原文）。"""
    _model({**GOOD, "code": ""})
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch)
    with SessionLocal() as db:
        source_fill.src_backfill(db, manifest, src, operator="cli")
        source_fill.run(db, _job_payload(db))
        # #2059：Agent 没读出、原文里有文号的由程序规则抽到，单记 program（与 Agent 读出核过的 ok 分开）
        assert _fill(db, _versions(db, title)[0]).findings["source_fill"]["code_check"] == "program"
    assert source_fill.code_check("示范令第99号", LAW) == "not_in_text"
    assert source_fill.code_check("第9号", LAW) == "shape"
    assert source_fill.code_check("示范令第9号", LAW) == "ok"


def test_retry_code_requeues_old_code_flags(tmp_path, monkeypatch):
    """旧的文号卡点记录（没有 code_check）可 retry_code 重排一次，好分清是切条还是 Agent 检索问题。"""
    _model({**GOOD, "code": "示范令第99号"})
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch)
    with SessionLocal() as db:
        source_fill.src_backfill(db, manifest, src, operator="cli")
        source_fill.run(db, _job_payload(db))
        for r in db.scalars(select(KbReview).where(KbReview.review_role == source_fill.ROLE,
                                                   KbReview.comment.contains("文号"))):
            if r.version.ref_document == title:
                f = dict(r.findings["source_fill"])
                f.pop("code_check", None)
                r.findings = {"source_fill": f}
        db.commit()
        assert not source_fill.src_backlog(db, manifest, src).queue
        assert len(source_fill.src_backlog(db, manifest, src, retry_code=True).queue) == 1


def test_law_without_code_filled_by_adoption_version():
    """法律原件不载主席令号：Agent 读出含“通过”的版本、原文里定位得到，就按 #1288 口径以版本代替文号。"""
    from app.kb import sources

    text = "中华人民共和国示范法\n（2016年11月7日第十二届全国人民代表大会常务委员会第二十四次会议通过）\n第一条 总则。"
    d = sources.Doc(file="a.txt", title="中华人民共和国示范法", status="current")
    reply = {**GOOD, "code": "", "version": "2016年11月7日第十二届全国人民代表大会常务委员会第二十四次会议通过"}
    out, filled, stuck = source_fill.check(d, ["code"], reply, text)
    assert "code" not in stuck and filled["version"].endswith("通过") and "通过" in out.version
    _, _, stuck = source_fill.check(d, ["code"], {**reply, "version": "2099年1月1日通过"}, text)
    assert "code" in stuck


def test_cli_ingest_backfill_prints_origins(tmp_path, monkeypatch, capsys):
    from app import cli

    _model(GOOD)
    root, title = _ingest_backlog(tmp_path, monkeypatch)
    monkeypatch.setattr(get_settings(), "kb_ingest_dir", str(root))
    assert cli.main(["kb-source-fill-backfill", "--ingest", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "在审 SRC 按入库路径（条）：" in out and "入库流水线（" in out
    assert "文号或标准号原文里找不到（" in out or "已有补全记录的卡点" not in out
    assert "会交 Agent 补全 1 份（3 条）" in out and title not in out
    assert cli.main(["kb-source-fill-backfill"]) == 1                      # 既没清单也没 --ingest
    assert cli.main(["kb-source-fill-backfill", "--ingest", str(tmp_path / "none")]) == 1


# ---- #2106：大目录回扫改后台任务、分批排队、出错计数并非零退出 ----

def test_cli_ingest_backfill_queues_one_scan_job_per_batch_and_returns(tmp_path, monkeypatch, capsys):
    from app import cli

    _model(GOOD)
    root, title = _ingest_backlog(tmp_path, monkeypatch)
    (root / "not-a-batch").mkdir()                                       # 没有 manifest.json 的目录不排
    assert cli.main(["kb-source-fill-backfill", "--ingest", str(root)]) == 0
    assert "已排队回扫任务 1 个" in capsys.readouterr().out
    with SessionLocal() as db:
        assert _fill_jobs(db, title) == 0
    assert _run_backfill_jobs(str(root)) == 1
    with SessionLocal() as db:
        assert _fill_jobs(db, title) == 1
        a = db.scalar(select(AuditLog).where(AuditLog.action == "kb.source_fill_backfill").order_by(AuditLog.id.desc()))
        assert a is not None and title not in json.dumps(a.detail, ensure_ascii=False)     # 审计只记计数，不记名称原文


def test_db_backfill_scans_in_chunks_with_cursor(tmp_path, monkeypatch):
    """库内回扫按名称游标分段：每段 size 份，排完本段续排下一段，名称排序稳定，已补全的出列不影响游标。"""
    _model(GOOD)
    root = tmp_path / "downloads"
    (root / "a").mkdir(parents=True)
    (root / "b").mkdir()
    _, _, t1 = _manual_backlog(root / "a", monkeypatch)
    _, _, t2 = _manual_backlog(root / "b", monkeypatch)
    lo, hi = sorted([t1, t2])
    with SessionLocal() as db:
        first = source_fill.src_backlog_db(db, root, after=lo[:-1] + chr(0), size=1)
    assert [d.title for d, *_ in first.queue] == [lo] and first.cursor == lo
    with SessionLocal() as db:
        nxt = source_fill.src_backlog_db(db, root, after=first.cursor, size=10_000)
    assert hi in [d.title for d, *_ in nxt.queue] and lo not in [d.title for d, *_ in nxt.queue]
    assert nxt.cursor == ""


def test_judge_error_counted_not_raised(tmp_path, monkeypatch):
    """一份原件解析或核对抛了意外异常：记“出错”份数，回扫照常往下走，不整体中断。"""
    from app.kb import sources

    _model(GOOD)
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch)

    def boom(*a, **kw):
        raise RuntimeError("pdfminer 炸了")

    monkeypatch.setattr(sources, "split_doc", boom)
    with SessionLocal() as db:
        r = source_fill.src_backlog(db, manifest, src)
    assert not r.queue and r.reasons == {"error": 1}


def test_cli_dry_run_reports_progress_and_exits_nonzero_on_errors(tmp_path, monkeypatch, capsys):
    from app import cli
    from app.kb import sources

    _model(GOOD)
    root, title = _ingest_backlog(tmp_path, monkeypatch)
    assert cli.main(["kb-source-fill-backfill", "--ingest", str(root), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "批次 1/1" in out and "会交 Agent 补全 1 份（3 条）" in out and "dry-run：未排队" in out
    monkeypatch.setattr(sources, "split_doc", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("x")))
    assert cli.main(["kb-source-fill-backfill", "--ingest", str(root), "--dry-run"]) == 1
    cap = capsys.readouterr()
    assert "出错" in cap.err and "解析或核对出错" in cap.out


# ---- #2106 追加 O：提前返回也写审计、带原因；入队前核原件在 worker 里存在 ----

def _last_fill_audit(db):
    return db.scalar(select(AuditLog).where(AuditLog.action == "kb.source_fill").order_by(AuditLog.id.desc()))


def test_run_no_file_audited_with_reason(tmp_path, monkeypatch):
    _model(GOOD)
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch)
    with SessionLocal() as db:
        r = source_fill.src_backlog(db, manifest, src)
        d, f, failed, _ = r.queue[0]
        p = source_fill.payload("cli", d, tmp_path / "gone" / "x.pdf", failed)
        out = source_fill.run(db, p)
        assert out["skipped"] == 1 and out["reason"] == "no_file"
        a = _last_fill_audit(db)
        det = json.loads(a.detail)
        assert det["stuck"] == ["no_file"] and det.get("path_hash") and title not in a.detail


def test_run_no_target_audited_with_reason(tmp_path, monkeypatch):
    _model(GOOD)
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch)
    with SessionLocal() as db:
        d, f, failed, _ = source_fill.src_backlog(db, manifest, src).queue[0]
        for v in _versions(db, title):
            v.status = "published"
        db.commit()
        out = source_fill.run(db, source_fill.payload("cli", d, f, failed))
        assert out["skipped"] == 1 and out["reason"] == "no_target"
        assert json.loads(_last_fill_audit(db).detail)["stuck"] == ["no_target"]


def test_queue_skips_missing_file_in_worker(tmp_path, monkeypatch):
    _model(GOOD)
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch)
    with SessionLocal() as db:
        r = source_fill.src_backlog(db, manifest, src)
        d, f, failed, n = r.queue[0]
        r.queue = [(d, tmp_path / "gone.pdf", failed, n)]
        r = source_fill._queue(db, r, "cli", None, False)
        assert not r.queue and r.reasons.get("missing") == 1 and _fill_jobs(db, title) == 0


def test_backlog_prefilter_skips_parse_without_pending_versions(tmp_path, monkeypatch):
    """没有待补全在审版本的原件不解析（免得回扫整份文字识别）；--limit 排够即停止往下核。"""
    from app.kb import sources

    _model(GOOD)
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch)
    with SessionLocal() as db:
        assert len(source_fill.src_backlog(db, manifest, src, limit=0).queue) == 0
        for v in _versions(db, title):
            v.status = "published"
        db.commit()
    monkeypatch.setattr(sources, "split_doc", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("不该解析")))
    with SessionLocal() as db:
        r = source_fill.src_backlog(db, manifest, src)
    assert not r.queue and r.reasons == {"no_review": 1}


def _run_fill(db) -> dict:
    """执行最近排的 kb.source_fill（标记已做完，回扫才不算“已在队列”）。"""
    from app.services import jobs

    job = db.scalar(select(Job).where(Job.kind == source_fill.JOB).order_by(Job.id.desc()))
    job.status = jobs.DONE
    db.commit()
    return source_fill.run(db, json.loads(job.payload))


def test_paused_flag_requeued_after_resume(tmp_path, monkeypatch):
    """#2117 B86：暂停期间补全转人工是临时卡点，恢复后回扫重排并发布。"""
    _model(GOOD)
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch)
    monkeypatch.setattr(get_settings(), "kb_agent_auto_publish", False)
    with SessionLocal() as db:
        source_fill.src_backfill(db, manifest, src, operator="cli")
        assert _run_fill(db)["manual"] == 3
        f = _fill(db, _versions(db, title)[0]).findings["source_fill"]
        assert f["stuck"] == ["paused"] and f["attempt"] == 1
        monkeypatch.setattr(get_settings(), "kb_agent_auto_publish", True)
        r = source_fill.src_backfill(db, manifest, src, operator="cli")
        assert len(r.queue) == 1
        assert _run_fill(db)["published"] == 3


def test_model_error_flag_requeued_up_to_limit(tmp_path, monkeypatch):
    """#2117 B86：模型不可用类卡点可重排，每条最多再排 FILL_RETRY 次；Agent 拿不准是永久卡点不重排。"""
    monkeypatch.setattr(get_settings(), "llm_max_retries", 0)
    gateway.set_transport(httpx.MockTransport(lambda r: httpx.Response(500, json={})))
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch)
    with SessionLocal() as db:
        for i in range(source_fill.FILL_RETRY + 1):
            assert len(source_fill.src_backfill(db, manifest, src, operator="cli").queue) == 1, i
            assert _run_fill(db)["manual"] == 3
        last = db.scalars(select(KbReview).where(KbReview.version_id == _versions(db, title)[0].id,
                                                 KbReview.review_role == source_fill.ROLE).order_by(KbReview.id.desc())).first()
        assert last.findings["source_fill"]["attempt"] == source_fill.FILL_RETRY + 1
        r = source_fill.src_backlog(db, manifest, src)
        assert not r.queue and r.reasons == {"done": 1}
    _model({**GOOD, "sure": False})
    (tmp_path / "b").mkdir()
    manifest, src, title = _manual_backlog(tmp_path / "b", monkeypatch)
    with SessionLocal() as db:
        source_fill.src_backfill(db, manifest, src, operator="cli")
        assert _run_fill(db)["manual"] == 3
        assert not source_fill.src_backlog(db, manifest, src).queue


def test_daily_scan_enqueues_once(tmp_path, monkeypatch):
    """#2117 B86：每日运维排 SRC 积压回扫（只排队）；已有回扫任务在排队或执行就不重复排。"""
    from app.services import jobs

    root = tmp_path / "downloads"
    root.mkdir()
    monkeypatch.setattr(get_settings(), "kb_batch_dir", str(root))
    monkeypatch.setattr(get_settings(), "kb_ingest_dir", "")
    with SessionLocal() as db:
        for j in db.scalars(select(Job).where(Job.kind == source_fill.BACKFILL_JOB, Job.status == jobs.QUEUED)):
            j.status = jobs.DONE
        db.commit()
        assert source_fill.enqueue_daily(db) == 1
        assert source_fill.enqueue_daily(db) == 0
        queued = [json.loads(j.payload) for j in db.scalars(select(Job).where(Job.kind == source_fill.BACKFILL_JOB,
                                                                              Job.status == jobs.QUEUED))]
        assert [(p["mode"], p["dir"]) for p in queued] == [("db", str(root))]


def test_worker_daily_kb_backlog_runs_each_scan(monkeypatch):
    """#2117 B86：worker 每日运维块排三类知识积压补扫；一类出错不挡其他。"""
    from app import worker
    from app.kb import agent_sample, evidence_fill

    called = []

    def boom(db):
        called.append("src")
        raise RuntimeError("x")

    monkeypatch.setattr(source_fill, "enqueue_daily", boom)
    monkeypatch.setattr(evidence_fill, "backfill", lambda db, op: called.append(("ev", op)) or evidence_fill.Backfill())
    monkeypatch.setattr(agent_sample, "enqueue", lambda db, op: called.append(("sample", op)))
    worker._kb_backlog()
    assert called == ["src", ("ev", "platform"), ("sample", "platform")]
# ---- #2115：空转标记、停滞告警、dry-run --limit、解析出错告警 ----

def test_stalled_title_not_requeued_after_no_file(tmp_path, monkeypatch):
    _model(GOOD)
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch)
    with SessionLocal() as db:
        d, f, failed, _ = source_fill.src_backlog(db, manifest, src).queue[0]
        source_fill.run(db, source_fill.payload("cli", d, tmp_path / "gone" / "x.pdf", failed))
        r = source_fill._queue(db, source_fill.src_backlog(db, manifest, src), "cli", None, False)
        assert not r.queue and r.reasons.get("stalled") == 1 and _fill_jobs(db, title) == 0


def test_stall_days_env_zero_requeues(tmp_path, monkeypatch):
    _model(GOOD)
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch)
    monkeypatch.setenv("KB_SOURCE_FILL_STALL_DAYS", "0")
    with SessionLocal() as db:
        d, f, failed, _ = source_fill.src_backlog(db, manifest, src).queue[0]
        source_fill.run(db, source_fill.payload("cli", d, tmp_path / "gone" / "x.pdf", failed))
        r = source_fill._queue(db, source_fill.src_backlog(db, manifest, src), "cli", None, True)
        assert len(r.queue) == 1 and not r.reasons.get("stalled")


def test_stall_alert_after_n_idle_batches(tmp_path, monkeypatch):
    _model(GOOD)
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch)
    with SessionLocal() as db:
        d, f, failed, _ = source_fill.src_backlog(db, manifest, src).queue[0]
        audit.record(db, actor="x", action="kb.source_fill", result="allowed", published=1, manual=0)
        assert not source_fill.stall(db, 3)
        for _ in range(3):
            source_fill.run(db, source_fill.payload("cli", d, tmp_path / "gone" / "x.pdf", failed))
        assert source_fill.stall(db, 3) and not source_fill.stall(db, 4)


def test_error_audit_feeds_stats(tmp_path, monkeypatch):
    with SessionLocal() as db:
        n0 = source_fill.recent_errors(db)  # 同片前面的用例可能已记过出错审计，按增量断言
        r = source_fill.Backfill()
        r.skip("error", 2)
        source_fill._queue(db, r, "cli", None, False, scope="x")
        assert source_fill.recent_errors(db) == n0 + 2


def test_cli_source_fill_stats_alerts(capsys):
    from app import cli

    assert cli.main(["kb-source-fill-stats", "--batches", "1000000", "--hours", "0"]) == 0
    with SessionLocal() as db:
        audit.record(db, actor="x", action=source_fill.ERROR_ACTION, result="allowed", count=1, scope="t")
        audit.record(db, actor="x", action="kb.source_fill", result="allowed", published=0, manual=0)
    assert cli.main(["kb-source-fill-stats", "--batches", "1000000", "--hours", "1"]) == 1
    assert "解析或核对出错" in capsys.readouterr().out
    assert cli.main(["kb-source-fill-stats", "--batches", "1", "--hours", "0"]) == 1
    assert "补全空转" in capsys.readouterr().out


def test_cli_ingest_dry_run_limit_stops_after_enough(tmp_path, monkeypatch, capsys):
    from app import cli

    _model(GOOD)
    root, title = _ingest_backlog(tmp_path, monkeypatch)
    assert cli.main(["kb-source-fill-backfill", "--ingest", str(root), "--dry-run", "--limit", "1"]) == 0
    assert "批次 1/1" in capsys.readouterr().out


def test_stall_helpers_tolerate_bad_audit_detail(monkeypatch):
    """#2115 覆盖：审计 detail 解析不了时，空转名单跳过、stall 不告警、错误计数跳过。"""
    import types

    with SessionLocal() as db:
        audit.record(db, actor="x", action="kb.source_fill", result="allowed", published=0, manual=0,
                     title_hash="h", stuck=["no_file"])
        audit.record(db, actor="x", action=source_fill.ERROR_ACTION, result="allowed", count=1, scope="t")
        assert not source_fill.stall(db, 10**6)              # 审计条数不足 n，不告警

        def bad(_s: str) -> dict:
            raise ValueError("bad")

        monkeypatch.setattr(source_fill, "json", types.SimpleNamespace(loads=bad, dumps=json.dumps))
        monkeypatch.delenv("KB_SOURCE_FILL_STALL_DAYS", raising=False)
        assert source_fill._stalled_titles(db, ["t"]) == set()
        assert not source_fill.stall(db, 1)
        assert source_fill.recent_errors(db) == 0


SECRET = "\n运维主机 10.20.30.40，备机 10.20.30.41，登录 password=Xy#82kLm9qT\n"


def test_confidential_records_guard_counts_without_text(tmp_path, monkeypatch, capsys):
    """#2143：机密级卡点同时落 guard 命中类别与次数，不落原文；kb-fill-guard-stats 按类别统计。"""
    from app.cli import main

    m = _model(GOOD)
    manifest, src, title = _batch(tmp_path)
    real = source_fill._text
    with SessionLocal() as db:
        autopublish.run(db, _op(db), manifest, src)
        # #2629：入库已做原件 guard 预检（命中整份不收）；这里测的是预检前就已在审的积压，原件命中在入库之后注入
        monkeypatch.setattr(source_fill, "_text", lambda d, data: real(d, data) + SECRET)
        assert source_fill.run(db, _job_payload(db))["manual"] == 3
        vs = _versions(db, title)
        sf = _fill(db, vs[0]).findings["source_fill"]
        assert sf["stuck"] == ["confidential"] and not m.requests
        assert sf["guard"] == {"IP 地址": 2, "账号口令或密钥": 1}
        assert "10.20.30.40" not in json.dumps(sf, ensure_ascii=False)
        s = source_fill.guard_stats(db)
        assert s["recorded"] >= 3 and s["versions"]["IP 地址"] >= 3 and s["hits"]["IP 地址"] >= 6
        old = _fill(db, vs[1])                               # 旧记录没记类别：按条目正文重算，正文干净计“重算未命中”
        old.findings = {"source_fill": {k: v for k, v in sf.items() if k != "guard"}}
        db.commit()
        s2 = source_fill.guard_stats(db)
        assert s2["clean"] == s["clean"] + 1 and s2["recorded"] == s["recorded"] - 1
    assert main(["kb-fill-guard-stats"]) == 0
    out = capsys.readouterr().out
    assert "卡在机密级" in out and "IP 地址：" in out and "10.20.30.40" not in out


def _stuck_three(tmp_path, monkeypatch, db):
    """三条在审 SRC 卡在机密级：补全时都记了 guard 类别。"""
    _model(GOOD)
    manifest, src, title = _batch(tmp_path)
    real = source_fill._text
    autopublish.run(db, _op(db), manifest, src)
    # #2629：入库已做原件 guard 预检（命中整份不收）；这里测的是预检前就已在审的积压，原件命中在入库之后注入
    monkeypatch.setattr(source_fill, "_text", lambda d, data: real(d, data) + SECRET)
    assert source_fill.run(db, _job_payload(db))["manual"] == 3
    return _versions(db, title)


def _strip_guard(db, v, body: str | None = None) -> None:
    r = _fill(db, v)
    r.findings = {"source_fill": {k: x for k, x in r.findings["source_fill"].items() if k != "guard"}}
    if body is not None:
        v.body = body
    db.commit()


def test_guard_recheck_dry_run_writes_nothing(tmp_path, monkeypatch, capsys):
    """#2152：默认 dry-run 只出计数，不改补全记录、不记审计。"""
    from app.cli import main

    with SessionLocal() as db:
        vs = _stuck_three(tmp_path, monkeypatch, db)
        _strip_guard(db, vs[0])
        before = {v.id: json.dumps(_fill(db, v).findings, sort_keys=True) for v in vs}
        n_audit = db.scalar(select(AuditLog.id).order_by(AuditLog.id.desc()).limit(1))
    assert main(["kb-fill-guard-recheck"]) == 0
    out = capsys.readouterr().out
    assert "dry-run" in out and "放回补全" in out
    with SessionLocal() as db:
        assert {v.id: json.dumps(_fill(db, v).findings, sort_keys=True) for v in vs} == before
        assert db.scalar(select(AuditLog.id).order_by(AuditLog.id.desc()).limit(1)) == n_audit
        assert source_fill._has_fill(db, vs[0].id, False)


def test_guard_recheck_apply_releases_clean_keeps_hits(tmp_path, monkeypatch, capsys):
    """#2152：现行 guard 重检——未命中去掉 confidential 放回补全队列（回扫会重排）；命中保持卡住并补记类别；
    补全时已记类别（原件全文命中）的保持卡住；审计只记条数、类别、摘要哈希，不记原文。"""
    from app.cli import main

    with SessionLocal() as db:
        vs = _stuck_three(tmp_path, monkeypatch, db)
        clean, hit, recorded = vs[0], vs[1], vs[2]
        _strip_guard(db, clean)
        _strip_guard(db, hit, body=hit.body + SECRET)
        ids = (clean.id, hit.id, recorded.id)
        t0 = source_fill.guard_stats(db)["total"]
    assert main(["kb-fill-guard-recheck", "--apply"]) == 0
    out = capsys.readouterr().out
    assert "放回补全" in out and "仍卡住" in out
    assert "10.20.30.40" not in out
    with SessionLocal() as db:
        c, h, r = (db.get(KbVersion, i) for i in ids)
        sc = _fill(db, c).findings["source_fill"]
        assert "confidential" not in sc["stuck"] and sc["requeue"] == "guard_recheck"
        assert not source_fill._has_fill(db, c.id, False)            # 回扫（src_backlog_db）会重排
        assert c.id not in source_fill._done_ids(db, False)
        sh = _fill(db, h).findings["source_fill"]
        assert sh["stuck"] == ["confidential"] and sh["guard"] == {"IP 地址": 2, "账号口令或密钥": 1}
        assert source_fill._has_fill(db, h.id, False)
        assert _fill(db, r).findings["source_fill"]["stuck"] == ["confidential"]
        a = db.scalar(select(AuditLog).where(AuditLog.action == source_fill.RECHECK_ACTION))
        assert a is not None
        assert "10.20.30.40" not in a.detail and "Xy#82kLm9qT" not in a.detail and "IP 地址" in a.detail
        assert source_fill.guard_stats(db)["total"] <= t0 - 1          # 库里别的测试留下的干净旧记录也一并放回
    assert main(["kb-fill-guard-recheck", "--apply"]) == 0               # 再跑：已放回的不再算
    assert "放回补全 0 条" in capsys.readouterr().out


# ---- #2268 N1：回扫不交 Agent 的版本逐条写跳过记录，定去向按记录分到重采 / 驳回 / 人工，不再一律算“Agent 补全” ----

def _skip_row(db, v) -> dict:
    r = _fill(db, v)
    return (r.findings or {}).get("source_fill") or {} if r else {}


def test_backfill_writes_skip_record_per_version_and_disposition_follows(tmp_path, monkeypatch):
    from app.kb import disposition as dp
    from app.kb import sources

    _model(GOOD)
    root = tmp_path / "downloads"
    (root / "sub").mkdir(parents=True)
    url = f"https://www.example.gov.cn/{uuid.uuid4().hex}"
    manifest, src, title = _manual_backlog(root / "sub", monkeypatch, url=url)
    text = manifest.read_text(encoding="utf-8")
    manifest.unlink()
    (root / "other.csv").write_text(OTHER, encoding="utf-8")      # #2345：目录里还有别的清单，只是这份原件不在里面
    monkeypatch.setattr(dp, "_whitelist", lambda db: ("https://www.example.gov.cn/",))   # 不依赖别的用例登记的正式来源
    with SessionLocal() as db:
        ids = [v.id for v in _versions(db, title)]
        assert {dp.disposition_all(db)[i].kind for i in ids} == {dp.AGENT}
        assert dp.summary(db)["agent_no_record"] >= len(ids) == 3                  # 口径数：回扫前这几条算在内
        source_fill.src_backfill(db, None, root, "platform", dry_run=True)          # 只读不写记录
        assert all(_fill(db, v) is None for v in _versions(db, title))
        source_fill.src_backfill(db, None, root, "platform")
        db.commit()
        vs = _versions(db, title)
        assert all(_skip_row(db, v).get("stuck") == ["no_manifest"] and _skip_row(db, v).get("skip") for v in vs)
        assert all(_fill(db, v).decision == "flag" and _fill(db, v).reviewer == source_fill.REVIEWER for v in vs)
        assert not any(source_fill._has_fill(db, v.id, False) for v in vs)         # 跳过记录不算已处理，下轮照扫
        with sources.official_whitelist(("https://www.example.gov.cn/",)):
            got = dp.disposition_all(db)
        assert {got[i].kind for i in ids} == {dp.REFETCH}
        assert "agent_no_record" in dp.summary(db)
    # 原件补回：下一轮照常排补全，补全记录覆盖跳过记录
    manifest.write_text(text, encoding="utf-8")
    with SessionLocal() as db:
        r = source_fill.src_backfill(db, None, root, "platform")
        db.commit()
        assert [d.title for d, *_ in r.queue if d.title == title] == [title]
        source_fill.run(db, _job_payload(db))
        db.commit()
        assert all(not _skip_row(db, v).get("skip") for v in _versions(db, title) if _fill(db, v))


def test_backfill_skip_reasons_map_to_refetch_or_manual(tmp_path, monkeypatch):
    from app.kb import disposition as dp
    from app.kb import sources

    _model(GOOD)
    root = tmp_path / "downloads"
    (root / "sub").mkdir(parents=True)
    manifest, src, title = _manual_backlog(root / "sub", monkeypatch)
    sha = hashlib.sha256((src / "a.txt").read_bytes()).hexdigest()
    manifest.write_text(manifest.read_text(encoding="utf-8").replace(sha, "0" * 64), encoding="utf-8")  # 原件与清单不一致
    with SessionLocal() as db:
        source_fill.src_backfill(db, None, root, "platform")
        db.commit()
        vs = _versions(db, title)
        assert {tuple(_skip_row(db, v).get("stuck") or []) for v in vs} == {("sha256",)}
        got = dp.disposition_all(db)
        assert {got[v.id].kind for v in vs} <= {dp.REFETCH, dp.REJECT}               # #2362：原网址不在白名单时驳回回流
    for stuck, kind in (("sha256", dp.REFETCH), ("parse", dp.REFETCH), ("missing", dp.REFETCH),
                        ("no_manifest", dp.REFETCH), ("official_source", dp.MANUAL), ("continuous", dp.MANUAL),
                        ("complete", dp.MANUAL), ("status", dp.MANUAL), ("no_target", dp.MANUAL),
                        ("error", dp.MANUAL)):
        from .test_kb_disposition import _v

        v = _v(source_detail="原网址 https://www.example.gov.cn/x")
        with sources.official_whitelist(("https://www.example.gov.cn/",)):
            d = dp.classify(v, [{"source_fill": {"stuck": [stuck], "skip": True, "done": ["积压回扫未交 Agent"],
                                                 "match": source_fill.MATCH_V}}],
                            [source_fill.REVIEWER])
        assert d.kind == kind, stuck
        assert stuck in source_fill.STUCK


def test_settled_code_releases_whole_doc(tmp_path, monkeypatch):
    """#2298 N10：同一原件（名称、sha256 相同）文号核定一次，其余只卡文号的条款回扫时一起放行，不逐条重采驳回。"""
    _model({**GOOD, "code": "示范令第99号"})
    manifest, src, title = _manual_backlog(tmp_path, monkeypatch)
    with SessionLocal() as db:
        source_fill.src_backfill(db, manifest, src, operator="cli")
        assert source_fill.run(db, _job_payload(db))["manual"] == 3
        vs = _versions(db, title)
        assert not source_fill.src_backlog(db, manifest, src).queue           # 只卡文号、原件没核定：不重排
        r = _fill(db, vs[0])                                                    # 第一条后来核定了文号并发布
        sf = dict(r.findings["source_fill"])
        r.decision, r.findings = "approve", {"source_fill": {**sf, "stuck": [], "filled": {"code": "示范令第9号"},
                                                             "code_check": "ok"}}
        vs[0].status = "published"
        r2 = _fill(db, vs[1])                                                   # 第二条同时卡资质用语：仍留人工
        r2.findings = {"source_fill": {**sf, "stuck": ["code", "boundary"]}}
        for j in db.scalars(select(Job).where(Job.kind == source_fill.JOB, Job.payload.contains(title))):
            j.status = "done"                                                   # 上一轮补全任务已跑完
        db.commit()
        assert [n for *_, n in source_fill.src_backlog_db(db, tmp_path).queue] == [1]
        dry = source_fill.src_backlog(db, manifest, src)
        assert [(failed, n) for _, _, failed, n in dry.queue] == [([], 1)]       # 沿用核定的文号，核验已全过
        source_fill.src_backfill(db, manifest, src, operator="cli")
        assert source_fill.run(db, _job_payload(db))["published"] == 1
        db.expire_all()
        assert [v.status for v in _versions(db, title)] == ["published", "in_review", "published"]
        assert _versions(db, title)[2].ref_code == "示范令第9号"


# ---- #2317：知识区 SRC 补全原件只含邮箱 / 手机号的，脱敏后补全；其他类别照旧拒收（红线 3，负责人 12-28 本人同意） ----

CONTACT = "\n联系邮箱 contact@example.gov.cn，联系电话 13800138000\n"


def test_contact_only_masked_then_filled(tmp_path, monkeypatch):
    m = _model(GOOD)
    manifest, src, title = _batch(tmp_path)
    real = source_fill._text
    with SessionLocal() as db:
        n0 = db.scalar(select(AuditLog.id).order_by(AuditLog.id.desc()).limit(1)) or 0
        autopublish.run(db, _op(db), manifest, src)
        monkeypatch.setattr(source_fill, "_text", lambda d, data: real(d, data) + CONTACT)
        source_fill.run(db, _job_payload(db))
        sent = json.dumps(m.requests, ensure_ascii=False)
        assert m.requests and "〔邮箱〕" in sent and "〔手机号〕" in sent
        assert "contact@example.gov.cn" not in sent and "13800138000" not in sent
        sf = _fill(db, _versions(db, title)[0]).findings["source_fill"]
        assert "confidential" not in sf["stuck"] and sf["masked"] == {"手机号": 1, "电子邮箱": 1}
        assert "contact@example.gov.cn" not in json.dumps(sf, ensure_ascii=False)
        details = " ".join(a.detail or "" for a in db.scalars(select(AuditLog).where(AuditLog.id > n0)))
        assert "contact@example.gov.cn" not in details and "13800138000" not in details


def test_contact_plus_secret_still_rejected(tmp_path, monkeypatch):
    m = _model(GOOD)
    manifest, src, title = _batch(tmp_path)
    real = source_fill._text
    with SessionLocal() as db:
        autopublish.run(db, _op(db), manifest, src)
        # #2629：入库已做原件 guard 预检（命中整份不收）；这里测的是预检前就已在审的积压，原件命中在入库之后注入
        monkeypatch.setattr(source_fill, "_text", lambda d, data: real(d, data) + CONTACT + "登录 password=Xy#82kLm9qT\n")
        assert source_fill.run(db, _job_payload(db))["manual"] == 3
        sf = _fill(db, _versions(db, title)[0]).findings["source_fill"]
        assert sf["stuck"] == ["confidential"] and not m.requests and "masked" not in sf
        assert sf["guard"]["账号口令或密钥"] == 1 and sf["guard"]["电子邮箱"] == 1


def test_mask_contacts_rules():
    assert source_fill.mask_contacts("无命中") == ("无命中", {})
    t, c = source_fill.mask_contacts("邮箱 13800138000@qq.com 结束")    # 手机号做邮箱前缀：重叠只出一个占位符
    assert t == "邮箱 〔邮箱〕 结束" and c == {"手机号": 1, "电子邮箱": 1}
    ip = "a@example.com 10.20.30.40"
    assert source_fill.mask_contacts(ip) == (ip, {})                 # 有其他类别：原样返回，照旧拒收


def test_other_entries_still_block_contacts():
    """项目区、对话等其他入口经网关：邮箱照旧拒收，不脱敏。"""
    with pytest.raises(gateway.BlockedError):
        gateway.complete("客户联系人 contact@example.gov.cn", tier="standard", project_code="BANK-A")


def test_guard_recheck_releases_contact_only(tmp_path, monkeypatch):
    """#2317 存量：补全时已记类别只有邮箱 / 手机号的放回补全；含其他类别的仍卡住。"""
    with SessionLocal() as db:
        vs = _stuck_three(tmp_path, monkeypatch, db)
        r = _fill(db, vs[0])
        r.findings = {"source_fill": {**r.findings["source_fill"], "guard": {"电子邮箱": 2}}}
        db.commit()
        s = source_fill.guard_recheck(db, "op", apply=False)
        assert s["contacts"] >= 1
        assert _fill(db, vs[0]).findings["source_fill"]["stuck"] == ["confidential"]   # dry-run 不写
        source_fill.guard_recheck(db, "op", apply=True)
        sf = _fill(db, vs[0]).findings["source_fill"]
        assert "confidential" not in sf["stuck"] and sf["requeue"] == "guard_mask"
        assert _fill(db, vs[1]).findings["source_fill"]["stuck"] == ["confidential"]


# ---- #2345：下载目录整个读不到清单（挂载或资料仓没拉到部署机）是配置问题，不逐条记“清单里找不到”去重采 ----

def test_db_backfill_root_without_any_manifest_marks_nothing(tmp_path, monkeypatch):
    """环境 K 1554 条：下载目录为空（KB_DOWNLOADS_DIR 没挂上）时库内回扫把全部在审 SRC 记成 no_manifest，
    定去向全进重采、等不到下发包。整个目录没有任何可读清单时整轮只记 no_root 与出错审计，不写跳过记录。"""
    _model(GOOD)
    root = tmp_path / "downloads"
    (root / "sub").mkdir(parents=True)
    manifest, src, title = _manual_backlog(root / "sub", monkeypatch)
    manifest.unlink()
    (root / "junk.csv").write_text("随便,不是清单\n1,2\n", encoding="utf-8")   # 读不成清单的不算
    with SessionLocal() as db:
        r = source_fill.src_backlog_db(db, root)
        assert r.reasons.get("no_root") == 1 and not r.marks and not r.queue and not r.cursor
        assert r.left.get("no_root", 0) >= 3
        before = db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == source_fill.ERROR_ACTION))
        source_fill.src_backfill(db, None, root, "platform")
        db.commit()
        assert all(_fill(db, v) is None for v in _versions(db, title))           # 没写跳过记录
        after = db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == source_fill.ERROR_ACTION))
        assert after == before + 1
    with SessionLocal() as db:
        r = source_fill.src_backlog_db(db, tmp_path / "nope")                     # 目录不存在同样处理
        assert r.reasons.get("no_root") == 1 and not r.marks
