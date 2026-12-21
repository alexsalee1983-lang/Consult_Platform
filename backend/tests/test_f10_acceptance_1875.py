"""issue 1875（总成附录 F.10 续第六批）：6.9 本体（一个中枢、多个视角）与 6.10 知识中心动作表的验收用例。
已由前序测试覆盖的用例在总成 6.9 / 6.10 验收表里写明测试名；这里补缺口。只用虚拟数据与合成条目。"""
# ruff: noqa: F811  (fixtures people、blocked、batch_root、kb_admin 从前序测试导入复用)
import json
import secrets
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core import audit
from app.core.db import SessionLocal, utcnow
from app.core.permissions import PROJECT_LEAD
from app.kb import batches, controls, ontology, search
from app.kb import cite_archive as ca
from app.kb import review as rv
from app.kb.items import ItemMeta, VersionContent
from app.main import app
from app.models import AuditLog, KbChunk, KbItem, KbItemRelation, Project, ProjectConfig, User

from .conftest import create_user, logged_in_client
from .test_depth_1128 import _audits as _dp_audits
from .test_depth_1128 import _create as _dp_create
from .test_depth_1128 import blocked  # noqa: F401
from .test_kb_batches import _drain, batch_root, kb_admin  # noqa: F401
from .test_kb_feedback import _publish as _fb_publish
from .test_kb_feedback import people  # noqa: F401
from .test_kb_gap_ops_1689 import _audits as _gap_audits
from .test_kb_gap_ops_1689 import _gap
from .test_kb_views_o8o9 import _publish

ROOT = Path(__file__).resolve().parents[2]


def _ids(*docs: str) -> dict[str, KbItem]:
    with SessionLocal() as db:
        return {i.doc_id: i for i in db.scalars(select(KbItem).where(KbItem.doc_id.in_(docs)))}


def test_ac_onto_03_heat_base_once_view_is_projection() -> None:
    """AC-onto-03（6.9 第 3 条）：三维底数对所有产品视图的控制项并集只算一次；依据、能力两种展开共用同一份底数，
    一个控制项挂两个能力项时两边都算（视角是投影，不另算底数）。"""
    onto = ontology.load()
    caps = [n for n in onto.capabilities.values() if n.mounts]
    assert caps
    ctl = caps[0].mounts[0].control
    views = {"P1": ontology.parse_view("P1", {"controls": [{"id": ctl}]}, onto, []),
             "P2": ontology.parse_view("P2", {"controls": [{"id": ctl}]}, onto, [])}
    calls: list[set[str]] = []

    def base_fn(ids: set[str]) -> dict:
        calls.append(set(ids))
        return {c: {"checkpoints": dict.fromkeys(onto.controls[c].checkpoints, True), "fresh": 100, "reliable": 100}
                for c in ids}

    out = ontology.heat_by_view(views, {"P1": "能力", "P2": "依据"}, base_fn, onto)
    assert calls == [{ctl}]
    assert out["P1"]["view_kind"] == "能力" and out["P2"]["view_kind"] == "依据"
    hung = {k for k, n in onto.capabilities.items() if any(m.control == ctl for m in n.mounts)}
    assert hung <= set(out["P1"]["cells"])
    assert all(out["P1"]["cells"][k]["enough"] == 100 for k in hung)


def test_ac_onto_03_axis_word_only_on_project_side() -> None:
    """AC-onto-03（6.9 第 3 条）：“主轴”一词只用在项目侧；知识中心页面与能力视角目录不出现。"""
    pages = [p for p in (ROOT / "frontend" / "src" / "pages").glob("Kb*.jsx")]
    assert pages
    hits = [p.name for p in pages if "主轴" in p.read_text(encoding="utf-8")]
    assert hits == []


