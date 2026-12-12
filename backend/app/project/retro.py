"""#1339（六期，迁移 0096）：收尾 › 复盘与沉淀的三问、团队补充、后续机会，收尾 › 归档的生成归档包（54-v4 f-retro、f-archive）。

1. 三问（项目经理填）：diff 哪里和预期不一样（按复盘数字预填，可改）/ keep 做得好下次保持 / next 下次怎么做（会变成候选）。
   团队各补一条（team）：项目经理填过三问后，未补的成员“我的任务”出一张 retro_team 卡；复盘提交或跳过后不再收。
   提交知识中心（closeout.submit）时三问与团队补充一并拼进投料，照常换项目代号、过机密级检测。
2. 后续机会：只记机会名和规模（不带客户原文，过机密级检测）；项目经理确认后转商务（status=handed），转后不能删。
3. 归档包：项目经理生成（后台任务），终版交付件（已签署的 Word）、签字页登记、外发登记、验收对照表打成一个 zip，
   不含访谈纪要、客户原始资料、内部记录。存项目区对象存储 {代号}/archive/，随项目删除——Q9（法务）未定前
   归档包同样受保留期和删除约定管理，不另行留存。
审计只记长度、条数、大小与哈希，不记原文。写操作只给本项目项目经理（团队补充给本人）；非成员 404 由接口层兜底。
"""
from __future__ import annotations

import csv
import hashlib
import io
import zipfile
from datetime import date, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import SessionLocal, utcnow
from ..core.permissions import PROJECT_MANAGER, membership
from ..models import Deliverable, FollowupOpportunity, Job, Project, ProjectMember, RetroAnswer, User
from ..services import guard, jobs, storage

QUESTIONS = {"diff": "哪里和预期不一样", "keep": "做得好、下次保持", "next": "下次怎么做（会变成候选）"}
TEAM = "team"
TEXT_MAX, NAME_MAX, SCALE_MAX, OPP_MAX = 500, 100, 50, 20
JOB_ARCHIVE = "closeout.archive"
ARCHIVE_EXCLUDES = "不含：访谈纪要、客户原始资料、内部记录"
ARCHIVE_NOTE = "终版交付件含客户信息，公司能否留存、留存多久要与告知书承诺一致（Q9 待法务）；在此之前，归档包同样受保留期和删除约定管理。"


class RetroError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


def _manager(db: Session, user: User, p: Project, action: str) -> None:
    m = membership(db, p.id, user.id)
    if m is None or m.project_role != PROJECT_MANAGER:
        audit.record(db, actor=user.username, action=action, result="denied", project_code=p.code,
                     reason="not_manager")
        db.commit()
        raise RetroError(403, "只有本项目的项目经理能做")
    if p.deleted_at is not None:
        raise RetroError(409, "项目资料已删除")


def _open(p: Project) -> None:
    if p.retro_state:
        raise RetroError(409, "结项复盘已提交或已跳过，不再修改")


def _clean(db: Session, user: User, p: Project, action: str, text: str, limit: int, what: str) -> str:
    text = " ".join(text.split()) if "\n" not in text else text.strip()
    if len(text) > limit:
        raise RetroError(422, f"{what}最多 {limit} 字")
    if text and guard.check(text).blocked:
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=p.code,
                     reason="guard", length=len(text))
        db.commit()
        raise RetroError(422, f"{what}里有机密级内容，请删改后再保存")
    return text


# ---- 三问与团队补充 ----

def prefill(db: Session, p: Project) -> str:
    """“哪里和预期不一样”的预填：复盘数字（周期、人日、变更单、签字前改动率），只出数字。"""
    from . import closeout, plan_mandays

    s = closeout.retro_summary(db, p)
    c, co, er = s["cycle"], s["change_orders"], s["edit_rate"]
    parts = [f"周期实际 {c['actual_days']} 天、计划 {c['planned_days']} 天"
             + (f"（{'超' if c['delta_days'] > 0 else '提前'} {abs(c['delta_days'])} 天）" if c["delta_days"] else "")]
    used = sum(plan_mandays.logged_days(db, p, plan_mandays.monday(date.today()) + timedelta(days=7)).values())
    plan = s["mandays"]["base"] + s["mandays"]["changes"]
    if plan:
        parts.append(f"人日已用 {plan_mandays._num(used)} / 计划 {plan_mandays._num(plan)}")
    if co["total"]:
        parts.append(f"变更单 {co['total']} 张（已生效 {co['effective']}）")
    if er["rate"] is not None:
        parts.append(f"签字前改动率 {round(er['rate'] * 100)}%")
    return "；".join(parts) + "。"


