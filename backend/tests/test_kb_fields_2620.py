"""#2620（#2619 普查）：后端补字段、前端不再自己算——知识全景与条目列表。"""
from datetime import date

from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import ontology
from app.kb import panorama as pn
from app.main import app
from app.models import KbItem

from .conftest import create_user, logged_in_client
from .test_kb_panorama import _publish, _row


def _practice(doc_id: str) -> None:
    with SessionLocal() as db:
        item = db.scalar(select(KbItem).where(KbItem.doc_id == doc_id))
        item.knowledge_kind, item.grade = "practice", "candidate"
        db.commit()


def test_panorama_totals_pending_same_as_items_filter():
    doc = _publish("SOC.ORG.01")
    _practice(doc)
    with logged_in_client(app, create_user(("consultant",))) as c:
        t = c.get("/api/kb/panorama").json()["totals"]
        n = c.get("/api/kb/items", params={"status": "pending_approval", "limit": 500}).json()["total"]
        assert isinstance(t["pending"], int) and t["pending"] >= 1
        assert t["pending"] == n                                  # 状态行与条目表“待认可”同一口径


def test_aggregate_pending_only_counted_rows_and_unmapped_ring():
    onto = ontology.load()
    rows = [_row(1), _row(2)]
    out = pn.aggregate(rows, onto, {}, today=date(2026, 12, 7), pending={"KB-000001", "KB-999999"})
    assert out["totals"]["pending"] == 1
    assert "pending" not in pn.aggregate(rows, onto, {}, today=date(2026, 12, 7))["totals"]
    bare = out["coverage"][-1]
    assert bare["key"] == "UNMAPPED" and bare["label"] == "未映射"
    assert bare["controls"] == out["totals"]["controls"] and bare["rate"] == 100   # 空映射 → 全部未映射


def test_items_filter_by_control_and_domain():
    doc = _publish("SOC.ORG.01")
    other = _publish("SOC.ORG.02") if "SOC.ORG.02" in ontology.load().controls else None
    dom = ontology.load().controls["SOC.ORG.01"].domain_key
    with logged_in_client(app, create_user(("consultant",))) as c:
        got = c.get("/api/kb/items", params={"control": "soc.org.01", "limit": 500}).json()
        ids = [i["doc_id"] for i in got["items"]]
        assert doc in ids and got["total"] == len(ids) and other not in ids
        d = c.get("/api/kb/items", params={"domain": dom, "limit": 500}).json()
        assert doc in [i["doc_id"] for i in d["items"]]
        assert c.get("/api/kb/items", params={"domain": "NOPE", "limit": 500}).json()["total"] == 0


def test_health_last_failed_per_component(monkeypatch):
    from fastapi.testclient import TestClient

    from app.api import health as health_api

    monkeypatch.setattr(health_api, "HEALTH_TTL", 0)
    monkeypatch.setattr(health_api, "_last_failed", {})
    state = {"rerank": "down: ReadTimeout"}
    monkeypatch.setattr(health_api, "_probes", lambda: {"database": lambda: "ok", "rerank": lambda: state["rerank"],
                                                        "embedding": lambda: "not enabled"})
    with TestClient(app) as client:
        first = client.get("/api/health").json()
        state["rerank"] = "ok"                                   # 恢复后仍保留最近失败时间
        again = client.get("/api/health").json()
    assert set(first["last_failed"]) == {"rerank"} and first["last_failed"]["rerank"].startswith("20")
    assert again["last_failed"] == first["last_failed"] and "rerank" not in again["reasons"]
    # 原因码与 reason_labels 一份（前端 healthNames.js 按 reason_labels 显示，#2617 对接）
    assert set(health_api.REASON_LABELS) >= {"auth_rejected", "not_enabled", "other"}


def test_audit_status_total_and_last_verify(monkeypatch):
    from app import worker
    from app.core import audit
    from app.models import AuditLog

    monkeypatch.setattr(audit, "verify_chain", lambda db, expect_head=None: audit.VerifyResult(True, 10, 0, 9, "d" * 64))
    worker._verify_audit()
    with logged_in_client(app, create_user(("security_auditor",))) as c:
        s = c.get("/api/audit/status").json()
    with SessionLocal() as db:
        n = db.query(AuditLog).count()
    assert 0 < s["total"] <= n and s["last"]["ok"] is True and s["last"]["at"]


