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
        state["detail"], state["extra"] = kw["source_detail"], kw["extra"]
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


# ---- #746 第 2 点（负责人 12-05）：来源信息自动带出；推不出的草稿保留并标“待补字段”，进上传人的我的任务补齐 ----

def _project(consent: str | None = None, tier: str = "standard", flowback: bool = True) -> str:
    from datetime import date

    from app.models import Project
    from app.models.intake import ProjectAuthorization

    code = f"MFG-{uuid.uuid4().hex[:6].upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="制造", tier=tier, flowback_allowed=flowback)
        db.add(p)
        db.commit()
        if consent:
            db.add(ProjectAuthorization(project_id=p.id, kind="deid_consent", status=consent,
                                        signed_on=date(2026, 12, 1), recorded_by="test"))
            db.commit()
    return code


def test_source_info_from_project_and_ledger(fake):
    """来源行业取项目行业，保密协议取授权台账“去标识经验积累同意”；带进起草的资料来源说明。"""
    uploader = create_user(())[0]
    fake["entries"] = [_entry(1)]
    with SessionLocal() as db:
        up = _upload(db, uploader, project=_project("signed"))
        out = intake_draft.run(db, up)
        assert out["created"] == 1 and out["pending_fields"] == 0, out
        assert "来源行业：制造" in fake["detail"] and "允许脱敏复用" in fake["detail"]
        assert "不需要授权编号" in fake["extra"] and "不要退回" in fake["extra"]
        v = db.scalars(select(KbVersion).where(KbVersion.upload_id == up.id)).one()
        assert "待补字段" not in v.source_detail and "来源行业：制造" in v.source_detail


def test_missing_fields_keep_draft_and_block_submit(fake):
    """推不出的：草稿保留、标待补字段，不自动提交、人工提交也拦；不填默认值。"""
    from app.core.permissions import KNOWLEDGE_EXPERT
    from app.kb import review
    from app.models import User

    uploader = create_user((KNOWLEDGE_EXPERT,))[0]
    fake["entries"] = [_entry(1)]
    with SessionLocal() as db:
        up = _upload(db, uploader)                                      # 专家萃取：无来源项目
        out = intake_draft.run(db, up)
        assert out["created"] == 1 and out["submitted"] == 0 and out["pending_fields"] == 1, out
        v = db.scalars(select(KbVersion).where(KbVersion.upload_id == up.id)).one()
        assert v.status == "draft" and "待补字段：来源行业、保密协议" in v.source_detail
        user = db.scalar(select(User).where(User.username == uploader))
        with pytest.raises(review.ReviewError) as e:
            review.submit(db, user, v)
        assert "待补" in str(e.value)
        assert intake_draft.pending_fields(db, up.id) == ["来源行业", "保密协议"]


def test_consent_withdrawn_skips_drafting(fake):
    """客户撤回去标识经验积累同意（或不同意回流）：明确不允许复用，不起草。"""
    uploader = create_user(())[0]
    fake["entries"] = [_entry(1)]
    with SessionLocal() as db:
        assert intake_draft.run(db, _upload(db, uploader, project=_project("withdrawn"))) == {"skipped": "reuse_denied"}
        assert intake_draft.run(db, _upload(db, uploader, project=_project(flowback=False))) == \
            {"skipped": "reuse_denied"}


def test_fill_fields_task_and_api(fake):
    """上传人在我的任务里看到补字段卡；补齐后草稿去掉标记，知识人员上传的自动提交；别人补 403。"""
    from app.core.permissions import KNOWLEDGE_EXPERT
    from app.main import app
    from app.models import User
    from app.project import my_tasks

    from .conftest import logged_in_client

    uploader = create_user((KNOWLEDGE_EXPERT,))
    other = create_user((KNOWLEDGE_EXPERT,))
    fake["entries"] = [_entry(1), _entry(2)]
    with SessionLocal() as db:
        up = _upload(db, uploader[0])
        intake_draft.run(db, up)
        me = db.scalar(select(User).where(User.username == uploader[0]))
        cards = [t for t in my_tasks.collect(db, me) if t.kind == "intake_fields"]
        assert len(cards) == 1 and cards[0].ref_id == up.id and cards[0].group == "material", cards
        assert "#" not in cards[0].title, cards[0].title        # 六期 #1199 #15：任务卡标题不带内部编号
        assert "来源行业" in cards[0].situation and cards[0].link == f"/kb/intake?fill={up.id}"
    c_other = logged_in_client(app, other)
    r = c_other.post(f"/api/kb/intake/{up.id}/source-fields", json={"industry": "银行", "reuse": "allowed"})
    assert r.status_code == 403, r.text
    c = logged_in_client(app, uploader)
    assert c.get(f"/api/kb/intake/{up.id}").json()["pending_fields"] == ["来源行业", "保密协议"]
    assert c.post(f"/api/kb/intake/{up.id}/source-fields", json={"reuse": "allowed"}).status_code == 422
    r = c.post(f"/api/kb/intake/{up.id}/source-fields", json={"industry": "银行", "reuse": "allowed"})
    assert r.status_code == 200 and r.json() == {"filled": 2, "submitted": 2, "rejected": 0}, r.text
    with SessionLocal() as db:
        vs = list(db.scalars(select(KbVersion).where(KbVersion.upload_id == up.id)))
        assert all("待补字段" not in v.source_detail and "来源行业：银行" in v.source_detail for v in vs)
        assert all(v.status == "in_review" for v in vs)
        assert intake_draft.pending_fields(db, up.id) == []
    c.close()
    c_other.close()


def test_fill_denied_rejects_drafts(fake):
    from app.main import app

    from .conftest import logged_in_client

    uploader = create_user(("consultant",))
    fake["entries"] = [_entry(1)]
    with SessionLocal() as db:
        up = _upload(db, uploader[0])
        intake_draft.run(db, up)
    c = logged_in_client(app, uploader)
    r = c.post(f"/api/kb/intake/{up.id}/source-fields", json={"reuse": "denied"})
    assert r.status_code == 200 and r.json()["rejected"] == 1, r.text
    with SessionLocal() as db:
        assert db.scalars(select(KbVersion).where(KbVersion.upload_id == up.id)).one().status == "rejected"
    c.close()


def test_detail_reports_draft_count(fake):
    """#978 AD14：投料详情带自动起草的草稿数，前端据此决定是否给手填“建知识条目”兜底表单。"""
    from app.core.permissions import KNOWLEDGE_ADMIN
    from app.main import app

    from .conftest import logged_in_client

    uploader = create_user((KNOWLEDGE_ADMIN,))
    with SessionLocal() as db:
        up = _upload(db, uploader[0])
    c = logged_in_client(app, uploader)
    assert c.get(f"/api/kb/intake/{up.id}").json()["draft_count"] == 0
    fake["entries"] = [_entry(1), _entry(2)]
    with SessionLocal() as db:
        intake_draft.run(db, db.get(KbUpload, up.id))
    assert c.get(f"/api/kb/intake/{up.id}").json()["draft_count"] == 2
