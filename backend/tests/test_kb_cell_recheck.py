"""走查 C5（总成 v3.5 第四节“完成”行）：知识卡认可 / 通过后单格增量重算——只重算受影响检查点，变好关卡，没变好退回并写明原因。"""
import json
import secrets
from datetime import timedelta

from sqlalchemy import select

from app.core.db import SessionLocal, utcnow
from app.kb import cell_recheck as cr
from app.kb import reconcile as rc
from app.kb import review as rv
from app.kb.items import ItemMeta, VersionContent
from app.models import Job, User
from app.project import my_tasks as mt
from app.services import jobs

from .conftest import create_user


def _slot(cp: str, layer: str = "实践", typ: str = "PIT", **kw) -> dict:
    return {"id": f"{layer}-{cp}", "checkpoint": cp, "layer": layer, "type": typ, **kw}


DEMANDS = {"X": rc.Demand("X", chapters={"X.D1.ch1": [_slot("X.A.01.a"), _slot("X.A.01.b")],
                                         "X.D1.ch2": [_slot("X.B.02.a"), _slot("X.C.03.a")]},
                          all_chapters={"X.D1.ch1", "X.D1.ch2"})}


def _inputs() -> dict:
    return {"clauses": lambda ref, ind, jur: [], "frameworks": {}, "rules": rc.load_rules(), "notfound": frozenset()}


def _s(i: int, ctl: str, grade: str = "usable", **kw) -> rc.Supply:
    return rc.Supply(i, (ctl.upper(),), "PIT", grade=grade, verified=True, **kw)   # 供给侧编号入库即大写


def test_affected_only_slots_under_item_checkpoints():
    assert [s["checkpoint"] for _, s in cr.affected(DEMANDS, ["x.a.01"])] == ["X.A.01.a", "X.A.01.b"]
    assert [s["checkpoint"] for _, s in cr.affected(DEMANDS, ["X.B.02.a"])] == ["X.B.02.a"]
    assert cr.affected(DEMANDS, []) == [] and cr.affected(DEMANDS, ["Y.Z.09"]) == []


def test_diff_judges_only_affected_checkpoints(monkeypatch):
    seen: list[str] = []
    real = rc.judge_slot

    def spy(slot, *a, **kw):
        seen.append(slot["checkpoint"])
        return real(slot, *a, **kw)

    monkeypatch.setattr(rc, "judge_slot", spy)
    slots = cr.affected(DEMANDS, ["X.A.01"])
    after = [_s(1, "X.A.01")]
    out = cr.diff(slots, [], after, [("通用", "CN")], _inputs())
    assert set(seen) == {"X.A.01.a", "X.A.01.b"}                 # 不碰 X.B.02、X.C.03 的格子
    assert len(seen) == 4                                         # 2 槽位 × 前后各一次 × 1 组合
    assert out["result"] == "better" and out["improved"] == 2 and out["slots"] == 2


def test_diff_same_with_reason_and_notfound():
    slots = cr.affected(DEMANDS, ["X.A.01.a"])
    weak = [_s(1, "X.A.01.a", grade="candidate")]                  # 等级不够：发布后仍不可信
    out = cr.diff(slots, weak, weak, [("通用", "CN")], _inputs())
    assert out == {"result": "same", "reason": "untrusted", "slots": 1, "improved": 0}
    ok = [_s(1, "X.A.01.a")]
    assert cr.diff(slots, ok, ok, [("通用", "CN")], _inputs())["result"] == "better"   # 本来就可写：没有可补的，关卡
    assert cr.diff([], [], ok, [("通用", "CN")], _inputs())["reason"] == "notfound"     # 没挂到槽位：去挂载


def _job(me: str, item: int, result: str | None, status: str = jobs.DONE, days: int = 0) -> int:
    p = {"version": 7, "item": item, "prev": None, "doc": f"KB-T-{item}"}
    if result:
        p.update(result=result, reason="untrusted" if result == "same" else "", slots=1, improved=0)
    with SessionLocal() as db:
        j = Job(kind=cr.KIND, payload=json.dumps(p), status=status, created_by=me,
                finished_at=utcnow() - timedelta(days=days) if status == jobs.DONE else None)
        db.add(j)
        db.commit()
        return j.id


def test_rechecking_and_returned_cards():
    me = f"c5-{secrets.token_hex(3)}"
    item = 900000 + secrets.randbelow(10000)
    q = _job(me, item, None, status=jobs.QUEUED)
    bad = _job(me, item + 1, "same")
    _job(me, item + 2, "same", days=cr.KEEP_DAYS + 1)               # 太久的不再挂
    _job(me, item + 3, "same")
    _job(me, item + 3, "better")                                    # 同一条目后来变好了：收
    _job("someone-else", item + 4, "same")
    with SessionLocal() as db:
        assert cr.rechecking(db, me) == [{"job": q, "doc_id": f"KB-T-{item}"}]
        assert [j.id for j, _ in cr.returned(db, me)] == [bad]
        cards = mt._kb_recheck(db, me)
    assert [(c.kind, c.ref_id) for c in cards] == [("kb_recheck", bad)]
    assert "不可信" in cards[0].situation and cards[0].domain == "knowledge" and cards[0].group == "exception"


def test_handler_writes_result_into_payload(monkeypatch):
    me = f"c5-{secrets.token_hex(3)}"
    jid = _job(me, 1, None, status=jobs.RUNNING)
    monkeypatch.setattr(cr, "recheck", lambda db, p: {"result": "same", "reason": "stale", "slots": 2, "improved": 0})
    cr._run({"version": 7, "item": 1, "prev": None, "doc": "KB-T-1"},
            jobs.JobContext(job_id=jid, kind=cr.KIND, attempt=1, project_code="", created_by=me))
    with SessionLocal() as db:
        p = json.loads(db.get(Job, jid).payload)
    assert p["result"] == "same" and p["reason"] == "stale" and p["doc"] == "KB-T-1"


def test_review_approve_queues_cell_recheck():
    names = [create_user(r)[0] for r in (("knowledge_expert",), ("knowledge_expert",), ("knowledge_admin",))]
    with SessionLocal() as db:
        expert, expert2, admin = [db.scalar(select(User).where(User.username == n)) for n in names]
        v = rv.new_item(db, expert, ItemMeta(layer="L2", domain="OPS", product="GEN", doc_type="REF", stage="通用",
                                             capabilities=["运营"], visible_roles=["consultant"],
                                             control_ids=[f"C5-{secrets.token_hex(3).upper()}"]),
                        VersionContent(title=f"单格重算 {secrets.token_hex(4)}", body="## 样例\n\n应集中分析。",
                                       source_type="public", source_detail="公开资料", ref_document="重算测试标准",
                                       ref_version="2019", ref_status="current"))
        rv.submit(db, expert, v)
        rv.review(db, expert2, v, "content", "approve")
        rv.review(db, admin, v, "compliance", "approve")
        assert v.status == "published"
        mine = cr.rechecking(db, admin.username)
        assert [m["doc_id"] for m in mine] == [v.item.doc_id]
        job = db.get(Job, mine[0]["job"])
        payload = json.loads(job.payload)
        assert payload["version"] == v.id and payload["prev"] is None
        cr._run(payload, jobs.JobContext(job_id=job.id, kind=cr.KIND, attempt=1, project_code="",
                                         created_by=admin.username))
        db.expire_all()
        assert json.loads(db.get(Job, job.id).payload)["reason"] == "notfound"   # 新控制项没有槽位落到：去挂载
