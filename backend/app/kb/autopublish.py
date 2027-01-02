"""依据原文自动核验发布（二期 B10，决策记录 2026-11-15“自动化优先”、二期开发计划第十二节公开知识一级）。

python -m app.cli kb-source-publish <清单.csv> --dir <资料目录> --as <知识专家或知识管理员>

- 从官方原件直接切条（app/kb/sources.py，机械切分、不经模型、不经人手改的中间文件），逐份核验 sources.verify：
  官方来源白名单、原件 sha256、文号或标准号、切分完整、法规条号连续。
- 全部通过的条款由平台自动发布：版本 auto_review=platform，审核记录写“平台核验”（reviewer=platform，
  review_role=platform），不是人；没通过的照常提交审核，走两项人工审核（app/kb/review.py）。
- 没通过的分流（issue 1986，负责人 12-22“知识审核Agent要干活”）：只缺文号、施行日期 / 现行状态、文字识别置信度低的
  先交知识审核 Agent 从原件补全、程序逐字复核（app/kb/source_fill.py，后台任务 kb.source_fill），过了自动发布进抽检；
  原件 sha256 与清单不一致的退回重新采集（同条款未经人工的在审旧版退回），不进人工队列；官方来源不在白名单、漏切、
  Agent 拿不准或复核不一致的才转人工。--dry-run 只按新分流出计数（积压回扫）。
- 每批（一次命令）按统计抽样定抽样量（三期 B20）：批量 N、可接受缺陷率 KB_SAMPLE_DEFECT_MAX（默认 10%）、
  置信度 KB_SAMPLE_CONFIDENCE（默认 80%），按超几何分布取最小的 n，使缺陷率达到上限时 n 条里一条问题都抽不到的概率
  不超过 1-置信度（零接收抽样）；大批量不随 N 线性涨。KB_SAMPLE_RATE_SRC / _PARTIAL 是按比例的兜底下限（有条款被退回的份
  按 40% 兜底，负责人 2026-11-16），取两者大者。抽中的 sample_state=pending，进抽检队列（GET /api/kb/samples）；
  知识专家逐条对照原件判通过或不通过（不能是这批的导入人）。
- 暂停（停止规则，三期 B20）：最近 20 次抽检攒满 20 个样本后，不通过比例超过 KB_SAMPLE_FAIL_MAX（默认 10%）即暂停；
  不满 20 个时只在“凑满 20 个也必超上限”（不通过数已超过 上限 × 20）时提前暂停，免得一两次抽检就把自动发布停掉。
  KB_SRC_AUTO_PUBLISH=false 也暂停。暂停时整批转人工审核；知识专家可以对任何自动发布的版本补抽检，问题率降下来后自动恢复。
- 按批次撤回（#2347，12-29 诊断拍板 1 = B）：停止规则触发时先看不通过是否集中在少数投料批次（batch_key）：
  窗口里不通过 ≥2 条、本批不通过率超过上限的批次，按不通过数取前 KB_SAMPLE_WITHDRAW_BATCHES 个（默认 2），
  去掉它们后窗口其余样本不通过率不超过上限即“集中”——撤回这几批（已发布、候选观察期的版本退回人工审核，
  candidate_result=rolled_back，进入库例外清单“整批撤回”），撤回批次的样本不再占窗口，不整类暂停；
  不集中（或未分批、KB_SAMPLE_BATCH_WITHDRAW=false）照旧整类暂停，暂停卡写 concentrated=false 和批次分布，交负责人重议。
  阈值不放宽。审计 kb.autopublish_batch_withdraw 只记类别、批次号和计数。
- 暂停与恢复的卡（issue 1976，总成 6.5 第 8 步）：watch_pause 在每次抽检出结论和每批开跑时比对停止规则，
  按抽检暂停时给知识管理员出一张例外卡（复用入库报警卡 kb_alarms，同类只一张，再判只更新快照）：类别、近 20 条抽检样本的
  编号与结论、Agent 抽检意见摘要（计数与问题摘要，不含条款正文）；回到阈值内平台自动关卡、另出一张“已恢复”通知卡，
  知识管理员点“已处理”关。审计 kb.autopublish_pause / kb.autopublish_resume 只记类别与计数。
- 清单改了标题：条目编号由标题算出，标题一改就成了新编号；若这份的条款正文与库里另一份公开资料的现行条款逐条相同，
  判为改名，整份跳过并提示（把标题改回原样，或先下线旧条目），不重复入库。
- 与现行版本相同的跳过；已有未完成的草稿或待审版本时，内容和原件一致的接着处理，不一致的提示先处理它。
- 来源信息补全后重跑（四期 A46）：上一轮核验没过（如原网址为空）转人工的在审版本会挡住新版。
  kb-source-publish --supersede-pending 先列出（默认 dry-run）再作废（--yes）：只作废同一来源文件切条生成、
  在审且没有任何人工审核记录的版本（状态退回、原因“来源信息补全后重跑”），再按新清单重跑；
  已发布、已驳回、有人工审核记录的一律不动并按来源分列。审计 kb.source_supersede 只记计数和原件哈希。
- 审计只记编号、版本、规则、计数和抽检结论，不记正文和意见。
"""
from __future__ import annotations

