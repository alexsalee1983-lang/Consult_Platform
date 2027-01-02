"""#2565（总成 v3.7 附录 H.2、6.1～6.3）：知识全景对照日 delta、健康总览 12 域 × 4 层四态与“先补这几格”、
缺口列表 projects / overdue / blocking、Agent 在补只读行、排序与分页。只用虚拟缺口键与虚拟条目。"""
import secrets
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import delete

from app.core.db import SessionLocal
from app.kb import gap_board, ontology
from app.kb import panorama as pn
from app.kb import reconcile as rc
from app.main import app
from app.models import KbGap

from .conftest import create_user, logged_in_client
from .test_kb_panorama import TODAY, _row

NOW = datetime(2026, 12, 8, 2, tzinfo=timezone.utc)


def test_panorama_delta_against_as_of():
    """对照某日：每格 delta = 现状 − 对照日（按入库时间回看）；不带对照日不给 delta。"""
    onto = ontology.load()
    dom = onto.controls["SOC.ORG.01"].domain_key
    rows = [_row(1), _row(2, "MTD", created=TODAY - timedelta(days=3)), _row(3, created=TODAY - timedelta(days=2))]
    past = pn.aggregate(rows, onto, pn.mappings_doc(), today=TODAY, as_of=TODAY - timedelta(days=5))
    cell = next(d for d in past["domains"] if d["key"] == dom)
    assert cell["cells"]["依据"] == 1 and cell["delta"] == {"依据": 1, "方法": 1, "实践": 0, "样例": 0, "行业参考": 0}
    assert all(set(d["delta"]) == set(pn.LAYERS) for d in past["domains"])
    now = pn.aggregate(rows, onto, pn.mappings_doc(), today=TODAY)
    assert all("delta" not in d for d in now["domains"])


def _seed(tag: str) -> dict:
    k = {n: f"v102-{tag}-{n}" for n in ("confirm", "extract", "manual", "collect", "endorse")}
    with SessionLocal() as db:
        db.execute(delete(KbGap).where(KbGap.status.in_(("open", "closed"))))
        db.add_all([
            KbGap(gap_key=k["confirm"], plan="confirm", status="open", demand=1, need_by=date(2026, 12, 1)),
            KbGap(gap_key=k["extract"], route="extract", assignee="vx_v102", status="open", demand=3,
                  need_by=date(2026, 12, 20)),
            KbGap(gap_key=k["manual"], plan="manual", status="open", demand=0),
            KbGap(gap_key=k["collect"], route="collect", plan="direct", status="open", demand=2),
            KbGap(gap_key=k["endorse"], route="extract", assignee="vx_v102", status="open", demand=1),
        ])
        db.commit()
    base = {"what": ["条款"], "sort": 1.0, "scopes": [("SOC", "银行", "CN")], "products": ["SOC"]}
    recon = {
        k["confirm"]: {**base, "chapters": ["SOC:Z-1"], "layer": "依据", "cells": ["SOC:GOV"], "red": True, "reasons": ["none"]},
        k["extract"]: {**base, "chapters": ["SOC:Z-1", "SOC:Z-2"], "layer": "实践", "cells": ["SOC:IRM"], "red": True,
                       "reasons": ["none"]},
        k["manual"]: {**base, "chapters": ["SOC:Z-3"], "layer": "依据", "cells": ["SOC:GOV"], "sort": 9.0},
        k["collect"]: {**base, "chapters": ["SOC:Z-4"], "layer": "依据", "cells": ["SOC:OPS"]},
        k["endorse"]: {**base, "chapters": ["SOC:Z-5"], "layer": "实践", "cells": ["SOC:IRM"], "reasons": ["untrusted"]},
    }
    return {"keys": k, "recon": recon}


