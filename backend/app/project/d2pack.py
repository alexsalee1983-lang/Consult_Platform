"""五期 A58：D2 调研包三件——资料清单、客户自评、现场访谈（docs/交付链人机分工与页面.md 第三节 D2 行、第五节 1，示意 16）。

- D2 是工具类产物：程序按依据生成，**只读**；要改就改“生成依据”（d2_bases：重点深挖、不访谈范围、受访人）或处理卡片，
  平台重新生成。不再有 D2 表单（products/forms/D2.yaml 已去掉），不给人工编辑入口。
- 依据：产品配置 inputs.materials（资料清单）、inputs.personas（受访角色与关注域）、inputs.questionnaire（客户自评题量）、
  调研题库（按项目画像选题，内部生成调研包 survey.build_pack 定下题号，调研助手与客户自评都用这一包）、生成依据。
- 触发：D1 签署后立即生成（quality.sign 挂钩 on_d1_signed）；worker 每小时 scan 兜底（D1 已签、D2 还没有正文）。
  以平台名义写入（作者 platform，不算写签分离的起草人），写完以触发人名义发起评审；门禁通过且没有未处理的 D2 卡片时
  自动提交（L3，autoflow.after_review）；卡片处理完再补提交（after_card）。项目经理签署 = 发布。
- 生成依据改了：D2 未签署时立即按新依据重新生成；已签署不动（签署版即发布版）。
- 回传后自动收窄现场访谈：发布后现场访谈按答案池现算（agenda.build，资料和自评已答清楚的只做快速确认），
  签署版正文不改；调研助手只读这份（A59）。
- 严格保护：不收受访人称呼，排期只写角色；没有有效书面同意时写不进（deliverables 照旧拒绝），记一条 blocked 审计。
审计只记章数、题数、角色数和触发规则，不记正文与依据原文。
"""
from __future__ import annotations

import hashlib
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..models import Confirmation, Deliverable, Project, User
from ..models.survey import D2Basis, SurveyQuestion
from ..services import guard
from . import agenda, intake, survey
from . import deliverables as dsvc
from ..core.errors import ServiceError, check_rev

PLATFORM = "platform"
TITLES = ("资料清单", "客户自评", "现场访谈")
MAX_FOCUS = 500
MAX_NAME = 20
MAX_ROLES = 30
SELF_CHANNELS = {"self", "prefill", ""}          # 客户能自答的封闭题（现场题卡、开放讨论留到现场）
SLOTS = ("上午", "下午")
RED_LINE = ("资料中不得包含口令、密钥、可利用的漏洞细节、完整网络拓扑与 IP 规划、业务数据和个人信息样本；"
            "如需说明，请提供去标识后的摘要。")
TRIGGER_D1 = "d1-signed"
TRIGGER_BASIS = "basis-changed"
TRIGGER_SCAN = "d2-scan"


class D2Error(ServiceError, ValueError):
    pass


def platform_user() -> User:
    """平台写入用的临时身份（不入库）：章节作者记 platform，写签分离不把它算作起草人。"""
    return User(username=PLATFORM, display_name="平台")


def _deliverable(project: Project, code: str) -> Deliverable | None:
    return next((d for d in project.deliverables if d.code == code), None)


# ---------- 生成依据 ----------

def get_basis(db: Session, project: Project) -> D2Basis | None:
    return db.scalar(select(D2Basis).where(D2Basis.project_id == project.id))


def basis_dict(b: D2Basis | None) -> dict[str, Any]:
    return {"rev": (b.rev or 0) if b else 0, "focus": b.focus if b else "", "exclude": b.exclude if b else "",
            "interviewees": dict(b.interviewees or {}) if b else {}}


EXCLUDE_WORDS = ("不访谈", "不调研", "不评估", "不涉及", "不包括", "不含", "排除")


