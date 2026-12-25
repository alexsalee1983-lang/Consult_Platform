"""issue 2150 A（负责人 12-24 选 1）：回收完成关口放行后，平台经 jobs.enqueue 排一次只生成 D3 的运行。

- 顾问已手写 D1 也照样生成 D3（autoflow 的“有正文就不发起”不挡这一条）；D4 等其他交付件不动；
- 只跑写 D3 的那一步，运行结束为 done；
- 可重复执行：任务重放、D3 已有正文、已有未结束的运行都不再发起。
虚拟客户数据。
"""
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AgentRun, Project, User
from app.project import collect_summary, runs
from app.services import jobs

from .conftest import create_user, logged_in_client
from .test_collect_release_1816 import _all_ok
from .test_runs import _bodies, _new_project, _note, model  # noqa: F401  model 是 fixture


def _work() -> None:
    with SessionLocal() as db:
        while jobs.run_once(db, "test-worker", kinds=[runs.FACTS_JOB, runs.JOB_KIND]):
            pass


def _runs(code: str) -> list[tuple[str, str, str, list[str]]]:
    """(chain, status, error, 步骤) 列表。"""
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        return [(r.chain, r.status, r.error, [s.step for s in r.steps])
                for r in db.scalars(select(AgentRun).where(AgentRun.project_id == p.id).order_by(AgentRun.id))]


def test_release_generates_only_d3_even_with_d1_written(monkeypatch, model):  # noqa: F811
    code = _new_project()
    with logged_in_client(app, create_user(("consultant",), {code: "manager"})) as pm:
        _note(pm, code)
        d1 = f"/api/projects/{code}/deliverables/D1"
        assert pm.put(f"{d1}/outline", json={"titles": ["项目范围"]}).status_code in (200, 201)
        assert pm.put(f"{d1}/sections/1", json={"body": "范围：SOC 运营体系 [推断]"}).status_code in (200, 201)
        _all_ok(monkeypatch)
        assert pm.post(f"/api/projects/{code}/collect/release").status_code == 200
        _work()
        rs = _runs(code)
        assert rs == [(runs.FACTS_ONLY, "done", "", ["facts"])]
        assert _bodies(code, "D3") and _bodies(code, "D4") == []
        assert "交付链第 4 步" not in str(model.requests)


def test_facts_job_is_idempotent(monkeypatch, model):  # noqa: F811
    code = _new_project()
    pm_user = create_user(("consultant",), {code: "manager"})[0]
    with logged_in_client(app, create_user(("consultant",), {code: "manager"})) as pm:
        _note(pm, code)
        _all_ok(monkeypatch)
        assert pm.post(f"/api/projects/{code}/collect/release").status_code == 200
        with SessionLocal() as db:   # 同一任务排了两次（重放）
            jobs.enqueue(db, runs.FACTS_JOB, {"project": code, "by": pm_user}, created_by=pm_user, project_code=code)
        _work()
        assert len(_runs(code)) == 1
        with SessionLocal() as db:   # D3 已有正文：再排也不发起
            p = db.scalar(select(Project).where(Project.code == code))
            assert runs.facts_skip(db, p) == "has_body"
            u = db.scalar(select(User).where(User.username == pm_user))
            assert runs.start_facts(db, u, p) is None
        assert len(_runs(code)) == 1


def test_facts_job_skips_non_manager_and_active_run(monkeypatch, model):  # noqa: F811
    code = _new_project()
    member = create_user(("consultant",), {code: "member"})[0]
    with SessionLocal() as db:
        jobs.enqueue(db, runs.FACTS_JOB, {"project": code, "by": member}, created_by=member, project_code=code)
    _work()
    assert _runs(code) == []
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add(AgentRun(project_id=p.id, chain="standard", status="waiting", step_index=1, waiting_cards=[],
                        card_ids=[], created_by=member))
        db.commit()
        assert runs.facts_skip(db, p) == "active_run"
    assert collect_summary.RELEASE_KEY
