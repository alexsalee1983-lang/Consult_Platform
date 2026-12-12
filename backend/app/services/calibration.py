"""五期 B32：专家校准——专家与 Agent 对同一样本的判断一致率与 Cohen's kappa（总体规划第八节验收第 5 条）。

不建表、不调模型、不写审计，全部从已有记录配对：
- review 知识审核：同一知识版本上知识审核 Agent 的结论（approve 算“通过”，flag / reject 算“不通过”）
  与知识专家的内容审核或抽检结论（approve / reject）。
- block 阻断：同一版本上 Agent 是否提了“阻断”级问题，与专家是否驳回。
- fact 事实确认：答案池自动确认的事实（Agent 判“成立”）与人工抽检结论（审计 survey.spot_check，ok / failed）。
- finding 符合性初判：发现表上 Agent 初判与顾问确认的结论（judgment_events kind=finding，JUDGMENT_CAPTURE 开时才有）。
- card 确认卡：确认卡 Agent 推荐的选项与人选的选项是否一致（judgment_events kind=card，只有是否按推荐）。
- 基线：试用前先用黄金样例算（CALIBRATION_GOLDEN_PATH 指向的 YAML，只有标签、不含正文，放私有资料仓），
  试用期间的实时配对持续累计，两者合并算。
判定：配对数不少于 CALIBRATION_MIN_PAIRS 时，kappa ≥ CALIBRATION_KAPPA_OK 为达标（relax，抽检比例乘 CALIBRATION_RELAX），
kappa < CALIBRATION_KAPPA_LOW 为不达标（tighten，乘 CALIBRATION_TIGHTEN，封顶 1），其余和配对不足照旧（normal / na）。
一方始终只给一种判断时期望一致率为 1、kappa 无定义，这里约定全一致记 1、否则记 0。
结果只放知识健康度看板（负责人 2026-11-27：界面只放人要做的事），只出计数，不出项目代号、条目和正文。
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.yamlx import yaml_load

from ..core.config import get_settings
from ..models import AuditLog, JudgmentEvent, KbReview

Pair = tuple[str, str]   # （Agent 判断，专家判断）

CATEGORIES = {"review": "知识审核", "block": "阻断", "fact": "事实确认", "finding": "符合性初判", "card": "确认卡"}
EXPERT_ROLES = ("content", "sample")
LIMIT = 1000             # 每类最多取最近这么多对


def kappa(pairs: list[Pair]) -> dict[str, Any]:
    """一致率 po、期望一致率 pe 与 Cohen's kappa；没有配对时都为 None。"""
    n = len(pairs)
    if not n:
        return {"n": 0, "agreement": None, "kappa": None}
    po = sum(a == e for a, e in pairs) / n
    ca, ce = Counter(a for a, _ in pairs), Counter(e for _, e in pairs)
    pe = sum(ca[k] * ce[k] for k in ca) / (n * n)
    k = (po - pe) / (1 - pe) if pe < 1 else (1.0 if po == 1 else 0.0)
    return {"n": n, "agreement": round(po, 4), "kappa": round(k, 4)}


def _kb_pairs(db: Session) -> dict[str, list[Pair]]:
    agent: dict[int, KbReview] = {}
    expert: dict[int, str] = {}
    rows = db.scalars(select(KbReview).where(KbReview.review_role.in_(("agent", *EXPERT_ROLES)))
                      .order_by(KbReview.id.desc()).limit(LIMIT * 3))
    for r in rows:
        if r.review_role == "agent":
            agent.setdefault(r.version_id, r)
        elif r.decision in ("approve", "reject"):
            expert.setdefault(r.version_id, r.decision)      # 取最近一条专家结论
    review: list[Pair] = []
    block: list[Pair] = []
    for vid, a in agent.items():
        e = expert.get(vid)
        if e is None:
            continue
        review.append(("pass" if a.decision == "approve" else "fail", "pass" if e == "approve" else "fail"))
        issues = (a.findings or {}).get("issues") or []
        blocked = any(isinstance(i, dict) and i.get("severity") == "阻断" for i in issues)
        block.append(("block" if blocked else "ok", "block" if e == "reject" else "ok"))
    return {"review": review[:LIMIT], "block": block[:LIMIT]}