def effective_basis(db: Session, project: Project) -> dict[str, Any]:
    """生成依据叠加 D2 生效的非结构类定制项（五期 A81，审计第三节第 16 条）：写了不访谈 / 不评估等的并入不访谈范围，
    其余并入重点深挖。定制项建立时已过机密级检测，这里不再检测、不回写依据表。"""
    from . import customizations                  # customizations 依赖链长，延迟导入
    basis = basis_dict(get_basis(db, project))
    for i in customizations.effective(db, project, "D2"):
        if i.deliverable_code != "D2" or i.kind == "structure" or not i.text.strip():
            continue
        key = "exclude" if any(w in i.text for w in EXCLUDE_WORDS) else "focus"
        basis[key] = "；".join(x for x in (basis[key], i.text.strip()) if x)
    return basis


def save_basis(db: Session, user: User, project: Project, focus: str, exclude: str,
               interviewees: dict[str, str], base_rev: int | None = None) -> D2Basis:
    """保存生成依据；D1 已签、D2 未签署时立即按新依据重新生成。"""
    focus, exclude = (focus or "").strip(), (exclude or "").strip()
    names = {str(k).strip(): str(v).strip() for k, v in (interviewees or {}).items() if str(k).strip() and str(v).strip()}
    if len(focus) > MAX_FOCUS or len(exclude) > MAX_FOCUS:
        raise D2Error(422, f"重点深挖、不访谈范围各不超过 {MAX_FOCUS} 字")
    if len(names) > MAX_ROLES or any(len(k) > 32 or len(v) > MAX_NAME for k, v in names.items()):
        raise D2Error(422, f"受访人最多 {MAX_ROLES} 个角色，称呼不超过 {MAX_NAME} 字")
    if names and project.tier == "strict":
        raise D2Error(422, "严格保护不填受访人称呼，排期只写角色，人员在客户现场约定")
    d2 = _deliverable(project, "D2")
    if d2 is not None and d2.status == "signed":
        raise D2Error(409, "D2 已签署发布，生成依据不能再改")
    text = "\n".join([focus, exclude, *names.values()])
    result = guard.check(text)
    if result.blocked:
        audit.record(db, actor=user.username, action="d2.basis", result="blocked", project_code=project.code,
                     reason="guard", categories=sorted({f.kind for f in result.findings}))
        raise D2Error(422, f"{result.summary()}，没有保存")
    b = get_basis(db, project) or D2Basis(project_id=project.id)
    check_rev("生成依据", b.rev or 0, base_rev)   # A199
    b.focus, b.exclude, b.interviewees = focus, exclude, names
    b.rev = (b.rev or 0) + 1
    b.updated_by, b.updated_at = user.username, utcnow()
    db.add(b)
    db.commit()
    audit.record(db, actor=user.username, action="d2.basis", result="allowed", project_code=project.code,
                 focus_length=len(focus), exclude_length=len(exclude), interviewees=len(names))
    generate(db, project, user, TRIGGER_BASIS)
    db.refresh(b)
    return b


# ---------- 生成 ----------

def _product_inputs(project: Project) -> dict[str, Any]:
    from .outputs import _product
    prod = _product(project.service)
    raw = (prod.raw.get("inputs") if prod else None) or {}
    return raw if isinstance(raw, dict) else {}


def _excluded(role: str, exclude: str) -> bool:
    return bool(role) and role in exclude


def roles(project: Project, basis: dict[str, Any]) -> list[str]:
    """受访角色：产品 personas 去掉不访谈范围里写到的角色。"""
    return [r for r, _ in agenda.personas(project) if not _excluded(r, basis["exclude"])]


# ---------- 评估范围（五期 A77） ----------

def _d1_scope(db: Session, project: Project) -> tuple[str, str] | None:
    """已签 D1“范围确认”章里“服务范围”“不包含事项”两节的列表项；读不出返回 None。"""
    d1 = _deliverable(project, "D1")
    if d1 is None or d1.status != "signed":
        return None
    sec = next((s for s in d1.sections if "范围" in s.title and s.current_version), None)
    cur = dsvc.get_version(sec) if sec is not None else None
    if cur is None:
        return None
    parts: dict[str, list[str]] = {"in": [], "out": []}
    part: str | None = None
    for line in cur.body.splitlines():
        t = line.strip()
        if t.startswith("#"):
            part = "in" if "服务范围" in t else "out" if "不包含" in t else None
        elif part and t.startswith(("- ", "* ")):
            parts[part].append(t[2:].strip())
    return ("\n".join(parts["in"]), "\n".join(parts["out"])) if parts["in"] or parts["out"] else None


