"""六期 F8（#1537）：指标看板同业对标。

对标值只读知识库里已发布的行业参考条目（knowledge_kind=industry，来源为 S4 正式来源，见 app/kb/industry_ref.py），
即公开行业报告经知识入库链路审核发布后的要点；平台不联网、不接触客户数据（红线 2）。
条目正文里一行写一个对标数：`对标：<指标键> = <数值>[%]`，指标键与看板指标同名（app/services/indicators.py）；
带 % 的折成 0～1 比例，与看板同口径。没有对标数时返回空表，界面显示“暂无公开对标”，不出假数。
"""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..kb import industry_ref
from ..models import KbItem, KbVersion

NOTE = "行业参考，非依据"
_LINE = re.compile(r"^\s*[-*]?\s*对标\s*[:：]\s*([a-z][a-z0-9_]*)\s*=\s*(\d+(?:\.\d+)?)\s*(%?)\s*$", re.M)


def parse(body: str, keys: set[str]) -> dict[str, float]:
    out: dict[str, float] = {}
    for key, num, percent in _LINE.findall(body or ""):
        if key in keys:
            v = float(num)
            out[key] = round(v / 100, 4) if percent else v
    return out


def rows(db: Session, keys: set[str]) -> list[dict]:
    q = (select(KbItem.doc_id, KbItem.source_code, KbVersion.title, KbVersion.body, KbVersion.published_at)
         .join(KbVersion, KbVersion.id == KbItem.current_version_id)
         .where(KbItem.knowledge_kind == industry_ref.KIND, KbItem.retired.is_(False), KbVersion.status == "published")
         .order_by(KbVersion.published_at.desc(), KbItem.doc_id))
    out: list[dict] = []
    for doc_id, code, title, body, at in db.execute(q).all():
        vals = parse(body, keys)
        if not vals or industry_ref.source_problem(db, code):
            continue
        out += [{"key": k, "value": v, "title": title, "doc_id": doc_id, "source_code": code, "note": NOTE,
                 "published_at": at.isoformat() if at else None} for k, v in vals.items()]
    return out
