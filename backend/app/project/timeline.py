"""六期 A197（#1441）：项目与对象“动态”时间线。

- 不建表：数据只取审计记录（`audit_logs`，按 project_code，迁移 0104 加 (project_code, id) 索引），自动推进的规则名取审计 detail 的 `trigger`
  （app/project/autoflow.py、stages.py 写入），没有 trigger 的自动动作按动作名查 RULES。
  工序 v2（PR #1473 第 9 条）落地后，全景字段修订记录与成员事件作为第二个来源并进来（见 SOURCES 说明），不另起事件表。
  六期 A225（#1524）已并入成员事件（member_events，加入 / 离开 / 换角色 / 转交）：项目级动态（不按交付件过滤时）
  按审计页的时间窗 [本页最早一条, 上一页最早一条) 并入，翻页不重不漏；同一动作的审计条不再重复出。
- 每条自动推进写明规则名、原因与规则版本号（RULES 的 version；审计 detail 里带 `rule_version` 的以它为准）。
- 只出“做了什么”：READ_ONLY 清单里的纯查看动作和被拒绝、出错的记录不进时间线（导出、打包照常上）；Agent 内部的工具调用（tool.call）不上页面。
- 只返回白名单字段（时间、操作人显示名、动作中文名、对象编号、阶段起止、规则），审计 detail 的其余内容（ip、哈希、计数）不外露；
  审计本来不记原文，这里也不出原文。
- 成员可见：接口用 project_for_member，非成员 404。
- 产出标识 marks 只出代码，中文名与配色在前端 `frontend/src/outputMarks.json`（前后端一份字典，tests/test_timeline.py 对拍）。
"""
from __future__ import annotations

import json
from datetime import timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit_names
from ..models import AuditLog, Project, SignOff, User
from ..services.automation_ledger import is_auto
from . import member_events

PLATFORM = "platform"
MAX_LIMIT = 100
SCAN_FACTOR = 4                       # 过滤掉只读动作后不够数时，单次最多多扫几倍，免得一页翻遍全表
OBJ_SCAN_MAX = 5000                   # 按交付件过滤时 LIKE 只扫本项目最近这么多条（走 (project_code, id) 索引定下界），更早的翻下一页再扫

# 产出标识代码（中文名与配色只在 frontend/src/outputMarks.json）
SOURCE_AGENT, SOURCE_PLATFORM, SOURCE_HUMAN = "agent", "platform", "human"
BASIS_CITED, BASIS_MISSING = "cited", "missing"
CONFIRM_PENDING, CONFIRM_DONE = "pending", "done"
MARK_CODES: dict[str, set[str]] = {
    "source": {SOURCE_AGENT, SOURCE_PLATFORM, SOURCE_HUMAN},
    "basis": {BASIS_CITED, BASIS_MISSING},
    "confirm": {CONFIRM_PENDING, CONFIRM_DONE},
}

# 自动推进规则：trigger 或动作名 → 规则名、原因、规则版本、出处。规则判据改了要加版本号并同步改原因。
RULES: dict[str, dict[str, str]] = {
    "auto:evidence-ready": {"name": "证据齐自动发起交付链", "version": "v1", "ref": "自动推进约定（二期 C5）",
                            "why": "证据已齐、文件都已解析，安静期内没有新证据，按规则发起交付链"},
    "auto:chain-done": {"name": "交付链结束自动评审", "version": "v1", "ref": "自动推进约定（二期 C5）",
                        "why": "交付链已结束、每章都有正文，当前修订还没评审过，按规则发起质量评审"},
    "auto:idle": {"name": "改稿闲置自动评审", "version": "v1", "ref": "自动推进约定（二期 C5）",
                  "why": "顾问修改后闲置超过设定时长、当前修订还没评审过，按规则发起质量评审"},
    "auto:gate-passed": {"name": "门禁通过自动提交", "version": "v1", "ref": "自动推进约定（二期 C5）",
                         "why": "质量门禁已通过，且该交付件自主度为 L3，平台自动提交签署（签署仍由人做）"},
    "stage_exit": {"name": "阶段自动推进", "version": "v1", "ref": "自动推进约定（四期 A27）",
                   "why": "本阶段交付件已全部签署（没有交付件的段直接跳过），进入下一阶段"},
    "confirmation.auto_resolve": {"name": "确认卡超上限按推荐处理", "version": "v1", "ref": "卡片上限与抽检（五期 A67）",
                                  "why": "同一交付件待处理卡已到上限，这张卡可自动处理，平台按 Agent 推荐处理并按比例抽检"},
    "survey.auto_confirm": {"name": "事实自动确认", "version": "v1", "ref": "调研事实确认（四期）",
                            "why": "答案来源一致、符合自动确认条件，平台自动确认并按比例抽检"},
    "survey.selfeval_remind_auto": {"name": "客户自评自动催办", "version": "v1", "ref": "客户自评（五期）",
                                    "why": "客户自评到期未交，平台按催办规则自动提醒"},
}

