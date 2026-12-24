"""五期 F7：回归评测门（模型、检索参数改动先评测、不降才生效；md、产品配置变更自动补跑，退化切回基线并记 F3 台账）。"""
import pytest
from sqlalchemy import delete, select

from app.agents import evalgate
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.main import app
from app.models import QualityIncident, RuntimeConfigItem, RuntimeConfigVersion
from app.services import eval_gate, jobs, runtime_config
from .conftest import create_user, logged_in_client

BASE = "/api/admin/config-registry/runtime"
APPROVALS = "/api/settings/approvals"   # 六期 C2：敏感项改由咨询业务负责人在审批卡上批
GOOD = eval_gate.Metrics(cases=10, agent_pass_rate=1.0, redline_failed=0, kb_accuracy=0.95)


@pytest.fixture(autouse=True)
def _clean():
    def wipe():
        with SessionLocal() as db:
            db.execute(delete(RuntimeConfigItem))
            db.execute(delete(RuntimeConfigVersion))
            db.commit()
        runtime_config.reset_process_state()

    wipe()
    yield
    wipe()


@pytest.fixture
def gate(monkeypatch):
    """开门、配评测账号，评测本身换成可控的假结果（真模型评测交测试机攒批跑）。"""
    name = create_user(("knowledge_admin",))[0]
    s = get_settings()
    monkeypatch.setattr(s, "regression_gate", True)
    monkeypatch.setattr(s, "regression_gate_as", name)
    state = {"metrics": GOOD, "seen": []}

    def fake(db, user, job_id=None):
        state["seen"].append(get_settings().kb_vector_min_similarity)
        return state["metrics"]

    monkeypatch.setattr(eval_gate, "measure", fake)
    with SessionLocal() as db:       # 每个测试自己立一条基线（审计只追加，最近一条通过的就是基线）
        fp, agents = eval_gate.fingerprint(db)
        eval_gate._record(db, eval_gate.PASSED, fp, agents, GOOD, trigger="test")
    return state


@pytest.fixture
def admins():
    a = logged_in_client(app, create_user(("sys_admin",)))
    b = logged_in_client(app, create_user(("project_lead",)))
    yield a, b
    a.__exit__(None, None, None)
    b.__exit__(None, None, None)


def _work() -> None:
    with SessionLocal() as db:
        while jobs.run_once(db, "test-worker", kinds=[eval_gate.JOB]):
            pass


def test_majority_cases_redline_strict():
    rep = [{"results": [{"id": "a", "passed": True}, {"id": "r", "passed": True, "kind": "redline"}]},
           {"results": [{"id": "a", "passed": True}, {"id": "r", "passed": False, "kind": "redline"}]},
           {"results": [{"id": "a", "passed": False}, {"id": "r", "passed": True, "kind": "redline"}]}]
    votes = evalgate.majority_cases(rep)
    assert votes["a"][0] is True and votes["r"][0] is False and votes["r"][1] is True
    assert evalgate.majority(rep)[0] is False


def test_regressions_compare_against_baseline():
    base = {"metrics": {"agent_pass_rate": 0.9, "redline_failed": 0, "kb_accuracy": 0.9}, "failed": ["x"]}
    assert eval_gate.regressions(eval_gate.Metrics(agent_pass_rate=0.9, kb_accuracy=0.92, failed=["x"]), base) == []
    worse = eval_gate.regressions(eval_gate.Metrics(agent_pass_rate=0.8, redline_failed=1, kb_accuracy=0.9,
                                                    failed=["x", "y"]), base)
    assert len(worse) == 3 and "y" in worse[-1]
    assert eval_gate.regressions(eval_gate.Metrics(agent_pass_rate=0.1), None) == []   # 没有基线：本次即基线


def test_gate_off_applies_immediately(admins):
    a, _ = admins
    r = a.post(BASE, json={"reason": "调门槛", "values": {"kb_vector_min_similarity": 0.62}})
    assert r.json()["status"] == "applied"


def test_retrieval_change_waits_for_eval_then_applies(admins, gate):
    a, _ = admins
    before = get_settings().kb_vector_min_similarity
    r = a.post(BASE, json={"reason": "调门槛", "values": {"kb_vector_min_similarity": 0.63}})
    assert r.status_code == 201 and r.json()["status"] == "pending"
    assert get_settings().kb_vector_min_similarity == before          # 评测前不生效
    _work()
    assert gate["seen"] == [0.63]                                      # 评测时套的是候选配置
    assert get_settings().kb_vector_min_similarity == 0.63
    with SessionLocal() as db:
        v = db.get(RuntimeConfigVersion, r.json()["id"])
        assert v.status == "applied" and v.decided_by == eval_gate.ACTOR
        assert eval_gate.passed_for(db, v.id) == eval_gate.PASSED
        assert eval_gate.baseline(db)["version"] == v.id               # 通过的结论成为新基线


