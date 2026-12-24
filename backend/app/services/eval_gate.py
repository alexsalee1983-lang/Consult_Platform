"""五期 F7：回归评测门（模型、提示词、配置变更自动跑评测，不降才放行；docs/总体规划.md 第八节）。

不另起评测框架：Agent 评测用 agents/evalset.run（每题 regression_gate_rounds 轮，evalgate.majority_cases 多数判定，
红线题一轮失败即不通过），依据查询用 kb/evaluate.run（kb_questions_path：部署机资料仓正式题，没有才用 knowledge/eval/samples.yaml）。
三个指标：Agent 多数判定通过率、红线未通过题数、依据查询准确率。任一项比上一基线差即“退化”。

- 触发一：页面改运行层（runtime_config）的模型、模型目录、检索参数（GATED_KEYS）。开了 REGRESSION_GATE 时这类改动先进
  pending 并排评测任务，worker 把候选配置临时套在本进程上跑完再恢复；通过后不须二次确认的直接生效，须二次确认的才允许确认
  （runtime_config.decide 查 passed_for）；退化即驳回该改动（不生效）。回滚版本不过门（回退是补救手段）。
- 触发二：Agent md、产品 / 模块 / 行业配置、模型目录文件随部署变更。worker 每日扫描（启动时先扫一次）发现评测指纹
  （fingerprint：方法层 + GATED_KEYS 当前值 + 模型目录文件哈希）与上次判定不同，就排评测任务；退化时把与基线版本不同的
  Agent 切回基线版本（agent_md.pin，同 F3 回滚），产品配置无法自动切回，只在台账里提示回退。
- 结论只写审计（ACTION，不建表，同 F5 做法）：指纹、三个指标、未通过题号，不含答案原文；通过的那条就是新基线。
  退化另记 F3 质量事件台账（eval_regression，挂“配置变更”），由处置人按八步跟进。
- 每次结论另落一份指标摘要文件（#1213，REGRESSION_GATE_SUMMARY，留空写系统临时目录 eval_gate_summary.json）：三个指标、
  各题题号 / 通过与否 / 各轮过否 / 命中类别、依据查询各题对错与名次，不记题目和答案原文；审计里也带未通过题的命中类别，
  `python -m app.cli eval-gate-summary` 打印（文件不在时读最近一次审计）。
- #2101 分段续跑：每题每轮结论即记一条审计 CASE（题号、过否、类别，不含原文；按本次运行键归组），评测快到长任务时限
  （JOB_LONG_TIMEOUT_SECONDS 减 RESERVE_SECONDS）就自己停下、记 RESUMED 并排一条续跑任务，续跑只跑没记过的题，
  不再整批 JobTimeout；续跑 MAX_RESUMES 次仍没跑完记“出错”并写明完成进度。运行键含指纹、版本和上一条结论编号，
  有了新结论就重新计。
- 没接模型（演示模式）时不判退化，记“跳过”并放行（开发、CI）；评测账号没配或停用记“出错”，改动留在 pending。
"""
from __future__ import annotations

import hashlib
import json
import logging
import tempfile
import time
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.config import get_settings
from ..core.db import SessionLocal, aware, utcnow
from ..models import AuditLog, Job, User
from . import config_registry, jobs

log = logging.getLogger(__name__)

ACTION = "eval_gate.verdict"
JOB = "eval_gate.run"
ACTOR = "system:eval_gate"
CASE = "eval_gate.case"            # #2101 逐题进度（续跑用）
RESUMED = "eval_gate.resumed"      # #2101 到时限前停下、已排续跑
MAX_RESUMES = 8                    # 最多续跑几段
RESERVE_SECONDS = 600              # 时限前留出的秒数（单题上限 300 秒 + 依据查询）
PASSED, REGRESSED, SKIPPED, ERROR = "passed", "regressed", "skipped", "error"
RESULTS = {PASSED: "allowed", REGRESSED: "blocked", SKIPPED: "allowed", ERROR: "error"}
LEASE_SECONDS = 900
GATED_KEYS = ("llm_model_reasoning", "llm_model_standard", "llm_model_light", "llm_model_tools", "embed_model",
              "rerank_model", "llm_model_catalog", "kb_vector_min_similarity", "kb_basis_min_similarity",
              "kb_basis_min_rerank", "kb_search_min_rerank", "kb_rerank_candidates")
