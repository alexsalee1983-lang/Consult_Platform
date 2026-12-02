"""分析页专家判断台（五期 A74，负责人 12-02）：页面只放专家要做的判断，Agent 与后台工作不上页面。

六类判断（视图层，不建表、不迁移；卡片取统一卡片模型 card_model，发现取发现表 findings）：
1. conflict  矛盾定案：来源冲突卡；答案池里相互矛盾的事实（去 D3 定案）。
2. evidence  证据不足处置：证据不足卡；等客户补证的事实（去 D3）；结论为“证据不足”的发现。
3. unsure    拿不准的发现：发现表确认卡；单一来源待确认的事实（去 D3）；草稿发现里所依事实待补证（A60“把握不大”）
             或没有证据编号的。动作“认可”= 草稿 → 已确认。
4. priority  优先级例外：发现的优先级与影响 × 可能性规则不一致（规则同成熟度页风险矩阵：两级相加 ≤1 高、2 中、≥3 低），
             且还没写例外说明。动作“例外说明”：写理由，可顺手改优先级（改动经 component_edit 同步 Word / PPT）。
5. wording   客户口径敏感点：不符合且优先级为高的发现，程序提示可能触及客户口径。动作“改口径”（改现状 / 整改建议文字）
             或“保持原文”。
6. objection 客户异议：D3、D4 上未处理的客户意见卡。动作“回应异议”（照确认卡处理）。

例外说明、口径判断记成已处理的确认卡（kind 优先级例外 / 口径敏感，标题以发现 F 编号开头），统一卡片模型与健康看板照常计数，
历史记录即这些已处理卡。其余未处理卡（方案取舍、范围确认等）在“其他待确认”里照常处理。
签 D3 / D4：只给入口与卡签署的未决判断数，签署仍在交付件页，写签分离不变。
审计只记动作、F 编号、理由长度与摘要哈希，不记原文。
"""
from __future__ import annotations

import hashlib
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..models import Confirmation, Finding, Project, User
from ..services import guard
from . import assessment, card_model, component_edit, findings
from . import survey as ssvc

GROUPS = (("conflict", "矛盾定案", "定案"), ("evidence", "证据不足处置", "补证"), ("unsure", "拿不准的发现", "认可"),
          ("priority", "优先级例外", "例外说明"), ("wording", "客户口径敏感点", "改口径"),
          ("objection", "客户异议", "回应异议"))
CARD_GROUP = {"来源冲突": "conflict", "证据不足": "evidence", "发现表确认": "unsure"}
OBJECTION_KINDS = ("客户意见", "意见处理")
PRIORITY_KIND, WORDING_KIND = "优先级例外", "口径敏感"
DESK_AGENT = "分析页判断台"
SIGN = (("D3", "事实清单"), ("D4", "差距分析"))
HISTORY_KINDS = (*CARD_GROUP, *OBJECTION_KINDS, PRIORITY_KIND, WORDING_KIND)
MAX_HISTORY = 50
MIN_REASON, MAX_REASON = component_edit.MIN_REASON, 200
WORDING_FIELDS = ("current", "recommendation")


class DeskError(ValueError):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def rule_priority(impact: str, likelihood: str) -> str:
    """影响 × 可能性 → 规则优先级；任一缺失为空。"""
    lv = assessment.LEVELS
    if impact not in lv or likelihood not in lv:
        return ""
    s = lv.index(impact) + lv.index(likelihood)
    return "高" if s <= 1 else "中" if s == 2 else "低"


def _fid_of(title: str) -> str:
    return title.split(" ", 1)[0]


def _finding_item(f: Finding, doubt: set[str]) -> dict[str, Any]:
    return {"row": "finding", "key": f"x:{f.fid}", "fid": f.fid, "domain": f.domain, "item": f.item,
            "current": f.current, "recommendation": f.recommendation, "conclusion": f.conclusion,
            "priority": f.priority, "rule_priority": rule_priority(f.impact, f.likelihood), "status": f.status,
            "doubt": bool(f.control_code) and f.control_code in doubt, "evidence": len(f.evidence_refs or []),
            "deliverable": "D4", "gate": True}