def test_board_rows_impact_fields_order_and_paging():
    s = _seed(secrets.token_hex(3))
    with SessionLocal() as db:
        b = gap_board.board(db, now=NOW, recon=s["recon"])
        p2 = gap_board.board(db, now=NOW, recon=s["recon"], offset=1, limit=1)
        ag = gap_board.board(db, now=NOW, recon=s["recon"], wait="agent")
    rows = b["rows"]
    # 人做（卡在人身上）→ 等投料；同组按 章数 × 项目数 从大到小、再按到期
    assert [r["fix"] for r in rows] == ["来源确认", "萃取题", "手动下载"]
    conf, ext, man = rows
    assert (conf["projects"], conf["overdue"], conf["blocking"]) == (1, True, True)
    assert (ext["projects"], ext["overdue"], ext["blocking"], ext["impact"]) == (3, False, True, 6)
    assert (man["projects"], man["overdue"], man["blocking"]) == (0, False, False)
    assert b["total"] == 3 and b["offset"] == 0
    assert p2["total"] == 3 and [r["fix"] for r in p2["rows"]] == ["萃取题"]
    assert [r["wait_key"] for r in b["pending_rows"]] == ["approve"]
    # Agent 在补（只看）：只读行，wait_key=agent
    assert [r["fix"] for r in ag["rows"]] == ["采集"] and ag["rows"][0]["wait_key"] == "agent"
    assert ag["rows"][0]["readonly"] is True and ag["total"] == 1 and b["counts"]["agent"] == 1
    # 同一排序函数：人做 → 待认可 → 等投料 → Agent
    assert sorted([ag["rows"][0], man, b["pending_rows"][0], conf], key=gap_board.priority) == [
        conf, b["pending_rows"][0], man, ag["rows"][0]]


def test_board_endpoint_paging_and_agent_filter():
    lead = logged_in_client(app, create_user(("project_lead",)))
    body = lead.get("/api/kb/gaps/board", params={"limit": 5, "offset": 0}).json()
    assert {"total", "offset", "limit"} <= set(body)
    assert lead.get("/api/kb/gaps/board", params={"wait": "agent"}).status_code == 200
    assert lead.get("/api/kb/gaps/board", params={"wait": "bogus"}).status_code == 422


def test_focus_cells_same_source_as_board():
    """健康总览“先补这几格”：只列要人做或等投料的，前 5，与缺口列表同一排序；平台在补只计数。"""
    s = _seed(secrets.token_hex(3))
    with SessionLocal() as db:
        f = gap_board.focus(db, s["recon"], product="SOC", industry="银行", region="CN", now=NOW)
        b = gap_board.board(db, now=NOW, recon=s["recon"], product="SOC", industry="银行", region="CN")
    # #2620（H.2）：待认可行也列，按同一 priority 与列表合并同序
    want = sorted([*b["rows"], *b["pending_rows"]], key=gap_board.priority)
    assert [r["gap_id"] for r in f["rows"]] == [r["id"] for r in want][:5]
    assert f["counts"] == {"person": 1, "agent": 1, "feed": 2, "approve": 1}
    appr = next(r for r in f["rows"] if r["wait_key"] == "approve")
    assert appr["endorse_pending"] is True and appr["reason_label"]
    one = f["rows"][0]
    assert set(one) >= {"gap_id", "cell", "layer", "state", "chapters", "projects", "overdue", "blocking", "who",
                        "need_by", "wait_key"}


def test_overview_grid_domain_by_layer():
    with SessionLocal() as db:
        ov = rc.overview(db, product="SOC", industry="银行", region="CN")
    grid = ov["grid"]
    assert ov["grid_layers"] == ["依据", "方法", "实践", "样例"]
    assert [g["domain"] for g in grid] == [d["key"] for d in ov["domains"]] and len(grid) == 12
    for g in grid:
        assert set(g["layers"]) == set(ov["grid_layers"])
        for c in g["layers"].values():
            assert c["status"] in {"writable", "weak", "blocked", "grey"}
            assert set(c.get("reasons", {})) <= set(rc.REASONS)
    assert set(ov["focus"]) == {"rows", "counts"} and len(ov["focus"]["rows"]) <= 5
    assert set(ov["focus"]["counts"]) == {"person", "agent", "feed", "approve"}
