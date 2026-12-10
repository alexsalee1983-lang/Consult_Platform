"""六期 #1128：咨询档位（标准 / 深度）与知识取舍卡归属（总成 5.3 立项行、5.7 第 6 条；kb_precheck B78）。

- 档位：立项时选（默认标准档），决定工序树（深度档加“验证”“月度例会”，前端 cockpit/navTree.js）与报价估算的基准人日
  （合同要点卡没写咨询档位时按项目档位估算，app/project/quote.py）。立项后改档只走 交付管理 › 变更，由本项目项目经理写理由提交，留审计。
- 知识取舍卡（“是否等补齐”）：to 咨询业务负责人处理，cc 项目经理（可见、可补充一句意见，不能代决）。
  驾驶舱打开预检时发现有不能写的章，就登记一张待决卡；业务负责人在“我的任务”收到，去组合看板决定（等补齐 = 生成补齐；先开工 = 照常推进）。
- 存放：立项快照行 ProjectConfig.snapshot 的 depth、kb_tradeoff 两个键（不改表结构、无迁移）。项目经理意见过机密级检测，
  删除项目时清掉（快照行本身随项目保留）。审计只记档位、选项与意见长度，不记意见原文。
资质边界：档位对照条只说本档位做什么、不做什么；深度档文案为“证据充分 · 整改可落地”，不出现检查、迎检类说法。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from ..core import allowed, audit
from ..core.db import utcnow
from ..core.permissions import PROJECT_LEAD, PROJECT_MANAGER, membership, roles_of
from ..models import Project, ProjectConfig, ProjectMember, User
from ..products import config
from ..services import guard
from . import configs

DEPTHS = {"standard": "标准档", "deep": "深度档"}
DEFAULT = "standard"
# 档位对照条：本档位做什么、不做什么（总成 5.7 第 6 条）
NOTES = {"standard": "现场访谈、中期汇报、方案评审、结项汇报；不做整改验证与月度例会",
         "deep": "证据充分 · 整改可落地：在标准档上加现场“验证”与“月度例会”"}
MAX_REASON = 200
MAX_NOTE = 200
NOT_LEAD = "知识取舍由咨询业务负责人决定；项目经理抄送，可补充意见，不能代决"
NOT_MANAGER = "改档只能由本项目项目经理在 交付管理 › 变更 提交"
NOT_CC = "只有本项目项目经理（抄送人）能补充意见"
CHOICES = {"wait": "等补齐", "go": "先开工"}


class DepthError(Exception):
    def __init__(self, status: int, detail: Any):
        super().__init__(str(detail))
        self.status, self.detail = status, detail


def options() -> list[dict[str, str]]:
    return [{"key": k, "name": n, "note": NOTES[k]} for k, n in DEPTHS.items()]


def _row(db: Session, p: Project) -> ProjectConfig:
    """取快照行；老项目还没补建的按当前配置补一行（与启动时 config_backfill 同口径）。"""
    row = db.scalar(select(ProjectConfig).where(ProjectConfig.project_id == p.id))
    if row is None:
        row = configs._store(db, p, configs.snapshot(db, p), "platform")
        db.flush()
    return row


def _save(db: Session, row: ProjectConfig, key: str, value: Any) -> None:
    row.snapshot = {**(row.snapshot or {}), key: value}
    flag_modified(row, "snapshot")
    db.info.get(configs._CACHE, {}).pop(row.project_id, None)


def _snap(db: Session, p: Project) -> dict[str, Any]:
    try:
        return configs.snapshot(db, p)
    except config.CatalogError:
        return {}


def get(db: Session, p: Project) -> str:
    d = _snap(db, p).get("depth")
    return d if d in DEPTHS else DEFAULT


def change(db: Session, user: User, p: Project, depth: str, reason: str) -> dict[str, Any]:
    """交付管理 › 变更：本项目项目经理改档，必须写理由；留审计（不记理由原文）。"""
    m = membership(db, p.id, user.id)
    if m is None or m.project_role != PROJECT_MANAGER:
        audit.record(db, actor=user.username, action="project.depth.change", result="denied", project_code=p.code,
                     reason="not_manager")
        db.commit()
        raise DepthError(403, NOT_MANAGER)
    if depth not in DEPTHS:
        raise DepthError(422, "档位只能选：" + "、".join(f"{k}（{v}）" for k, v in DEPTHS.items()))
    reason = (reason or "").strip()
    if not reason or len(reason) > MAX_REASON:
        raise DepthError(422, f"改档要写理由（{MAX_REASON} 字以内）")
    old = get(db, p)
    if old == depth:
        raise DepthError(409, f"本项目已是{DEPTHS[depth]}")
    result = guard.check(reason)
    if result.blocked:
        audit.record(db, actor=user.username, action="project.depth.change", result="blocked", project_code=p.code,
                     reason="guard", categories=sorted({f.kind for f in result.findings}))
        db.commit()
        raise DepthError(422, f"{result.summary()}，没有保存")
    _save(db, _row(db, p), "depth", depth)
    audit.record(db, actor=user.username, action="project.depth.change", result="allowed", project_code=p.code,
                 old=old, new=depth, reason_len=len(reason))
    db.commit()
    return view(db, p)


def view(db: Session, p: Project) -> dict[str, Any]:
    d = get(db, p)
    return {"depth": d, "name": DEPTHS[d], "note": NOTES[d], "options": options()}


# ---------- 知识取舍卡：to 业务负责人、cc 项目经理 ----------

def _iso(t: datetime | None = None) -> str:
    return (t or utcnow()).isoformat(timespec="seconds")


def tradeoff_state(db: Session, p: Project) -> dict[str, Any] | None:
    t = _snap(db, p).get("kb_tradeoff")
    return t if isinstance(t, dict) else None


def sync(db: Session, p: Project, card: dict[str, Any] | None) -> dict[str, Any] | None:
    """预检算出取舍卡时登记待决（业务负责人“我的任务”出卡）；不能写的章都补齐后撤掉还没决定的卡。只在状态变化时写库。"""
    cur = tradeoff_state(db, p)
    if card is not None and cur is None:
        new: dict[str, Any] | None = {"state": "pending", "since": _iso(), "blocked": card["blocked"],
                                      "expected_by": card.get("expected_by"), "late": bool(card.get("late")), "notes": []}
    elif card is not None and cur and cur.get("state") == "pending" and \
            (cur.get("blocked"), cur.get("expected_by"), cur.get("late")) != \
            (card["blocked"], card.get("expected_by"), bool(card.get("late"))):
        new = {**cur, "blocked": card["blocked"], "expected_by": card.get("expected_by"), "late": bool(card.get("late"))}
    elif card is None and cur and cur.get("state") == "pending":
        new = None
    else:
        return cur
    _save(db, _row(db, p), "kb_tradeoff", new)
    db.commit()
    return new


def decide_blocked(db: Session, user: User) -> str | None:
    return None if PROJECT_LEAD in roles_of(db, user.id) else NOT_LEAD


def card_out(db: Session, user: User, p: Project, state: dict[str, Any] | None) -> dict[str, Any] | None:
    """返回给界面的决定状态与按钮可用性（allowed_actions：decide 业务负责人、note 抄送的项目经理）。"""
    if state is None:
        return None
    m = membership(db, p.id, user.id)
    is_cc = m is not None and m.project_role == PROJECT_MANAGER
    pending = state.get("state") == "pending"
    acts = allowed.pack({"decide": decide_blocked(db, user), "note": None if is_cc else NOT_CC} if pending else {})
    return {"state": state.get("state"), "choice": state.get("choice"), "choice_name": CHOICES.get(state.get("choice") or ""),
            "by": state.get("by", ""), "at": state.get("at"), "since": state.get("since"),
            "notes": list(state.get("notes") or []), "to": "业务负责人", "cc": "项目经理", **acts}


def decide(db: Session, user: User, p: Project, choice: str, reason: str = "") -> dict[str, Any]:
    """业务负责人决定是否等补齐；等补齐 = 生成补齐（缺口按本项目需要日期推入导入计划）。"""
    action = "project.kb_tradeoff.decide"
    if why := decide_blocked(db, user):
        audit.record(db, actor=user.username, action=action, result="denied", project_code=p.code, reason="not_lead")
        db.commit()
        raise DepthError(403, why)
    if choice not in CHOICES:
        raise DepthError(422, "只能选 wait（等补齐）或 go（先开工）")
    reason = (reason or "").strip()[:MAX_REASON]
    if reason and (result := guard.check(reason)).blocked:
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=p.code,
                     reason="guard", categories=sorted({f.kind for f in result.findings}))
        db.commit()
        raise DepthError(422, f"{result.summary()}，没有保存")
    cur = tradeoff_state(db, p)
    if not cur or cur.get("state") != "pending":
        raise DepthError(409, "本项目没有待决定的知识取舍")
    if choice == "wait":
        from . import kb_precheck
        kb_precheck.fill(db, p, user)
    _save(db, _row(db, p), "kb_tradeoff", {**cur, "state": "decided", "choice": choice, "by": user.username,
                                          "at": _iso(), "reason_len": len(reason)})
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, choice=choice,
                 reason_len=len(reason) or None)
    db.commit()
    return card_out(db, user, p, tradeoff_state(db, p)) or {}


def add_note(db: Session, user: User, p: Project, text: str) -> dict[str, Any]:
    """抄送的项目经理补充一句意见（给业务负责人参考），过机密级检测；审计只记长度。"""
    m = membership(db, p.id, user.id)
    if m is None or m.project_role != PROJECT_MANAGER:
        audit.record(db, actor=user.username, action="project.kb_tradeoff.note", result="denied", project_code=p.code,
                     reason="not_cc")
        db.commit()
        raise DepthError(403, NOT_CC)
    text = (text or "").strip()
    if not text or len(text) > MAX_NOTE:
        raise DepthError(422, f"意见写一句话（{MAX_NOTE} 字以内）")
    result = guard.check(text)
    if result.blocked:
        audit.record(db, actor=user.username, action="project.kb_tradeoff.note", result="blocked", project_code=p.code,
                     reason="guard", categories=sorted({f.kind for f in result.findings}))
        db.commit()
        raise DepthError(422, f"{result.summary()}，没有保存")
    cur = tradeoff_state(db, p)
    if not cur or cur.get("state") != "pending":
        raise DepthError(409, "本项目没有待决定的知识取舍")
    notes = [*(cur.get("notes") or []), {"by": user.username, "at": _iso(), "text": text}][-10:]
    _save(db, _row(db, p), "kb_tradeoff", {**cur, "notes": notes})
    audit.record(db, actor=user.username, action="project.kb_tradeoff.note", result="allowed", project_code=p.code,
                 length=len(text))
    db.commit()
    return card_out(db, user, p, tradeoff_state(db, p)) or {}


def pending(db: Session, user: User) -> list[dict[str, Any]]:
    """待业务负责人决定的知识取舍（组合看板与“我的任务”；只含项目元数据与计数，项目经理意见原样给负责人看）。"""
    rows = db.execute(select(Project, ProjectConfig).join(ProjectConfig, ProjectConfig.project_id == Project.id)
                      .where(Project.deleted_at.is_(None)).order_by(Project.id)).all()
    todo = [(p, t) for p, row in rows
            if isinstance(t := (row.snapshot or {}).get("kb_tradeoff"), dict) and t.get("state") == "pending"]
    if not todo:
        return []
    mgrs: dict[int, str] = {}                          # 一次查出各项目的项目经理，避免逐项目查询
    for pid, name in db.execute(select(ProjectMember.project_id, User.username)
                                .join(User, ProjectMember.user_id == User.id)
                                .where(ProjectMember.project_id.in_([p.id for p, _ in todo]),
                                       ProjectMember.project_role == PROJECT_MANAGER)
                                .order_by(ProjectMember.user_id)):
        mgrs.setdefault(pid, name)
    gate = allowed.pack({"decide": decide_blocked(db, user)})
    out = []
    for p, t in todo:
        out.append({"id": p.id, "code": p.code, "service": p.service, "manager": mgrs.get(p.id, ""),
                    "blocked": t.get("blocked", 0), "expected_by": t.get("expected_by"), "late": bool(t.get("late")),
                    "since": t.get("since"), "notes": list(t.get("notes") or []),
                    "question": f"{p.code} 有 {t.get('blocked', 0)} 章知识不能写，是否等补齐再写这几章？",
                    "options": [{"key": k, "label": v} for k, v in CHOICES.items()],
                    **gate})
    return out


def delete_for_project(db: Session, pid: int) -> int:
    """删除项目时清掉取舍卡里的项目经理意见（快照行随项目保留）；返回清掉的条数。"""
    row = db.scalar(select(ProjectConfig).where(ProjectConfig.project_id == pid))
    if row is None:
        return 0
    t = (row.snapshot or {}).get("kb_tradeoff")
    if not isinstance(t, dict) or not t.get("notes"):
        return 0
    n = len(t["notes"])
    _save(db, row, "kb_tradeoff", {**t, "notes": []})
    return n
