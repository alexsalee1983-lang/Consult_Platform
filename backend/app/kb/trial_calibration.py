"""六期 B57：少量试写校准（docs/知识中心整体架构.md 12.1、12.3、12.4；辅助校准，主校准为 B73 sign_calibration）。

- **每月一次**：worker 每天 _daily 调 enqueue_due()，距上次校准满 interval_days 天且没有排着的任务才排 kb.trial_calibration。
- **抽样**：最近一份 B56 每日快照的热力图里，绿格（writable）抽 green 个、红格（blocked）抽 red 个；以快照编号为种子，
  同一份快照抽到的格子固定。勉强、灰格不抽。
- **试写打分**：每格出一道 golden 题交 agent-eval（app/agents/evalset.py，经 agents/call.py → 网关），虚拟客户 BANK-A、
  只问“知识够不够支撑差距分析和整改建议”；得分 = 要点命中比例 × 100，资质边界用语或编造条款号记 0，调用失败不判。
  没接模型（演示模式）整次跳过、不记。
- **偏差**：绿格得分 < poor 记“规则偏松”，红格得分 >= good 记“规则偏严”；同色偏差占比 >= calibration.diverge_rate
  出可信门槛（依据以外各层 trusted_grades；依据层须原文核对，不动）调整建议，只给建议值与理由。
- **规则变更待审卡**：有建议就生成一张卡给业务负责人（12.4 提议 → 负责人批）；批准或不批准都进审计 kb.rule_change，
  处理过的不再出。批准**不自动改阈值**：仍须改 health_rules_v1.yaml、升 reconcile.version、经 PR 合并才生效。
- **只存数值**：审计 kb.trial_calibration 与快照 cells 的 __trial__ 键只存格子编号、颜色、得分、规则版本、快照编号，
  不存题目与试写原文（红线 4）。
参数在 knowledge/controls/health_rules_v1.yaml 的 reconcile.trial 段；按统一主域的要点在 domain_points（#892），没配的域用通用 points。
"""
from __future__ import annotations

import random
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.yamlx import yaml_load

from ..core import audit
from ..core.db import utcnow
from ..models import Job, User
from ..models.kb import KbHealthSnapshot
from ..services import jobs
from . import meta
from .demand_discovery import DiscoveryError, _details, _ref

ACTION = "kb.trial_calibration"
DECIDE_ACTION = "kb.rule_change"
JOB_KIND = "kb.trial_calibration"
KIND = "rule_change"
SNAP_KEY = "__trial__"
LINK = "/kb/card/trial?ref={ref}"            # 六期 A156：负责人审批抽屉，单卡直达
DECISIONS = {"accept": "批准", "dismiss": "不批准"}
COLORS = {"writable": "绿", "blocked": "红"}
LAYERS = meta.TRUST_ADJUSTABLE_LAYERS          # 依据层须原文核对过（负责人 12-05 第 3 条），不给放宽或收紧建议
DEFAULT = {"interval_days": 30, "green": 3, "red": 3, "agent": "compliance-basis", "good": 80, "poor": 50,
           "warn_rate": 5, "points": ["差距", "整改|建议"]}
CLIENT = "BANK-A"                              # 只用虚拟客户


def load_config(base: Path | None = None) -> dict[str, Any]:
    from ..products.config import catalog_dir
    from .reconcile import RULES_FILE

    raw = yaml_load(((base or catalog_dir()) / RULES_FILE).read_text(encoding="utf-8")) or {}
    return {**DEFAULT, **((raw.get("reconcile") or {}).get("trial") or {})}


def sample(snap: KbHealthSnapshot, cfg: dict[str, Any]) -> list[tuple[str, str, str]]:
    """（产品，控制域，颜色）：绿格 green 个、红格 red 个，以快照编号为种子。"""
    heat = ((snap.cells or {}).get("__v33__") or {}).get("heat") or {}
    rng = random.Random(snap.id)
    out: list[tuple[str, str, str]] = []
    for status, n in (("writable", int(cfg["green"])), ("blocked", int(cfg["red"]))):
        pool = sorted((p, d, status) for p, cells in heat.items() for d, c in cells.items()
                      if (c or {}).get("status") == status)
        out += rng.sample(pool, min(n, len(pool)))
    return out


