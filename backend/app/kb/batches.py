"""知识批次（三期 B18①）：常用 kb 命令页面化的第一步。

- 页面发起：知识管理员在“知识批次”页选资料目录发起 `kb-import --submit`，或选题目文件发起 `kb-eval`（可选 --compare）；
  只排后台任务（`kb.batch_import` / `kb.batch_eval`，`jobs.enqueue()`），不在请求里同步跑。
- 路径只能在 `KB_BATCH_DIR`（默认 /srv/knowledge/downloads，部署机拉下的私有资料仓，只读挂载）之下，
  请求里只收相对路径，解析后仍须落在根目录里（不收绝对路径、..、符号链接逃逸）。
- 结果：处理器跑完写一条审计 `kb.batch`（只记批次种类、相对路径、计数和结论，不记条目正文、题目和答案）；
  命令行的切条、导入、起草、评测、依据核对、自动核验发布跑完也写同一条（source=cli），批次页一并列出。
- 不加表：排队中、运行中、失败看 jobs 表，计数看审计；任务参数只放相对路径、开关和用户编号。
- 回滚（六期 #1689，演示 v10 KC.rollback）：页面发起的导入批次审计里记本批新建的条目编号（doc_ids，只是编号）；
  回滚把这些条目整批挂上归档状态（不进检索默认结果、不计可写），按现状重算当天知识健康快照（可写率）；
  不用审批、可撤销（撤销只摘掉本次回滚挂上的归档）。理由只记长度与摘要哈希；修订已有条目的不撤（不是本批新建）。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.config import get_settings
from ..core.db import SessionLocal, aware, utcnow
from ..core.permissions import KNOWLEDGE_ADMIN, roles_of
from ..models import AuditLog, Job, User
from ..services import jobs
from ..core.errors import ServiceError

ACTION = "kb.batch"
ROLLBACK_ACTION, UNDO_ACTION = "kb.batch_rollback", "kb.batch_rollback_undo"
DOC_IDS_LIMIT = 2000
START_ACTION = "kb.batch_start"
IMPORT_JOB, EVAL_JOB = "kb.batch_import", "kb.batch_eval"
JOB_KINDS = {IMPORT_JOB: "import", EVAL_JOB: "eval"}
# 批次种类 → 页面名称；页面能发起的只有 import、eval
KIND_NAMES = {"split": "切条", "import": "导入", "draft": "起草", "eval": "评测", "basis": "依据核对",
              "source_publish": "自动核验发布"}
PAGE_KINDS = ("import", "eval")
LIST_LIMIT = 100
SOURCE_LIMIT = 200
QUESTION_SUFFIXES = (".yaml", ".yml")


class BatchError(ServiceError):
    pass


def root() -> Path:
    return Path(get_settings().kb_batch_dir)


def is_admin(db: Session, user: User) -> bool:
    return KNOWLEDGE_ADMIN in roles_of(db, user.id)


def resolve(rel: str, *, want_dir: bool) -> Path:
    """相对路径 → 根目录下的真实路径；不合法或类型不对 400，不存在 404。"""
    rel = (rel or "").strip().replace("\\", "/")
    if not rel or rel.startswith("/") or ":" in rel or any(p in ("..", "") for p in rel.split("/")):
        raise BatchError(400, "路径只能写资料目录下的相对路径，例如 2026-11-law")
    base = root().resolve()
    path = (base / rel).resolve()
    if not path.is_relative_to(base):
        raise BatchError(400, "路径不在资料目录里")
    if not path.exists():
        raise BatchError(404, "资料目录不存在" if want_dir else "题目文件不存在")
    # 存在但类型不对（导入选了文件、评测选了目录或非 .yaml）属请求不合法，400（#359）
    if want_dir and not path.is_dir():
        raise BatchError(400, "导入要选资料目录，不是文件")
    if not want_dir and not (path.is_file() and path.suffix.lower() in QUESTION_SUFFIXES):
        raise BatchError(400, "评测要选题目文件（只收 .yaml / .yml）")
    return path


def sources() -> dict:
    """资料目录下可选的目录（导入用，两层以内）和题目文件（评测用）。根目录不存在时为空。"""
    base = root()
    dirs: list[str] = []
    questions: list[str] = []
    if base.is_dir():
        for p in sorted(base.rglob("*")):
            rel = p.relative_to(base)
            if any(part.startswith((".", "_")) for part in rel.parts):
                continue
            if p.is_dir() and len(rel.parts) <= 2 and len(dirs) < SOURCE_LIMIT:
                dirs.append(rel.as_posix())
            elif p.is_file() and p.suffix.lower() in QUESTION_SUFFIXES and len(questions) < SOURCE_LIMIT:
                questions.append(rel.as_posix())
    return {"root": str(base), "dirs": dirs, "questions": questions}


def start(db: Session, user: User, kind: str, rel: str, *, submit: bool = False, compare: bool = False) -> int:
    """页面发起一个批次：校验后排后台任务，返回任务编号。"""
    if kind not in PAGE_KINDS:
        raise BatchError(400, "页面只能发起导入或评测")
    path = resolve(rel, want_dir=kind == "import")
    rel = path.relative_to(root().resolve()).as_posix()
    if kind == "import":
        job_kind, payload = IMPORT_JOB, {"path": rel, "submit": bool(submit), "user_id": user.id}
    else:
        job_kind, payload = EVAL_JOB, {"path": rel, "compare": bool(compare), "user_id": user.id}
    job_id = jobs.enqueue(db, job_kind, payload, created_by=user.username, max_attempts=2)
    audit.record(db, actor=user.username, action=START_ACTION, result="allowed", job_id=job_id, kind=kind,
                 path=rel, submit=bool(submit), compare=bool(compare))
    return job_id


def result_of(counts: dict) -> str:
    """批次结论：有条目失败即“失败”（error），命令行和页面发起同一规则（#359）。"""
    return "error" if counts.get("error") else "allowed"