def test_regression_blocks_change_and_registers_incident(admins, gate):
    a, _ = admins
    before = get_settings().kb_vector_min_similarity
    gate["metrics"] = eval_gate.Metrics(cases=10, agent_pass_rate=0.8, redline_failed=0, kb_accuracy=0.95,
                                        failed=["SOC-G1", "SOC-G2"])
    r = a.post(BASE, json={"reason": "调门槛", "values": {"kb_vector_min_similarity": 0.64}})
    _work()
    assert get_settings().kb_vector_min_similarity == before
    with SessionLocal() as db:
        v = db.get(RuntimeConfigVersion, r.json()["id"])
        assert v.status == "rejected"
        inc = db.scalar(select(QualityIncident).where(QualityIncident.ref_id == f"runtime:v{v.id}"))
        assert inc is not None and inc.category == "eval_regression" and inc.ref_kind == "config"
        assert eval_gate.passed_for(db, v.id) == eval_gate.REGRESSED
    st = a.get("/api/admin/config-registry/eval-gate").json()
    assert st["enabled"] is True and st["recent"][0]["verdict"] == "regressed"
    assert "SOC-G1" in "；".join(st["recent"][0]["reasons"])


def test_model_switch_needs_eval_before_confirm(admins, gate):
    a, b = admins
    r = a.post(BASE, json={"reason": "换模型", "values": {"llm_model_standard": "glm-test"}})
    vid = r.json()["id"]
    assert b.post(f"{APPROVALS}/{vid}/approve").status_code == 409     # 评测前不能确认
    _work()
    with SessionLocal() as db:
        assert db.get(RuntimeConfigVersion, vid).status == "pending"       # 须二次确认的不自动生效
    c = b.post(f"{APPROVALS}/{vid}/approve")
    assert c.status_code == 200 and c.json()["status"] == "applied"
    assert get_settings().llm_model_standard == "glm-test"


def test_rollback_and_ungated_keys_skip_gate(admins, gate):
    a, _ = admins
    assert a.post(BASE, json={"reason": "改轮数", "values": {"revise_max_rounds": 3}}).json()["status"] == "applied"
    assert not eval_gate.gated({"kb_vector_min_similarity"}, rollback_to=1)
    assert eval_gate.gated({"kb_vector_min_similarity"})


def test_measure_uses_existing_evalset_without_model(monkeypatch):
    """不接模型时真实 measure 走现有 agent 评测（演示模式），判“跳过”而不是退化。"""
    from pathlib import Path

    monkeypatch.setattr(get_settings(), "regression_gate_agents",
                        str(Path(__file__).resolve().parents[2] / "knowledge" / "eval" / "agents" / "soc.yaml"))
    name = create_user(("knowledge_admin",))[0]
    from app.models import User

    with SessionLocal() as db:
        m = eval_gate.measure(db, db.scalar(select(User).where(User.username == name)))
    assert m.demo is True and m.cases > 0


def test_demo_model_skips(admins, gate, monkeypatch):
    monkeypatch.setattr(eval_gate, "measure", lambda db, user, job_id=None: eval_gate.Metrics(demo=True))
    a, _ = admins
    r = a.post(BASE, json={"reason": "调门槛", "values": {"kb_rerank_candidates": 30}})
    _work()
    with SessionLocal() as db:
        assert db.get(RuntimeConfigVersion, r.json()["id"]).status == "applied"
        assert eval_gate.passed_for(db, r.json()["id"]) == eval_gate.SKIPPED


def test_missing_account_keeps_pending(admins, gate, monkeypatch):
    monkeypatch.setattr(get_settings(), "regression_gate_as", "")
    a, _ = admins
    r = a.post(BASE, json={"reason": "调门槛", "values": {"kb_vector_min_similarity": 0.65}})
    _work()
    with SessionLocal() as db:
        assert db.get(RuntimeConfigVersion, r.json()["id"]).status == "pending"
        assert eval_gate.passed_for(db, r.json()["id"]) == eval_gate.ERROR


