"""六期 A141 知识全景（docs/知识中心整体架构.md 第三屏，示意 53）：12 统一域 × 4 知识层聚合、对照某日、产品视图、
反查、映射覆盖、下钻到条目标题；未挂载数只给负责人、专家、管理员（顾问不返回该字段）。只用虚拟数据。"""
import secrets
from datetime import date, timedelta

from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import ontology
from app.kb import panorama as pn
from app.kb import review as rv
from app.kb.items import ItemMeta, VersionContent
from app.main import app
from app.models import User

from .conftest import create_user, logged_in_client

TODAY = date(2026, 12, 7)


def _row(i: int, doc_type: str = "SRC", controls: tuple[str, ...] = ("SOC.ORG.01",), kind: str = "",
         created: date = TODAY - timedelta(days=100), **kw) -> pn.Row:
    base = {"doc_id": f"KB-{i:06d}", "title": f"虚拟条目 {i}", "doc_type": doc_type, "kind": kind, "controls": controls,
            "industries": ("通用",), "jurisdiction": "CN", "created": created, "level": "S1", "version": 1,
            "review_date": None, "restricted": False, "visible_roles": ("consultant",)}
    return pn.Row(**{**base, **kw})


def test_layer_of_four_layers():
    assert pn.layer_of("SRC", "") == "依据"
    assert pn.layer_of("REF", "") == "依据"
    assert pn.layer_of("MTD", "") == "方法"
    assert pn.layer_of("TPL", "practice") == "实践"      # 公司做法按知识类型归实践
    assert pn.layer_of("CAS", "") == "实践"
    assert pn.layer_of("REF", "industry") == "行业参考"
    assert pn.LAYERS == ("依据", "方法", "实践", "样例", "行业参考")   # O7 四层 + 行业参考


def test_aggregate_domains_layers_unmounted_new_and_as_of():
    onto = ontology.load()
    dom = onto.controls["SOC.ORG.01"].domain_key
    rows = [_row(1), _row(2, "MTD"), _row(3, "CAS", created=TODAY - timedelta(days=3)),
            _row(4, "REF", kind="industry", level="S4"),
            _row(5, controls=()),                                   # 未挂载
            _row(6, controls=("NOPE.X.01",)),                       # 挂了本体里没有的编号，也算未挂载
            _row(7, created=TODAY - timedelta(days=10))]
    out = pn.aggregate(rows, onto, pn.mappings_doc(), today=TODAY)
    assert [d["key"] for d in out["domains"]] == [d.key for d in onto.domains] and len(out["domains"]) == 12
    cell = next(d for d in out["domains"] if d["key"] == dom)
    assert cell["cells"] == {"依据": 2, "方法": 1, "实践": 1, "样例": 0, "行业参考": 1}
    assert cell["new_30d"] == 2
    assert cell["controls"] == sum(1 for c in onto.controls.values() if c.domain_key == dom)
    assert cell["checkpoints"] == sum(len(c.checkpoints) for c in onto.controls.values() if c.domain_key == dom)
    t = out["totals"]
    assert t["items"] == 7 and t["unmounted"] == 2 and t["mounted_rate"] == round(5 * 100 / 7)
    assert t["new_30d"] == 2 and t["controls"] == len(onto.controls)
    assert sum(t["levels"].values()) == 100
    assert {c["key"] for c in out["coverage"]} == {"MLPS", "REG", "ISO", "CSF", "UNMAPPED"}   # #2620 加“未映射”
    assert all(0 <= c["rate"] <= 100 for c in out["coverage"])
    assert out["growth"][-1] == {"date": TODAY.isoformat(), "n": 7} and len(out["growth"]) >= 13
    assert out["growth"][0]["n"] == 5                               # 90 天前已有 5 条
    assert {x["label"]: x["n"] for x in out["types"]}["行业参考要点"] == 1

    # 对照某日：只算那天及以前入库的
    past = pn.aggregate(rows, onto, pn.mappings_doc(), today=TODAY, as_of=TODAY - timedelta(days=5))
    assert past["totals"]["items"] == 6 and past["as_of"] == (TODAY - timedelta(days=5)).isoformat()


def test_aggregate_product_view_only_selected_controls():
    onto = ontology.load()
    rows = [_row(1), _row(2, controls=("IRE.DET.01",))] if "IRE.DET.01" in onto.controls else [_row(1)]
    sel = {"SOC.ORG.01"}
    out = pn.aggregate(rows, onto, pn.mappings_doc(), today=TODAY, in_view=sel)
    assert out["totals"]["items"] == 1 and out["totals"]["controls"] == 1
    assert sum(d["in_view"] for d in out["domains"]) == 1