def record(db: Session, *, actor: str, kind: str, counts: dict, path: str = "", source: str = "cli",
           job_id: int | None = None, doc_ids: list[str] | None = None) -> None:
    """一个批次跑完：写审计 kb.batch（只记种类、相对路径、计数；结论按 result_of）。命令行和后台任务共用。
    doc_ids：页面导入本批新建的条目编号（回滚用，#1689）。"""
    extra = {"doc_ids": doc_ids[:DOC_IDS_LIMIT]} if doc_ids is not None else {}
    audit.record(db, actor=actor, action=ACTION, result=result_of(counts), kind=kind, source=source, job_id=job_id,
                 path=path[:200], counts=counts, **extra)


def record_cli(kind: str, actor: str, counts: dict, path: str = "") -> None:
    """命令行跑完一个批次：自开会话写审计；写不进去不影响命令本身的结果。"""
    try:
        with SessionLocal() as db:
            record(db, actor=actor, kind=kind, counts=counts, path=Path(path).name if path else "")
    except Exception:  # noqa: BLE001
        pass


# ---- 列表 ----

@dataclass
class Batch:
    kind: str
    name: str
    status: str                      # queued 排队中 / running 运行中 / done 完成 / failed 失败
    source: str                      # page 页面发起 / cli 命令行
    created_by: str
    created_at: datetime
    finished_at: datetime | None = None
    job_id: int | None = None
    path: str = ""
    counts: dict = field(default_factory=dict)
    error: str = ""
    rollback: bool = False           # 能回滚：页面导入、已完成、本批有新建条目
    rolled_back: bool = False        # 已回滚（未撤销）
    regression_label: str = ""       # #2040 回归评测：评测批次写本次结果，其余批次写其后第一次评测的结果或“未跑回归”


def _eval_label(c: dict) -> str:
    acc = c.get("accuracy_with_kb") if c.get("compare") else c.get("accuracy")
    pct = f" · {round(float(acc) * 100)}%" if isinstance(acc, (int, float)) else ""
    return ("达标" if c.get("passed") else "未达标") + pct


def regression_labels(rows: list[Batch]) -> None:
    """#2040：按创建时间给每个批次标回归评测结果（只读计数，不跑评测）。"""
    evals = sorted((b for b in rows if b.kind == "eval" and b.status == "done"), key=lambda b: b.created_at)
    for b in rows:
        if b.kind == "eval":
            b.regression_label = _eval_label(b.counts) if b.status == "done" else ""
            continue
        nxt = next((e for e in evals if e.created_at >= b.created_at), None)
        b.regression_label = f"回归{_eval_label(nxt.counts)}" if nxt else "未跑回归"


def _detail(row: AuditLog) -> dict:
    try:
        d = json.loads(row.detail or "{}")
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


