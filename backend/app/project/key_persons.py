"""六期 A167：客户关键人（54-v4 设置 › 团队与转交；驾驶舱 ⑥ 只读并链过来）。

- 项目经理可新增，联系方式、角色可改，改动 version+1 留痕；成员只读，非成员 404；
- 已出现在签回文件里的人（signed，只能置真）不能删、不能改名，只能标离任 / 换人；
- 授权书签字人（signer）姓名、签字人身份只能经变更登记改，不在这里删、改名或标离任；
- 离任的人只读。审计只记操作和编号，不记姓名、联系方式。
"""
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..core.permissions import PROJECT_MANAGER, membership
from ..models import Project, ProjectKeyPerson, User
from ..services import guard

ACTIVE, LEFT = "active", "left"
MAX_LEN = 64
TEXT_FIELDS = ("name", "role", "contact", "attitude", "last_contact")   # 后两列 #1353：态度 / 关注、上次接触
VIA_CHANGE = "授权书签字人只能经变更登记改（变更登记册）"
SIGNED_RULE = "已出现在签回文件里，不能删、不能改名，只能标离任 / 换人"


class KeyPersonError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


def _audit(db: Session, p: Project, user: User, op: str, result: str, **kw: object) -> None:
    audit.record(db, actor=user.username, action="project.key_person", result=result, project_code=p.code, op=op, **kw)


def _manager(db: Session, p: Project, user: User, op: str) -> None:
    m = membership(db, p.id, user.id)
    if m is None or m.project_role != PROJECT_MANAGER:
        _audit(db, p, user, op, "blocked", reason="not_manager")
        raise KeyPersonError(403, "只有本项目的项目经理能维护客户关键人")


def _text(db: Session, p: Project, user: User, op: str, values: dict[str, object]) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in values.items():
        if not isinstance(v, str) or len(v.strip()) > MAX_LEN:
            raise KeyPersonError(422, f"姓名、角色、联系方式、态度 / 关注、上次接触要填文字，不超过 {MAX_LEN} 字")
        out[k] = v.strip()
    if "name" in out and not out["name"]:
        raise KeyPersonError(422, "姓名不能为空（可用占位符）")
    if out and guard.check(" ".join(out.values())).blocked:
        _audit(db, p, user, op, "blocked", reason="guard")
        raise KeyPersonError(422, "命中机密级检测，没有保存（勿填口令、密钥、IP 规划、个人信息样本）")
    return out


def _get(db: Session, p: Project, kid: int) -> ProjectKeyPerson:
    k = db.get(ProjectKeyPerson, kid)
    if k is None or k.project_id != p.id:
        raise KeyPersonError(404, "没有这位关键人")
    return k


def out(k: ProjectKeyPerson) -> dict:
    active = k.status == ACTIVE
    if not active:
        rule = "已离任，只读"
    elif k.signer:
        rule = "联系方式、角色可改；姓名" + VIA_CHANGE
    elif k.signed:
        rule = "联系方式、角色可改；" + SIGNED_RULE
    else:
        rule = "全部可改，可删除"
    return {"id": k.id, "name": k.name, "role": k.role, "contact": k.contact,
            "attitude": k.attitude, "last_contact": k.last_contact, "signed": k.signed,
            "signer": k.signer, "status": k.status, "status_name": "在任" if active else "离任",
            "replaced_by": k.replaced_by, "version": k.version, "rule": rule,
            "can_edit": active, "can_rename": active and not (k.signed or k.signer),
            "can_delete": active and not (k.signed or k.signer), "can_leave": active and not k.signer}


def listing(db: Session, p: Project, user: User) -> dict:
    m = membership(db, p.id, user.id)
    rows = db.scalars(select(ProjectKeyPerson).where(ProjectKeyPerson.project_id == p.id)
                      .order_by(ProjectKeyPerson.status, ProjectKeyPerson.id)).all()
    return {"manager": m is not None and m.project_role == PROJECT_MANAGER, "persons": [out(k) for k in rows]}


def summary(db: Session, p: Project) -> str:
    n = dict(db.execute(select(ProjectKeyPerson.status, func.count()).where(ProjectKeyPerson.project_id == p.id)
                        .group_by(ProjectKeyPerson.status)).all())
    return f"在任 {n.get(ACTIVE, 0)} · 离任 {n.get(LEFT, 0)}"