def test_filter_rows_industry_region():
    rows = [_row(1, industries=("银行",)), _row(2, industries=("电力",)), _row(3), _row(4, jurisdiction="HK")]
    assert [r.doc_id for r in pn.filter_rows(rows, industry="银行")] == ["KB-000001", "KB-000003", "KB-000004"]
    assert [r.doc_id for r in pn.filter_rows(rows, region="HK")] == ["KB-000004"]


def _publish(control: str) -> str:
    names = [create_user(r)[0] for r in (("knowledge_expert",), ("knowledge_expert",), ("knowledge_admin",))]
    with SessionLocal() as db:
        expert, expert2, admin = [db.scalar(select(User).where(User.username == n)) for n in names]
        v = rv.new_item(db, expert, ItemMeta(layer="L4", domain="OPS", product="GEN", doc_type="REF", stage="通用",
                                             capabilities=["运营"], visible_roles=["consultant"], control_ids=[control]),
                        VersionContent(title=f"全景测试 {secrets.token_hex(4)}", body="## 全景样例\n\n虚拟正文。",
                                       source_type="public", source_detail="公开资料", ref_document="全景测试标准",
                                       ref_version="2019", ref_status="current"))
        rv.submit(db, expert, v)
        rv.review(db, expert2, v, "content", "approve")
        rv.review(db, admin, v, "compliance", "approve")
        db.refresh(v)
        return v.item.doc_id


def test_api_roles_unmounted_drill_and_find():
    doc = _publish("SOC.ORG.01")
    dom = ontology.load().controls["SOC.ORG.01"].domain_key
    with logged_in_client(app, create_user(("consultant",))) as c:
        r = c.get("/api/kb/panorama")
        assert r.status_code == 200
        body = r.json()
        assert "unmounted" not in body["totals"]                   # 顾问不返回未挂载数
        assert len(body["domains"]) == 12 and body["view"] == "ontology"
        d = c.get(f"/api/kb/panorama/domains/{dom}").json()
        row = next(x for x in d["controls"] if x["id"] == "SOC.ORG.01")
        assert row["cells"]["依据"] >= 1 and "citations" in row and "SOC" in row["products"]
        ctl = c.get("/api/kb/panorama/controls/SOC.ORG.01").json()
        hit = next(x for x in ctl["items"] if x["doc_id"] == doc)
        assert hit["layer"] == "依据" and hit["title"].startswith("全景测试") and "body" not in hit
        assert ctl["checkpoints"] and all("objective" in x for x in ctl["checkpoints"])
        assert any(h["control"] == "SOC.ORG.01" for h in c.get("/api/kb/panorama/find", params={"q": doc}).json()["hits"])
        assert any(h["control"] == "SOC.ORG.01" for h in c.get("/api/kb/panorama/find", params={"q": "SOC.ORG.01"}).json()["hits"])
        assert c.get("/api/kb/panorama/domains/NOPE").status_code == 404
        assert c.get("/api/kb/panorama/controls/NOPE.X.01").status_code == 404
        assert c.get("/api/kb/panorama", params={"view": "product", "product": "NOPE"}).status_code == 404
        p = c.get("/api/kb/panorama", params={"view": "product", "product": "SOC"}).json()
        assert p["product"] == "SOC" and 0 < p["totals"]["controls"] < body["totals"]["controls"]
        old = c.get("/api/kb/panorama", params={"as_of": "2020-01-01"}).json()
        assert old["as_of"] == "2020-01-01" and old["totals"]["items"] <= body["totals"]["items"]
    for role in ("project_lead", "knowledge_expert", "knowledge_admin"):
        with logged_in_client(app, create_user((role,))) as c:
            assert isinstance(c.get("/api/kb/panorama").json()["totals"]["unmounted"], int), role


def test_api_requires_login():
    from fastapi.testclient import TestClient

    with TestClient(app) as c:
        assert c.get("/api/kb/panorama").status_code == 401