import hashlib
import math
import secrets
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.config import get_settings
from ..core.db import utcnow
from ..core.permissions import KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT, roles_of
from ..models import KbAlarm, KbItem, KbReview, KbVersion, User
from . import candidate, importer, parse, sources
from .meta import MetaError
from . import review as rv

PLATFORM = "platform"
AGENT = "agent"                    # 知识审核 Agent 自动发布（二期 B11，app/kb/agent_review.py）
RECENT_SAMPLES = 20
SAMPLE_DECISIONS = {"pass": "approve", "fail": "reject"}
SUPERSEDE_REASON = "来源信息补全后重跑"
RECOLLECT_REASON = "原件 sha256 与清单不一致，退回重新采集"
AUTO_REVIEWERS = ("platform", "agent:")      # 平台核验、合规自动关、迁移核验（platform:*）和 Agent（agent:*）
PAUSE_CARDS = {PLATFORM: "pause_platform", AGENT: "pause_agent"}      # issue 1976：kb_alarms.kind（≤16 字）
RESUME_CARDS = {PLATFORM: "resume_platform", AGENT: "resume_agent"}
KIND_LABELS = {PLATFORM: "平台核验", AGENT: "知识审核 Agent"}
NOTE_MAX = 60
ROLLED_BACK = "rolled_back"          # 与 ingest_run.ROLLED_BACK 同值（整批撤回）；ingest_run 反向依赖本模块，不在顶层导入


@dataclass
class DocOutcome:
    file: str
    title: str
    published: int = 0
    manual: int = 0          # 转人工审核
    agent: int = 0           # issue 1986：核验没过、交知识审核 Agent 补全（kb.source_fill）
    recollect: int = 0       # issue 1986：原件 sha256 与清单不一致，退回重新采集（不进人工队列；已有在审版本退回的条数）
    route: str = ""          # auto / agent / manual / recollect（dry-run 也给）
    rejected: int = 0        # 机密级检测退回、不入库的条款数
    unchanged: int = 0
    retired: int = 0         # #2100：条目已下线、跳过不修订的条数
    duplicate: int = 0       # #2629：正文与已发布的其他条目相同、提交前跳过的条数
    confidential: int = 0    # #2629：原件 guard 预检命中、整份标不收的条数
    skipped: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    message: str = ""


@dataclass
class PublishReport:
    docs: list[DocOutcome] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)       # 清单里跳过的行
    sampled: list[str] = field(default_factory=list)       # 抽检的 doc_id
    suspended: str = ""                                    # 暂停自动发布的原因
    version_ids: list[int] = field(default_factory=list)   # 本批自动发布的版本（入库流水线回滚用）
    sample_ids: list[int] = field(default_factory=list)    # 本批抽中的版本

    def routes(self) -> dict[str, int]:
        """issue 1986：各去向的份数（dry-run 回报用）。"""
        out: dict[str, int] = {}
        for d in self.docs:
            if d.route:
                out[d.route] = out.get(d.route, 0) + 1
        return out

    def manual_reasons(self) -> dict[str, int]:
        """转人工的份数按核验没过的规则计（#1749，一份没过几项各计一次）；只有规则键，不含标题。"""
        out: dict[str, int] = {}
        for d in self.docs:
            if d.manual:
                for k in d.failed:
                    out[k] = out.get(k, 0) + 1
        return out

    def to_json(self) -> dict:
        return {"docs": [d.__dict__ for d in self.docs], "skipped": self.skipped, "sampled": self.sampled,
                "suspended": self.suspended, "manual_reasons": self.manual_reasons(), "routes": self.routes()}


def _enabled(kind: str) -> tuple[bool, str]:
    if kind == AGENT:
        return get_settings().kb_agent_auto_publish, "KB_AGENT_AUTO_PUBLISH"
    return get_settings().kb_src_auto_publish, "KB_SRC_AUTO_PUBLISH"


def sample_size(population: int, defect_max: float, confidence: float) -> int:
    """零接收抽样的最小样本量（超几何分布）：批里缺陷条数达到 ceil(N × defect_max) 时，n 条全无缺陷的概率 ≤ 1 - confidence。"""
    if population <= 0 or confidence <= 0:
        return 0
    defects = max(1, math.ceil(population * defect_max))
    miss, n = 1.0, 0                       # miss = P(n 条里一条缺陷都没有)
    while n < population and miss > 1 - confidence:
        miss *= (population - defects - n) / (population - n)
        n += 1
    return n


def batch_sample_count(population: int, partial: bool) -> int:
    """一批自动发布的版本要抽检几条：统计抽样量与按比例兜底取大者，不超过批量。"""
    s = get_settings()
    rate = s.kb_sample_rate_src_partial if partial else s.kb_sample_rate_src
    n = max(sample_size(population, s.kb_sample_defect_max, s.kb_sample_confidence), math.ceil(population * rate))
    return min(population, n)


def stop_rule(checked: int, failed: int, fail_max: float) -> bool:
    """停止规则：攒满 RECENT_SAMPLES 个样本才按比例判断；不满时只在凑满也必超上限时提前停。"""
    if checked >= RECENT_SAMPLES:
        return failed / checked > fail_max
    return failed > fail_max * RECENT_SAMPLES