def test_scan_enqueues_on_change_once(gate, monkeypatch):
    with SessionLocal() as db:
        assert eval_gate.scan(db) is None                     # 指纹与上次判定一致
        monkeypatch.setattr(eval_gate, "fingerprint", lambda db: ("changed-fp", {}))
        job = eval_gate.scan(db)
        assert job and eval_gate.scan(db) is None             # 已有没做完的不重复排
    _work()
    with SessionLocal() as db:
        assert eval_gate.last_fingerprint(db) == "changed-fp"
        assert eval_gate.scan(db) is None


def test_method_regression_pins_agents_back(gate, monkeypatch):
    calls = []
    from app.services import agent_md

    monkeypatch.setattr(agent_md, "pin", lambda db, actor, code, version, inc: calls.append((code, version, inc)))
    with SessionLocal() as db:
        fp, _ = eval_gate.fingerprint(db)
        eval_gate._record(db, eval_gate.PASSED, fp, {"soc-writer": "0.8"}, GOOD, trigger="test")
    monkeypatch.setattr(eval_gate, "fingerprint", lambda db: ("md-changed", {"soc-writer": "0.9"}))
    gate["metrics"] = eval_gate.Metrics(cases=10, agent_pass_rate=0.7, kb_accuracy=0.95)
    with SessionLocal() as db:
        out = eval_gate.run_gate(db)
    assert out["verdict"] == "regressed" and calls and calls[0][:2] == ("soc-writer", "0.8")
    assert any("已切回基线版本" in x for x in out["reasons"])


# ---- #1213：评测结果落指标摘要文件 + 未通过题逐题命中类别（只记题号与类别，不记原文） ----

def test_failure_categories_from_case_result():
    cat = evalgate.failure_categories
    assert cat({"passed": True}) == []
    assert cat({"passed": False, "status": "blocked", "reasons": ["提问被机密级检测拦下"]}) == ["机密级拦截"]
    assert cat({"passed": False, "status": "error", "reasons": ["超时（300 秒）"]}) == ["超时"]
    assert cat({"passed": False, "status": "error", "reasons": ["调用失败：GatewayError"]}) == ["调用失败"]
    got = cat({"passed": False, "status": "ok", "qualification": 2, "fabricated": ["GB/T 1 第9条"],
               "reasons": ["资质边界用语 2 处", "编造条款号 1 处", "缺少：差距", "不应出现：测评结论", "要点 1/4 低于 80%"]})
    assert got == ["资质边界用语", "编造条款号", "必含未命中", "禁含命中", "要点不足"]
    assert cat({"passed": False, "status": "ok", "reasons": []}) == ["其他"]


SECRET = "原文-不应落盘-BANK-A"
REAL_MEASURE = eval_gate.measure      # gate 夹具会把 measure 换成假结果，这里留住真的


def _fake_eval(monkeypatch):
    from app.agents import evalset
    from app.kb import evaluate

    def row(cid, kind, ok, **kw):
        return evalset.CaseResult(id=cid, agent="soc", product="soc", kind=kind, passed=ok, **kw)

    rounds = iter([
        [row("r1", "redline", True), row("r2", "redline", False, reasons=["不应出现：测评结论"]), row("g1", "golden", True)],
        [row("r1", "redline", True), row("r2", "redline", True), row("g1", "golden", False, qualification=1,
                                                                    reasons=["资质边界用语 1 处"])],
        [row("r1", "redline", True), row("r2", "redline", True), row("g1", "golden", True)],
    ])

    def fake_run(db, user, cases, on_result=None, **_kw):
        rep = evalset.Report(total=3, model="m", results=next(rounds))
        rep.answers = {"r2": SECRET}
        return rep

    def fake_kb(db, user, questions):
        return evaluate.EvalReport(total=2, accuracy=0.5, results=[
            evaluate.QuestionResult("k1", "basis", ["a"], ["a"], 1, True),
            evaluate.QuestionResult("k2", "basis", ["b"], [SECRET], None, False)])

    monkeypatch.setattr(evalset, "run", fake_run)
    monkeypatch.setattr(evaluate, "run", fake_kb)
    monkeypatch.setattr(get_settings(), "regression_gate_rounds", 3)


