"""标准深度签署后知识专家事后抽检（六期 #1308；决策记录 2026-12-11 D08 收窄后另记）。

- 标准深度只由项目经理签署定稿（D08），签署前不加知识专家审阅；改为签署后按比例抽检。
- 比例：规则集交付规则项 delivery.expert_sample.rate_pct（默认 10%，走负责人审批卡，services/rule_set）。
- 抽中：项目代号 + 交付件编号 + 修订号的哈希落在比例内（可复现，同一修订不重复抽）。
  深度交付（签前已有专家审阅）、写签分离豁免件（对内件，默认 D3）不抽。
  抽中记一条 SignOff（action=sample_pick），不新增表、无迁移。
- 审阅人：本项目成员中持“知识专家”角色、且不是本件起草人或最后修改人（写签分离同口径）；非成员 404（接口层）。
- 结论：pass 通过（记 sample_pass）；issue 发现问题（必须写说明、选质量事件类别，记 sample_issue，
  并以 system:expert_sample 登记一条挂交付件的质量事件，走八步处置）。审计只记长度，不记说明原文。
"""
from __future__ import annotations

import hashlib

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.permissions import KNOWLEDGE_EXPERT, roles_of
from ..models import Deliverable, Project, SignOff, User
from ..services import quality_incidents as qi
from ..services import rule_set

RATE_KEY = rule_set.EXPERT_SAMPLE_KEY
PICK, PASS, ISSUE = "sample_pick", "sample_pass", "sample_issue"
SOURCE = "expert_sample"


class SampleError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


def rate_pct(db: Session | None = None) -> int:
    return rule_set.delivery_value(RATE_KEY, db)


def picked(project_code: str, deliverable_code: str, revision: int, rate: int) -> bool:
    h = int(hashlib.sha256(f"{project_code}:{deliverable_code}:{revision}".encode()).hexdigest()[:8], 16)
    return h % 100 < rate


def on_signed(db: Session, project: Project, d: Deliverable) -> SignOff | None:
    """签署后调用（与签署同一事务，不单独提交）：标准深度对客户交付件按比例抽中则记 sample_pick。"""
    from . import depth, quality

    if quality.separation_exempt(d) or depth.get(db, project) == "deep":
        return None
    if not picked(project.code, d.code, d.revision, rate_pct(db)):
        return None
    s = SignOff(project_id=project.id, deliverable_id=d.id, action=PICK, revision=d.revision,
                versions=quality.snapshot(d), comment="", actor=f"system:{SOURCE}")
    db.add(s)
    audit.record(db, actor=s.actor, action="deliverable.expert_sample.pick", result="ok", project_code=project.code,
                 deliverable=d.code, revision=d.revision)
    return s


def pending(db: Session, d: Deliverable) -> SignOff | None:
    """还没审的最近一次抽中；没有返回 None。"""
    rows = db.scalars(select(SignOff).where(SignOff.deliverable_id == d.id, SignOff.action.in_((PICK, PASS, ISSUE)))
                      .order_by(SignOff.id.desc()).limit(1)).all()
    return rows[0] if rows and rows[0].action == PICK else None


def refusal(db: Session, d: Deliverable, user: User, roles: set[str] | None = None) -> tuple[int, str] | None:
    """本人现在能否审这一份抽检：(状态码, 中文原因)；None = 能。"""
    from . import quality

    if KNOWLEDGE_EXPERT not in (roles if roles is not None else roles_of(db, user.id)):
        return 403, "只有知识专家能做抽检审阅"
    if pending(db, d) is None:
        return 409, f"{d.code} 不在待审的抽检里"
    drafters, last = quality.writers(d)
    if user.username in drafters | last:
        return 403, f"写签分离：你起草或改过 {d.code}，请另一位知识专家审阅"
    return None


def review(db: Session, user: User, project: Project, d: Deliverable, result: str, comment: str = "",
           category: str = "") -> int | None:
    """知识专家给抽检下结论；issue 时返回登记的质量事件编号。"""
    comment = (comment or "").strip()
    if result not in ("pass", "issue"):
        raise SampleError(422, "抽检结论只能是 pass（通过）或 issue（发现问题）")
    if result == "issue" and not comment:
        raise SampleError(422, "发现问题要写说明")
    if result == "issue" and category not in qi.CATEGORIES:
        raise SampleError(422, "发现问题要选质量事件类别")
    why = refusal(db, d, user)
    if why:
        audit.record(db, actor=user.username, action="deliverable.expert_sample.review", result="denied",
                     project_code=project.code, deliverable=d.code, reason=why[1][:40])
        raise SampleError(*why)
    pick = pending(db, d)
    db.add(SignOff(project_id=project.id, deliverable_id=d.id, action=PASS if result == "pass" else ISSUE,
                   revision=pick.revision if pick else d.revision, versions=pick.versions if pick else {},
                   comment=comment, actor=user.username))
    db.flush()
    incident = None
    if result == "issue":
        incident = qi.register_system(db, SOURCE, category=category, ref_kind="deliverable", ref_id=d.code,
                                      project=project.code, description=comment).incident.id
    audit.record(db, actor=user.username, action="deliverable.expert_sample.review", result="allowed",
                 project_code=project.code, deliverable=d.code, result_kind=result, comment_length=len(comment),
                 **({"incident": incident} if incident else {}))
    db.commit()
    return incident
