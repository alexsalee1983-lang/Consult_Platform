"""六期 #1815（总成 6.5 链路 A 前半段、附录 F.10 AC-gap-03）：下发包登记表与按包号逐行列出。只用虚拟网址与示范来源。

- 导出下发包登记一行：包号 PK-0001、批次（ISO 周）、包含缺口、网址数；下发包本身格式不变（只有 format、tasks）。
- 同一周同一组网址重复导出沿用原包号；没有网址不登记。
- 回传核对通过 → 核对通过（包内还有缺口没回传为采集中，#1977）并记回传批次哈希前缀；核对不过 → 整包拒收、记问题数。
- 缺口与补齐依据层缺口带 package（最近一个包含它的包号）；GET /api/kb/sources/packs 逐行列出，只限知识侧。
"""
import hashlib
import json
import secrets
from pathlib import Path

import pytest
from sqlalchemy import delete, select

from app.core.db import SessionLocal
from app.core.permissions import CONSULTANT, KNOWLEDGE_ADMIN
from app.kb import gap_board, gap_pool
from app.main import app
from app.models import KbDispatchPack, KbGap, KbSource

from .conftest import create_user, logged_in_client

HOST = "https://pk.example.gov"


@pytest.fixture(autouse=True)
def clean():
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
                        host="pk.example.gov", license="公开发布", authority_kind="法律", authority_level=1,
                        status="active", created_by="t"))
        db.add_all([KbGap(gap_key=f"{HOST}/{tag}/a.html", plan="direct", status="open", score=2),
                    KbGap(gap_key=f"{HOST}/{tag}/b.html", plan="direct", status="open", score=1)])
        db.commit()
    yield f"{HOST}/{tag}/"
    wipe()


def _batch(tmp: Path, url: str, *, tamper: bool = False) -> Path:
    b = tmp / secrets.token_hex(3)
    b.mkdir()
    body = b"<html><title>t</title>public text</html>"
    (b / "a.html").write_bytes(b"changed" if tamper else body)
    m = {"files": [{"file": "a.html", "sha256": hashlib.sha256(body).hexdigest(), "url": url}], "failed": []}
    (b / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    return b


def test_dispatch_registers_pack_and_reuses_code(clean):
    with SessionLocal() as db:
        pkg, code = gap_pool.dispatch_with_pack(db, actor="t")
        assert set(pkg) == {"format", "tasks"} and len(pkg["tasks"]) == 2      # 下发包格式不变，包号只在平台登记
        assert code.startswith("PK-") and len(code) == 7
        again = gap_pool.dispatch_with_pack(db, actor="t")[1]
        assert again == code                                                    # 同周同组网址沿用原包号
        rows = gap_pool.packs(db)
        ids = sorted(db.scalars(select(KbGap.id)))
    assert len(rows) == 1
    r = rows[0]
    assert (r["code"], r["gaps"], r["urls"], r["status_label"]) == (code, 2, 2, "已下发")
    assert sorted(r["gap_ids"]) == ids and r["batch"][4:6] == "-W"


def test_empty_dispatch_not_registered():
    with SessionLocal() as db:
        db.execute(delete(KbGap))
        db.commit()
        pkg, code = gap_pool.dispatch_with_pack(db, actor="t")
        assert pkg["tasks"] == [] and code == "" and gap_pool.packs(db) == []


def test_return_settles_pack_passed_or_rejected(clean, tmp_path, monkeypatch):
    from app.kb import gap_loop
    monkeypatch.setattr(gap_loop, "expand_listings", lambda *a, **k: 0)
    with SessionLocal() as db:
        code = gap_pool.dispatch_with_pack(db, actor="t")[1]
        report, _ = gap_pool.import_return(db, _batch(tmp_path, clean + "a.html", tamper=True), actor="t")
        assert not report.ok
        p = gap_pool.packs(db)[0]
        assert (p["code"], p["status_label"]) == (code, "整包拒收") and p["problems"] >= 1 and p["return_batch"]
        # 拒收后重新下发：新包号；这次核对通过
        code2 = gap_pool.dispatch_with_pack(db, actor="t")[1]
        assert code2 != code
        report, _ = gap_pool.import_return(db, _batch(tmp_path, clean + "a.html"), actor="t")
        assert report.ok, report.problems
        top = gap_pool.packs(db)[0]
    # #1977：包内还有 b 没回传 → 采集中（核对通过要等包内缺口都有结果，见 test_pack_states_1977）
    assert (top["code"], top["status_label"], top["problems"]) == (code2, "采集中", 0) and top["return_batch"]


def test_basis_gap_row_carries_package(clean):
    with SessionLocal() as db:
        code = gap_pool.dispatch_with_pack(db, actor="t")[1]
        g = db.scalar(select(KbGap).where(KbGap.gap_key == clean + "a.html"))
        g.plan = "manual"                                         # 回到人手上，“去补”仍能直达它所在的下发包
        db.commit()
        info = {"products": ["SOC"], "chapters": ["SOC:Z-1"], "what": ["条款 A"], "sort": 2.0, "layer": "依据",
                "red": True, "reasons": ["none"], "cells": ["SOC:GOV"], "scopes": [("SOC", "银行", "CN")]}
        rows = gap_board.board(db, recon={g.gap_key: info})["rows"]
    row = next(r for r in rows if r["key"] == clean + "a.html")
    assert row["package"] == code and row["source"].startswith("SR-P")


def test_packs_api_knowledge_side_only(clean):
    with SessionLocal() as db:
        gap_pool.dispatch_with_pack(db, actor="t")
    admin = logged_in_client(app, create_user((KNOWLEDGE_ADMIN,)))
    other = logged_in_client(app, create_user((CONSULTANT,)))
    try:
        r = admin.get("/api/kb/sources/dispatch")
        code = r.headers["x-dispatch-pack"]
        assert r.status_code == 200 and code.startswith("PK-") and code in r.headers["content-disposition"]
        r = admin.get("/api/kb/sources/packs")
        assert r.status_code == 200 and [x["code"] for x in r.json()] == [code]
        assert "urls" in r.json()[0] and isinstance(r.json()[0]["urls"], int)   # 只给网址数，不列网址
        assert other.get("/api/kb/sources/packs").status_code == 403
    finally:
        admin.__exit__(None, None, None)
        other.__exit__(None, None, None)