def test_reuse_top_cited_last_date_zero_and_restricted():
    """K3（#1228）：引用 · 复用表——按引用次数取前几条，带最后引用日；零引用另计数；受限条目对顾问不列标题。"""
    from datetime import UTC, datetime

    from app.kb.cite_archive import Cite

    rows = [_row(1), _row(2), _row(3), _row(4, restricted=True, visible_roles=())]
    cites = {"KB-000001": Cite(3, datetime(2026, 12, 1, tzinfo=UTC)), "KB-000002": Cite(7, datetime(2026, 12, 5, tzinfo=UTC)),
             "KB-000004": Cite(9, None)}
    out = pn.reuse(rows, cites, knowledge=False)
    assert [x["doc_id"] for x in out["top"]] == ["KB-000002", "KB-000001"]      # 受限条目顾问看不到
    assert out["top"][0] == {"doc_id": "KB-000002", "title": "虚拟条目 2", "citations": 7, "last_cited": "2026-12-05"}
    assert out["zero"] == 1                                                     # KB-000003
    k = pn.reuse(rows, cites, knowledge=True, limit=1)
    assert [x["doc_id"] for x in k["top"]] == ["KB-000004"] and k["top"][0]["last_cited"] is None


def test_api_panorama_has_reuse():
    with logged_in_client(app, create_user(("consultant",))) as c:
        body = c.get("/api/kb/panorama").json()
    assert set(body["reuse"]) == {"top", "zero", "cited_30d", "reuse_rate", "top10_share"} and isinstance(body["reuse"]["zero"], int)


def test_reuse_three_numbers_cited_30d_rate_top10():
    """#2005（60-v10 知识全景“引用与复用”）：近 30 天有效引用次数、复用率（被引用过的条目占比）、集中度（前 10% 条目占引用比例）。"""
    from datetime import UTC, datetime

    from app.kb.cite_archive import Cite

    now = datetime(2026, 12, 20, tzinfo=UTC)
    rows = [_row(i) for i in range(1, 21)] + [_row(99, restricted=True, visible_roles=())]
    old, new = datetime(2026, 10, 1, tzinfo=UTC), datetime(2026, 12, 10, tzinfo=UTC)
    cites = {"KB-000001": Cite(10, new, [new] * 4 + [old] * 6), "KB-000002": Cite(6, new, [new] * 6),
             "KB-000003": Cite(4, old, [old] * 4), "KB-000099": Cite(50, new, [new] * 50)}
    out = pn.reuse(rows, cites, knowledge=False, now=now)
    assert out["cited_30d"] == 10                 # 4 + 6；受限条目顾问不计
    assert out["reuse_rate"] == 15                # 3 / 20
    assert out["top10_share"] == 80               # 前 2 条（20 × 10%）16 / 20
    empty = pn.reuse([_row(1)], {}, knowledge=False, now=now)
    assert empty["cited_30d"] == 0 and empty["reuse_rate"] == 0 and empty["top10_share"] is None


def test_api_panorama_reuse_has_three_numbers_and_domain_control_state():
    _publish("SOC.ORG.01")
    dom = ontology.load().controls["SOC.ORG.01"].domain_key
    with logged_in_client(app, create_user(("consultant",))) as c:
        body = c.get("/api/kb/panorama").json()
        assert {"cited_30d", "reuse_rate", "top10_share"} <= set(body["reuse"])
        d = c.get(f"/api/kb/panorama/domains/{dom}").json()
        assert all("state" in x for x in d["controls"])
        assert {x["state"] for x in d["controls"]} <= {"可写", "勉强", "不能写", None}
        p = c.get(f"/api/kb/panorama/domains/{dom}", params={"view": "product", "product": "SOC"}).json()
        assert any(x["state"] for x in p["controls"])         # SOC 产品配置有落在本域的新格式槽位


def test_control_states_same_chapter_rule():
    """控制项状态 = 落在该控制项检查点上的槽位按健康总览章节规则判（缺且必填/依据 → 不能写；有非可用 → 勉强；全可用 → 可写）。"""
    from app.kb import reconcile

    slots = [{"checkpoint": "SOC.ORG.01.1", "state": "ok", "required": True, "layer": "方法"},
             {"checkpoint": "SOC.ORG.01.2", "state": "weak", "required": False, "layer": "实践"},
             {"checkpoint": "SOC.ORG.02.1", "state": "missing", "required": False, "layer": "依据"},
             {"checkpoint": "SOC.ORG.03.1", "state": "ok", "required": True, "layer": "依据"}]
    assert reconcile.states_by_control(slots) == {"SOC.ORG.01": "勉强", "SOC.ORG.02": "不能写", "SOC.ORG.03": "可写"}