def d1_cooperation(project: Project) -> tuple[list[str], list[tuple[str, str]]]:
    """已签 D1“客户配合事项”章：资料清单（列表项）与访谈对象（表格行：对象、时间）（五期 A81，审计第 7 条）。"""
    d1 = _deliverable(project, "D1")
    if d1 is None or d1.status != "signed":
        return [], []
    sec = next((s for s in d1.sections if "配合" in s.title and s.current_version), None)
    cur = dsvc.get_version(sec) if sec is not None else None
    mats: list[str] = []
    talks: list[tuple[str, str]] = []
    part: str | None = None
    for line in (cur.body if cur is not None else "").splitlines():
        t = line.strip()
        if t.startswith("#"):
            part = "mat" if "资料" in t else "talk" if "访谈" in t else None
        elif part == "mat" and t.startswith(("- ", "* ")):
            mats.append(t[2:].strip())
        elif part == "talk" and t.startswith("|") and not set(t) <= set("|-: "):
            cells = [c.strip() for c in t.strip("|").split("|")]
            if cells and cells[0] and cells[0] != "对象":
                talks.append((cells[0], cells[1] if len(cells) > 1 else ""))
    return mats, talks


def scope(db: Session, project: Project) -> tuple[str, str, str] | None:
    """调研评估范围（范围、不包含项、来源）。优先级：D1 已签以 D1 为准（签署版是双方书面确认的范围，顾问可能已按
    澄清结果改过要点卡的写法）；D1 未签或读不出范围章时用驱动 D1 的要点卡（intake.prefill_card，只取已核对 /
    合同外新增的要点，待澄清和合同未写明的不算）；都没有返回 None（不限范围）。"""
    got = _d1_scope(db, project)
    if got is not None:
        return (*got, "D1 启动包")
    card = intake.prefill_card(db, project)
    if card is None:
        return None
    fields = card.fields or {}

    def val(k: str) -> str:
        item = fields.get(k) or {}
        return str(item.get("value") or "").strip() if item.get("state") in ("verified", "extra", "") else ""
    inside, outside = val("scope"), val("exclusions")
    return (inside, outside, "合同要点卡") if inside or outside else None


def excluded_domains(db: Session, project: Project, domains: set[str]) -> set[str]:
    """不评估的域：不包含项里点名的域；范围里点名了某些域时，没点名的域也不评估。范围没点名任何域时不收窄。"""
    sc = scope(db, project)
    if sc is None:
        return set()
    inside, outside, _ = sc
    domains = {d for d in domains if d}
    out = {d for d in domains if d in outside}
    named = {d for d in domains if d in inside}
    return out | (domains - named if named else set())


def _cell(s: str) -> str:
    return " ".join(str(s).replace("|", "｜").split())


def _plan(db: Session, project: Project, qs: list[SurveyQuestion], basis: dict[str, Any]) -> dict[str, dict]:
    """每个受访角色：客户自评题（封闭、可自答）、现场当面问的题、只需快速确认的题数。"""
    persona = agenda.personas(project)
    who = roles(project, basis)
    out: dict[str, dict] = {r: {"self": [], "ask": [], "quick": 0} for r in who}
    cap = int((_product_inputs(project).get("questionnaire") or {}).get("max_questions") or 0)
    for q in qs:
        meta = survey.question_meta(q)
        text = survey.question_json(q, project.industry)
        for r in agenda._roles(meta, persona, []):
            if r not in out:
                continue
            closed_self = q.kind == "closed" and (meta.get("channel") or "") in SELF_CHANNELS
            if closed_self:
                if not cap or len(out[r]["self"]) < cap:
                    out[r]["self"].append(text)
                out[r]["quick"] += 1
            else:
                out[r]["ask"].append(text)
    return out


