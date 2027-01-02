"""六期 A138（#990）：缺口与补齐页取数——顶部四数、流向去向、卡在人身上清单的排序与解锁说明、按格 / 产品筛选、
专家“与我相关”。只用虚拟缺口键（不含客户信息）。"""
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete

from app.core.db import SessionLocal
from app.kb import gap_board
from app.main import app
from app.models import KbGap

from .conftest import create_user, logged_in_client

NOW = datetime(2026, 12, 8, 2, tzinfo=timezone.utc)


def _seed(tag: str) -> dict[str, dict]:
    k = {n: f"a138-{tag}-{n}" for n in ("confirm", "manual", "extract", "collect", "uploaded", "done", "old", "drop")}
    with SessionLocal() as db:
        db.execute(delete(KbGap).where(KbGap.status.in_(("open", "closed"))))   # 只看本测试的缺口（其他用例留下的已关闭缺口也会进本周计数）
        db.add_all([
            KbGap(gap_key=k["confirm"], plan="confirm", status="open", opened_at=NOW - timedelta(days=5)),
            KbGap(gap_key=k["manual"], plan="manual", status="open", opened_at=NOW - timedelta(days=2)),
            KbGap(gap_key=k["extract"], route="extract", assignee="vx_a138", status="open",
                  routed_at=NOW - timedelta(days=9), opened_at=NOW - timedelta(days=12)),
            KbGap(gap_key=k["collect"], route="collect", plan="direct", status="open"),
            KbGap(gap_key=k["uploaded"], plan="uploaded", status="open"),
            KbGap(gap_key=k["done"], status="closed", close_reason="published",
                  opened_at=NOW - timedelta(days=6), closed_at=NOW - timedelta(days=2)),
            KbGap(gap_key=k["old"], status="closed", close_reason="collected",
                  opened_at=NOW - timedelta(days=20), closed_at=NOW - timedelta(days=10)),
            KbGap(gap_key=k["drop"], status="closed", close_reason="dropped",
                  opened_at=NOW - timedelta(days=3), closed_at=NOW - timedelta(days=1)),
        ])
        db.commit()
    recon = {
        k["confirm"]: {"products": ["SOC"], "chapters": ["SOC:Z-1", "SOC:Z-2"], "what": ["条款 A"], "sort": 2.0,
                       "layer": "依据", "cells": ["SOC:GOV"], "scopes": [("SOC", "银行", "CN")]},
        k["extract"]: {"products": ["SOC"], "chapters": ["SOC:Z-1"], "what": ["SOC.IR.03.01"], "sort": 6.0,
                       "layer": "实践", "cells": ["SOC:IRM"], "scopes": [("SOC", "银行", "CN")]},
        k["manual"]: {"products": ["IRE"], "chapters": ["IRE:Y-1"], "what": ["条款 B"], "sort": 1.0,
                      "layer": "依据", "cells": ["IRE:GOV"], "scopes": [("IRE", "电力", "CN")]},
    }
    return {"keys": k, "recon": recon}


def test_kpis_flow_and_rows():
    s = _seed(secrets.token_hex(3))
    with SessionLocal() as db:
        b = gap_board.board(db, now=NOW, recon=s["recon"])
    assert b["kpis"]["open"] == 5 and b["kpis"]["human"] == 3
    assert b["kpis"]["done_week"] == 1                         # 不做 / 重复不算补齐；10 天前的不算本周
    assert b["kpis"]["avg_days"] == round((4 + 10) / 2, 1)     # 近 30 天补齐的平均
    # #2455 v10 KPI 附注“本周 -N”：近 7 天新开 6（含后来关掉的 2）− 近 7 天关闭 2（含不做）= 净增 4
    assert b["kpis"]["week_delta"] == 4
    f = b["flow"]
    assert (f["pool"], f["agent"], f["collecting"], f["human"], f["review"]) == (5, 1, 1, 3, 1)
    rows = b["rows"]
    # #2565：人做（卡在人身上）→ 等投料，同组按影响、到期、排序值（紧迫度 ÷ 工时）
    assert [r["fix"] for r in rows] == ["来源确认", "萃取题", "手动下载"]
    ext = rows[1]
    assert ext["who"] == "vx_a138" and ext["waited_days"] == 9 and ext["cell"] == "SOC:IRM"
    assert ext["remaining"] == 1 and ext["chapters"] == 1        # SOC:Z-1 还有来源确认那项没补
    assert rows[2]["remaining"] == 0 and rows[2]["chapters"] == 1   # 补完即解锁 1 章
    assert rows[0]["who"] == "知识管理员"


