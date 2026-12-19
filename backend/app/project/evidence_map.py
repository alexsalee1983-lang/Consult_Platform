"""六期 E5（issue 1514）：调研准备 › 信息源地图（取证计划的矩阵视图；总成 v3.5 5.12.2、5.13.2，附录 B #17、#18）。

- 列：项目全景 › 干系人里在用的部门（source_map.departments；停用的不出列）。列头只放部门名，
  接口人与联系方式在发放页签（读同一处干系人），不进矩阵。部门只在全景组织架构增删（矩阵“+ 部门”跳转）。
- 行：调研准备问卷清单（survey_prep_items，kind=question）里的控制项；增删行只走全景 › 变更，
  矩阵里只能把某行标“不适用”并写理由（适用性例外，留痕）。
- 格子（程序推算，可复现）：某部门对某控制项的取证方式——
  问 = 发给该部门、未作废的自评问卷包里有该控制项的题；答案按渠道再补：客户自评 → 问，现场访谈 / 讨论 → 谈，资料预填 → 料。
  取证条数最多的部门为主责（并列取干系人顺序在前的），其余有取证的为印证。
- 每行五态：有冲突（答案矛盾）> 待追问（标了需补证）> 已证实（已确认 / 自动确认）> 已答未证（有答案未确认）> 待获取。
- 实时检查：没有任何部门 = 缺口（gap）；不足两个部门或没有主责 = few_depts。标了不适用的行不查。
- 标“不适用”：该控制项在用的题置 status=na（不再进问卷与导出，只认 active），写 survey_prep_changes
  （action=na，理由过机密级检测，candidate=none 不作题库候选）；恢复置回 active（action=na_undo）。
- 人改格（issue 1687，演示 v10 p59MxMine / p59MxRestore / p59MxReset）：上面推算的格 = Agent 版本（agent_role）；
  人可把某格改成主责 / 印证 / 无，留痕在 survey_prep_changes（item_id 取该控制项第一题，candidate=none）：
  action=cell（reason = "部门\t角色"）、cell_undo（reason = 部门，逐格恢复）、cell_reset（整表恢复），按编号顺序重放得现在的格；
  改回与 Agent 版本相同即视为恢复。实时检查按现在的格算；summary.edited = 我的改动格数。
审计只记控制项编号、题数与理由长度，不记理由原文（红线 4）。
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.db import utcnow
from ..models import Project, User
from ..models.survey import SelfEvalPack, SurveyAnswer, SurveyPrepChange, SurveyPrepItem
from . import source_map, survey_prep

STATES = (("todo", "待获取"), ("answered", "已答未证"), ("proven", "已证实"), ("conflict", "有冲突"),
          ("followup", "待追问"))
WAY_ORDER = ("问", "谈", "看", "料", "验")
CHANNEL_WAY = {"self": "问", "onsite": "谈", "discussion": "谈", "prefill": "料"}
DEAD_PACKS = ("superseded",)
NA = "na"
ROLES = ("lead", "witness", "")
CELL_ACTS = ("cell", "cell_undo", "cell_reset")
MAX_REASON = survey_prep.MAX_REASON


def _dept_of(role: str, names: list[str]) -> str:
    for n in names:
        if source_map.role_matches(role, n, names):
            return n
    return ""


def _rows(db: Session, project: Project) -> list[SurveyPrepItem]:
    return [it for it in survey_prep.items(db, project, "question") if it.status in ("active", NA) and it.control]


def _state(answers: list[SurveyAnswer]) -> str:
    live = [a for a in answers if a.fact_status != "superseded"]
    if any(a.conflict for a in live):
        return "conflict"
    if any(a.fact_status == "evidence" for a in live):
        return "followup"
    if any(a.fact_status in ("confirmed", "auto") for a in live):
        return "proven"
    return "answered" if live else "todo"


def view(db: Session, project: Project) -> dict[str, Any]:
    names = [d["name"] for d in source_map.departments(db, project) if d["active"]]
    items = _rows(db, project)
    ctl_of = {it.code: it.control for it in items}
    order: dict[str, dict[str, Any]] = {}
    for it in sorted(items, key=lambda x: (x.control, x.code)):
        r = order.setdefault(it.control, {"control": it.control, "domain": it.domain, "questions": 0, "na": True,
                                          "na_reason": ""})
        if it.status == "active":
            r["questions"] += 1
            r["na"] = False
        elif not r["na_reason"]:
            r["na_reason"] = it.delete_reason
    for r in order.values():
        if not r["na"]:
            r["na_reason"] = ""
    ways: dict[tuple[str, str], dict[str, int]] = {}

    def add(ctl: str, dept: str, way: str) -> None:
        if ctl in order and dept:
            w = ways.setdefault((ctl, dept), {})
            w[way] = w.get(way, 0) + 1

    for p in db.scalars(select(SelfEvalPack).where(SelfEvalPack.project_id == project.id,
                                                   SelfEvalPack.status.not_in(DEAD_PACKS))):
        dept = _dept_of(p.respondent_role or "", names)
        for ctl in {ctl_of[q] for q in p.qids or [] if q in ctl_of}:
            add(ctl, dept, "问")
    answers = list(db.scalars(select(SurveyAnswer).where(SurveyAnswer.project_id == project.id)))
    by_ctl: dict[str, list[SurveyAnswer]] = {}
    for a in answers:
        ctl = ctl_of.get(a.qid) or a.control
        by_ctl.setdefault(ctl, []).append(a)
        if a.fact_status != "superseded":
            add(ctl, _dept_of(a.respondent_role or "", names), CHANNEL_WAY.get(a.channel or "", "谈"))
    rows = []
    mine = overrides(db, project)
    edited = 0
    for ctl, r in order.items():
        weight = {n: sum(ways.get((ctl, n), {}).values()) for n in names}
        lead = max(names, key=lambda n: weight[n]) if any(weight.values()) else ""
        cells = []
        for n in names:
            agent = "lead" if n == lead else ("witness" if weight[n] else "")
            role = mine.get((ctl, n), agent)
            cells.append({"dept": n, "role": role, "agent_role": agent, "edited": role != agent,
                          "ways": [w for w in WAY_ORDER if w in ways.get((ctl, n), {})]})
            edited += role != agent and not r["na"]
        got = sum(1 for x in cells if x["role"])
        check = "" if r["na"] else ("gap" if not got else ("few_depts" if got < 2 else ""))
        rows.append({**r, "cells": cells, "state": _state(by_ctl.get(ctl, [])), "check": check})
    live = [r for r in rows if not r["na"]]
    return {"departments": names,
            "rows": rows,
            "states": [{"key": k, "name": n, "n": sum(1 for r in live if r["state"] == k)} for k, n in STATES],
            "summary": {"rows": len(rows), "gaps": sum(1 for r in live if r["check"] == "gap"),
                        "few_depts": sum(1 for r in live if r["check"] == "few_depts"),
                        "na": len(rows) - len(live), "edited": edited}}


def overrides(db: Session, project: Project) -> dict[tuple[str, str], str]:
    """按编号顺序重放人改格留痕，得（控制项, 部门）→ 人改的角色。"""
    ctl_of = {it.id: it.control for it in _rows(db, project)}
    out: dict[tuple[str, str], str] = {}
    for ch in db.scalars(select(SurveyPrepChange).where(SurveyPrepChange.project_id == project.id,
                                                        SurveyPrepChange.action.in_(CELL_ACTS))
                         .order_by(SurveyPrepChange.id)):
        if ch.action == "cell_reset":
            out.clear()
            continue
        ctl = ctl_of.get(ch.item_id)
        if ctl is None:
            continue
        dept, _, role = ch.reason.partition("\t")
        if ch.action == "cell":
            out[(ctl, dept)] = role
        else:
            out.pop((ctl, dept), None)
    return out


def _items_of(db: Session, project: Project, control: str) -> list[SurveyPrepItem]:
    its = [it for it in _rows(db, project) if it.control == control]
    if not its:
        raise survey_prep.PrepError(404, "问卷清单里没有这个控制项")
    return its


def _log(db: Session, user: User, project: Project, it: SurveyPrepItem, action: str, reason: str = "") -> None:
    db.add(SurveyPrepChange(project_id=project.id, item_id=it.id, action=action, reason=reason,
                            text_length=len(it.text), text_hash=survey_prep._hash(it.text), candidate="none",
                            actor=user.username, created_at=utcnow()))


def mark_na(db: Session, user: User, project: Project, control: str, reason: str) -> dict[str, Any]:
    reason = (reason or "").strip()
    if not reason:
        raise survey_prep.PrepError(422, "标不适用要写理由")
    if len(reason) > MAX_REASON:
        raise survey_prep.PrepError(422, f"理由不超过 {MAX_REASON} 字")
    its = _items_of(db, project, control)
    live = [it for it in its if it.status == "active"]
    if not live:
        raise survey_prep.PrepError(409, "这一行已经标了不适用")
    survey_prep._check_text(db, user, project, reason, "不适用理由")
    for it in live:
        it.status, it.delete_reason, it.updated_by, it.updated_at = NA, reason, user.username, utcnow()
        _log(db, user, project, it, "na", reason)
    survey_prep._audit(db, user, project, "map_na", control=control, items=len(live), reason_length=len(reason))
    db.commit()
    return view(db, project)


def _cell_of(db: Session, project: Project, control: str, dept: str) -> tuple[SurveyPrepItem, dict[str, Any]]:
    its = _items_of(db, project, control)
    if not any(it.status == "active" for it in its):
        raise survey_prep.PrepError(409, "这一行标了不适用，先恢复适用再改格")
    row = next(r for r in view(db, project)["rows"] if r["control"] == control)
    cell = next((x for x in row["cells"] if x["dept"] == dept), None)
    if cell is None:
        raise survey_prep.PrepError(422, "矩阵里没有这个部门（部门在项目全景 › 组织架构增删）")
    return its[0], cell


def set_cell(db: Session, user: User, project: Project, control: str, dept: str, role: str) -> dict[str, Any]:
    if role not in ROLES:
        raise survey_prep.PrepError(422, "格子只能是主责、印证或无")
    it, cell = _cell_of(db, project, control, dept)
    if role == cell["role"]:
        return view(db, project)
    back = role == cell["agent_role"]
    db.add(SurveyPrepChange(project_id=project.id, item_id=it.id, action="cell_undo" if back else "cell",
                            reason=dept if back else f"{dept}\t{role}", candidate="none", actor=user.username,
                            created_at=utcnow()))
    survey_prep._audit(db, user, project, "map_cell", control=control, dept=dept, role=role or "none")
    db.commit()
    return view(db, project)


def restore_cell(db: Session, user: User, project: Project, control: str, dept: str) -> dict[str, Any]:
    it, cell = _cell_of(db, project, control, dept)
    if not cell["edited"]:
        raise survey_prep.PrepError(409, "这一格就是 Agent 版本，不用恢复")
    db.add(SurveyPrepChange(project_id=project.id, item_id=it.id, action="cell_undo", reason=dept,
                            candidate="none", actor=user.username, created_at=utcnow()))
    survey_prep._audit(db, user, project, "map_cell_undo", control=control, dept=dept)
    db.commit()
    return view(db, project)


def reset_cells(db: Session, user: User, project: Project) -> dict[str, Any]:
    n = view(db, project)["summary"]["edited"]
    its = _rows(db, project)
    if not n or not its:
        raise survey_prep.PrepError(409, "没有改过的格，矩阵就是 Agent 版本")
    db.add(SurveyPrepChange(project_id=project.id, item_id=its[0].id, action="cell_reset", candidate="none",
                            actor=user.username, created_at=utcnow()))
    survey_prep._audit(db, user, project, "map_reset", cells=n)
    db.commit()
    return view(db, project)


def undo_na(db: Session, user: User, project: Project, control: str) -> dict[str, Any]:
    its = [it for it in _items_of(db, project, control) if it.status == NA]
    if not its:
        raise survey_prep.PrepError(409, "这一行没有标不适用")
    for it in its:
        it.status, it.delete_reason, it.updated_by, it.updated_at = "active", "", user.username, utcnow()
        _log(db, user, project, it, "na_undo")
    survey_prep._audit(db, user, project, "map_na_undo", control=control, items=len(its))
    db.commit()
    return view(db, project)
