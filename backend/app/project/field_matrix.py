"""六期 A167：项目主数据按字段可改矩阵（设计基线 54-v4 交付设置 › 团队与转交“项目主数据 · 按字段可改”）。

三种方式：
- edit    可直接改（项目经理），改动留痕；
- change  立项后只读，只能经变更登记册改（升严格保护另需客户书面同意）；
- locked  只读，只能追加更正（签回、已外发、原件、已开的会）。

后端按字段校验：PATCH /api/projects/{code} 只收 edit 字段；change / locked 字段一律 409 并指向变更登记册，
审计只记字段名，不记取值。已开会议的追加更正在 meetings.correct()（POST .../meetings/{mid}/corrections）；
客户关键人在 key_persons.py（/api/projects/{code}/key-persons，迁移 0091）。
"""
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.permissions import PROJECT_MANAGER, membership
from ..models import Meeting, Project, User
from ..services import guard
from . import key_persons as kp
from . import meetings as mt

EDIT, CHANGE, LOCKED = "edit", "change", "locked"
MODE_NAMES = {EDIT: "可直接改", CHANGE: "立项后只读 · 经变更登记改", LOCKED: "只读 · 只能追加更正"}
TIER_NAMES = {"standard": "标准保护", "strict": "严格保护"}
MAX_MILESTONE = 128


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    mode: str
    rule: str


FIELDS: tuple[Field, ...] = (
    Field("members", "团队成员", EDIT, "可增减，在本页“项目成员”调整；移出的人未完成的任务转给项目经理"),
    Field("key_persons", "客户关键人", EDIT, "可新增，联系方式和角色可改；已出现在签回文件里的人不能删、不能改名，"
          "只能标离任 / 换人；授权书签字人只能经变更登记改"),
    Field("next_milestone", "下一里程碑", EDIT, "项目经理可直接改，改动留痕"),
    Field("code", "项目代号", CHANGE, "立项后只读，只能经变更登记改"),
    Field("client", "客户名", CHANGE, "立项后只读，只能经变更登记改"),
    Field("contract", "合同金额与付款节点", CHANGE, "立项后只读，只能经变更登记改"),
    Field("tier", "档位", CHANGE, "立项后只读，只能经变更登记改；升严格保护另需客户书面同意"),
    Field("scope", "范围与交付件清单", CHANGE, "立项后只读，只能经变更登记改"),
    Field("meetings", "日程与会议", EDIT, "未开的会可改；已开的会只读，纪要只能追加更正"),
    Field("signed", "签回文件、已外发记录、原件", LOCKED, "只读，只能追加更正"),
)
BY_KEY = {f.key: f for f in FIELDS}
# PATCH 能直接写的字段（项目表上的列）；其余 edit 字段在各自的页面维护
PATCHABLE = {"next_milestone"}


class FieldError(Exception):
    def __init__(self, status: int, detail: object) -> None:
        super().__init__(str(detail))
        self.status, self.detail = status, detail


def _is_manager(db: Session, p: Project, user: User) -> bool:
    m = membership(db, p.id, user.id)
    return m is not None and m.project_role == PROJECT_MANAGER


def _current(db: Session, p: Project) -> dict[str, str]:
    rows: dict[str, int] = {s: n for s, n in db.execute(select(Meeting.status, func.count()).where(Meeting.project_id == p.id,
                                                                      Meeting.kind != mt.D3_KIND)
                           .group_by(Meeting.status))}
    return {
        "code": p.code, "client": p.code, "tier": TIER_NAMES.get(p.tier, p.tier),
        "scope": f"{p.service} · 交付件 {len(p.deliverables)} 项", "contract": "见合同与变更登记册",
        "next_milestone": p.next_milestone or "—",
        "meetings": f"未开 {rows.get('open', 0)} · 已开 {rows.get('confirmed', 0)}",
        "members": "见下方项目成员", "key_persons": kp.summary(db, p), "signed": "见交付件与外发登记",
    }


def matrix(db: Session, p: Project, user: User) -> dict:
    manager = _is_manager(db, p, user)
    cur = _current(db, p)
    return {"manager": manager, "fields": [
        {"key": f.key, "label": f.label, "mode": f.mode, "mode_name": MODE_NAMES[f.mode], "rule": f.rule,
         "current": cur.get(f.key, ""), "can_edit": manager and f.key in PATCHABLE}
        for f in FIELDS]}


def update(db: Session, p: Project, user: User, changes: dict[str, object]) -> Project:
    unknown = sorted(k for k in changes if k not in BY_KEY)
    if unknown:
        raise FieldError(422, "没有这些字段：" + "、".join(unknown))
    frozen = [BY_KEY[k] for k in changes if BY_KEY[k].mode != EDIT]
    if frozen:
        audit.record(db, actor=user.username, action="project.field_edit", result="blocked", project_code=p.code,
                     reason="via_change", fields=[f.key for f in frozen])
        raise FieldError(409, "、".join(f.label for f in frozen) + "立项后只读，只能经变更登记改（变更登记册）")
    elsewhere = [BY_KEY[k] for k in changes if k not in PATCHABLE]
    if elsewhere:
        raise FieldError(422, "、".join(f.label for f in elsewhere) + "在各自的页面维护：" + elsewhere[0].rule)
    if not _is_manager(db, p, user):
        audit.record(db, actor=user.username, action="project.field_edit", result="blocked", project_code=p.code,
                     reason="not_manager", fields=sorted(changes))
        raise FieldError(403, "只有本项目的项目经理能改项目主数据")
    value = changes.get("next_milestone")
    if not isinstance(value, str) or len(value.strip()) > MAX_MILESTONE:
        raise FieldError(422, f"下一里程碑要填文字，不超过 {MAX_MILESTONE} 字")
    if guard.check(value).blocked:
        audit.record(db, actor=user.username, action="project.field_edit", result="blocked", project_code=p.code,
                     reason="guard", fields=sorted(changes))
        raise FieldError(422, "命中机密级检测，没有保存（勿填口令、密钥、IP 规划、个人信息样本）")
    p.next_milestone = value.strip()
    db.commit()
    audit.record(db, actor=user.username, action="project.field_edit", result="allowed", project_code=p.code,
                 fields=sorted(changes), length=len(p.next_milestone))
    return p