def _facts_item(key: str, n: int, text: str) -> dict[str, Any]:
    return {"row": "facts", "key": f"facts:{key}", "count": n, "text": text, "deliverable": "D3", "gate": True}


def classify(cards: list[dict[str, Any]], rows: list[Finding], doubt: set[str],
             settled: dict[str, set[str]]) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    """把未处理卡、发现分进六类；返回（六类，其他待确认卡）。settled：kind → 已写过判断的 F 编号。"""
    out: dict[str, list[dict[str, Any]]] = {k: [] for k, _, _ in GROUPS}
    other = []
    facts = [c for c in cards if c["source"] == "fact"]
    for c in cards:
        if c["source"] != "confirmation":
            continue
        g = CARD_GROUP.get(c["kind"]) or ("objection" if c["kind"] in OBJECTION_KINDS
                                          and c["deliverable"] in ("D3", "D4") else None)
        (out[g] if g else other).append({**c, "row": "card"})
    conflict = sum(bool(f.get("conflict")) for f in facts)
    client = sum(f["owner"] == "client" and not f.get("conflict") for f in facts)
    single = len(facts) - conflict - client
    if conflict:
        out["conflict"].append(_facts_item("conflict", conflict, f"{conflict} 条事实的答案相互矛盾，去 D3 定案"))
    if client:
        out["evidence"].append(_facts_item("client", client, f"{client} 条事实等客户补证，去 D3 催补或按证据不足定"))
    if single:
        out["unsure"].append(_facts_item("single", single, f"{single} 条事实只有单一来源，去 D3 确认"))
    for f in rows:
        if f.status not in findings.EDITABLE:
            continue
        x = _finding_item(f, doubt)
        if f.conclusion == "insufficient":
            out["evidence"].append(x)
        elif f.status == "draft" and (x["doubt"] or not x["evidence"]):
            out["unsure"].append(x)
        if x["rule_priority"] and f.priority and f.priority != x["rule_priority"] \
                and f.fid not in settled.get(PRIORITY_KIND, set()):
            out["priority"].append(x)
        if f.conclusion == "unmet" and (f.priority or x["rule_priority"]) == "高" \
                and f.fid not in settled.get(WORDING_KIND, set()):
            out["wording"].append(x)
    return out, other


def _records(db: Session, project: Project) -> list[Confirmation]:
    return list(db.scalars(select(Confirmation).where(
        Confirmation.project_id == project.id, Confirmation.status == "resolved",
        Confirmation.kind.in_(HISTORY_KINDS)).order_by(Confirmation.id.desc()).limit(MAX_HISTORY)))


def view(db: Session, project: Project) -> dict[str, Any]:
    cards = card_model.list_cards(db, project, "open")
    rows = findings.list_for_project(db, project)
    settled: dict[str, set[str]] = {PRIORITY_KIND: set(), WORDING_KIND: set()}
    for k, t in db.execute(select(Confirmation.kind, Confirmation.title).where(
            Confirmation.project_id == project.id, Confirmation.kind.in_(settled))):
        settled[k].add(_fid_of(t))
    groups, other = classify(cards, rows, ssvc.evidence_controls(db, project), settled)
    ds = {d.code: d for d in project.deliverables}
    sign = []
    for code, name in SIGN:
        d = ds.get(code)
        block = sum(1 for items in groups.values() for x in items if x["gate"] and x["deliverable"] == code)
        sign.append({"code": code, "name": d.title if d else name, "status": d.status if d else "",
                     "exists": d is not None, "blocking": block})
    history = [{"id": c.id, "kind": c.kind, "title": c.title, "choice": c.choice,
                "choice_text": next((o.get("text", "") for o in (c.options or []) if o.get("key") == c.choice), ""),
                "auto": c.resolved_by == card_model.AUTO_BY, "by": c.resolved_by,
                "at": c.resolved_at.isoformat() if c.resolved_at else None} for c in _records(db, project)]
    return {"groups": [{"key": k, "name": n, "action": a, "items": groups[k]} for k, n, a in GROUPS],
            "other": other, "sign": sign, "history": history,
            "open": sum(len(v) for v in groups.values()),
            "gate": sum(x["gate"] for v in groups.values() for x in v)}


