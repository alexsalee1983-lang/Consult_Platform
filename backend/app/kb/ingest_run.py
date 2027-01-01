"""知识入库流水线（#1222，负责人 2026-12-11“流程按照业界方案简化优化一下”）：单处、按批次、评测回滚、例外清单。

python -m app.cli kb-ingest-run <回传批次目录> --as <知识专家或知识管理员>     一次跑完第 2～5 步
python -m app.cli kb-batch-rollback <批次号> --as <知识管理员>                手工整批撤回
python -m app.cli kb-ingest-exceptions                                       例外清单

六步（第 1 步采集机采集、推资料仓不在平台内）：
2. 核对回传批次的清单、哈希、白名单（gap_pool.import_return），不过的整批拒收。
3. 从原件切条，跑 sources.verify 和 guard（autopublish.run），通过的直接发布：不设候选观察期，以“入库批次”为版本单位，
   版本记 batch_key = G-<清单哈希前缀>（与投毒防护 B42 的批次同一列，批次处置也能一键清除）。核验没过的转人工审核。
4. 本批有发布时，跑回归题集 kb-eval（eval_gate 同一题集，KB_INGEST_EVAL_QUESTIONS 可另指）：准确率低于 KB_EVAL_MIN_ACCURACY，
   或比上一个发布批次下降超过 KB_INGEST_EVAL_DROP_MAX，本批自动整批撤回（withdraw），进例外清单。
5. 评测通过后，本批抽中的版本排 Agent 抽检（#1173 口径，agent_sample）；不通过的单条撤回，校准的 10% 留给人工后补。
6. 例外清单（exceptions）是唯一的人工入口：核验失败、Agent 拿不准、整批 / 单条撤回。

撤回（withdraw）：版本退回人工审核（in_review，candidate_result 记 rolled_back / withdrawn），删检索切片；
本批之前的现行版本恢复为现行，没有就让条目暂时没有现行版本（检索查不到）。
同一批次（清单哈希相同）只处理一次；worker 每 KB_INGEST_SCAN_SECONDS 秒（默认 15 分钟，#1928）扫 KB_INGEST_DIR 下的批次目录排任务 kb.ingest_run。
单批出错（#1860，如 ReviewError）按批次隔离：本批已发布的整批撤回、记 error 进例外清单（“入库出错”，说明记 status 和平台说明），
后面的批次照常处理；同一批次不再自动重跑，由知识管理员在例外清单里重新提交（retry_batch，排 kb.ingest_run {"retry": 批次号}）。
退出码：0 发布（或无新资料、已处理过）/ 1 出错 / 2 核对不过整批拒收 / 3 评测退化整批撤回。
审计 kb.ingest_batch / kb.ingest_withdraw 只记批次号、编号、计数、准确率和结论，不记正文、文件名和网址。
"""
from __future__ import annotations

import json
import logging
import tempfile
import time
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from ..core import audit
from ..core.config import get_settings
from ..core.db import utcnow
from ..models import AuditLog, Job, KbChunk, KbItem, KbReview, KbVersion, User
from ..services import jobs
from . import acquisition as acq
from . import autopublish
from . import candidate

log = logging.getLogger(__name__)

ACTION = "kb.ingest_batch"
WITHDRAW = "kb.ingest_withdraw"
RESOLVE = "kb.ingest_exception"   # AC-kact-16：例外清单逐条补来源 / 撤回 / 放行
JOB = "kb.ingest_run"
PREFIX = "G-"
ROLLED_BACK, WITHDRAWN = "rolled_back", "withdrawn"
EXIT = {"published": 0, "empty": 0, "skipped": 0, "error": 1, "rejected": 2, ROLLED_BACK: 3}
EXCEPTION_KINDS = {"verify_failed": "核验失败", "unsure": "Agent 拿不准", ROLLED_BACK: "整批撤回", WITHDRAWN: "单条撤回",
                   "batch_rejected": "整批拒收", "batch_error": "入库出错", "expire_flag": "到期异常",
                   "source_url": "补依据后缺白名单来源网址", "sample_overdue": "候选抽检超 3 天",
                   "screen_candidate": "初筛候选", "url_failed": "同一网址连续采集失败"}