def _rows(db: Session, p: Project) -> list[RetroAnswer]:
    return list(db.scalars(select(RetroAnswer).where(RetroAnswer.project_id == p.id).order_by(RetroAnswer.id)))


def _team_members(db: Session, p: Project) -> list[str]:
    return list(db.scalars(select(User.username).join(ProjectMember, ProjectMember.user_id == User.id).where(
        ProjectMember.project_id == p.id, ProjectMember.project_role != PROJECT_MANAGER).order_by(User.username)))


def answers(db: Session, p: Project, user: User) -> dict:
    rows = _rows(db, p)
    pm = {r.question: r for r in rows if r.question in QUESTIONS}
    team = {r.username: r for r in rows if r.question == TEAM}
    m = membership(db, p.id, user.id)
    is_pm = m is not None and m.project_role == PROJECT_MANAGER
    members = _team_members(db, p)
    return {"questions": [{"key": k, "name": n, "text": pm[k].text if k in pm else "",
                           "by": pm[k].username if k in pm else "", "at": pm[k].updated_at.isoformat() if k in pm else None}
                          for k, n in QUESTIONS.items()],
            "prefill_diff": prefill(db, p), "started": bool(pm),
            "team": [{"username": u, "text": team[u].text if u in team else "",
                      "at": team[u].updated_at.isoformat() if u in team else None, "done": u in team}
                     for u in sorted(set(members) | set(team))],
            "pending": [u for u in members if u not in team],
            "mine": team[user.username].text if user.username in team else "",
            "can_edit": is_pm and not p.retro_state and p.deleted_at is None,
            "can_supplement": m is not None and not is_pm and not p.retro_state and p.deleted_at is None,
            "closed": bool(p.retro_state), "limit": TEXT_MAX}


def _upsert(db: Session, p: Project, username: str, question: str, text: str) -> None:
    row = db.scalars(select(RetroAnswer).where(RetroAnswer.project_id == p.id, RetroAnswer.username == username,
                                               RetroAnswer.question == question)).first()
    if not text:
        if row is not None:
            db.delete(row)
        return
    if row is None:
        row = RetroAnswer(project_id=p.id, username=username, question=question, text=text)
        db.add(row)
    else:
        row.text = text
    row.updated_at = utcnow()


def save_answers(db: Session, user: User, p: Project, values: dict[str, str]) -> dict:
    """项目经理保存三问（空串即清空该问）；只改传了的问。"""
    action = "project.retro_answers"
    _manager(db, user, p, action)
    if unknown := set(values) - set(QUESTIONS):
        raise RetroError(422, f"没有这一问：{sorted(unknown)[0]}")
    clean = {k: _clean(db, user, p, action, v, TEXT_MAX, QUESTIONS[k]) for k, v in values.items()}
    _open(p)
    for k, v in clean.items():
        # 同一问只留一份（项目经理换人时覆盖前任的回答）
        db.execute(delete(RetroAnswer).where(RetroAnswer.project_id == p.id, RetroAnswer.question == k,
                                             RetroAnswer.username != user.username))
        _upsert(db, p, user.username, k, v)
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code,
                 lengths={k: len(v) for k, v in clean.items()})
    db.commit()
    return answers(db, p, user)


def save_team(db: Session, user: User, p: Project, text: str) -> dict:
    """团队成员补一条（项目经理填三问，不走这里）；空串即撤回。"""
    action = "project.retro_team"
    m = membership(db, p.id, user.id)
    if m is None:
        raise RetroError(404, "项目不存在")
    if m.project_role == PROJECT_MANAGER:
        raise RetroError(409, "项目经理请直接填三问")
    if p.deleted_at is not None:
        raise RetroError(409, "项目资料已删除")
    _open(p)
    text = _clean(db, user, p, action, text, TEXT_MAX, "补充")
    _upsert(db, p, user.username, TEAM, text)
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, length=len(text))
    db.commit()
    return answers(db, p, user)


def submission_sections(db: Session, p: Project) -> list[tuple[str, str]]:
    """提交知识中心时拼进投料的段落（标题, 正文）；正文未换代号，由 closeout.submit 统一去标识、过检测。"""
    rows = _rows(db, p)
    pm = {r.question: r.text for r in rows if r.question in QUESTIONS}
    out = [(QUESTIONS[k], pm[k]) for k in QUESTIONS if pm.get(k)]
    team = [r.text for r in rows if r.question == TEAM and r.text]
    if team:
        out.append(("团队补充", "\n".join(f"- {t}" for t in team)))
    return out


