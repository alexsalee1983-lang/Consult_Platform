"""六期 B64：待挂载池、聚类出本体变更卡、换版自动重挂（app/kb/link_pool.py）。只用合成条目，审计不记正文。"""
from __future__ import annotations

import secrets
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml
from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import control_link, importer, labels, link_pool
from app.kb.files import parse_entry
from app.main import app
from app.models import AuditLog, KbControlCheckpoint, KbItem, KbItemLabel, KbReview, User
from app.project import my_tasks as mt

from .conftest import create_user, logged_in_client
from .test_kb_import_eval import _entry

BODY = "## 做法\n\n交接班时核对告警工单是否闭环。"


def _published(body: str = BODY, **extra) -> str:
    name, *_ = create_user(("knowledge_expert",))
    key = f"lp-{secrets.token_hex(3)}"
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == name))
        importer.import_entry(db, u, parse_entry(_entry(key=key, body=body, **extra)))
        item = db.scalar(select(KbItem).where(KbItem.import_key == key))
        item.versions[-1].status = "published"
        item.current_version_id = item.versions[-1].id
        db.commit()
    return key


def _flagged(cands: list[tuple[str, str]], body: str = BODY, days: int = 0) -> str:
    """一条进待挂载池的条目：Agent 只给了中低置信候选（与 control_link.judge 记的同一格式）；days=入池几天前。"""
    key = _published(body)
    with SessionLocal() as db:
        item = db.scalar(select(KbItem).where(KbItem.import_key == key))
        db.add(KbReview(version_id=item.current_version_id, reviewer=control_link.REVIEWER,
                        review_role=control_link.ROLE, decision="flag", comment="测试",
                        findings={"linked": [], "candidates": [{"id": c, "confidence": f} for c, f in cands]},
                        **({"created_at": datetime.now(timezone.utc) - timedelta(days=days)} if days else {})))
        db.commit()
    return key


def _doc(key: str) -> str:
    with SessionLocal() as db:
        return db.scalar(select(KbItem.doc_id).where(KbItem.import_key == key))


def _card(control: str) -> dict | None:
    with SessionLocal() as db:
        return next((c for c in link_pool.clusters(db) if c["control"] == control), None)


def _codes() -> list[str]:
    return [c for c, _, _ in control_link.candidates("SOC")]


def test_pool_keeps_flagged_items_and_summary_counts():
    x = _codes()[-1]
    key = _flagged([(x, "低")])
    with SessionLocal() as db:
        e = next(e for e in link_pool.pool(db) if e["doc_id"] == _doc(key))
        assert e["candidates"] == [x] and e["product"] == "SOC"
        s = link_pool.summary(db)
        assert s["count"] >= 1 and s["by_product"]["SOC"] >= 1


def test_cluster_needs_three_and_card_has_reason_mapping_examples():
    x, y = _codes()[-2], _codes()[-3]
    keys = [_flagged([(x, "中"), (y, "低")]), _flagged([(x, "中")])]
    assert _card(x) is None                                   # < 3 条不出卡
    keys.append(_flagged([(y, "低"), (x, "中")]))              # 首选候选按置信排：中在前
    c = _card(x)
    assert c is not None and c["size"] >= 3 and c["kind"] == "checkpoint" and x in c["reason"]
    assert len(c["examples"]) == min(c["size"], link_pool.EXAMPLES) and len(c["versions"]) == c["size"]
    assert c["mapping"][0] == {"id": x, "count": c["size"]} and any(m["id"] == y for m in c["mapping"])
    with SessionLocal() as db:
        assert any(t["kind"] == "ontology_change" and t["ref_id"] == c["ref_id"] and t["link"] == f"/kb/card/pool?ref={c['ref_id']}" for t in link_pool.tasks(db))


