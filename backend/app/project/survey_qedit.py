"""六期 A241：调研准备 › 问卷页签（页面上直接增删改与增量补发；总成 v3.5 5.13.2，演示 60-v10 `p59-survey-prep?tab=q`）。

建在 A105 工作清单（survey_prep_items，kind=question）之上，不另建题表：
- 按部门分页签（部门读项目全景 › 干系人，source_map.departments；没分部门的题在“未分部门”页签），一题一行，
  position 排序；行内改 题干 / 闭合选项 / 建议填写角色 / 跳题条件 / 所属部门，拖动排序（键盘 Alt+↑↓ 等价）。
- 加题三种：从题库挑（按本部门已挂检查点过滤，本部门无题时列全部）；让 Agent 按检查点出题（调研访谈 Agent 经
  agents/call.py → 网关，后台任务，行先显示“起草中”，结果为草稿行，顾问确认后生效）；手写（必须挂检查点，
  闭合选项按顺序锚定 1～n 级）。人改过的题 human=True 标“人改”（结项时作为题库候选，survey_prep_changes 照记）。
- 删题：该检查点只靠问卷取证（同检查点没有别的在用题走访谈 / 观察 / 资料渠道，答案池也没有访谈、资料来源）时先返回
  影响，前端弹“覆盖会下降，改成访谈吗？”三选：改成访谈（channel=evidence，转入访谈“要证据”，不再进问卷）/
  仍删除（写理由）/ 取消。
- 已发放后再改：发放记录 survey_q_issues（每部门 v1 全量）；之后改动的题 ver = 已发版本 + 1，页签头
  “v2 · 改动 N 题 · 只增量补发”；生成增量补发件只含改动的题（Excel 同 A107 版式，包号 = 部门码-v版本），
  导回按隐藏题号对位合并（merge_delta），未改题的已回答案保留，不整份重发。排序只改顺序不改题意，不算改动。
审计只记部门码、题号、字段名、版本、条数、长度与哈希，不记题面、选项与理由原文（红线 4）。
"""
from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import SessionLocal, aware, utcnow
from ..core.errors import ServiceError
from ..core.permissions import membership
from ..models import Project, User
from ..models.survey import SurveyAnswer, SurveyPrepItem, SurveyQIssue, SurveyQuestion
from ..services import gateway, guard, jobs
from . import client_excel, source_map, survey, survey_prep

ACTION = "survey.qedit"
JOB_KIND = "project.survey_q_draft"
AGENT = survey_prep.AGENT
NO_DEPT = ""
MAX_OPTIONS = 7
MAX_OPTION = 60
MAX_ROLE = 32
MAX_SKIP = 200
EVIDENCE = "evidence"                      # 改成访谈：转入访谈提纲“要证据”，不再进问卷
OTHER_WAYS = {"onsite", "discussion", "prefill", EVIDENCE}
LIVE = ("active", "drafting", "draft")


class QEditError(ServiceError, ValueError):
    pass


def dept_code(name: str) -> str:
    """部门码：按部门名派生（改顺序不变）；未分部门为 D-0000。"""
    return "D-" + (hashlib.sha256(name.encode("utf-8")).hexdigest()[:4].upper() if name else "0000")


def _audit(db: Session, user: User, project: Project, op: str, **kw: Any) -> None:
    audit.record(db, actor=user.username, action=ACTION, result="allowed", project_code=project.code, op=op, **kw)


def _blocked(db: Session, user: User, project: Project, text: str, what: str) -> None:
    hits = survey_prep.sensitive_ask(text)
    if hits:
        audit.record(db, actor=user.username, action=ACTION, result="blocked", project_code=project.code,
                     op=what, categories=hits, length=len(text))
        raise QEditError(422, f"{what}命中机密级检测或在索取机密级内容（{'、'.join(hits)}），没有保存")


# ---------- 读 ----------

