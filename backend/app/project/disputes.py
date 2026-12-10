"""六期 #1149 D15：交付管理 › 异常处理 › 记录结论异议（54-v4 M.xdispute）。

- 项目成员可登记（涉及结论、客户说法、处理级别），项目经理可升级级别、结案；非成员 404（路由层）；
- 三级处理：第 1 级顾问与对接人 → 第 2 级专家复核 → 第 3 级交付总监；
- 仍不一致时结案为“保留差距项，报告加客户意见栏列出双方说法”，或据补充证据修订；
- 用语只用差距分析、符合性初判、整改建议；客户说法过机密级检测，审计只记编号、级别和长度。
"""
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..core.permissions import PROJECT_MANAGER, membership
from ..models import ConclusionDispute, Project, User
from ..services import guard

LEVELS = {1: "第 1 级 · 顾问与对接人", 2: "第 2 级 · 专家复核", 3: "第 3 级 · 交付总监"}
OUTCOMES = {"kept": "保留差距项，报告加客户意见栏", "revised": "已据补充证据修订"}
MAX_CONCLUSION, MAX_VIEW = 200, 1000


class DisputeError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


def _audit(db: Session, p: Project, user: User, op: str, result: str, **kw: object) -> None:
    audit.record(db, actor=user.username, action="project.dispute", result=result, project_code=p.code, op=op, **kw)


def _is_manager(db: Session, p: Project, user: User) -> bool:
    m = membership(db, p.id, user.id)
    return m is not None and m.project_role == PROJECT_MANAGER


def _level(v: object) -> int:
    if not isinstance(v, int) or isinstance(v, bool) or v not in LEVELS:
        raise DisputeError(422, "处理级别只能是 1、2、3")
    return v


def out(d: ConclusionDispute) -> dict:
    return {"id": d.id, "conclusion": d.conclusion, "client_view": d.client_view, "level": d.level,
            "level_name": LEVELS.get(d.level, ""), "status": d.status,
            "status_name": "处理中" if d.status == "open" else "已结案", "outcome": d.outcome,
            "outcome_name": OUTCOMES.get(d.outcome, ""), "created_by": d.created_by,
            "created_at": d.created_at.isoformat() if d.created_at else None}


def listing(db: Session, p: Project, user: User) -> dict:
    rows = db.scalars(select(ConclusionDispute).where(ConclusionDispute.project_id == p.id)
                      .order_by(ConclusionDispute.id.desc())).all()
    return {"disputes": [out(d) for d in rows], "open": sum(d.status == "open" for d in rows),
            "manager": _is_manager(db, p, user), "levels": LEVELS, "outcomes": OUTCOMES}


def add(db: Session, p: Project, user: User, body: dict[str, object]) -> ConclusionDispute:
    conclusion, view = body.get("conclusion"), body.get("client_view", "")
    if not isinstance(conclusion, str) or not conclusion.strip() or len(conclusion.strip()) > MAX_CONCLUSION:
        raise DisputeError(422, f"涉及结论要填，不超过 {MAX_CONCLUSION} 字")
    if not isinstance(view, str) or len(view.strip()) > MAX_VIEW:
        raise DisputeError(422, f"客户说法不超过 {MAX_VIEW} 字")
    level = _level(body.get("level", 1))
    if guard.check(conclusion + "\n" + view).blocked:
        _audit(db, p, user, "add", "blocked", reason="guard")
        raise DisputeError(422, "命中机密级检测，没有保存（勿填口令、密钥、IP 规划、漏洞细节、个人信息样本）")
    d = ConclusionDispute(project_id=p.id, conclusion=conclusion.strip(), client_view=view.strip(), level=level,
                          status="open", outcome="", created_by=user.username)
    db.add(d)
    db.commit()
    _audit(db, p, user, "add", "allowed", dispute=d.id, level=level, view_len=len(d.client_view))
    return d


def update(db: Session, p: Project, user: User, did: int, body: dict[str, object]) -> ConclusionDispute:
    d = db.get(ConclusionDispute, did)
    if d is None or d.project_id != p.id:
        raise DisputeError(404, "没有这条结论异议")
    if not _is_manager(db, p, user):
        _audit(db, p, user, "update", "blocked", dispute=did, reason="not_manager")
        raise DisputeError(403, "只有本项目的项目经理能升级或结案")
    if not body or set(body) - {"level", "outcome"}:
        raise DisputeError(422, "能改的是处理级别和结案结论")
    if d.status != "open":
        raise DisputeError(409, "已结案，只读")
    if "level" in body:
        d.level = _level(body["level"])
    if "outcome" in body:
        if body["outcome"] not in OUTCOMES:
            raise DisputeError(422, "结案结论只能是保留差距项（kept）或已修订（revised）")
        d.outcome, d.status = str(body["outcome"]), "closed"
    d.updated_at = utcnow()
    db.commit()
    _audit(db, p, user, "update", "allowed", dispute=d.id, level=d.level, outcome=d.outcome)
    return d


def delete_for_project(db: Session, project_id: int) -> int:
    return db.execute(delete(ConclusionDispute).where(ConclusionDispute.project_id == project_id)).rowcount or 0
