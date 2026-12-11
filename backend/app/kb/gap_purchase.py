"""六期 #1234 K2 ②：“决定采购”卡（54-v4 K_MD.buy；总成 2.3 负责人“采购、取舍、规则冲突”）。

- 出卡：缺口池里缺的是标准（need=标准，或缺口键是 GB 编号）、采集机获取失败满 3 次标“暂无可用来源”的
  （app/kb/gap_pool.py note_failure）——付费标准，采集机拿不到原件。每个缺口一张卡给咨询业务负责人。
- 同意采购：缺口转“需人工下载”（plan=manual，原因 purchase），买到后由知识专家、知识管理员在缺口页上传原件，
  按回传批次同一口径核对后自动审核发布（app/kb/gap_manual.py），通过才关缺口。
- 暂不采购：缺口关闭（dropped），依据层该条款只能引用摘录；以后有新信号会重新打开。
- 无迁移：manual_reason 新增类别 purchase；决定记审计 kb.gap.purchase，只记缺口编号与选项。
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..core.permissions import PROJECT_LEAD, roles_of
from ..models import KbGap, User
from . import gap_pool
from .compliance_auto import GB_RE

KIND = "kb_purchase"
LINK = "/kb/card/buy?ref={ref}"
REASON = "purchase"
CHOICES = {"buy": "同意采购", "skip": "暂不采购"}
IMPACT = "不买：依据层该条款只能引用摘录；买：上传原件后自动审核发布"


class PurchaseError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


def is_standard(row: KbGap) -> bool:
    return row.need == "标准" or bool(GB_RE.match(row.gap_key or ""))


def _label(row: KbGap) -> str:
    key = row.gap_key or ""
    return f"来源网址缺口 #{row.id}" if key.startswith(("http://", "https://")) else key


def cards(db: Session) -> list[dict[str, Any]]:
    """待负责人决定采购的缺口：标准类、暂无可用来源，影响大的在前。只给编号、次数与日期。"""
    rows = db.scalars(select(KbGap).where(KbGap.status == "open", KbGap.plan == gap_pool.UNAVAILABLE)
                      .order_by(KbGap.score.desc(), KbGap.id))
    return [{"ref_id": r.id, "title": f"决定采购 · {_label(r)} 原件", "gap_key": _label(r), "attempts": r.attempts,
             "demand": r.demand, "need_by": r.need_by, "unavailable_at": r.unavailable_at, "impact": IMPACT}
            for r in rows if is_standard(r)]


def tasks(db: Session) -> list[dict[str, Any]]:
    return [{"kind": KIND, "ref_id": c["ref_id"], "title": c["title"], "link": LINK.format(ref=c["ref_id"]),
             "hits": c["demand"], "created_at": c["unavailable_at"], "due": c["need_by"]} for c in cards(db)]


def decide(db: Session, user: User, gap_id: int, choice: str) -> dict[str, Any]:
    """负责人决定采购与否；不是待决定的标准缺口一律 404。"""
    if choice not in CHOICES:
        raise PurchaseError(422, "只能选同意采购或暂不采购")
    if PROJECT_LEAD not in roles_of(db, user.id):
        raise PurchaseError(403, "只有咨询业务负责人能决定采购")
    row = db.get(KbGap, gap_id)
    if row is None or row.status != "open" or row.plan != gap_pool.UNAVAILABLE or not is_standard(row):
        raise PurchaseError(404, "没有这张采购卡")
    if choice == "buy":
        row.plan, row.manual_reason, row.unavailable_at, row.updated_at = gap_pool.MANUAL, REASON, None, utcnow()
        db.commit()
    else:
        gap_pool.close(db, row.gap_key, "dropped", actor=user.username)
    audit.record(db, actor=user.username, action="kb.gap.purchase", result="allowed", gap_id=gap_id, choice=choice)
    return {"id": gap_id, "choice": CHOICES[choice], "plan": row.plan, "status": row.status}