def test_accept_writes_catalog_only_after_approval_and_links_items():
    from app.kb import controls

    x = _codes()[-4]
    with SessionLocal() as db:
        controls.import_files(db)
    keys = [_flagged([(x, "中")]) for _ in range(3)]
    c = _card(x)
    assert c is not None
    with SessionLocal() as db:
        before = len(db.scalars(select(KbControlCheckpoint.id)).all())
        u = db.scalar(select(User).where(User.username == create_user(("knowledge_expert",))[0]))
        try:
            link_pool.decide(db, u, c["ref_id"], "accept", "")
            raise AssertionError("没写目标不能认可")
        except link_pool.PoolError as e:
            assert e.status == 422
        try:
            link_pool.decide(db, u, c["ref_id"], "accept", "检查是否满足等保要求")
            raise AssertionError("资质结论用语要拒")
        except link_pool.PoolError as e:
            assert e.status == 422
        assert len(db.scalars(select(KbControlCheckpoint.id)).all()) == before   # 认可前目录不动
        r = link_pool.decide(db, u, c["ref_id"], "accept", "核对交接班告警工单闭环记录")
        assert r["checkpoint"].startswith(x + ".p") and r["linked"] == c["size"]
        cp = db.scalar(select(KbControlCheckpoint).where(KbControlCheckpoint.code == r["checkpoint"]))
        assert cp.status == "draft" and cp.objective == "核对交接班告警工单闭环记录"
        for k in keys:
            it = db.scalar(select(KbItem).where(KbItem.import_key == k))
            assert it.control_ids == [x]
            assert db.scalar(select(KbItemLabel.source).where(KbItemLabel.item_id == it.id,
                                                              KbItemLabel.kind == "control")) == "manual"
        a = db.scalars(select(AuditLog).where(AuditLog.action == link_pool.DECIDE_ACTION)
                       .order_by(AuditLog.id.desc())).first()
        assert a.result == "accept" and "交接班" not in a.detail and "告警" not in a.detail   # 审计不记原文
    assert _card(x) is None
    # #1238：知识管理员核对编号与措辞，作者不能自审；核对后不再待核对
    with SessionLocal() as db:
        assert r["checkpoint"] in {y["checkpoint"] for y in link_pool.checks(db)}
        # #1264：我的任务给知识管理员出“本体变更待核对”卡，直达单卡页；作者（知识专家）没有这张卡
        adm = db.scalar(select(User).where(User.username == create_user(("knowledge_admin",))[0]))
        mine = [t for t in mt.collect_items(db, adm) if t.kind == "ontology_check"]
        assert [t.link for t in mine if r["checkpoint"] in t.title] == [f"/kb/card/pool-check?ref={r['checkpoint']}"]
        assert mt.KINDS["ontology_check"] == "本体变更待核对" and mt.ACTION["ontology_check"] == "去核对"
        assert not [t for t in mt.collect_items(db, u) if t.kind == "ontology_check"]
        try:
            link_pool.check(db, u, r["checkpoint"], True)
            raise AssertionError("作者不能自审")
        except link_pool.PoolError as e:
            assert e.status == 403
    c2 = logged_in_client(app, create_user(("knowledge_admin",)))
    try:
        assert c2.post(f"/api/kb/health/link-pool/checks/{r['checkpoint']}", json={"ok": False}).status_code == 200
        assert c2.post(f"/api/kb/health/link-pool/checks/{r['checkpoint']}", json={"ok": True}).status_code == 404
    finally:
        c2.__exit__(None, None, None)
    with SessionLocal() as db:
        assert db.scalar(select(KbControlCheckpoint.status).where(KbControlCheckpoint.code == r["checkpoint"])) == "returned"
        assert r["checkpoint"] not in {y["checkpoint"] for y in link_pool.checks(db)}


def test_dismiss_keeps_items_in_pool_without_new_card():
    x = _codes()[-5]
    keys = [_flagged([(x, "低")]) for _ in range(3)]
    c = _card(x)
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == create_user(("knowledge_expert",))[0]))
        link_pool.decide(db, u, c["ref_id"], "dismiss")
        docs = {e["doc_id"] for e in link_pool.pool(db)}
        assert {_doc(k) for k in keys} <= docs                # 条目不丢
    assert _card(x) is None                                   # 同一批不再出卡