def _reason(raw: Any, need: bool) -> str:
    reason = str(raw or "").strip()
    if need and not (MIN_REASON <= len(reason) <= MAX_REASON):
        raise DeskError(422, f"须写理由（{MIN_REASON}～{MAX_REASON} 字）")
    if len(reason) > MAX_REASON:
        raise DeskError(422, f"理由不超过 {MAX_REASON} 字")
    if reason and guard.check(reason).blocked:
        raise DeskError(422, "理由命中机密级检测，没有保存")
    return reason


def _record(db: Session, user: User, project: Project, kind: str, title: str, choice: str, options: list[dict],
            reason: str) -> None:
    db.add(Confirmation(project_id=project.id, kind=kind, title=title[:256], agent=DESK_AGENT, status="resolved",
                        resolution=reason, options=options, choice=choice, deliverable_code="D4",
                        created_by=user.username, resolved_by=user.username, resolved_at=utcnow()))


def _edit(db: Session, user: User, project: Project, fid: str, action: str, payload: dict[str, Any]) -> None:
    try:
        component_edit.row_action(db, user, project, fid, action, payload)   # 同步 Word / PPT，自带提交与审计
    except component_edit.ComponentError as e:
        raise DeskError(e.status, e.detail) from e


PRIORITY_OPTIONS = [{"key": "A", "text": "保持例外"}, {"key": "B", "text": "改优先级"}]
WORDING_OPTIONS = [{"key": "A", "text": "已改口径"}, {"key": "B", "text": "保持原文"}]
ACTIONS = ("confirm", "exception", "wording")


def act(db: Session, user: User, project: Project, fid: str, action: str, payload: dict[str, Any]) -> dict[str, Any]:
    """confirm 认可（草稿 → 已确认）；exception 例外说明（reason，可带 priority）；wording 改口径（fields）或保持（keep）。"""
    if action not in ACTIONS:
        raise DeskError(422, "动作取值不对")
    f = db.scalar(select(Finding).where(Finding.project_id == project.id, Finding.fid == fid))
    if f is None:
        raise DeskError(404, "没有这条发现")
    if f.status not in findings.EDITABLE:
        raise DeskError(409, "发现已签署，不能再改")
    reason = ""
    op = action
    if action == "confirm":
        try:
            findings.advance(db, project, f, "confirmed")
        except findings.FindingError as e:
            raise DeskError(e.status, str(e)) from e
        db.commit()
    elif action == "exception":
        reason = _reason(payload.get("reason"), True)
        pr = str(payload.get("priority") or "")
        rule = rule_priority(f.impact, f.likelihood)
        if pr and pr != f.priority:
            _edit(db, user, project, fid, "priority", {"priority": pr, "reason": reason})
            op = "exception_change"
        _record(db, user, project, PRIORITY_KIND, f"{fid} 优先级{pr or f.priority}（规则{rule or '—'}）",
                "B" if op == "exception_change" else "A", PRIORITY_OPTIONS, reason)
        db.commit()
    else:
        fields = {k: str(v).strip() for k, v in (payload.get("fields") or {}).items() if k in WORDING_FIELDS}
        reason = _reason(payload.get("reason"), False)
        if fields:
            _edit(db, user, project, fid, "edit", {"fields": fields})
        elif not payload.get("keep"):
            raise DeskError(422, "改口径须给改后的现状或整改建议；不改请选保持原文")
        _record(db, user, project, WORDING_KIND, f"{fid} 客户口径", "A" if fields else "B", WORDING_OPTIONS, reason)
        op = "wording_edit" if fields else "wording_keep"
        db.commit()
    audit.record(db, actor=user.username, action="analysis.judgment", result="allowed", project_code=project.code,
                 fid=fid, op=op, reason_len=len(reason),
                 reason_sha=hashlib.sha256(reason.encode()).hexdigest()[:12] if reason else "")
    return {"fid": fid, "op": op}
