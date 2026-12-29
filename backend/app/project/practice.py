"""六期 #1251 练习项目（54-v4 PRACTICE；docs/项目交付整体框架.md 十七节第 16 项）。

- 每人一份虚拟 BANK-A 副本，代号 PRACTICE-<用户编号>，本人是项目经理；只用虚拟客户，不接触真实数据。
- 不加表、不要迁移：按代号前缀 PRACTICE- 识别（立项时保留这个前缀，见 configs.create）。
- 预置到“中期汇报前”：分析阶段第 7 / 12 周，D1、D2 已签署，D3 待审，D4 已签署待客户确认（issue 1282 迟签样例），三张待确认卡（与 seed.py 的 BANK-A 同一口径）。
- 重置：沿用资料删除的 purge 清空项目区，旧项目改名留痕（deleted_at，代号不复用），再建一份新的。
- 不计入组合（项目总览、团队负载）、人日、指标；不回流知识中心（flowback_allowed=False）；不出现在“我的项目”卡片列表，
  只在列表底部的练习项目块里进入。
- 8 步引导：步骤名和跳转的项目页由 STEPS 给出，完成勾选只存在浏览器本地（不写库）。
- issue 1282 每步的样例（_samples，全部复用各模块已有的建数函数，不加表；重置时随 purge 一并清掉）：
  ② 访谈日程草稿（interview_plan.schedule_for + save）；③ 两条现场观察表记录（evidence.add_note）；
  ④ 访谈后待确认：一题两角色说法矛盾、一题单方说法（survey.build_pack + import_results；题库里没有本产品题目时跳过）；
  ⑤ D4 正文与两条客户批注（deliverables.write_section + confirmations.create_feedback）；
  ⑥ D4 已签署待客户确认，约定签回日已过 7 天（GateSignoff.due，迟签 +7 天）；
  ⑦ D4 正文带一处内部批注标记，导出前自动检查“去标识”命中提示。
"""
from __future__ import annotations

from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import Session

from datetime import timedelta

from ..core import clock
from ..core import audit
from ..core.db import utcnow
from ..models import Confirmation, GateSignoff, Project, User
from ..services import jobs
from . import configs, confirmations, deletion, deliverables, evidence, interview_plan, survey

PREFIX = "PRACTICE-"
PRODUCT = "SOC"
LABEL = "练习项目 · BANK-A（虚拟客户副本）"
PRESET = "中期汇报前"
# [序号, 名称, 项目内页面（"" = 驾驶舱）]
STEPS = [
    (1, "看主页", ""),
    (2, "改访谈提纲", "n2-prep"),
    (3, "导入现场观察表", "n2-run"),
    (4, "定案访谈后待确认", "n2-run?tab=collect"),   # A237：回收是现场调研的页签
    (5, "合并客户批注", "n3-report"),
    (6, "处理一次关口迟签", "exc"),
    (7, "导出看自动检查", "n3-report"),
    (8, "写复盘", "n5-close"),
]
_STATUS = ["signed", "signed", "review", "drafting"]
_CARDS = [
    ("方案取舍", "一期人力模型选哪一种？", "方案与制度设计 Agent"),
    ("来源冲突", "一级事件响应时限不一致", "依据与差距分析 Agent"),
    ("证据不足", "缺少近 3 个月的值班记录", "质量评审 Agent"),
]
LATE_DAYS = 7
# 以下样例全部是虚拟内容（BANK-A 练习副本），不含任何真实客户信息
_OBSERVATIONS = [
    ("练习样例 · 现场观察表 · 值班交接", "观察对象：监控值班席位（虚拟）。\n观察结果：交接班有纸质记录，"
     "未记录未闭环告警数量；抽看 3 个班次，1 个班次缺交接人签字。\n初判：部分符合。"),
    ("练习样例 · 现场观察表 · 告警分级", "观察对象：安全运营平台告警看板（虚拟）。\n观察结果：告警按三级展示，"
     "一级告警无计时提示；现场未见分级标准文件。\n初判：不符合。"),
]
_D4 = [
    ("现状概述", "本章概述 BANK-A（虚拟客户）安全运营现状：已建监控值班，告警分级与交接记录仍不完整。"
     "【内部批注：导出前删掉这句，待项目经理核对口径】"),
    ("差距分析", "告警分级：有三级划分但缺书面标准，一级告警无响应时限要求，属差距项。\n\n"
     "值班交接：交接记录不完整，未闭环告警未纳入交接。"),
    ("整改建议", "建议先补齐告警分级标准与一级告警响应时限，再把未闭环告警纳入交接记录。"),
]
_D4_FEEDBACK = [
    (2, "第 2 章“一级告警无响应时限要求”，我行有内部通知规定 30 分钟，请补充说明来源后再定稿。"),
    (None, "全文建议把“差距项”改称“改进项”，便于向行内领导汇报。"),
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
    _samples(db, user, p)
    return p


def _samples(db: Session, user: User, p: Project) -> None:
    """issue 1282：8 步各预置一份样例，见模块说明。"""
    today = clock.today()
    roles = [r["role"] for r in interview_plan._persona_rows(p)][:4] or ["安全运营负责人", "值班分析员"]
    people = [{"name": f"受访人{i + 1}（虚拟）", "role": r} for i, r in enumerate(roles)]
    plan = interview_plan.schedule_for(p, {"people": people, "window": {
        "start": (today - timedelta(days=21)).isoformat(), "end": (today - timedelta(days=14)).isoformat()}})
    if plan["sessions"]:
        interview_plan.save(db, user, p, plan["sessions"], plan["sessions"])
    for title, content in _OBSERVATIONS:
        evidence.add_note(db, user, p, "observation", title, content, occurred_on=today - timedelta(days=16))
    _survey(db, user, p)
    d4 = deliverables.require_deliverable(db, p, "D4")
    deliverables.set_outline(db, user, p, d4, [t for t, _ in _D4])
    for seq, (_, body) in enumerate(_D4, start=1):
        deliverables.write_section(db, user, p, d4, seq, body, note="练习样例")
    confirmations.create_feedback(db, user, p, d4, _D4_FEEDBACK)
    d4.status = "signed"
    db.add(GateSignoff(project_id=p.id, deliverable_code="D4", due=today - timedelta(days=LATE_DAYS),
                       updated_by=user.username))
    db.commit()


def _survey(db: Session, user: User, p: Project) -> None:
    """一题两个受访角色说法不同（矛盾定案），一题只有一方说法（低置信确认）。"""
    try:
        pack = survey.build_pack(db, user, p)
    except survey.SurveyError:          # 题库里没有本产品的封闭题
        return
    closed = [q for q in pack.get("questions", []) if q.get("kind") == "closed"
              and len([o for o in q.get("options", []) if o.get("key") != survey.UNCLEAR]) >= 2][:2]
    if len(closed) < 2:
        return
    keys = [[o["key"] for o in q["options"] if o["key"] != survey.UNCLEAR] for q in closed]
    a, b = closed[0]["qid"], closed[1]["qid"]
    survey.import_results(db, user, p, pack["code"], pack["pack_hash"], [
        survey.ResponseIn("安全运营负责人", [survey.AnswerIn(a, keys[0][1]), survey.AnswerIn(b, keys[1][0])]),
        survey.ResponseIn("值班分析员", [survey.AnswerIn(a, keys[0][0])]),
    ])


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
