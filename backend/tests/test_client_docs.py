"""四期 A42：客户意见 Word 批注导入、签字凭证只存状态、项目暂停 / 终止（app/project/client_docs.py）。"""
from __future__ import annotations

import io
from datetime import timedelta

import pytest
from docx import Document
from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal, utcnow
from app.main import app
from app.models import AuditLog, ClientSignProof, Confirmation, DeliverableSection, Project
from app.project import loops

from .conftest import create_user, logged_in_client
from .test_runs import _new_project


@pytest.fixture()
def pm():
    code = _new_project()
    user = create_user(("consultant",), {code: "manager"})
    c = logged_in_client(app, user)
    yield code, c
    c.__exit__(None, None, None)


def _sections(code: str, dcode: str = "D4") -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d = next(x for x in p.deliverables if x.code == dcode)
        for seq, title in ((1, "背景"), (2, "差距分析")):
            db.add(DeliverableSection(deliverable_id=d.id, seq=seq, title=title, created_by="a42-test"))
        db.commit()


def _commented_docx(comments: list[tuple[str | None, str]]) -> bytes:
    """comments：(章标题“序号　标题”或 None 表示第一章之前, 批注文字)。"""
    doc = Document()
    doc.add_paragraph("封面说明")
    heads: dict[str | None, object] = {None: doc.paragraphs[0]}
    for h in ("1　背景", "2　差距分析"):
        doc.add_heading(h, 1)
        heads[h] = doc.add_paragraph(f"{h} 的正文")
    for h, text in comments:
        para = heads[h]
        doc.add_comment(para.runs, text=text, author="客户", initials="KH")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _upload(c, code: str, data: bytes, dcode: str = "D4", name: str = "批注稿.docx"):
    return c.post(f"/api/projects/{code}/deliverables/{dcode}/client-comments",
                  files={"file": (name, data, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")})


def test_import_comments_splits_into_cards_by_section(pm):
    code, c = pm
    _sections(code)
    data = _commented_docx([("1　背景", "背景里白班人数口径要写明"), ("2　差距分析", "差距优先级偏高"),
                            ("2　差距分析", "补一句整改时限"), (None, "整体语气再平和些")])
    r = _upload(c, code, data)
    assert r.status_code == 201, r.text
    body = r.json()
    assert len(body["confirmations"]) == 4 and body["sections"] == [1, 2] and body["whole"] == 1
    with SessionLocal() as db:
        cards = [db.get(Confirmation, i) for i in body["confirmations"]]
        assert sorted((x.section_seq or 0) for x in cards) == [0, 1, 2, 2]
        assert {x.kind for x in cards} == {"客户意见"} and {x.deliverable_code for x in cards} == {"D4"}
        log = db.scalar(select(AuditLog).where(AuditLog.action == "deliverable.client_comments",
                                               AuditLog.project_code == code))
        assert log is not None and "白班" not in str(log.detail)          # 审计不记批注原文


def test_import_comments_refuses_guard_hits_empty_and_strict(pm):
    code, c = pm
    _sections(code)
    r = _upload(c, code, _commented_docx([("1　背景", "可以"), ("2　差距分析", "口令 Abc@12345")]))
    assert r.status_code == 422 and "整批未导入" in r.json()["detail"]["summary"]
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert db.scalar(select(Confirmation.id).where(Confirmation.project_id == p.id)) is None   # 一条都不留
    assert _upload(c, code, _commented_docx([])).status_code == 422                 # 没有批注
    assert _upload(c, code, b"not a docx", name="x.docx").status_code == 422
    with SessionLocal() as db:
        db.scalar(select(Project).where(Project.code == code)).tier = "strict"
        db.commit()
    r = _upload(c, code, _commented_docx([("1　背景", "可以")]))
    assert r.status_code == 422 and "严格保护" in r.json()["detail"]


def _proof(c, code: str, data: bytes, kind: str = "acceptance", signed_on: str | None = None, pages: int = 1,
           name: str = "签字页.docx"):
    return c.post(f"/api/projects/{code}/sign-proofs", data={"kind": kind, "signed_on": signed_on or
                                                             clock.today().isoformat(), "pages": str(pages)},
                  files={"file": (name, data, "application/octet-stream")})


def _docx(text: str) -> bytes:
    doc = Document()
    doc.add_paragraph(text)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_sign_proof_keeps_only_status_and_hash(pm):
    code, c = pm
    assert c.get(f"/api/projects/{code}/closeout").json()["acceptance_proof_missing"] is True
    data = _docx("验收单 客户签字：已签")
    r = _proof(c, code, data, pages=2)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["kind_name"] == "验收单" and body["pages"] == 2 and len(body["sha256"]) == 64
    assert set(body) == {"id", "kind", "kind_name", "signed_on", "pages", "size", "sha256", "created_by", "created_at"}
    assert _proof(c, code, data).status_code == 409                               # 同一文件不重复登记
    assert _proof(c, code, _docx("范围确认"), kind="scope").status_code == 201
    assert len(c.get(f"/api/projects/{code}/sign-proofs").json()["proofs"]) == 2
    cl = c.get(f"/api/projects/{code}/closeout").json()
    assert cl["acceptance_proof_missing"] is False and len(cl["sign_proofs"]) == 2


def test_sign_proof_rejects_bad_input(pm):
    code, c = pm
    assert _proof(c, code, _docx("验收单 口令 Abc@12345")).status_code == 422       # 过 guard
    assert _proof(c, code, _docx("a"), kind="other").status_code == 422
    future = (clock.today() + timedelta(days=1)).isoformat()
    assert _proof(c, code, _docx("b"), signed_on=future).status_code == 422
    assert _proof(c, code, b"\x89PNG....", name="签字页.png", pages=0).status_code == 422   # 图片要填页数
    assert _proof(c, code, b"\x89PNG....", name="签字页.png", pages=1).status_code == 201
    assert _proof(c, code, b"exe", name="签字页.exe").status_code == 422
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert len(list(db.scalars(select(ClientSignProof).where(ClientSignProof.project_id == p.id)))) == 1


def test_pause_freezes_reminders_and_resume(pm):
    code, c = pm
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        card = Confirmation(project_id=p.id, kind="judgment", title="暂停测试卡", agent="方案设计 Agent",
                            created_at=utcnow() - timedelta(days=10))
        db.add(card)
        db.commit()
        cid = card.id
    assert c.post(f"/api/projects/{code}/pause", json={"reason": ""}).status_code == 422
    r = c.post(f"/api/projects/{code}/pause", json={"reason": "客户内部调整，暂缓两周"})
    assert r.status_code == 200 and r.json()["paused_on"] == clock.today().isoformat()
    assert c.post(f"/api/projects/{code}/pause", json={"reason": "再停"}).status_code == 409
    with SessionLocal() as db:
        loops.scan_reminders(db)
        assert db.get(Confirmation, cid).remind_stage == 0                          # 暂停中不提醒、不升级
    r = c.post(f"/api/projects/{code}/resume")
    assert r.status_code == 200 and r.json()["paused_on"] is None
    assert c.post(f"/api/projects/{code}/resume").status_code == 409
    with SessionLocal() as db:
        loops.scan_reminders(db)
        assert db.get(Confirmation, cid).remind_stage == 2


def test_pause_needs_manager(pm):
    code, _ = pm
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    try:
        assert member.post(f"/api/projects/{code}/pause", json={"reason": "x"}).status_code == 403
    finally:
        member.__exit__(None, None, None)


def test_early_close_records_kind_clears_pause_and_plans_deletion(pm):
    code, c = pm
    assert c.post(f"/api/projects/{code}/pause", json={"reason": "暂缓"}).status_code == 200
    assert c.post(f"/api/projects/{code}/terminate", json={"reason": "x", "kind": "bad"}).status_code == 422
    r = c.post(f"/api/projects/{code}/terminate", json={"reason": "客户范围缩减，提前结项", "kind": "early_close"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["terminate_kind"] == "early_close" and out["paused_on"] is None and out["deletion_due_on"]
    cl = c.get(f"/api/projects/{code}/closeout").json()
    assert cl["terminate_kind"] == "early_close" and cl["retro"]["state"] == ""      # 随后进结项复盘（可跳过）
    assert c.post(f"/api/projects/{code}/retro/skip", json={"reason": "提前结项，无可沉淀"}).status_code == 200