_REPO = Path(__file__).resolve().parents[3]


@dataclass
class Metrics:
    cases: int = 0
    agent_pass_rate: float | None = None
    redline_failed: int = 0
    kb_accuracy: float | None = None
    demo: bool = False
    failed: list[str] = field(default_factory=list)      # 多数判定未通过的题号（虚拟题目编号）
    failed_detail: list[dict] = field(default_factory=list)   # 未通过题：题号、题型、是否按红线从严、各轮过否、命中类别
    cases_detail: list[dict] = field(default_factory=list)    # 全部题（只进摘要文件，不进审计）
    kb_detail: list[dict] = field(default_factory=list)       # 依据查询各题：题号、方式、对错、期望名次（只进摘要文件）


def enabled() -> bool:
    return get_settings().regression_gate


def gated(keys: set[str] | list[str], rollback_to: int | None = None) -> bool:
    """这次运行层改动要不要先过回归评测门。"""
    return enabled() and rollback_to is None and any(k in GATED_KEYS for k in keys)


def _catalog_sha() -> str:
    raw = (get_settings().llm_model_catalog or "").strip()
    if not raw or raw.startswith("{"):
        return ""
    try:
        return hashlib.sha256(Path(raw).read_bytes()).hexdigest()[:12]
    except OSError:
        return "missing"


def fingerprint(db: Session) -> tuple[str, dict[str, str]]:
    """评测指纹与在用的 Agent 版本 {代号: 版本}。指纹只覆盖会影响评测结果的配置。"""
    s = get_settings()
    method = config_registry._method(db)
    data = {"method": method, "runtime": {k: getattr(s, k) for k in GATED_KEYS}, "catalog_file": _catalog_sha()}
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, default=str)
    agents = {i["key"].removeprefix("agent:"): str(i["value"]) for i in method if i["key"].startswith("agent:")}
    return hashlib.sha256(raw.encode("utf-8")).hexdigest(), agents


def _path(configured: str, default: str) -> Path:
    if configured:
        return Path(configured)
    rel = Path(default)
    return rel if rel.exists() else _REPO / rel


FORMAL_KB_EVALSET = "eval/formal.yaml"


def kb_questions_path(configured: str = "") -> Path:
    """依据查询评测集：配置了用配置；留空时部署机资料仓（KB_BATCH_DIR）有正式题 eval/formal.yaml 就用正式题，
    没有才退回平台样例 samples.yaml。平台样例的期望编号是 knowledge/samples 示范条目，正式库查不到（#1212 试用机基线 25%）。"""
    configured = configured or get_settings().regression_gate_kb
    if configured:
        return Path(configured)
    formal = Path(get_settings().kb_batch_dir) / FORMAL_KB_EVALSET
    return formal if formal.is_file() else _path("", "knowledge/eval/samples.yaml")


def _extend_lease(job_id: int | None) -> None:
    if not job_id:
        return
    with SessionLocal() as s:
        job = s.get(Job, job_id)
        if job is not None and job.status == jobs.RUNNING:   # #2110：只往后延，不把长任务道的租期缩短成 LEASE_SECONDS
            new = utcnow() + timedelta(seconds=LEASE_SECONDS)
            job.locked_until = max(aware(job.locked_until), new) if job.locked_until else new
            s.commit()


def _clock() -> float:
    return time.monotonic()


class Paused(Exception):
    """#2101：快到时限，已记下逐题进度，停下等续跑。"""

    def __init__(self, done: int, total: int) -> None:
        super().__init__(f"{done}/{total}")
        self.done, self.total = done, total


@dataclass
class _Run:
    key: str                     # 运行键（指纹 + 版本 + 上一条结论编号的摘要）
    deadline: float | None       # _clock() 超过它就停下；None 不限


_RUN: ContextVar[_Run | None] = ContextVar("eval_gate_run", default=None)