def test_ac_onto_04_item_relation_types_and_self_rejected() -> None:
    """AC-onto-04（6.9 第 4 条）：条目之间只认 实施 / 佐证 / 细化 / 取代；不认识的关系、自己连自己拒收；同一关系幂等。"""
    a, b = _publish("SOC.ORG.01"), _publish("SOC.ORG.01")
    assert set(controls.ITEM_RELATIONS) == {"实施", "佐证", "细化", "取代"}
    with SessionLocal() as db:
        with pytest.raises(controls.ControlDataError):
            controls.relate_items(db, a, "相关", b, actor="admin")
        with pytest.raises(controls.ControlDataError):
            controls.relate_items(db, a, "佐证", a, actor="admin")
        assert controls.relate_items(db, a, "细化", b, actor="admin")["created"] is True
        assert controls.relate_items(db, a, "细化", b, actor="admin")["created"] is False


def test_ac_onto_05_search_brings_corroboration() -> None:
    """AC-onto-05（6.9 第 4 条“检索带出佐证”）：检索命中的条目带上佐证它的条目（编号、标题，不含正文）；
    佐证条目调用人看不到时不列；没有佐证时为空表。"""
    target, ev, hidden, plain = (_publish("SOC.ORG.01") for _ in range(4))
    tag = secrets.token_hex(3)
    ids = _ids(target, ev, hidden, plain)
    with SessionLocal() as db:
        for d in (target, plain):     # 只让这两条命中：切片正文带上本用例独有的检索词
            for c in db.scalars(select(KbChunk).where(KbChunk.version_id == ids[d].current_version_id)):
                c.text = f"{c.text} zz{tag}"
        h = db.get(KbItem, ids[hidden].id)
        h.classification, h.visible_roles = "restricted", []
        db.add_all([KbItemRelation(from_item_id=ids[ev].id, relation="佐证", to_item_id=ids[target].id),
                    KbItemRelation(from_item_id=ids[hidden].id, relation="佐证", to_item_id=ids[target].id),
                    KbItemRelation(from_item_id=ids[ev].id, relation="细化", to_item_id=ids[plain].id)])
        db.commit()
    consultant = create_user(("consultant",))[0]
    with SessionLocal() as db:
        me = db.scalar(select(User).where(User.username == consultant))
        out = search.search(db, me, f"zz{tag}", limit=20)
    got = {x["doc_id"]: x for x in out["items"]}
    assert target in got and plain in got
    assert [c["doc_id"] for c in got[target]["corroborated_by"]] == [ev]
    assert got[target]["corroborated_by"][0]["title"].startswith("关系测试")
    assert set(got[target]["corroborated_by"][0]) == {"doc_id", "title"}
    assert got[plain]["corroborated_by"] == []       # “细化”不算佐证


# ---- 6.10 知识中心动作表：写什么 / 审计（缺口补齐；其余行的测试名见总成 6.10 验收表） ----

def _last_audit(action: str) -> dict:
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.id.desc())).first()
        assert a is not None
        return json.loads(a.detail or "{}")


def test_ac_kact_03_review_audit_reason_hash_not_text() -> None:
    """AC-kact-03（我的任务 › 认可卡）：结论、理由哈希、条目编号、操作者；不记理由原文。"""
    names = [create_user(r)[0] for r in (("knowledge_expert",), ("knowledge_expert",))]
    reason = f"出处与正文对不上，请补来源 {secrets.token_hex(3)}"
    with SessionLocal() as db:
        author, other = [db.scalar(select(User).where(User.username == n)) for n in names]
        v = rv.new_item(db, author, ItemMeta(layer="L3", domain="OPS", product="GEN", doc_type="MTD", stage="通用",
                                             capabilities=["运营"], visible_roles=["consultant"]),
                        VersionContent(title=f"认可审计 {secrets.token_hex(4)}", body="## 做法\n\n虚拟正文。",
                                       source_type="public", source_detail="公开资料"))
        rv.submit(db, author, v)
        rv.review(db, other, v, "content", "reject", reason)
        doc = v.item.doc_id
    d = _last_audit("kb.review")
    assert d["doc_id"] == doc and d["decision"] == "reject"
    assert d["reason_sha"] == audit.digest(reason) and d["reason_len"] == len(reason)
    assert reason not in json.dumps(d, ensure_ascii=False)
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "kb.review").order_by(AuditLog.id.desc())).first()
        assert a.actor == names[1]