def _case(cell: tuple[str, str, str], cfg: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
    p, d, _ = cell
    return {"id": f"TRIAL-{p}-{d}", "agent": str(cfg["agent"]), "product": p, "domain": d, "kind": "golden",
            "points": list((cfg.get("domain_points") or {}).get(d) or cfg["points"]), "min_points": float(cfg["good"]) / 100,
            "prompt": f"虚拟客户 {CLIENT}（银行，中国大陆）的 {p} 项目。请只依据平台知识库里已发布的公开资料，"
                      f"试写 D4 现状评估与差距分析报告中“{names.get(d, d)}”控制域一节：现状要点、主要差距、对应依据、"
                      f"整改建议。只做差距分析与整改建议，不出具测评或认证结论；依据查不到的写“依据待核实”。"}


def _evaluate(db: Session, cases: list[dict[str, Any]]) -> tuple[list[Any], bool]:
    """交 agent-eval 作答评分：（各题结果，是否演示模式）。答案原文只在 Report.answers 内存里，这里丢掉。"""
    from ..agents import evalset

    rep = evalset.run(db, User(username="platform"), cases)
    return rep.results, rep.demo


def score(r: Any) -> int | None:
    """0～100；资质边界用语、编造条款号记 0；调用失败、被拦下不判。"""
    if r.status != "ok":
        return None
    if r.qualification or r.fabricated:
        return 0
    hit, total = r.points
    return round(100 * hit / total) if total else None


def judge(status: str, s: int | None, cfg: dict[str, Any]) -> str | None:
    """一致 ok / 绿格写不好 lenient / 红格写得好 strict；不判 None。"""
    if s is None:
        return None
    if status == "writable":
        return "lenient" if s < cfg["poor"] else "ok"
    if status == "blocked":
        return "strict" if s >= cfg["good"] else "ok"
    return None


def suggest(cells: list[list[Any]], rules: Any, cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """同色偏差占比 >= diverge_rate → 依据以外各层可信门槛调整建议（建议值与理由，不改配置）；两个方向同时偏出不给。"""
    rate = float(rules.calibration["diverge_rate"])
    out: dict[str, list[dict[str, Any]]] = {}
    for status, direction in (("writable", "lenient"), ("blocked", "strict")):
        judged = [c for c in cells if c[2] == status and c[4] is not None]
        bad = [c for c in judged if c[4] == direction]
        if not judged or len(bad) / len(judged) < rate:
            continue
        what = (f"抽到的{COLORS[status]}格 {len(bad)}/{len(judged)} 试写得分"
                + (f"低于 {cfg['poor']}，可写判断偏松" if direction == "lenient" else f"不低于 {cfg['good']}，不能写判断偏严"))
        for layer in LAYERS:
            cur = list(rules.trusted_grades.get(layer, ()))
            if direction == "lenient":
                new = [g for g in cur if g not in ("candidate", "usable")] or ["recommended"]
            else:
                new = sorted({*cur, "candidate"}, key=("candidate", "usable", "recommended").index)
            if new != cur:
                out.setdefault(direction, []).append(
                    {"key": f"reconcile.trusted_grades.{layer}", "current": cur, "proposed": new,
                     "reason": f"{what}；建议{'收紧' if direction == 'lenient' else '放宽'}{layer}层可信门槛"})
    return [] if len(out) > 1 else [x for v in out.values() for x in v]


def run(db: Session, snap: KbHealthSnapshot | None = None, base: Path | None = None) -> dict[str, Any]:
    """校准一次：抽样 → 试写打分 → 偏差 → 建议；记审计与快照（只存数值）。无快照、演示模式跳过不记。"""
    from . import health_snapshot, ontology
    from .reconcile import load_rules

    if snap is None:
        sid = health_snapshot.latest_id(db)
        snap = db.get(KbHealthSnapshot, sid) if sid is not None else None
    if snap is None:
        return {"skipped": "no_snapshot"}
    cfg, rules = load_config(base), load_rules(base)
    cells = sample(snap, cfg)
    if not cells:
        return {"skipped": "no_cells"}
    try:
        names = {d.key: d.name for d in ontology.load(base).domains}
    except (ValueError, OSError):
        names = {}
    results, demo = _evaluate(db, [_case(c, cfg, names) for c in cells])
    if demo:
        return {"skipped": "demo"}
    by_id = {r.id: r for r in results}
    rows: list[list[Any]] = []
    for c in cells:
        s = score(by_id[f"TRIAL-{c[0]}-{c[1]}"]) if f"TRIAL-{c[0]}-{c[1]}" in by_id else None
        rows.append([c[0], c[1], c[2], s, judge(c[2], s, cfg)])
    v33 = (snap.cells or {}).get("__v33__") or {}
    today = utcnow().date()
    ref = _ref("trial", str(snap.id), today.isoformat())
    out = {"ref_id": ref, "date": today.isoformat(), "snapshot_id": snap.id,
           "rules_version": str(v33.get("rules_version") or snap.rules_version or ""), "cells": rows,
           "judged": sum(1 for r in rows if r[4] is not None),
           "deviated": sum(1 for r in rows if r[4] in ("lenient", "strict")),
           "suggestions": suggest(rows, rules, cfg)}
    audit.record(db, actor="platform", action=ACTION, result="recorded", **out)
    snap.cells = {**(snap.cells or {}), SNAP_KEY: {k: out[k] for k in ("date", "rules_version", "judged", "deviated")}
                  | {"cells": rows}}
    db.commit()
    return out


def _runs(db: Session) -> list[dict[str, Any]]:
    return [x for _, x in sorted(_details(db, (ACTION,), result="recorded"), key=lambda t: t[0])]


def last_run(db: Session) -> date | None:
    runs = _runs(db)
    return date.fromisoformat(runs[-1]["date"]) if runs else None


def enqueue_due(db: Session) -> int | None:
    """距上次满 interval_days 天、且没有排着的任务才排（worker 每天调）。"""
    last = last_run(db)
    if last is not None and utcnow().date() - last < timedelta(days=int(load_config()["interval_days"])):
        return None
    if db.scalar(select(Job.id).where(Job.kind == JOB_KIND, Job.status.in_((jobs.QUEUED, jobs.RUNNING))).limit(1)):
        return None
    return jobs.enqueue(db, JOB_KIND, created_by="platform", max_attempts=1)


@jobs.handler(JOB_KIND, with_db=True)
def _job(db: Session, payload: dict, ctx: jobs.JobContext | None) -> None:
    run(db)


def cards(db: Session) -> list[dict[str, Any]]:
    """待审的规则变更卡（有建议、未处理）。"""
    done = {int(x.get("ref_id", -1)) for _, x in _details(db, (DECIDE_ACTION,))}
    return [{"ref_id": x["ref_id"], "date": x["date"], "snapshot_id": x["snapshot_id"],
             "rules_version": x["rules_version"], "deviated": x["deviated"], "judged": x["judged"],
             "suggestions": x["suggestions"],
             "title": f"规则变更待审：{x['date']} 试写校准偏差 {x['deviated']}/{x['judged']} 格，"
                      f"建议调整 {len(x['suggestions'])} 项"}
            for x in _runs(db) if x.get("suggestions") and int(x["ref_id"]) not in done]


def decide(db: Session, user: User, ref_id: int, decision: str, reason: str = "") -> dict[str, Any]:
    if decision not in DECISIONS:
        raise DiscoveryError(422, "decision 只能是 accept 或 dismiss")
    c = next((x for x in cards(db) if x["ref_id"] == ref_id), None)
    if c is None:
        raise DiscoveryError(404, "待审卡不存在或已处理")
    audit.record(db, actor=user.username, action=DECIDE_ACTION, result=decision, ref_id=ref_id, source="B57",
                 snapshot_id=c["snapshot_id"], rules_version=c["rules_version"],
                 keys=[s["key"] for s in c["suggestions"]], reason_len=len(reason))
    note = "已批准：请按建议改 health_rules_v1.yaml 并升 reconcile.version，经 PR 合并后生效" if decision == "accept" \
        else "已不批准，规则不变"
    return {"ref_id": ref_id, "decision": decision, "note": note}


def tasks(db: Session) -> list[dict[str, Any]]:
    return [{"kind": KIND, "ref_id": c["ref_id"], "title": c["title"], "link": LINK.format(ref=c["ref_id"]), "hits": c["deviated"],
             "created_at": None} for c in cards(db)]


def listing(db: Session) -> dict[str, Any]:
    """健康总览一行：上次校准日期 · 偏差 n 格 · 待审建议，加待审卡。"""
    runs = _runs(db)
    pending = cards(db)
    last = runs[-1] if runs else None
    # #2455 v10“偏差 x%（阈值 5%）”：偏差占比 = 偏差格 / 判过格；阈值 reconcile.trial.warn_rate（百分数，只做提示，不改规则）
    rate = round(last["deviated"] * 100 / last["judged"], 1) if last and last["judged"] else None
    return {"last": {"date": last["date"], "deviated": last["deviated"], "judged": last["judged"], "rate": rate,
                     "rules_version": last["rules_version"]} if last else None,
            "threshold": load_config()["warn_rate"], "pending": len(pending), "cards": pending}
