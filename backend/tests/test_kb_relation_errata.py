"""#1695（总成 6.7 续 #1671）：条目“取代”关系的入口（知识管理员接口、kb-import relations 字段）与项目侧勘误链路：
在途未签章节出“依据已换版”（kb_impact BASIS，带旧 → 新条款），已签件出 A134 勘误卡、原签署版本不动；
视角映射换版（supersede_framework，依据框架）同样把受影响条目标“依据已变”，引用它的在途章节出勘误条。只用虚拟数据。"""
import uuid

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import controls
from app.kb import importer
from app.kb import review as rv
from app.kb.items import ItemMeta, VersionContent
from app.main import app
from app.models import Confirmation, KbItem, KbItemRelation, KbVersion, Project
from app.project import deliverables, kb_impact, loops

from .conftest import create_user, logged_in_client, user_row
from .test_deliverables import _base, _new_project

TAG = uuid.uuid4().hex[:6].upper()


@pytest.fixture(scope="module")
def people():
    return {k: user_row(r) for k, r in {"author": ("knowledge_expert",), "expert": ("knowledge_expert",),
                                        "admin": ("knowledge_admin",)}.items()}


def _publish(people, title: str, controls_: list[str] | None = None) -> str:
    # 标题、正文只用 ASCII（同 test_kb_item_supersede：避开 test_kb_search 的独特词检索）
    with SessionLocal() as db:
        u = {k: db.merge(v) for k, v in people.items()}
        m = ItemMeta(layer="L3", domain="OPS", product="SOC", doc_type="MTD", stage="通用", capabilities=["管理"])
        c = VersionContent(title=title, body=f"## {title}\n\nsample body.", source_type="public",
                           source_detail="公开资料：示范")
        v = rv.new_item(db, u["author"], m, c)
        rv.submit(db, u["author"], v)
        rv.review(db, u["expert"], v, "content", "approve")
        rv.review(db, u["admin"], v, "compliance", "approve")
        item = db.get(KbItem, v.item_id)
        item.control_ids = list(controls_ or [])
        db.commit()
        return item.doc_id


def _project_citing(doc_id: str, *, signed: bool = False) -> str:
    code = _new_project()
    member = create_user(("consultant",), {code: "manager"})
    with logged_in_client(app, member) as c:
        c.put(f"{_base(code)}/outline", json={"titles": ["现状"]})
        assert c.put(f"{_base(code)}/sections/1", json={"body": f"日志应集中分析 [{doc_id}]。"}).status_code == 201
    if signed:
        with SessionLocal() as db:
            p = db.scalar(select(Project).where(Project.code == code))
            deliverables.get_deliverable(db, p, "D4").status = "signed"
            db.commit()
    return code


def _updates(code: str) -> list[dict]:
    with SessionLocal() as db:
        return kb_impact.project_updates(db, db.scalar(select(Project).where(Project.code == code)))


def _section_state(code: str) -> tuple[int, str]:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        s = deliverables.get_deliverable(db, p, "D4").sections[0]
        v = next(x for x in s.versions if x.version == s.current_version)
        return s.current_version, v.body


def test_relation_api_admin_only_and_supersede_flows_to_projects(people) -> None:
    """AC-fresh-07（条目被“取代”：在途章节出“依据已换版”并带旧 → 新条款）、AC-fresh-09（已签件原签署版本不动，出勘误卡）。"""
    new = _publish(people, f"R1695-NEW-{TAG}")
    old = _publish(people, f"R1695-OLD-{TAG}")
    open_code = _project_citing(old)
    signed_code = _project_citing(old, signed=True)
    signed_before = _section_state(signed_code)
    assert _updates(open_code) == []
    url = f"/api/kb/panorama/items/{new}/relations"
    with logged_in_client(app, create_user(("knowledge_expert",))) as k:
        assert k.post(url, json={"relation": "取代", "to": old}).status_code == 403      # 知识专家不能建关系
    with logged_in_client(app, create_user(("knowledge_admin",))) as a:
        assert a.post("/api/kb/panorama/items/KB-999999/relations", json={"relation": "取代", "to": old}).status_code == 404
        assert a.post(url, json={"relation": "等价", "to": old}).status_code == 422
        r = a.post(url, json={"relation": "取代", "to": old})
        assert r.status_code == 200 and r.json()["superseded"] == old and r.json()["created"] is True
        again = a.post(url, json={"relation": "取代", "to": old}).json()               # 幂等
        assert again["created"] is False and again["superseded"] is None
        rels = a.get(f"/api/kb/panorama/items/{old}/relations").json()["relations"]
        assert any(x["relation"] == "被取代" and x["doc_id"] == new for x in rels)

    # 在途未签：本章出“依据已换版”（不是普通“条目更新”），带旧 → 新条款给勘误卡
    [row] = _updates(open_code)
    assert row["doc_id"] == old and row["change"] == kb_impact.BASIS
    assert row["old"] == old and row["new"] == new and row["basis_changed"] is True

    # 已签：出 A134 勘误卡（依据已换版），原签署版本不动
    with SessionLocal() as db:
        assert loops.scan_errata(db) >= 1
        p = db.scalar(select(Project).where(Project.code == signed_code))
        cards = list(db.scalars(select(Confirmation).where(Confirmation.project_id == p.id,
                                                           Confirmation.kind == loops.ERRATA)))
    assert len(cards) == 1 and "依据已换版" in cards[0].title
    assert _section_state(signed_code) == signed_before


