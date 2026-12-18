"""六期 B59 当天降级 + 自动复审（app/kb/basis_downgrade.py，docs/知识中心整体架构.md v3.2 第 5.5 节）：
依据换版或废止发布当天，引用它的条目标待复查（新鲜度不合格、检索标“依据已变”、在办章节标需更新、复审任务派给条目负责人），
解读、映射类排 Agent 按新版起草修订稿（经 agents/call.py，专家认可后发布即恢复）；当天快照按 B70 重算；
废止且无替代的依据所在格子“不能写”。全程后台任务，审计不记文件名称。"""
import json
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import basis_downgrade as bd
from app.kb import health_snapshot as hs
from app.kb import reconcile as rc
from app.kb import reg_lifecycle as rl
from app.kb import review as rv
from app.kb.items import ItemMeta, VersionContent
from app.models import AuditLog, Job, KbItem, KbVersion, SectionVersion
from app.project import kb_impact
from app.project import my_tasks as mt

from .conftest import user_row

TAG = uuid.uuid4().hex[:6].upper()
OLD = f"示范网络数据办法{TAG}"
NEW = f"示范网络数据条例{TAG}"
GONE = f"示范过渡通知{TAG}"
D1 = date(2032, 6, 1)


def _table(doc):
    return f"## 映射\n\n| {doc} | 示范控制集 | 关系 | 说明 |\n|---|---|---|---|\n| 1.1 | C-1 | 等同 | 示范 |\n"


_user = user_row


@pytest.fixture(scope="module")
def people():
    return {k: _user(r) for k, r in {"author": ("knowledge_expert",), "expert": ("knowledge_expert",),
                                     "admin": ("knowledge_admin",)}.items()}


def _publish(people, title, *, layer="L4", doc_type="REF", document="", status="current", body="", owner="", **kw):
    with SessionLocal() as db:
        u = {k: db.merge(v) for k, v in people.items()}
        m = ItemMeta(layer=layer, domain="CMP", product="GEN", doc_type=doc_type, stage="通用", capabilities=["管理"])
        ref = dict(ref_document=document, ref_version="2032", ref_status=status) if layer == "L4" else {}
        c = VersionContent(title=title, body=body or f"## {title}\n\n示范条目正文。", source_type="public",
                           source_detail="公开资料：示范", **ref, **kw)
        v = rv.new_item(db, u["author"], m, c)
        rv.submit(db, u["author"], v)
        rv.review(db, u["expert"], v, "content", "approve")
        rv.review(db, u["admin"], v, "compliance", "approve")
        if owner:
            v.item.owner = owner
            db.commit()
        return v.item.doc_id


@pytest.fixture(scope="module")
def lib(people):
    return {
        "old": _publish(people, f"{OLD} 第一条", document=OLD),
        "new": _publish(people, f"{NEW} 第一条", document=NEW, status="upcoming", effective_date=D1,
                        ref_replaces=OLD),
        "gone": _publish(people, f"{GONE} 全文", document=GONE, repeal_date=D1),
        "map": _publish(people, f"映射{TAG}", layer="L3", doc_type="MAP",
                        body=_table(OLD), owner=people["expert"].username),
        "ref": _publish(people, f"解读{TAG}", layer="L3", doc_type="REF", body=f"## 解读\n\n《{OLD}》第一条要求分类。"),
        "mtd": _publish(people, f"做法{TAG}", layer="L2", doc_type="MTD", body=f"## 做法\n\n按《{GONE}》过渡。"),
    }


def _cur(doc_id):
    with SessionLocal() as db:
        item = db.scalar(select(KbItem).where(KbItem.doc_id == doc_id))
        return db.get(KbVersion, item.current_version_id)


def _jobs(kind):
    with SessionLocal() as db:
        return [json.loads(j.payload) for j in db.scalars(select(Job).where(Job.kind == kind).order_by(Job.id))]


