"""六期 B73：签字交付件连续校准（docs/知识健康口径v3.3.md 第七节第 11 行；开发计划 v3.3 第 4 波）。

- **签署时记一笔**：交付件签署（含合并签、批量签）时，按 B70 对账取本项目产品各章的可写状态（同 A90），
  再按 `revision_mining` 的同一套按行对比算各章“签字前改动率”（Agent 初稿 → 签署稿，改动行数 ÷ 两稿较长的行数），
  记一条审计 kb.sign_calibration：只有章节键、状态、改动率，不记正文和项目代号以外的客户信息。
  没有 Agent 初稿的章、需求未定义（灰）的章不记；严格保护（资料不出现场）和客户不同意回流的项目不记。
- **一致率**：可写的章改动率 <= heavy、不能写的章改动率 >= light 算一致；可写却改得多（规则偏松）、
  不能写却几乎没改（规则偏严）算背离；把握不大（勉强）的章不判。同一交付件重签只取最后一次。
- **规则校准卡**：同一章节键、同一方向，近 window_days 天样本 >= min_samples 且背离占比 >= diverge_rate →
  “规则校准”卡给知识专家；采纳（去改槽位或可信规则，走规则变更）或不采纳都进审计 kb.rule_calibration，处理过的不再出。
- **F2**：一致率、背离计数进指标看板（app/api/indicators.py），只出计数。B57 月度试写降为辅。
参数在 knowledge/controls/health_rules_v1.yaml 的 reconcile.calibration 段。纯程序、不调模型。
资质边界：只校准“知识够不够支撑差距分析与整改建议”的判断，不涉及测评或认证结论。
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..models import Deliverable, Project, User
from .demand_discovery import DiscoveryError, _details, _ref

ACTION = "kb.sign_calibration"
DECIDE_ACTION = "kb.rule_calibration"
DECISIONS = {"accept": "采纳", "dismiss": "不采纳"}
DIRECTIONS = {"lenient": "判可写但签字前改得多（规则偏松）", "strict": "判不能写但签字前几乎没改（规则偏严）"}
LINK = "/kb/card/calibration?ref={ref}"      # 六期 A156：单卡处理页


def edit_rates(db: Session, d: Deliverable) -> dict[int, float]:
    """各章签字前改动率（0～1）：复用 revision_mining 的初稿、签署稿取法与按行对比。没有 Agent 初稿的章不出。"""
    from ..project import revision_mining as rm

    signed = rm._signed_versions(db, d)
    out: dict[int, float] = {}
    for s in d.sections:
        draft = rm._agent_draft(s)
        final = rm._version(s, int(signed.get(str(s.seq), 0) or 0))
        if draft is None or final is None or final.version < draft.version:
            continue
        lines = max(len(rm._lines(draft.body)), len(rm._lines(final.body)), 1)
        changed = len(rm.diff_lines(draft.body, final.body))
        out[s.seq] = round(min(changed / lines, 1.0), 4)
    return out


def record_at_sign(db: Session, user: User, project: Project, d: Deliverable) -> dict[str, list] | None:
    """签署后调用：记各章（状态，改动率）。没有可记的章返回 None、不写审计。"""
    from ..project import kb_writable

    if project.tier == "strict" or not project.flowback_allowed:
        return None
    try:
        product, result = kb_writable._run(db, project)
    except (ValueError, OSError):                      # 配置读不出来不挡签署
        return None
    states = kb_writable.chapter_states(result, product, d.code)
    if not states:
        return None
    rates = edit_rates(db, d)
    chapters = {key: [st["status"], rates[seq]] for seq in rates
                if (st := states.get(key := kb_writable.chapter_key(product, d.code, seq)))}
    if not chapters:
        return None
    audit.record(db, actor=user.username, action=ACTION, result="recorded", project_code=project.code,
                 ref=_ref("sign", project.code, d.code), product=product, deliverable=d.code, chapters=chapters)
    return chapters


def judge(status: str, rate: float, cal: Mapping[str, float]) -> str | None:
    """一致 ok / 规则偏松 lenient / 规则偏严 strict；勉强不判（None）。"""
    if status == "writable":
        return "lenient" if rate > cal["heavy"] else "ok"
    if status == "blocked":
        return "strict" if rate < cal["light"] else "ok"
    return None


def _latest(rows: Iterable[tuple[datetime, Mapping[str, Any]]]) -> list[Mapping[str, Any]]:
    """同一交付件重签只取最后一次。"""
    last: dict[Any, tuple[datetime, Mapping[str, Any]]] = {}
    for at, x in rows:
        k = x.get("ref")
        if k is not None and (k not in last or at >= last[k][0]):
            last[k] = (at, x)
    return [x for _, x in last.values()]


def aggregate(rows: Iterable[Mapping[str, Any]], cal: Mapping[str, float]) -> dict[str, dict[str, int]]:
    """按章节键：{n 判了几次, ok, lenient, strict}。"""
    out: dict[str, dict[str, int]] = {}
    for x in rows:
        for key, val in (x.get("chapters") or {}).items():
            try:
                v = judge(str(val[0]), float(val[1]), cal)
            except (TypeError, ValueError, IndexError):
                continue
            if v is None:
                continue
            g = out.setdefault(str(key), {"n": 0, "ok": 0, "lenient": 0, "strict": 0})
            g["n"] += 1
            g[v] += 1
    return out


def _window(db: Session, base: Path | None, start: datetime | None = None,
            end: datetime | None = None) -> tuple[dict[str, dict[str, int]], Mapping[str, float]]:
    from .reconcile import load_rules

    cal = load_rules(base).calibration
    end = end or utcnow()
    start = start or end - timedelta(days=int(cal["window_days"]))
    rows = [(at, x) for at, x in _details(db, (ACTION,), start, "recorded") if _aware(at) <= _aware(end)]
    return aggregate(_latest(rows), cal), cal


def _aware(at: datetime) -> datetime:
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def cards(db: Session, base: Path | None = None) -> list[dict[str, Any]]:
    """待处理的规则校准卡（处理过的不再出）。"""
    agg, cal = _window(db, base)
    done = {int(x.get("ref_id", -1)) for _, x in _details(db, (DECIDE_ACTION,))}
    out = []
    for key, g in agg.items():
        if g["n"] < cal["min_samples"]:
            continue
        for direction in DIRECTIONS:
            if g[direction] and g[direction] / g["n"] >= cal["diverge_rate"]:
                ref = _ref("calib", key, direction)
                if ref not in done:
                    out.append({"ref_id": ref, "chapter": key, "direction": direction, "n": g["n"],
                                "diverged": g[direction], "title": f"规则校准：{key} {DIRECTIONS[direction]}"
                                                                   f"（{g[direction]}/{g['n']}）"})
    out.sort(key=lambda c: (-c["diverged"] / c["n"], -c["n"], c["chapter"]))
    return out


def decide(db: Session, user: User, ref_id: int, decision: str, base: Path | None = None) -> dict[str, Any]:
    if decision not in DECISIONS:
        raise DiscoveryError(422, "decision 只能是 accept 或 dismiss")
    c = next((x for x in cards(db, base) if x["ref_id"] == ref_id), None)
    if c is None:
        raise DiscoveryError(404, "校准卡不存在或已处理")
    audit.record(db, actor=user.username, action=DECIDE_ACTION, result=decision, ref_id=ref_id,
                 chapter=c["chapter"], direction=c["direction"], n=c["n"], diverged=c["diverged"])
    return {"ref_id": ref_id, "decision": decision}


def metrics(db: Session, start: datetime | None = None, end: datetime | None = None,
            base: Path | None = None) -> dict[str, Any]:
    """F2：签字交付件校准一致率（只出计数；不给起止按 window_days）。"""
    agg, _ = _window(db, base, start, end)
    n = sum(g["n"] for g in agg.values())
    ok = sum(g["ok"] for g in agg.values())
    return {"chapters": len(agg), "judged": n, "consistent": ok,
            "lenient": sum(g["lenient"] for g in agg.values()), "strict": sum(g["strict"] for g in agg.values()),
            "rate": round(ok * 100 / n) if n else None}


def tasks(db: Session, base: Path | None = None) -> list[dict[str, Any]]:
    return [{"kind": "rule_calibration", "ref_id": c["ref_id"], "title": c["title"], "link": LINK.format(ref=c["ref_id"]),
             "hits": c["diverged"], "created_at": None} for c in cards(db, base)]


def listing(db: Session, base: Path | None = None) -> dict[str, Any]:
    return {"cards": cards(db, base), "metrics": metrics(db, base=base)}