REJECTED_DAYS = 30
# #2040 v10 例外清单：分组（exc 例外 / pack 下发包异常 / poison 投毒）与 Agent 建议（默认按建议处理）
EXCEPTION_GROUPS = {"batch_rejected": "pack", "url_failed": "pack"}
AGENT_ADVICE = {"verify_failed": "补来源后发布", "unsure": "抽检复核后放行", ROLLED_BACK: "确认撤回，不再入库",
                WITHDRAWN: "确认撤回，不再入库", "batch_rejected": "核对下发包与白名单后重新投料",
                "batch_error": "重新提交本批次", "expire_flag": "核对实施 / 废止日期后放行",
                "sample_overdue": "知识专家抽检后放行", "screen_candidate": "核对许可与相关度，随本批入库审核",
                "url_failed": "核对来源网址是否改版或下线，改址后重新下发或转人工下载"}


class IngestError(ValueError):
    pass


@dataclass
class IngestResult:
    batch: str
    status: str = "published"          # published / empty / skipped / rejected / rolled_back / error
    published: int = 0
    manual: int = 0
    unchanged: int = 0
    sampled: int = 0
    accuracy: float | None = None
    previous: float | None = None
    reason: str = ""
    manual_reasons: dict[str, int] = field(default_factory=dict)   # #1749：转人工份数按核验没过的规则计
    problems: list[str] = field(default_factory=list)
    report: acq.ReturnReport | None = field(default=None, repr=False)   # 第 2 步核对结果（页面导入要据此推入库报警）

    @property
    def stored(self) -> int:
        """本批入库数（发布 + 转人工 + 未变），与入库报警 check_intake 同口径。"""
        return self.published + self.manual + self.unchanged

    @property
    def exit_code(self) -> int:
        return EXIT.get(self.status, 1)


def batch_id(ref: str) -> str:
    return ref if ref.startswith(PREFIX) else PREFIX + ref


def is_ingest(v: KbVersion) -> bool:
    return (v.batch_key or "").startswith(PREFIX) and v.auto_review in (autopublish.PLATFORM, autopublish.AGENT)


def _batch_logs(db: Session, batch: str) -> list[AuditLog]:
    rows = db.scalars(select(AuditLog).where(AuditLog.action == ACTION, AuditLog.detail.like(f'%"batch": "{batch}"%'))
                      .order_by(AuditLog.id))
    return list(rows)


def seen(db: Session, batch: str) -> bool:
    return bool(_batch_logs(db, batch))


def last_status(db: Session, batch: str) -> str:
    logs = _batch_logs(db, batch)
    return str(_detail(logs[-1]).get("status", "")) if logs else ""


def _why(e: Exception) -> str:
    """出错说明：ReviewError 记 status 和平台说明（不含客户原文）；其他只记类型（异常原文可能带文件名、网址）。"""
    from .review import ReviewError

    if isinstance(e, ReviewError):
        return f"{e.status}：{e}"[:200]
    if isinstance(e, IntegrityError):   # #1941：只追加约束名，便于定位撞了哪个唯一约束；SQL 与参数原文不记
        name = getattr(getattr(e.orig, "diag", None), "constraint_name", None)
        return f"IntegrityError：{name}"[:200] if name else "IntegrityError"
    return type(e).__name__


def _detail(a: AuditLog) -> dict:
    try:
        d = json.loads(a.detail or "{}")
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


def previous_accuracy(db: Session) -> float | None:
    """上一个发布批次的回归评测准确率（没有评测过的批次不算）。"""
    for a in db.scalars(select(AuditLog).where(AuditLog.action == ACTION, AuditLog.result == "allowed")
                        .order_by(AuditLog.id.desc()).limit(200)):
        d = _detail(a)
        if d.get("status") == "published" and isinstance(d.get("accuracy"), (int, float)):
            return float(d["accuracy"])
    return None


def questions_path() -> Path:
    from ..services import eval_gate

    s = get_settings()
    return eval_gate.kb_questions_path(s.kb_ingest_eval_questions)


def evaluate(db: Session, user: User, questions: Path) -> float:
    """回归题集准确率（kb-eval 同一口径）。单独成函数便于测试替换。"""
    from . import evaluate as ev

    return ev.run(db, user, ev.load_questions(questions)).accuracy


def _embed(db: Session, ids: list[int]) -> None:
    """评测前把本批向量化做完（否则新条目只能走全文，评测偏低）；没接向量服务时跳过。"""
    from ..services import gateway
    from .search import embed_version

    if not ids or db.get_bind(KbChunk).dialect.name != "postgresql" or not gateway.embedding_enabled():
        return
    for vid in ids:
        try:
            embed_version(db, vid)
        except gateway.GatewayError:
            log.warning("入库批次评测前向量化失败，版本 %s 留给后台任务", vid)
            db.rollback()


