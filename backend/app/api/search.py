"""全局搜索（六期 #1432，A190 第 2 批 N-04）：顶栏搜索框一次查本人可见的交付件、证据和知识条目，只读。

- GET /api/search?q=：按标题、编号（交付件另含项目代号）不分大小写包含匹配，每类最多 5 条；
- 交付件、证据只查本人是成员的真实项目（非成员项目一条不出，红线 6）；证据不含已删除的，不返回正文；
- 知识条目只查已发布、未下线的现行版本标题和编号，逐条过 review.can_view（受限条目按可见角色）。
项目与页面仍由前端按 GET /api/projects 和左栏页匹配，这里不重复。
"""
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import require_business
from ..kb import review as rv
from ..models import Deliverable, Evidence, KbItem, KbVersion, Project, ProjectMember, User
from ..project import practice

router = APIRouter(prefix="/api/search", tags=["search"], dependencies=[Depends(require_business)])
LIMIT = 5


def _like(q: str) -> str:
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


@router.get("")
def search(q: str = Query("", max_length=100), db: Session = Depends(get_db),
           user: User = Depends(current_user)) -> dict[str, list[dict[str, Any]]]:
    q = q.strip()
    out: dict[str, list[dict[str, Any]]] = {"deliverables": [], "evidences": [], "kb_items": []}
    if not q:
        return out
    pat = _like(q)
    mine = select(ProjectMember.project_id).where(ProjectMember.user_id == user.id)
    rows = db.execute(
        select(Project.code, Deliverable.code, Deliverable.title).join(Deliverable, Deliverable.project_id == Project.id)
        .where(Project.id.in_(mine), practice.real(),
               or_(Deliverable.title.ilike(pat, escape="\\"), Deliverable.code.ilike(pat, escape="\\"),
                   Project.code.ilike(pat, escape="\\")))
        .order_by(Project.code, Deliverable.code).limit(LIMIT)).all()
    out["deliverables"] = [{"project": p, "code": c, "title": t} for p, c, t in rows]
    rows = db.execute(
        select(Project.code, Evidence.code, Evidence.kind, Evidence.title).join(Evidence, Evidence.project_id == Project.id)
        .where(Project.id.in_(mine), practice.real(), Evidence.deleted_at.is_(None),
               or_(Evidence.title.ilike(pat, escape="\\"), Evidence.code.ilike(pat, escape="\\")))
        .order_by(Project.code, Evidence.code).limit(LIMIT)).all()
    out["evidences"] = [{"project": p, "code": c, "kind": k, "title": t} for p, c, k, t in rows]
    # 知识区可能分库：不与项目表联查；先按现行版本标题或编号取候选，再逐条判可见
    items = db.execute(
        select(KbItem, KbVersion.title).join(KbVersion, KbVersion.id == KbItem.current_version_id)
        .where(KbItem.retired.is_(False),
               or_(KbVersion.title.ilike(pat, escape="\\"), KbItem.doc_id.ilike(pat, escape="\\")))
        .order_by(KbItem.doc_id).limit(LIMIT * 4)).all()
    out["kb_items"] = [{"doc_id": i.doc_id, "title": t} for i, t in items if rv.can_view(db, user, i)][:LIMIT]
    return out