def list_batches(db: Session, limit: int = LIST_LIMIT) -> list[Batch]:
    rows = list(db.scalars(select(AuditLog).where(AuditLog.action == ACTION)
                           .order_by(AuditLog.id.desc()).limit(limit * 2)))
    done_by_job: dict[int, tuple[AuditLog, dict]] = {}
    out: list[Batch] = []
    for row in rows:
        d = _detail(row)
        if d.get("job_id"):
            done_by_job.setdefault(int(d["job_id"]), (row, d))   # 同一任务重跑时取最近一条
            continue
        kind = str(d.get("kind", ""))
        out.append(Batch(kind=kind, name=KIND_NAMES.get(kind, kind), status="done" if row.result != "error" else "failed",
                         source=str(d.get("source", "cli")), created_by=row.actor, created_at=row.at,
                         finished_at=row.at, path=str(d.get("path", "")), counts=d.get("counts") or {}))
    for job in db.scalars(select(Job).where(Job.kind.in_(list(JOB_KINDS))).order_by(Job.id.desc()).limit(limit)):
        kind = JOB_KINDS[job.kind]
        try:
            payload = json.loads(job.payload or "{}")
        except ValueError:
            payload = {}
        b = Batch(kind=kind, name=KIND_NAMES[kind], status=job.status, source="page", created_by=job.created_by,
                  created_at=job.created_at, finished_at=job.finished_at, job_id=job.id,
                  path=str(payload.get("path", "")), error=job.last_error)
        if job.id in done_by_job:
            row, d = done_by_job[job.id]
            b.counts = d.get("counts") or {}
            if job.status == jobs.DONE and row.result == "error":
                b.status = "failed"
            b.rollback = kind == "import" and job.status == jobs.DONE and bool(d.get("doc_ids"))
        out.append(b)
    rolled = _rolled(db)
    for b in out:
        b.rolled_back = b.job_id in rolled
    out.sort(key=lambda b: aware(b.created_at) or b.created_at, reverse=True)
    return out[:limit]


# ---- 回滚（#1689）----

def _rolled(db: Session) -> dict[int, list[str]]:
    """当前仍处于回滚状态的批次 → 本次回滚挂上归档的条目编号（按审计先后重放回滚 / 撤销）。"""
    state: dict[int, list[str]] = {}
    for row in db.scalars(select(AuditLog).where(AuditLog.action.in_((ROLLBACK_ACTION, UNDO_ACTION)))
                          .order_by(AuditLog.id)):
        d = _detail(row)
        jid = int(d.get("job_id") or 0)
        if row.action == ROLLBACK_ACTION:
            state[jid] = list(d.get("doc_ids") or [])
        else:
            state.pop(jid, None)
    return state


def _import_doc_ids(db: Session, job_id: int) -> list[str] | None:
    job = db.get(Job, job_id)
    if job is None or job.kind != IMPORT_JOB or job.status != jobs.DONE:
        return None
    for row in db.scalars(select(AuditLog).where(AuditLog.action == ACTION).order_by(AuditLog.id.desc())):
        d = _detail(row)
        if int(d.get("job_id") or 0) == job_id:
            return list(d.get("doc_ids") or [])
    return None


def _rescore(db: Session, actor: str) -> None:
    from . import health_snapshot
    health_snapshot.take(db, actor=actor, refresh=True)


def rollback(db: Session, user: User, job_id: int, reason: str) -> dict:
    """整批撤回：本批新建的条目挂上归档，按现状重算当天可写率。"""
    from ..models import KbItem
    from . import labels

    reason = reason.strip()
    if not reason:
        raise BatchError(400, "回滚要写理由")
    doc_ids = _import_doc_ids(db, job_id)
    if not doc_ids:
        raise BatchError(404, "没有可回滚的导入批次")
    if job_id in _rolled(db):
        raise BatchError(409, "这个批次已回滚")
    done = []
    for item in db.scalars(select(KbItem).where(KbItem.doc_id.in_(doc_ids))):
        if labels.set_archived(db, item.id, True):
            done.append(item.doc_id)
    db.commit()
    audit.record(db, actor=user.username, action=ROLLBACK_ACTION, result="allowed", job_id=job_id,
                 doc_ids=sorted(done), count=len(done), reason_len=len(reason), reason_hash=audit.digest(reason))
    _rescore(db, user.username)
    return {"job_id": job_id, "withdrawn": len(done), "rolled_back": True}


def undo_rollback(db: Session, user: User, job_id: int) -> dict:
    """撤销回滚：只摘掉本次回滚挂上的归档（之前就归档的不动），再重算可写率。"""
    from ..models import KbItem
    from . import labels

    rolled = _rolled(db)
    if job_id not in rolled:
        raise BatchError(404, "这个批次没有回滚")
    done = []
    for item in db.scalars(select(KbItem).where(KbItem.doc_id.in_(rolled[job_id] or [""]))):
        if labels.set_archived(db, item.id, False):
            done.append(item.doc_id)
    db.commit()
    audit.record(db, actor=user.username, action=UNDO_ACTION, result="allowed", job_id=job_id, count=len(done))
    _rescore(db, user.username)
    return {"job_id": job_id, "restored": len(done), "rolled_back": False}


