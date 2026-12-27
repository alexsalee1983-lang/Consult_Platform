"""六期 C8（#2157，总成 6.0 第 3 条、走查 C8）：产品基线差异审阅卡。

- 不新增表、不加迁移：卡就是待审批的“产品基线升版候选”（owner_gate tpl:，kind 属 configs.BASELINE_CANDIDATE_KINDS），
  一个候选只对应一张卡（同指纹候选 owner_gate 本身不重复出）。
- 给产品专家（档案里擅长该产品的知识专家；没有就由后补清单按容量派）：差异视图左现行基线、右候选。
- 认可 / 退回只记在候选上（value.expert_review）并审计（理由只记长度）；不批也不驳候选——批不批仍归业务负责人，
  不阻塞发布、不改可写率。审过即从卡与后补清单消失。
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..models import KbExpertProfile, RuntimeConfigItem, RuntimeConfigVersion, User
from ..project import configs
from ..services import owner_gate

LINK = "/kb/card/baseline?ref={ref}"
DECISIONS = {"accept": "认可", "return": "退回"}
_OLD, _NEW = "标准题面：", "本项目改写："


class ReviewError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status, self.message = status, message


def diff_lines(draft: str) -> list[str]:
    """候选正文 → 差异视图行（"-" 现行基线、"+" 候选）。结项改写候选带“标准题面 / 本项目改写”两行；其余整段算新增。"""
    old: list[str] = []
    new: list[str] = []
    for raw in (draft or "").splitlines():
        s = raw.strip().removeprefix("- ").strip()
        if s.startswith(_OLD):
            old.append(s[len(_OLD):])
        elif s.startswith(_NEW):
            new.append(s[len(_NEW):])
        elif s:
            new.append(s)
    return [f"-{x}" for x in old] + [f"+{x}" for x in new]


def _product(d: dict[str, Any]) -> str:
    m = configs._TARGET_CODE.match(str(d.get("target") or ""))
    return m.group(0).upper() if m else ""


def _pending(db: Session) -> list[tuple[RuntimeConfigVersion, RuntimeConfigItem]]:
    """待审批、属产品基线类别、产品专家还没审过的候选。"""
    return [(v, i) for v, i in owner_gate._pending(db, owner_gate.TPL)
            if str((i.value or {}).get("kind") or "") in configs.BASELINE_CANDIDATE_KINDS
            and not (i.value or {}).get("expert_review")]


def product_experts(db: Session) -> dict[str, list[str]]:
    """产品代号 → 档案里擅长它的知识专家（排序）。"""
    from . import expert_ux as ux

    active = ux.experts(db)
    out: dict[str, list[str]] = {}
    for p in db.scalars(select(KbExpertProfile).order_by(KbExpertProfile.username)):
        if p.username in active:
            for code in p.products or []:
                out.setdefault(str(code).upper(), []).append(p.username)
    return out


def cards(db: Session) -> list[dict[str, Any]]:
    """每个基线候选一张卡：编号、产品、基线类别、差异行、产品专家（不出项目代号以外的客户信息，正文已去标识）。"""
    pex = product_experts(db)
    out = []
    for v, i in _pending(db):
        d = i.value or {}
        prod = _product(d)
        kind = configs.BASELINE_CANDIDATE_KINDS[str(d.get("kind"))]
        out.append({"ref_id": v.id, "title": f"产品基线差异审阅：{prod or '未定产品'} · {kind}",
                    "product": prod, "baseline": kind, "trigger": d.get("trigger", ""), "basis": d.get("basis") or [],
                    "diff": diff_lines(str(d.get("draft") or "")), "experts": pex.get(prod, []),
                    "created_at": v.created_at, "link": LINK.format(ref=v.id)})
    return out


def decide(db: Session, user: User, version_id: int, decision: str, reason: str = "") -> dict[str, Any]:
    if decision not in DECISIONS:
        raise ReviewError(422, "只能认可或退回")
    if decision == "return" and len(reason.strip()) < 2:
        raise ReviewError(422, "退回须写一句理由")
    hit = next(((v, i) for v, i in owner_gate._pending(db, owner_gate.TPL) if v.id == version_id), None)
    if hit is None or str((hit[1].value or {}).get("kind") or "") not in configs.BASELINE_CANDIDATE_KINDS:
        raise ReviewError(404, "这张卡已处理或已不在待办里")
    v, i = hit
    d = dict(i.value or {})
    if d.get("expert_review"):
        raise ReviewError(409, "这张卡已审过")
    d["expert_review"] = {"by": user.username, "decision": decision, "at": utcnow().isoformat(),
                          "reason_length": len(reason.strip())}
    i.value = d                       # 整体赋值，JSON 列才会记脏
    db.commit()
    audit.record(db, actor=user.username, action="template.baseline_review", result=decision,
                 version=v.id, product=_product(d), reason_length=len(reason.strip()))
    return {"ref_id": v.id, "decision": decision, "decision_name": DECISIONS[decision]}