def _materials(project: Project, basis: dict[str, Any]) -> str:
    rows = [m for m in _product_inputs(project).get("materials") or [] if isinstance(m, dict) and m.get("name")]
    if basis.get("d1_materials"):                 # 已签 D1 的资料清单是双方确认的，以它为准（审计第 7 条）
        known = {m["name"]: m for m in rows}
        rows = [{"name": n, "provider": (known.get(n) or {}).get("provider") or "贵方接口人", "required": True}
                for n in basis["d1_materials"]]
    lines = ["请贵方接口人按下表准备资料，每行标注“已提供 / 无此资料 / 不便提供”。", "",
             "| 资料 | 提供方 | 是否必需 |", "| --- | --- | --- |"]
    lines += [f"| {_cell(m['name'])} | {_cell(m.get('provider') or '—')} | {'是' if m.get('required') else '否'} |"
              for m in rows]
    if not rows:
        lines.append("| 组织架构与岗位职责说明 | 安全负责人 | 是 |")
    return "\n".join([*lines, "", "### 资料要求", "", RED_LINE])


def _options(q: dict) -> str:
    return " / ".join(_cell(o.get("text") or o.get("label") or o.get("key", "")) for o in q.get("options") or [])


def _selfeval(plan: dict[str, dict]) -> str:
    total = sum(len(p["self"]) for p in plan.values())
    parts = [f"按受访角色各一份，共 {total} 题；每题选最接近现状的一项，拿不准的选“不清楚”。"
             "问卷是加密离线网页（Excel 兜底），口令另行告知。"]
    for role, p in plan.items():
        if not p["self"]:
            continue
        parts += ["", f"### {role}（{len(p['self'])} 题）", "", "| 题目 | 选项 |", "| --- | --- |"]
        parts += [f"| {_cell(q['text'])} | {_options(q)} |" for q in p["self"]]
    return "\n".join(parts)


def _schedule(project: Project, plan: dict[str, dict], basis: dict[str, Any]) -> list[tuple[str, str, str]]:
    names = basis["interviewees"]
    rows = []
    for i, role in enumerate(plan):
        when = f"第 {i // 2 + 1} 天{SLOTS[i % 2]}"
        rows.append((when, role, "" if project.tier == "strict" else names.get(role, "")))
    n = len(rows)
    rows.append((f"第 {n // 2 + 1} 天{SLOTS[n % 2]}", "补问与现场小结", ""))
    return rows


def _interview(project: Project, plan: dict[str, dict], basis: dict[str, Any]) -> str:
    strict = project.tier == "strict"
    parts = ["场前版：排期发客户接口人约人，题目发对应受访人提前准备；客户自评收回后，题目自动收窄成要当面问的。"]
    if basis["focus"]:
        parts += ["", f"本次重点深挖：{basis['focus']}"]
    parts += ["", "### 排期", ""]
    if strict:
        parts += ["| 时间 | 受访角色 |", "| --- | --- |"]
        parts += [f"| {w} | {_cell(r)} |" for w, r, _ in _schedule(project, plan, basis)]
    else:
        parts += ["| 时间 | 受访角色 | 受访人 |", "| --- | --- | --- |"]
        parts += [f"| {w} | {_cell(r)} | {_cell(n) or '待定'} |" for w, r, n in _schedule(project, plan, basis)]
    if basis.get("d1_interviews"):                # 已签 D1 约定的访谈对象与时间（审计第 7 条）
        parts += ["", "### D1 约定的访谈对象", "", "| 对象 | 时间 |", "| --- | --- |"]
        parts += [f"| {_cell(o)} | {_cell(w) or '待定'} |" for o, w in basis["d1_interviews"]]
    for role, p in plan.items():
        parts += ["", f"### {role}", ""]
        parts += [f"- {_cell(q['text'])}" for q in p["ask"]] or ["- 以客户自评的确认为主"]
        if p["quick"]:
            parts += ["", f"另有 {p['quick']} 题只需对方确认一句。"]
    return "\n".join(parts)