# ---- 后台任务 ----

def _job_user(db: Session, payload: dict) -> User:
    user = db.get(User, int(payload.get("user_id") or 0))
    if user is None or not user.is_active or not is_admin(db, user):
        raise jobs.JobError("发起人不存在、已停用或不再是知识管理员", retry=False)
    return user


@jobs.handler(IMPORT_JOB)
def _run_import(payload: dict, ctx: jobs.JobContext) -> None:
    """页面发起的 kb-import：可重复执行（同一目录重导入为“无变化”）。"""
    from . import importer

    with SessionLocal() as db:
        user = _job_user(db, payload)
        try:
            path = resolve(str(payload.get("path", "")), want_dir=True)
        except BatchError as e:
            raise jobs.JobError(e.detail, retry=False) from e
        results = importer.import_dir(db, user, path, submit=bool(payload.get("submit")))
        counts = {k: sum(1 for r in results if r.action == k)
                  for k in ("created", "revised", "unchanged", "skipped", "error")}
        counts["total"] = len(results)
        counts["submit"] = bool(payload.get("submit"))
        record(db, actor=user.username, kind="import", counts=counts, path=str(payload.get("path", "")),
               source="page", job_id=ctx.job_id, doc_ids=[r.doc_id for r in results if r.action == "created" and r.doc_id])


@jobs.handler(EVAL_JOB)
def _run_eval(payload: dict, ctx: jobs.JobContext) -> None:
    """页面发起的 kb-eval（可选 --compare）：只记计数和是否达标。"""
    from . import compare, evaluate

    with SessionLocal() as db:
        user = _job_user(db, payload)
        try:
            path = resolve(str(payload.get("path", "")), want_dir=False)
            questions = evaluate.load_questions(path)
        except BatchError as e:
            raise jobs.JobError(e.detail, retry=False) from e
        except (evaluate.EvalError, ValueError) as e:
            raise jobs.JobError("题目文件格式不对", retry=False) from e
        if payload.get("compare"):
            cmp = compare.run(db, user, questions)
            counts = {"total": cmp.total, "compare": True, "passed": cmp.passed, "demo": cmp.demo,
                      "accuracy_with_kb": cmp.with_kb.get("accuracy"), "accuracy_no_kb": cmp.no_kb.get("accuracy")}
        else:
            rep = evaluate.run(db, user, questions)
            counts = {"total": rep.total, "compare": False, "accuracy": round(rep.accuracy, 4),
                      "passed": rep.accuracy >= get_settings().kb_eval_min_accuracy}
        record(db, actor=user.username, kind="eval", counts=counts, path=str(payload.get("path", "")),
               source="page", job_id=ctx.job_id)


# ---- 六期 #2176（总成 6.5 初筛，走查 B3）：入库批次页签前的初筛例外小表 ----
SCREEN_ACTION = "kb.collector_screen"
SCREEN_DAYS = 30
SCREEN_KINDS = ("candidate", "pending", "instruction")


def screen_rows(db: Session, days: int = SCREEN_DAYS, limit: int = 200) -> list[dict]:
    """近 days 天每个回传批次最近一次初筛的计数与文件 sha256（取自审计 kb.collector_screen，不调模型、不含原文）。"""
    out: dict[str, dict] = {}
    for a in db.scalars(select(AuditLog).where(AuditLog.action == SCREEN_ACTION, AuditLog.at >= utcnow() - timedelta(days=days))
                        .order_by(AuditLog.id.desc()).limit(limit)):
        d = _detail(a)
        name = str(d.get("batch", ""))[:64]
        if not name or name in out:
            continue
        row = {"batch": name, "at": a.at, "status": str(d.get("status", "")), "items": int(d.get("items") or 0),
               "dropped": int(d.get("dropped") or 0)}
        for k in SCREEN_KINDS:
            row[k] = int(d.get(k) or 0)
            row[f"{k}_sha256"] = [str(x)[:64] for x in (d.get(f"{k}_sha256") or [])][:50]
        out[name] = row
    return list(out.values())


def screen_table(db: Session) -> dict:
    """只列有例外（候选、待核对、页面含指令性文字）的批次；丢弃只计数（含无例外的批次）。"""
    rows = screen_rows(db)
    return {"items": [r for r in rows if any(r[k] for k in SCREEN_KINDS)], "dropped": sum(r["dropped"] for r in rows)}
