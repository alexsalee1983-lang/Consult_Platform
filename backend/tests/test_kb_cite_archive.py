"""六期 B80（X23）：条目引用次数与最后引用日、180 天零引用归档候选、知识管理员批确认、归档退出检索默认结果、
投料箱“被引用 N 次”、知识健康与指标看板接入（app/kb/cite_archive.py）。"""
import json
import secrets
from datetime import timedelta

from sqlalchemy import select

from app.core.db import SessionLocal, utcnow
from app.kb import cite_archive as ca
from app.kb import labels
from app.kb import search as kb_search
from app.main import app
from app.models import AuditLog, KbItem, KbUpload, KbVersion, User
from app.services import indicators

from .conftest import create_user, logged_in_client
from .test_kb_feedback import _message, _project, _publish, _write, people  # noqa: F401 - people 是 fixture


def _age(doc_id: str, days: int) -> None:
    with SessionLocal() as db:
        item = db.scalar(select(KbItem).where(KbItem.doc_id == doc_id))
        item.created_at = utcnow() - timedelta(days=days)
        db.commit()


def _user(people, key):  # noqa: F811
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == people[key][0]))
        db.expunge(u)
        return u


def _cands() -> set[str]:
    with SessionLocal() as db:
        return {c["doc_id"] for c in ca.candidates(db)}


def _hits(people, q: str, archived: bool = False) -> str:  # noqa: F811
    with SessionLocal() as db:
        return json.dumps(kb_search.search(db, _user(people, "admin"), q, include_archived=archived),
                          ensure_ascii=False)


def test_citations_count_and_last_date(people):  # noqa: F811
    x = _publish(people, f"B80-cite-{secrets.token_hex(4)}")
    code, member = _project()
    _write(code, member, 1, f"现状 [{x}]。", agent="report-writer")
    _write(code, member, 1, f"现状（再写一遍） [{x}]。", agent="report-writer")   # 同一章节只算一次
    _write(code, member, 2, f"建议 [{x}]。", agent="report-writer")
    _write(code, member, 2, f"顾问自己写的 [{x}]。")                             # 顾问写的不算 Agent 引用
    _message(code, member, [x])
    with SessionLocal() as db:
        c = ca.citations(db)[x]
    assert c.count == 3
    assert c.last is not None and abs((c.last - utcnow()).total_seconds()) < 300


def test_candidates_archive_confirm_search_and_restore(people):  # noqa: F811
    tag = secrets.token_hex(4)
    old, used, young = (_publish(people, f"B80ARC{tag} {k}") for k in ("old", "used", "young"))
    _age(old, 200)
    _age(used, 200)
    code, member = _project()
    _write(code, member, 1, f"现状 [{used}]。", agent="report-writer")
    cands = _cands()
    assert old in cands                     # 建条满 180 天、从没被引用
    assert used not in cands                # 近 180 天被引用过
    assert young not in cands               # 建条不满 180 天
    with SessionLocal() as db:              # 180 天后 used 的引用也过期了
        assert used in {c["doc_id"] for c in ca.candidates(db, utcnow() + timedelta(days=181))}

    with SessionLocal() as db:              # 只有知识管理员能确认
        try:
            ca.confirm(db, _user(people, "expert"), [old])
            raise AssertionError("知识专家不该能归档")
        except ca.ArchiveError as e:
            assert e.status == 403
    assert f"{old}" in _hits(people, f"B80ARC{tag}")
    with SessionLocal() as db:
        rep = ca.confirm(db, _user(people, "admin"), [old, used])
    assert rep["archived"] == [old]
    assert rep["skipped"] == [{"doc_id": used, "reason": "不是归档候选"}]
    with SessionLocal() as db:
        assert ca.confirm(db, _user(people, "admin"), [old])["skipped"] == [{"doc_id": old, "reason": "已归档"}]
        a = db.scalars(select(AuditLog).where(AuditLog.action == "kb.archive").order_by(AuditLog.id.desc())).first()
        assert old in a.detail and "B80ARC" not in a.detail          # 只记编号，不记标题
        item = db.scalar(select(KbItem).where(KbItem.doc_id == old))
        labels.sync(db, item)                                        # 标签重写不能把归档状态冲掉
        db.commit()
        assert item.id in labels.archived_ids(db)
        assert not item.retired and db.get(KbVersion, item.current_version_id).status == "published"   # 不删除
    assert old not in _cands()
    assert old not in _hits(people, f"B80ARC{tag}")                  # 退出检索默认结果
    assert old in _hits(people, f"B80ARC{tag}", archived=True)       # 显式要已归档的仍能检到

    with SessionLocal() as db:
        assert old in {x["doc_id"] for x in ca.archived(db)}
        assert ca.summary(db)["archived"] >= 1
        ca.restore(db, _user(people, "admin"), old)
    assert old in _hits(people, f"B80ARC{tag}")
    with SessionLocal() as db:
        try:
            ca.restore(db, _user(people, "admin"), old)
            raise AssertionError("没归档的不能恢复")
        except ca.ArchiveError as e:
            assert e.status == 404