def test_kb_import_relations_field(people, tmp_path) -> None:
    old = _publish(people, f"R1695-IMPOLD-{TAG}")
    key_a, key_b = f"r1695-a-{TAG.lower()}", f"r1695-b-{TAG.lower()}"
    head = ("layer: L3\ndomain: OPS\nproduct: SOC\ndoc_type: MTD\nstage: 通用\ncapabilities: [管理]\n"
            "source_type: public\nsource_detail: 公开资料：示范\n")
    (tmp_path / "a.md").write_text(
        f"---\nkey: {key_a}\ntitle: R1695-IMPA-{TAG}\n{head}relations:\n"
        f"  - {{relation: 取代, to: {old}}}\n  - {{relation: 实施, to: {key_b}}}\n  - {{relation: 佐证, to: KB-999999}}\n"
        f"---\n## A\n\nsample body a.\n", encoding="utf-8")
    (tmp_path / "b.md").write_text(f"---\nkey: {key_b}\ntitle: R1695-IMPB-{TAG}\n{head}---\n## B\n\nsample body b.\n",
                                   encoding="utf-8")
    with SessionLocal() as db:
        user = db.merge(people["author"])
        results = {r.key: r for r in importer.import_dir(db, user, tmp_path)}
        a = results[key_a]
        assert a.action == "created" and "KB-999999" in a.message and "本条发布后对方才降为已被替代" in a.message
        ids = {i.doc_id: i.id for i in db.scalars(select(KbItem).where(KbItem.doc_id.in_(
            (a.doc_id, results[key_b].doc_id, old))))}
        got = {(r.relation, r.to_item_id) for r in db.scalars(select(KbItemRelation).where(
            KbItemRelation.from_item_id == ids[a.doc_id]))}
        assert got == {("取代", ids[old]), ("实施", ids[results[key_b].doc_id])}
        cur = db.get(KbVersion, db.get(KbItem, ids[old]).current_version_id)
        assert cur.ref_status != "superseded"            # #1717：草稿导入只记关系，发布后才生效（见 test_kb_supersede_deferred）


def test_bad_relations_field_rejected() -> None:
    from app.kb.files import EntryError, parse_entry

    text = ("---\nkey: r1695-bad\ntitle: x\nlayer: L3\ndomain: OPS\nproduct: SOC\ndoc_type: MTD\nstage: 通用\n"
            "capabilities: [管理]\nsource_type: public\nrelations:\n  - {relation: 等价, to: abc}\n---\n## x\n\nbody\n")
    with pytest.raises(EntryError, match="relations"):
        parse_entry(text)


def test_basis_framework_supersede_marks_items_and_open_sections(people) -> None:
    """AC-fresh-07（视角映射换版）：受影响条目进复查（“依据已变”），引用它的在途章节出“依据已换版”勘误条。"""
    ctl = f"TZ{TAG}.ORG.01"
    fw = f"TZFW{TAG}"
    catalog = {"version": "t0", "controls": [{"id": ctl, "name": "职责", "product": "SOC", "domain": "组织与人员",
                                               "industries": ["通用"]}]}
    maps = {"catalog_version": "t0", "frameworks": {fw: {"name": "测试依据", "version": "2019"}},
            "mappings": {ctl: [{"fw": fw, "clause": "A.1", "rel": "交集", "strength": 7, "why": "职责"}]}}
    doc = _publish(people, f"R1695-FW-{TAG}", [f"{ctl}.a"])
    code = _project_citing(doc)
    with SessionLocal() as db:
        controls.import_catalog(db, catalog, maps)
        db.commit()
        impact = controls.supersede_framework(db, fw, "2019", new_version="2025", new_name="测试依据 2025")
        db.commit()
        assert doc in impact["marked"]
        v = db.get(KbVersion, db.scalar(select(KbItem).where(KbItem.doc_id == doc)).current_version_id)
        assert v.recheck_state == "pending" and v.recheck_reason.startswith("依据已变：")
        again = controls.supersede_framework(db, fw, "2025", new_version="2026", new_name="测试依据 2026")
        db.commit()
        assert doc not in again["marked"]                       # 已在复查队列里不重复标
    [row] = _updates(code)
    assert row["doc_id"] == doc and row["change"] == kb_impact.BASIS
    assert row["old"] == f"{fw} 2019 已被替代" and row["new"] == f"{fw} 2025"


def test_relation_api_forbidden_for_consultant() -> None:
    with logged_in_client(app, create_user(("consultant",))) as c:
        assert c.post("/api/kb/panorama/items/KB-1/relations", json={"relation": "取代", "to": "KB-2"}).status_code == 403