def _window(db: Session, kind: str) -> list:
    """最近 RECENT_SAMPLES 次抽检（新的在前）：版本编号、条目编号、结论。"""
    # #1675：supersede_pending 作废的旧版（内容已被新版取代）不再占窗口；人工驳回的失败样本照算，门禁不放松
    superseded = (select(KbReview.id).where(KbReview.version_id == KbVersion.id, KbReview.reviewer == PLATFORM,
                                            KbReview.review_role == PLATFORM, KbReview.decision == "reject",
                                            KbReview.comment == SUPERSEDE_REASON).exists())
    return list(db.execute(select(KbVersion.id, KbItem.doc_id, KbVersion.sample_state)
                           .join(KbItem, KbItem.id == KbVersion.item_id)
                           .where(KbVersion.auto_review == kind, KbVersion.sample_state.in_(("passed", "failed")),
                                  KbVersion.candidate_result != ROLLED_BACK,      # #2347：整批撤回的批次不再占窗口
                                  or_(KbVersion.status != "rejected", ~superseded))
                           .order_by(KbVersion.id.desc()).limit(RECENT_SAMPLES)).all())


def sample_stats(db: Session, kind: str = PLATFORM) -> dict:
    """某类自动发布（platform 平台核验 / agent 知识审核 Agent）最近 RECENT_SAMPLES 次抽检的结果和是否暂停。"""
    rows = _window(db, kind)
    failed = sum(1 for r in rows if r.sample_state == "failed")
    pending = db.scalar(select(KbVersion.id).where(KbVersion.auto_review == kind,
                                                   KbVersion.sample_state == "pending").limit(1)) is not None
    limit = get_settings().kb_sample_fail_max
    over = stop_rule(len(rows), failed, limit)
    return {"checked": len(rows), "failed": failed, "fail_max": limit, "suspended": over,
            "armed": len(rows) >= RECENT_SAMPLES,
            "has_pending": pending, "enabled": _enabled(kind)[0]}


def guard_samples(db: Session, limit: int = RECENT_SAMPLES, scan: int = 2000) -> list[dict]:
    """#2043 规则与阈值 › 知识规则“自动发布护栏 · 最近 20 个样本”：两类自动发布已抽检的版本按投料批次（batch_key，
    空为“未分批”）归组，取最近 limit 批（旧的在前），每批给不通过率（%，一位小数）。只给批次键与数字，不带条目内容。"""
    rows = db.execute(select(KbVersion.id, KbVersion.batch_key, KbVersion.sample_state)
                      .where(KbVersion.auto_review.in_((PLATFORM, AGENT)), KbVersion.sample_state.in_(("passed", "failed")))
                      .order_by(KbVersion.id.desc()).limit(scan)).all()
    groups: dict[str, list[int]] = {}
    for _, key, state in rows:                 # 新的在前，dict 保留首次出现顺序 = 批次从新到旧
        g = groups.setdefault(key or "未分批", [0, 0])
        g[0] += 1
        g[1] += state == "failed"
    recent = list(groups.items())[:limit]
    return [{"batch": k, "checked": n, "failed": f, "fail_pct": round(f * 100 / n, 1)} for k, (n, f) in reversed(recent)]


def suspended(db: Session, kind: str = PLATFORM) -> str:
    """暂停自动发布的原因；空串表示没暂停。"""
    on, var = _enabled(kind)
    if not on:
        return f"{var}=false"
    s = sample_stats(db, kind)
    if s["suspended"]:
        return f"最近 {s['checked']} 次抽检不通过 {s['failed']} 次，超过 {s['fail_max']:.0%}"
    from . import compare                   # 每批入库后的对比评测未达标，也暂停（二期 B1 补充）

    return compare.gate_reason(db)


def _card(db: Session, kind: str, s: dict) -> dict:
    """暂停卡快照：近 20 条抽检样本的编号与结论、Agent 抽检意见摘要（各结论计数 + 不通过的问题摘要），不含条款正文。"""
    from .agent_sample import ROLE

    rows = _window(db, kind)
    agent: dict = {"passed": 0, "failed": 0, "unsure": 0, "notes": []}
    for r in db.scalars(select(KbReview).where(KbReview.version_id.in_([x.id for x in rows]),
                                               KbReview.review_role == ROLE).order_by(KbReview.id.desc())):
        f = r.findings or {}
        verdict = str(f.get("verdict", "unsure"))
        agent[verdict if verdict in ("passed", "failed") else "unsure"] += 1
        note = str(f.get("note", "")).strip()
        if verdict == "failed" and note:
            agent["notes"].append(note[:NOTE_MAX])
    agent["notes"] = agent["notes"][:5]
    picked, dist = _concentrated(db, kind)
    return {"label": KIND_LABELS[kind], "checked": s["checked"], "failed": s["failed"], "fail_max": s["fail_max"],
            "samples": [{"doc_id": r.doc_id, "state": r.sample_state} for r in rows], "agent": agent,
            "concentrated": bool(picked), "batches": dist}