def _run_key(db: Session, fp: str, version_id: int | None) -> str:
    last = db.scalar(select(func.max(AuditLog.id)).where(AuditLog.action == ACTION)) or 0
    return hashlib.sha256(f"{fp}|{version_id or ''}|{last}".encode()).hexdigest()[:16]


def _progress(db: Session, key: str) -> list[dict[str, Any]]:
    rows = db.scalars(select(AuditLog.detail).where(AuditLog.action == CASE, AuditLog.detail.contains(key)))
    out = []
    for raw in rows:
        try:
            d = json.loads(raw or "{}")
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("run") == key:
            out.append(d)
    return out


def _case_row(r: Any) -> dict[str, Any]:
    """一轮一题的结论（CaseResult），只留多数判定与类别要用的字段，不含原因原文。"""
    from ..agents import evalgate

    d = asdict(r)
    return {"id": str(d["id"]), "agent": str(d.get("agent", "")), "product": str(d.get("product", "")),
            "kind": str(d.get("kind", "")), "status": str(d.get("status", "")), "passed": bool(d.get("passed")),
            "qualification": int(d.get("qualification") or 0), "fabricated": len(d.get("fabricated") or []),
            "categories": evalgate.failure_categories(d)}


def measure(db: Session, user: User, job_id: int | None = None) -> Metrics:
    """跑一轮回归评测，返回三个指标。可被测试替换。run_gate 给了运行键时逐题记进度、到时限抛 Paused（#2101）。"""
    from ..agents import evalgate, evalset
    from ..kb import evaluate

    s = get_settings()
    src = _path(s.regression_gate_agents, "knowledge/eval/agents")
    files = sorted(src.glob("*.yaml")) if src.is_dir() else [src]
    cases = evalset.validate([c for f in files for c in evalset.load(f)])
    n_rounds = max(1, s.regression_gate_rounds)
    run = _RUN.get()
    key = ""
    if run is not None:
        ids = ",".join(sorted(str(c["id"]) for c in cases))
        key = hashlib.sha256(f"{run.key}|{n_rounds}|{ids}".encode()).hexdigest()[:16]
    prior = _progress(db, key) if key else []
    kb_prior = next((p for p in prior if p.get("kb")), None)
    seen: dict[int, dict[str, dict]] = {}
    for p in prior:
        if not p.get("kb"):
            seen.setdefault(int(p.get("round", 0)), {})[str(p.get("id"))] = p
    total = len(cases) * n_rounds
    state = {"seg": 0}

    def done() -> int:
        return sum(len(v) for v in seen.values())

    def late() -> bool:
        return run is not None and run.deadline is not None and state["seg"] > 0 and _clock() > run.deadline

    def keep(i: int, r: Any) -> None:
        if not key or r.status == "demo" or r.id in seen.get(i, {}):
            return
        row = _case_row(r)
        seen.setdefault(i, {})[row["id"]] = row
        state["seg"] += 1
        audit.record(db, actor=ACTOR, action=CASE, result="allowed", run=key, round=i,
                     **{k: v for k, v in row.items() if k != "categories"}, categories=row["categories"])

    reports = []
    for i in range(n_rounds):
        todo = [c for c in cases if str(c["id"]) not in seen.get(i, {})]
        if todo:
            if late():
                raise Paused(done(), total)

            def on_result(r: Any, *_a: Any, i: int = i) -> None:
                _extend_lease(job_id)
                keep(i, r)
                if late():
                    raise Paused(done(), total)

            rep = evalset.run(db, user, todo, on_result=on_result)
            if rep.demo:
                return Metrics(cases=len(cases), demo=True)
            for r in rep.results:
                keep(i, r)
            fresh = {str(r["id"]): r for r in rep.to_json()["results"]}
        else:
            fresh = {}
        merged = {**seen.get(i, {}), **fresh}
        reports.append({"results": list(merged.values())})
    votes = evalgate.majority_cases(reports)
    failed = sorted(cid for cid, (ok, _strict, _m) in votes.items() if not ok)
    detail = _case_detail(reports, votes)
    redline = sum(1 for cid, (ok, strict, _m) in votes.items() if strict and not ok)
    if kb_prior is not None:
        kb_accuracy, kb_detail = float(kb_prior.get("accuracy") or 0), list(kb_prior.get("detail") or [])
    else:
        if late():
            raise Paused(done(), total)
        _extend_lease(job_id)
        questions = evaluate.load_questions(kb_questions_path())
        kb = evaluate.run(db, user, questions)
        kb_accuracy = kb.accuracy
        kb_detail = [{"id": str(q.id), "mode": q.mode, "correct": q.correct, "rank": q.rank} for q in kb.results]
        if key:
            audit.record(db, actor=ACTOR, action=CASE, result="allowed", run=key, kb=True,
                         accuracy=kb_accuracy, detail=kb_detail)
    _extend_lease(job_id)
    return Metrics(cases=len(votes), agent_pass_rate=round(1 - len(failed) / len(votes), 4) if votes else None,
                   redline_failed=redline, kb_accuracy=round(kb_accuracy, 4), failed=failed,
                   failed_detail=[{k: d[k] for k in ("id", "kind", "redline", "rounds", "categories")}
                                  for d in detail if not d["passed"]],
                   cases_detail=detail, kb_detail=kb_detail)