def test_ac_kact_07_archive_audit_ids_hash_and_count(people) -> None:  # noqa: F811
    """AC-kact-07（我的任务 › 归档候选）：180 天零引用才是候选；审计记条目编号清单哈希与条数，不记标题。"""
    tag = secrets.token_hex(4)
    old = _fb_publish(people, f"K1875ARC{tag}")
    with SessionLocal() as db:
        item = db.scalar(select(KbItem).where(KbItem.doc_id == old))
        item.created_at = utcnow() - timedelta(days=200)
        db.commit()
        admin = db.scalar(select(User).where(User.username == people["admin"][0]))
        assert ca.confirm(db, admin, [old])["archived"] == [old]
    d = _last_audit("kb.archive")
    assert d["count"] == 1 and d["ids_sha"] == audit.digest(old) and "K1875ARC" not in json.dumps(d)


def test_ac_kact_08_tradeoff_audit_has_snapshot_id(blocked) -> None:  # noqa: F811
    """AC-kact-08（我的任务 › 立项是否等补齐）：业务负责人决定后审计记决定与立项快照编号。"""
    lead = create_user((PROJECT_LEAD,))
    code, mgr = _dp_create(lead)
    with logged_in_client(app, mgr) as c:
        c.get(f"/api/projects/{code}/kb-precheck")
    with logged_in_client(app, lead) as c:
        assert c.post(f"/api/projects/{code}/kb-precheck/decide", json={"choice": "go"}).status_code == 200
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        snap = db.scalar(select(ProjectConfig.id).where(ProjectConfig.project_id == p.id))
    got = [d for r, d in _dp_audits(code, "project.kb_tradeoff.decide") if r == "allowed"]
    assert got and got[-1]["choice"] == "go" and got[-1]["snapshot_id"] == snap


def test_ac_kact_12_gap_batch_audit_count_ids_hash_and_needs_selection(kb_admin) -> None:  # noqa: F811
    """AC-kact-12（缺口与补齐 › 批量条）：已选 ≥1 才能提交；审计记条数、编号清单哈希、理由哈希，不记理由原文。"""
    c, _ = kb_admin
    assert c.post("/api/kb/gaps/batch", json={"ids": [], "action": "return", "reason": "x"}).status_code in (400, 422)
    ids = sorted(_gap(route="extract", assignee="vx_1875") for _ in range(2))
    reason = "需求定义不清，先退回"
    r = c.post("/api/kb/gaps/batch", json={"ids": ids, "action": "return", "reason": reason})
    assert r.status_code == 200 and sorted(r.json()["done"]) == ids
    d = _last_audit("kb.gap_batch")
    assert d["n"] == 2 and d["ids_sha"] == audit.digest(",".join(str(i) for i in ids))
    assert d["reason_hash"] == audit.digest(reason) and reason not in json.dumps(d, ensure_ascii=False)


def test_ac_kact_17_rollback_audit_batch_and_reason_hash(batch_root, kb_admin) -> None:  # noqa: F811
    """AC-kact-17（知识运营 › 批次“回滚”）：批次已发布才可回滚，填理由；审计记批次号与理由哈希，不记理由原文。"""
    c, _ = kb_admin
    job_id = c.post("/api/kb/batches", json={"kind": "import", "path": "2026-11-samples"}).json()["job_id"]
    _drain()
    reason = "样例批次导错目录，回滚"
    assert c.post(f"/api/kb/batches/{job_id}/rollback", json={"reason": reason}).status_code == 200
    d = next(a for a in reversed(_gap_audits(batches.ROLLBACK_ACTION)) if a["job_id"] == job_id)
    assert d["reason_hash"] == audit.digest(reason) and reason not in json.dumps(d, ensure_ascii=False)