def _concentrated(db: Session, kind: str) -> tuple[list[str], list[dict]]:
    """#2347：窗口按批次的分布（批次号、抽检数、不通过数），和不通过集中时该撤回的批次（不集中返回空）。"""
    s = get_settings()
    rows = db.execute(select(KbVersion.batch_key, KbVersion.sample_state)
                      .where(KbVersion.id.in_([r.id for r in _window(db, kind)]))).all()
    groups: dict[str, list[int]] = {}
    for key, state in rows:
        g = groups.setdefault(key or "", [0, 0])
        g[0] += 1
        g[1] += state == "failed"
    dist = [{"batch": k or "未分批", "checked": n, "failed": f} for k, (n, f) in groups.items() if f]
    if not s.kb_sample_batch_withdraw:
        return [], dist
    limit = s.kb_sample_fail_max
    bad = sorted((k for k, (n, f) in groups.items() if k and f >= 2 and f / n > limit),
                 key=lambda k: -groups[k][1])[:max(0, s.kb_sample_withdraw_batches)]
    rest_n = sum(n for k, (n, _) in groups.items() if k not in bad)
    rest_f = sum(f for k, (_, f) in groups.items() if k not in bad)
    if not bad or (rest_n and rest_f / rest_n > limit):
        return [], dist
    return bad, dist


def withdraw_batches(db: Session, kind: str, actor: str = PLATFORM) -> list[str]:
    """#2347：停止规则触发且不通过集中时，撤回集中的批次（本类自动发布、已发布或候选观察期的版本退回人工审核）。
    返回撤回的批次号；没触发或不集中返回空表。"""
    if not sample_stats(db, kind)["suspended"]:
        return []
    bad, dist = _concentrated(db, kind)
    from . import ingest_run

    for b in bad:
        stat = next(d for d in dist if d["batch"] == b)
        n = 0
        for v in list(db.scalars(select(KbVersion).where(KbVersion.batch_key == b, KbVersion.auto_review == kind)
                                 .order_by(KbVersion.id.desc()))):
            if v.status == candidate.STATUS:
                candidate.return_to_review(db, v, actor, "batch_withdraw")
                db.refresh(v, ["status"])
                if v.status == "in_review":
                    v.candidate_result = ROLLED_BACK
                    db.commit()
                    n += 1
            elif ingest_run.withdraw(db, v, actor, ROLLED_BACK):
                n += 1
        audit.record(db, actor=actor, action="kb.autopublish_batch_withdraw", result="allowed", kind=kind, batch=b,
                     checked=stat["checked"], failed=stat["failed"], withdrawn=n)
    return bad


def watch_pause(db: Session, kind: str, actor: str = PLATFORM) -> str:
    """issue 1976：按停止规则开关暂停卡。新暂停出一张例外卡（已有就只更新快照），回到阈值内自动关卡并出“已恢复”通知卡。
    #2347：触发时先按批次撤回集中的批次，撤回后回到阈值内返回 withdrawn（有暂停卡照常关卡、出“已恢复”）。
    返回 paused / resumed / withdrawn / 空串（状态没变）。审计只记类别与计数。"""
    if kind not in PAUSE_CARDS:
        return ""
    withdrawn = withdraw_batches(db, kind, actor)
    s = sample_stats(db, kind)
    now = utcnow()
    card = db.scalar(select(KbAlarm).where(KbAlarm.status == "open", KbAlarm.kind == PAUSE_CARDS[kind]).limit(1))
    if s["suspended"]:
        snap = _card(db, kind, s)
        if card is not None:
            card.counts, card.updated_at = snap, now
            db.commit()
            return ""
        db.add(KbAlarm(kind=PAUSE_CARDS[kind], status="open", count=1, batches=[], counts=snap,
                       created_at=now, updated_at=now))
        for n in db.scalars(select(KbAlarm).where(KbAlarm.status == "open", KbAlarm.kind == RESUME_CARDS[kind])):
            n.status, n.resolved_by, n.resolved_at, n.updated_at = "resolved", PLATFORM, now, now
        db.commit()
        audit.record(db, actor=actor, action="kb.autopublish_pause", result="allowed", kind=kind,
                     checked=s["checked"], failed=s["failed"])
        return "paused"
    if card is None:
        return "withdrawn" if withdrawn else ""
    card.status, card.resolved_by, card.resolved_at, card.updated_at = "resolved", PLATFORM, now, now
    db.add(KbAlarm(kind=RESUME_CARDS[kind], status="open", count=1, batches=[], created_at=now, updated_at=now,
                   counts={"label": KIND_LABELS[kind], "checked": s["checked"], "failed": s["failed"],
                           "fail_max": s["fail_max"], "paused_at": card.created_at.isoformat() if card.created_at else ""}))
    db.commit()
    audit.record(db, actor=actor, action="kb.autopublish_resume", result="allowed", kind=kind,
                 checked=s["checked"], failed=s["failed"])
    return "resumed"


def _target(db: Session, user: User, e) -> tuple[KbVersion | None, str]:
    """导入一条，返回 (要处理的版本, 说明)；版本为 None 时说明是跳过原因或 unchanged。
    #2099：单条 ReviewError / MetaError 只回滚这一条、记跳过原因，同份同批其余照常入库，不整批失败。"""
    try:
        r = importer.import_entry(db, user, e)
    except (rv.ReviewError, MetaError) as err:
        db.rollback()
        return None, f"{e.key}：{err}"
    if r.action in ("created", "revised"):
        return db.get(KbVersion, r.version_id), ""
    if r.action == "unchanged":
        return None, "unchanged"
    if r.action == "skipped" and r.message == importer.RETIRED_SKIP:
        return None, "retired"
    if r.action == "skipped":
        item = db.scalar(select(KbItem).where(KbItem.import_key == e.key))
        latest = item.versions[-1] if item is not None and item.versions else None
        if latest is not None and latest.status in ("draft", "in_review") and importer.same(latest, e):
            return latest, ""
    return None, f"{e.key}：{r.message}"


