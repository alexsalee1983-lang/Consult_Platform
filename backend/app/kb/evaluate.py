"""依据查询评测（python -m app.cli kb-eval <题目文件> --as <用户>）。S2 验收：依据查询评测准确率 ≥ 90%。

题目文件（YAML 列表），条目按 key（条目文件里的固定标识）对应：

    - id: B001
      question: 网络运营者对网络日志要留存多久？
      mode: basis                 # basis 依据查询（只查 L4）/ search 知识检索
      expect: [csl-art21-mlps]    # 期望命中的条目 key，命中其一即算对；空列表 = 期望查不到（应提示【依据待核实】）
      product: SOC                # 可选：按服务产品检索（本产品优先、再通用；二期 B2 起依据查询也用），报告按产品分组

指标：
- 准确率（验收口径）：期望命中的题，期望条目出现在前 3 条；期望查不到的题，结果为空。
- 前 1 / 3 / 5 命中率、MRR（只算期望命中的题）。
- 相似度分布：期望条目的向量相似度、排第一但不对的条目的相似度、“期望查不到”的题里最高的相似度，
  用来校准 KB_VECTOR_MIN_SIMILARITY / KB_BASIS_MIN_SIMILARITY。
- 重排（启用时）：同样三组的重排分数分布，用来校准 KB_BASIS_MIN_RERANK；以及“重排前进了前 N”的比例
  （期望条目在 RRF 候选里排在前 KB_RERANK_CANDIDATES 名以内，重排才有机会把它提上来）。
  依据查询被门槛挡掉的题（期望查不到的题、没命中的题）会以门槛 0 再查一次，只为取分数，不改变对错判定。
评测按普通检索调用，审计照常记录（不记题目原文）。
"""
from __future__ import annotations

import statistics
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.yamlx import yaml_load

from ..core.config import get_settings
from ..models import KbChunk, KbItem, KbVersion, User
from . import search

TOP_K = 5
ACCURACY_K = 3


class EvalError(ValueError):
    pass


@dataclass
class QuestionResult:
    id: str
    mode: str
    expect: list[str]
    got: list[str]                  # 返回条目的 key（没有 key 的条目用 doc_id）
    rank: int | None                # 期望条目的名次（1 起）；没命中为 None
    correct: bool
    expected_similarity: float | None = None
    top_wrong_similarity: float | None = None
    expected_rerank: float | None = None
    top_wrong_rerank: float | None = None
    expected_rank_before: int | None = None   # 期望条目重排前在 RRF 候选里的名次
    product: str = ""
    recall: dict | None = None      # 答错时的召回诊断：期望条目在全文、向量、融合候选里的名次（1 起，没进为空）


@dataclass
class EvalReport:
    total: int = 0
    accuracy: float = 0.0
    by_mode: dict = field(default_factory=dict)
    by_product: dict = field(default_factory=dict)   # 产品代号（未写为“不限”）→ 题数、准确率
    similarity: dict = field(default_factory=dict)
    rerank_scores: dict = field(default_factory=dict)
    vector: str = ""
    rerank: str = ""
    rerank_candidates: int = 0
    in_candidates: float | None = None        # 期望命中的题里，期望条目重排前进了前 N 的比例
    results: list[QuestionResult] = field(default_factory=list)

    def to_json(self) -> dict:
        d = asdict(self)
        d["results"] = [asdict(r) for r in self.results]
        return d


def load_questions(path: Path) -> list[dict]:
    try:
        data = yaml_load(path.read_text(encoding="utf-8")) or []
    except yaml.YAMLError as e:
        raise EvalError(f"题目文件不是合法的 YAML：{str(e)[:100]}") from e
    if not isinstance(data, list):
        raise EvalError("题目文件应是题目列表")
    seen = set()
    for q in data:
        if not isinstance(q, dict) or not q.get("id") or not q.get("question"):
            raise EvalError(f"题目缺少 id 或 question：{q!r:.80}")
        if q["id"] in seen:
            raise EvalError(f"题目 id 重复：{q['id']}")
        seen.add(q["id"])
        if q.get("mode", "basis") not in ("basis", "search"):
            raise EvalError(f"{q['id']}：mode 只能是 basis 或 search")
        if not isinstance(q.get("product", ""), str):
            raise EvalError(f"{q['id']}：product 应是产品代号")
        if not isinstance(q.get("expect", []), list):
            raise EvalError(f"{q['id']}：expect 应是列表")
    return data


def _stats(values: list[float]) -> dict | None:
    if not values:
        return None
    return {"n": len(values), "min": round(min(values), 4), "median": round(statistics.median(values), 4),
            "max": round(max(values), 4)}


def _overall_rerank(states: list[str]) -> str:
    """整份报告的重排状态：按所有题汇总，不由最后一题决定。没有候选的题（多为负例）不算。"""
    real = [x for x in states if x and x != "no candidates"]
    bad = [x for x in real if x != "ok"]
    if "ok" in real:
        return f"ok（{len(bad)} 题未重排：{bad[0]}）" if bad else "ok"
    return bad[0] if bad else (states[-1] if states else "")