def test_upload_cited_count_in_intake_list(people):  # noqa: F811
    x = _publish(people, f"B80-up-{secrets.token_hex(4)}")
    uploader = create_user(("consultant",))
    with SessionLocal() as db:
        up = KbUpload(object_key=f"kb/b80/{secrets.token_hex(6)}", filename="示范.md", sha256="0" * 64,
                      status="parsed", uploaded_by=uploader[0])
        db.add(up)
        db.flush()
        item = db.scalar(select(KbItem).where(KbItem.doc_id == x))
        db.get(KbVersion, item.current_version_id).upload_id = up.id
        db.commit()
        up_id = up.id
    code, member = _project()
    _write(code, member, 1, f"现状 [{x}]。", agent="report-writer")
    _message(code, member, [x])
    rows = logged_in_client(app, uploader).get("/api/kb/intake").json()
    assert next(r for r in rows if r["id"] == up_id)["cited"] == 2


def test_api_permissions_and_health(people):  # noqa: F811
    x = _publish(people, f"B80-api-{secrets.token_hex(4)}")
    _age(x, 200)
    consultant = logged_in_client(app, create_user(("consultant",)))
    assert consultant.get("/api/kb/archive/candidates").status_code == 403
    assert consultant.post("/api/kb/archive", json={"doc_ids": [x]}).status_code == 403
    expert = logged_in_client(app, people["expert"])
    assert x in {c["doc_id"] for c in expert.get("/api/kb/archive/candidates").json()["items"]}
    assert expert.post("/api/kb/archive", json={"doc_ids": [x]}).status_code == 403
    admin = logged_in_client(app, people["admin"])
    assert admin.post("/api/kb/archive", json={"doc_ids": [x]}).json()["archived"] == [x]
    assert x in {c["doc_id"] for c in admin.get("/api/kb/archive").json()["items"]}
    assert admin.get("/api/kb/stats").json()["archive"]["archived"] >= 1
    assert admin.post(f"/api/kb/archive/{x}/restore").json() == {"doc_id": x, "archived": False}
    with SessionLocal() as db:
        now = utcnow()
        m = next(m for m in indicators.compute(db, now - timedelta(days=30), now)["metrics"]
                 if m["key"] == "archive_candidates")
    assert m["category"] == "知识" and m["target"] == "不判红绿" and m["value"] >= 1


def test_archive_candidates_card_for_knowledge_admin(people):  # noqa: F811
    """#1150 D24：有归档候选时给知识管理员出一张“归档候选”批卡，入口 /kb/gaps?kind=archive；知识专家不出卡。"""
    x = _publish(people, f"D24-card-{secrets.token_hex(4)}")
    _age(x, 200)
    from app.project import my_tasks as mt

    def cards(user: tuple) -> list:
        with SessionLocal() as db:
            u = db.scalar(select(User).where(User.username == user[0]))
            return [t for t in mt.collect_items(db, u) if t.kind == "kb_archive"]

    got = cards(people["admin"])                                     # 不按轮转收窄（共享库里知识管理员多）
    assert len(got) == 1 and got[0].link == "/kb/gaps?kind=archive" and got[0].domain == "knowledge"
    assert "条" in got[0].title and x not in got[0].title             # 只给条数，不列条目
    assert not cards(people["expert"])
    admin = logged_in_client(app, people["admin"])
    admin.post("/api/kb/archive", json={"doc_ids": sorted(_cands())})
    assert not _cands() and not cards(people["admin"])               # 处理完卡自动消失
    assert not [t for t in admin.get("/api/my-tasks").json()["tasks"] if t["kind"] == "kb_archive"]


def test_candidate_count_same_as_candidates(people):  # noqa: F811
    """#1403：我的任务、指标看板只取候选数（窗口内引用、只读编号与建条时间），与候选清单同口径。"""
    tag = secrets.token_hex(4)
    old, used, chat, young = (_publish(people, f"C1403{tag} {k}") for k in ("old", "used", "chat", "young"))
    for x in (old, used, chat):
        _age(x, 200)
    code, member = _project()
    _write(code, member, 1, f"现状 [{used}]。", agent="report-writer")
    _message(code, member, [chat])
    with SessionLocal() as db:
        for now in (None, utcnow() + timedelta(days=10), utcnow() + timedelta(days=181), utcnow() + timedelta(days=400)):
            cands = {c["doc_id"] for c in ca.candidates(db, now)}
            assert ca.candidate_count(db, now) == len(cands), now
            assert ca.summary(db, now)["candidates"] == len(cands)
        cands = {c["doc_id"] for c in ca.candidates(db)}
        assert old in cands and used not in cands and chat not in cands and young not in cands
