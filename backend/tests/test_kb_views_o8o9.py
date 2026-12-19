"""六期 O8、O9（#1665，总成 v3.5 6.9 第 3、4 条）：健康总览、知识全景按产品所选视角（能力）展开；条目关系检索与展示。
只用合成条目与虚拟数据。"""
import secrets

from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import ontology
from app.kb import panorama as pn
from app.kb import reconcile as rc
from app.kb import review as rv
from app.kb.items import ItemMeta, VersionContent
from app.main import app
from app.models import KbItem, KbItemRelation, User

from .conftest import create_user, logged_in_client
from .test_kb_panorama import _row


def _slot(cp: str, state: str, ch: str, reasons: tuple[str, ...] = ()) -> dict:
    return {"checkpoint": cp, "state": state, "layer": "方法", "required": False, "chapter": ch, "reasons": list(reasons)}


def test_capability_cells_project_same_slots():
    """O8：同一份槽位按能力项分组；一个控制项挂两个能力项时两边都算（视角是投影），没有落到的能力项为灰。"""
    onto = ontology.load()
    nodes = [n for n in onto.capabilities.values() if any(m.control == "SOC.MET.01" for m in n.mounts)]
    assert nodes
    run = {"chapter_list": [{"slots": [_slot("SOC.MET.01.a", "ok", "3.1"), _slot("SOC.MET.01.b", "weak", "3.2", ("stale",))]}]}
    cells = {c["key"]: c for c in rc.capability_cells(run, onto)}
    assert set(cells) == set(onto.capabilities)
    c = cells[nodes[0].id]
    assert (c["ok"], c["weak"], c["missing"]) == (1, 1, 0) and c["status"] == "weak"
    assert c["chapters"] == {"writable": 1, "weak": 1, "blocked": 0} and c["reasons"] == {"stale": 1}
    assert rc._chapter_counts(c)["writable"] == 1
    other = next(k for k, n in onto.capabilities.items() if all(m.control != "SOC.MET.01" for m in n.mounts))
    assert cells[other]["status"] == "grey" and rc._chapter_counts(cells[other]) == {"undefined": 1}


def test_overview_views_for_capability_products():
    """SOC、IRE 产品视图选能力视角：overview.views 出能力项行，格子形状同 cells.domains；行头标所选视角。"""
    with SessionLocal() as db:
        ov = rc.overview(db, product="SOC", industry="银行", region="CN")
    assert ov["cells"][0]["view_kind"] == "能力"
    v = ov["views"][0]
    assert v["product"] == "SOC" and v["view_kind"] == "能力"
    assert {n["key"] for n in v["nodes"]} == set(ontology.load().capabilities)
    assert all({"name", "ref", "counts"} <= set(n) for n in v["nodes"])


def test_panorama_capabilities_count_item_once():
    onto = ontology.load()
    node = next(n for n in onto.capabilities.values() if len(n.mounts) >= 2)
    a, b = node.mounts[0].control, node.mounts[1].control
    rows = [_row(1, controls=(a, b)), _row(2, doc_type="TPL", controls=(a,)), _row(3, controls=("NOPE.X.01",))]
    caps = {c["key"]: c for c in pn.capabilities(rows, onto, {a, b})}
    assert caps[node.id]["items"] == 2 and caps[node.id]["cells"]["依据"] == 1
    assert caps[node.id]["controls"] == sorted({a, b})
    assert all(set(c["controls"]) <= {a, b} for c in caps.values())          # 只出本视图挂到的能力项


def _publish(control: str) -> str:
    names = [create_user(r)[0] for r in (("knowledge_expert",), ("knowledge_expert",), ("knowledge_admin",))]
    with SessionLocal() as db:
        expert, expert2, admin = [db.scalar(select(User).where(User.username == n)) for n in names]
        v = rv.new_item(db, expert, ItemMeta(layer="L4", domain="OPS", product="GEN", doc_type="REF", stage="通用",
                                             capabilities=["运营"], visible_roles=["consultant"], control_ids=[control]),
                        VersionContent(title=f"关系测试 {secrets.token_hex(4)}", body="## 样例\n\n虚拟正文。",
                                       source_type="public", source_detail="公开资料", ref_document="虚拟标准",
                                       ref_version="2019", ref_status="current"))
        rv.submit(db, expert, v)
        rv.review(db, expert2, v, "content", "approve")
        rv.review(db, admin, v, "compliance", "approve")
        db.refresh(v)
        return v.item.doc_id


def test_api_panorama_capability_view():
    onto = ontology.load()
    ctl = sorted(pn.view_controls("SOC", onto))
    cid = next(c for c in ctl if any(m.control == c for n in onto.capabilities.values() for m in n.mounts))
    _publish(cid)
    with logged_in_client(app, create_user(("consultant",))) as c:
        p = c.get("/api/kb/panorama", params={"view": "product", "product": "SOC"}).json()
        assert p["view_kind"] == "能力" and p["capabilities"]
        assert sum(x["items"] for x in p["capabilities"] if cid in x["controls"]) >= 1
        o = c.get("/api/kb/panorama").json()
        assert o["view_kind"] == "依据" and "capabilities" not in o


def test_api_relations_out_in_hidden_and_404():
    """O9：指出去与指进来的关系都列，进来的标“被佐证”等；对方看不到只计数；迁入的旧文号只留 ref；不含正文。"""
    a, b, h = _publish("SOC.ORG.01"), _publish("SOC.ORG.01"), _publish("SOC.ORG.01")
    with SessionLocal() as db:
        ids = {i.doc_id: i for i in db.scalars(select(KbItem).where(KbItem.doc_id.in_([a, b, h])))}
        ids[h].classification, ids[h].visible_roles = "restricted", []
        db.add_all([KbItemRelation(from_item_id=ids[a].id, relation="佐证", to_item_id=ids[b].id),
                    KbItemRelation(from_item_id=ids[a].id, relation="取代", to_item_id=None, to_ref="旧文号 2017", source="migrated"),
                    KbItemRelation(from_item_id=ids[h].id, relation="细化", to_item_id=ids[a].id)])
        db.commit()
    with logged_in_client(app, create_user(("consultant",))) as c:
        r = c.get(f"/api/kb/panorama/items/{a}/relations").json()
        assert r["doc_id"] == a and r["hidden"] == 1
        rel = {(x["relation"], x["direction"]): x for x in r["relations"]}
        assert rel[("佐证", "out")]["doc_id"] == b and rel[("佐证", "out")]["title"].startswith("关系测试")
        assert rel[("取代", "out")]["doc_id"] is None and rel[("取代", "out")]["ref"] == "旧文号 2017"
        assert all("body" not in x for x in r["relations"])
        back = c.get(f"/api/kb/panorama/items/{b}/relations").json()["relations"]
        assert [(x["relation"], x["direction"], x["doc_id"]) for x in back] == [("被佐证", "in", a)]
        assert c.get("/api/kb/panorama/items/KB-NOPE/relations").status_code == 404
        assert c.get(f"/api/kb/panorama/items/{h}/relations").status_code == 404     # 受限条目顾问看不到
    with logged_in_client(app, create_user(("knowledge_expert",))) as c:
        assert c.get(f"/api/kb/panorama/items/{a}/relations").json()["hidden"] == 0