# 只读动作显式清单（#1478）：不按词根猜——导出、打包、发起回流（*_export、*_pack、*_open）都是有意义的事件，照常上时间线。
# 新增纯查看类审计动作时在这里登记；tests/test_timeline.py 核对清单里的动作都已登记中文名。
READ_ONLY: frozenset[str] = frozenset({
    "project.read", "project.deletion.view", "project.retro_preview", "kb.search", "audit.verify",
})
_HIDDEN = {"tool.call"}               # Agent 内部过程不上页面（负责人 11-27：界面只放人要做的事与结果）
_DROP_RESULTS = {"blocked", "denied", "error", "rejected"}
_SHOWN = ("deliverable", "section", "version", "from_phase", "to_phase", "kind", "revision")

# SOURCES：时间线的数据来源，按时间合并成同形条目。全景修订上线后在这里并入。
SOURCES = ("audit", "member")


def _member_dup(row: AuditLog) -> bool:
    """成员维护、转交确认的审计条：时间线改由成员事件出（A225）。"""
    return row.action in member_events.MEMBER_AUDIT_ACTIONS or (
        row.action == "project.handover" and _detail(row).get("op") == "confirm")


def _visible(row: AuditLog) -> bool:
    return row.action not in _HIDDEN and row.action not in READ_ONLY and row.result not in _DROP_RESULTS \
        and not _member_dup(row)


def _detail(row: AuditLog) -> dict[str, Any]:
    try:
        d = json.loads(row.detail or "{}")
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


def _rule(row: AuditLog, d: dict[str, Any]) -> dict[str, str] | None:
    key = d.get("trigger") or row.action
    r = RULES.get(str(key))
    if not r:
        return None
    return {"code": str(key), **r, "version": str(d.get("rule_version") or r["version"])}


def _source(row: AuditLog, d: dict[str, Any], rule: dict | None) -> str:
    if d.get("agent"):
        return SOURCE_AGENT
    if row.actor == PLATFORM or rule or is_auto(row.action):
        return SOURCE_PLATFORM
    return SOURCE_HUMAN


def _item(row: AuditLog, names: dict[str, str]) -> dict[str, Any]:
    d = _detail(row)
    rule = _rule(row, d)
    source = _source(row, d, rule)
    who = "平台" if row.actor == PLATFORM else names.get(row.actor) or row.actor
    return {
        "id": row.id, "at": row.at, "action": row.action, "name": audit_names.name(row.action),
        "actor": who, "auto": source == SOURCE_PLATFORM, "object": str(d.get("deliverable") or ""),
        "detail": {k: d[k] for k in _SHOWN if d.get(k) not in (None, "")},
        "rule": rule, "marks": {"source": source},
    }


