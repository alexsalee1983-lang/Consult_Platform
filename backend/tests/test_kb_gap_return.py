"""六期 #1151 D29：来源与采集页“导出下发包”“导入回传批次”按钮（54-v4 知识链路 A）。

- GET  /api/kb/sources/dispatch：本周直接采集的下发包（只有网址与规则），只限知识管理员。
- POST /api/kb/sources/returns：上传回传批次 zip（平铺，manifest.json + 文件），原件经 storage.py 存知识区，
  后台任务 kb.gap_return 解压后走 import_return（批次哈希、白名单核对）→ 自动生成下载清单 → autopublish，
  与命令行 kb-acquire-import --auto-manifest 同口径。只限知识管理员；审计不记文件名、网址。
"""
import hashlib
import io
import json
import zipfile
from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select

from app.core.db import SessionLocal, utcnow
from app.core.permissions import CONSULTANT, KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT
from app.kb import gap_pool, gap_return
from app.kb.acquisition import Signal
from app.main import app
from app.models import AuditLog, KbGap, KbSource
from app.services import storage

from .conftest import create_user, logged_in_client

TODAY = date(2026, 12, 10)
HOST = "https://rt.example.gov.sg"
URL1, URL2 = f"{HOST}/act/pdpa", f"{HOST}/act/csa"


@pytest.fixture(scope="module")
def people():
    users = {"expert": create_user((KNOWLEDGE_EXPERT,)), "admin": create_user((KNOWLEDGE_ADMIN,)),
             "consultant": create_user((CONSULTANT,))}
    made = {k: logged_in_client(app, u) for k, u in users.items()}
    made["_names"] = {k: u[0] for k, u in users.items()}
    yield made
    for k, c in made.items():
        if k != "_names":
            c.__exit__(None, None, None)


@pytest.fixture(autouse=True)
def clean():
    def wipe() -> None:
        with SessionLocal() as db:
            db.execute(delete(KbGap))
            db.execute(delete(KbSource).where(KbSource.url.like(f"{HOST}%")))
            db.commit()
    wipe()
    with SessionLocal() as db:
        now = utcnow()
        db.add(KbSource(code="SR-R0001", name="示范国法规在线", url=f"{HOST}/act/", host="rt.example.gov.sg",
                        license="政府公开文本", authority_kind="法律", authority_level=1, status="active",
                        publisher="示范国总检察署", created_by="t", created_at=now, updated_at=now))
        gap_pool.record(db, [Signal(URL1, "external", "EV-R1", impact=5, authority=1),
                             Signal(URL2, "external", "EV-R2", impact=3, authority=1)])
        gap_pool.run_week(db, TODAY)
    yield
    wipe()


@pytest.fixture
def fake_storage(monkeypatch):
    objs: dict[str, bytes] = {}
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "put", lambda area, key, data, content_type="": objs.__setitem__(f"{area}:{key}", data))
    monkeypatch.setattr(storage, "get", lambda area, key: objs[f"{area}:{key}"])
    return objs


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def _batch_zip(body: bytes = b"%PDF-1.4 demo law", url: str = URL1, sha: str = "") -> bytes:
    sha = sha or hashlib.sha256(body).hexdigest()
    manifest = {"files": [{"file": "pdpa.pdf", "sha256": sha, "url": url}], "failed": []}
    return _zip({"manifest.json": json.dumps(manifest).encode(), "pdpa.pdf": body})


def test_dispatch_download_admin_only(people):
    assert people["consultant"].get("/api/kb/sources/dispatch").status_code == 403
    assert people["expert"].get("/api/kb/sources/dispatch").status_code == 403
    r = people["admin"].get("/api/kb/sources/dispatch")
    assert r.status_code == 200, r.text
    pkg = r.json()
    assert set(pkg) == {"format", "tasks"} and {t["url"] for t in pkg["tasks"]} == {URL1, URL2}
    assert "attachment" in r.headers.get("content-disposition", "")


