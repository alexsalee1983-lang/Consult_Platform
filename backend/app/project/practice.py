"""六期 #1251 练习项目（54-v4 PRACTICE；docs/项目交付整体框架.md 十七节第 16 项）。

- 每人一份虚拟 BANK-A 副本，代号 PRACTICE-<用户编号>，本人是项目经理；只用虚拟客户，不接触真实数据。
- 不加表、不要迁移：按代号前缀 PRACTICE- 识别（立项时保留这个前缀，见 configs.create）。
- 预置到“中期汇报前”：分析阶段第 7 / 12 周，D1、D2 已签署，D3 待审，D4 撰写中，三张待确认卡（与 seed.py 的 BANK-A 同一口径）。
- 重置：沿用资料删除的 purge 清空项目区，旧项目改名留痕（deleted_at，代号不复用），再建一份新的。
- 不计入组合（项目总览、团队负载）、人日、指标；不回流知识中心（flowback_allowed=False）；不出现在“我的项目”卡片列表，
  只在列表底部的练习项目块里进入。
- 8 步引导：步骤名和跳转的项目页由 STEPS 给出，完成勾选只存在浏览器本地（不写库）。
"""
from __future__ import annotations

from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..models import Confirmation, Project, User
from ..services import jobs
from . import configs, deletion

PREFIX = "PRACTICE-"
PRODUCT = "SOC"
LABEL = "练习项目 · BANK-A（虚拟客户副本）"
PRESET = "中期汇报前"
# [序号, 名称, 项目内页面（"" = 驾驶舱）]
STEPS = [
    (1, "看主页", ""),
    (2, "改访谈提纲", "n2-prep"),
    (3, "导入现场观察表", "n2-run"),
    (4, "定案访谈后待确认", "n2-back"),
    (5, "合并客户批注", "n3-report"),
    (6, "处理一次关口迟签", "exc"),
    (7, "导出看自动检查", "n3-report"),
    (8, "写复盘", "n5-close"),
]
_STATUS = ["signed", "signed", "review", "drafting"]
_CARDS = [
    ("方案取舍", "一期人力模型选哪一种？", "方案设计 Agent"),
    ("来源冲突", "一级事件响应时限不一致", "依据与差距分析 Agent"),
    ("证据不足", "缺少近 3 个月的值班记录", "质量评审 Agent"),
]


class PracticeError(Exception):
    def __init__(self, status: int, msg: str) -> None:
        super().__init__(msg)
        self.status = status


def is_practice(code: str) -> bool:
    return (code or "").upper().startswith(PREFIX)


def real() -> ColumnElement[bool]:
    """查询条件：不是练习项目（组合、团队负载、指标都要带上）。"""
    return Project.code.not_like(f"{PREFIX}%")


def real_ids(db: Session) -> list[int]:
    return list(db.scalars(select(Project.id).where(real())))


def code_of(user: User) -> str:
    return f"{PREFIX}{user.id}"


def current(db: Session, user: User) -> Project | None:
    return db.scalar(select(Project).where(Project.code == code_of(user), Project.deleted_at.is_(None)))


def state(db: Session, user: User) -> dict:
    p = current(db, user)
    return {"code": p.code if p else None, "label": LABEL, "preset": PRESET,
            "steps": [{"n": n, "name": name, "page": page} for n, name, page in STEPS]}


def _create(db: Session, user: User) -> Project:
    try:
        p = configs.create(db, actor=user.username, code=code_of(user), tier="standard", manager=user, product=PRODUCT,
                           industry="城商行", weeks=12, practice=True)
    except configs.CreateError as e:
        raise PracticeError(e.status, str(e)) from None
    p.flowback_allowed = False                     # 练习数据不回流知识中心
    p.phase, p.week, p.posture_score, p.next_milestone = 2, 7, 68, "中期汇报（练习）"
    for d in sorted(p.deliverables, key=lambda x: int(x.code[1:]) if x.code[1:].isdigit() else 99):
        n = int(d.code[1:]) if d.code[1:].isdigit() else 0
        if 1 <= n <= len(_STATUS):
            d.status = _STATUS[n - 1]
    p.confirmations = [Confirmation(kind=k, title=t, agent=a) for k, t, a in _CARDS]
    db.commit()
    return p


def reset(db: Session, user: User) -> Project:
    """没有就建；有就清空重建，回到“中期汇报前”。"""
    old = current(db, user)
    if old is not None:
        try:
            deletion.purge(db, old)
        except jobs.JobError as e:
            db.rollback()
            raise PracticeError(409, f"练习项目重置失败：{e}") from None
        old.code = f"{PREFIX}{user.id}~{old.id}~{utcnow():%Y%m%d%H%M%S}"[:32]   # 改名留痕，带旧编号防同秒重置撞号
        old.deleted_at = utcnow()
        db.commit()
    p = _create(db, user)
    audit.record(db, actor=user.username, action="project.practice_reset", result="allowed", project_code=p.code,
                 reset=old is not None)
    return p
