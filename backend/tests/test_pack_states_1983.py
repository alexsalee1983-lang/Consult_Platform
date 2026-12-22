"""#1983（#1883 第 1 项，总成 6.5 链路 A、AC-kact-15）：下发包五态与下发包详情的核对结果。只用虚拟网址与示范来源。

- 五态：已下发（导出登记）→ 采集中（知识管理员标“已交采集机”）→ 已回传（回传批次到达、核对前）→ 核对通过 / 整包拒收。
- 不点“已交采集机”也不卡：回传到达时已下发、采集中的包都转已回传。
- 详情核对结果只有命中类别与计数（批次哈希不符、白名单外网址……），不含正文、不含文件内容。
"""
import hashlib
import io
import json
import secrets
import zipfile
from pathlib import Path

import pytest
from sqlalchemy import delete, select

from app.core.db import SessionLocal
from app.core.permissions import CONSULTANT, KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT
from app.kb import gap_loop, gap_pool, gap_return
from app.main import app
from app.models import AuditLog, KbDispatchPack, KbGap, KbSource
from app.services import jobs, storage

from .conftest import create_user, logged_in_client

HOST = "https://pk5.example.gov"


@pytest.fixture(autouse=True)
def base():
    tag = secrets.token_hex(3)

    def wipe() -> None:
        with SessionLocal() as db:
            db.execute(delete(KbGap))
            db.execute(delete(KbDispatchPack))
            db.execute(delete(KbSource).where(KbSource.url.like(f"{HOST}%")))
            db.commit()
    wipe()
    with SessionLocal() as db:
        db.add(KbSource(code=f"SR-P{tag[:3].upper()}", name="示范部公开法规库（虚拟）", url=f"{HOST}/{tag}/",
                        host="pk5.example.gov", license="公开发布", authority_kind="法律", authority_level=1,
                        status="active", created_by="t"))
        db.add(KbGap(gap_key=f"{HOST}/{tag}/a.html", plan="direct", status="open", score=2))
        db.commit()
    yield f"{HOST}/{tag}/"
    wipe()


def _batch(tmp: Path, url: str, *, body: bytes = b"<p>a</p>", sha_of: bytes | None = None) -> Path:
    b = tmp / secrets.token_hex(3)
    b.mkdir()
    (b / "a.html").write_bytes(body)
    m = {"files": [{"file": "a.html", "sha256": hashlib.sha256(sha_of or body).hexdigest(), "url": url}], "failed": []}
    (b / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    return b


def _status(code: str) -> str:
    with SessionLocal() as db:
        return db.scalar(select(KbDispatchPack.status).where(KbDispatchPack.code == code)) or ""


def test_five_states_labels_match_terms():
    assert list(gap_pool.PACK_STATUS.values()) == ["已下发", "采集中", "已回传", "核对通过", "整包拒收"]


def test_claim_moves_dispatched_to_collecting_admin_only(base):
    with SessionLocal() as db:
        code = gap_pool.dispatch_with_pack(db, actor="t")[1]
    admin = logged_in_client(app, create_user((KNOWLEDGE_ADMIN,)))
    expert = logged_in_client(app, create_user((KNOWLEDGE_EXPERT,)))
    try:
        assert expert.post(f"/api/kb/sources/packs/{code}/claim").status_code == 403
        assert admin.post("/api/kb/sources/packs/PK-9999/claim").status_code == 404
        r = admin.post(f"/api/kb/sources/packs/{code}/claim")
        assert r.status_code == 200 and r.json()["status_label"] == "采集中"
        assert admin.post(f"/api/kb/sources/packs/{code}/claim").status_code == 409      # 只有已下发的能标
        assert admin.get(f"/api/kb/sources/packs/{code}").json()["status_label"] == "采集中"
        with SessionLocal() as db:
            a = db.scalars(select(AuditLog).where(AuditLog.action == "kb.gap.pack_claim")
                           .order_by(AuditLog.id.desc())).first()
            assert a is not None and code in a.detail and HOST not in a.detail          # 审计不记网址
        with SessionLocal() as db:                                                       # 采集中再导出同组网址沿用原包号
            assert gap_pool.dispatch_with_pack(db, actor="t")[1] == code
    finally:
        admin.__exit__(None, None, None)
        expert.__exit__(None, None, None)


@pytest.mark.parametrize("claimed", [False, True])
def test_return_arrival_marks_returned_then_passed(base, tmp_path, monkeypatch, claimed):
    monkeypatch.setattr(gap_loop, "expand_listings", lambda *a, **k: 0)
    with SessionLocal() as db:
        code = gap_pool.dispatch_with_pack(db, actor="t")[1]
        if claimed:
            gap_pool.claim_pack(db, code, actor="t")
        batch = _batch(tmp_path, base + "a.html")
        assert gap_pool.mark_returned(db, gap_pool._manifest_urls(batch)) == [code]
    assert _status(code) == "returned"
    with SessionLocal() as db:
        assert gap_pool.pack_detail(db, code)["status_label"] == "已回传"
        report, _ = gap_pool.import_return(db, batch, actor="t")
        assert report.ok
        d = gap_pool.pack_detail(db, code)
    assert d["status_label"] == "核对通过"
    assert d["check"] == {"ok": True, "reason": "批次哈希一致，网址都在白名单内", "categories": []}


def test_rejected_detail_gives_categories_not_content(base, tmp_path, monkeypatch):
    monkeypatch.setattr(gap_loop, "expand_listings", lambda *a, **k: 0)
    with SessionLocal() as db:
        code = gap_pool.dispatch_with_pack(db, actor="t")[1]
        b = _batch(tmp_path, base + "a.html", body=b"SECRET-BODY", sha_of=b"orig")
        m = json.loads((b / "manifest.json").read_text(encoding="utf-8"))
        (b / "x.html").write_bytes(b"x")
        m["files"].append({"file": "x.html", "sha256": hashlib.sha256(b"x").hexdigest(), "url": "https://evil.example.com/x"})
        (b / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
        assert not gap_pool.import_return(db, b, actor="t")[0].ok
        d = gap_pool.pack_detail(db, code)
    assert d["status_label"] == "整包拒收"
    assert d["check"]["ok"] is False and d["check"]["categories"] == [
        {"key": "offlist", "label": "白名单外网址", "count": 1}, {"key": "sha256", "label": "批次哈希不符", "count": 1}]
    assert "白名单外网址 1 处" in d["check"]["reason"]
    text = json.dumps(d, ensure_ascii=False, default=str)
    assert "SECRET-BODY" not in text and "evil.example.com" not in text


def test_upload_marks_returned_before_job(base, tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "put", lambda *a, **k: None)
    monkeypatch.setattr(jobs, "enqueue", lambda *a, **k: 1)
    with SessionLocal() as db:
        code = gap_pool.dispatch_with_pack(db, actor="t")[1]
    b = _batch(tmp_path, base + "a.html")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for f in b.iterdir():
            z.write(f, f.name)
    admin_u = create_user((KNOWLEDGE_ADMIN,))
    with SessionLocal() as db:
        from app.models import User
        user = db.scalar(select(User).where(User.username == admin_u[0]))
        gap_return.upload(db, user, buf.getvalue())
    assert _status(code) == "returned"


def test_consultant_cannot_claim(base):
    with SessionLocal() as db:
        code = gap_pool.dispatch_with_pack(db, actor="t")[1]
    c = logged_in_client(app, create_user((CONSULTANT,)))
    try:
        assert c.post(f"/api/kb/sources/packs/{code}/claim").status_code == 403
    finally:
        c.__exit__(None, None, None)
