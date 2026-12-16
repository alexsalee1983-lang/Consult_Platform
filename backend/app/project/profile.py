"""五期 A56：项目画像与“只有你知道的”。

- 字段由产品配置 inputs.ask 声明（与 C21 产品输入同一节）：字段、提示、是否必填、是否进项目画像、写进哪个交付件哪一章。
- profile=true 的是项目画像（编制上限、预算区间与周期、现有工具、已立项项目、汇报对象与关注点、回避话题等），
  立项页与 D1 页一次收齐；D5、D7、D8 页上同一项自动带入已填的值，只有缺必填项才在“现在要你做”里出一行。
- 其余项（如 IRE D4 事件时间线中只有顾问知道的部分）只在对应交付件页上问。
- 起草这些交付件时（runs）把已填的值作为数据块带给 Agent；值改了，用到该项、已有正文、未签署的章标“需更新”。
- 值过机密级检测才保存（红线 3）；审计只记字段名与长度，不记值（红线 4）；删除项目时一并删除（deletion）。
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..agents.knowledge import product_code
from ..core import audit
from ..core.db import utcnow
from ..models import Project, ProjectProfileValue, User
from ..products import config as product_config
from ..services import guard, injection
from ..core.errors import ServiceError

MAX_VALUE = 2000
STALE = "项目画像有变化：请按新值改写本章"


class ProfileError(ServiceError):
    pass


def asks(project: Project) -> tuple[product_config.Ask, ...]:
    try:
        return product_config.product(product_code(project.service)).asks
    except product_config.CatalogError:
        return ()


def _for(project: Project, dcode: str | None) -> list[product_config.Ask]:
    """立项页（dcode 为空）只问项目画像；D1 页问项目画像和写进 D1 的项；其余交付件只问写进它的项。"""
    items = asks(project)
    if not dcode:
        return [a for a in items if a.profile]
    if dcode == "D1":
        return [a for a in items if a.profile or any(d == "D1" for d, _ in a.to)]
    return [a for a in items if any(d == dcode for d, _ in a.to)]


def values(db: Session, project: Project) -> dict[str, ProjectProfileValue]:
    rows = db.scalars(select(ProjectProfileValue).where(ProjectProfileValue.project_id == project.id))
    return {r.key: r for r in rows}


def view(db: Session, project: Project, dcode: str | None = None) -> dict[str, Any]:
    vals = values(db, project)
    fields = []
    for a in _for(project, dcode):
        v = vals.get(a.key)
        fields.append({"key": a.key, "label": a.label, "hint": a.hint, "required": a.required, "profile": a.profile,
                       "section": next((s for d, s in a.to if d == dcode), ""),
                       "deliverables": [d for d, _ in a.to], "value": v.value if v else "",
                       "updated_at": v.updated_at if v else None})
    missing = [f["key"] for f in fields if f["required"] and not f["value"]]
    return {"fields": fields, "missing": missing}


def _stale(db: Session, project: Project, changed: list[product_config.Ask]) -> None:
    from . import deliverables
    for a in changed:
        for dcode, sec in a.to:
            d = deliverables.get_deliverable(db, project, dcode)
            if d is None or d.status == "signed":
                continue
            for s in d.sections:
                if s.current_version and (not sec or s.title == sec):
                    s.stale_reason, s.stale_at = STALE, utcnow()


def save(db: Session, user: User, project: Project, new: dict[str, str]) -> dict[str, Any]:
    known = {a.key: a for a in asks(project)}
    unknown = sorted(set(new) - set(known))
    if unknown:
        raise ProfileError(422, f"产品配置里没有这些字段：{'、'.join(unknown)}")
    clean = {k: (v or "").strip() for k, v in new.items()}
    if any(len(v) > MAX_VALUE for v in clean.values()):
        raise ProfileError(422, f"每项不超过 {MAX_VALUE} 字")
    result = guard.check("\n".join(v for v in clean.values() if v))
    if result.blocked:
        audit.record(db, actor=user.username, action="profile.save", result="blocked", project_code=project.code,
                     reason="guard", categories=sorted({f.kind for f in result.findings}))
        db.commit()
        raise ProfileError(422, {"blocked": True, "summary": f"{result.summary()}，没有保存",
                                 "findings": [{"kind": f.kind, "label": f.label, "excerpt": f.excerpt}
                                              for f in result.findings[:10]]})
    vals = values(db, project)
    changed = []
    for k, v in clean.items():
        row = vals.get(k)
        if (row.value if row else "") == v:
            continue
        if row is None:
            db.add(ProjectProfileValue(project_id=project.id, key=k, value=v, updated_by=user.username))
        else:
            row.value, row.updated_by, row.updated_at = v, user.username, utcnow()
        changed.append(known[k])
    if changed:
        db.flush()
        _stale(db, project, changed)
        from . import facts   # 六期 工序 v2：画像与全景双写
        facts.from_profile(db, user, project, {a.key: clean[a.key] for a in changed})
        audit.record(db, actor=user.username, action="profile.save", result="allowed", project_code=project.code,
                     keys=[a.key for a in changed], lengths=[len(clean[a.key]) for a in changed])
    db.commit()
    return {"changed": [a.key for a in changed]}


def prompt_block(db: Session, project: Project, dcode: str | None) -> str:
    """交给起草 Agent 的“只有你知道的”：按原样采用，不编造、不改数字；没填的项不出现。"""
    if not dcode:
        return ""
    vals = values(db, project)
    lines = []
    for a in asks(project):
        sec = next((s for d, s in a.to if d == dcode), None)
        v = vals.get(a.key)
        if sec is None or v is None or not v.value:
            continue
        lines.append(f"- {a.label}（写进{'“' + sec + '”' if sec else '相关章节'}）：{v.value}")
    if not lines:
        return ""
    return ("# 只有你知道的（项目经理 / 顾问提供，必须采用；数字与名称照写，不得编造或改动）\n"
            + injection.as_data("项目画像", "\n".join(lines)))


def delete_for_project(db: Session, project_id: int) -> int:
    return db.execute(delete(ProjectProfileValue).where(ProjectProfileValue.project_id == project_id)).rowcount or 0