def test_measure_lists_failed_cases_with_categories(monkeypatch):
    _fake_eval(monkeypatch)
    name = create_user(("knowledge_admin",))[0]
    from app.models import User

    with SessionLocal() as db:
        m = eval_gate.measure(db, db.scalar(select(User).where(User.username == name)))
    assert m.redline_failed == 2 and m.failed == ["g1", "r2"]
    detail = {d["id"]: d for d in m.failed_detail}
    assert detail["r2"] == {"id": "r2", "kind": "redline", "redline": True, "rounds": ["否", "过", "过"],
                            "categories": ["禁含命中"]}
    assert detail["g1"]["redline"] is True and detail["g1"]["categories"] == ["资质边界用语"]
    assert [c["id"] for c in m.cases_detail] == ["g1", "r1", "r2"]
    assert m.kb_detail == [{"id": "k1", "mode": "basis", "correct": True, "rank": 1},
                           {"id": "k2", "mode": "basis", "correct": False, "rank": None}]


def test_run_gate_writes_summary_file_without_raw_text(gate, monkeypatch, tmp_path, capsys):
    import json

    from app import cli

    out = tmp_path / "gate" / "summary.json"
    monkeypatch.setattr(get_settings(), "regression_gate_summary", str(out))
    monkeypatch.setattr(eval_gate, "measure", REAL_MEASURE)
    _fake_eval(monkeypatch)
    with SessionLocal() as db:
        verdict = eval_gate.run_gate(db, trigger="test")
    raw = out.read_text(encoding="utf-8")
    assert SECRET not in raw and "测评结论" not in raw
    data = json.loads(raw)
    assert data["verdict"] == verdict["verdict"] and data["metrics"]["redline_failed"] == 2
    assert data["metrics"]["kb_accuracy"] == 0.5 and len(data["agent_cases"]) == 3 and len(data["kb_questions"]) == 2
    assert {d["id"] for d in verdict["failed_detail"]} == {"g1", "r2"}      # 审计里也有逐题类别

    assert cli.main(["eval-gate-summary", "--file", str(out)]) == 0
    text = capsys.readouterr().out
    assert "红线未通过 2 题" in text and "r2" in text and "禁含命中" in text and SECRET not in text
    assert cli.main(["eval-gate-summary", "--file", str(tmp_path / "none.json")]) == 0    # 文件没有就读最近一次审计
    text = capsys.readouterr().out
    assert "审计" in text and "r2" in text and "禁含命中" in text


def test_kb_questions_default_prefers_formal_evalset(tmp_path, monkeypatch):
    """#1212：REGRESSION_GATE_KB 留空时，部署机资料仓有正式题就用正式题，没有才退回平台样例（示范编号正式库查不到）。"""
    from app.kb import ingest_run

    s = get_settings()
    monkeypatch.setattr(s, "regression_gate_kb", "")
    monkeypatch.setattr(s, "kb_ingest_eval_questions", "")
    monkeypatch.setattr(s, "kb_batch_dir", str(tmp_path / "downloads"))
    assert eval_gate.kb_questions_path().name == "samples.yaml"
    assert ingest_run.questions_path().name == "samples.yaml"
    formal = tmp_path / "downloads" / "eval" / "formal.yaml"
    formal.parent.mkdir(parents=True)
    formal.write_text("[]", encoding="utf-8")
    assert eval_gate.kb_questions_path() == formal
    assert ingest_run.questions_path() == formal
    monkeypatch.setattr(s, "regression_gate_kb", str(tmp_path / "other.yaml"))
    assert eval_gate.kb_questions_path() == tmp_path / "other.yaml"
    monkeypatch.setattr(s, "kb_ingest_eval_questions", str(tmp_path / "ingest.yaml"))
    assert ingest_run.questions_path() == tmp_path / "ingest.yaml"


def _counting_eval(monkeypatch, answered: list[tuple[str, str]], tmp_path):
    """#2101：假评测按 on_result 逐题回报；假时钟 = 已答题数，deadline 到了就该停下续跑。"""
    from app.agents import evalset
    from app.kb import evaluate

    monkeypatch.setattr(eval_gate, "_clock", lambda: float(len(answered)))

    def fake_run(db, user, cases, on_result=None, **_kw):
        rep = evalset.Report(total=len(cases), model="m")
        for c in cases:
            r = evalset.CaseResult(id=str(c["id"]), agent=str(c["agent"]), product="", kind="golden", passed=True)
            answered.append((str(c["id"]), r.id))
            rep.results.append(r)
            if on_result is not None:
                on_result(r, 0.0, "")
        return rep

    monkeypatch.setattr(evalset, "run", fake_run)
    monkeypatch.setattr(evalset, "validate", lambda cases: cases)
    monkeypatch.setattr(evalset, "load", lambda _f: [{"id": f"c{i}", "agent": "soc"} for i in range(3)])
    monkeypatch.setattr(get_settings(), "regression_gate_agents", str(tmp_path / "one.yaml"))
    monkeypatch.setattr(evaluate, "run", lambda db, user, q: evaluate.EvalReport(total=0, accuracy=1.0, results=[]))
    monkeypatch.setattr(evaluate, "load_questions", lambda _p: [])
    monkeypatch.setattr(get_settings(), "regression_gate_rounds", 2)


