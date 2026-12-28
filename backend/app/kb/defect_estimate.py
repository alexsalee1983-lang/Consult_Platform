"""#2347（12-29 诊断处置第 3 条）：抽检不通过的归类取数，和已发布依据层缺陷率估计。

- fail_table（拍板 1 取数，只读）：自动发布（平台核验 / 知识审核 Agent）抽检不通过的版本按 原因 × 来源 × 类型 × 批次 计数。
  原因取 Agent 抽检逐项核对没过的项（CHECKS 键，一条没过几项各计一次）；人工抽检判的不通过记“人工抽检”。
  只给计数和批次号，不给评语原文、条款正文。
- 缺陷率估计（拍板 3）：从已发布现行、未下线的依据层（SRC、REF、ENF）版本里随机抽 N 条（默认 300），
  交知识审核 Agent 按 Agent 抽检同一套核对项判（agent_sample.judge，避开起草和审核家族）。
  **只估计、不生效**：不写 kb_reviews、不改 sample_state、不进 20 样本暂停窗口、不撤回、不登记质量事件。
  每条结论记审计 kb.defect_estimate（轮次号、版本号、类型、来源、批次、结论、没过的核对项键、模型家族；不记正文和理由），
  report 按轮次汇总缺陷率与 95% 置信区间（Wilson），按结果再定是否全量复检。
- 运维：python -m app.cli kb-sample-analysis（默认取数）| --estimate [N] [--seed S] | --report <轮次号>。
"""
from __future__ import annotations

import json
import math
import random
import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..models import AuditLog, KbItem, KbReview, KbVersion
from ..services import jobs
from . import agent_sample, autopublish, meta

JOB = "kb.defect_estimate"
ACTION = "kb.defect_estimate"
START = "kb.defect_estimate_start"
DEFAULT_N = 300
HUMAN = "人工抽检"
UNCLASSIFIED = "未归类"
KIND_LABELS = {**autopublish.KIND_LABELS, "": "人工审核"}


def fail_table(db: Session) -> dict:
    """抽检不通过的 原因 × 来源 × 类型 × 批次 计数（只读）。"""
    rows = db.scalars(select(KbVersion).where(KbVersion.sample_state == "failed",
                                              KbVersion.auto_review.in_((autopublish.PLATFORM, autopublish.AGENT))))
    cells: dict[tuple[str, str, str, str], int] = {}
    by_batch: dict[str, int] = {}
    total = 0
    for v in rows:
        total += 1
        batch = v.batch_key or "未分批"
        by_batch[batch] = by_batch.get(batch, 0) + 1
        for reason in reasons(v):
            key = (reason, autopublish.KIND_LABELS.get(v.auto_review, v.auto_review), v.item.doc_type, batch)
            cells[key] = cells.get(key, 0) + 1
    table = [{"reason": k[0], "source": k[1], "doc_type": k[2], "batch": k[3], "count": n}
             for k, n in sorted(cells.items(), key=lambda x: (-x[1], x[0]))]
    batches = sorted(by_batch.items(), key=lambda x: -x[1])
    top2 = sum(n for _, n in batches[:2])
    return {"failed": total, "table": table, "batches": [{"batch": b, "failed": n} for b, n in batches],
            "top2_share": round(top2 / total, 3) if total else 0.0}


def reasons(v: KbVersion) -> list[str]:
    """一条抽检不通过的原因键：Agent 抽检没过的核对项；人工抽检判的记 HUMAN。"""
    mine: KbReview | None = next((r for r in v.reviews if r.review_role == agent_sample.ROLE
                                  and r.decision == "reject"), None)
    if mine is None:
        return [HUMAN]
    checks = (mine.findings or {}).get("checks") or {}
    out = [agent_sample.CHECKS[k] for k in agent_sample.CHECKS
           if isinstance(checks.get(k), dict) and checks[k].get("pass") is not True]
    return out or [UNCLASSIFIED]


def population(db: Session) -> list[int]:
    """已发布现行、未下线的依据层版本编号。"""
    return list(db.scalars(select(KbVersion.id).join(KbItem, KbItem.current_version_id == KbVersion.id)
                           .where(KbVersion.status == "published", KbItem.retired.is_(False),
                                  KbItem.doc_type.in_(meta.KNOWLEDGE_LAYERS["依据"])).order_by(KbVersion.id)))


