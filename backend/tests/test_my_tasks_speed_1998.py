"""#1998（60-v10 对齐）：“我的任务”提速与分页计数。造 500 条任务（SQLite 基准）：
limit=30 首屏 < 1 秒；过期时读请求不当场重算，只排 tasks.refresh、先给旧数据并标“刷新中”；
summary 排序结果按人缓存（键含待办表版本号）；分页响应带全量计数（今天 / 本周 / 以后 / 逾期 / 本周已完成）。"""
import secrets
import time
from collections.abc import Iterator

import pytest
from sqlalchemy import delete, select, update

from app.core.db import SessionLocal
from app.models import Confirmation, Deliverable, Job, Project, User
from app.project import my_tasks as mt
from app.project import task_store

from .conftest import create_user

N = 500


@pytest.fixture
def fast(monkeypatch) -> Iterator[None]:
    """打开 #1998 的读路径：过期先给旧数据、排序结果缓存（conftest 默认关）。"""
    from app.core.config import get_settings

    monkeypatch.setenv("TASKS_READ_STALE", "true")
    monkeypatch.setenv("TASKS_SUMMARY_CACHE_SECONDS", "60")
    get_settings.cache_clear()
    mt._SUMMARY.clear()
    yield
    monkeypatch.delenv("TASKS_READ_STALE")
    monkeypatch.delenv("TASKS_SUMMARY_CACHE_SECONDS")
    get_settings.cache_clear()
    mt._SUMMARY.clear()


def _jobs(user_id: int) -> int:
    with SessionLocal() as db:
        return len(list(db.scalars(select(Job.id).where(Job.kind == task_store.REFRESH_JOB, Job.status == "queued",
                                                        Job.payload == f'{{"user_id": {user_id}}}'))))


def _run_refresh() -> None:
    from app.services import jobs

    with SessionLocal() as db:
        for job in list(db.scalars(select(Job).where(Job.kind == task_store.REFRESH_JOB, Job.status == "queued"))):
            assert jobs.run(db, job) == "done"


def _pm(n: int = 0) -> tuple[User, int, tuple]:
    code = f"SP-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard")
        p.deliverables = [Deliverable(code="D4", title="现状评估报告", status="drafting")]
        db.add(p)
        db.commit()
        pid = p.id
        db.add_all([Confirmation(project_id=pid, kind="scope", title=f"提速卡 {i}", agent="方案设计 Agent",
                                 recommendation="5×8") for i in range(n)])
        db.commit()
    login = create_user(roles=("consultant",), projects={code: "manager"})
    with SessionLocal() as db:
        return db.scalar(select(User).where(User.username == login[0])), pid, login


def _t(fn) -> tuple[object, float]:
    t0 = time.perf_counter()
    out = fn()
    return out, time.perf_counter() - t0


def test_bench_500_tasks_first_screen_under_one_second(fast, monkeypatch):
    from app.services import jobs

    monkeypatch.setattr(jobs, "_wake", lambda: None)     # 测试环境 Redis 不通，Windows 上连接超时约 1 秒，与读路径无关
    from app.main import app

    from .conftest import logged_in_client

    user, pid, login = _pm(N)
    with SessionLocal() as db:
        u = db.merge(user)
        have = task_store.rows(db, u.id)
        cur, st = task_store.versions(db), task_store.stamp()
        _, t_re = _t(lambda: mt._recompute(db, u, {s.name for s in mt.STORED}, have, cur, st))
        _, t_st = _t(lambda: mt.stored(db, u))
        s, t_sum = _t(lambda: mt.summary(db, u))
        _, t_sum2 = _t(lambda: mt.summary(db, u))
    with SessionLocal() as db:                           # 业务写入后：读请求不当场重算（排刷新），先给旧数据
        db.add(Confirmation(project_id=pid, kind="scope", title="写入后", agent="方案设计 Agent"))
        db.commit()
    with SessionLocal() as db:
        s2, t_stale = _t(lambda: mt.summary(db, db.merge(user)))
        _, t_stale2 = _t(lambda: mt.summary(db, db.merge(user)))
    assert s2["refreshing"] and len(s2["tasks"]) == len(s["tasks"])
    _run_refresh()
    assert len(s["tasks"]) >= N
    with logged_in_client(app, login) as c:
        c.get("/api/my-tasks?limit=30")
        r, t_api = _t(lambda: c.get("/api/my-tasks?limit=30"))
        rb, t_brief = _t(lambda: c.get("/api/my-tasks?limit=30&brief=true"))
    print(f"\n#1998 基准（{N} 条）：_recompute {t_re:.3f}s  stored {t_st:.3f}s  summary {t_sum:.3f}s / 再取（缓存）{t_sum2:.3f}s  写入后读（先给旧数据、排刷新）{t_stale:.3f}s / 再读 {t_stale2:.3f}s"
          f"  API limit=30 {t_api:.3f}s  brief {t_brief:.3f}s")
    assert r.status_code == 200 and len(r.json()["tasks"]) == 30 and r.json()["total"] >= N
    assert t_api < 1.0 and t_stale < 1.0


