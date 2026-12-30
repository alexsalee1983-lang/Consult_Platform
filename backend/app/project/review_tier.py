"""审阅分级签 / 审 / 看 / 免（六期 #1523 A224；总成 v3.2 7.1、附录 B #10，调研与数据同步优化方案第四节）。

- 默认级：规则与阈值 › 交付规则的审阅分级默认表（services/rule_set.review_tier_default，走规则集审批卡）；
  表里没设的按产品配置 deliverables[].review_profile（#1489）。
- 项目升级：项目经理只能往上升（降级、平级 422），记一条 SignOff（action=tier_raise，comment=级名），不新增表；
  默认表以后再降，项目升过的不跟着降。
- 自检不过升一级：最近一次完成的质量评审按 review_issues.self_check_failed 不过，当前级别再升一级（显示用）；
  评审本身按未升级的级别走（#1489 在评审里自己升签级重评），见 level(escalate=False)。
- 审级：只列与产品基线的差异段与 Agent 标出项。与基线一致 = 章节标题在产品配置大纲里、当前版本由 Agent 生成且人没改、
  最近一次完成的评审没在这章标出问题；这些段 POST .../review/bulk-pass 一键批量通过，差异段 POST .../review/pass 逐条过。
  通过记一条 SignOff（action=tier_pass，versions={章: 版本}），章改了版本即不再算通过；审计只记段数与正文哈希。
- 看级、免级不进签署链（quality.submit 拒收）；免级程序生成，异常才出卡（卡由各生成方发，这里不另造）。
"""
from __future__ import annotations

import hashlib

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.errors import EditConflict
from ..core.db import utcnow
from ..models import Deliverable, Project, SignOff, User
from ..products import config
from ..services import rule_set
from . import configs, deliverables, review_issues

ORDER = rule_set.TIER_ORDER
NAMES = rule_set.TIER_NAMES
RAISE, PASS = "tier_raise", "tier_pass"


class TierError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


def _rank(level: str) -> int:
    return ORDER.index(level) if level in ORDER else ORDER.index("sign")


def _snap_deliverable(db: Session, project: Project, code: str) -> dict:
    try:
        snap = configs.snapshot(db, project)
    except config.CatalogError:
        return {}
    return next((d for d in snap.get("deliverables", ()) if d.get("code") == code), {})


def base(db: Session, project: Project, d: Deliverable) -> tuple[str, str]:
    """默认级与来源（rule 规则与阈值默认表 / product 产品配置）；快照读不出来按签。"""
    rule = rule_set.review_tier_default(d.code, db)
    if rule:
        return rule, "rule"
    return review_issues.level_of(_snap_deliverable(db, project, d.code).get("review_profile")), "product"


def raised(db: Session, d: Deliverable) -> str:
    """项目升到的级；没升过为空。"""
    rows = db.scalars(select(SignOff.comment).where(SignOff.deliverable_id == d.id, SignOff.action == RAISE))
    return max((x for x in rows if x in ORDER), key=_rank, default="")


def history(db: Session, d: Deliverable) -> tuple[int, str, str]:
    """#2480 字段级版本：审阅级的版本号 = 项目升级次数，带最近一次谁改、何时（ISO）。"""
    rows = db.execute(select(SignOff.actor, SignOff.created_at).where(SignOff.deliverable_id == d.id, SignOff.action == RAISE)
                      .order_by(SignOff.id)).all()
    if not rows:
        return 0, "", ""
    by, at = rows[-1]
    return len(rows), by or "", at.isoformat() if at else ""


def escalated(db: Session, d: Deliverable) -> bool:
    """Agent 自检不过（最近一次完成的质量评审）。"""
    from .quality import latest_done_review

    r = latest_done_review(db, d)
    return r is not None and review_issues.self_check_failed(list(r.issues or []))


def level(db: Session, project: Project, d: Deliverable, escalate: bool = True) -> str:
    """交付件当前级别 = max（默认级，项目升级）；escalate 时自检不过再升一级（签级封顶）。"""
    lv = max((base(db, project, d)[0], raised(db, d) or "exempt"), key=_rank)
    if escalate and escalated(db, d):
        lv = ORDER[min(_rank(lv) + 1, len(ORDER) - 1)]
    return lv