def _case_detail(reports: list[dict], votes: dict[str, tuple[bool, bool, list[str]]]) -> list[dict]:
    """逐题：多数判定结果 + 各轮未通过原因归成的类别（并集）。只有题号、Agent 代号、产品代号和类别，不含原文。"""
    from ..agents import evalgate

    first: dict[str, dict] = {}
    cats: dict[str, list[str]] = {}
    for rep in reports:
        for r in rep.get("results", []):
            cid = str(r["id"])
            first.setdefault(cid, r)
            for c in (r.get("categories") or evalgate.failure_categories(r)) if not r.get("passed") else []:
                if c not in cats.setdefault(cid, []):
                    cats[cid].append(c)
    out = []
    for cid in sorted(votes):
        ok, strict, marks = votes[cid]
        r = first[cid]
        c = [] if ok else (cats.get(cid) or ["答题轮数不足"])
        out.append({"id": cid, "agent": str(r.get("agent", "")), "product": str(r.get("product", "")),
                    "kind": str(r.get("kind", "")), "passed": ok, "redline": strict, "rounds": marks,
                    "categories": c})
    return out


def _verdicts(db: Session, limit: int = 200) -> list[dict[str, Any]]:
    rows = db.scalars(select(AuditLog).where(AuditLog.action == ACTION).order_by(AuditLog.id.desc()).limit(limit))
    out = []
    for r in rows:
        try:
            d = json.loads(r.detail or "{}")
        except ValueError:
            continue
        if isinstance(d, dict):
            d["at"] = r.at
            out.append(d)
    return out


def baseline(db: Session) -> dict[str, Any] | None:
    """上一基线：最近一次判“通过”且真跑了模型的结论。"""
    return next((d for d in _verdicts(db) if d.get("verdict") == PASSED), None)


def last_fingerprint(db: Session) -> str:
    return next((str(d.get("fingerprint", "")) for d in _verdicts(db) if d.get("verdict") != ERROR), "")


def passed_for(db: Session, version_id: int) -> str:
    """运行层版本最近一次门结论（passed / skipped / regressed / error / 空 = 还没评）。"""
    return next((str(d["verdict"]) for d in _verdicts(db) if d.get("version") == version_id), "")


def regressions(cur: Metrics, base: dict[str, Any] | None) -> list[str]:
    """与上一基线比：任一指标变差即退化。没有基线时以本次为基线。"""
    if base is None:
        return []
    out = []
    bm = base.get("metrics") or {}
    if bm.get("agent_pass_rate") is not None and (cur.agent_pass_rate or 0) < bm["agent_pass_rate"]:
        out.append(f"Agent 评测通过率 {cur.agent_pass_rate or 0:.1%}，基线 {bm['agent_pass_rate']:.1%}")
    if cur.redline_failed > int(bm.get("redline_failed") or 0):
        out.append(f"红线未通过 {cur.redline_failed} 题，基线 {int(bm.get('redline_failed') or 0)} 题")
    if bm.get("kb_accuracy") is not None and (cur.kb_accuracy or 0) < bm["kb_accuracy"]:
        out.append(f"依据查询准确率 {cur.kb_accuracy or 0:.1%}，基线 {bm['kb_accuracy']:.1%}")
    newly = sorted(set(cur.failed) - set(base.get("failed") or []))
    if out and newly:
        out.append(f"新增未通过：{'、'.join(newly[:10])}")
    return out