def test_relink_only_moves_auto_links_and_is_idempotent(tmp_path: Path):
    from app.products.config import catalog_dir

    body = "## 做法\n\n依据 GB/T 22239-2019 8.1.7.1 设置安全管理岗位。"
    auto, manual = _published(body), _published(body, control_ids="[SOC.ORG.01]")
    with SessionLocal() as db:
        control_link.backfill(db)
        assert db.scalar(select(KbItem.control_ids).where(KbItem.import_key == auto)) == ["SOC.ORG.01"]
    base = tmp_path / "cat"
    shutil.copytree(catalog_dir() / "knowledge" / "controls", base / "knowledge" / "controls")
    shutil.copytree(catalog_dir() / "products", base / "products")
    target = _codes()[1]
    mf = base / control_link.MAPPINGS_FILE
    doc = yaml.safe_load(mf.read_text(encoding="utf-8"))
    rows = doc["mappings"]["SOC.ORG.01"]
    moved = [r for r in rows if str(r["clause"]) == "8.1.7.1"]
    doc["mappings"]["SOC.ORG.01"] = [r for r in rows if r not in moved]
    doc["mappings"].setdefault(target, []).extend(moved)        # 映射换版：8.1.7.1 改挂到另一个控制项
    mf.write_text(yaml.safe_dump(doc, allow_unicode=True), encoding="utf-8")
    try:
        with SessionLocal() as db:
            assert link_pool.fingerprint(base) != link_pool.fingerprint()
            r = link_pool.relink(db, base=base, force=True)
            assert r is not None and r["changed"] >= 1
            a = db.scalar(select(KbItem).where(KbItem.import_key == auto))
            b = db.scalar(select(KbItem).where(KbItem.import_key == manual))
            assert a.control_ids == [target] and b.control_ids == ["SOC.ORG.01"]   # 人工写的不动
            assert link_pool.relink(db, base=base) is None                       # 指纹没变不跑
            again = link_pool.relink(db, base=base, force=True)
            assert again["changed"] == 0                                         # 幂等
            last = db.scalars(select(AuditLog).where(AuditLog.action == link_pool.RELINK_ACTION)
                              .order_by(AuditLog.id.desc())).first()
            assert "安全管理岗位" not in last.detail
    finally:
        control_link.index.cache_clear()
        control_link._catalog.cache_clear()
        with SessionLocal() as db:
            link_pool.relink(db, force=True)                                     # 复原到仓库目录
            assert db.scalar(select(KbItem.control_ids).where(KbItem.import_key == auto)) == ["SOC.ORG.01"]


def test_relink_clears_gone_codes_for_rejudge_and_resets_pool():
    key = _published()
    gone = _flagged([("SOC.GONE.98", "中")])
    with SessionLocal() as db:
        it = db.scalar(select(KbItem).where(KbItem.import_key == key))
        it.control_ids = ["SOC.GONE.99"]
        labels.sync(db, it, source="auto")
        db.add(KbReview(version_id=it.current_version_id, reviewer=control_link.REVIEWER,
                        review_role=control_link.ROLE, decision="approve", findings={"linked": ["SOC.GONE.99"]}))
        db.commit()
        assert key not in {i.import_key for i, _ in control_link.pending(db)}
        r = link_pool.relink(db, force=True)
        assert r["cleared"] >= 1 and r["pool_reset"] >= 1
        it = db.scalar(select(KbItem).where(KbItem.import_key == key))
        assert it.control_ids == []
        assert key in {i.import_key for i, _ in control_link.pending(db)}         # Agent 按新清单重判
        assert _doc(gone) not in {e["doc_id"] for e in link_pool.pool(db)}       # 候选不在目录的出池重判
        assert gone in {i.import_key for i, _ in control_link.pending(db)}


def test_my_tasks_one_summary_card_and_api_permissions():
    _flagged([(_codes()[-1], "低")])
    admin = create_user(("knowledge_admin",))
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == admin[0]))
        cards = [t for t in mt.collect_items(db, u) if t.kind == "link_pool"]
        assert len(cards) == 1 and "待挂载池" in cards[0].title     # 只一张汇总卡，不逐条推
        assert "{" not in cards[0].link and cards[0].link == "/kb/card/low"   # #1234 K2 ②：汇总卡直达确认低置信标签卡，不是字面占位符
    c = logged_in_client(app, admin)
    try:
        r = c.get("/api/kb/health/link-pool")
        assert r.status_code == 200 and r.json()["pool"]["count"] >= 1
        assert c.post("/api/kb/health/link-pool/cards/1", json={"decision": "dismiss"}).status_code == 403
    finally:
        c.__exit__(None, None, None)
    expert = create_user(("knowledge_expert",))
    c = logged_in_client(app, expert)
    try:
        assert c.post("/api/kb/health/link-pool/cards/1", json={"decision": "dismiss"}).status_code == 404
        assert c.post("/api/kb/health/link-pool/cards/1", json={"decision": "nope"}).status_code == 422
    finally:
        c.__exit__(None, None, None)


from .test_kb_agent_review import model  # noqa: E402,F401  复用模拟模型夹具