DUP_MIN_CHARS = 120     # 短于此的条款正文（“本条例自公布之日起施行。”这类）各法规常见相同，不算重复，留给审核规则预判


def published_dups(db: Session, entries: list) -> set[str]:
    """#2629：提交前按正文查已发布（含候选）的其他条目现行版本，同正文的条目 key 跳过不提交（真重复，#2609 KB-019129 类）。
    只比正文足够长的：短条款各法规常见相同，不在提交前跳过。同一条目的重提照旧按 unchanged / 修订处理。"""
    by_body = {e.content.body: e for e in entries if len(e.content.body) >= DUP_MIN_CHARS}
    if not by_body:
        return set()
    rows = db.execute(select(KbItem.import_key, KbVersion.body)
                      .join(KbVersion, KbItem.current_version_id == KbVersion.id)
                      .where(KbVersion.body.in_(list(by_body)), KbVersion.status.in_(("published", "candidate")),
                             KbItem.retired.is_(False))).all()
    return {by_body[body].key for key, body in rows if key != by_body[body].key}


def renamed_from(db: Session, d: sources.Doc, entries: list) -> str:
    """清单改了标题时返回库里原来的标题：本份条目编号一个都不在库里，而另一份公开资料的现行条款与本份逐条相同。"""
    if not entries or db.scalar(select(KbItem.id).where(KbItem.import_key.in_([e.key for e in entries])).limit(1)):
        return ""
    bodies = sorted(e.content.body for e in entries)
    probe = max(bodies, key=len)
    current = (select(KbItem.import_key, KbVersion.ref_document, KbVersion.body)
               .join(KbVersion, KbItem.current_version_id == KbVersion.id)
               .where(KbItem.import_key.like("src-%"), KbItem.retired.is_(False)))
    for key, title, _ in db.execute(current.where(KbVersion.body == probe)).all():
        prefix = "-".join(key.split("-")[:2]) + "-"
        rows = db.execute(current.where(KbItem.import_key.like(prefix + "%"))).all()
        if title != d.title and sorted(r.body for r in rows) == bodies:
            return title
    return ""


def _auto_publish(db: Session, user: User, v: KbVersion, batch: str = "", comment: str = "") -> None:
    """batch 非空 = 入库流水线（#1222）：记入库批次、直接发布（不设候选观察期，以批次回滚代替）。"""
    if batch:
        v.batch_key = batch
    if v.status == "draft":
        v.status, v.submitted_by, v.submitted_at = "in_review", user.username, utcnow()
    db.add(KbReview(version_id=v.id, reviewer=PLATFORM, review_role=PLATFORM, decision="approve",
                    comment=comment or "平台核验：" + "、".join(sources.VERIFY_RULES.values())))
    v.auto_review = PLATFORM
    db.commit()
    shadow = candidate.enabled() and not batch
    if shadow:                       # 候选影子期（三期 B24①）：先当候选，达标后晋级
        candidate.stage(db, v, PLATFORM)
    else:
        rv.publish(db, v)
    audit.record(db, actor=PLATFORM, action="kb.auto_publish", result="allowed", doc_id=v.item.doc_id,
                 version=v.version, operator=user.username, rules=list(sources.VERIFY_RULES), candidate=shadow,
                 **({"batch": batch} if batch else {}))


def _route(d: sources.Doc, failed: list[str], agent_off: str) -> str:
    """issue 1986 分流：sha256 不一致退回重采；Agent 读原文能补的交 Agent（暂停时转人工）；其余转人工。"""
    from . import source_fill

    if not failed:
        return "auto"
    if "sha256" in failed and d.sha256:
        return "recollect"
    return "agent" if source_fill.fillable(d, failed) and not agent_off else "manual"


def _recollect(db: Session, entries: list) -> int:
    """原件 sha256 不一致：不导入；同一条款在审、没有人工动过的旧版退回（原因“退回重新采集”），不留在人工队列。"""
    n = 0
    for e in entries:
        item = db.scalar(select(KbItem).where(KbItem.import_key == e.key))
        v = None if item is None else db.scalar(select(KbVersion).where(KbVersion.item_id == item.id)
                                                .order_by(KbVersion.version.desc()).limit(1))
        if v is None or v.status != "in_review" or human_touched(db, v):
            continue
        r = db.scalar(select(KbReview).where(KbReview.version_id == v.id, KbReview.reviewer == PLATFORM,
                                             KbReview.review_role == PLATFORM))
        if r is None:
            r = KbReview(version_id=v.id, reviewer=PLATFORM, review_role=PLATFORM)
            db.add(r)
        r.decision, r.comment, v.status = "reject", RECOLLECT_REASON, "rejected"
        n += 1
    db.commit()
    if n:
        audit.record(db, actor=PLATFORM, action="kb.recollect", result="allowed", rule="sha256", rejected=n)
    return n