def raise_level(db: Session, user: User, project: Project, d: Deliverable, want: str, is_manager: bool,
                rev: int | None = None) -> None:
    """rev：写请求带所读版本号（#2480 乐观锁），不一致 409 不写；None 不校验（兼容旧调用）。"""
    action = "deliverable.review_tier_raise"
    cur = level(db, project, d, escalate=False)
    n, by, at = history(db, d)

    def refuse(status: int, reason: str, detail: str) -> None:
        audit.record(db, actor=user.username, action=action, result="denied" if status == 403 else "blocked",
                     project_code=project.code, deliverable=d.code, reason=reason)
        db.commit()
        raise TierError(status, detail)

    if not is_manager:
        refuse(403, "not_manager", "只有项目经理能调整审阅分级")
    if want not in ORDER:
        refuse(422, "bad_level", "级别须为 签 / 审 / 看 / 免 之一（sign / review / glance / exempt）")
    if rev is not None and rev != n:
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=project.code,
                     deliverable=d.code, reason="stale_rev", object_type="deliverable", object_id=d.code,
                     field="review_tier", version=n)
        db.commit()
        raise EditConflict("审阅级", n, rev, by=by, at=at, fields=["审阅级"])
    if _rank(want) <= _rank(cur):
        refuse(422, "not_higher", f"项目只能升级不能降级：当前为{NAMES[cur]}级，不能改为{NAMES[want]}级")
    db.add(SignOff(project_id=project.id, deliverable_id=d.id, action=RAISE, revision=d.revision, versions={},
                   comment=want, actor=user.username))
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 deliverable=d.code, level=want, previous=cur,
                 object_type="deliverable", object_id=d.code, field="review_tier", version=n + 1)
    db.commit()


def _passed(db: Session, d: Deliverable) -> dict[str, int]:
    out: dict[str, int] = {}
    for v in db.scalars(select(SignOff.versions).where(SignOff.deliverable_id == d.id, SignOff.action == PASS)
                        .order_by(SignOff.id)):
        out.update({str(k): int(x or 0) for k, x in (v or {}).items()})
    return out


def sections(db: Session, project: Project, d: Deliverable) -> list[dict]:
    """各章：与基线是否一致、是否被 Agent 标出、当前版本是否已通过。"""
    from .quality import latest_done_review

    outline = {str(t) for t in _snap_deliverable(db, project, d.code).get("outline") or ()}
    titles = {str(s.seq): s.title for s in d.sections}
    r = latest_done_review(db, d)
    flagged: set[str] = set()
    for i in (r.issues or []) if r is not None else ():
        if i.get("by") == "agent" and i.get("status") != review_issues.WAIVED_MARK:
            flagged |= review_issues.sections_of(str(i.get("location") or ""), titles)
    passed = _passed(db, d)
    out = []
    for s in d.sections:
        v = deliverables.get_version(s)
        seq = str(s.seq)
        agent_made = v is not None and bool(v.agent_code)
        out.append({"seq": s.seq, "title": s.title, "version": s.current_version,
                    "in_baseline": s.title in outline, "agent_made": agent_made, "flagged": seq in flagged,
                    "baseline_match": s.title in outline and agent_made and seq not in flagged,
                    "passed": bool(s.current_version) and passed.get(seq) == s.current_version})
    return out


def self_check(db: Session, d: Deliverable, lv: str) -> dict:
    """issue 2477（总成附录 C“定稿”前置：草稿通过自检）：当前草稿版本有完成的评审且没有未过项才算通过。
    看级、免级不评审，不设此前置；未过项只给“位置 · 维度”，不带问题原文。"""
    from .quality import latest_done_review, pending_reason

    if lv in review_issues.NOT_REVIEWED:
        return {"passed": True, "missing": []}
    r = latest_done_review(db, d)
    if r is None or r.revision != d.revision:
        why = pending_reason(db, d) if r is None else "草稿改过，还没重新自检"
        return {"passed": False, "missing": [why]}
    miss = [" · ".join(x for x in (str(i.get("location") or ""), str(i.get("dimension") or "")) if x) or "未过项"
            for i in review_issues.self_check_misses(list(r.issues or []))]
    return {"passed": not miss, "missing": miss}


def view(db: Session, project: Project, d: Deliverable) -> dict:
    b, src = base(db, project, d)
    lv = level(db, project, d)
    rows = sections(db, project, d)
    return {"deliverable": d.code, "level": lv, "level_name": NAMES[lv], "base": b, "source": src,
            "raised": raised(db, d), "escalated": escalated(db, d), **dict(zip(("rev", "by", "at"), history(db, d))),
            "in_sign_chain": lv not in review_issues.NOT_REVIEWED, "self_check": self_check(db, d, lv),
            "sections": rows if lv == "review" else [],
            "bulk_passable": sum(1 for x in rows if x["baseline_match"] and not x["passed"]) if lv == "review" else 0}