def _bank(db: Session, codes: list[str]) -> dict[str, SurveyQuestion]:
    if not codes:
        return {}
    return {q.qid: q for q in db.scalars(select(SurveyQuestion).where(SurveyQuestion.qid.in_(codes)))}


def options_of(it: SurveyPrepItem, q: SurveyQuestion | None) -> list[dict]:
    if it.options is not None:
        return list(it.options)
    return [dict(o) for o in (q.options if q is not None else []) or []]


def anchor(labels: list[str]) -> list[dict]:
    """闭合选项按评分锚定：顺序即等级 1～n，键 A、B、C……（“不清楚”由导出统一追加，不在这里写）。"""
    clean = [str(x).strip() for x in labels if str(x).strip()]
    if len(clean) > MAX_OPTIONS:
        raise QEditError(422, f"闭合选项最多 {MAX_OPTIONS} 个")
    if any(len(x) > MAX_OPTION for x in clean):
        raise QEditError(422, f"每个选项不超过 {MAX_OPTION} 字")
    if len(set(clean)) != len(clean):
        raise QEditError(422, "选项不能重复")
    if len(clean) == 1:
        raise QEditError(422, "闭合选项至少两个（开放题不填选项）")
    return [{"key": chr(65 + i), "level": i + 1, "text": x} for i, x in enumerate(clean)]


def _versions(db: Session, project: Project) -> dict[str, int]:
    rows = db.execute(select(SurveyQIssue.dept, func.max(SurveyQIssue.version))
                      .where(SurveyQIssue.project_id == project.id).group_by(SurveyQIssue.dept))
    return {d: int(v) for d, v in rows}


def _rows(db: Session, project: Project) -> list[SurveyPrepItem]:
    q = select(SurveyPrepItem).where(SurveyPrepItem.project_id == project.id, SurveyPrepItem.kind == "question")
    return list(db.scalars(q.order_by(SurveyPrepItem.position, SurveyPrepItem.id)))


def _changed(it: SurveyPrepItem, issued: int) -> bool:
    return issued > 0 and it.ver > issued


def row_json(it: SurveyPrepItem, q: SurveyQuestion | None, issued: int = 0) -> dict:
    return {"id": it.id, "code": it.code, "origin": it.origin, "status": it.status, "control": it.control,
            "text": it.text, "kind": (q.kind if q is not None else ("closed" if it.options else "open")),
            "options": options_of(it, q), "role": it.role, "skip_if": it.skip_if, "dept": it.dept,
            "position": it.position, "human": it.human, "draft": it.status in ("drafting", "draft"),
            "drafting": it.status == "drafting", "changed": _changed(it, issued),
            "delete_reason": it.delete_reason}


def depts(db: Session, project: Project) -> list[str]:
    return [d["name"] for d in source_map.departments(db, project) if d["active"]]


def view(db: Session, project: Project) -> dict[str, Any]:
    """问卷页签：按部门的题、版本与增量计数。只列问卷题（改成访谈的、删掉的不列，删掉的另给条数）。"""
    names = depts(db, project)
    rows = _rows(db, project)
    bank = _bank(db, [it.code for it in rows])
    vers = _versions(db, project)
    tabs = names + ([NO_DEPT] if any(it.dept not in names and it.status in LIVE for it in rows) or not names else [])
    stale = _stale(db, project, tabs, names, rows)
    out = []
    for d in tabs:
        mine = [it for it in rows if (it.dept if it.dept in names else NO_DEPT) == d]
        issued = vers.get(d, 0)
        live = [it for it in mine if it.status in LIVE and it.channel != EVIDENCE]
        removed = [it for it in mine if _changed(it, issued) and (it.status == "deleted" or it.channel == EVIDENCE)]
        changed = sum(1 for it in live if _changed(it, issued) and it.status == "active") + len(removed)
        version = issued + 1 if issued and changed else max(issued, 1)
        label = (f"v{version} · 改动 {changed} 题 · 只增量补发" if issued and changed
                 else (f"v{issued} · 已发放" if issued else "v1 · 未发放"))
        out.append({"dept": d, "name": d or "未分部门", "code": dept_code(d), "issued": issued, "version": version,
                    "changed": changed, "label": label, "removed": [it.code for it in removed],
                    "stale": (stale[d] + (f"：改完只增量补发 v{issued + 1}" if issued else "：改完再发放")) if d in stale else "",
                    "rows": [row_json(it, bank.get(it.code), issued) for it in live]})
    return {"depts": out, "human": sum(1 for it in rows if it.human and it.status == "active")}


