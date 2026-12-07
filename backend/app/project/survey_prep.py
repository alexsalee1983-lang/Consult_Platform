"""六期 A105：⑥ 调研准备 · 问卷与资料清单（docs/项目交付整体框架.md v0.3 ⑥，示意 36；利旧 A58、C21）。

- 选题与预填（程序）：问卷按项目范围从题库选题（survey.select_questions，已按 D1 / 要点卡收窄评估域），
  资料清单取已签 D1“客户配合事项”的资料（双方确认过的），没有时取产品配置 inputs.materials；
  答案池里已有的答案（资料预填、已确认事实）预填到题上。prepare 可重复调用，只补缺的标准项，删过的不再加回。
- Agent 改写题面（research-interview，经 agents/call.py，后台任务）：只给题库题面与行业，改写结果过机密级检测和
  “不索取机密级”规则，写入后标“待核对”（rewritten）；没有模型或演示模式不改写。
- 默认“只看改动”：与标准版不同的（改过、Agent 改写待核对、从题库加的、自建的、删掉的）。
- 增删改统一：行内改（改题面、改关联评估项、核对通过）、从题库加、自建、删除必须写一句理由、恢复标准版。
  每次人工改动记一条 survey_prep_changes（candidate pending），作为回知识中心的候选，由 B73 消费；正文以工作清单为准。
- 质量门：每道题可追溯评估项（control 非空）；不索取机密级（题面过 guard，且不出现“请提供口令 / 密钥 / IP 规划 /
  完整拓扑 / 个人信息样本”等索取写法）。
- 消费方 A107：client_items 给出交给客户的条目（编号与 A107 隐藏编号一致：题号 / 资料 id 或按名派生的 M-xxxxxxxx）。
审计只记动作、条数、长度与哈希，不记题面与理由原文。
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import SessionLocal, utcnow
from ..core.permissions import membership
from ..models import Project, User
from ..models.survey import SurveyAnswer, SurveyPrepChange, SurveyPrepItem, SurveyQuestion
from ..services import gateway, guard, jobs
from . import survey

AGENT = "research-interview"
JOB_KIND = "project.survey_prep_rewrite"
ACTION = "survey.prep"
KINDS = ("question", "material")
VIEWS = ("changed", "all")
MAX_TEXT = 300
MAX_REASON = 200
MAX_REWRITE = 80                       # 一次最多交给 Agent 改写的题数
PREFILL_STATUSES = ("confirmed", "auto", survey.PREFILL_STATUS)

# 不索取机密级：索取动词 + 机密对象（后面跟“管理 / 策略 / 制度”等的是问管理要求，不算索取）
_ASK = r"(?:请|烦请|麻烦)?(?:提供|填写|列出|上传|给出|告知|附上|发送|写出|罗列|导出)"
_OBJ = (r"(?:(?:管理员|系统|数据库|账号|账户)?(?:口令|密码)|(?:私钥|密钥|证书私钥|访问密钥|AK/?SK)|"
        r"(?:完整的?)?(?:IP\s*(?:地址)?(?:规划|清单|列表|段|分配表)|网络拓扑(?:图)?|拓扑图)|"
        r"(?:可利用的?)?漏洞(?:细节|利用(?:方法|代码)?|PoC)|"
        r"(?:身份证号?|手机号码?|个人信息(?:样本|明细)?|客户名单|业务数据(?:样本)?|交易明细))")
_NOT_ASK = r"(?!\s*(?:的)?(?:管理|策略|制度|规范|复杂度|要求|流程|轮换|保护|台账目录|类别|数量|有效期|存储方式))"
SENSITIVE_ASK = re.compile(_ASK + r"[^。；;？?\n]{0,12}?" + _OBJ + _NOT_ASK, re.I)

ROUTE = {"self": "客户自评", "prefill": "资料预填", "onsite": "现场访谈", "discussion": "现场讨论（访谈纪要）"}


class PrepError(ValueError):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def material_code(name: str) -> str:
    """与 A107 client_excel.material_code 同一算法：资料无 id 时按名派生，导回能对上。"""
    return "M-" + hashlib.sha256(name.encode("utf-8")).hexdigest()[:8].upper()


def sensitive_ask(text: str) -> list[str]:
    """质量门“无机密级索取”：返回命中的类别（guard 机密级内容 + 索取机密对象的写法）。"""
    hits = sorted({f.kind for f in guard.check(text).findings})
    if SENSITIVE_ASK.search(text or ""):
        hits.append("索取机密级")
    return hits


def _check_text(db: Session, user: User, project: Project, text: str, what: str) -> None:
    hits = sensitive_ask(text)
    if hits:
        audit.record(db, actor=user.username, action=ACTION, result="blocked", project_code=project.code,
                     op=what, categories=hits, length=len(text))
        raise PrepError(422, f"{what}命中机密级检测或在索取机密级内容（{'、'.join(hits)}），没有保存；"
                             "请改成问管理要求或请客户提供去标识摘要")


def _log(db: Session, user: User, project: Project, item: SurveyPrepItem, action: str, reason: str = "") -> None:
    db.add(SurveyPrepChange(project_id=project.id, item_id=item.id, action=action, reason=reason,
                            text_length=len(item.text), text_hash=_hash(item.text), actor=user.username,
                            created_at=utcnow()))


def _audit(db: Session, user: User, project: Project, op: str, **kw: Any) -> None:
    audit.record(db, actor=user.username, action=ACTION, result="allowed", project_code=project.code, op=op, **kw)


# ---------- 标准项（按范围选题、资料清单） ----------

def _materials(project: Project) -> list[dict]:
    from .d2pack import _product_inputs, d1_cooperation
    rows = [m for m in _product_inputs(project).get("materials") or [] if isinstance(m, dict) and m.get("name")]
    signed, _ = d1_cooperation(project)
    if signed:                                    # 已签 D1 的资料清单是双方确认的，以它为准（同 A58）
        known = {str(m["name"]): m for m in rows}
        rows = [known.get(n) or {"name": n} for n in signed]
    out, seen = [], set()
    for m in rows:
        name = str(m.get("name") or "").strip()
        if name and name not in seen:
            seen.add(name)
            out.append({**m, "name": name, "code": str(m.get("id") or material_code(name))[:32]})
    return out


def _prefills(db: Session, project: Project) -> dict[str, tuple[str, str]]:
    """答案池里每题最可信的一条可预填答案：qid → (预填值, 来源)。"""
    out: dict[str, tuple[str, str]] = {}
    rows = db.scalars(select(SurveyAnswer).where(SurveyAnswer.project_id == project.id,
                                                 SurveyAnswer.fact_status.in_(PREFILL_STATUSES))
                      .order_by(SurveyAnswer.id))
    for a in rows:
        rank = PREFILL_STATUSES.index(a.fact_status)
        cur = out.get(a.qid)
        if cur is not None and PREFILL_STATUSES.index(cur[1]) <= rank:
            continue
        value = survey.option_label(db, a.qid, a.value) if a.kind == "closed" else (a.text or "")[:200]
        if value:
            out[a.qid] = (value, a.fact_status)
    src = {"confirmed": "答案池（已确认）", "auto": "答案池（自动确认）", survey.PREFILL_STATUS: "资料预填（待核对）"}
    return {k: (v, src[s]) for k, (v, s) in out.items()}


def _question_item(project: Project, q: SurveyQuestion, origin: str) -> SurveyPrepItem:
    meta = survey.question_meta(q)
    text = survey.question_json(q, project.industry)["text"]
    return SurveyPrepItem(project_id=project.id, kind="question", code=q.qid, origin=origin, control=q.control or "",
                          domain=str(meta.get("domain") or "")[:64], channel=str(meta.get("channel") or "")[:16],
                          std_text=text, text=text, created_at=utcnow(), updated_at=utcnow())


def prepare(db: Session, user: User, project: Project) -> dict:
    """按范围选题与资料清单并预填；只补缺的标准项（删过的不加回）。有新题且 Agent 可用时排后台改写。"""
    have = {(i.kind, i.code): i for i in items(db, project)}
    questions = survey.select_questions(db, project)
    mats = _materials(project)
    if not questions and not mats:
        raise PrepError(422, survey._no_question_reason(db, project))
    fills = _prefills(db, project)
    added: dict[str, int] = {"question": 0, "material": 0}
    new_q: list[int] = []
    for q in questions:
        if ("question", q.qid) not in have:
            it = _question_item(project, q, "standard")
            db.add(it)
            db.flush()
            new_q.append(it.id)
            added["question"] += 1
    for m in mats:
        if ("material", m["code"]) not in have:
            db.add(SurveyPrepItem(project_id=project.id, kind="material", code=m["code"], origin="standard",
                                  domain=str(m.get("domain") or "资料")[:64], std_text=m["name"], text=m["name"],
                                  created_at=utcnow(), updated_at=utcnow()))
            added["material"] += 1
    prefilled = 0
    for it in items(db, project):
        if it.kind == "question" and it.code in fills and not it.prefill:
            it.prefill, it.prefill_source = fills[it.code][0], fills[it.code][1][:64]
            prefilled += 1
    db.commit()
    job = 0
    if new_q:
        job = jobs.enqueue(db, JOB_KIND, {"project": project.code, "user": user.username, "items": new_q[:MAX_REWRITE]},
                           created_by=user.username, project_code=project.code, max_attempts=2)
    _audit(db, user, project, "prepare", questions=added["question"], materials=added["material"],
           prefilled=prefilled, rewrite_job=job)
    db.commit()
    return {"added_questions": added["question"], "added_materials": added["material"], "prefilled": prefilled,
            "rewrite_queued": bool(job)}


# ---------- Agent 改写题面（后台） ----------

TASK = """