def render(project: Project, plan: dict[str, dict], basis: dict[str, Any]) -> list[str]:
    return [_materials(project, basis), _selfeval(plan), _interview(project, plan, basis)]


def _pack_for(db: Session, project: Project, qs: list[SurveyQuestion]) -> None:
    """调研包（题号与包哈希）由 D2 生成时内部生成；题目没变就沿用最近一包。"""
    packs = survey.list_packs(db, project)
    if packs and list(packs[-1].qids) == [q.qid for q in qs]:
        return
    survey.build_pack(db, platform_user(), project)


def generate(db: Session, project: Project, by: User, trigger: str) -> bool:
    """按依据（重新）生成 D2；返回是否写入了新内容。条件不满足或被拒绝时不抛错，只记审计。"""
    d1, d2 = _deliverable(project, "D1"), _deliverable(project, "D2")
    if d1 is None or d2 is None or d1.status != "signed" or d2.status == "signed":
        return False
    if d2.status == "review" and trigger != TRIGGER_BASIS:   # 已提交待签署：自动触发不重生成、不拉回起草中
        return False
    from . import intake
    if intake.gate1_missing(db, project):                   # 五期 A79：关口 1 进入条件未齐不生成（含 worker 兜底）
        audit.record(db, actor=PLATFORM, action="d2.generate", result="blocked", project_code=project.code,
                     reason="gate1_missing", trigger=trigger)
        return False
    qs = survey.select_questions(db, project)
    if not qs:
        audit.record(db, actor=PLATFORM, action="d2.generate", result="blocked", project_code=project.code,
                     reason="no_questions", trigger=trigger)
        return False
    basis = effective_basis(db, project)
    basis["d1_materials"], basis["d1_interviews"] = d1_cooperation(project)
    plan = _plan(db, project, qs, basis)
    bodies = render(project, plan, basis)
    me = platform_user()
    written = 0
    try:
        _pack_for(db, project, qs)
        if [s.title for s in d2.sections] != list(TITLES):
            current = [s.seq for s in d2.sections if s.current_version]
            if current and len(d2.sections) > len(TITLES):
                audit.record(db, actor=PLATFORM, action="d2.generate", result="blocked", project_code=project.code,
                             reason="outline", trigger=trigger)
                return False
            dsvc.set_outline(db, me, project, d2, list(TITLES))
        for seq, body in enumerate(bodies, 1):
            s = dsvc.require_section(d2, seq)
            cur = dsvc.get_version(s)
            if cur is not None and cur.body_sha == hashlib.sha256(body.strip().encode("utf-8")).hexdigest():
                continue
            dsvc.write_section(db, me, project, d2, seq, body, note="按生成依据程序生成")
            written += 1
    except (dsvc.DeliverableError, survey.SurveyError) as e:
        db.rollback()
        audit.record(db, actor=PLATFORM, action="d2.generate", result="blocked", project_code=project.code,
                     reason=f"http_{e.status}", trigger=trigger)
        return False
    audit.record(db, actor=PLATFORM, action="d2.generate", result="allowed", project_code=project.code,
                 trigger=trigger, sections=written, questions=len(qs), roles=len(plan), by=by.username)
    if written:
        _request_review(db, project, d2, by, trigger)
    return bool(written)


def _request_review(db: Session, project: Project, d2: Deliverable, by: User, trigger: str) -> None:
    from . import quality
    if by.username == PLATFORM or by.id is None:
        from .autoflow import _manager
        by = _manager(db, project) or by
    if by.id is None:
        return
    try:
        quality.request_review(db, by, project, d2, trigger=trigger)
    except quality.QualityError:
        db.rollback()


def on_d1_signed(db: Session, project: Project, signer: User) -> None:
    """quality.sign 挂钩：D1 签署后立即生成 D2（开关同 AUTO_FLOW）。出错不影响签署本身。"""
    from .autoflow import enabled
    if not enabled():
        return
    try:
        db.refresh(project)
        generate(db, project, signer, TRIGGER_D1)
    except Exception as e:  # noqa: BLE001  签署已提交，生成失败由 worker 每小时 scan 兜底
        db.rollback()
        audit.record(db, actor=PLATFORM, action="d2.generate", result="error", project_code=project.code,
                     reason=type(e).__name__, trigger=TRIGGER_D1)