def _stale(db: Session, project: Project, tabs: list[str], names: list[str], rows: list[SurveyPrepItem]) -> dict[str, str]:
    """#2385（总成 2.12 ④）：范围变更纳入后受影响部门的问卷“需更新”；纳入后改过题或发放过即清（scope_ripple）。"""
    from . import scope_ripple
    touched: dict[str, datetime] = {}

    def seen(d: str, t: datetime | None) -> None:
        if t is not None and (d not in touched or aware(t) > aware(touched[d])):
            touched[d] = t
    has = set()
    for it in rows:
        d = it.dept if it.dept in names else NO_DEPT
        seen(d, it.updated_at)
        if it.status in LIVE and it.channel != EVIDENCE:
            has.add(d)
    for x in db.scalars(select(SurveyQIssue).where(SurveyQIssue.project_id == project.id)):
        seen(x.dept if x.dept in names else NO_DEPT, x.created_at)
    return scope_ripple.survey_stale(db, project, [d for d in tabs if d in has], touched)


# ---------- 改 ----------

def _get(db: Session, project: Project, item_id: int) -> SurveyPrepItem:
    it = survey_prep.get_item(db, project, item_id)
    if it.kind != "question":
        raise QEditError(422, "问卷页签只改问卷题")
    return it


def _touch(db: Session, project: Project, it: SurveyPrepItem, user: User) -> int:
    """记人改；已发放的部门把本题记入下一版（ver = 已发版本 + 1）。返回本次所属版本。"""
    issued = _versions(db, project).get(it.dept if it.dept in depts(db, project) else NO_DEPT, 0)
    it.human, it.updated_by, it.updated_at = True, user.username, utcnow()
    if issued:
        it.ver = issued + 1
    return it.ver or 1


def _end(db: Session, project: Project, dept: str) -> int:
    pos = [it.position for it in _rows(db, project) if it.dept == dept]
    return (max(pos) + 1) if pos else 0


def edit(db: Session, user: User, project: Project, item_id: int, fields: dict[str, Any]) -> SurveyPrepItem:
    """行内改：text / options（选项文字列表，按顺序锚定）/ role / skip_if / dept；只写给出的字段。"""
    it = _get(db, project, item_id)
    if it.status != "active":
        raise QEditError(409, "草稿先确认、删掉的先恢复再改")
    changed: list[str] = []
    if fields.get("text") is not None:
        text = str(fields["text"]).strip()
        if not text or len(text) > survey_prep.MAX_TEXT:
            raise QEditError(422, f"题干 1～{survey_prep.MAX_TEXT} 字")
        if text != it.text:
            _blocked(db, user, project, text, "题干")
            it.text = text
            changed.append("text")
    if fields.get("options") is not None:
        opts = anchor(list(fields["options"]))
        q = _bank(db, [it.code]).get(it.code)
        if [o["text"] for o in opts] != [str(o.get("text", "")) for o in options_of(it, q)]:
            _blocked(db, user, project, "\n".join(o["text"] for o in opts), "选项")
            it.options = opts
            changed.append("options")
    for key, limit in (("role", MAX_ROLE), ("skip_if", MAX_SKIP)):
        if fields.get(key) is not None:
            v = str(fields[key]).strip()
            if len(v) > limit:
                raise QEditError(422, f"{'建议填写角色' if key == 'role' else '跳题条件'}不超过 {limit} 字")
            if v != getattr(it, key):
                _blocked(db, user, project, v, "建议填写角色" if key == "role" else "跳题条件")
                setattr(it, key, v)
                changed.append(key)
    if fields.get("dept") is not None:
        d = str(fields["dept"]).strip()
        if d and d not in depts(db, project):
            raise QEditError(422, "部门不在项目全景 › 干系人里，先在全景加部门")
        if d != it.dept:
            it.dept, it.position = d, _end(db, project, d)
            changed.append("dept")
    if not changed:
        return it
    if it.rewritten:
        it.rewritten = False
    ver = _touch(db, project, it, user)
    survey_prep._log(db, user, project, it, "edit")
    _audit(db, user, project, "edit", dept=dept_code(it.dept), item=it.code, fields=changed, version=ver,
           length=len(it.text))
    db.commit()
    return it