def test_gap_board_onto_count_from_link_pool(monkeypatch):
    from app.kb import gap_board, link_pool

    monkeypatch.setattr(link_pool, "clusters", lambda db: [{"product": "SOC"}, {"product": "IRE"}])
    monkeypatch.setattr(link_pool, "_accepted", lambda db: [("vx_e", {"checkpoint": "SOC.ORG.01.X", "product": "SOC"})])
    with SessionLocal() as db:
        assert gap_board.board(db, recon={})["counts"]["onto"] == 3              # 卡 + 待核对，不再写死 0
        assert gap_board.board(db, recon={}, product="soc")["counts"]["onto"] == 2
        assert gap_board.board(db, recon={}, me=("vx_e", {"IRE"}))["counts"]["onto"] == 1   # 专家只算本专业


def test_intake_wanted_domain_layer_impact():
    from app.kb import intake

    dom = ontology.load()
    want = next(d.name for d in dom.domains if d.key == dom.controls["SOC.ORG.01"].domain_key)
    p = intake.gap_place("slot:SOC:d3-ch5-pit", "方法", 2)
    assert p == {"domain": want, "layer": "实践", "impact": "第 5 章 · 2 个项目"}
    assert "BANK" not in p["impact"]                                   # 不出项目编号
    assert intake.gap_place("slot:SOC:NOPE", "样例", 0) == {"domain": "", "layer": "样例", "impact": ""}


def test_overview_updated_at_reason_counts_and_base_rates():
    from datetime import timedelta

    from app.core.db import utcnow
    from app.kb import health_snapshot, reconcile
    from app.models.kb import KbHealthSnapshot

    with SessionLocal() as db:
        ov = reconcile.overview(db)
        assert ov["updated_at"].startswith(str(utcnow().date())[:4])
        assert set(ov["reason_counts"]) == set(reconcile.REASONS)
        want = {k: 0 for k in reconcile.REASONS}
        for r in ov["grid"]:
            for c in r["layers"].values():
                for k, v in (c.get("reasons") or {}).items():
                    want[k] += v
        assert ov["reason_counts"] == want
        old = utcnow().date() - timedelta(days=reconcile.BASE_DAYS + 1)
        for s in db.scalars(select(KbHealthSnapshot).where(KbHealthSnapshot.snap_date <= old)):
            db.delete(s)
        db.commit()
        assert all(c["domain_rates_base"] is None for c in reconcile.overview(db)["cells"])
        health_snapshot.take(db, day=old, v33={"rules_version": "t", "products": {}, "heat": ov["heat"]}, ontology="t")
        again = reconcile.overview(db)
        assert again["cells"] and all(c["domain_rates_base"] == c["domain_rates"] for c in again["cells"])


def test_gap_board_done_week_split_agent_human():
    """#2620 四数小注：本周补齐拆成 Agent 自动 / 人工，两数之和 = done_week。"""
    from app.core.db import utcnow
    from app.kb import gap_board
    from app.models import KbGap

    now = utcnow()
    with SessionLocal() as db:
        before = gap_board.board(db, recon={})["kpis"]["done_week_split"]
        db.add_all([KbGap(gap_key="t2620:split-a", status="closed", close_reason="published", closed_at=now, opened_at=now,
                          route="collect"),
                    KbGap(gap_key="t2620:split-h", status="closed", close_reason="published", closed_at=now, opened_at=now,
                          route="extract", assignee="vx_e")])
        db.commit()
        k = gap_board.board(db, recon={})["kpis"]
    assert k["done_week_split"] == {"agent": before["agent"] + 1, "human": before["human"] + 1}
    assert sum(k["done_week_split"].values()) == k["done_week"]


def test_page_trend_forecast_line():
    """#2620 预计线由后端外推：接着最后一点、同间隔、封顶 100；点不足 2 个不画。"""
    from app.kb import reconcile

    pts = [{"date": f"2026-12-{d:02d}", "rate": r} for d, r in ((1, 60), (4, 63), (7, 66))]
    assert reconcile._forecast(pts) == [{"date": "2026-12-10", "rate": 69}, {"date": "2026-12-13", "rate": 72}]
    assert reconcile._forecast(pts[:1]) == []
    assert all(p["rate"] == 100 for p in reconcile._forecast([{"date": "2026-12-01", "rate": 90},
                                                              {"date": "2026-12-02", "rate": 99}]))


def test_domain_detail_layers_dedup_items():
    onto = ontology.load()
    dom = onto.controls["SOC.ORG.01"].domain_key
    two = [c for c, x in onto.controls.items() if x.domain_key == dom][:2]
    rows = [_row(1, controls=tuple(two)), _row(2, doc_type="METHOD", controls=(two[0],))]
    d = pn.domain_detail(rows, onto, {}, dom, citations={})
    per_ctl = sum(x["cells"]["依据"] for x in d["controls"])
    assert d["layers"]["依据"] == 1 <= per_ctl                   # 一条挂两个控制项只计一次
    assert sum(d["layers"].values()) == d["items"] == 2