def _pass(db: Session, user: User, project: Project, d: Deliverable, seqs: list[int] | None,
          is_manager: bool) -> None:
    """seqs=None：一键批量通过与基线一致的段；否则逐条通过指定的章（差异段、Agent 标出项）。
    只给项目经理（总成 2.10 动作表“项目经理逐处通过”，#1747），非经理 403 记 denied。"""
    action = "deliverable.review_bulk_pass" if seqs is None else "deliverable.review_pass"
    lv = level(db, project, d)

    def refuse(status: int, reason: str, detail: str) -> None:
        audit.record(db, actor=user.username, action=action, result="denied" if status == 403 else "blocked",
                     project_code=project.code, deliverable=d.code, reason=reason)
        db.commit()
        raise TierError(status, detail)

    if lv != "review":
        refuse(409, f"level:{lv}", f"{NAMES[lv]}级材料不走审级通过（签级走签署链，看级用前过目，免级不审）")
    if not is_manager:
        refuse(403, "not_manager", "审级材料由项目经理逐处通过")
    rows = {x["seq"]: x for x in sections(db, project, d)}
    if seqs is None:
        pick = [x for x in rows.values() if x["baseline_match"] and not x["passed"] and x["version"]]
        if not pick:
            refuse(409, "none", "没有与基线一致且未通过的段")
    else:
        missing = [s for s in seqs if s not in rows or not rows[s]["version"]]
        if missing:
            refuse(404, "no_section", f"第 {'、'.join(map(str, missing))} 章不存在或还没有正文")
        pick = [rows[s] for s in seqs if not rows[s]["passed"]]
        if not pick:
            refuse(409, "already", "这些章已通过")
    by_seq = {s.seq: s for s in d.sections}
    shas = []
    for x in pick:
        v = deliverables.get_version(by_seq[x["seq"]])
        shas.append(v.body_sha if v is not None else "")
    versions = {str(x["seq"]): x["version"] for x in pick}
    db.add(SignOff(project_id=project.id, deliverable_id=d.id, action=PASS, revision=d.revision, versions=versions,
                   comment="bulk" if seqs is None else "manual", actor=user.username))
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 deliverable=d.code, revision=d.revision, sections=len(pick),
                 sha=hashlib.sha256("\n".join(shas).encode()).hexdigest())
    db.commit()


def bulk_pass(db: Session, user: User, project: Project, d: Deliverable, is_manager: bool) -> None:
    _pass(db, user, project, d, None, is_manager)


def pass_sections(db: Session, user: User, project: Project, d: Deliverable, seqs: list[int],
                  is_manager: bool) -> None:
    _pass(db, user, project, d, sorted(set(seqs)), is_manager)


# ---- 六期 #1606 A249：定稿按审阅分级（总成 v3.5 2.10 动作表“定稿”、2.11 第 7 条）----

FINALIZE = "finalize"


def finalize(db: Session, user: User, project: Project, d: Deliverable, is_manager: bool) -> dict:
    """一个定稿入口按级分流：签 → 进定稿链（提交签署，顾问起草 → 项目经理复核 → 签署人签署）；
    审 → 项目经理审核，各章当前版本都通过即定稿；看 → 项目经理直接定稿；免 → 程序产出，无定稿按钮。
    审级、看级定稿记 SignOff（action=finalize，comment=级），状态同签署（signed，只读、下游发影响卡）。
    审计记件型、版本、审阅级、操作者，不记原文。按级用含自检升级的级别（宁严勿宽）。"""
    from . import freeze, quality
    from .quality import _lock_deliverable

    action = "deliverable.finalize"
    lv = level(db, project, d)

    def refuse(status: int, reason: str, detail: str) -> None:
        audit.record(db, actor=user.username, action=action, result="denied" if status == 403 else "blocked",
                     project_code=project.code, deliverable=d.code, level=lv, reason=reason)
        db.commit()
        raise TierError(status, detail)

    if lv == "exempt":
        refuse(409, "level:exempt", f"{d.title}属免级材料：程序产出，无定稿按钮（出异常才出卡）")
    if lv == "sign":
        quality.submit(db, user, project, d)        # 签级：进定稿链，门禁与状态校验沿用提交签署
        audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                     deliverable=d.code, revision=d.revision, level=lv, outcome="submitted")
        db.commit()
        return {"result": "submitted", "level": lv, "level_name": NAMES[lv], "status": d.status}
    if not is_manager:
        refuse(403, "not_manager", f"{NAMES[lv]}级材料由项目经理定稿")
    _lock_deliverable(db, d)
    if d.status == "signed":
        refuse(409, "signed", f"{d.code} 已定稿")
    if d.status == "review":
        refuse(409, "in_chain", f"{d.code} 已在定稿链中，等待签署或退回")
    rows = [x for x in sections(db, project, d) if x["version"]]
    if not rows:
        refuse(409, "empty", f"{d.code} 还没有正文，不能定稿")
    if lv == "review":
        left = [x["seq"] for x in rows if not x["passed"]]
        if left:
            refuse(409, "not_passed", f"第 {'、'.join(map(str, left))} 章还没审核通过：与基线一致的可批量通过，差异段逐条通过")
    db.add(SignOff(project_id=project.id, deliverable_id=d.id, action=FINALIZE, revision=d.revision,
                   versions={str(x["seq"]): x["version"] for x in rows}, comment=lv, actor=user.username))
    d.status, d.updated_at, d.updated_by = "signed", utcnow(), user.username
    db.flush()
    freeze.on_signed(db, project, d)                # 与签署一样：给受影响的下游发影响卡
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 deliverable=d.code, revision=d.revision, level=lv, outcome="finalized")
    db.commit()
    return {"result": "finalized", "level": lv, "level_name": NAMES[lv], "status": d.status}