def test_lifecycle_switch_queues_downgrade(lib, monkeypatch):
    monkeypatch.setattr(rl, "_deliverable_refs", lambda db: [])
    with SessionLocal() as db:
        r = rl.run(db, D1, only={lib["old"], lib["new"], lib["gone"]})
    assert {c.doc_id: c.new for c in r.changes if c.applied} == {lib["old"]: "superseded", lib["gone"]: "repealed",
                                                                  lib["new"]: "current"}
    queued = [p for p in _jobs(bd.KIND) if {c["doc_id"] for c in p["changes"]} & {lib["old"], lib["gone"]}]
    assert len(queued) == 1
    changes = {c["doc_id"]: c for c in queued[0]["changes"]}
    assert set(changes) == {lib["old"], lib["gone"]}          # 换成现行的新依据不降级
    assert changes[lib["old"]]["status"] == "superseded" and changes[lib["old"]]["replaced_by"].startswith(NEW)
    assert changes[lib["gone"]]["status"] == "repealed" and queued[0]["day"] == D1.isoformat()


def test_downgrade_marks_citing_and_queues_redraft(lib, monkeypatch):
    taken = []
    monkeypatch.setattr(hs, "take", lambda db, day=None, **kw: taken.append((day, kw.get("refresh"))) or (None, False))
    changes = [{"doc_id": lib["old"], "status": "superseded", "replaced_by": NEW},
               {"doc_id": lib["gone"], "status": "repealed", "replaced_by": ""}]
    with SessionLocal() as db:
        r = bd.downgrade(db, changes, D1)
    assert set(r.marked) == {lib["map"], lib["ref"], lib["mtd"]}
    for key in ("map", "ref", "mtd"):
        v = _cur(lib[key])
        assert v.recheck_state == "pending" and v.recheck_reason.startswith(bd.REASON)
        assert bd.flagged(v)
    assert NEW in _cur(lib["map"]).recheck_reason
    assert taken == [(D1, True)]                                # 当天快照按 B70 重算
    redraft = {p["version_id"] for p in _jobs(bd.REDRAFT_KIND)}
    assert {_cur(lib["map"]).id, _cur(lib["ref"]).id} <= redraft    # 解读、映射排 Agent 起草修订稿
    assert _cur(lib["mtd"]).id not in redraft
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "kb.basis_downgrade")
                       .order_by(AuditLog.id.desc())).first()
    text = a.detail
    assert lib["map"] in text and OLD not in text and NEW not in text    # 审计只记编号和计数
    with SessionLocal() as db:                                   # 可重复执行：已标的不重复标、不重复排起草
        again = bd.downgrade(db, changes, D1)
    assert again.marked == [] and set(again.already) == {lib["map"], lib["ref"], lib["mtd"]}
    assert len([p for p in _jobs(bd.REDRAFT_KIND) if p["version_id"] == _cur(lib["map"]).id]) == 1


def test_redraft_creates_review_version(lib, monkeypatch):
    from app.agents import call
    from app.services.gateway import Completion

    seen = {}

    def fake(db, code, message, **kw):
        seen["code"], seen["message"] = code, message
        return call.Result(Completion(text=_table(NEW), model="demo-model",
                                      demo=False), None, "v1", "reasoning")

    monkeypatch.setattr(bd.call, "load", lambda db, code: None)
    monkeypatch.setattr(bd.call, "call", fake)
    v = _cur(lib["map"])
    with SessionLocal() as db:
        out = bd.redraft(db, v.id, lib["old"])
    assert out == "drafted" and seen["code"] == "kb-builder" and NEW in seen["message"]
    with SessionLocal() as db:
        item = db.scalar(select(KbItem).where(KbItem.doc_id == lib["map"]))
        rows = list(db.scalars(select(KbVersion).where(KbVersion.item_id == item.id).order_by(KbVersion.version)))
        assert item.current_version_id == v.id                   # 旧版仍是现行（待复查），专家认可发布后恢复
        nv = rows[-1]
        assert nv.status == "in_review" and NEW in nv.body and "依据换版" in nv.change_note
        assert nv.model == "demo-model"
    with SessionLocal() as db:                                   # 已有待审修订稿：不再起草
        assert bd.redraft(db, v.id, lib["old"]) == "skipped"


def test_redraft_demo_mode_skips(lib, monkeypatch):
    from app.agents import call
    from app.services.gateway import Completion

    monkeypatch.setattr(bd.call, "load", lambda db, code: None)
    monkeypatch.setattr(bd.call, "call", lambda db, code, message, **kw: call.Result(
        Completion(text="", model="", demo=True), None, "v1", "reasoning"))
    v = _cur(lib["ref"])
    with SessionLocal() as db:
        assert bd.redraft(db, v.id, lib["old"]) == "demo"
        assert db.scalar(select(KbVersion).where(KbVersion.item_id == v.item_id, KbVersion.status == "in_review")) is None


