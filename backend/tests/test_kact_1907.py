"""#1907（总成 v3.5 6.10 动作表）AC-kact-06、AC-kact-15：只用虚拟网址与示范来源。

- AC-kact-06：整包拒收的下发包在知识管理员“我的任务”出卡，卡链到 /kb/sources?pack=包号（那一行）；
  重新导出含同一网址的包后卡自动消失。入库报警卡链到 /kb/sources?alarm=编号。
- AC-kact-15：GET /api/kb/sources/packs/{包号} 下发包详情——网址、核对结果；只限知识侧，不存在 404。
"""
import hashlib
import json
import secrets
from pathlib import Path

import pytest
from sqlalchemy import delete

from app.core.db import SessionLocal, utcnow
from app.core.permissions import CONSULTANT, KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT
from app.kb import gap_loop, gap_pool
from app.main import app
from app.models import KbAlarm, KbDispatchPack, KbGap, KbSource

from .conftest import create_user, logged_in_client

HOST = "https://kact.example.gov"


@pytest.fixture(autouse=True)
def clean():
    tag = secrets.token_hex(3)

    def wipe() -> None:
        with SessionLocal() as db:
            db.execute(delete(KbGap))
            db.execute(delete(KbDispatchPack))
            db.execute(delete(KbAlarm))
            db.execute(delete(KbSource).where(KbSource.url.like(f"{HOST}%")))
            db.commit()
    wipe()
    with SessionLocal() as db:
        db.add(KbSource(code=f"SR-K{tag[:3].upper()}", name="示范部公开法规库（虚拟）", url=f"{HOST}/{tag}/",
                        host="kact.example.gov", license="公开发布", authority_kind="法律", authority_level=1,
                        status="active", created_by="t"))
        db.add(KbGap(gap_key=f"{HOST}/{tag}/a.html", plan="direct", status="open", score=2))
        db.commit()
    yield f"{HOST}/{tag}/"
    wipe()


def _bad_batch(tmp: Path, url: str) -> Path:
    b = tmp / secrets.token_hex(3)
    b.mkdir()
    (b / "a.html").write_bytes(b"changed")
    m = {"files": [{"file": "a.html", "sha256": hashlib.sha256(b"orig").hexdigest(), "url": url}], "failed": []}
    (b / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    return b


def _tasks(c, kind: str) -> list[dict]:  # noqa: ANN001
    return [t for t in c.get("/api/my-tasks").json()["tasks"] if t["kind"] == kind]


def test_ac_kact_06_rejected_pack_card_links_to_pack_row_and_clears_on_redispatch(clean, tmp_path, monkeypatch):
    monkeypatch.setattr(gap_loop, "expand_listings", lambda *a, **k: 0)
    with SessionLocal() as db:
        code = gap_pool.dispatch_with_pack(db, actor="t")[1]
        assert not gap_pool.import_return(db, _bad_batch(tmp_path, clean + "a.html"), actor="t")[0].ok
    admin = logged_in_client(app, create_user((KNOWLEDGE_ADMIN,)))
    expert = logged_in_client(app, create_user((KNOWLEDGE_EXPERT,)))
    try:
        cards = _tasks(admin, "kb_pack")
        assert len(cards) == 1
        assert cards[0]["link"] == f"/kb/sources?pack={code}" and code in cards[0]["title"] and "整包拒收" in cards[0]["title"]
        assert cards[0]["action"] == "看包" and cards[0]["group"] == "exception"
        assert not _tasks(expert, "kb_pack")                    # 下发包归知识管理员
        with SessionLocal() as db:
            again = gap_pool.dispatch_with_pack(db, actor="t")[1]   # 重新下发同一网址 → 拒收已处理
            assert again != code
            assert gap_pool.pack_detail(db, code)["redispatched"] == again
        assert not _tasks(admin, "kb_pack")
    finally:
        admin.__exit__(None, None, None)
        expert.__exit__(None, None, None)


def test_ac_kact_06_alarm_card_links_to_alarm_row():
    with SessionLocal() as db:
        now = utcnow()
        a = KbAlarm(kind="zero_intake", status="open", count=1, batches=["abc123"], counts={"files": 1},
                    created_at=now, updated_at=now)
        db.add(a)
        db.commit()
        aid = a.id
    admin = logged_in_client(app, create_user((KNOWLEDGE_ADMIN,)))
    try:
        card = next(t for t in _tasks(admin, "kb_alarm") if t["ref_id"] == aid)
        assert card["link"] == f"/kb/sources?alarm={aid}"
    finally:
        admin.__exit__(None, None, None)


def test_ac_kact_15_pack_detail_urls_and_check_result(clean, tmp_path, monkeypatch):
    monkeypatch.setattr(gap_loop, "expand_listings", lambda *a, **k: 0)
    with SessionLocal() as db:
        code = gap_pool.dispatch_with_pack(db, actor="t")[1]
        gap_pool.import_return(db, _bad_batch(tmp_path, clean + "a.html"), actor="t")
    admin = logged_in_client(app, create_user((KNOWLEDGE_ADMIN,)))
    other = logged_in_client(app, create_user((CONSULTANT,)))
    try:
        r = admin.get(f"/api/kb/sources/packs/{code}")
        assert r.status_code == 200
        d = r.json()
        assert d["code"] == code and d["urls"] == [clean + "a.html"] and len(d["gap_ids"]) == 1
        assert d["status_label"] == "整包拒收" and d["problems"] >= 1 and d["return_batch"] and d["redispatched"] == ""
        assert admin.get("/api/kb/sources/packs/PK-9999").status_code == 404
        assert other.get(f"/api/kb/sources/packs/{code}").status_code == 403
    finally:
        admin.__exit__(None, None, None)
        other.__exit__(None, None, None)