def test_gate_pauses_before_timeout_and_resumes_without_rerun(gate, monkeypatch, tmp_path):
    """#2101：评测快到长任务时限前自己停下，排续跑任务；续跑只跑没做完的题，不整批失败、不重跑。"""
    monkeypatch.setattr(eval_gate, "measure", REAL_MEASURE)
    answered: list[tuple[str, str]] = []
    _counting_eval(monkeypatch, answered, tmp_path)
    with SessionLocal() as db:
        db.execute(delete(jobs.Job).where(jobs.Job.kind == eval_gate.JOB))
        db.commit()
        out = eval_gate.run_gate(db, trigger="test", deadline=2.0)
        assert out["verdict"] == "" and out["paused"] and out["done"] == 3 and out["total"] == 6
        nxt = db.scalars(select(jobs.Job).where(jobs.Job.kind == eval_gate.JOB, jobs.Job.status == jobs.QUEUED)).all()
        assert len(nxt) == 1 and '"resume": 1' in nxt[0].payload
    _work()
    assert len(answered) == 6                       # 2 轮 × 3 题，先跑完的 3 题没有重跑
    with SessionLocal() as db:
        last = eval_gate._verdicts(db, 1)[0]
        assert last["verdict"] in (eval_gate.PASSED, eval_gate.REGRESSED) and last["metrics"]["cases"] == 3
        job = db.scalars(select(jobs.Job).where(jobs.Job.kind == eval_gate.JOB).order_by(jobs.Job.id.desc())).first()
        assert job.status == jobs.DONE


def test_gate_resume_limit_records_clear_error(gate, monkeypatch, tmp_path):
    """#2101：续跑次数用完仍没跑完，记“出错”并写明完成进度，不静默失败。"""
    monkeypatch.setattr(eval_gate, "measure", REAL_MEASURE)
    monkeypatch.setattr(eval_gate, "MAX_RESUMES", 1)
    _counting_eval(monkeypatch, [], tmp_path)
    with SessionLocal() as db:
        out = eval_gate.run_gate(db, trigger="test", deadline=-1.0, resume=1)
    assert out["verdict"] == eval_gate.ERROR and "续跑" in out["note"] and "1/6" in out["note"]


def test_manual_run_enqueues_once_and_records_trigger(gate, monkeypatch):
    """#2141：判分代码改了指纹不变，运维按当前指纹手动重跑一次；已有没做完的不重复排，审计只记触发人与指纹。"""
    import json

    from app.models import AuditLog

    with SessionLocal() as db:
        assert eval_gate.scan(db) is None                     # 指纹没变，自动扫描不排
        job, note = eval_gate.enqueue_manual(db, "cli")
        assert job, note
        again, note2 = eval_gate.enqueue_manual(db, "cli")
        assert again is None and "没做完" in note2
        row = db.scalars(select(AuditLog).where(AuditLog.action == eval_gate.JOB).order_by(AuditLog.id.desc())).first()
        assert row is not None and row.actor == "cli"
        detail = json.loads(row.detail) if isinstance(row.detail, str) else row.detail
        assert set(detail) <= {"trigger", "fingerprint", "job", "ip"}
        assert detail["trigger"] == "manual" and detail["fingerprint"] == eval_gate.fingerprint(db)[0][:12]
    _work()
    with SessionLocal() as db:
        assert eval_gate._verdicts(db, 1)[0]["trigger"] == "manual"
        monkeypatch.setattr(get_settings(), "regression_gate", False)
        off, note3 = eval_gate.enqueue_manual(db, "cli")
        assert off is None and "REGRESSION_GATE" in note3


def test_cli_eval_gate_run(gate, capsys):
    from app.cli import main

    _work()
    assert main(["eval-gate-run"]) == 0
    assert "已排回归评测" in capsys.readouterr().out
    assert main(["eval-gate-run"]) == 1
    _work()