def _dry_count(db: Session, out: DocOutcome, entries: list) -> None:
    for e in entries:
        item = db.scalar(select(KbItem).where(KbItem.import_key == e.key))
        cur = None if item is None or item.current_version_id is None else db.get(KbVersion, item.current_version_id)
        if cur is not None and importer.same(cur, e):
            out.unchanged += 1
        elif out.route == "auto":
            out.published += 1
        elif out.route == "agent":
            out.agent += 1
        elif out.route == "recollect":
            out.recollect += 1
        else:
            out.manual += 1


def run(db: Session, user: User, manifest: Path, src_dir: Path, *, batch: str = "",
        sample: bool = True, dry_run: bool = False) -> PublishReport:
    """batch：入库流水线的批次号（直接发布、记批次）；sample=False 时只标抽中、不排 Agent 抽检（由流水线评测通过后再排）。
    dry_run（issue 1986 积压回扫）：只按新分流统计各去向与原因的条数，不改库、不排队。"""
    from . import source_fill

    rv.require_knowledge(db, user)
    docs, skipped = sources.read_manifest(manifest.read_bytes())
    if not dry_run:
        watch_pause(db, PLATFORM)
    report = PublishReport(skipped=skipped, suspended=suspended(db))
    agent_off = source_fill.available(db)
    published: list[KbVersion] = []
    partial: list[KbVersion] = []          # 有条款被退回的那几份里自动发布的，抽检比例更高
    fill_ids: list[int] = []               # 入库流水线里 Agent 补全后发布的（issue 1986）
    fill_samples: list[int] = []
    for d in docs:
        out = DocOutcome(file=d.file, title=d.title)
        report.docs.append(out)
        f = src_dir / d.file
        if not f.is_file():
            out.message, out.failed, out.route = "文件不存在", ["complete"], "manual"
            out.manual = int(dry_run)          # dry-run 回扫按份计入转人工（切不了条，没有条数）
            continue
        data = f.read_bytes()
        d = source_fill.prior(db, d)                 # 同一原件上次 Agent 补全并核过的元数据（issue 1986）
        try:
            entries, rejected, out.message = sources.split_doc(d, data)
        except parse.ParseError as e:
            out.message, out.failed, out.route = str(e), ["complete"], "manual"
            out.manual = int(dry_run)
            continue
        out.failed = sources.verify(d, data, entries, rejected)
        out.rejected = len(rejected)
        old = renamed_from(db, d, entries)
        if old:
            out.message = (f"条款正文与库里的“{old}”逐条相同，疑似清单改了标题（条目编号随标题变），整份跳过；"
                           "请把标题改回原样，或先下线旧条目再发布")
            out.route = "renamed"              # dry-run 回扫单列“疑似改标题、整份跳过”
            continue
        out.route = _route(d, out.failed, agent_off)
        if out.route == "auto" and report.suspended:
            out.route = "manual"
        if out.route in ("agent", "manual") and (hits := source_fill.preflight(d, data, out.failed)):
            out.confidential, out.route = len(entries), "confidential"    # #2629：补全必然卡机密级，整份不收
            out.message = f"原件机密级预检命中（{'、'.join(hits)}），整份标不收、不进补全（两档都不收）"
            continue
        dups = published_dups(db, entries)
        if dups:                                  # #2629：与已发布的其他条目正文相同，提交前跳过
            entries = [e for e in entries if e.key not in dups]
            out.duplicate = len(dups)
        if dry_run:
            _dry_count(db, out, entries)
            continue
        if out.route == "recollect":
            out.recollect = _recollect(db, entries)
            out.message = RECOLLECT_REASON + "（不进人工队列）"
            continue
        auto = out.route == "auto"
        for e in entries:
            v, why = _target(db, user, e)
            if v is None:
                if why == "unchanged":
                    out.unchanged += 1
                elif why == "retired":
                    out.retired += 1
                else:
                    out.skipped.append(why)
                continue
            if auto:
                _auto_publish(db, user, v, batch)
                (partial if rejected else published).append(v)
                out.published += 1
            else:
                if v.status == "draft":
                    rv.submit(db, user, v)
                if out.route == "agent":
                    out.agent += 1
                else:
                    out.manual += 1
        if out.agent and batch:          # 入库流水线：同步补全，发布的随本批评测（PR 1989 初审：不绕过评测关口）
            got = source_fill.run(db, source_fill.payload(user.username, d, f, out.failed, batch), fill_ids, fill_samples)
            out.published, out.manual, out.agent = out.published + got["published"], out.manual + got["manual"], 0
            out.message = f"知识审核 Agent 补全：发布 {got['published']}，转人工 {got['manual']}"
        elif out.agent:
            source_fill.enqueue(db, user.username, d, f, out.failed, batch)
    if dry_run:
        return report
    pick = _pick_samples(db, published, partial)
    report.sampled = [v.item.doc_id for v in pick]
    report.sample_ids = [v.id for v in pick] + fill_samples
    if pick and sample:
        from . import agent_sample        # 六期 #1173：开启时依据原文的抽检交知识审核 Agent（拿不准转人工）

        agent_sample.enqueue(db, user.username, report.sample_ids)
    published += partial
    report.version_ids = [v.id for v in published] + fill_ids
    audit.record(db, actor=user.username, action="kb.source_publish", result="allowed", docs=len(report.docs),
                 published=len(published), manual=sum(d.manual for d in report.docs), sampled=len(report.sampled),
                 suspended=bool(report.suspended), manual_reasons=report.manual_reasons(),
                 agent=sum(d.agent for d in report.docs), recollect=sum(d.recollect for d in report.docs),
                 retired=sum(d.retired for d in report.docs), duplicate=sum(d.duplicate for d in report.docs),
                 confidential=sum(d.confidential for d in report.docs))
    return report