def _recall(db: Session, user: User, q: dict, mode: str, expect: list[str], product: str,
            include_candidates: bool = False) -> dict:
    """答错的题再查一次、带上 trace，看期望条目卡在哪一层：未发布、全文 / 向量没召回、融合后没进重排候选、重排排低。"""
    ids = set(db.scalars(select(KbChunk.id).join(KbItem, KbItem.current_version_id == KbChunk.version_id)
                         .where(KbItem.import_key.in_(expect), KbItem.retired.is_(False))))
    if include_candidates:          # 候选（三期 B24①）不是现行版本，切片另取
        ids |= set(db.scalars(select(KbChunk.id).join(KbVersion, KbVersion.id == KbChunk.version_id)
                              .join(KbItem, KbItem.id == KbVersion.item_id)
                              .where(KbItem.import_key.in_(expect), KbItem.retired.is_(False),
                                     KbVersion.status == "candidate")))
    if not ids:
        return {"published": False}
    trace: dict = {}
    if mode == "basis":
        search.basis(db, user, q["question"], limit=TOP_K, min_rerank=0.0, product=product, trace=trace,
                     include_candidates=include_candidates)
    else:
        search.search(db, user, q["question"], product=product, limit=TOP_K, trace=trace,
                      include_candidates=include_candidates)

    def pos(seq: list[int]) -> int | None:
        return next((i for i, cid in enumerate(seq, 1) if cid in ids), None)

    return {"published": True, "fulltext": pos(trace.get("fulltext", [])), "vector": pos(trace.get("vector", [])),
            "vector_kept": pos(trace.get("vector_kept", [])), "fused": pos(trace.get("fused", []))}


def _recall_text(d: dict | None) -> str:
    if not d:
        return ""
    if not d["published"]:
        return "；期望条目没有已发布的现行版本"
    def f(v: int | None) -> str:
        return f"第 {v}" if v else "没进"
    lost = "（向量命中但被相似度下限挡掉）" if d["vector"] and not d["vector_kept"] else ""
    return f"；全文 {f(d['fulltext'])}、向量 {f(d['vector'])}{lost}、融合 {f(d['fused'])}"


def run(db: Session, user: User, questions: list[dict], include_candidates: bool = False) -> EvalReport:
    """include_candidates：把候选影子期（三期 B24①）的候选版本也算进检索（影子评测）。"""
    keys = dict(db.execute(select(KbItem.doc_id, KbItem.import_key)).all())
    report = EvalReport(total=len(questions))
    rerank_states: list[str] = []
    for q in questions:
        mode, expect = q.get("mode", "basis"), [str(x) for x in q.get("expect", [])]
        product = str(q.get("product", "")).strip()
        if mode == "basis":
            out = search.basis(db, user, q["question"], limit=TOP_K, product=product,
                               include_candidates=include_candidates)
        else:
            out = search.search(db, user, q["question"], product=product, limit=TOP_K,
                                include_candidates=include_candidates)
        report.vector = out.get("vector", "")
        rerank_states.append(out.get("rerank", ""))
        hits = out["items"]
        got = [keys.get(h["doc_id"]) or h["doc_id"] for h in hits]
        rank = next((i for i, k in enumerate(got, 1) if k in expect), None)
        correct = (rank is not None and rank <= ACCURACY_K) if expect else not hits
        exp_sim = hits[rank - 1]["similarity"] if rank else None
        wrong = [h["similarity"] for h, k in zip(hits, got, strict=True) if k not in expect and h["similarity"] is not None]
        r = QuestionResult(q["id"], mode, expect, got, rank, correct, exp_sim, max(wrong) if wrong else None,
                           product=product)
        # 重排分数：被门槛挡掉的依据查询以门槛 0 再查一次，只取分数
        scored, scored_keys = hits, got
        if mode == "basis" and rerank_states[-1] == "ok" and (not expect or rank is None):
            scored = search.basis(db, user, q["question"], limit=TOP_K, min_rerank=0.0, product=product,
                                  include_candidates=include_candidates)["items"]
            scored_keys = [keys.get(h["doc_id"]) or h["doc_id"] for h in scored]
        exp_hit = next((h for h, k in zip(scored, scored_keys, strict=True) if k in expect), None)
        if exp_hit:
            r.expected_rerank, r.expected_rank_before = exp_hit.get("rerank_score"), exp_hit.get("rank_before_rerank")
        wrong_rr = [h["rerank_score"] for h, k in zip(scored, scored_keys, strict=True)
                    if k not in expect and h.get("rerank_score") is not None]
        r.top_wrong_rerank = max(wrong_rr) if wrong_rr else None
        if expect and not correct:
            r.recall = _recall(db, user, q, mode, expect, product, include_candidates)
        report.results.append(r)

    for mode in ("basis", "search"):
        rs = [r for r in report.results if r.mode == mode]
        if not rs:
            continue
        pos = [r for r in rs if r.expect]
        report.by_mode[mode] = {
            "questions": len(rs), "negatives": len(rs) - len(pos),
            "accuracy": round(sum(r.correct for r in rs) / len(rs), 4),
            "hit@1": round(sum(1 for r in pos if r.rank == 1) / len(pos), 4) if pos else None,
            "hit@3": round(sum(1 for r in pos if r.rank and r.rank <= 3) / len(pos), 4) if pos else None,
            "hit@5": round(sum(1 for r in pos if r.rank) / len(pos), 4) if pos else None,
            "mrr": round(sum(1 / r.rank for r in pos if r.rank) / len(pos), 4) if pos else None,
        }
    for prod in sorted({r.product for r in report.results}):
        rs = [r for r in report.results if r.product == prod]
        report.by_product[prod or "不限"] = {"questions": len(rs),
                                            "accuracy": round(sum(r.correct for r in rs) / len(rs), 4)}
    basis = [r for r in report.results if r.mode == "basis"]
    report.accuracy = round(sum(r.correct for r in basis) / len(basis), 4) if basis else 0.0
    report.similarity = {
        "expected_hits": _stats([r.expected_similarity for r in report.results if r.expected_similarity is not None]),
        "top_wrong": _stats([r.top_wrong_similarity for r in report.results
                             if r.expect and r.top_wrong_similarity is not None]),
        "negatives_max": _stats([r.top_wrong_similarity for r in report.results
                                 if not r.expect and r.top_wrong_similarity is not None]),
    }
    report.rerank = _overall_rerank(rerank_states)
    if report.rerank.startswith("ok"):
        report.rerank_scores = {
            "expected_hits": _stats([r.expected_rerank for r in report.results if r.expected_rerank is not None]),
            "top_wrong": _stats([r.top_wrong_rerank for r in report.results
                                 if r.expect and r.top_wrong_rerank is not None]),
            "negatives_max": _stats([r.top_wrong_rerank for r in report.results
                                     if not r.expect and r.top_wrong_rerank is not None]),
        }
        n = report.rerank_candidates = get_settings().kb_rerank_candidates
        pos = [r for r in report.results if r.expect]
        if pos:
            report.in_candidates = round(sum(1 for r in pos if r.expected_rank_before and r.expected_rank_before <= n)
                                         / len(pos), 4)
    return report