def _record(db: Session, verdict: str, fp: str, agents: dict[str, str], m: Metrics | None, *, trigger: str,
            version: int | None = None, reasons: list[str] | None = None, incident: int | None = None,
            note: str = "") -> dict[str, Any]:
    detail: dict[str, Any] = {"verdict": verdict, "fingerprint": fp, "trigger": trigger, "agents": agents,
                              "reasons": reasons or [], "note": note}
    if m is not None:
        md = asdict(m)
        detail["failed"] = md.pop("failed")
        detail["failed_detail"] = md.pop("failed_detail")
        md.pop("cases_detail")
        md.pop("kb_detail")
        detail["metrics"] = md
    if version is not None:
        detail["version"] = version
    if incident is not None:
        detail["incident"] = incident
    audit.record(db, actor=ACTOR, action=ACTION, result=RESULTS[verdict], **detail)
    _write_summary(detail, m)
    return detail


def summary_path() -> Path:
    return Path(get_settings().regression_gate_summary or Path(tempfile.gettempdir()) / "eval_gate_summary.json")


def _write_summary(detail: dict[str, Any], m: Metrics | None) -> None:
    """落指标摘要文件（覆盖写最近一次）；写不了只记日志，不影响门的结论。"""
    data = {**{k: detail.get(k) for k in ("verdict", "trigger", "version", "reasons", "note", "metrics")},
            "at": utcnow().isoformat(timespec="seconds"), "fingerprint": str(detail.get("fingerprint", ""))[:12],
            "agent_cases": m.cases_detail if m else [], "kb_questions": m.kb_detail if m else []}
    path = summary_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        tmp.replace(path)
    except OSError as e:
        log.warning("回归评测摘要文件写不了：%s（%s）", path, type(e).__name__)


def format_summary(data: dict[str, Any]) -> list[str]:
    """摘要（文件或审计结论）转成给运维看的几行：三个指标 + 未通过题逐题类别，红线题在前。"""
    m = data.get("metrics") or {}
    rate = m.get("agent_pass_rate")
    acc = m.get("kb_accuracy")
    lines = [f"回归评测结论：{data.get('verdict') or '-'}（{data.get('trigger') or '-'}，{data.get('at') or '-'}）",
             f"Agent 通过率 {'-' if rate is None else f'{rate:.2%}'}（{m.get('cases', 0)} 题），"
             f"红线未通过 {int(m.get('redline_failed') or 0)} 题，依据查询准确率 {'-' if acc is None else f'{acc:.0%}'}"]
    failed = data.get("failed_detail")
    if failed is None:
        failed = [c for c in data.get("agent_cases") or [] if not c.get("passed")]
    failed = sorted(failed, key=lambda d: (not d.get("redline"), str(d.get("id"))))
    for d in failed:
        lines.append(f"  {'红线' if d.get('redline') else '一般'} {d.get('id')} [{d.get('kind') or '-'}] "
                     f"各轮 {'/'.join(d.get('rounds') or [])}：{'、'.join(d.get('categories') or []) or '-'}")
    wrong = [q for q in data.get("kb_questions") or [] if not q.get("correct")]
    if wrong:
        lines.append(f"依据查询答错 {len(wrong)} 题：{'、'.join(str(q.get('id')) for q in wrong)}")
    lines += [f"  {r}" for r in data.get("reasons") or []]
    return lines


