"""六期 A248（#1605，总成 v3.5 2.12 ②④）：范围变更纳入的反向影响，与关口条件实算共用的“待补签”口径。

- 纳入 = 变更登记册里范围类（requirements.CUSTOMIZE_KINDS）的条目生效（范围内调整 / 正式变更签回）；澄清、拒绝不算。
- 拉回“需更新”（纳入时同一事务）：起点 = 变更指定的交付件，没指定的取范围确认单 D1；沿依赖（freeze.UPSTREAM 反向）
  取下游闭包，其中已定稿（已签署）的交付件已写章标“需更新”（loops.on_upstream_change），未定稿的还在起草、直接改。
- 补签（读时算，不落库）：本项目最近一份范围与计划确认单签字凭证早于最近一次纳入 → 待补签。
  关口 ① 的“确认单签回”条件据此判为未满足（gates.checks），已放行的关口显示“条件被推翻”而不是“已放行”，放行快照保留；
  “我的任务”给项目经理出“补签”卡（my_tasks 来源 resign），节点“需更新”列出一条；补签回（新凭证晚于纳入）即恢复、卡消失。
- #2385（2.12 ④ 补齐）：补签扩到授权与告知书（走新立项流程的项目，必签授权最新签回早于纳入 → 补签卡一并列出）；
  调研准备受影响部门的问卷标“需更新”（读时算）：变更内容 / 来源里点名的部门，没点名的取全部有题部门；该部门纳入后
  改过题或新发放过即清；已发放的改完只增量补发（版本 +1，survey_qedit.issue kind=delta）。
- 审计只记登记编号、交付件代号与章数，不记变更内容（红线 4）。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import aware
from ..models import ChangeOrder, ClientSignProof, Project
from . import freeze, loops

SCOPE_KINDS = ("scope", "extra", "deliverable")       # 与 requirements.CUSTOMIZE_KINDS 一致
ROOT = "D1"                                          # 范围与计划确认单
RESIGN_SEG = "n1-mat"                                # 启动材料工作台：出修订版或补充协议


def ref(o: ChangeOrder) -> str:
    return f"BG-{o.id:02d}"


def downstream(codes: set[str]) -> set[str]:
    """codes 及其沿依赖的全部下游。"""
    down: dict[str, set[str]] = {}
    for d, ups in freeze.UPSTREAM.items():
        for u in ups:
            down.setdefault(u, set()).add(d)
    out, todo = set(codes), list(codes)
    while todo:
        for d in down.get(todo.pop(), ()):
            if d not in out:
                out.add(d)
                todo.append(d)
    return out


def on_accept(db: Session, p: Project, o: ChangeOrder) -> int:
    """范围类变更纳入：下游已定稿交付件拉回“需更新”；返回新标的章数。不提交，由调用方提交。"""
    if o.kind not in SCOPE_KINDS:
        return 0
    have = {d.code for d in p.deliverables}
    start = {c for c in (o.affects or []) if c in have} or {ROOT}
    signed = sorted(d.code for d in p.deliverables if d.code in downstream(start) and d.status == "signed")
    marked = loops.on_upstream_change(db, p, f"范围变更 {ref(o)} 纳入", [(c, None) for c in signed]) if signed else 0
    audit.record(db, actor="platform", action="change_order.ripple", result="allowed", project_code=p.code,
                 change_order=o.id, deliverables=signed, sections=marked)
    return marked


def latest_accepted(db: Session, p: Project) -> ChangeOrder | None:
    return db.scalar(select(ChangeOrder).where(
        ChangeOrder.project_id == p.id, ChangeOrder.status == "effective", ChangeOrder.kind.in_(SCOPE_KINDS),
        ChangeOrder.decided_at.is_not(None)).order_by(ChangeOrder.decided_at.desc(), ChangeOrder.id.desc()).limit(1))


def resign_due(db: Session, p: Project) -> ChangeOrder | None:
    """已签的范围与计划确认单早于最近一次纳入 → 返回那条变更（待补签）；没签过或已补签返回 None。"""
    proof = db.scalar(select(ClientSignProof).where(ClientSignProof.project_id == p.id, ClientSignProof.kind == "scope")
                      .order_by(ClientSignProof.created_at.desc(), ClientSignProof.id.desc()).limit(1))
    if proof is None:
        return None
    o = latest_accepted(db, p)
    decided: datetime | None = aware(o.decided_at) if o is not None else None
    signed_at: datetime | None = aware(proof.created_at)
    return o if decided is not None and signed_at is not None and decided > signed_at else None


def resign_text(o: ChangeOrder) -> str:
    return f"范围变更 {ref(o)} 纳入后待补签修订版"


AUTH_DOC = "授权与告知书"


def auth_resign(db: Session, p: Project) -> tuple[ChangeOrder | None, list[str]]:
    """#2385：必签授权（附件三、附件一 / 二）最新签回早于最近一次纳入 → (那条变更, 待补签的授权名称)。旧流程项目不看。"""
    from . import intake
    if not p.intake:
        return None, []
    o = latest_accepted(db, p)
    decided = aware(o.decided_at) if o is not None else None
    if decided is None:
        return None, []
    state = intake.auth_state(db, p)
    names = [intake.AUTH_KINDS[k] for k in intake.required_auths(p)
             if (r := state.get(k)) is not None and r.status == "signed" and aware(r.recorded_at) < decided]
    return (o, names) if names else (None, [])


def survey_stale(db: Session, p: Project, depts: list[str], touched: dict[str, datetime]) -> dict[str, str]:
    """#2385：调研准备受影响部门的问卷“需更新”原因（部门 → 说明）。depts = 有题的部门页签；
    touched = 部门最近一次改题或发放的时间（纳入后有过即算已处理）。"""
    o = latest_accepted(db, p)
    decided = aware(o.decided_at) if o is not None else None
    if o is None or decided is None:
        return {}
    text = f"{o.request} {o.origin}"
    hit = [d for d in depts if d and d in text] or depts
    return {d: f"范围变更 {ref(o)} 纳入后需更新" for d in hit
            if (t := touched.get(d)) is None or aware(t) <= decided}