def withdraw(db: Session, v: KbVersion, actor: str, reason: str) -> bool:
    """撤回一个已发布版本：退回人工审核、删切片，之前的现行版本恢复。返回是否撤回了（已不是已发布的不动）。
    #2243：先从库里重读状态，手里的旧对象不能把别的任务已驳回的版本改回在审。"""
    db.refresh(v, ["status"])
    if v.status != "published":
        return False
    item = v.item
    if item.current_version_id == v.id:
        prev = next((o for o in sorted(item.versions, key=lambda o: o.version, reverse=True)
                     if o.version < v.version and o.status == "superseded" and o.published_at is not None), None)
        if prev is not None:
            prev.status = "published"
        item.current_version_id, item.updated_at = (prev.id if prev is not None else None), utcnow()
    db.execute(delete(KbChunk).where(KbChunk.version_id == v.id))
    v.status, v.candidate_result = "in_review", reason
    if v.sample_state == "pending":
        v.sample_state = ""
    db.commit()
    audit.record(db, actor=actor, action=WITHDRAW, result="allowed", doc_id=item.doc_id, version=v.version,
                 batch=v.batch_key, reason=reason)
    return True


def rollback(db: Session, batch: str, actor: str, reason: str = ROLLED_BACK) -> int:
    """整批撤回：本批平台核验发布（含知识审核 Agent 补全后发布，#1986）、仍是已发布的版本逐个撤回。返回撤回数。"""
    batch = batch_id(batch)
    rows = db.scalars(select(KbVersion).where(KbVersion.batch_key == batch,
                                              KbVersion.auto_review.in_((autopublish.PLATFORM, autopublish.AGENT)))
                      .order_by(KbVersion.id.desc()))
    return sum(1 for v in rows if withdraw(db, v, actor, reason))


def _record(db: Session, actor: str, r: IngestResult) -> IngestResult:
    result = {"rejected": "blocked", "error": "error"}.get(r.status, "allowed")
    audit.record(db, actor=actor, action=ACTION, result=result, batch=r.batch, status=r.status, published=r.published,
                 manual=r.manual, unchanged=r.unchanged, sampled=r.sampled, accuracy=r.accuracy, previous=r.previous,
                 reason=r.reason, manual_reasons=r.manual_reasons)
    return r


def publish(db: Session, user: User, manifest: Path, src_dir: Path, batch: str, *,
            questions: Path | None) -> IngestResult:
    """第 3～5 步：发布、评测（questions 为空 = 不评测）、退化回滚、排 Agent 抽检。"""
    batch = batch_id(batch)
    out = IngestResult(batch=batch)
    rep = autopublish.run(db, user, manifest, src_dir, batch=batch, sample=False)
    out.published = len(rep.version_ids)
    out.manual = sum(d.manual + d.agent for d in rep.docs)   # 批次内 Agent 补全已同步做完（#1986），转人工的计入 manual
    out.unchanged = sum(d.unchanged for d in rep.docs)
    out.manual_reasons = rep.manual_reasons()
    if rep.suspended:
        out.reason = "自动发布暂停中，整批转人工审核"
    if not out.published:
        out.status = "empty" if not out.manual else "published"
        return _record(db, user.username, out)
    if questions is not None:
        _embed(db, rep.version_ids)
        s = get_settings()
        try:
            out.accuracy = round(evaluate(db, user, questions), 4)
        except Exception as e:  # noqa: BLE001 评测出错不能留下“已发布却没评测”的批次
            db.rollback()
            log.warning("入库批次 %s 回归评测出错（%s），整批撤回", batch, type(e).__name__)
            out.status, out.reason = ROLLED_BACK, f"回归评测出错（{type(e).__name__}），整批撤回"
            rollback(db, batch, user.username)
            return _record(db, user.username, out)
        out.previous = previous_accuracy(db)
        if out.accuracy < s.kb_eval_min_accuracy:
            out.reason = f"回归评测准确率 {out.accuracy:.1%} 低于 {s.kb_eval_min_accuracy:.0%}"
        elif out.previous is not None and out.accuracy < out.previous - s.kb_ingest_eval_drop_max:
            out.reason = f"回归评测准确率 {out.accuracy:.1%} 比上一批 {out.previous:.1%} 下降"
        if out.reason:
            out.status = ROLLED_BACK
            rollback(db, batch, user.username)
            return _record(db, user.username, out)
    out.sampled = len(rep.sample_ids)
    if rep.sample_ids:
        from . import agent_sample

        agent_sample.enqueue(db, user.username, rep.sample_ids)
    return _record(db, user.username, out)