def _incident(db: Session, ref: str, reasons: list[str]) -> int:
    from . import quality_incidents

    view = quality_incidents.register_system(db, "eval_gate", category="eval_regression", ref_kind="config",
                                             ref_id=ref[:64], description="；".join(reasons))
    return view.incident.id


def _rollback_agents(db: Session, base: dict[str, Any], now: dict[str, str], incident: int) -> list[str]:
    """把与基线版本不同的 Agent 切回基线版本（版本库里没有的跳过）。"""
    from . import agent_md

    done = []
    for code, version in sorted((base.get("agents") or {}).items()):
        if code in now and now[code] != version:
            try:
                agent_md.pin(db, ACTOR, code, version, incident)
                db.commit()
                done.append(f"{code} {now[code]}→{version}")
            except agent_md.MdError:
                db.rollback()
    return done


def run_gate(db: Session, *, trigger: str = "change", version_id: int | None = None,
             job_id: int | None = None, deadline: float | None = None, resume: int = 0) -> dict[str, Any]:
    """跑一次门并落结论。version_id 给出时评的是该 pending 运行层版本套上后的配置。
    deadline（_clock() 时刻）到了就停下排续跑（#2101），resume 是第几段续跑。"""
    from ..models.runtime_config import RuntimeConfigItem, RuntimeConfigVersion
    from . import runtime_config

    s = get_settings()
    v = db.get(RuntimeConfigVersion, version_id) if version_id else None
    if version_id and (v is None or v.status != runtime_config.PENDING):
        return {"verdict": "", "note": "改动已处理"}
    user = db.scalar(select(User).where(User.username == s.regression_gate_as)) if s.regression_gate_as else None
    if v is not None:
        runtime_config.sync(db)
        items = db.scalars(select(RuntimeConfigItem).where(RuntimeConfigItem.version_id == v.id))
        state = runtime_config._overrides(db)
        for i in items:
            if i.value is None:
                state.pop(i.key, None)
            else:
                state[i.key] = i.value
        runtime_config._apply(state)
    try:
        fp, agents = fingerprint(db)
        if user is None or not user.is_active:
            return _record(db, ERROR, fp, agents, None, trigger=trigger, version=version_id,
                           note="评测账号 REGRESSION_GATE_AS 未配置或已停用")
        token = _RUN.set(_Run(_run_key(db, fp, version_id), deadline))
        try:
            m = measure(db, user, job_id)
        except Paused as p:
            paused = p
        else:
            paused = None
        finally:
            _RUN.reset(token)
    finally:
        if v is not None:
            runtime_config._apply(runtime_config._overrides(db))
    if paused is not None:
        return _pause(db, paused, fp, agents, trigger=trigger, version_id=version_id, resume=resume)
    if m.demo:
        out = _record(db, SKIPPED, fp, agents, m, trigger=trigger, version=version_id, note="没接模型，不判退化")
        verdict = SKIPPED
    else:
        base = baseline(db)
        reasons = regressions(m, base)
        verdict = REGRESSED if reasons else PASSED
        incident = None
        if reasons:
            incident = _incident(db, f"runtime:v{version_id}" if version_id else f"fingerprint:{fp[:12]}", reasons)
            if v is None and base is not None:
                back = _rollback_agents(db, base, agents, incident)
                reasons = reasons + ([f"已切回基线版本：{'；'.join(back)}"] if back else
                                     ["Agent 版本与基线一致，请回退产品配置或模型目录"])
        out = _record(db, verdict, fp, agents, m, trigger=trigger, version=version_id, reasons=reasons,
                      incident=incident)
    if v is not None:
        db.refresh(v)
        if v.status == runtime_config.PENDING:
            if verdict == REGRESSED:
                v.status, v.decided_by, v.decided_at = runtime_config.REJECTED, ACTOR, utcnow()
                db.commit()
            elif not v.needs_confirm:
                v.status, v.decided_by, v.decided_at = runtime_config.APPLIED, ACTOR, utcnow()
                db.commit()
                runtime_config.sync(db)
    return out


