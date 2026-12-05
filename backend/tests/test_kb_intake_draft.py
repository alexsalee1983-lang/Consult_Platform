"""六期 B52②：投料自动起草的跳过、拒收与失败分支（不需要对象存储，正文经 monkeypatch 提供）。"""
import json
import uuid

import pytest
from sqlalchemy import select

from app.agents import call
from app.core.db import SessionLocal
from app.kb import drafting, intake_draft
from app.kb.drafting import DraftError, DraftReport
from app.kb.files import parse_entry
from app.models import KbDeidReport, KbUpload, KbVersion
from app.services import gateway, guard, jobs

from .conftest import create_user

ENTRY = """---
key: {key}
title: 值班交接要点{n}
layer: L2
domain: OPS
product: SOC
doc_type: PIT
stage: 落地辅导
capabilities: [运营]
industries: [通用]
source_type: expert
summary: 交接班先核对未闭环事件。
---
## 要点

交接班先核对未闭环事件，再交代夜间初筛结果。
"""


def _entry(n: int, key: str = ""):
    return parse_entry(ENTRY.format(key=key or f"intake-draft-{uuid.uuid4().hex[:8]}", n=n))


def _upload(db, uploader: str, status: str = "deid_passed", report: bool = True, project: str = "") -> KbUpload:
    tag = uuid.uuid4().hex
    up = KbUpload(object_key=f"intake/{tag}", filename="复盘.md", sha256=tag[:64].ljust(64, "0"),
                  uploaded_by=uploader, status=status)
    if project:
        up.source_project = project
    db.add(up)
    db.commit()
    if report:
        db.add(KbDeidReport(upload_id=up.id, status="passed", deid_key=f"deid/{tag}.json"))
        db.commit()
    return up


@pytest.fixture()
def fake(monkeypatch):
    """正文、Agent 与起草结果都用假的；返回可改的状态。"""
    state = {"entries": [], "blocked": ()}
    body = json.dumps({"sections": [{"heading": "复盘", "text": "交接班先核对未闭环事件。"}]})
    monkeypatch.setattr(intake_draft.storage, "get", lambda area, key: body.encode())
    monkeypatch.setattr(intake_draft.call, "load", lambda db, name: object())

    def check(text: str):
        return guard.GuardResult(any(b in text for b in state["blocked"]), [])
    monkeypatch.setattr(intake_draft.guard, "check", check)

    def segs(db, actor, md, segments, **kw):
        assert kw["source_type"] in ("expert", "project")
        state["source"] = kw["source_type"]
        r = DraftReport()
        r.calls, r.accepted = 1, list(state["entries"])
        return r
    monkeypatch.setattr(intake_draft.drafting, "run_segments", segs)
    return state


def test_intake_draft_skips(fake, monkeypatch):
    with SessionLocal() as db:
        assert intake_draft.run(db, _upload(db, "u-skip", status="deid_pending")) == {"skipped": "not_passed"}
        assert intake_draft.run(db, _upload(db, "u-skip", report=False)) == {"skipped": "no_deid_text"}
        fake["blocked"] = ("交接班",)
        assert intake_draft.run(db, _upload(db, "u-skip")) == {"skipped": "guard"}
        fake["blocked"] = ()

        def unavailable(db, name):
            raise call.AgentUnavailable(name)
        monkeypatch.setattr(intake_draft.call, "load", unavailable)
        assert intake_draft.run(db, _upload(db, "u-skip")) == {"skipped": "agent_unavailable"}


def test_intake_draft_non_knowledge_uploader_keeps_drafts(fake):
    """上传者不是知识人员：建草稿但不提交；命中机密级、元数据不合规的条目拒收。"""
    uploader = create_user(())[0]
    bad = _entry(3)
    bad.meta.domain = "XXX"                                              # 绕过解析校验，建条目时拒收
    fake["entries"] = [_entry(1), _entry(2), bad]
    fake["blocked"] = ("值班交接要点2",)
    with SessionLocal() as db:
        up = _upload(db, uploader, project="BANK-A")
        out = intake_draft.run(db, up)
        assert out["created"] == 1 and out["submitted"] == 0 and out["rejected"] == 2, out
        assert fake["source"] == "project"
        v = db.scalars(select(KbVersion).where(KbVersion.upload_id == up.id)).one()
        assert v.status == "draft" and v.created_by == uploader


def test_intake_draft_job(fake, monkeypatch):
    ctx = jobs.JobContext(job_id=0, kind="kb.intake_draft", attempt=1, project_code="", created_by="")
    intake_draft._job({"upload_id": 10**9}, ctx)            # 投料已不在：静默结束

    def fail(*a, **k):
        raise gateway.GatewayError("timeout")
    monkeypatch.setattr(intake_draft.drafting, "run_segments", fail)
    with SessionLocal() as db:
        uid = _upload(db, "u-job").id
    with pytest.raises(jobs.JobError):
        intake_draft._job({"upload_id": uid}, ctx)


def test_draft_error_paths(monkeypatch):
    """公开资料起草（与投料共用 run_segments）的拒收分支。"""
    user = type("U", (), {"username": "u-draft"})()
    with SessionLocal() as db:
        with pytest.raises(DraftError):
            drafting.draft(db, user, "a.exe", b"\x00\x01", source_detail="x")
        monkeypatch.setattr(drafting.guard, "check", lambda t: guard.GuardResult(True, []))
        with pytest.raises(DraftError):
            drafting.draft(db, user, "a.md", "# 标题\n\n正文".encode(), source_detail="x")
        monkeypatch.setattr(drafting.guard, "check", lambda t: guard.GuardResult(False, []))

        def unavailable(db, name):
            raise call.AgentUnavailable(name)
        monkeypatch.setattr(drafting.call, "load", unavailable)
        with pytest.raises(DraftError):
            drafting.draft(db, user, "a.md", "# 标题\n\n正文".encode(), source_detail="x")
        monkeypatch.setattr(drafting.call, "load", lambda db, name: object())

        def fail(*a, **k):
            raise gateway.GatewayError("timeout")
        monkeypatch.setattr(drafting, "run_segments", fail)
        with pytest.raises(DraftError):
            drafting.draft(db, user, "a.md", "# 标题\n\n正文".encode(), source_detail="x")