def scan(db: Session) -> list[str]:
    """兜底：D1 已签、D2 还没有正文的项目补生成（可重复执行；开关同 AUTO_FLOW）。"""
    from .autoflow import enabled
    if not enabled():
        return []
    rows = db.scalars(select(Deliverable).join(Project, Project.id == Deliverable.project_id)
                      .where(Project.deleted_at.is_(None), Project.terminated_on.is_(None),
                             Project.paused_on.is_(None), Deliverable.code == "D1",
                             Deliverable.status == "signed")).all()
    made = []
    for d1 in rows:
        p = d1.project
        d2 = _deliverable(p, "D2")
        if d2 is None or any(s.current_version for s in d2.sections):
            continue
        if generate(db, p, platform_user(), TRIGGER_SCAN):
            made.append(p.code)
    return made


# ---------- 卡片与自动提交 ----------

def open_cards(db: Session, project: Project) -> int:
    return len(db.scalars(select(Confirmation.id).where(Confirmation.project_id == project.id,
                                                       Confirmation.deliverable_code == "D2",
                                                       Confirmation.status == "open")).all())


def after_card(db: Session, card: Confirmation) -> bool:
    """D2 的卡片处理完：门禁已通过的立即自动提交（不等下一次评审）。"""
    if card.deliverable_code != "D2" or card.status != "resolved":
        return False
    from . import autoflow, quality
    project = card.project
    d2 = _deliverable(project, "D2")
    if d2 is None or d2.status != "drafting" or open_cards(db, project):
        return False
    r = quality.latest_done_review(db, d2)
    return bool(r is not None and autoflow.after_review(db, r))


# ---------- 页面数据 ----------

interview_live = agenda.d2_interview     # 五期 A59：现场访谈由议程服务按回传更新


def published_pack(db: Session, project: Project) -> dict:
    """已发布 D2 的调研包（五期 A59：调研助手只用它现场填答）。"""
    d2 = _deliverable(project, "D2")
    packs = survey.list_packs(db, project)
    if d2 is None or d2.status != "signed" or not packs:
        raise D2Error(409, "D2 调研包还没发布：项目经理签署 D2 后才能现场填答")
    return survey.pack_payload(db, project, packs[-1])


def state(db: Session, project: Project) -> dict[str, Any]:
    """D2 页“现在要你做”和状态标签（只放人要做的事）。"""
    d1, d2 = _deliverable(project, "D1"), _deliverable(project, "D2")
    basis = basis_dict(get_basis(db, project))       # 给页面编辑的依据原样返回；角色按叠加定制项后的算
    eff = effective_basis(db, project)
    todo: list[str] = []
    if d1 is None or d1.status != "signed":
        label = "等 D1 签署"
        todo.append("D1 启动包签署后自动生成调研包；现在可以先填生成依据")
    elif d2 is None or not any(s.current_version for s in d2.sections):
        label = "生成中"
    elif d2.status == "signed":
        label = "已发布 · 等客户回传"
    elif d2.status == "review":
        label = "待项目经理签署"
        todo.append("已自动交给项目经理签署，签署后即发布")
    else:
        label = "草稿 · 顾问审核"
        n = open_cards(db, project)
        if n:
            todo.append(f"处理 {n} 张待确认卡，处理完自动提交签署")
    if project.tier != "strict" and (d2 is None or d2.status != "signed"):
        todo += [f"补填受访人：{r}" for r in roles(project, eff) if not basis["interviewees"].get(r)]
    live = interview_live(db, project) if d2 is not None and d2.status == "signed" and survey.list_answers(db, project) else []
    return {"status": label, "todo": todo, "basis": basis, "roles": roles(project, eff),
            "editable": not (d2 is not None and d2.status == "signed"), "strict": project.tier == "strict",
            "interview": live}