def test_stale_read_serves_old_data_and_queues_one_refresh_for_me(fast):
    user, pid, _ = _pm(2)
    with SessionLocal() as db:
        first = mt.summary(db, db.merge(user))           # 从没算过：当场算
    assert not first["refreshing"] and first["counts"]["total"] == 2
    with SessionLocal() as db:
        db.add(Confirmation(project_id=pid, kind="scope", title="新开的卡", agent="方案设计 Agent"))
        db.commit()

    def boom(*a, **k):  # noqa: ANN002, ANN003
        raise AssertionError("读请求不该当场重算过期的来源")

    real = mt._recompute
    mt._recompute = boom
    try:
        with SessionLocal() as db:
            out = mt.summary(db, db.merge(user))
            again = mt.summary(db, db.merge(user))
    finally:
        mt._recompute = real
    assert out["refreshing"] and again["refreshing"]
    assert "新开的卡" not in [t.title for t in out["tasks"]]
    assert _jobs(user.id) == 1                           # 已在排队的不重复排
    _run_refresh()
    with SessionLocal() as db:
        out = mt.summary(db, db.merge(user))
    assert not out["refreshing"] and "新开的卡" in [t.title for t in out["tasks"]]
    assert _jobs(user.id) == 0


def test_worker_scan_not_blocked_by_single_user_refresh(fast, monkeypatch):
    user, _, _ = _pm(0)
    monkeypatch.setattr(task_store, "_last", {})
    with SessionLocal() as db:
        db.execute(delete(Job).where(Job.kind == task_store.REFRESH_JOB))
        db.commit()
        assert task_store.request(db, user.id)
        assert task_store.request(db, user.id) is None
        assert task_store.scan(db)                       # 单人刷新排着，全量照排
        assert task_store.request(db, user.id + 1) is None   # 全量排着，别人也不再单排
    _run_refresh()


def test_summary_cached_until_versions_change(fast):
    user, pid, _ = _pm(3)
    calls: list[int] = []
    real = mt._summary

    def spy(*a, **k):  # noqa: ANN002, ANN003
        calls.append(1)
        return real(*a, **k)

    mt._summary = spy
    try:
        with SessionLocal() as db:
            a = mt.summary(db, db.merge(user))
            b = mt.summary(db, db.merge(user))
        assert len(calls) == 1 and [t.ref_id for t in a["tasks"]] == [t.ref_id for t in b["tasks"]]
        b["tasks"].clear()                               # 调用方改返回的列表不污染缓存
        with SessionLocal() as db:
            assert len(mt.summary(db, db.merge(user))["tasks"]) == 3
            db.execute(update(Confirmation).where(Confirmation.project_id == pid).values(title="改了标题"))
            db.commit()
        with SessionLocal() as db:
            mt.summary(db, db.merge(user))                # 确认卡表版本变了：重排（来源过期，排刷新）
        assert len(calls) == 2
        _run_refresh()
        with SessionLocal() as db:
            out = mt.summary(db, db.merge(user))          # 刷新后待办表行变了：再重排
        assert len(calls) == 3 and {t.title for t in out["tasks"]} == {"改了标题"}
    finally:
        mt._summary = real


def test_page_counts_cover_all_and_done_this_week_is_real(fast):
    from app.main import app

    from .conftest import logged_in_client

    user, pid, login = _pm(4)
    with SessionLocal() as db:
        db.execute(update(Confirmation).where(Confirmation.project_id == pid, Confirmation.title == "提速卡 0")
                   .values(remind_stage=1))              # 一张已超时提醒 = 逾期
        db.commit()
    with logged_in_client(app, login) as c:
        full = c.get("/api/my-tasks").json()
        page = c.get("/api/my-tasks?limit=2&brief=true").json()
        n = full["counts"]
        assert page["counts"] == n and len(page["tasks"]) == 2
        assert n["total"] == len(full["tasks"]) == 4 and n["today"] + n["week"] + n["later"] == n["total"]
        assert n["overdue"] == sum(t["overdue"] for t in full["tasks"]) >= 1
        assert n["done_this_week"] == 0
        assert all(not t["fields"] and not t["items"] and not t["card"] for t in page["tasks"])
        with SessionLocal() as db:                       # 办掉两张
            db.execute(update(Confirmation).where(Confirmation.project_id == pid,
                                                  Confirmation.title.in_(["提速卡 1", "提速卡 2"])).values(status="decided"))
            db.commit()
        assert c.get("/api/my-tasks?limit=2").json()["refreshing"]   # 读请求排刷新，worker 刷完再读
        _run_refresh()
        after = c.get("/api/my-tasks?limit=2").json()
    assert after["counts"]["done_this_week"] == 2 and after["counts"]["total"] == 2
    with SessionLocal() as db:                           # 待办表里本周已完成那一行不当来源读
        assert mt.DONE in task_store.rows(db, user.id)
        assert all(t.kind == "confirmation" for t in mt.stored(db, db.merge(user)))
