"""六期 #1689（v10 走查后续）：知识管理员在“缺口与补齐”页对缺口做的两类动作——不加表、不加迁移、不调模型。

- **需求定义**（演示 v10 KC.reqdef）：写清这一格要什么知识（写法要求、评分标准新建 / 沿用上级节点）；定义后缺口转
  “Agent 起草”（kinds 记一次 define 信号，每周去向计划 gap_plan.route 见到它固定走 draft，不再派人）。写法要求先过机密级
  检测（guard），原文只经 storage.py 存进知识区（gap-req/<编号>.json，供起草读取）；审计只记长度与摘要哈希。
- **批量转派 / 批量退回**（演示 v10 列表 batch()）：转派把所选未关闭缺口派给一位在用的知识专家或知识管理员；
  退回要一句理由，撤掉当前派单（原派给的人记进 passed，下次计划不再派回给他），理由只记长度与摘要哈希。
"""
from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..core.errors import ServiceError
from ..core.permissions import KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT, roles_of
from ..models import KbGap, User, UserRole
from ..services import guard, storage

AREA = "knowledge"
DEFINE = "define"                 # kinds 里的信号名：知识管理员定义过需求
SCORINGS = {"new": "1～5 级锚定 · 新建", "inherit": "沿用上级节点"}
BATCH_LIMIT = 200


class GapOpsError(ServiceError):
    pass


def _open_gap(db: Session, gap_id: int) -> KbGap:
    g = db.get(KbGap, gap_id)
    if g is None or g.status != "open":
        raise GapOpsError(404, "没有这个未补缺口")
    return g


def req_key(gap_id: int) -> str:
    return f"gap-req/{gap_id}.json"


def define(db: Session, user: User, gap_id: int, ask: str, scoring: str) -> dict:
    g = _open_gap(db, gap_id)
    ask = ask.strip()
    if not ask:
        raise GapOpsError(400, "写一句写法要求")
    if scoring not in SCORINGS:
        raise GapOpsError(400, "评分标准只能新建或沿用上级节点")
    if guard.check(ask).blocked:
        raise GapOpsError(400, "写法要求含机密级内容（口令、密钥、漏洞细节、拓扑、个人信息等），不收")
    if not storage.enabled():
        raise GapOpsError(503, "对象存储未启用，需求定义暂存不了")
    body = {"gap": g.id, "ask": ask, "scoring": scoring, "by": user.username, "at": utcnow().isoformat()}
    storage.put(AREA, req_key(g.id), json.dumps(body, ensure_ascii=False).encode(), "application/json")
    kinds = dict(g.kinds or {})
    kinds[DEFINE] = kinds.get(DEFINE, 0) + 1
    g.kinds = kinds
    g.route, g.routed_at, g.assignee, g.remind_stage, g.updated_at = "draft", utcnow(), "", 0, utcnow()
    db.commit()
    audit.record(db, actor=user.username, action="kb.gap_define", result="allowed", gap=g.id, scoring=scoring,
                 ask_len=len(ask), ask_hash=audit.digest(ask))
    return {"id": g.id, "route": g.route, "fix": "Agent 起草"}


def _reviewers(db: Session, username: str) -> User:
    u = db.scalar(select(User).where(User.username == username))
    if u is None or not u.is_active or not ({KNOWLEDGE_EXPERT, KNOWLEDGE_ADMIN} & roles_of(db, u.id)):
        raise GapOpsError(400, "只能转给在用的知识专家或知识管理员")
    return u


def assignees(db: Session) -> list[dict]:
    rows = db.execute(select(User.username, User.display_name, UserRole.role_code).join(UserRole, UserRole.user_id == User.id)
                      .where(User.is_active.is_(True), UserRole.role_code.in_((KNOWLEDGE_EXPERT, KNOWLEDGE_ADMIN)))
                      .order_by(User.username))
    out: dict[str, dict] = {}
    for name, display, role in rows:
        out.setdefault(name, {"username": name, "name": display or name, "roles": []})["roles"].append(
            "知识专家" if role == KNOWLEDGE_EXPERT else "知识管理员")
    return list(out.values())


def batch(db: Session, user: User, ids: list[int], action: str, *, to: str = "", reason: str = "") -> dict:
    ids = sorted(set(ids))
    if not ids or len(ids) > BATCH_LIMIT:
        raise GapOpsError(400, f"一次选 1～{BATCH_LIMIT} 条")
    reason = reason.strip()
    if action == "reassign":
        target = _reviewers(db, to)
    elif action == "return":
        if not reason:
            raise GapOpsError(400, "退回要写一句理由")
        target = None
    else:
        raise GapOpsError(400, "只支持批量转派、批量退回")
    gaps = list(db.scalars(select(KbGap).where(KbGap.id.in_(ids), KbGap.status == "open")))
    now = utcnow()
    for g in gaps:
        if target is not None:
            g.assignee, g.routed_at = target.username, now
        else:
            if g.assignee:
                g.passed = sorted({*(g.passed or []), g.assignee})
            g.assignee = ""
        g.remind_stage, g.updated_at = 0, now
    db.commit()
    done = sorted(g.id for g in gaps)                                    # PG 不保证 IN 查询顺序
    audit.record(db, actor=user.username, action="kb.gap_batch", result="allowed", op=action, n=len(done),
                 skipped=len(ids) - len(done), to=target.username if target else "",
                 reason_len=len(reason), reason_hash=audit.digest(reason) if reason else "",
                 ids_sha=audit.digest(",".join(str(i) for i in sorted(done))))    # 6.10：编号清单哈希
    return {"done": done, "skipped": [i for i in ids if i not in set(done)]}
