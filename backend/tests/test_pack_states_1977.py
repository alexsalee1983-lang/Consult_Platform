"""六期 #1977（总成 6.5 链路 A 前半段、AC-kchain-15、AC-kact-15）：下发包五态，由回传与核对自动推进，没有人工按钮。只用虚拟网址与示范来源。

- 已下发：导出下发包登记；已回传：知识管理员上传回传批次（核对在后台任务里跑）；
- 核对后：不过 → 整包拒收；过了且包内缺口都有了结果（采到 / 转人工）→ 核对通过；过了但包内还有缺口没回传 → 采集中，
  之后回传剩下的网址再核对通过 → 核对通过。
- 已处理过的批次重复上传（任务跳过）不让包卡在已回传：退回原状态。
- 详情带 pending（包内还在采的缺口数）。
"""
import hashlib
import io
import json
import secrets
import zipfile
from pathlib import Path

import pytest
from sqlalchemy import delete

from app.core.db import SessionLocal
from app.core.permissions import KNOWLEDGE_ADMIN
from app.kb import gap_loop, gap_pool, gap_return
from app.models import KbDispatchPack, KbGap, KbSource, User
from app.services import jobs, storage

from .conftest import create_user

HOST = "https://five.example.gov"
BODY = b"<html><title>t</title>public text</html>"


@pytest.fixture(autouse=True)
def base(monkeypatch):
    monkeypatch.setattr(gap_loop, "expand_listings", lambda *a, **k: 0)
    tag = secrets.token_hex(3)

    def wipe() -> None:
        with SessionLocal() as db:
            db.execute(delete(KbGap))
            db.execute(delete(KbDispatchPack))
            db.execute(delete(KbSource).where(KbSource.url.like(f"{HOST}%")))
            db.commit()
    wipe()
    with SessionLocal() as db:
        db.add(KbSource(code=f"SR-F{tag[:3].upper()}", name="示范部公开法规库（虚拟）", url=f"{HOST}/{tag}/",
                        host="five.example.gov", license="公开发布", authority_kind="法律", authority_level=1,
                        status="active", created_by="t"))
        db.add_all([KbGap(gap_key=f"{HOST}/{tag}/a.html", plan="direct", status="open", score=2),
                    KbGap(gap_key=f"{HOST}/{tag}/b.html", plan="direct", status="open", score=1)])
        db.commit()
    yield f"{HOST}/{tag}/"
    wipe()


def _manifest(names: list[str], prefix: str) -> dict:
    return {"files": [{"file": n, "sha256": hashlib.sha256(BODY).hexdigest(), "url": prefix + n} for n in names],
            "failed": []}


def _batch(tmp: Path, prefix: str, names: list[str], *, tamper: bool = False) -> Path:
    b = tmp / secrets.token_hex(3)
    b.mkdir()
    for n in names:
        (b / n).write_bytes(b"changed" if tamper else BODY)
    (b / "manifest.json").write_text(json.dumps(_manifest(names, prefix)), encoding="utf-8")
    return b


def _zip(prefix: str, names: list[str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("manifest.json", json.dumps(_manifest(names, prefix)))
        for n in names:
            z.writestr(n, BODY)
    return buf.getvalue()


def _status(db, code: str) -> str:  # noqa: ANN001
    return gap_pool.pack_detail(db, code)["status_label"]


def test_five_states_in_chain_order():
    assert list(gap_pool.PACK_STATUS.values()) == ["已下发", "采集中", "已回传", "核对通过", "整包拒收"]


def test_partial_return_collecting_then_passed(base, tmp_path):
    with SessionLocal() as db:
        code = gap_pool.dispatch_with_pack(db, actor="t")[1]
        assert _status(db, code) == "已下发"
        assert gap_pool.mark_returned(db, {base + "a.html"}) == [code]
        assert _status(db, code) == "已回传"
        report, _ = gap_pool.import_return(db, _batch(tmp_path, base, ["a.html"]), actor="t")
        assert report.ok, report.problems
        d = gap_pool.pack_detail(db, code)
        assert (d["status_label"], d["pending"]) == ("采集中", 1) and d["return_batch"]
        report, _ = gap_pool.import_return(db, _batch(tmp_path, base, ["b.html"]), actor="t")
        assert report.ok, report.problems
        d = gap_pool.pack_detail(db, code)
    assert (d["status_label"], d["pending"], d["problems"]) == ("核对通过", 0, 0)


def test_full_return_passed_and_bad_return_rejected_from_collecting(base, tmp_path):
    with SessionLocal() as db:
        code = gap_pool.dispatch_with_pack(db, actor="t")[1]
        gap_pool.import_return(db, _batch(tmp_path, base, ["a.html"]), actor="t")
        assert _status(db, code) == "采集中"
        report, _ = gap_pool.import_return(db, _batch(tmp_path, base, ["b.html"], tamper=True), actor="t")
        assert not report.ok
        assert _status(db, code) == "整包拒收"
        db.execute(delete(KbDispatchPack))
        for g in db.query(KbGap):
            g.status = "open"
        db.commit()
        code2 = gap_pool.dispatch_with_pack(db, actor="t")[1]
        report, _ = gap_pool.import_return(db, _batch(tmp_path, base, ["a.html", "b.html"]), actor="t")
        assert report.ok, report.problems
        assert _status(db, code2) == "核对通过"


def test_upload_marks_returned_and_skip_reverts(base, monkeypatch):
    objs: dict[str, bytes] = {}
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "put", lambda area, key, data, content_type="": objs.__setitem__(key, data))
    monkeypatch.setattr(jobs, "enqueue", lambda *a, **k: 1)
    name, *_ = create_user((KNOWLEDGE_ADMIN,))
    with SessionLocal() as db:
        code = gap_pool.dispatch_with_pack(db, actor="t")[1]
        user = db.query(User).filter(User.username == name).one()
        gap_return.upload(db, user, _zip(base, ["a.html"]))
        assert _status(db, code) == "已回传"
        gap_pool.revert_returned(db, {base + "a.html"})        # 任务跳过（已处理过的批次）：退回原状态
        assert _status(db, code) == "已下发"