def reorder(db: Session, user: User, project: Project, dept: str, ids: list[int]) -> dict[str, Any]:
    """拖动排序：给出本部门题的新顺序（可只给在列的题）；只改顺序，不改题意，不进增量补发。"""
    rows = {it.id: it for it in _rows(db, project) if it.dept == dept and it.status in LIVE}
    if not ids or len(set(ids)) != len(ids) or any(i not in rows for i in ids):
        raise QEditError(422, "排序只能给本部门在列的题，且不重复")
    rest = [it for it in sorted(rows.values(), key=lambda x: (x.position, x.id)) if it.id not in set(ids)]
    for n, it in enumerate([rows[i] for i in ids] + rest):
        it.position = n
    _audit(db, user, project, "reorder", dept=dept_code(dept), items=len(ids))
    db.commit()
    return view(db, project)


def bank_for(db: Session, project: Project, dept: str, keyword: str = "") -> list[dict]:
    """从题库挑：按本部门已挂检查点过滤；本部门还没有题时列本产品全部候选。"""
    mine = {c for it in _rows(db, project) if it.dept == dept and it.status in LIVE for c in it.control.split(",") if c}
    cands = survey_prep.bank_candidates(db, project, keyword, limit=200)
    if mine:
        cands = [c for c in cands if set(c["control"].split(",")) & mine]
    return cands[:50]


def add_bank(db: Session, user: User, project: Project, dept: str, qid: str) -> SurveyPrepItem:
    _check_dept(db, project, dept)
    it = survey_prep.add(db, user, project, "question", qid=qid)
    q = _bank(db, [qid]).get(qid)
    it.dept, it.position = dept, _end(db, project, dept)
    it.role = str(survey.question_meta(q).get("role") or "")[:MAX_ROLE] if q is not None else ""
    ver = _touch(db, project, it, user)
    it.human = False                                 # 题库原题，来源“题库”，不算人改
    _audit(db, user, project, "add_bank", dept=dept_code(dept), item=it.code, version=ver)
    db.commit()
    return it


def add_manual(db: Session, user: User, project: Project, dept: str, text: str, control: str,
               options: list[str] | None = None, role: str = "", skip_if: str = "") -> SurveyPrepItem:
    """手写：必须挂检查点（不挂检查点的通用题拦截），闭合选项按顺序锚定。来源“新生成”，标“人改”。"""
    _check_dept(db, project, dept)
    if not (control or "").strip():
        raise QEditError(422, "手写题必须挂检查点（不挂检查点的通用题不收）")
    opts = anchor(options or []) if options else None
    if len(role.strip()) > MAX_ROLE or len(skip_if.strip()) > MAX_SKIP:
        raise QEditError(422, "建议填写角色、跳题条件过长")
    extra = "\n".join([*(o["text"] for o in opts or []), role, skip_if])
    if extra.strip():
        _blocked(db, user, project, extra, "新题")
    it = survey_prep.add(db, user, project, "question", text=text, control=control)
    it.dept, it.position, it.options = dept, _end(db, project, dept), opts
    it.role, it.skip_if = role.strip(), skip_if.strip()
    ver = _touch(db, project, it, user)
    _audit(db, user, project, "add_manual", dept=dept_code(dept), item=it.code, control=control.strip()[:64],
           version=ver, length=len(it.text))
    db.commit()
    return it


