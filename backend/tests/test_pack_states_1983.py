"""#1983（#1883 第 1 项，AC-kact-15）：下发包详情的核对结果——命中类别与计数。只用虚拟网址与示范来源。

五态推进已由 #1977 完成（见 test_pack_states_1977）；这里只验详情里的核对结果：
批次哈希核对、白名单外拒收原因只给类别与计数，不含正文、不含白名单外网址。
"""
import hashlib
import json
import secrets
from pathlib import Path

import pytest
from sqlalchemy import delete, select

from app.core.db import SessionLocal
from app.kb import gap_loop, gap_pool
from app.models import KbDispatchPack, KbGap, KbSource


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


def test_passed_detail_says_hash_ok(base, tmp_path, monkeypatch):
    monkeypatch.setattr(gap_loop, "expand_listings", lambda *a, **k: 0)
    with SessionLocal() as db:
        code = gap_pool.dispatch_with_pack(db, actor="t")[1]
        batch = _batch(tmp_path, base + "a.html")
        assert gap_pool.pack_detail(db, code)["check"] is None          # 没回传核对过不给核对结果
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


def test_cli_exception_rejects_pack_and_audits_counts(base, tmp_path, monkeypatch):
    """#1992：命令行路径核对中途异常，包不留在已回传，转整包拒收，审计只记类别与计数。"""
    from app.models import AuditLog
    with SessionLocal() as db:
        code = gap_pool.dispatch_with_pack(db, actor="t")[1]
        b = _batch(tmp_path, base + "a.html")

        def boom(*a, **k):
            raise RuntimeError("SECRET-BODY")
        monkeypatch.setattr(gap_pool.acq, "verify_return", boom)
        with pytest.raises(RuntimeError):
            gap_pool.import_return(db, b, actor="t")
    assert _status(code) == "rejected"
    with SessionLocal() as db:
        rows = list(db.scalars(select(AuditLog).where(AuditLog.action == "kb.gap.return")))
    assert rows and "SECRET-BODY" not in str(rows[-1].detail)


def test_upload_job_exception_rejects_pack(base, tmp_path, monkeypatch):
    """#1992：回传后台任务异常，已回传的包转整包拒收（出例外卡），不一直停在已回传。"""
    import io
    import zipfile

    from app.kb import gap_return
    from app.models import User
    with SessionLocal() as db:
        code = gap_pool.dispatch_with_pack(db, actor="t")[1]
        gap_pool.mark_returned(db, {base + "a.html"})
        assert _status(code) == "returned"
        rejected_before = len(gap_pool.rejected_open(db))
    buf = io.BytesIO()
    b = _batch(tmp_path, base + "a.html")
    with zipfile.ZipFile(buf, "w") as z:
        for f in b.iterdir():
            z.write(f, f.name)
    monkeypatch.setattr(gap_return.storage, "get", lambda area, key: buf.getvalue())
    monkeypatch.setattr(gap_return, "_check_zip", lambda d: None)
    monkeypatch.setattr(gap_return.ingest_run, "run", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    with SessionLocal() as db:
        name = db.scalar(select(User.username).limit(1))
    with pytest.raises(RuntimeError):
        gap_return._job({"user": name, "key": "k"}, None)
    assert _status(code) == "rejected"
    with SessionLocal() as db:
        assert len(gap_pool.rejected_open(db)) == rejected_before + 1