def timeline(db: Session, project_code: str, *, obj: str = "", before: int | None = None,
             limit: int = 30) -> dict[str, Any]:
    """按时间倒序取一页动态；obj 给交付件编号时只出该对象的。next_before 为 None 表示没有更早的了。

    多取一条可见记录判断是否还有更早的，末页不再给 next_before；本批扫满或按对象扫到下界时仍给 next_before 接着往下翻。
    """
    limit = max(1, min(limit, MAX_LIMIT))
    base = select(AuditLog.id).where(AuditLog.project_code == project_code)
    if before:
        base = base.where(AuditLog.id < before)
    q = select(AuditLog).where(AuditLog.project_code == project_code)
    if before:
        q = q.where(AuditLog.id < before)
    floor: int | None = None
    if obj:   # 交付件编号只由字母数字组成，按 JSON 片段预筛，命中后再精确比对；只扫最近 OBJ_SCAN_MAX 条
        floor = db.scalar(base.order_by(AuditLog.id.desc()).offset(OBJ_SCAN_MAX - 1).limit(1))
        if floor is not None:
            q = q.where(AuditLog.id >= floor)
        q = q.where(AuditLog.detail.contains(f'"deliverable": "{obj}"'))
    batch = (limit + 1) * SCAN_FACTOR
    rows = list(db.scalars(q.order_by(AuditLog.id.desc()).limit(batch)))
    picked: list[AuditLog] = []
    last: int | None = None
    for r in rows:
        if _visible(r) and (not obj or _detail(r).get("deliverable") == obj):
            if len(picked) == limit:          # 第 limit+1 条可见记录：确有更早的
                return _page(db, picked, picked[-1].id, project_code, obj, before)
            picked.append(r)
        last = r.id
    if len(rows) == batch:                    # 本批扫满还没凑够，从扫到的位置接着翻
        return _page(db, picked, last, project_code, obj, before)
    return _page(db, picked, floor, project_code, obj, before)   # 窗口内扫完；按对象被下界截住时从下界接着翻，否则到底了


def _page(db: Session, picked: list[AuditLog], next_before: int | None, project_code: str, obj: str,
          before: int | None) -> dict[str, Any]:
    actors = {r.actor for r in picked if r.actor != PLATFORM}
    names = {u.username: u.display_name for u in db.scalars(select(User).where(User.username.in_(actors)))
             if u.display_name} if actors else {}
    items = [_item(r, names) for r in picked]
    if not obj:                                # 成员事件只在项目级动态里出（不挂交付件）
        p = db.scalar(select(Project).where(Project.code == project_code))
        if p is not None:
            upper = db.scalar(select(AuditLog.at).where(AuditLog.id == before)) if before else None
            lower = db.scalar(select(AuditLog.at).where(AuditLog.id == next_before)) if next_before else None
            extra = member_events.timeline_items(db, p, lower, upper, names)
            if extra:
                items = sorted(items + extra, key=lambda i: _ts(i["at"]), reverse=True)
    return {"items": items, "next_before": next_before}


def _ts(at: Any) -> float:
    """审计与成员事件的时间可能一个带时区一个不带（SQLite），统一按 UTC 比较。"""
    return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).timestamp()


def signed_version(db: Session, d: Any, seq: int) -> int | None:
    """已签署交付件某章签署时的版本号（最近一次签署记录的快照）；未签署或无记录返回 None。"""
    if d.status != "signed":
        return None
    v = db.scalar(select(SignOff.versions).where(SignOff.deliverable_id == d.id, SignOff.action == "sign")
                  .order_by(SignOff.id.desc()).limit(1))
    got = (v or {}).get(str(seq))
    return int(got) if got is not None else None


def section_marks(agent_code: str, sources: dict | None, signed: bool) -> dict[str, str]:
    """章节某一版本的产出标识：来源（Agent / 人工）、依据（有引用且都核对得上）、待人确认（Agent 写的、这一版未经签署）。

    signed 只对“签署时那一版”为真（signed_version 比对），历史版本和签后草稿仍标待确认（#1478）。
    """
    sources = sources or {}
    counts = sources.get("counts") or {}
    cited = counts.get("evidence", 0) + counts.get("knowledge", 0) > 0 and not sources.get("unresolved")
    out = {"source": SOURCE_AGENT if agent_code else SOURCE_HUMAN, "basis": BASIS_CITED if cited else BASIS_MISSING}
    if agent_code:
        out["confirm"] = CONFIRM_DONE if signed else CONFIRM_PENDING
    return out