def _check_dept(db: Session, project: Project, dept: str) -> None:
    if dept and dept not in depts(db, project):
        raise QEditError(422, "部门不在项目全景 › 干系人里，先在全景加部门")


# ---------- Agent 按检查点出题（后台） ----------

TASK = """

---

## 本次任务：按检查点出一道问卷闭合题（平台 A241）

为下面检查点出一道给客户部门填写的闭合题：一题只问一件事，口语、具体；选项 3～5 个，从低到高排列（第一个最差、
最后一个最好），每个选项写成可观察的状态。不得索取口令、密钥、IP 规划、完整拓扑、漏洞细节、个人信息或业务数据样本；
不写任何结论性用语。只输出一个 JSON 对象：{"text": "题干", "options": ["选项1", "选项2", "选项3"], "role": "建议填写角色"}
"""


def draft_agent(db: Session, user: User, project: Project, dept: str, control: str) -> SurveyPrepItem:
    """让 Agent 出题：先插一行“起草中”，后台任务写成草稿，顾问确认后生效。"""
    _check_dept(db, project, dept)
    control = (control or "").strip()
    if not control or len(control) > 64:
        raise QEditError(422, "先选检查点")
    if guard.check(control).blocked:
        raise QEditError(422, "检查点编号命中机密级检测")
    code = "A-" + hashlib.sha256(f"{project.id}:{control}:{utcnow().isoformat()}".encode()).hexdigest()[:8].upper()
    it = SurveyPrepItem(project_id=project.id, kind="question", code=code, origin="custom", status="drafting",
                        control=control, domain="Agent 出题", text="起草中", dept=dept,
                        position=_end(db, project, dept), updated_by=user.username,
                        created_at=utcnow(), updated_at=utcnow())
    db.add(it)
    db.flush()
    job = jobs.enqueue(db, JOB_KIND, {"project": project.code, "user": user.username, "item": it.id},
                       created_by=user.username, project_code=project.code, max_attempts=2)
    _audit(db, user, project, "draft", dept=dept_code(dept), control=control, job=job,
           input_hash=hashlib.sha256(control.encode()).hexdigest())
    db.commit()
    return it


def run_draft(db: Session, user: User, project: Project, item_id: int) -> dict:
    from ..agents import call
    it = _get(db, project, item_id)
    if it.status != "drafting":
        return {"drafted": 0}
    msg = f"行业：{project.industry or '未填'}\n部门：{it.dept or '未分部门'}\n检查点：{it.control}"
    res = call.call(db, AGENT, msg, actor=user.username, extra=TASK, project=project, parse=call.json_object)
    data = res.data or {}
    text = str(data.get("text") or "").strip()
    try:
        opts = anchor([str(x) for x in data.get("options") or []]) if data.get("options") else None
    except QEditError:
        opts = None
    body = "\n".join([text, *(o["text"] for o in opts or [])])
    if not text or len(text) > survey_prep.MAX_TEXT or survey_prep.sensitive_ask(body):
        it.status, it.delete_reason, it.text = "deleted", "Agent 出题未通过检查，请换检查点或手写", "（Agent 出题未通过）"
        db.commit()
        return {"drafted": 0, "rejected": 1}
    it.text, it.options, it.status = text, opts, "draft"
    it.role = str(data.get("role") or "").strip()[:MAX_ROLE]
    if survey_prep.sensitive_ask(it.role):
        it.role = ""
    it.updated_by, it.updated_at = "agent", utcnow()
    db.commit()
    return {"drafted": 1, "demo": bool(res.completion.demo)}