def _new(db: Session, p: Project, user: User, body: dict[str, object], op: str) -> ProjectKeyPerson:
    vals = _text(db, p, user, op, {k: body.get(k, "") for k in TEXT_FIELDS})
    k = ProjectKeyPerson(project_id=p.id, **vals,
                         signed=body.get("signed") is True, signer=body.get("signer") is True,
                         status=ACTIVE, version=1, created_by=user.username, updated_at=utcnow())
    db.add(k)
    db.flush()
    return k


def add(db: Session, p: Project, user: User, body: dict[str, object]) -> ProjectKeyPerson:
    _manager(db, p, user, "add")
    k = _new(db, p, user, body, "add")
    db.commit()
    _audit(db, p, user, "add", "allowed", person=k.id)
    return k


def edit(db: Session, p: Project, user: User, kid: int, changes: dict[str, object]) -> ProjectKeyPerson:
    k = _get(db, p, kid)
    _manager(db, p, user, "edit")
    unknown = sorted(set(changes) - {*TEXT_FIELDS, "signed", "signer"})
    if unknown or not changes:
        raise KeyPersonError(422, "能改的是姓名、角色、联系方式、态度 / 关注、上次接触和“已在签回文件”标记")
    if k.status != ACTIVE:
        raise KeyPersonError(409, "已离任，只读")
    if "signer" in changes and changes["signer"] is not k.signer:
        _audit(db, p, user, "edit", "blocked", person=k.id, reason="via_change")
        raise KeyPersonError(409, VIA_CHANGE)
    if "signed" in changes and changes["signed"] is not True and k.signed:
        raise KeyPersonError(409, "签回过的标记不能撤销")
    if "name" in changes and changes["name"] != k.name and (k.signed or k.signer):
        _audit(db, p, user, "edit", "blocked", person=k.id, reason="via_change" if k.signer else "signed")
        raise KeyPersonError(409, ("姓名" + VIA_CHANGE) if k.signer else SIGNED_RULE)
    vals = _text(db, p, user, "edit", {f: changes[f] for f in TEXT_FIELDS if f in changes})
    for f, v in vals.items():
        setattr(k, f, v)
    if changes.get("signed") is True:
        k.signed = True
    k.version += 1
    k.updated_at = utcnow()
    db.commit()
    _audit(db, p, user, "edit", "allowed", person=k.id, fields=sorted(changes), version=k.version)
    return k


def remove(db: Session, p: Project, user: User, kid: int) -> None:
    k = _get(db, p, kid)
    _manager(db, p, user, "delete")
    if k.signer or k.signed:
        _audit(db, p, user, "delete", "blocked", person=k.id, reason="via_change" if k.signer else "signed")
        raise KeyPersonError(409, VIA_CHANGE if k.signer else SIGNED_RULE)
    if k.status != ACTIVE:
        raise KeyPersonError(409, "已离任，只读")
    db.delete(k)
    db.commit()
    _audit(db, p, user, "delete", "allowed", person=kid)


def leave(db: Session, p: Project, user: User, kid: int, body: dict[str, object]) -> ProjectKeyPerson:
    """标离任；带 replacement 时同时新增接任的人（换人），原人 replaced_by 指向新人。"""
    k = _get(db, p, kid)
    _manager(db, p, user, "leave")
    if k.status != ACTIVE:
        raise KeyPersonError(409, "已离任，只读")
    if k.signer:
        _audit(db, p, user, "leave", "blocked", person=k.id, reason="via_change")
        raise KeyPersonError(409, VIA_CHANGE)
    rep = body.get("replacement")
    if rep is not None and not isinstance(rep, dict):
        raise KeyPersonError(422, "接任的人要填姓名、角色、联系方式")
    if rep:
        new = _new(db, p, user, {"role": k.role} | {f: rep[f] for f in TEXT_FIELDS if f in rep}, "leave")
        k.replaced_by = new.id
    k.status = LEFT
    k.version += 1
    k.updated_at = utcnow()
    db.commit()
    _audit(db, p, user, "leave", "allowed", person=k.id, replaced_by=k.replaced_by)
    return k


def delete_for_project(db: Session, project_id: int) -> int:
    return db.execute(delete(ProjectKeyPerson).where(ProjectKeyPerson.project_id == project_id)).rowcount or 0