def test_repealed_without_replacement_blocks_chapter():
    rules = rc.load_rules()
    item = KbItem(id=1, control_ids=[], doc_type="REF", grade="trusted", tags=[], industries=["通用"], jurisdiction="CN")
    gone = KbVersion(ref_status="repealed", auto_review="platform", ref_document="示范")
    s = rc.supply_of(item, gone, D1, rules)
    assert s.state == "stale"
    r = rc._judge([s], 1, "依据", rules)
    assert r["state"] == "missing" and r["reasons"] == ["stale"]
    assert rc.chapter_status([{**r, "required": False, "layer": "依据"}]) == "blocked"
    flagged = KbVersion(ref_status="current", auto_review="platform", recheck_state="pending",
                        recheck_reason=bd.REASON + "示范")
    assert rc.supply_of(item, flagged, D1, rules).state == "stale"     # 引用条目降级：新鲜度不合格


def test_snapshot_refresh_same_day():
    day = date(2032, 6, 2) + timedelta(days=int(TAG, 16) % 3000)
    with SessionLocal() as db:
        snap, made = hs.take(db, day, v33={"rules_version": "r1", "products": {"SOC": {"rate": 10}}})
        assert made
        again, made2 = hs.take(db, day, v33={"rules_version": "r1", "products": {"SOC": {"rate": 5}}})
        assert not made2 and again.writable[0]["rate"] == 10           # 不带 refresh 照旧不覆盖
        fresh, _ = hs.take(db, day, refresh=True, v33={"rules_version": "r1", "products": {"SOC": {"rate": 5}}})
        assert fresh.id == snap.id and fresh.writable[0]["rate"] == 5


def test_section_citing_flagged_item_needs_update():
    t0 = datetime(2032, 6, 1, tzinfo=UTC)
    sv = SectionVersion(created_at=t0, sources={"knowledge": [{"ref": "L3-X-001", "found": True}]})
    state = {"L3-X-001": ("L3-X-001", False, 2, t0 - timedelta(days=9), t0 + timedelta(hours=1))}
    ch = kb_impact._changes(sv, state)
    assert ch and ch[0]["change"] == kb_impact.BASIS and ch[0]["basis_changed"] is True
    old = {"L3-X-001": ("L3-X-001", False, 2, t0 - timedelta(days=9), t0 - timedelta(hours=1))}
    assert kb_impact._changes(sv, old) == []                     # 章节在降级之后写的，不再提示


def test_basis_change_row_carries_old_and_new_clause():
    """#1586（总成 6.7）：勘误卡“旧条款 → 新条款”取自降级原因。"""
    t0 = datetime(2032, 6, 1, tzinfo=UTC)
    sv = SectionVersion(created_at=t0, sources={"knowledge": [{"ref": "L3-X-001", "found": True}]})
    why = f"{bd.REASON}L4-REG-009 已被替代，新版 某办法（2031 修订），请按新版复审"
    state = {"L3-X-001": ("L3-X-001", False, 2, t0 - timedelta(days=9), t0 + timedelta(hours=1), why)}
    ch = kb_impact._changes(sv, state)[0]
    assert (ch["old"], ch["new"]) == ("L4-REG-009 已被替代", "某办法（2031 修订）")
    why = f"{bd.REASON}L4-REG-009 已废止，无替代，请按新版复审"
    state["L3-X-001"] = state["L3-X-001"][:5] + (why,)
    ch = kb_impact._changes(sv, state)[0]
    assert (ch["old"], ch["new"]) == ("L4-REG-009 已废止", "无替代")


def test_recheck_goes_to_owner():
    item = KbItem(id=7, owner="zhang")
    v = KbVersion(id=11, item=item, created_by="li")
    assert mt.recheck_assignee(v, ["li", "wang", "zhang"]) == "zhang"
    item.owner = "gone"                                          # 负责人不在合格人里：照旧轮转
    assert mt.recheck_assignee(v, ["li", "wang", "zhang"]) == mt.pick(11, {"li"}, ["li", "wang", "zhang"])