@jobs.handler(JOB_KIND)
def _job(payload: dict, ctx: jobs.JobContext) -> None:
    from ..agents import call
    with SessionLocal() as db:
        project = db.scalar(select(Project).where(Project.code == payload.get("project", "")))
        user = db.scalar(select(User).where(User.username == payload.get("user", "")))
        if project is None or user is None or not user.is_active or membership(db, project.id, user.id) is None:
            raise jobs.JobError("发起人已不是项目成员或项目不存在", retry=False)
        try:
            out = run_draft(db, user, project, int(payload.get("item") or 0))
        except (gateway.GatewayError, call.OutputInvalid, call.AgentUnavailable, call.QualificationBlocked) as e:
            db.rollback()
            it = db.get(SurveyPrepItem, int(payload.get("item") or 0))
            if it is not None and it.status == "drafting":
                it.status, it.delete_reason = "deleted", "Agent 出题失败，请稍后重试或手写"
            audit.record(db, actor=user.username, action=ACTION, result="error", project_code=project.code,
                         op="draft", reason=type(e).__name__)
            db.commit()
            raise jobs.JobError(f"Agent 出题失败（{type(e).__name__}），可手写", retry=False) from e
        _audit(db, user, project, "draft_done", **out)
        db.commit()


def confirm_draft(db: Session, user: User, project: Project, item_id: int, accept: bool) -> SurveyPrepItem:
    """确认 Agent 草稿：生效（来源“新生成”，标人改）或放弃（删除，理由“放弃 Agent 草稿”）。"""
    it = _get(db, project, item_id)
    if it.status != "draft":
        raise QEditError(409, "这一行不是待确认的草稿")
    if accept:
        it.status = "active"
        ver = _touch(db, project, it, user)
        survey_prep._log(db, user, project, it, "add")
    else:
        it.status, it.delete_reason, it.updated_by, it.updated_at = "deleted", "放弃 Agent 草稿", user.username, utcnow()
        ver = 0
    _audit(db, user, project, "confirm" if accept else "discard", dept=dept_code(it.dept), item=it.code, version=ver)
    db.commit()
    return it


# ---------- 删题与覆盖影响 ----------

def impact(db: Session, project: Project, item_id: int) -> dict[str, Any]:
    """删题影响：该检查点是否只靠问卷取证（同检查点别的在用题、答案池都没有访谈 / 观察 / 资料渠道）。"""
    it = _get(db, project, item_id)
    ctrls = [c for c in it.control.split(",") if c]
    others = [x for x in _rows(db, project) if x.id != it.id and x.status == "active"
              and set(x.control.split(",")) & set(ctrls)]
    ways = {x.channel for x in others} | {
        a.channel for a in db.scalars(select(SurveyAnswer).where(SurveyAnswer.project_id == project.id,
                                                                SurveyAnswer.control.in_(ctrls or [""])))}
    only = bool(ctrls) and not (ways & OTHER_WAYS) and it.channel not in OTHER_WAYS and not any(
        x.channel in ("self", "") for x in others)
    return {"id": it.id, "code": it.code, "control": it.control, "questionnaire_only": only,
            "prompt": "覆盖会下降，改成访谈吗？" if only else ""}


def remove(db: Session, user: User, project: Project, item_id: int, choice: str, reason: str = "") -> dict[str, Any]:
    """删题：choice=interview 改成访谈（转入访谈“要证据”，不再进问卷）；choice=delete 仍删除（写理由）。"""
    it = _get(db, project, item_id)
    if it.status not in ("active", "draft"):
        raise QEditError(409, "这一行已不在问卷里")
    issued = _versions(db, project).get(it.dept if it.dept in depts(db, project) else NO_DEPT, 0)
    if choice == "interview":
        it.channel, it.updated_by, it.updated_at = EVIDENCE, user.username, utcnow()
        if issued:
            it.ver = issued + 1
        survey_prep._log(db, user, project, it, "edit", "改成访谈")
        _audit(db, user, project, "to_interview", dept=dept_code(it.dept), item=it.code)
        db.commit()
    elif choice == "delete":
        if it.status == "draft":
            return {"item": row_json(confirm_draft(db, user, project, item_id, False), None)}
        survey_prep.remove(db, user, project, item_id, reason)
        if issued:
            it.ver = issued + 1
            db.commit()
    else:
        raise QEditError(422, "choice 只能是 interview（改成访谈）或 delete（仍删除）")
    return {"item": row_json(it, _bank(db, [it.code]).get(it.code), issued)}


