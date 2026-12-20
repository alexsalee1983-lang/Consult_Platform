"""六期 #1780（总成 v3.5 附录 F.4）：条目级版本历史与 409 冲突差异（速记、调研要点）。

1. 每类条目登记可编辑字段（FIELDS，键 → 中文名）；改前 before() 给没有历史的老条目补一版基线，改后 after() 记新一版
   （version = 改后的 rev，谁、何时、来源、字段快照）。
2. 写请求带所读 rev，不一致 conflict() 抛 409：差异 = 所读版本与当前的字段差、最后改的人与时间（与前端冲突条对齐）。
3. history() 给行抽屉“历史”：版本号、谁、何时、来源（人 / Agent / 导入 / 会议 / 事实确认表）、与上一版的差异。
4. “恢复到此版”由各模块按快照写回并 after(note="恢复到第 N 版")：新建一版，不改历史。
快照是项目区内容，只回给项目成员，不进审计（红线 4）；删除项目时一并删除。
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..core.errors import EditConflict
from ..models import EditVersion

SOURCES = {"user": "人", "agent": "Agent", "import": "导入", "meeting": "会议", "facts": "事实确认表"}
FIELDS: dict[str, dict[str, str]] = {
    "note": {"checkpoint": "挂点", "value": "速记文字"},
    "point": {"statement": "陈述", "status": "状态", "evidence_state": "取证状态"},
}


def snapshot(obj_type: str, obj: Any) -> dict[str, Any]:
    return {k: getattr(obj, k) for k in FIELDS[obj_type]}


def _rows(db: Session, obj_type: str, obj_id: int) -> list[EditVersion]:
    return list(db.scalars(select(EditVersion).where(EditVersion.obj_type == obj_type, EditVersion.obj_id == obj_id)
                           .order_by(EditVersion.version)))


def _add(db: Session, project_id: int, obj_type: str, obj: Any, actor: str, source: str, note: str = "") -> None:
    db.add(EditVersion(project_id=project_id, obj_type=obj_type, obj_id=obj.id, version=obj.rev or 0,
                       source=source if source in SOURCES else "user", actor=(actor or "")[:64],
                       data=snapshot(obj_type, obj), note=note[:64]))


def before(db: Session, project_id: int, obj_type: str, obj: Any, actor: str = "", source: str = "user") -> None:
    """改前调用：老条目（本表上线前建的）没有任何历史时，按当前值补一版基线，之后差异与恢复才有据。"""
    if obj.id is not None and not db.scalar(select(EditVersion.id).where(
            EditVersion.obj_type == obj_type, EditVersion.obj_id == obj.id).limit(1)):
        _add(db, project_id, obj_type, obj, actor, source)


def after(db: Session, project_id: int, obj_type: str, obj: Any, actor: str, source: str = "user",
          note: str = "") -> None:
    """改后（rev 已加 1、提交前）调用：记新一版；同一版号已记过（同事务重复调用）不重复记。"""
    db.flush()
    if not db.scalar(select(EditVersion.id).where(EditVersion.obj_type == obj_type, EditVersion.obj_id == obj.id,
                                                  EditVersion.version == (obj.rev or 0))):
        _add(db, project_id, obj_type, obj, actor, source, note)


def _changed(obj_type: str, a: dict[str, Any], b: dict[str, Any]) -> list[str]:
    return [label for k, label in FIELDS[obj_type].items() if a.get(k) != b.get(k)]


def check(db: Session, what: str, obj_type: str, obj: Any, base: int | None) -> None:
    """base 为 None 不校验（兼容旧调用）；与当前 rev 不一致抛 409，差异带字段、谁、何时。"""
    if base is None or base == (obj.rev or 0):
        return
    rows = _rows(db, obj_type, obj.id)
    later = [r for r in rows if r.version > base]
    last = later[-1] if later else (rows[-1] if rows else None)
    seen = next((r for r in reversed(rows) if r.version <= base), None)
    fields = _changed(obj_type, seen.data, snapshot(obj_type, obj)) if seen is not None else []
    raise EditConflict(what, obj.rev or 0, base, by=last.actor if last else "",
                       at=last.created_at.isoformat() if last and last.created_at else "", fields=fields)


def history(db: Session, obj_type: str, obj_id: int) -> list[dict[str, Any]]:
    """新的在前；每版带与上一版的差异（字段、改前、改后）。"""
    out: list[dict[str, Any]] = []
    prev: dict[str, Any] = {}
    for r in _rows(db, obj_type, obj_id):
        changes = [{"field": k, "label": label, "before": prev.get(k), "after": r.data.get(k)}
                   for k, label in FIELDS[obj_type].items() if prev and prev.get(k) != r.data.get(k)]
        out.append({"version": r.version, "by": r.actor, "at": r.created_at.isoformat() if r.created_at else None,
                    "source": r.source, "source_name": SOURCES.get(r.source, ""), "note": r.note, "data": r.data,
                    "changes": changes, "first": not prev})
        prev = r.data
    return out[::-1]


def version_data(db: Session, obj_type: str, obj_id: int, version: int) -> dict[str, Any] | None:
    r = db.scalar(select(EditVersion).where(EditVersion.obj_type == obj_type, EditVersion.obj_id == obj_id,
                                            EditVersion.version == version))
    return dict(r.data) if r is not None else None


def delete_for_project(db: Session, project_id: int) -> int:
    return db.execute(delete(EditVersion).where(EditVersion.project_id == project_id)).rowcount or 0
