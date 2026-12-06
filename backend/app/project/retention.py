"""项目验收与保留期（M4 ①）。

依据：docs/客户数据告知模板与合同条款.md 第六节和第 X.3 条——验收后项目资料保留 6 个月（或双方另行约定的期限，
可按客户制度缩短），到期经人工确认后删除并形成删除记录；客户可以要求提前删除。删除见 app/project/deletion.py（M4 ②）。

规则：
- 项目经理登记验收日（不能晚于今天）和保留月数（0～24，默认 6）；平台算出到期日 = 验收日 + 保留月数
  （月末顺延到当月最后一天，例如 8-31 + 6 个月 = 2-28 / 2-29）。可以改（更正日期、按约定调整期限），每次都进审计；
  更正后不再到期的，待确认的到期删除申请自动撤销（M4 ②）。
- 状态：active 未验收 / retained 保留中 / due_soon 到期前 REMIND_DAYS 天内（提醒项目经理）/ due 已到期（待人工确认删除）。
- 两档都适用：严格档平台上只有摘要卡和占位符草稿，同样按保留期删除（附件二第 139 行）。
- 五期 A78：保留月数不填时取最新已核对合同要点卡的保留期（认不出再用默认 6 个月）；填的与卡不一致须写理由。
- 审计只记日期、月数和到期日，不记客户内容。
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from ..core import audit
from ..core.permissions import PROJECT_MANAGER, membership
from ..models import Project, User
from ..schemas import PHASES

DEFAULT_MONTHS = 6
MAX_MONTHS = 24
REMIND_DAYS = 30
ACCEPTED_PHASE = PHASES.index("验收")

ACTIVE, RETAINED, DUE_SOON, DUE = "active", "retained", "due_soon", "due"


_CN = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
       "十一": 11, "十二": 12, "十八": 18, "二十四": 24}
_MONTHS = re.compile(r"(\d+|十[一二八]?|二十四|[一两二三四五六七八九])\s*(个月|个自然月|月|年)")


def card_months(text: str) -> int | None:
    """要点卡保留期文字 → 月数（“6 个月”“一年”“半年”）；认不出或超出 0～24 返回 None。"""
    if "半年" in text:
        return 6
    m = _MONTHS.search(text or "")
    if not m:
        return None
    n = int(m.group(1)) if m.group(1).isdigit() else _CN[m.group(1)]
    n *= 12 if m.group(2) == "年" else 1
    return n if 0 <= n <= MAX_MONTHS else None


def contract_months(db: Session, p: Project) -> int | None:
    from . import intake
    c = intake.prefill_card(db, p)
    return card_months(str(((c.fields or {}).get("retention") or {}).get("value", ""))) if c is not None else None


class RetentionError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def add_months(d: date, months: int) -> date:
    """日期加整月；目标月没有这一天时取当月最后一天。"""
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


@dataclass
class Status:
    state: str
    days_left: int | None      # 距到期日的天数；已过期为负数；未验收为 None


def status(p: Project, today: date | None = None) -> Status:
    if (p.accepted_on is None and p.terminated_on is None) or p.deletion_due_on is None:
        return Status(ACTIVE, None)
    left = (p.deletion_due_on - (today or date.today())).days
    if left <= 0:
        return Status(DUE, left)
    return Status(DUE_SOON if left <= REMIND_DAYS else RETAINED, left)


def accept(db: Session, user: User, p: Project, accepted_on: date, months: int | None,
           today: date | None = None, reason: str = "") -> Project:
    """项目经理登记（或更正）验收日和保留期。"""
    action = "project.acceptance"
    m = membership(db, p.id, user.id)
    if m is None or m.project_role != PROJECT_MANAGER:
        audit.record(db, actor=user.username, action=action, result="denied", project_code=p.code,
                     reason="not_manager")
        db.commit()
        raise RetentionError(403, "只有本项目的项目经理能登记验收")
    if p.deleted_at is not None:
        raise RetentionError(409, "项目资料已删除")
    from . import intake
    why = intake.contract_block(db, p)               # 四期 A32：先行启动合同未签不能结项
    if why:
        raise RetentionError(409, why)
    if accepted_on > (today or date.today()):
        raise RetentionError(422, "验收日不能晚于今天")
    agreed = contract_months(db, p)
    if months is None:
        months = agreed if agreed is not None else (p.retention_months if p.accepted_on else DEFAULT_MONTHS)
    elif (agreed is not None and months != agreed and not reason.strip()
          and not (p.accepted_on is not None and months == p.retention_months)):
        raise RetentionError(422, f"与合同要点卡约定的保留期（{agreed} 个月）不一致，请写明理由（例如客户书面要求缩短）")
    if not 0 <= months <= MAX_MONTHS:
        raise RetentionError(422, f"保留期取 0～{MAX_MONTHS} 个月")
    if p.accepted_on is None and not p.retro_state:     # 四期 A38：复盘提交或跳过后才能结项；更正验收日不拦
        raise RetentionError(409, "结项前先完成结项复盘：提交知识中心，或选“本项目无可沉淀”并写理由")
    before = (p.accepted_on, p.retention_months)
    p.accepted_on = accepted_on
    p.retention_months = months
    p.deletion_due_on = add_months(accepted_on, months)
    p.phase = ACCEPTED_PHASE
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code,
                 accepted_on=accepted_on.isoformat(), retention_months=months,
                 deletion_due_on=p.deletion_due_on.isoformat(), corrected=before[0] is not None,
                 card_months=agreed, reason_chars=len(reason.strip()))
    db.commit()
    from .deletion import cancel_if_not_due      # 更正后不再到期：撤销待确认的到期删除申请

    cancel_if_not_due(db, user.username, p)
    if before[0] is None:                        # 六期 B61：第一次登记验收后逐章提名黄金样例；更正验收日不重提
        from ..kb import golden_nominate

        try:
            golden_nominate.on_accept(db, user, p)
        except (ValueError, OSError):            # 配置读不出来不挡验收
            db.rollback()
    return p