def run(db: Session, user: User, batch_dir: Path, *, questions: Path | None, retry: bool = False) -> IngestResult:
    """第 2～5 步，一个回传批次目录（manifest.json + 文件）。同一批次只处理一次；retry=True 时上次出错的批次再跑一次。"""
    from . import gap_loop

    try:
        ref = gap_loop.batch_ref(batch_dir)
    except OSError:
        return IngestResult(batch="", status="error", reason=f"批次目录缺 {acq.RETURN_MANIFEST}")
    batch = batch_id(ref)
    if seen(db, batch) and not (retry and last_status(db, batch) == "error"):
        return IngestResult(batch=batch, status="skipped", reason="这个批次已处理过")
    if questions is not None and not questions.is_file():
        return IngestResult(batch=batch, status="error", reason="回归题集文件不存在，不入库")
    try:
        return _run(db, user, batch_dir, batch, questions)
    except (ValueError, OSError, SQLAlchemyError) as e:   # #1860/#1941：单批出错（含撞约束）按批次隔离，记档进例外清单，不让整个任务失败
        db.rollback()
        log.warning("入库批次 %s 出错（%s），记入例外清单", batch, type(e).__name__)
        rollback(db, batch, user.username)       # 出错前已发布的不能留成“已发布却没评测”
        return _record(db, user.username, IngestResult(batch=batch, status="error", reason=_why(e)))


def _run(db: Session, user: User, batch_dir: Path, batch: str, questions: Path | None) -> IngestResult:
    from . import gap_pool

    report, _closed = gap_pool.import_return(db, batch_dir, actor=user.username)
    if not report.ok:
        out = IngestResult(batch=batch, status="rejected", reason="清单、哈希或白名单核对不过，整批拒收",
                           problems=list(report.problems[:20]), report=report)
        return _record(db, user.username, out)
    text, _unmatched = gap_pool.publish_manifest(db, batch_dir, skip=set(report.listing))
    if len(text.splitlines()) <= 1:
        out = _record(db, user.username, IngestResult(batch=batch, status="empty"))
    else:
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp) / "manifest.csv"
            manifest.write_text(text, encoding="utf-8")
            out = publish(db, user, manifest, batch_dir, batch, questions=questions)
    out.report = report
    return out


# ---- 例外清单 ----