def enqueue(db: Session, created_by: str, n: int = DEFAULT_N, seed: int | None = None) -> tuple[str, int, int]:
    """随机抽 n 条排估计任务；返回 (轮次号, 总体条数, 抽中条数)。总体为空不排队，轮次号为空串。"""
    ids = population(db)
    if not ids:
        return "", 0, 0
    picked = sorted(random.Random(seed).sample(ids, min(n, len(ids))))
    run = secrets.token_hex(4)
    audit.record(db, actor=created_by, action=START, result="allowed", run=run, population=len(ids),
                 drawn=len(picked), seed=seed)
    for i in range(0, len(picked), agent_sample.ENQUEUE_BATCH):
        jobs.enqueue(db, JOB, {"run": run, "version_ids": picked[i:i + agent_sample.ENQUEUE_BATCH]},
                     created_by=created_by, max_attempts=2)
    return run, len(ids), len(picked)


def estimate_one(db: Session, run: str, v: KbVersion) -> str:
    """判一条，只记审计，不改任何业务数据。返回 passed / failed / unsure。"""
    verdict, _note, findings, _model, family = agent_sample.judge(db, v)
    checks = findings.get("checks") or {}
    failed = [k for k in agent_sample.CHECKS if verdict == "failed" and not (checks.get(k) or {}).get("pass")]
    audit.record(db, actor=agent_sample.REVIEWER, action=ACTION, result="allowed", run=run, version_id=v.id,
                 doc_type=v.item.doc_type, source=v.auto_review or "", batch=v.batch_key or "",
                 verdict=verdict, failed_checks=failed, model_family=family)
    return verdict


def run_batch(db: Session, run: str, ids: list[int]) -> dict[str, int]:
    counts: dict[str, int] = {}
    done = {int(json.loads(d).get("version_id", 0)) for d in db.scalars(
        select(AuditLog.detail).where(AuditLog.action == ACTION, AuditLog.detail.contains(f'"{run}"'))) if run in d}
    for vid in ids:
        if vid in done:                              # 重试只判剩下的（#2368）
            continue
        v = db.get(KbVersion, vid)
        out = estimate_one(db, run, v) if v is not None else "skipped"
        counts[out] = counts.get(out, 0) + 1
    return counts


@jobs.handler(JOB, with_db=True)
def _job(db: Session, payload: dict, ctx: jobs.JobContext) -> None:
    run_batch(db, str(payload.get("run") or ""), [int(x) for x in payload.get("version_ids", [])])


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n <= 0:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def report(db: Session, run: str) -> dict:
    """按轮次汇总：抽中 / 已判 / 通过 / 不通过 / 拿不准，缺陷率（不通过 ÷ 下了结论的）与 95% 区间，按核对项、类型、来源计数。"""
    start = db.scalar(select(AuditLog.detail).where(AuditLog.action == START, AuditLog.detail.contains(f'"{run}"')))
    drawn = json.loads(start).get("drawn", 0) if start else 0
    pop = json.loads(start).get("population", 0) if start else 0
    seen: dict[int, dict] = {}
    for d in db.scalars(select(AuditLog.detail).where(AuditLog.action == ACTION, AuditLog.detail.contains(f'"{run}"'))
                        .order_by(AuditLog.id)):
        x = json.loads(d)
        if x.get("run") == run:
            seen[int(x["version_id"])] = x          # 任务重试判了两次的取最后一次
    verdicts = {"passed": 0, "failed": 0, "unsure": 0}
    by_check: dict[str, int] = {}
    by_type: dict[str, list[int]] = {}
    by_source: dict[str, list[int]] = {}
    for x in seen.values():
        verdict = x.get("verdict", "unsure")
        verdicts[str(verdict)] = verdicts.get(str(verdict), 0) + 1
        for k in x.get("failed_checks") or []:
            name = agent_sample.CHECKS.get(k, k)
            by_check[name] = by_check.get(name, 0) + 1
        for group, key in ((by_type, x.get("doc_type", "")), (by_source, KIND_LABELS.get(x.get("source", ""), "其他"))):
            g = group.setdefault(key, [0, 0])
            if verdict in ("passed", "failed"):
                g[0] += 1
                g[1] += verdict == "failed"
    decided = verdicts["passed"] + verdicts["failed"]
    lo, hi = wilson(verdicts["failed"], decided)
    return {"run": run, "population": pop, "drawn": drawn, "judged": len(seen), **verdicts, "decided": decided,
            "defect_rate": round(verdicts["failed"] / decided, 4) if decided else 0.0,
            "ci95": [round(lo, 4), round(hi, 4)], "by_check": by_check,
            "by_type": {k: {"decided": a, "failed": b} for k, (a, b) in sorted(by_type.items())},
            "by_source": {k: {"decided": a, "failed": b} for k, (a, b) in sorted(by_source.items())}}