def test_layer_states_same_chapter_rule():
    from app.kb import reconcile

    slots = [{"checkpoint": "SOC.ORG.01.1", "state": "ok", "required": True, "layer": "方法"},
             {"checkpoint": "SOC.ORG.01.2", "state": "missing", "required": False, "layer": "依据"},
             {"checkpoint": "SOC.ORG.02.1", "state": "weak", "required": False, "layer": "实践"},
             {"checkpoint": "SOC.XXX.09.1", "state": "missing", "required": True, "layer": "方法"}]
    assert reconcile.layer_states(slots, ["SOC.ORG.01", "SOC.ORG.02"]) == {"方法": "可写", "依据": "不能写", "实践": "勉强"}


def test_api_domain_state_counts_by_control():
    _publish("SOC.ORG.01")
    dom = ontology.load().controls["SOC.ORG.01"].domain_key
    with logged_in_client(app, create_user(("consultant",))) as c:
        d = c.get(f"/api/kb/panorama/domains/{dom}", params={"view": "product", "product": "SOC"}).json()
        sc = d["state_counts"]
        assert sum(sc.values()) == len(d["controls"])
        assert sc["可写"] == sum(x["state"] == "可写" for x in d["controls"])
        assert set(d["layers"]) == set(pn.LAYERS) and set(d["layer_states"].values()) <= {"可写", "勉强", "不能写"}
        assert d["layer_states"]                                  # SOC 有落在本域的新格式槽位


def test_product_catalog_endpoint_same_as_panorama_options():
    with logged_in_client(app, create_user(("consultant",))) as c:
        got = c.get("/api/kb/products").json()["products"]
        opts = c.get("/api/kb/panorama", params={"view": "ontology"}).json()["options"]["products"]
        assert [(p["code"], p["name"]) for p in got] == [(p["code"], p["name"]) for p in opts]
        assert all({"status", "view_kind"} <= set(p) for p in got)


def test_question_slot_candidate_list_detail():
    import uuid

    from app.services import owner_gate

    from .test_kb_product_page import _cps, _get

    cp = _cps()[0]
    with SessionLocal() as db:
        v, _ = owner_gate.propose_template(db, "test", uuid.uuid4().hex[:16], {
            "target": "SOC", "trigger": "项目里改过", "kind": "改选项", "draft": "虚拟草稿", "basis": [cp], "agent": ""})
        db.commit()
        vid = v.id
    _, body = _get(("knowledge_admin",))
    slot = next(s for s in body["tabs"]["questions"] if s["checkpoint"] == cp)
    assert slot["candidates"] == len(slot["candidate_list"]) or len(slot["candidate_list"]) == 5
    hit = next(x for x in slot["candidate_list"] if x["approval"] == vid)
    assert hit == {"approval": vid, "trigger": "项目里改过", "kind": "改选项"}   # 不带草稿正文
    _, other = _get(("consultant",))
    assert all("candidate_list" not in s for s in other["tabs"]["questions"])


def test_notifications_week7_by_beijing_day_and_layer():
    from datetime import UTC, datetime

    from app.project import my_tasks as mt
    from app.project import notifications as nt

    def card(layer: str, at: datetime) -> mt.Task:
        return mt.Task(kind="x", ref_id=1, title="虚拟", link="", layer=layer, created_ts=at.timestamp())

    tasks = [card("today", datetime(2027, 1, 2, 17, 0, tzinfo=UTC)),    # 北京 01-03 01:00 → 最后一天
             card("week", datetime(2027, 1, 2, 1, 0, tzinfo=UTC)),      # 北京 01-02
             card("today", datetime(2026, 12, 20, tzinfo=UTC)),         # 窗外
             mt.Task(kind="x", ref_id=2, title="无时间", link="", layer="today")]
    w = nt.week7(tasks, today=date(2027, 1, 3))
    assert w["days"][0] == "12-28" and w["days"][-1] == "01-03"
    assert w["action"] == [0, 0, 0, 0, 0, 0, 1] and w["progress"] == [0, 0, 0, 0, 0, 1, 0]


def test_api_notifications_has_week():
    with logged_in_client(app, create_user(("consultant",))) as c:
        w = c.get("/api/notifications").json()["week"]
        assert len(w["days"]) == len(w["action"]) == len(w["progress"]) == 7