def exceptions(db: Session, limit: int = 500) -> list[dict]:
    """唯一的人工入口：核验失败、Agent 拿不准、整批 / 单条撤回的版本，以及近 30 天整批拒收的批次。只给编号和类别。"""
    from . import agent_sample

    out: list[dict] = []
    cols = (KbVersion.id, KbVersion.version, KbVersion.batch_key, KbVersion.candidate_result, KbItem.doc_id)
    verified = (select(KbReview.id).where(KbReview.version_id == KbVersion.id, KbReview.reviewer == autopublish.PLATFORM)
                .exists())   # #1403：只取列，平台核验记录用 EXISTS，不逐条懒加载审核记录与条目
    rows = db.execute(select(*cols, verified.label("verified")).join(KbItem, KbItem.id == KbVersion.item_id)
                      .where(KbItem.retired.is_(False), KbItem.import_key.like("src-%"),
                             KbVersion.status == "in_review").order_by(KbVersion.id.desc()).limit(limit))
    for v in rows:
        if v.candidate_result in (ROLLED_BACK, WITHDRAWN, "returned"):
            kind = ROLLED_BACK if v.candidate_result == ROLLED_BACK else WITHDRAWN
        elif not v.verified:
            kind = "verify_failed"
        else:
            continue
        out.append(_row(kind, v))
    flagged = (select(KbReview.id).where(KbReview.version_id == KbVersion.id, KbReview.review_role == agent_sample.ROLE,
                                         KbReview.decision == "flag").exists())
    unsure = db.execute(select(*cols).join(KbItem, KbItem.id == KbVersion.item_id)   # 六期 B88：候选拿不准的也列
                        .where(KbItem.retired.is_(False), KbVersion.status.in_(("published", candidate.STATUS)),
                               KbVersion.sample_state == "pending", flagged)
                        .order_by(KbVersion.id.desc()).limit(limit))
    out += [_row("unsure", v) for v in unsure]
    overdue = db.execute(select(*cols).join(KbItem, KbItem.id == KbVersion.item_id)  # 六期 B88：候选抽检超 3 天（拿不准的已列，不重复）
                         .where(KbItem.retired.is_(False), candidate.sample_overdue(), ~flagged)
                         .order_by(KbVersion.id.desc()).limit(limit))
    out += [_row("sample_overdue", v) for v in overdue]
    out += _expire_rows(db, limit)
    from . import evidence_fill        # issue 2055 第 4 条：非 SRC 补依据后仍缺白名单来源网址的单列（只列出，到审核页处理）
    out += [{"kind": "source_url", "label": EXCEPTION_KINDS["source_url"], **r} for r in evidence_fill.missing_source(db, limit)]
    since = utcnow() - timedelta(days=REJECTED_DAYS)
    for a in db.scalars(select(AuditLog).where(AuditLog.action == ACTION, AuditLog.result == "blocked",
                                               AuditLog.at >= since).order_by(AuditLog.id.desc()).limit(50)):
        out.append({"kind": "batch_rejected", "label": EXCEPTION_KINDS["batch_rejected"],
                    "batch": str(_detail(a).get("batch", "")), "at": a.at.isoformat() if a.at else ""})
    from . import batches        # 六期 #2176（总成 6.5）：初筛“候选”按批进例外清单，只给批次名与条数
    out += [{"kind": "screen_candidate", "label": EXCEPTION_KINDS["screen_candidate"], "batch": r["batch"],
             "count": r["candidate"], "at": r["at"].isoformat() if r["at"] else ""}
            for r in batches.screen_rows(db) if r["candidate"]]
    from . import url_streak     # 六期 #2231（总成 6.5）：同一网址连续采集失败满 3 次，只给网址哈希、次数与原因类别
    out += [{"kind": "url_failed", "label": EXCEPTION_KINDS["url_failed"],
             "reason_label": acq.MANUAL_REASONS.get(r["reason"], ""), **r} for r in url_streak.cards(db)]
    return _marked(out + error_batches(db))


def _marked(rows: list[dict]) -> list[dict]:
    """#2040：每项补编号 id（版本例外 V+版本号，批次例外 B+批次名 / 时间）、done（清单只列未处理的，恒为 False）、
    group 分组与 agent_advice。编号只用版本号与批次名，不含原文。"""
    seen: set[str] = set()
    for r in rows:
        base = f"V{r['version_id']}" if r.get("version_id") else f"B-{r.get('batch') or r.get('at', '')}"
        rid, n = base, 1
        while rid in seen:
            n += 1
            rid = f"{base}-{n}"
        seen.add(rid)
        r.update(id=rid, done=False, group=EXCEPTION_GROUPS.get(r["kind"], "exc"), agent_advice=AGENT_ADVICE.get(r["kind"], ""))
    return rows


RESOLVE_DECISIONS = {"source": "补来源", "withdraw": "撤回", "release": "放行"}


class ResolveError(ValueError):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def exception_kind(db: Session, v: KbVersion) -> str:
    """这个版本在例外清单里的类别（与 exceptions 同口径）；不在清单里返回空串。"""
    from . import agent_sample

    if v.item.retired:
        return ""
    if v.status == candidate.STATUS and v.sample_state == "pending":     # 六期 B88：候选不限 SRC，与 exceptions 同口径
        flagged = db.scalar(select(KbReview.id).where(KbReview.version_id == v.id, KbReview.review_role == agent_sample.ROLE,
                                                      KbReview.decision == "flag").limit(1))
        overdue = db.scalar(select(KbVersion.id).where(KbVersion.id == v.id, candidate.sample_overdue()))
        return "unsure" if flagged else ("sample_overdue" if overdue else "")
    if not (v.item.import_key or "").startswith("src-"):
        return ""
    if v.status == "in_review":
        if v.candidate_result in (ROLLED_BACK, WITHDRAWN, "returned"):
            return ROLLED_BACK if v.candidate_result == ROLLED_BACK else WITHDRAWN
        verified = db.scalar(select(KbReview.id).where(KbReview.version_id == v.id,
                                                       KbReview.reviewer == autopublish.PLATFORM).limit(1))
        return "" if verified else "verify_failed"
    if v.status == "published" and v.sample_state == "pending" and db.scalar(
            select(KbReview.id).where(KbReview.version_id == v.id, KbReview.review_role == agent_sample.ROLE,
                                      KbReview.decision == "flag").limit(1)):
        return "unsure"
    return ""