def _fact_pairs(db: Session) -> list[Pair]:
    rows = db.scalars(select(AuditLog.result).where(AuditLog.action == "survey.spot_check")
                      .order_by(AuditLog.id.desc()).limit(LIMIT)).all()
    return [("yes", "no" if r == "failed" else "yes") for r in rows]


def _judgment_pairs(db: Session) -> dict[str, list[Pair]]:
    out: dict[str, list[Pair]] = {"finding": [], "card": []}
    rows = db.scalars(select(JudgmentEvent).where(JudgmentEvent.kind.in_(("finding", "card")))
                      .order_by(JudgmentEvent.id.desc()).limit(LIMIT * 2))
    for e in rows:
        a = e.attrs or {}
        if e.kind == "finding" and a.get("agent") and a.get("human"):
            out["finding"].append((str(a["agent"]), str(a["human"])))
        elif e.kind == "card" and a.get("chose") and "followed" in a:
            out["card"].append(("rec", "rec" if a["followed"] else "other"))
    return {k: v[:LIMIT] for k, v in out.items()}


def live_pairs(db: Session) -> dict[str, list[Pair]]:
    return {**_kb_pairs(db), "fact": _fact_pairs(db), **_judgment_pairs(db)}


def golden_pairs(path: str | None = None) -> dict[str, list[Pair]]:
    """黄金样例基线：YAML 列表，每项 {id, category, agent, expert}，只放标签。文件不存在或没配时为空。"""
    p = path if path is not None else get_settings().calibration_golden_path
    out: dict[str, list[Pair]] = {k: [] for k in CATEGORIES}
    if not p or not Path(p).is_file():
        return out
    data = yaml_load(Path(p).read_text(encoding="utf-8")) or []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict) or item.get("category") not in CATEGORIES:
            continue
        if item.get("agent") is None or item.get("expert") is None:
            continue
        out[item["category"]].append((str(item["agent"]), str(item["expert"])))
    return out


def verdict(stats: dict[str, Any]) -> str:
    s = get_settings()
    if stats["n"] < s.calibration_min_pairs or stats["kappa"] is None:
        return "na"
    if stats["kappa"] >= s.calibration_kappa_ok:
        return "relax"
    return "tighten" if stats["kappa"] < s.calibration_kappa_low else "normal"


def summary(db: Session, golden_path: str | None = None) -> dict[str, Any]:
    """知识健康度看板“专家校准”：每类基线、试用累计、合并后的 kappa 与对抽检的影响。"""
    s = get_settings()
    gold, live = golden_pairs(golden_path), live_pairs(db)
    cats = []
    for code, label in CATEGORIES.items():
        total = kappa(gold.get(code, []) + live.get(code, []))
        v = verdict(total)
        cats.append({"category": code, "label": label, "baseline": kappa(gold.get(code, [])),
                     "live": kappa(live.get(code, [])), **total, "verdict": v, "factor": _factor(v)})
    return {"categories": cats, "thresholds": {"kappa_ok": s.calibration_kappa_ok, "kappa_low": s.calibration_kappa_low,
                                               "min_pairs": s.calibration_min_pairs}}


def _factor(v: str) -> float:
    s = get_settings()
    return {"relax": s.calibration_relax, "tighten": s.calibration_tighten}.get(v, 1.0)


def category_factor(db: Session, category: str) -> float:
    src = {"review": _kb_pairs, "block": _kb_pairs, "fact": lambda d: {"fact": _fact_pairs(d)},
           "finding": _judgment_pairs, "card": _judgment_pairs}.get(category)
    live = src(db).get(category, []) if src else []
    pairs = golden_pairs().get(category, []) + live
    return _factor(verdict(kappa(pairs)))


def adjust(db: Session, category: str, rate: float) -> float:
    """按校准结论调抽检比例：达标放宽、不达标收紧，封顶 1；比例为 0（关抽检）时不动。"""
    if rate <= 0:
        return rate
    return round(min(1.0, rate * category_factor(db, category)), 4)
