"""行业参考层（六期 B68，知识区迁移 k0029）：友商与行业机构公开白皮书、最佳实践的要点，只做提示、不能作依据。

规格：`docs/知识中心整体架构.md` 3.3 行业参考、5.1 来源 S4、5.3 自动入库门槛“行业参考”行。
- 条目知识类型 knowledge_kind=industry，必须挂来源登记表里的 S4 来源（kb_items.source_code）；
  建条目、建新版时来源须是“正式”（经知识管理员批准），否则拒收。
- 只提炼要点、不整段搬：正文里的摘录（引用块“>”开头的段落、「」或“”引号内文字）单条不超过 limits() 摘录上限（规则文件 200 字），超了拒收。
- 发布门槛：来源仍是 S4 正式 + 摘录不超上限 + 营销识别分（kb_versions.marketing_score，0～100，由 Agent 经网关识别后写入）
  不高于 limits() 营销上限（规则文件 40%）；没打分或超阈值的不发布，留在草稿 / 待审（进我的任务）。
- 等级常量在 app/kb/authority.py（INDUSTRY_LEVEL=4）；数值后续进规则页。
"""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import KbSource
from . import authority
from .meta import MetaError

KIND = "industry"
CITE_NOTE = "（行业参考，非依据）"


def limits() -> tuple[int, int]:
    """K3（#1228，X12-2）：（单条摘录上限字数，营销识别分上限 %）取 health_rules_v1.yaml reconcile.industry_ref（含页面改值）。"""
    from .reconcile import load_rules

    r = load_rules()
    return r.excerpt_max, r.marketing_max


_QUOTE = re.compile(r"「([^」]*)」|“([^”]*)”")


def excerpts(body: str) -> list[str]:
    """正文里的摘录：连续的引用块行合成一条；「」、“”引号内各算一条。"""
    out: list[str] = []
    block: list[str] = []
    for line in (body or "").splitlines() + [""]:
        s = line.strip()
        if s.startswith(">"):
            block.append(s.lstrip("> ").strip())
            continue
        if block:
            out.append("".join(block))
            block = []
    out += [a or b for a, b in _QUOTE.findall(body or "")]
    return [e for e in out if e]


def check_excerpts(body: str) -> None:
    cap = limits()[0]
    long = [e for e in excerpts(body) if len(e) > cap]
    if long:
        raise MetaError(f"行业参考只收要点：有 {len(long)} 处摘录超过 {cap} 字，请改成要点并注明出处")


def source_problem(db: Session, code: str) -> str:
    """S4 来源是否可用；可用返回空串，否则返回原因。"""
    code = (code or "").strip()
    if not code:
        return "行业参考条目必须写来源编号（来源登记表里的 S4 来源）"
    src = db.scalar(select(KbSource).where(KbSource.code == code))
    if src is None:
        return f"来源 {code} 未登记"
    if src.authority_level != authority.INDUSTRY_LEVEL:
        return f"来源 {code} 不是行业参考（S4）来源"
    if src.status != "active":
        return f"来源 {code} 还未经知识管理员批准为正式，行业参考不收"
    return ""


def check_new(db: Session, source_code: str, body: str) -> None:
    """建条目、建新版时的拒收规则。"""
    problem = source_problem(db, source_code)
    if problem:
        raise MetaError(problem)
    check_excerpts(body)


def is_s4(db: Session, code: str) -> bool:
    code = (code or "").strip()
    return bool(code) and db.scalar(select(KbSource.authority_level).where(KbSource.code == code)) \
        == authority.INDUSTRY_LEVEL


def check_marketing_score(score: int | None) -> None:
    if score is not None and not 0 <= score <= 100:
        raise MetaError("营销识别分只能是 0～100")


def publish_block(db: Session, source_code: str, body: str, marketing_score: int | None) -> str:
    """发布门槛；能发布返回空串，否则返回原因（不记正文）。"""
    problem = source_problem(db, source_code)
    if problem:
        return problem
    cap, mkt = limits()
    if any(len(e) > cap for e in excerpts(body)):
        return f"摘录超过 {cap} 字"
    if marketing_score is None:
        return "还没有营销识别分"
    if marketing_score > mkt:
        return f"营销识别分 {marketing_score} 高于阈值 {mkt}，不收"
    return ""