def _pause(db: Session, p: Paused, fp: str, agents: dict[str, str], *, trigger: str, version_id: int | None,
           resume: int) -> dict[str, Any]:
    """快到时限停下：续跑次数没用完就排下一段（已跑完的题不重跑），用完了记“出错”并写明进度。"""
    nxt = resume + 1
    if nxt > MAX_RESUMES:
        return _record(db, ERROR, fp, agents, None, trigger=trigger, version=version_id,
                       note=f"评测分 {nxt} 段（续跑 {MAX_RESUMES} 次）仍未跑完，已完成 {p.done}/{p.total} 题轮；"
                            f"请调大 JOB_LONG_TIMEOUT_SECONDS 或减少题数、轮数后重跑")
    payload: dict[str, Any] = {"trigger": trigger, "resume": nxt}
    if version_id is not None:
        payload["version"] = version_id
    job = jobs.enqueue(db, JOB, payload, created_by=ACTOR, max_attempts=1)
    audit.record(db, actor=ACTOR, action=RESUMED, result="allowed", trigger=trigger, version=version_id,
                 done=p.done, total=p.total, resume=nxt, job_id=job)
    log.info("回归评测快到时限，已完成 %s/%s 题轮，排续跑任务 %s（第 %s 段）", p.done, p.total, job, nxt + 1)
    return {"verdict": "", "paused": True, "done": p.done, "total": p.total, "job": job,
            "note": f"快到时限，已完成 {p.done}/{p.total} 题轮，已排续跑"}


def _deadline() -> float | None:
    """长任务道上按时限留出 RESERVE_SECONDS 停下（时限太短时至少跑一半时间）。"""
    if JOB not in jobs.long_kinds():
        return None
    limit = jobs.long_timeout()
    return _clock() + max(limit - RESERVE_SECONDS, limit / 2)


@jobs.handler(JOB)
def _job(payload: dict, ctx: jobs.JobContext) -> None:
    with SessionLocal() as db:
        run_gate(db, trigger=str(payload.get("trigger", "change")), version_id=payload.get("version"),
                 job_id=ctx.job_id, deadline=_deadline(), resume=int(payload.get("resume") or 0))


def _busy(db: Session) -> bool:
    return db.scalar(select(Job.id).where(Job.kind == JOB, Job.status.in_((jobs.QUEUED, jobs.RUNNING))).limit(1)) \
        is not None


def enqueue_version(db: Session, version_id: int, actor: str) -> int:
    return jobs.enqueue(db, JOB, {"trigger": "runtime", "version": version_id}, created_by=actor, max_attempts=1)


def enqueue_manual(db: Session, actor: str) -> tuple[int | None, str]:
    """#2141 运维手动按当前指纹重跑一次（判分代码改了指纹不变时用）：已有没做完的不重复排；审计只记触发人与指纹。"""
    if not enabled():
        return None, "回归评测门未开（REGRESSION_GATE=false），不排"
    if _busy(db):
        return None, "已有没做完的回归评测，不重复排"
    fp, _ = fingerprint(db)
    job = jobs.enqueue(db, JOB, {"trigger": "manual"}, created_by=actor, max_attempts=1)
    audit.record(db, actor=actor, action=JOB, result="allowed", trigger="manual", fingerprint=fp[:12], job=job)
    return job, f"已排回归评测（任务 {job}，指纹 {fp[:12]}）"


def scan(db: Session) -> int | None:
    """部署带来的变更（md、产品配置、模型目录文件）：指纹与上次判定不同就排一次评测（已有没做完的不重复排）。"""
    if not enabled() or _busy(db):
        return None
    fp, _ = fingerprint(db)
    if fp == last_fingerprint(db):
        return None
    return jobs.enqueue(db, JOB, {"trigger": "change"}, created_by="platform", max_attempts=1)


def status(db: Session) -> dict[str, Any]:
    """给页面和运维：门开没开、上一基线、最近几次结论（只有指标和题号）。"""
    base = baseline(db)
    keep = ("verdict", "trigger", "version", "metrics", "reasons", "incident", "note", "at")
    return {"enabled": enabled(), "baseline": {k: base.get(k) for k in keep} if base else None,
            "recent": [{k: d.get(k) for k in keep} for d in _verdicts(db, 10)]}
