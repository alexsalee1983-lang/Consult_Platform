"""六期 #1790（总成附录 F.10 示范三）：缺口与补齐 AC-gap-02 / 03 / 04。只用虚拟缺口键与示范来源（不含客户信息）。

- AC-gap-02：同一缺口在缺口与补齐、项目全景准备度卡（kb_precheck）的状态与原因同一处取（reconcile.gap_status），说法一致。
- AC-gap-03：依据层缺口带所在正式来源编号（来源与采集那一行）与是否已排进本周下发包。
- AC-gap-04：待认可的公司做法单列“待认可（后补清单，不阻塞）”，不计卡在人身上。
"""
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete

from app.core.db import SessionLocal
from app.kb import gap_board, reconcile
from app.models import KbGap, KbSource
from app.project import kb_precheck

NOW = datetime(2026, 12, 20, 2, tzinfo=timezone.utc)
HOST = "https://law.example.gov"


def _recon(layer: str, red: bool, reasons: list[str]) -> dict:
    return {"products": ["SOC"], "chapters": ["SOC:Z-1"], "what": ["条款 A"], "sort": 2.0, "layer": layer,
            "red": red, "reasons": reasons, "cells": ["SOC:GOV"], "scopes": [("SOC", "银行", "CN")]}


def test_ac_gap_02_status_reason_same_on_board_and_readiness():
    k = f"ac1790-{secrets.token_hex(3)}-stale"
    with SessionLocal() as db:
        db.execute(delete(KbGap).where(KbGap.status.in_(("open", "closed"))))
        db.add(KbGap(gap_key=k, plan="confirm", status="open", opened_at=NOW - timedelta(days=1)))
        db.commit()
        info = _recon("依据", True, ["stale"])
        row = gap_board.board(db, now=NOW, recon={k: info})["rows"][0]
        pre = kb_precheck._gap_rows(db, [{"key": k, **info}], "pre-x")[0]
    assert (row["status_label"], row["reason_label"]) == ("不能写", "过时")
    assert {f: pre[f] for f in ("status", "status_label", "reasons", "reason_label")} == \
        {f: row[f] for f in ("status", "status_label", "reasons", "reason_label")}
    assert reconcile.gap_status(None)["status"] == ""          # 对不上对账的不编状态


# AC-kact-10
def test_ac_gap_03_basis_gap_points_to_source_row():
    tag = secrets.token_hex(3)
    url = f"{HOST}/{tag}/"
    k = f"ac1790-{tag}-basis"
    with SessionLocal() as db:
        db.execute(delete(KbGap).where(KbGap.status.in_(("open", "closed"))))
        db.add(KbSource(code=f"SR-{tag[:4].upper()}", name="示范部法规库（虚拟）", url=url, host="law.example.gov",
                        license="公开发布", authority_kind="法律", authority_level=1, status="active", created_by="t"))
        db.add(KbGap(gap_key=k, plan="manual", source_url=f"{url}doc/1.html", status="open"))
        db.add(KbGap(gap_key=k + "-x", route="extract", assignee="vx_a", status="open"))
        db.commit()
        rows = gap_board.board(db, now=NOW, recon={k: _recon("依据", False, ["none"]),
                                                   k + "-x": _recon("实践", True, ["none"])})["rows"]
    basis = next(r for r in rows if r["layer"] == "依据")
    assert basis["source"] == f"SR-{tag[:4].upper()}" and basis["in_package"] is False
    assert "source" not in next(r for r in rows if r["layer"] == "实践")     # 只依据层走来源与采集


def test_ac_gap_04_pending_endorse_listed_apart_not_blocking():
    t = secrets.token_hex(3)
    k1, k2 = f"ac1790-{t}-pend", f"ac1790-{t}-block"
    with SessionLocal() as db:
        db.execute(delete(KbGap).where(KbGap.status.in_(("open", "closed"))))
        db.add_all([KbGap(gap_key=k1, route="extract", assignee="vx_a", status="open"),
                    KbGap(gap_key=k2, route="extract", assignee="vx_b", status="open")])
        db.commit()
        b = gap_board.board(db, now=NOW, recon={k1: _recon("实践", False, ["untrusted"]),
                                                k2: _recon("实践", True, ["none"])})
    assert [r["key"] for r in b["pending_rows"]] == [k1] and b["pending_rows"][0]["reason_label"] == "不可信"
    assert [r["key"] for r in b["rows"]] == [k2]
    assert b["kpis"]["human"] == 1 and b["kpis"]["pending"] == 1 and b["flow"]["human"] == 1