def format_report(r: EvalReport) -> str:
    lines = [f"依据查询准确率（验收口径，≥ 90% 为达标）：{r.accuracy:.1%}" + ("  达标" if r.accuracy >= 0.9 else "  未达标"),
             f"向量检索：{r.vector or '—'}；重排：{r.rerank or '—'}", ""]
    for mode, m in r.by_mode.items():
        name = "依据查询" if mode == "basis" else "知识检索"
        hits = "" if m["hit@1"] is None else \
            f"，前1 {m['hit@1']:.0%} / 前3 {m['hit@3']:.0%} / 前5 {m['hit@5']:.0%}，MRR {m['mrr']:.3f}"
        lines.append(f"{name}：{m['questions']} 题（其中期望查不到 {m['negatives']} 题），准确率 {m['accuracy']:.0%}{hits}")
    if len(r.by_product) > 1 or (r.by_product and "不限" not in r.by_product):
        lines.append("按产品：" + "；".join(f"{k} {m['questions']} 题、准确率 {m['accuracy']:.0%}"
                                          for k, m in r.by_product.items()))
    lines += ["", "相似度分布（用于校准门槛）："]
    for k, label in (("expected_hits", "期望条目"), ("top_wrong", "不对但排在前面的"), ("negatives_max", "期望查不到的题里最高的")):
        s = r.similarity.get(k)
        lines.append(f"  {label}：" + (f"{s['n']} 个，最低 {s['min']} / 中位 {s['median']} / 最高 {s['max']}" if s else "无数据"))
    if r.rerank_scores:
        lines += ["", "重排分数分布（用于校准 KB_BASIS_MIN_RERANK）："]
        for k, label in (("expected_hits", "期望条目"), ("top_wrong", "不对但排在前面的"),
                         ("negatives_max", "期望查不到的题里最高的")):
            s = r.rerank_scores.get(k)
            lines.append(f"  {label}：" + (f"{s['n']} 个，最低 {s['min']} / 中位 {s['median']} / 最高 {s['max']}"
                                           if s else "无数据"))
        if r.in_candidates is not None:
            lines.append(f"  期望条目重排前进了前 {r.rerank_candidates} 名：{r.in_candidates:.0%}"
                         "（低于 100% 说明候选数不够，考虑调大 KB_RERANK_CANDIDATES）")
    wrong = [x for x in r.results if not x.correct]
    if wrong:
        lines += ["", f"答错的题（{len(wrong)}）："]
        lines += [f"  {x.id}（{x.mode}）期望 {x.expect or '查不到'}，实际 {x.got[:3] or '空'}{_recall_text(x.recall)}"
                  for x in wrong]
    return "\n".join(lines)