def resolve(db: Session, v: KbVersion, actor: str, decision: str, source: str = "", ref_code: str = "") -> str:
    """AC-kact-16：知识管理员逐条处理一个版本例外。补来源（写来源说明与文号后发布，只限待审的版本）/ 撤回（退出知识库）/
    放行（待审的直接发布；Agent 拿不准的判抽检通过）。审计只记决定、类别、条目编号与版本，不记补的来源原文。返回处理后的状态。"""
    from .review import publish as rv_publish
    from .review import publish_gate

    kind = exception_kind(db, v)
    if not kind:
        raise ResolveError(404, "这个版本不在例外清单里")
    if decision not in RESOLVE_DECISIONS:
        raise ResolveError(422, "decision 只能是 source / withdraw / release")
    pending = v.status == "in_review"
    if pending and decision != "withdraw":      # #1923：先过发布前检查再写 approve；拦截审计会提交会话，不能带上半截改动
        publish_gate(db, v)
    if decision == "source":
        if not pending:
            raise ResolveError(422, "只有待审的版本可以补来源")
        if not source.strip():
            raise ResolveError(422, "补来源要写来源说明")
        v.source_detail = source.strip()[:300]
        if ref_code.strip():
            v.ref_code = ref_code.strip()[:100]
    if decision == "withdraw":
        if not pending:
            withdraw(db, v, actor, WITHDRAWN)
        db.execute(delete(KbChunk).where(KbChunk.version_id == v.id))
        v.status = "rejected"
    elif pending:
        db.add(KbReview(version_id=v.id, reviewer=actor, review_role="admin", decision="approve",
                        comment="例外清单" + RESOLVE_DECISIONS[decision]))
        try:                                    # #1923：发布失败整体回滚，不残留 approve 记录和来源说明
            db.flush()
            rv_publish(db, v)                   # 发布内部一并提交（检查已先过，这里不会再因拦截提交半截改动）
        except Exception:
            db.rollback()
            raise
    else:
        db.add(KbReview(version_id=v.id, reviewer=actor, review_role="sample", decision="approve",
                        comment="例外清单放行"))
        v.sample_state = "passed"
    db.commit()
    audit.record(db, actor=actor, action=RESOLVE, result="allowed", decision=decision, kind=kind,
                 doc_id=v.item.doc_id, version=v.version, batch=v.batch_key)
    return v.status


def error_batches(db: Session) -> list[dict]:
    """#1860：入库出错、还没重新提交成功的批次（最近一次记档仍是 error），带出错说明，等知识管理员重新提交。"""
    out: list[dict] = []
    done: set[str] = set()
    for a in db.scalars(select(AuditLog).where(AuditLog.action == ACTION).order_by(AuditLog.id.desc()).limit(500)):
        d = _detail(a)
        batch = str(d.get("batch", ""))
        if not batch or batch in done:
            continue
        done.add(batch)
        if d.get("status") == "error":
            out.append({"kind": "batch_error", "label": EXCEPTION_KINDS["batch_error"], "batch": batch,
                        "reason": str(d.get("reason", "")), "at": a.at.isoformat() if a.at else ""})
    return out


def retry_batch(db: Session, batch: str, actor: str) -> int | None:
    """例外清单里重新提交一个入库出错的批次：排 kb.ingest_run {"retry": 批次号}。不是出错状态的批次返回 None。"""
    batch = batch_id(batch)
    if last_status(db, batch) != "error":
        return None
    job_id = jobs.enqueue(db, JOB, {"retry": batch}, created_by=actor, max_attempts=1)
    audit.record(db, actor=actor, action="kb.ingest_retry", result="allowed", batch=batch, job_id=job_id)
    return job_id