def _pick_samples(db: Session, published: list[KbVersion], partial: list[KbVersion] | None = None) -> list[KbVersion]:
    """按抽样量抽中并标 sample_state=pending（不排 Agent 抽检）。"""
    pick: list[KbVersion] = []
    for group, is_partial in ((published, False), (partial or [], True)):
        n = batch_sample_count(len(group), is_partial)
        if n:
            pick += secrets.SystemRandom().sample(group, n)
    if pick:
        for v in pick:
            v.sample_state = "pending"
        db.commit()
    return pick


def sample_batch(db: Session, actor: str, published: list[KbVersion], partial: list[KbVersion] | None = None) -> list[str]:
    """一批自动发布的版本按抽样量抽检（sample_state=pending），返回抽中的 doc_id。"""
    pick = _pick_samples(db, published, partial)
    if not pick:
        return []
    from . import agent_sample            # 六期 #1173：开启时依据原文的抽检交知识审核 Agent（拿不准转人工）

    agent_sample.enqueue(db, actor, [v.id for v in pick])
    return [v.item.doc_id for v in pick]


@dataclass
class SupersedeOutcome:
    file: str
    title: str
    superseded: int = 0       # 将作废（dry-run）/ 已作废
    skip_published: int = 0   # 现行版本已发布（含自动发布、候选），不动
    skip_human: int = 0       # 在审但有人工审核记录，不动
    other: int = 0            # 库里没有、已驳回、草稿、与新清单内容一致（重跑时接着处理）
    message: str = ""


def human_touched(db: Session, v: KbVersion) -> bool:
    """版本上有人工审核记录（内容、合规、抽检、复查等任何人签的意见）；直接查库，不用会话里可能过期的集合。"""
    reviewers = db.scalars(select(KbReview.reviewer).where(KbReview.version_id == v.id))
    return any(not r.startswith(AUTO_REVIEWERS) for r in reviewers)


def supersede_pending(db: Session, user: User, manifest: Path, src_dir: Path, apply: bool) -> list[SupersedeOutcome]:
    """四期 A46：作废同一来源文件切条生成、在审且无人工动作、与新清单内容不一致的旧版；apply=False 只统计。"""
    rv.require_knowledge(db, user)
    docs, _ = sources.read_manifest(manifest.read_bytes())
    outs: list[SupersedeOutcome] = []
    hashes: list[str] = []
    for d in docs:
        out = SupersedeOutcome(file=d.file, title=d.title)
        outs.append(out)
        f = src_dir / d.file
        if not f.is_file():
            out.message = "文件不存在"
            continue
        data = f.read_bytes()
        try:
            entries, _, _ = sources.split_doc(d, data)
        except parse.ParseError as e:
            out.message = str(e)
            continue
        hashes.append(hashlib.sha256(data).hexdigest())
        for e in entries:
            item = db.scalar(select(KbItem).where(KbItem.import_key == e.key))
            # 直接查最新版本：会话不在提交后过期（expire_on_commit=False），item.versions 可能是重跑前的旧集合
            latest = None if item is None else db.scalar(
                select(KbVersion).where(KbVersion.item_id == item.id).order_by(KbVersion.version.desc()).limit(1))
            if latest is None or latest.status in ("draft", "rejected", "retired"):
                out.other += 1
            elif latest.status != "in_review":
                out.skip_published += 1
            elif human_touched(db, latest):
                out.skip_human += 1
            elif importer.same(latest, e):
                out.other += 1
            else:
                out.superseded += 1
                if apply:   # 已有平台核验意见就改写为作废（#1615：同一版本同一审核人同一角色唯一）
                    r = db.scalar(select(KbReview).where(KbReview.version_id == latest.id, KbReview.reviewer == PLATFORM,
                                                         KbReview.review_role == PLATFORM))
                    if r is None:
                        r = KbReview(version_id=latest.id, reviewer=PLATFORM, review_role=PLATFORM)
                        db.add(r)
                    r.decision, r.comment = "reject", SUPERSEDE_REASON
                    latest.status = "rejected"
        if apply:
            db.commit()
    if apply:
        audit.record(db, actor=user.username, action="kb.source_supersede", result="allowed", docs=len(outs),
                     superseded=sum(o.superseded for o in outs), skip_published=sum(o.skip_published for o in outs),
                     skip_human=sum(o.skip_human for o in outs), sources=hashes)
    return outs