def test_filters_cell_product_and_mine():
    s = _seed(secrets.token_hex(3))
    with SessionLocal() as db:
        cell = gap_board.board(db, now=NOW, cell="soc:GOV", recon=s["recon"])
        prod = gap_board.board(db, now=NOW, product="ire", recon=s["recon"])
        reg = gap_board.board(db, now=NOW, industry="电力", region="中国大陆", recon=s["recon"])
        mine = gap_board.board(db, now=NOW, mine=("vx_a138", None), recon=s["recon"])
        mine_p = gap_board.board(db, now=NOW, mine=("someone", {"IRE"}), recon=s["recon"])
    assert cell["kpis"]["open"] == 1 and [r["fix"] for r in cell["rows"]] == ["来源确认"]   # 只显示该格
    assert cell["filter"]["cell"] == "SOC:GOV"
    assert prod["kpis"]["open"] == 1 and prod["rows"][0]["cell"] == "IRE:GOV"
    assert reg["kpis"]["open"] == 1
    assert [r["who"] for r in mine["rows"]] == ["vx_a138"] and mine["kpis"]["human"] == 3   # 四数不随“与我相关”变
    assert [r["cell"] for r in mine_p["rows"]] == ["IRE:GOV"]


def test_row_fields_and_chip_counts_2040():
    """#2040：每行 state / how / origin_label / wait，顶层 counts 六个芯片数（与我相关不随 mine 筛选变）。"""
    from sqlalchemy import select
    s = _seed(secrets.token_hex(3))
    k = s["keys"]
    s["recon"][k["confirm"]].update(red=True, reasons=["none"])
    with SessionLocal() as db:
        g = db.scalar(select(KbGap).where(KbGap.gap_key == k["confirm"]))
        g.kinds = {"business": 1, "usage": 3}
        db.commit()
        b = gap_board.board(db, now=NOW, recon=s["recon"], me=("vx_a138", None))
        m = gap_board.board(db, now=NOW, recon=s["recon"], mine=("vx_a138", None))
    rows = {r["fix"]: r for r in b["rows"]}
    c = rows["来源确认"]
    assert c["state"] == "不能写" and c["origin_label"] == "使用信号"
    assert c["how"] == "对账：没有 · 使用信号 3 次 · 业务需求 1 次"
    assert c["wait"] == "卡在人身上" and rows["萃取题"]["wait"] == "等投料" and rows["手动下载"]["wait_key"] == "feed"
    assert rows["萃取题"]["state"] == "勉强" and rows["萃取题"]["how"] == ""
    assert b["counts"] == {"mine": 1, "all": 3, "person": 3, "approve": 0, "onto": 0, "feed": 2, "agent": 1}
    assert m["counts"] == b["counts"] and len(m["rows"]) == 1


def test_board_endpoint_roles():
    lead = logged_in_client(app, create_user(("project_lead",)))
    assert lead.get("/api/kb/gaps/board").status_code == 200
    body = lead.get("/api/kb/gaps/board?cell=SOC:GOV").json()
    assert set(body) >= {"kpis", "flow", "rows", "trend", "filter", "counts"}
    expert = logged_in_client(app, create_user(("knowledge_expert",)))
    assert expert.get("/api/kb/gaps/board?mine=1").json()["filter"]["mine"] is True
    for roles in (("consultant",),):
        c = logged_in_client(app, create_user(roles))
        assert c.get("/api/kb/gaps/board").status_code == 403
    assert lead.get("/api/kb/gaps/board?cell=bad cell").status_code == 422


def test_pool_task_cards_open_single_card_page():
    from app.kb import link_pool  # A156 单卡处理页优先；缺口与补齐页按 ?kind=pool / onto 筛选列出同一批
    assert link_pool.LINK == "/kb/card/pool?ref={ref}"


def test_flow_links_source_to_wait():
    """issue 2617（v10.2 缺口与补齐“流向”桑基图）：flow.links 按 来源 → 卡在哪 计数，所有未补缺口各计一次；
    平台在补与审核中都记“agent”，没有触发信号的来源记“其他”。"""
    s = _seed(secrets.token_hex(3))
    with SessionLocal() as db:
        db.query(KbGap).filter(KbGap.gap_key == s["keys"]["extract"]).update({"kinds": {"draft": 2}})
        db.commit()
        b = gap_board.board(db, now=NOW, recon=s["recon"])
        agent_only = gap_board.board(db, now=NOW, wait="agent", recon=s["recon"])
    links = b["flow"]["links"]
    assert sum(x["n"] for x in links) == b["flow"]["pool"] == 5
    assert {x["to"] for x in links} <= {"agent", "feed", "person", "approve"}
    assert sum(x["n"] for x in links if x["to"] == "agent") == 2          # 采集 1 + 审核中 1
    assert sum(x["n"] for x in links if x["from"] == "其他") == 4
    ext = next(r for r in b["rows"] if r["fix"] == "萃取题")
    assert [x for x in links if x["from"] != "其他"] == [{"from": "写稿缺槽", "to": ext["wait_key"], "n": 1}]
    assert agent_only["flow"]["links"] == links                           # 切“Agent 在补”不改流向
