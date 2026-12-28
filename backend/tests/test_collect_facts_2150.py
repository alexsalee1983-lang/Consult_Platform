"""issue 2150 A（负责人 12-24 选 1）：回收完成关口放行后，平台经 jobs.enqueue 排一次只生成 D3 的运行。

- 顾问已手写 D1 也照样生成 D3（autoflow 的“有正文就不发起”不挡这一条）；D4 等其他交付件不动；
- 只跑写 D3 的那一步，运行结束为 done；
- 可重复执行：任务重放、D3 已有正文、已有未结束的运行都不再发起。
虚拟客户数据。
"""
import json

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


# ---- issue 2202（e2e #1963 第 3 轮）：放行后 D3 没生成且看不到原因 ----
# 根因：项目没有任何访谈纪要、已上传资料（必需资料全标“替代 / 已收未传”）时，只生成 D3 的运行停在“证据不足”卡上，
# D3 一直 not_started；之后再排任务 facts_skip 返回 active_run 静默跳过。改为：不发起落审计、D3 页给一行原因。

def _detail(c, code: str) -> dict:
    r = c.get(f"/api/projects/{code}/deliverables/D3")
    assert r.status_code == 200
    return r.json()


def test_no_evidence_release_shows_waiting_card_on_d3(monkeypatch, model):  # noqa: F811
    code = _new_project()
    with logged_in_client(app, create_user(("consultant",), {code: "manager"})) as pm:
        assert _detail(pm, code)["facts_hint"] == ""            # 没放行：不提示
        _all_ok(monkeypatch)
        assert pm.post(f"/api/projects/{code}/collect/release").status_code == 200
        _work()
        assert _runs(code) == [(runs.FACTS_ONLY, "waiting", "", ["facts"])]
        hint = _detail(pm, code)["facts_hint"]
        assert "证据不足" in hint and "确认卡" in hint            # 说清卡在哪：等“证据不足”确认卡


def test_skip_is_audited_and_hinted(monkeypatch, model):  # noqa: F811
    from app.models import AuditLog

    code = _new_project()
    pm_acct = create_user(("consultant",), {code: "manager"})
    pm_user = pm_acct[0]
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add(AgentRun(project_id=p.id, chain="standard", status="running", step_index=1, waiting_cards=[],
                        card_ids=[], created_by=pm_user))
        db.commit()
        u = db.scalar(select(User).where(User.username == pm_user))
        assert runs.start_facts(db, u, p, trigger="collect_release") is None
    with SessionLocal() as db:
        rows = list(db.scalars(select(AuditLog).where(AuditLog.project_code == code, AuditLog.action == "run.start")))
        assert [(r.result, json.loads(r.detail).get("reason"), json.loads(r.detail).get("only")) for r in rows] == [
            ("skipped", "active_run", "D3")]
    _all_ok(monkeypatch)
    with logged_in_client(app, pm_acct) as pm:
        assert pm.post(f"/api/projects/{code}/collect/release").status_code == 200
        assert "运行中" in _detail(pm, code)["facts_hint"]


def test_hint_queued_skip_failed_cancelled(monkeypatch, model):  # noqa: F811
    """放行后 D3 页一行说明的其余几种：排队中、不发起的原因、上次运行失败、已取消。"""
    import datetime as dt

    code = _new_project()
    pm_acct = create_user(("consultant",), {code: "manager"})
    _all_ok(monkeypatch)
    with logged_in_client(app, pm_acct) as pm:
        assert pm.post(f"/api/projects/{code}/collect/release").status_code == 200
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert runs.facts_hint(db, p) == "回收完成关口已放行，事实清单运行排队中"
        p.accepted_on = dt.date(2026, 12, 1)
        db.commit()
        assert runs.facts_hint(db, p).endswith("项目已结束")
        p.accepted_on = None
        run = AgentRun(project_id=p.id, chain=runs.FACTS_ONLY, status="failed", step_index=0, waiting_cards=[],
                       card_ids=[], created_by=pm_acct[0], error="模型超时")
        db.add(run)
        db.commit()
        assert runs.facts_hint(db, p) == "事实清单运行失败：模型超时"
        run.status = "cancelled"
        db.commit()
        assert "已取消" in runs.facts_hint(db, p)


def test_e2e_seed_collect_has_evidence_for_d3(monkeypatch, model, capsys):  # noqa: F811
    """e2e 分段种子 collect 段补一条虚拟现场观察：段 4 起跑时 D3 能由事实清单运行生成。"""
    from .test_e2e_seed_a256 import _run as seed

    from app.project import kb_precheck
    monkeypatch.setattr(kb_precheck, "view", lambda db, p, pre=None: {
        "tradeoff": {"blocked": 2, "chapters": [], "gaps": 2, "expected_by": None, "undated": 2, "late": True},
        "need_by": "2027-03-01", "chapters": [], "gaps": []})
    pm = create_user(("consultant",), {})[0]
    lead = create_user(("consultant", "project_lead"), {})[0]
    rc, out = seed(capsys, "collect", pm, lead)
    assert rc == 0, out
    _work()
    assert _runs(out["project"]) == [(runs.FACTS_ONLY, "done", "", ["facts"])]
    assert _bodies(out["project"], "D3")


# ---- issue 2301（#2263-6）：D3 只读，评审有“重要”项不能带着签，项目经理重新生成 ----

def test_manager_regenerates_d3_with_body(monkeypatch, model):  # noqa: F811
    code = _new_project()
    member = create_user(("consultant",), {code: "member"})
    with logged_in_client(app, create_user(("consultant",), {code: "manager"})) as pm:
        _note(pm, code)
        _all_ok(monkeypatch)
        assert pm.post(f"/api/projects/{code}/collect/release").status_code == 200
        _work()
        assert _bodies(code, "D3") and len(_runs(code)) == 1
        with logged_in_client(app, member) as m:          # 只有项目经理能重新生成
            assert m.post(f"/api/projects/{code}/runs/facts").status_code == 403
        r = pm.post(f"/api/projects/{code}/runs/facts")    # 已有正文也重新发起只生成 D3 的运行
        assert r.status_code == 202 and r.json()["chain"] == runs.FACTS_ONLY
        r2 = pm.post(f"/api/projects/{code}/runs/facts")   # 上一次还没结束：409 带原因
        assert r2.status_code == 409 and "没结束" in r2.json()["detail"]
        _work()
        assert [x[:2] for x in _runs(code)] == [(runs.FACTS_ONLY, "done"), (runs.FACTS_ONLY, "done")]
        with SessionLocal() as db:
            p = db.scalar(select(Project).where(Project.code == code))
            p_d3 = next(d for d in p.deliverables if d.code == "D3")
            p_d3.status = "signed"
            db.commit()
        r = pm.post(f"/api/projects/{code}/runs/facts")    # 已签署不再重新生成
        assert r.status_code == 409 and "已签署" in r.json()["detail"]