def _expire_rows(db: Session, limit: int) -> list[dict]:
    """#1586 总成 6.7：依据层到期有异常（auto_renew 标待复查）进例外清单，卡内到抽检页签了结（同我的任务待复查卡的落点）。"""
    from . import auto_renew, meta, recheck

    types = meta.KNOWLEDGE_LAYERS["依据"]
    rows = db.execute(select(KbVersion.id, KbVersion.version, KbVersion.batch_key, KbItem.doc_id, KbItem.knowledge_kind,
                             KbItem.doc_type)
                      .join(KbItem, KbItem.current_version_id == KbVersion.id)
                      .where(KbItem.retired.is_(False), KbItem.doc_type.in_(types),
                             KbVersion.recheck_state.in_(recheck.OPEN_STATES),
                             KbVersion.recheck_reason.like(f"{auto_renew.REASON}%"))
                      .order_by(KbVersion.id.desc()).limit(limit))
    return [{**_row("expire_flag", v), "tab": "sample"} for v in rows
            if meta.layer_of(v.doc_type, v.knowledge_kind) == "依据"]


def _row(kind: str, v: Any) -> dict:
    """v：只读行（版本编号、版本号、批次、条目编号）。"""
    return {"kind": kind, "label": EXCEPTION_KINDS[kind], "doc_id": v.doc_id, "version": v.version,
            "version_id": v.id, "batch": v.batch_key or ""}


# ---- 定时 ----

def pending_dirs(db: Session) -> list[Path]:
    """KB_INGEST_DIR 下还没处理过的批次目录（含 manifest.json），按名称排序。"""
    from . import gap_loop

    root = get_settings().kb_ingest_dir
    if not root or not Path(root).is_dir():
        return []
    out = []
    for d in sorted(p for p in Path(root).iterdir() if p.is_dir() and (p / acq.RETURN_MANIFEST).is_file()):
        if not seen(db, batch_id(gap_loop.batch_ref(d))):
            out.append(d)
    return out


def enqueue_due(db: Session) -> int | None:
    """worker 周期扫描调用（#1928）：配了 KB_INGEST_DIR、KB_INGEST_USER 且有新批次时排一个任务；已有没做完的不重复排。"""
    s = get_settings()
    if not s.kb_ingest_dir or not s.kb_ingest_user or not pending_dirs(db):
        return None
    busy = db.scalar(select(Job.id).where(Job.kind == JOB, Job.status.in_((jobs.QUEUED, jobs.RUNNING))).limit(1))
    if busy is not None:
        return None
    return jobs.enqueue(db, JOB, {}, created_by="platform", max_attempts=1)


def _retry_dir(batch: str) -> Path | None:
    from . import gap_loop

    root = get_settings().kb_ingest_dir
    if not root or not Path(root).is_dir():
        return None
    return next((p for p in sorted(Path(root).iterdir()) if p.is_dir() and (p / acq.RETURN_MANIFEST).is_file()
                 and batch_id(gap_loop.batch_ref(p)) == batch), None)


# #2560：单轮最多跑多少批、用时占本种类时限的比例；到了就停，剩下的批次留待下一轮扫描（KB_INGEST_SCAN_SECONDS）再排，不整轮超时失败。
MAX_BATCHES_PER_RUN = 20
BUDGET_RATIO = 0.8


def run_pending(db: Session, retry: str = "", *, max_batches: int | None = None,
                budget_seconds: float | None = None) -> list[IngestResult]:
    """没处理过的批次逐个跑（单批出错不影响后面的）；retry 给批次号时先把这个出错批次再跑一次。
    max_batches / budget_seconds 给了时，跑满批数或用时到了就不再开新批次，剩下的留待下一轮。"""
    s = get_settings()
    user = db.scalar(select(User).where(User.username == s.kb_ingest_user))
    if user is None:
        raise IngestError("KB_INGEST_USER 指定的账号不存在")
    start = time.monotonic()
    out = []
    if retry and (d := _retry_dir(batch_id(retry))) is not None:
        out.append(run(db, user, d, questions=questions_path(), retry=True))
    for d in pending_dirs(db):
        if max_batches is not None and len(out) >= max_batches:
            break
        if budget_seconds is not None and time.monotonic() - start >= budget_seconds:
            break
        out.append(run(db, user, d, questions=questions_path()))
    return out


@jobs.handler(JOB, with_db=True)
def _job(db: Session, payload: dict, ctx: jobs.JobContext) -> None:  # noqa: ARG001
    limit = jobs.job_timeout(JOB)
    budget = limit * BUDGET_RATIO if limit else None
    for r in run_pending(db, str(payload.get("retry", "")), max_batches=MAX_BATCHES_PER_RUN, budget_seconds=budget):
        log.info("入库批次 %s：%s，发布 %d、转人工 %d", r.batch, r.status, r.published, r.manual)