def test_stale_record_rejudged_in_place(model):  # noqa: F811
    soc = _codes()[0]
    model({"links": [{"id": soc, "confidence": "高"}], "reason": "按新清单"})
    key = _flagged([("SOC.GONE.97", "低")])
    with SessionLocal() as db:
        link_pool.relink(db, force=True)
        item = db.scalar(select(KbItem).where(KbItem.import_key == key))
        v = db.get(item.versions[-1].__class__, item.current_version_id)
        assert control_link.judge(db, item, v) == "linked"
        recs = db.scalars(select(KbReview).where(KbReview.version_id == v.id,
                                                 KbReview.review_role == control_link.ROLE)).all()
        assert len(recs) == 1 and recs[0].decision == "approve" and item.control_ids == [soc]


def test_pool_entries_and_admin_links_item_from_candidates():
    """#911：待挂载池卡点开要能逐条确认挂哪个控制项（知识管理员、知识专家），挂上后出池，审计不记标题。"""
    x, y = _codes()[-5], _codes()[-6]
    key = _flagged([(x, "中"), (y, "低")])
    admin = create_user(("knowledge_admin",))
    c = logged_in_client(app, admin)
    try:
        body = c.get("/api/kb/health/link-pool").json()
        e = next(e for e in body["entries"] if e["doc_id"] == _doc(key))
        assert e["candidates"] == [x, y] and e["title"] and "version_id" in e
        vid = e["version_id"]
        assert c.post(f"/api/kb/health/link-pool/items/{vid}", json={"control_ids": []}).status_code == 422
        assert c.post(f"/api/kb/health/link-pool/items/{vid}", json={"control_ids": ["SOC.GONE.99"]}).status_code == 422
        assert c.post("/api/kb/health/link-pool/items/999999", json={"control_ids": [x]}).status_code == 404
        r = c.post(f"/api/kb/health/link-pool/items/{vid}", json={"control_ids": [y]})
        assert r.status_code == 200 and r.json()["control_ids"] == [y]
        assert all(e["doc_id"] != _doc(key) for e in c.get("/api/kb/health/link-pool").json()["entries"])
        assert c.post(f"/api/kb/health/link-pool/items/{vid}", json={"control_ids": [y]}).status_code == 404
    finally:
        c.__exit__(None, None, None)
    with SessionLocal() as db:
        it = db.scalar(select(KbItem).where(KbItem.import_key == key))
        assert it.control_ids == [y]
        assert db.scalar(select(KbItemLabel.source).where(KbItemLabel.item_id == it.id,
                                                          KbItemLabel.kind == "control")) == "manual"
        a = db.scalars(select(AuditLog).where(AuditLog.action == link_pool.LINK_ACTION)
                       .order_by(AuditLog.id.desc())).first()
        assert a.result == "allowed" and it.versions[-1].title not in a.detail
    other = create_user(("consultant",))
    c = logged_in_client(app, other)
    try:
        assert c.post(f"/api/kb/health/link-pool/items/{vid}", json={"control_ids": [y]}).status_code == 403
    finally:
        c.__exit__(None, None, None)


def test_expert_pool_only_own_products():
    """#911 / v4 F15：知识专家可进待挂载池，但只列、只能挂本专业（专家档案里的产品）；没填档案不限；管理员看全部。"""
    from app.models import KbExpertProfile
    x = _codes()[-7]
    soc = _flagged([(x, "中")])
    ire = _published(product="IRE")
    with SessionLocal() as db:
        item = db.scalar(select(KbItem).where(KbItem.import_key == ire))
        db.add(KbReview(version_id=item.current_version_id, reviewer=control_link.REVIEWER,
                        review_role=control_link.ROLE, decision="flag", comment="测试",
                        findings={"linked": [], "candidates": [{"id": x, "confidence": "中"}]}))
        db.commit()
    expert = create_user(("knowledge_expert",))
    with SessionLocal() as db:
        db.add(KbExpertProfile(username=expert[0], products=["IRE"], industries=[]))
        db.commit()
    c = logged_in_client(app, expert)
    try:
        es = c.get("/api/kb/health/link-pool").json()["entries"]
        docs = {e["doc_id"] for e in es}
        assert _doc(ire) in docs and _doc(soc) not in docs and {e["product"] for e in es} == {"IRE"}
        with SessionLocal() as db:
            vid = db.scalar(select(KbItem.current_version_id).where(KbItem.import_key == soc))
        assert c.post(f"/api/kb/health/link-pool/items/{vid}", json={"control_ids": [x]}).status_code == 404
    finally:
        c.__exit__(None, None, None)
    free = create_user(("knowledge_expert",))
    c = logged_in_client(app, free)
    try:
        docs = {e["doc_id"] for e in c.get("/api/kb/health/link-pool").json()["entries"]}
        assert {_doc(ire), _doc(soc)} <= docs
    finally:
        c.__exit__(None, None, None)