def sample_queue(db: Session) -> list[KbVersion]:
    """待抽检和抽检不通过、还没处理（仍是现行版本）的自动发布版本，以及使用反馈待复查的现行版本（B13，app/kb/recheck.py）。
    候选影子期（三期 B24①）的候选版本不是现行版本，也在队列里（抽检判不通过即退回人工）。"""
    return list(db.scalars(select(KbVersion).join(KbItem, KbItem.id == KbVersion.item_id)
                           .where(or_(KbItem.current_version_id == KbVersion.id, KbVersion.status == candidate.STATUS),
                                  or_(KbVersion.sample_state.in_(("pending", "failed")),
                                      KbVersion.recheck_state.in_(("pending", "failed"))),
                                  KbItem.retired.is_(False))
                           .order_by(KbVersion.sample_state.desc(), KbVersion.recheck_state.desc(), KbVersion.id)))


def sample_check(db: Session, user: User, v: KbVersion, decision: str, comment: str = "") -> KbVersion:
    """抽检：知识专家对照原件判通过（pass）或不通过（fail，写明问题）。自动发布（平台核验、知识审核 Agent）的版本都可以补抽检。"""
    def deny(status: int, reason: str, message: str):
        audit.record(db, actor=user.username, action="kb.sample", result="blocked", doc_id=v.item.doc_id,
                     version=v.version, reason=reason)
        raise rv.ReviewError(status, message)

    if decision not in SAMPLE_DECISIONS:
        raise rv.ReviewError(422, "decision 只能是 pass / fail")
    roles = roles_of(db, user.id)
    from . import auto_renew                     # #1586 总成 6.7：依据层到期异常由知识管理员在例外清单里了结
    admin_ok = (KNOWLEDGE_ADMIN in roles and auto_renew.basis_expiry(v) and v.recheck_state == "pending"
                and v.sample_state not in ("pending", "failed"))
    if KNOWLEDGE_EXPERT not in roles and not admin_ok:
        deny(403, "role_mismatch", "抽检须由知识专家进行")
    from . import compliance_auto               # 四期 B43：合规关自动通过、被抽中的人审版本也在这里抽检

    auto = v.auto_review in (PLATFORM, AGENT) or compliance_auto.auto_passed(v)
    picked = not auto and v.sample_state == "pending"   # 六期 B72：人工采纳被认可类抽检抽中（app/kb/approval_sample.py）
    sample = (auto or picked) and v.sample_state not in ("passed", "failed")
    from . import agent_sample
    calib = agent_sample.calib_due(v)                # #2332 方案 B：校准抽中已先按 Agent 结论生效，这里是事后复核
    agent_said = next((r.decision for r in v.reviews if r.review_role == agent_sample.ROLE), "") if calib else ""
    sample = sample or calib
    recheck = v.recheck_state == "pending"           # 使用反馈待复查（B13）：人审版本也可以，不计入抽检不通过率
    shadow = v.status == candidate.STATUS and not v.item.retired          # 候选（三期 B24①）
    current = v.item.current_version_id == v.id and not v.item.retired and v.status == "published"
    if not (current or shadow) or not (sample or recheck):
        if v.sample_state in ("passed", "failed") and v.recheck_state != "pending":
            raise rv.ReviewError(409, "这个版本已经抽检过")
        raise rv.ReviewError(409, "只有自动发布或待复查的现行版本需要抽检")
    if user.username in {v.created_by, v.submitted_by}:
        # issue 1837（6.10 动作表“到期异常复核”行）：作者不能自审
        deny(403, "self_review", "作者不能自审：这条到期异常复核须由其他知识专家处理" if rv.expiry_diff(v)
             else "不能抽检自己导入的版本")
    if picked:
        from . import approval_sample
        if user.username in approval_sample.approvers(v):
            deny(403, "self_review", "不能抽检自己采纳的版本")
    if decision == "fail" and len(comment.strip()) < 5:
        raise rv.ReviewError(422, "不通过要写明问题（至少 5 个字）")
    state = "passed" if decision == "pass" else "failed"
    db.add(KbReview(version_id=v.id, reviewer=user.username, review_role="sample" if sample else "recheck",
                    decision=SAMPLE_DECISIONS[decision], comment=comment[:1000]))
    if sample:                                       # 一次看完同时了结抽检和待复查；校准复核不一致以人工为准（撤回生效）
        v.sample_state = state
    if recheck:
        v.recheck_state, v.recheck_at = state, utcnow()
    db.commit()
    audit.record(db, actor=user.username, action="kb.sample", result="allowed", doc_id=v.item.doc_id,
                 version=v.version, decision=decision, sample=sample, recheck=recheck, candidate=shadow,
                 **({"calib_review": True, "agree": agent_said == SAMPLE_DECISIONS[decision]} if calib else {}))
    if sample and v.auto_review in PAUSE_CARDS:      # issue 1976：结论一出就比对停止规则，暂停出卡 / 达标恢复
        watch_pause(db, v.auto_review, user.username)
    if shadow and decision == "fail":                # 候选抽检不通过：不晋级，退回人工审核
        candidate.return_to_review(db, v, user.username, "sample_failed")
    from . import ingest_run
    if current and decision == "fail" and ingest_run.is_ingest(v):   # #1222 入库流水线发布的：单条撤回
        ingest_run.withdraw(db, v, user.username, ingest_run.WITHDRAWN)
    elif current and decision == "fail":             # 四期 F3②：现行版本抽检不通过，程序自动登记质量事件
        from ..services import quality_incidents
        quality_incidents.register_system(db, "kb.sample", category="fact_mismatch", ref_kind="kb_item",
                                          ref_id=v.item.doc_id, description=comment)
    return v
