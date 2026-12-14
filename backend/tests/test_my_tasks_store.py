"""六期 A195（#1439）：“我的任务”来源注册表 + 待办表（迁移 0102）。
读路径只查待办表；业务表有写入只重算依赖它的来源；退回、定位只算本类；项目删除清空待办表；worker 按表版本排刷新任务。"""
import secrets

from sqlalchemy import delete, event, select

from app.core.db import SessionLocal, engine
from app.models import Confirmation, Deliverable, Job, Project, TaskItem, User
from app.project import my_tasks as mt
from app.project import task_store

from .conftest import create_user


def _project() -> tuple[str, int]:
    code = f"TS-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard")
        p.deliverables = [Deliverable(code="D4", title="现状评估报告", status="drafting")]
        db.add(p)
        db.commit()
        return code, p.id


def _pm() -> tuple[User, int]:
    code, pid = _project()
    name, _, _ = create_user(roles=("consultant",), projects={code: "manager"})
    with SessionLocal() as db:
        return db.scalar(select(User).where(User.username == name)), pid


def _sql(fn) -> tuple[object, list[str]]:
    stmts: list[str] = []

    def hook(conn, cursor, statement, *args) -> None:  # noqa: ANN001, ARG001
        stmts.append(statement)

    event.listen(engine, "before_cursor_execute", hook)
    try:
        return fn(), stmts
    finally:
        event.remove(engine, "before_cursor_execute", hook)


def test_registry_names_unique_and_returnable_kinds_have_a_source():
    names = [s.name for s in mt.STORED]
    assert len(names) == len(set(names))
    covered = set().union(*(s.kinds for s in mt.SOURCES if s.kinds))
    assert mt.RETURNABLE - {"kb_review"} <= covered        # 退回只算本类：每个可退回的类别都能找到来源


def test_task_round_trips_through_table():
    t = mt.Task(kind="selfeval", ref_id=3, title="自评包", link="/x", due=mt.date(2026, 12, 20), refs=(1, 2),
                fields=[{"name": "due_date", "label": "截止日", "value": "2026-12-20", "uncertain": False}])
    assert mt._load(mt._dump(t)) == t


def test_warm_read_is_table_only_and_write_recomputes_only_dependent_sources():
    user, pid = _pm()
    with SessionLocal() as db:
        u = db.merge(user)
        first = mt.summary(db, u)                        # 冷：算一遍写进待办表
        assert first["pending"] == 0
        assert mt.refresh(db, u) == 0                    # 刚算过，没有过期的来源
        out, stmts = _sql(lambda: mt.summary(db, u))     # 热：只读待办表
    writes = [s for s in stmts if s.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))]
    assert not writes, writes
    assert len(stmts) <= 20, len(stmts)
    assert out["pending"] == first["pending"]

    with SessionLocal() as db:                           # 业务写入：新开一张确认卡
        db.add(Confirmation(project_id=pid, kind="scope", title="确认值班模式", agent="方案设计 Agent",
                            recommendation="5×8"))
        db.commit()
    with SessionLocal() as db:
        u = db.merge(user)
        have = task_store.rows(db, u.id)
        stale = mt._stale(have, task_store.versions(db), task_store.stamp())
        assert "confirmation" in stale
        assert "kb_alarm" not in stale and "poison" not in stale and len(stale) < len(mt.STORED)   # 只重算读了确认卡表的来源
        out = mt.summary(db, u)
        assert [t.title for t in out["tasks"] if t.kind == "confirmation"] == ["确认值班模式"]
        assert mt.refresh(db, u) == 0


def test_return_and_collect_by_kind_compute_only_that_source(monkeypatch):
    user, pid = _pm()

    def boom(c):  # noqa: ANN001, ARG001
        raise AssertionError("不该算别的来源")

    for i, s in enumerate(mt.SOURCES):
        if s.name != "confirmation":
            monkeypatch.setattr(mt, "SOURCES", mt.SOURCES[:i] + (mt.Source(s.name, boom, s.kinds, s.guard, s.live),)
                                + mt.SOURCES[i + 1:])
    with SessionLocal() as db:
        db.add(Confirmation(project_id=pid, kind="scope", title="只算本类", agent="方案设计 Agent"))
        db.commit()
        got = mt.collect_items(db, db.merge(user), kinds={"confirmation"})
    assert [t.title for t in got] == ["只算本类"]


def test_project_deletion_purges_task_table():
    user, pid = _pm()
    with SessionLocal() as db:
        mt.summary(db, db.merge(user))
        assert db.scalar(select(TaskItem.id).where(TaskItem.user_id == user.id))
        mt.delete_for_project(db, pid)
        db.commit()
        assert db.scalar(select(TaskItem.id)) is None


def test_worker_scan_enqueues_one_refresh_and_job_refreshes(monkeypatch):
    user, _ = _pm()
    monkeypatch.setattr(task_store, "_last", {})
    with SessionLocal() as db:
        db.execute(delete(Job).where(Job.kind == task_store.REFRESH_JOB))
        db.commit()
        assert task_store.scan(db)
        assert task_store.scan(db) is None               # 已有排队的不重复排
        job = db.scalar(select(Job).where(Job.kind == task_store.REFRESH_JOB, Job.status == "queued"))
        from app.services import jobs

        assert jobs.run(db, job) == "done"
        assert db.scalar(select(TaskItem.id).where(TaskItem.user_id == user.id))


def test_api_pages_tasks_but_counts_cover_all():
    from app.main import app

    from .conftest import logged_in_client

    code, pid = _project()
    login = create_user(roles=("consultant",), projects={code: "manager"})
    with SessionLocal() as db:
        db.add_all([Confirmation(project_id=pid, kind="scope", title=f"分页卡 {i}", agent="方案设计 Agent") for i in range(3)])
        db.commit()
    with logged_in_client(app, login) as c:
        full = c.get("/api/my-tasks").json()
        page = c.get("/api/my-tasks?offset=1&limit=1").json()
    assert full["total"] == page["total"] == len(full["tasks"]) >= 3
    assert [t["ref_id"] for t in page["tasks"]] == [full["tasks"][1]["ref_id"]]
    assert page["pending"] == full["pending"]


def test_audit_reads_depend_on_action_and_storage_index_on_ext_name():
    """审计表按动作记依赖（季度评审存档要让卡消失，别的审计不打扰）；对象存储里的模板索引靠 ext 名失效。"""
    from app.core import audit
    from app.project import doc_templates
    from app.services import quarter_review

    name, _, _ = create_user(roles=("consultant", "project_lead"), projects={})
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == name))
        mt.summary(db, u)
        have = task_store.rows(db, u.id)
        deps = mt.json.loads(have["quarter"].deps)
        assert task_store.audit_dep(quarter_review.ACTION) in deps and "audit_logs" not in deps
        assert doc_templates.TASKS_DEP in mt.json.loads(have["tpl_approval"].deps)

        audit.record(db, actor="t", action="auth.login", result="ok")               # 无关审计：不过期
        assert "quarter" not in mt._stale(task_store.rows(db, u.id), task_store.versions(db), task_store.stamp())
        audit.record(db, actor="t", action=quarter_review.ACTION, result="noop")      # 同动作：过期
        task_store.bump({doc_templates.TASKS_DEP})
        stale = mt._stale(task_store.rows(db, u.id), task_store.versions(db), task_store.stamp())
        assert {"quarter", "tpl_approval"} <= stale