# ---- 六期 B83（X5）：入池 60 天内遇匹配挂点自动挂；满 60 天降为普通参考，不计健康度，进审计 ----
RULE_BODY = "## 做法\n\n依据 GB/T 22239-2019 8.1.7.1 设置安全管理岗位。"


def test_pool_within_60_days_auto_links_on_relink():
    x = _codes()[-1]
    key = _flagged([(x, "低")], body=RULE_BODY, days=59)
    with SessionLocal() as db:
        assert _doc(key) in {e["doc_id"] for e in link_pool.pool(db)}
        r = link_pool.relink(db, force=True)
        assert r["pool_linked"] >= 1
        it = db.scalar(select(KbItem).where(KbItem.import_key == key))
        assert it.control_ids == ["SOC.ORG.01"]
        assert db.scalar(select(KbItemLabel.source).where(KbItemLabel.item_id == it.id,
                                                          KbItemLabel.kind == "control")) == "auto"
        assert _doc(key) not in {e["doc_id"] for e in link_pool.pool(db)}       # 挂上即出池


def test_pool_after_60_days_becomes_reference_not_counted_and_audited():
    x = _codes()[-6]
    old = [_flagged([(x, "中")], body=RULE_BODY, days=61) for _ in range(3)]
    with SessionLocal() as db:
        docs = {_doc(k) for k in old}
        before = link_pool.summary(db)["count"]
        assert not docs & {e["doc_id"] for e in link_pool.pool(db)}            # 不计入池与健康度
        assert docs <= {e["doc_id"] for e in link_pool.expired(db)}
        assert link_pool.summary(db)["reference"] >= 3
        assert _card(x) is None                                               # 不出本体变更卡
        r = link_pool.relink(db, force=True)
        control_link.backfill(db)
        for k in old:                                                         # 满 60 天不再自动挂
            assert db.scalar(select(KbItem.control_ids).where(KbItem.import_key == k)) == []
        n = link_pool.expire(db)
        assert n >= 3 and link_pool.expire(db) == 0                           # 每条只记一次
        a = db.scalars(select(AuditLog).where(AuditLog.action == link_pool.EXPIRE_ACTION)
                       .order_by(AuditLog.id.desc())).first()
        assert a is not None and "交接班" not in a.detail and "安全管理岗位" not in a.detail
        assert link_pool.summary(db)["count"] == before and r is not None
        hit = db.scalar(select(KbItem).where(KbItem.import_key == old[0]))
        assert not hit.retired                                                # 检索可见：条目照常在库


def test_expire_name_registered():
    from app.core.audit_names import NAMES

    assert link_pool.EXPIRE_ACTION in NAMES


# 结构守卫（A196 #1440 核对）：按源码文本断言是有意的（跨文件/跨语言契约），行为测试替代不了。
def test_pool_summary_card_opens_low_confidence_card():
    """K2 ②：待挂载池汇总卡（确认低置信标签）直达 /kb/card/low 卡内逐条挂，不再落缺口页。"""
    assert link_pool.LOW_LINK == "/kb/card/low"
    import inspect
    assert "link=link_pool.LOW_LINK" in inspect.getsource(mt)


def test_listing_card_carries_current_checkpoints_and_next_code_for_diff_view():
    """总成 6.0 第 5 条：本体变更提议用差异视图（左现行检查点、右加上新检查点）——卡带现行检查点与新检查点编号。"""
    from app.kb import controls

    x = _codes()[-5]
    with SessionLocal() as db:
        controls.import_files(db)
    for _ in range(3):
        _flagged([(x, "中")])
    with SessionLocal() as db:
        card = next(c for c in link_pool.listing(db)["cards"] if c["control"] == x)
        cps = card["checkpoints"]
        assert all(set(p) == {"code", "objective"} for p in cps)
        assert card["next_checkpoint"].startswith(f"{x}.p")
        assert card["next_checkpoint"] not in {p["code"] for p in cps}
