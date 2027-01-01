"""issue 2476：各工序页“让 Agent 起草”统一入口——依据齐前置 + 后台任务（jobs.enqueue）完成后进草稿。"""
from __future__ import annotations

import json
import secrets

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Deliverable, Project
from app.project import draft_job
from app.seed import DELIVERABLES
from app.services import gateway, jobs

from .conftest import create_user, logged_in_client

DRAFT = "SOC 现有 6 人，全部白班，交接记录为纸质 [O-01]。"


class _Model:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        msg = json.loads(request.content)["messages"][-1]["content"]
        self.prompts.append(msg)
        return httpx.Response(200, json={"model": "mock-model", "choices": [{"message": {"content": DRAFT}}],
                                         "usage": {"prompt_tokens": 10, "completion_tokens": 5}})


@pytest.fixture()
def model(monkeypatch):
    m = _Model()
    monkeypatch.setattr(get_settings(), "llm_base_url", "http://model.internal/v1")
    monkeypatch.setattr(get_settings(), "llm_max_retries", 0)
    monkeypatch.setattr(get_settings(), "auto_flow", False)
    gateway.set_transport(httpx.MockTransport(m.handler))
    yield m
    gateway.set_transport(None)


@pytest.fixture()
def member(monkeypatch):
    """测试库里没有知识，真实预检会判 D4 依据不齐；规则另测（test_basis_missing_*），这里默认依据齐。"""
    monkeypatch.setattr(draft_job, "basis_missing", lambda db, p, dcode: [])
    code = f"DJ-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard")
        p.deliverables = [Deliverable(code=f"D{i + 1}", title=t) for i, t in enumerate(DELIVERABLES)]
        db.add(p)
        db.commit()
    u = create_user(("consultant",), {code: "member"})
    c = logged_in_client(app, u)
    assert c.put(_url(code, "outline"), json={"titles": ["现状概述", "主要差距"]}).status_code == 200
    yield code, c
    c.__exit__(None, None, None)


def _url(code: str, tail: str) -> str:
    return f"/api/projects/{code}/deliverables/D4/{tail}"


def _work() -> None:
    with SessionLocal() as db:
        while jobs.run_once(db, "test-worker", kinds=[draft_job.JOB_KIND]):
            pass


def _audit(code: str, action: str) -> list[dict]:
    with SessionLocal() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.project_code == code, AuditLog.action == action))
        return [json.loads(x.detail) if isinstance(x.detail, str) else x.detail for x in rows]


def test_draft_one_section_goes_to_draft_via_job(member, model):
    code, c = member
    st = c.get(_url(code, "draft-jobs")).json()
    assert st["status"] == "" and st["basis_ok"] and st["job_id"] is None
    r = c.post(_url(code, "draft-jobs"), json={"seq": 1})
    assert r.status_code == 202 and r.json()["status"] == "queued" and r.json()["seqs"] == [1]
    assert not model.prompts                                                   # 异步：请求里不调模型
    assert c.post(_url(code, "draft-jobs"), json={"seq": 2}).status_code == 409   # 同一交付件不并排
    _work()
    assert len(model.prompts) == 1 and "起草本章正文" in model.prompts[0] and "现状概述" in model.prompts[0]
    s = c.get(_url(code, "sections/1")).json()
    assert s["body"] == DRAFT and s["agent_code"] == "report-writer"
    st = c.get(_url(code, "draft-jobs")).json()
    assert st["status"] == "done" and not st["waiting_model"]
    done = _audit(code, "deliverable.draft")[-1]
    assert done["written"] == 1 and done["agent"] == "report-writer" and len(done["input_hash"]) == 16
    assert "白班" not in json.dumps(_audit(code, "deliverable.draft") + _audit(code, "deliverable.draft.request"),
                                   ensure_ascii=False)                          # 审计不记正文


def test_draft_all_sections(member, model):
    code, c = member
    assert c.post(_url(code, "draft-jobs"), json={}).json()["seqs"] == [1, 2]
    _work()
    assert len(model.prompts) == 2
    assert c.get(_url(code, "sections/2")).json()["body"] == DRAFT


def test_basis_missing_refused(member, model, monkeypatch):
    """真实预检：测试库没有 SOC 知识，D4 依据不齐 → 拒绝起草。"""
    code, c = member
    monkeypatch.undo()
    monkeypatch.setattr(get_settings(), "llm_base_url", "http://model.internal/v1")
    st = c.get(_url(code, "draft-jobs")).json()
    assert not st["basis_ok"] and st["basis_missing"] and all(".D4." in x for x in st["basis_missing"])
    r = c.post(_url(code, "draft-jobs"), json={"seq": 1})
    assert r.status_code == 409 and "依据不齐" in r.json()["detail"]
    assert _audit(code, "deliverable.draft.request")[-1]["reason"] == "basis_missing"
    assert not model.prompts


def test_unknown_section_404(member, model):
    code, c = member
    assert c.post(_url(code, "draft-jobs"), json={"seq": 9}).status_code == 404


def test_basis_missing_follows_precheck(monkeypatch):
    from app.project import depth, kb_precheck
    pre = {"defined": True, "chapters": [{"chapter": "SOC.D4.2", "status": "blocked"},
                                         {"chapter": "SOC.D5.1", "status": "blocked"},
                                         {"chapter": "SOC.D4.1", "status": "weak"}]}
    monkeypatch.setattr(kb_precheck, "view", lambda db, p: pre)
    monkeypatch.setattr(depth, "tradeoff_state", lambda db, p: None)
    def bm() -> list[str]:
        return draft_job.basis_missing(None, None, "D4")  # type: ignore[arg-type]
    assert bm() == ["SOC.D4.2"]           # 短板能写，只拦“无知识”
    monkeypatch.setattr(depth, "tradeoff_state", lambda db, p: {"state": "decided", "choice": "go"})
    assert bm() == []                     # 业务负责人定“不等”即放行
    monkeypatch.setattr(kb_precheck, "view", lambda db, p: {"defined": False})
    assert bm() == []