def team_pending(db: Session, user: User, project_ids: set[int]) -> list[int]:
    """我的任务用：这些项目里项目经理已填三问、我还没补、复盘未提交 / 跳过的项目（调用方已排除我是项目经理的项目）。"""
    if not project_ids:
        return []
    started = set(db.scalars(select(RetroAnswer.project_id).where(
        RetroAnswer.project_id.in_(project_ids), RetroAnswer.question.in_(list(QUESTIONS))).distinct()))
    if not started:
        return []
    done = set(db.scalars(select(RetroAnswer.project_id).where(
        RetroAnswer.project_id.in_(started), RetroAnswer.username == user.username, RetroAnswer.question == TEAM)))
    return sorted(db.scalars(select(Project.id).where(
        Project.id.in_(started - done), Project.deleted_at.is_(None),
        Project.retro_state == "")))


# ---- 后续机会 ----

def opp_out(o: FollowupOpportunity) -> dict:
    return {"id": o.id, "name": o.name, "scale": o.scale, "status": o.status,
            "status_name": "已转商务" if o.status == "handed" else "待确认",
            "created_by": o.created_by, "created_at": o.created_at.isoformat(),
            "handed_by": o.handed_by, "handed_at": o.handed_at.isoformat() if o.handed_at else None}


def opportunities(db: Session, p: Project, user: User) -> dict:
    m = membership(db, p.id, user.id)
    rows = db.scalars(select(FollowupOpportunity).where(FollowupOpportunity.project_id == p.id)
                      .order_by(FollowupOpportunity.id))
    return {"items": [opp_out(o) for o in rows], "note": "只记机会名和规模，不带客户原文",
            "can_edit": m is not None and m.project_role == PROJECT_MANAGER and p.deleted_at is None}


def add_opportunity(db: Session, user: User, p: Project, name: str, scale: str) -> dict:
    action = "project.opportunity_add"
    _manager(db, user, p, action)
    name = _clean(db, user, p, action, name, NAME_MAX, "机会名")
    scale = _clean(db, user, p, action, scale, SCALE_MAX, "规模")
    if not name:
        raise RetroError(422, "请写机会名")
    n = len(list(db.scalars(select(FollowupOpportunity.id).where(FollowupOpportunity.project_id == p.id))))
    if n >= OPP_MAX:
        raise RetroError(409, f"后续机会最多 {OPP_MAX} 条")
    o = FollowupOpportunity(project_id=p.id, name=name, scale=scale, status="draft", created_by=user.username,
                            handed_by="")
    db.add(o)
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, opportunity_id=o.id,
                 name_len=len(name), scale_len=len(scale))
    db.commit()
    return opp_out(o)


def _opp(db: Session, p: Project, oid: int) -> FollowupOpportunity:
    o = db.get(FollowupOpportunity, oid)
    if o is None or o.project_id != p.id:
        raise RetroError(404, "没有这条后续机会")
    return o


def hand_over(db: Session, user: User, p: Project, oid: int) -> dict:
    """项目经理确认后转商务；只改状态，平台不外发。"""
    action = "project.opportunity_handover"
    _manager(db, user, p, action)
    o = _opp(db, p, oid)
    if o.status != "handed":
        o.status, o.handed_by, o.handed_at = "handed", user.username, utcnow()
        audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, opportunity_id=o.id)
        db.commit()
    return opp_out(o)


def remove_opportunity(db: Session, user: User, p: Project, oid: int) -> None:
    action = "project.opportunity_remove"
    _manager(db, user, p, action)
    o = _opp(db, p, oid)
    if o.status == "handed":
        raise RetroError(409, "已转商务的机会不能删")
    db.delete(o)
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, opportunity_id=oid)
    db.commit()


# ---- 归档包 ----

def archive_key(p: Project, job_id: int) -> str:
    return f"{p.code}/archive/归档包-{job_id}.zip"


