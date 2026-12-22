"""issue 1986：依据原文核验没过先交知识审核 Agent 补全，程序复核过即自动发布进抽检；编造、拿不准转人工；sha 不一致退回重采。"""
import hashlib
import json
import uuid
from datetime import date

import httpx
import pytest
from sqlalchemy import select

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