# ---------- 发放与增量补发 ----------

def _items_for(db: Session, project: Project, rows: list[SurveyPrepItem]) -> list[client_excel.Item]:
    bank = _bank(db, [it.code for it in rows])
    qs = []
    for it in rows:
        q = bank.get(it.code)
        opts = options_of(it, q)
        kind = q.kind if q is not None else ("closed" if opts else "open")
        qs.append({"qid": it.code, "control": it.control, "kind": kind, "text": it.text,
                   "options": [*opts, survey.UNCLEAR_OPTION] if kind == "closed" else []})
    return client_excel.questionnaire_items(qs)


def issue(db: Session, user: User, project: Project, dept: str, kind: str = "delta") -> tuple[str, bytes]:
    """kind=full：首次发放（v1，整份）；kind=delta：已发放后生成增量补发件（只含改动的题，版本 +1）。"""
    _check_dept(db, project, dept)
    issued = _versions(db, project).get(dept, 0)
    mine = [it for it in _rows(db, project) if (it.dept if it.dept in depts(db, project) else NO_DEPT) == dept]
    live = [it for it in mine if it.status == "active" and it.channel != EVIDENCE]
    if kind == "full":
        if issued:
            raise QEditError(409, f"本部门问卷已发放 v{issued}，改动请生成增量补发件，不整份重发")
        rows, version = live, 1
    elif kind == "delta":
        if not issued:
            raise QEditError(409, "本部门问卷还没发放，先整份发放")
        rows, version = [it for it in live if _changed(it, issued)], issued + 1
        if not rows:
            raise QEditError(409, "发放后没有新增或改过的题，不需要补发（删掉的题回收时不再计）")
    else:
        raise QEditError(422, "kind 只能是 full 或 delta")
    if not rows:
        raise QEditError(422, "本部门问卷没有题")
    pack = f"{dept_code(dept)}-v{version}"
    items = _items_for(db, project, rows)
    data = client_excel.build("questionnaire", pack, project.code, items)
    digest = hashlib.sha256(data).hexdigest()
    db.add(SurveyQIssue(project_id=project.id, dept=dept, version=version, kind=kind, codes=[i.code for i in items],
                        file_hash=digest, created_by=user.username, created_at=utcnow()))
    _audit(db, user, project, "issue_" + kind, dept=dept_code(dept), version=version, items=len(items),
           file_hash=digest)
    db.commit()
    suffix = "问卷" if kind == "full" else "问卷增量"
    return f"{project.code}_{suffix}_{dept_code(dept)}_v{version}.xlsx", data


def issue_items(db: Session, project: Project, dept: str, version: int) -> list[client_excel.Item]:
    """导回时按发放记录重建该版条目（隐藏题号对位）。"""
    row = db.scalar(select(SurveyQIssue).where(SurveyQIssue.project_id == project.id, SurveyQIssue.dept == dept,
                                               SurveyQIssue.version == version))
    if row is None:
        raise QEditError(404, "没有这一版发放记录")
    by = {it.code: it for it in _rows(db, project)}
    return _items_for(db, project, [by[c] for c in row.codes if c in by])


def merge_delta(previous: dict[str, dict], delta: client_excel.ReadBack) -> dict[str, dict]:
    """回收时按题对位合并：增量件里有的题覆盖旧答案，没改的题保留已回答案（纯函数）。"""
    out = dict(previous)
    for a in delta.answers:
        out[a["code"]] = a
    return out


def delete_for_project(db: Session, project_id: int) -> int:
    return db.execute(delete(SurveyQIssue).where(SurveyQIssue.project_id == project_id)).rowcount or 0