---

## 本次任务：改写调研问卷题面（平台 A105）

把下面题库标准题面改写成适合本项目客户填写的说法：口语、具体、一题只问一件事，保留题意和所考察的评估项，
不加新的考察点。不得索取口令、密钥、IP 规划、完整拓扑、漏洞细节、个人信息或业务数据样本；不写任何结论性用语。
不需要改的题不要输出。只输出一个 JSON 对象：{"rewrites": [{"code": "题号", "text": "改写后的题面"}]}
"""


def rewrite(db: Session, user: User, project: Project, item_ids: list[int]) -> dict:
    from ..agents import call
    rows = [i for i in items(db, project) if i.id in set(item_ids) and i.kind == "question" and i.status == "active"
            and i.origin == "standard" and i.text == i.std_text and not i.rewritten]
    if not rows:
        return {"rewritten": 0, "rejected": 0}
    lines = [f"- {i.code}（评估项 {i.control}）：{i.text}" for i in rows]
    msg = f"行业：{project.industry or '未填'}\n题目：\n" + "\n".join(lines)
    res = call.call(db, AGENT, msg, actor=user.username, extra=TASK, project=project, parse=call.json_object)
    by_code = {i.code: i for i in rows}
    done = rejected = 0
    for r in (res.data or {}).get("rewrites") or []:
        if not isinstance(r, dict):
            continue
        it, text = by_code.get(str(r.get("code") or "")), str(r.get("text") or "").strip()
        if it is None or not text or text == it.text:
            continue
        if len(text) > MAX_TEXT or sensitive_ask(text):
            rejected += 1
            continue
        it.text, it.rewritten, it.updated_by, it.updated_at = text, True, "agent", utcnow()
        done += 1
    db.commit()
    return {"rewritten": done, "rejected": rejected, "demo": bool(res.completion.demo)}


@jobs.handler(JOB_KIND)
def _job(payload: dict, ctx: jobs.JobContext) -> None:
    from ..agents import call
    with SessionLocal() as db:
        project = db.scalar(select(Project).where(Project.code == payload.get("project", "")))
        user = db.scalar(select(User).where(User.username == payload.get("user", "")))
        if project is None or user is None or not user.is_active or membership(db, project.id, user.id) is None:
            raise jobs.JobError("发起人已不是项目成员或项目不存在", retry=False)
        try:
            out = rewrite(db, user, project, [int(x) for x in payload.get("items") or []])
        except (gateway.GatewayError, call.OutputInvalid, call.AgentUnavailable, call.QualificationBlocked) as e:
            db.rollback()
            audit.record(db, actor=user.username, action=ACTION, result="error", project_code=project.code,
                         op="rewrite", reason=type(e).__name__)
            db.commit()
            raise jobs.JobError(f"题面改写失败（{type(e).__name__}），标准题面照常可用", retry=False) from e
        _audit(db, user, project, "rewrite", **out)
        db.commit()


# ---------- 查看 ----------

def items(db: Session, project: Project, kind: str = "") -> list[SurveyPrepItem]:
    q = select(SurveyPrepItem).where(SurveyPrepItem.project_id == project.id)
    if kind:
        q = q.where(SurveyPrepItem.kind == kind)
    return list(db.scalars(q.order_by(SurveyPrepItem.kind.desc(), SurveyPrepItem.code)))


def get_item(db: Session, project: Project, item_id: int) -> SurveyPrepItem:
    it = db.get(SurveyPrepItem, item_id)
    if it is None or it.project_id != project.id:
        raise PrepError(404, "条目不存在")
    return it


def change_kind(it: SurveyPrepItem) -> str:
    """相对标准版的改动：deleted / added（从题库加或自建）/ to_check（Agent 改写待核对）/ edited / 空（未改）。"""
    if it.status == "deleted":
        return "deleted"
    if it.origin != "standard":
        return "added"
    if it.rewritten:
        return "to_check"
    return "edited" if it.text != it.std_text else ""


def item_json(it: SurveyPrepItem) -> dict:
    return {"id": it.id, "kind": it.kind, "code": it.code, "origin": it.origin, "status": it.status,
            "control": it.control, "domain": it.domain, "text": it.text, "std_text": it.std_text,
            "to_check": it.rewritten, "change": change_kind(it), "prefill": it.prefill,
            "prefill_source": it.prefill_source, "delete_reason": it.delete_reason}


def gate(db: Session, project: Project, rows: list[SurveyPrepItem] | None = None) -> dict:
    """质量门：每题可追溯评估项；不索取机密级。只看在用的条目。"""
    rows = rows if rows is not None else items(db, project)
    issues = []
    for it in rows:
        if it.status != "active":
            continue
        if it.kind == "question" and not it.control.strip():
            issues.append({"id": it.id, "code": it.code, "rule": "no_control", "detail": "未关联评估项"})
        hits = sensitive_ask(it.text)
        if hits:
            issues.append({"id": it.id, "code": it.code, "rule": "sensitive_ask", "detail": "、".join(hits)})
    to_check = sum(1 for it in rows if it.status == "active" and it.rewritten)
    return {"passed": not issues, "issues": issues, "to_check": to_check}


def listing(db: Session, project: Project, view: str = "changed", kind: str = "") -> dict:
    if view not in VIEWS:
        raise PrepError(422, "view 只能是 changed（只看改动）或 all")
    if kind and kind not in KINDS:
        raise PrepError(422, "kind 只能是 question 或 material")
    rows = items(db, project)
    shown = [it for it in rows if (not kind or it.kind == kind) and (view == "all" or change_kind(it))]
    counts = {k: sum(1 for it in rows if it.kind == k and it.status == "active") for k in KINDS}
    changed = sum(1 for it in rows if change_kind(it))
    return {"view": view, "items": [item_json(it) for it in shown], "prepared": bool(rows),
            "counts": {**counts, "changed": changed, "deleted": sum(1 for it in rows if it.status == "deleted")},
            "gate": gate(db, project, rows)}


def detail(db: Session, project: Project, item_id: int) -> dict:
    """右栏选中题详情：关联评估项、依据、答案去向。"""
    it = get_item(db, project, item_id)
    out = item_json(it)
    from .d2pack import scope
    sc = scope(db, project)
    scope_note = f"评估范围按{sc[2]}收窄" if sc else "未限定范围（按产品全部评估域）"
    if it.kind == "question":
        q = db.scalar(select(SurveyQuestion).where(SurveyQuestion.qid == it.code))
        basis = {"standard": f"题库 {it.code}", "bank": f"题库 {it.code}（顾问从题库加入）",
                 "custom": "顾问自建题"}[it.origin]
        meta = survey.question_meta(q) if q is not None else {}
        out["controls"] = [c for c in it.control.split(",") if c]
        out["basis"] = [basis, scope_note] + ([f"可由资料预填：{'、'.join(meta['prefill'])}"] if meta.get("prefill") else [])
        route = ROUTE.get(it.channel, "现场访谈")
        out["answer_to"] = [f"{route} → 答案池（题号 {it.code}）",
                            "答案池 → 差距分析与整改建议（按关联评估项取用）"]
    else:
        from .d2pack import _product_inputs
        m = next((x for x in _product_inputs(project).get("materials") or []
                  if isinstance(x, dict) and str(x.get("id") or material_code(str(x.get("name") or ""))) == it.code), {})
        key = str(m.get("prefill") or "")
        linked = [q for q in db.scalars(select(SurveyQuestion).where(SurveyQuestion.enabled.is_(True)))
                  if key and key in (survey.question_meta(q).get("prefill") or [])]
        on = {i.code for i in items(db, project, "question") if i.status == "active"}
        out["controls"] = sorted({c for q in linked if q.qid in on for c in q.control.split(",") if c})
        out["basis"] = ["产品基线资料清单" if it.origin == "standard" else "顾问加入", scope_note]
        dl = (m.get("blocks") or {}).get("deliverables") or []
        out["answer_to"] = ["资料与自评回收（⑦）→ 项目资料库"] + ([f"支撑交付件：{'、'.join(map(str, dl))}"] if dl else [])
    return out


# ---------- 增删改 ----------

def edit(db: Session, user: User, project: Project, item_id: int, text: str | None, control: str | None,
         checked: bool) -> SurveyPrepItem:
    """行内改：改题面 / 关联评估项；checked=True 表示 Agent 改写已核对（改过题面也视为核对过）。"""
    it = get_item(db, project, item_id)
    if it.status != "active":
        raise PrepError(409, "已删除的条目先恢复再改")
    action = ""
    if text is not None:
        text = text.strip()
        if not text or len(text) > MAX_TEXT:
            raise PrepError(422, f"题面 1～{MAX_TEXT} 字")
        if text != it.text:
            _check_text(db, user, project, text, "题面")
            it.text, action = text, "edit"
    if control is not None:
        control = control.strip()
        if len(control) > 64:
            raise PrepError(422, "评估项编号不超过 64 字")
        if control != it.control:
            if guard.check(control).blocked:
                raise PrepError(422, "评估项编号命中机密级检测")
            it.control, action = control, "edit"
    if it.rewritten and (checked or action):
        it.rewritten = False
        action = action or "check"
    if not action:
        return it
    it.updated_by, it.updated_at = user.username, utcnow()
    _log(db, user, project, it, action)
    _audit(db, user, project, action, item=it.id, kind=it.kind, length=len(it.text))
    db.commit()
    return it


def add(db: Session, user: User, project: Project, kind: str, qid: str = "", text: str = "", control: str = "",
        domain: str = "") -> SurveyPrepItem:
    """从题库加（给 qid）或自建（给 text，问卷题需给关联评估项）。"""
    if kind not in KINDS:
        raise PrepError(422, "kind 只能是 question 或 material")
    if qid:
        if kind != "question":
            raise PrepError(422, "从题库加只适用于问卷题")
        q = db.scalar(select(SurveyQuestion).where(SurveyQuestion.qid == qid, SurveyQuestion.enabled.is_(True)))
        if q is None:
            raise PrepError(404, "题库里没有这道题")
        old = db.scalar(select(SurveyPrepItem).where(SurveyPrepItem.project_id == project.id,
                                                     SurveyPrepItem.kind == "question", SurveyPrepItem.code == qid))
        if old is not None:
            raise PrepError(409, "这道题已在清单里（删掉的请用恢复）")
        it = _question_item(project, q, "bank")
    else:
        text, control, domain = text.strip(), control.strip(), domain.strip()
        if not text or len(text) > MAX_TEXT:
            raise PrepError(422, f"题面 1～{MAX_TEXT} 字")
        if kind == "question" and not control:
            raise PrepError(422, "自建题要写关联评估项（质量门：每题可追溯评估项）")
        if len(control) > 64 or len(domain) > 64:
            raise PrepError(422, "评估项、领域各不超过 64 字")
        _check_text(db, user, project, "\n".join([text, control, domain]), "新加条目")
        prefix = "C-" if kind == "question" else "CM-"
        code = prefix + _hash(f"{project.id}:{text}:{utcnow().isoformat()}")[:8].upper()
        it = SurveyPrepItem(project_id=project.id, kind=kind, code=code, origin="custom", control=control,
                            domain=domain or ("自建" if kind == "question" else "资料"), text=text,
                            created_at=utcnow(), updated_at=utcnow())
    it.updated_by = user.username
    db.add(it)
    db.flush()
    _log(db, user, project, it, "add")
    _audit(db, user, project, "add", item=it.id, kind=kind, origin=it.origin, length=len(it.text))
    db.commit()
    return it


def remove(db: Session, user: User, project: Project, item_id: int, reason: str) -> SurveyPrepItem:
    """删除必须写一句理由；只置删除状态，可恢复。"""
    it = get_item(db, project, item_id)
    reason = (reason or "").strip()
    if not reason:
        raise PrepError(422, "删除要写一句理由")
    if len(reason) > MAX_REASON:
        raise PrepError(422, f"理由不超过 {MAX_REASON} 字")
    if it.status == "deleted":
        raise PrepError(409, "已经删除")
    _check_text(db, user, project, reason, "删除理由")
    it.status, it.delete_reason, it.updated_by, it.updated_at = "deleted", reason, user.username, utcnow()
    _log(db, user, project, it, "delete", reason)
    _audit(db, user, project, "delete", item=it.id, kind=it.kind, reason_length=len(reason))
    db.commit()
    return it


def restore(db: Session, user: User, project: Project, item_id: int) -> SurveyPrepItem:
    """恢复标准版：标准项回到标准题面并取消删除；从题库加或自建的只取消删除。"""
    it = get_item(db, project, item_id)
    if it.origin == "standard":
        if it.status == "active" and it.text == it.std_text and not it.rewritten:
            raise PrepError(409, "已经是标准版")
        it.text, it.rewritten = it.std_text, False
    elif it.status == "active":
        raise PrepError(409, "非标准项没有标准版可恢复，不需要可以删除")
    it.status, it.delete_reason, it.updated_by, it.updated_at = "active", "", user.username, utcnow()
    _log(db, user, project, it, "restore")
    _audit(db, user, project, "restore", item=it.id, kind=it.kind)
    db.commit()
    return it


def bank_candidates(db: Session, project: Project, keyword: str = "", limit: int = 50) -> list[dict]:
    """“从题库加”的候选：本产品题库里不在清单中的题。"""
    product = survey.project_product(db, project)
    have = {i.code for i in items(db, project, "question")}
    out = []
    for q in db.scalars(select(SurveyQuestion).where(SurveyQuestion.enabled.is_(True)).order_by(SurveyQuestion.qid)):
        if product not in q.products or q.qid in have:
            continue
        text = survey.question_json(q, project.industry)["text"]
        if keyword and keyword not in text and keyword not in q.control:
            continue
        out.append({"qid": q.qid, "control": q.control, "domain": survey.question_meta(q).get("domain") or "",
                    "text": text})
        if len(out) >= limit:
            break
    return out


# ---------- 消费方 ----------

def client_items(db: Session, project: Project, kind: str) -> list[dict]:
    """交给客户的条目（A107 导出用）：在用的条目，编号即 A107 隐藏编号。"""
    return [{"code": it.code, "kind": it.kind, "domain": it.domain, "control": it.control, "text": it.text}
            for it in items(db, project, kind) if it.status == "active"]


def pending_candidates(db: Session, project: Project | None = None) -> list[SurveyPrepChange]:
    """回知识中心的候选（B73 消费）：未被取走的人工改动。"""
    q = select(SurveyPrepChange).where(SurveyPrepChange.candidate == "pending")
    if project is not None:
        q = q.where(SurveyPrepChange.project_id == project.id)
    return list(db.scalars(q.order_by(SurveyPrepChange.id)))


def delete_for_project(db: Session, project_id: int) -> int:
    db.execute(delete(SurveyPrepChange).where(SurveyPrepChange.project_id == project_id))
    return db.execute(delete(SurveyPrepItem).where(SurveyPrepItem.project_id == project_id)).rowcount or 0