def _csv(header: list[str], rows: list[list]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return ("﻿" + buf.getvalue()).encode("utf-8")      # 带 BOM，Excel 直接打开不乱码


def build_archive(db: Session, user: User, p: Project) -> tuple[bytes, dict]:
    from . import acceptance_check, client_docs, client_files, export

    signed = [d for d in db.scalars(select(Deliverable).where(Deliverable.project_id == p.id)
                                    .order_by(Deliverable.code)) if d.status == "signed"]
    proofs = client_docs.list_proofs(db, p)
    exports = client_files.ledger(db, p)["exports"]
    kinds = {"scope": "范围确认单", "acceptance": "验收单"}
    buf = io.BytesIO()
    lines = [f"{p.code} · 交付归档包", f"生成：{utcnow().date().isoformat()} · {user.username}", ""]
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for d in signed:
            x = export.export_deliverable(db, user, p, d)
            z.writestr(f"终版交付件/{x.filename}", x.data)
        z.writestr("签字页登记.csv", _csv(["类别", "签字日期", "页数", "大小", "摘要哈希", "登记人"], [
            [kinds.get(x.kind, x.kind), x.signed_on.isoformat(), x.pages, x.size, x.sha256[:16], x.created_by]
            for x in proofs]))
        z.writestr("外发登记.csv", _csv(["类别", "引用", "版本", "大小", "摘要哈希", "导出编号", "导出人", "时间"], [
            [e["name"] or e["kind"], e["ref"], e["version"], e["size"], e["sha256"], e["export_id"], e["actor"], e["at"]]
            for e in exports]))
        z.writestr("验收对照表.docx", acceptance_check.export_docx(p, acceptance_check.table(db, p)))
        lines += [f"终版交付件 {len(signed)} 份", f"签字页登记 {len(proofs)} 份", f"外发登记 {len(exports)} 条",
                  "验收对照表 1 份", "", ARCHIVE_EXCLUDES, ARCHIVE_NOTE]
        z.writestr("清单.txt", "\n".join(lines) + "\n")
    data = buf.getvalue()
    return data, {"deliverables": len(signed), "sign_proofs": len(proofs), "exports": len(exports),
                  "size": len(data), "file_sha": hashlib.sha256(data).hexdigest()[:16]}


def request_archive(db: Session, user: User, p: Project) -> int:
    action = "closeout.archive"
    _manager(db, user, p, action)
    if not storage.enabled():
        raise RetroError(503, "对象存储未启用，不能生成归档包")
    if not any(d.status == "signed" for d in p.deliverables):
        raise RetroError(409, "还没有已签署的终版交付件")
    jid = jobs.enqueue(db, JOB_ARCHIVE, {"project_id": p.id, "actor": user.username}, created_by=user.username,
                       project_code=p.code, max_attempts=3)
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, job_id=jid)
    db.commit()
    return jid


@jobs.handler(JOB_ARCHIVE)
def _archive_job(payload: dict, ctx: jobs.JobContext) -> None:
    with SessionLocal() as db:
        p = db.get(Project, int(payload["project_id"]))
        user = db.scalar(select(User).where(User.username == str(payload.get("actor") or "")))
        if p is None or p.deleted_at is not None or user is None:
            return
        from .export import ExportError
        try:
            data, meta = build_archive(db, user, p)
        except ExportError as e:
            raise jobs.JobError(e.detail, retry=e.status >= 500) from e
        storage.put("project", archive_key(p, ctx.job_id), data, "application/zip")
        audit.record(db, actor=user.username, action="closeout.archive", result="done", project_code=p.code,
                     job_id=ctx.job_id, **meta)
        db.commit()


def archive_jobs(db: Session, p: Project) -> dict:
    rows = db.scalars(select(Job).where(Job.kind == JOB_ARCHIVE, Job.project_code == p.code).order_by(Job.id.desc())
                      .limit(5))
    return {"items": [{"job_id": j.id, "status": j.status, "by": j.created_by, "at": j.created_at.isoformat(),
                       "error": j.last_error if j.status == "failed" else ""} for j in rows],
            "contents": ["终版交付件", "签字页登记", "外发登记", "验收对照表"],
            "excludes": ARCHIVE_EXCLUDES, "note": ARCHIVE_NOTE}


def archive_job(db: Session, p: Project, job_id: int) -> Job:
    j = db.get(Job, job_id)
    if j is None or j.kind != JOB_ARCHIVE or j.project_code != p.code:
        raise RetroError(404, "没有这次归档包")
    return j


def delete_for_project(db: Session, pid: int) -> int:
    """项目删除时清掉三问、团队补充和后续机会；归档包在项目区前缀下，随对象存储一并删除。"""
    n = 0
    for m in (RetroAnswer, FollowupOpportunity):
        n += db.execute(delete(m).where(m.project_id == pid)).rowcount or 0
    return n