def test_return_upload_admin_only_and_rejects_bad_zip(people, fake_storage):
    files = {"file": ("batch.zip", _batch_zip(), "application/zip")}
    assert people["consultant"].post("/api/kb/sources/returns", files=files).status_code == 403
    assert people["expert"].post("/api/kb/sources/returns", files=files).status_code == 403
    assert people["admin"].post("/api/kb/sources/returns").status_code == 422          # 没带文件
    r = people["admin"].post("/api/kb/sources/returns", files={"file": ("x.zip", b"not a zip", "application/zip")})
    assert r.status_code == 422
    # 子目录、上级目录、缺 manifest：整包拒收，不进存储
    for bad in ({"../evil.pdf": b"x", "manifest.json": b"{}"}, {"sub/a.pdf": b"x", "manifest.json": b"{}"},
                {"a.pdf": b"x"}):
        r = people["admin"].post("/api/kb/sources/returns", files={"file": ("b.zip", _zip(bad), "application/zip")})
        assert r.status_code == 422, (bad, r.text)
    assert not fake_storage


def test_return_upload_runs_import_and_publish(people, fake_storage, monkeypatch):
    seen: dict = {}

    def fake_run(db, user, manifest, src_dir):
        seen["csv"] = manifest.read_text(encoding="utf-8")
        seen["files"] = sorted(p.name for p in src_dir.iterdir())
        seen["user"] = user.username
        return SimpleNamespace(docs=[SimpleNamespace(published=2, manual=0, unchanged=0, rejected=0)], sampled=[],
                               suspended="", skipped=[])

    monkeypatch.setattr(gap_return.autopublish, "run", fake_run)
    queued: list = []
    monkeypatch.setattr(gap_return.jobs, "enqueue", lambda db, kind, payload, **kw: queued.append((kind, payload)) or 9)
    r = people["admin"].post("/api/kb/sources/returns", files={"file": ("回传批次.zip", _batch_zip(), "application/zip")})
    assert r.status_code == 202, r.text
    assert r.json()["job_id"] == 9
    kind, payload = queued[0]
    assert kind == gap_return.JOB_KIND and "回传批次" not in json.dumps(payload, ensure_ascii=False)
    gap_return._job(payload, None)
    assert "pdpa.pdf" in seen["files"] and URL1 in seen["csv"] and "示范国总检察署" in seen["csv"]
    assert seen["user"] == people["_names"]["admin"]
    with SessionLocal() as db:
        g = db.scalar(select(KbGap).where(KbGap.gap_key == URL1))
        assert (g.status, g.close_reason) == ("closed", "collected")
        assert db.scalar(select(KbGap).where(KbGap.gap_key == URL2)).status == "open"
        for action in ("kb.gap.return_upload", "kb.gap.return"):
            a = db.scalar(select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.id.desc()))
            text = json.dumps(a.detail, ensure_ascii=False)
            assert a is not None and "pdpa" not in text and "回传批次" not in text
    rows = people["admin"].get("/api/kb/sources/returns").json()
    assert rows[0]["ok"] is True and rows[0]["closed"] == 1


def test_return_hash_mismatch_rejected_whole_batch(people, fake_storage, monkeypatch):
    monkeypatch.setattr(gap_return.autopublish, "run", lambda *a: pytest.fail("核对不过不能入库"))
    queued: list = []
    monkeypatch.setattr(gap_return.jobs, "enqueue", lambda db, kind, payload, **kw: queued.append(payload) or 1)
    r = people["admin"].post("/api/kb/sources/returns",
                             files={"file": ("b.zip", _batch_zip(sha="0" * 64), "application/zip")})
    assert r.status_code == 202
    gap_return._job(queued[0], None)
    with SessionLocal() as db:
        assert db.scalar(select(KbGap).where(KbGap.gap_key == URL1)).status == "open"
    rows = people["admin"].get("/api/kb/sources/returns").json()
    assert rows[0]["ok"] is False and rows[0]["problems"] >= 1
