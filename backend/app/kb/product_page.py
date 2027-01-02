"""六期 #1751：知识中心 › 产品页（总成 6.6）一次聚合（6.0 第 7 条）：页头指标 + 六个页签摘要 + 黄金样例。只读，不新增表、无迁移。

页头指标（都能由测试复算）：
- 题库覆盖率 = 产品视图所选检查点里，至少有一道启用题（本产品题库、题的 checkpoints 含该检查点）的个数 ÷ 所选检查点总数；
  题的检查点来自 E1 题库文件 checkpoints，导入时存进 variants._meta（app/project/survey._validate），未重导的老题不计。
- 基线版本 = 产品配置 version（问卷、资料清单、观察清单的版本随产品配置，A234）；模板包当前生效版另列。
- 在用项目数 = 立项快照产品为本产品、未删除、未终止、未验收的项目数（练习项目不算）；代号只列当前用户是成员的（见下 in_use_codes，红线 6）。
- 待审基线候选数 = 待审批的“模板与产品基线升版候选”卡（owner_gate TPL）里 target 以本产品代号开头的张数；只给知识管理员。
问卷槽状态（#2442 v10 kprod）：题库 / 空槽；知识管理员另见第三态“待审候选”——待审批 TPL 卡里 target 为本产品、basis 含该检查点
  全码或其控制项的张数（candidates），其他角色不给。
交付件结构“章节来源”（#2442）逐行写：文稿类 = 格式骨架 + 产品基线章节 N 节，工具类 = 程序生成 + 产品基线章节；
  分析阶段交付件（差距分析）另加行业包监管段（产品有行业依据时）。
分工（#2445 负责人选 A）：本体控制项扩展属性 default_owner / corroborate（extensions_v1 登记的角色型维度，人写或 Agent 置信 ≥0.8）
  有值时优先，source=本体；没有时按下面访谈角色推，source=推算。适合方式另并入检查点 methods（examine→料、interview→谈、test→验）。
分工（#2453 v10 kprod）：按控制项一行，默认主责 / 默认印证取产品访谈角色（inputs.personas）里关注含该控制项原域的，
  题库受访角色命中多的在前、并列按配置顺序；第一个为主责、其余印证。适合方式按本产品题库渠道推：自评→问、访谈 / 讨论→谈、
  预填→料、带观察提示的现场题→看。立项后成为信息源地图的 Agent 默认版本（roles_note）。
观察、资料页签列见 #2441（_observe / _docs）。
在用项目代号（in_use_codes）：只列当前用户是成员的在用项目（红线 6），其他只见数。
页签“层”：公司格式骨架（模板包报告框架）/ 产品基线（产品配置）/ 行业包（industry_basis）。
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Project, ProjectConfig, ProjectMember, RuntimeConfigItem, RuntimeConfigVersion, SurveyQuestion
from . import ontology

SKELETON, BASELINE, INDUSTRY = "公司格式骨架", "产品基线", "行业包"
REVIEW_NAMES = {"sign": "签", "full": "签", "review": "审", "light": "审", "glance": "看", "exempt": "免"}


class ProductPageError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def _question_checkpoints(db: Session, code: str) -> tuple[dict[str, int], dict[str, list[str]]]:
    """本产品启用题按检查点计数（检查点全码，如 SOC.ORG.01.a）；另给每个检查点首道封闭题（按题号）的选项文字。

    #2430（v10 kprod 问卷“闭合选项 1～5 级”）：选项按键序即级序（导入时已去掉“不清楚”），前端按序标 1、2、3……
    """
    from ..project.survey import question_meta

    out: dict[str, int] = {}
    options: dict[str, list[str]] = {}
    for q in db.scalars(select(SurveyQuestion).where(SurveyQuestion.enabled.is_(True)).order_by(SurveyQuestion.qid)):
        if q.products and code not in q.products:
            continue
        for cp in question_meta(q).get("checkpoints") or []:
            out[str(cp)] = out.get(str(cp), 0) + 1
            if q.kind == "closed" and q.options and str(cp) not in options:
                options[str(cp)] = [str(o.get("label", "")) for o in q.options]
    return out, options


def _slots(view: ontology.View, raw: Mapping[str, Mapping[str, Any]], have: dict[str, int],
           options: Mapping[str, list[str]] | None = None,
           cand: dict[str, list[dict[str, Any]]] | None = None) -> list[dict[str, Any]]:
    out = []
    for sel in view.controls:
        objectives = {str(c.get("id")): str(c.get("objective", "")) for c in (raw.get(sel.id) or {}).get("checkpoints") or []}
        for cp in sel.checkpoints:
            full = f"{sel.id}.{cp}"
            out.append({"checkpoint": full, "control": sel.id, "objective": objectives.get(cp, ""),
                        "questions": have.get(full, 0), "status": "题库" if have.get(full) else "空槽",
                        "options": list((options or {}).get(full, []))})
            if cand is not None:
                mine = cand.get(full, []) + cand.get(sel.id, [])
                n = len(mine)
                out[-1]["candidates"] = n
                out[-1]["candidate_list"] = mine[:5]
                if n:
                    out[-1]["status"] = "待审候选"
    return out


def _in_use_where(code: str) -> tuple[Any, ...]:
    return (ProjectConfig.product == code, Project.deleted_at.is_(None), Project.terminated_on.is_(None),
            Project.accepted_on.is_(None), ~Project.code.startswith("PRACTICE-"))


def in_use(db: Session, code: str) -> int:
    return int(db.scalar(select(func.count(func.distinct(Project.id))).join(ProjectConfig, ProjectConfig.project_id == Project.id)
                         .where(*_in_use_where(code))) or 0)


def in_use_codes(db: Session, code: str, user_id: int | None) -> list[str]:
    """当前用户是成员的在用项目代号（红线 6：非成员看不到项目）。"""
    if user_id is None:
        return []
    return sorted(set(db.scalars(select(Project.code).join(ProjectConfig, ProjectConfig.project_id == Project.id)
                                 .join(ProjectMember, ProjectMember.project_id == Project.id)
                                 .where(ProjectMember.user_id == user_id, *_in_use_where(code)))))


WAYS = ("问", "料", "谈", "看", "验")                     # v10 kprod 适合方式顺序
CHANNEL_WAY = {"self": "问", "onsite": "谈", "discussion": "谈", "prefill": "料"}
METHOD_WAY = {"examine": "料", "interview": "谈", "test": "验"}   # #2445：检查点 methods → 适合方式
ROLES_NOTE = "项目立项后成为信息源地图的 Agent 默认版本；项目里人改的格子结项时回写候选。"


def _bank(db: Session, code: str) -> list[tuple[SurveyQuestion, dict[str, Any]]]:
    from ..project.survey import question_meta

    return [(q, question_meta(q)) for q in db.scalars(select(SurveyQuestion).where(SurveyQuestion.enabled.is_(True))
                                                      .order_by(SurveyQuestion.qid)) if not q.products or code in q.products]


def _roles(view: ontology.View, raw: Mapping[str, Mapping[str, Any]], personas: list[dict[str, Any]],
           bank: list[tuple[SurveyQuestion, dict[str, Any]]]) -> list[dict[str, Any]]:
    out = []
    for sel in view.controls:
        dom = str((raw.get(sel.id) or {}).get("domain", ""))
        qs = [m for q, m in bank if q.control == sel.id]
        hits = {r: sum(r in (m.get("roles") or []) for m in qs) for r in (str(p.get("role", "")) for p in personas)}
        fit = [str(p.get("role", "")) for p in personas if dom and dom in (p.get("focus") or [])]
        fit.sort(key=lambda r: -hits.get(r, 0))          # 稳定排序：并列保持配置顺序
        ctl = raw.get(sel.id) or {}
        ways = {CHANNEL_WAY.get(str(m.get("channel") or ""), "") for m in qs} | ({"看"} if any(m.get("tips") for m in qs) else set())
        ways |= {METHOD_WAY.get(str(x), "") for cp in ctl.get("checkpoints") or [] for x in cp.get("methods") or []}
        attrs = ontology.effective_attrs(ctl.get("attrs") or {})
        owner, corr = attrs.get("default_owner"), attrs.get("corroborate")
        lead = owner if isinstance(owner, str) and owner else (fit[0] if fit else "")
        witness = list(corr) if isinstance(corr, list) and corr else [r for r in fit if r != lead]
        out.append({"control": sel.id, "name": str(ctl.get("name", "")), "domain": dom, "lead": lead, "witness": witness,
                    "source": "本体" if owner or corr else "推算", "ways": [w for w in WAYS if w in ways], "layer": BASELINE})
    return out



def _pending_cards(db: Session, code: str) -> list[dict[str, Any]]:
    from ..services import owner_gate

    pat = re.compile(rf"{re.escape(code)}(?![A-Za-z0-9])")
    rows = db.execute(select(RuntimeConfigVersion.id, RuntimeConfigItem.value)
                      .join(RuntimeConfigVersion, RuntimeConfigVersion.id == RuntimeConfigItem.version_id)
                      .where(RuntimeConfigVersion.status == owner_gate.PENDING, RuntimeConfigItem.key.like(owner_gate.TPL + "%"))
                      .order_by(RuntimeConfigVersion.id))
    return [{**(v or {}), "_approval": vid} for vid, v in rows if pat.match(str((v or {}).get("target") or ""))]


def pending_candidates(db: Session, code: str) -> int:
    return len(_pending_cards(db, code))


def _basis_cards(cards: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """basis 键（检查点全码或控制项）→ 指向它的待审卡明细（#2620：问卷“候选：触发 · 类别”，不带草稿正文与来源项目代号）。"""
    out: dict[str, list[dict[str, Any]]] = {}
    for c in cards:
        for b in {str(x) for x in c.get("basis") or []}:
            out.setdefault(b, []).append({"approval": c.get("_approval"), "trigger": str(c.get("trigger") or ""),
                                          "kind": str(c.get("kind") or "")})
    return out


def _source(d: Any, industry: bool) -> str:
    parts = ["格式骨架" if d.edit == "doc" else "程序生成", f"产品基线章节 {len(d.outline)} 节" if d.outline else "产品基线"]
    if industry and d.stage == "分析":
        parts.append("行业包监管段")
    return " + ".join(parts)


def build(db: Session, code: str, *, admin: bool, user_id: int | None = None) -> dict[str, Any]:
    from ..products import config, packs
    from . import panorama as pn

    code = code.strip().upper()
    prod = config.catalog().products.get(code)
    if prod is None:
        raise ProductPageError(404, "没有这个产品")
    onto = ontology.load()
    try:
        view = ontology.view_of(prod, onto)
    except ValueError:
        view = ontology.View(product=code, controls=())
    raw = pn.catalog()
    cards = _pending_cards(db, code) if admin else None
    slots = _slots(view, raw, *_question_checkpoints(db, code), _basis_cards(cards) if cards is not None else None)
    covered = sum(1 for s in slots if s["questions"])
    try:
        pack: dict[str, Any] | None = packs.get(code)
    except packs.PackError:
        pack = None
    files = (pack or {}).get("files") or []
    inputs = (prod.raw or {}).get("inputs") or {}

    scope = [{"domain": onto.controls[s.id].domain_key if s.id in onto.controls else "", "control": s.id,
              "name": str((raw.get(s.id) or {}).get("name", "")), "checkpoints": len(s.checkpoints),
              "required": s.required, "layer": BASELINE} for s in view.controls]
    scope += [{"domain": "", "control": "", "name": f"{ind} 行业依据 {len(basis)} 项", "checkpoints": None,
               "required": True, "layer": f"{INDUSTRY} · {ind}"} for ind, basis in prod.industry_basis.items()]
    scope += [{"domain": "", "control": "", "name": f["title"], "checkpoints": None, "required": True, "layer": SKELETON}
              for f in files if f["kind"] == "report"]
    bank = _bank(db, code)
    roles = _roles(view, raw, [p for p in inputs.get("personas") or [] if isinstance(p, dict)], bank)
    observe = [_observe(q, m) for q, m in bank if m.get("channel") == "onsite"]
    docs = _docs(inputs)
    ind = bool(prod.industry_basis)
    outputs = [{"code": d.code, "title": d.title, "stage": d.stage, "source": _source(d, ind),
                "review": REVIEW_NAMES.get(d.review_profile, ""),
                "layer": (f"{SKELETON} + " if d.edit == "doc" else "") + BASELINE
                + (f" + {INDUSTRY}" if ind and d.stage == "分析" else "")}
               for d in prod.deliverables]

    head: dict[str, Any] = {
        "coverage": {"rate": round(100 * covered / len(slots)) if slots else 0, "covered": covered, "total": len(slots)},
        "baseline": {"version": prod.version, "expert_review": prod.expert_review,
                     "pack": (pack or {}).get("current")},
        "in_use": in_use(db, code), "in_use_codes": in_use_codes(db, code, user_id)}
    if admin:
        head["candidates"] = len(cards or [])
    return {"code": code, "name": prod.name, "view_kind": prod.view_kind, **head,
            "roles_note": ROLES_NOTE,
            "tabs": {"scope": scope, "roles": roles, "questions": slots, "observe": observe, "docs": docs, "outputs": outputs},
            "samples": [_sample(f, pack) for f in files if f["kind"] == "sample"]}


SAMPLE_PURPOSE = "示范报告结构与写法"


def _sample(f: dict[str, Any], pack: dict[str, Any] | None) -> dict[str, Any]:
    """#2040 产品页黄金样例：来源、用途取 pack.yaml 登记值；没登记时来源写模板包现行版本，用途写默认。"""
    cur = (pack or {}).get("current") or {}
    src = f.get("source") or (f"产品模板包 {cur.get('label')}" if cur.get("label") else "产品模板包")
    return {"key": f["key"], "title": f["title"], "source": src, "purpose": f.get("purpose") or SAMPLE_PURPOSE}


def _observe(q: SurveyQuestion, meta: Mapping[str, Any]) -> dict[str, Any]:
    """#2441 观察行（60-v10 kprod：编号 / 观察项 / 两行提示）：观察项取题面，提示取题库 observe_tips（导入存 _meta.tips）；
    题库没写提示时 tips 为空、tips_missing 为真，先列缺，内容由线2 补题库。"""
    tips = [str(t) for t in meta.get("tips") or []][:2]
    return {"qid": q.qid, "control": q.control, "item": q.text, "tips": tips, "tips_missing": not tips, "layer": BASELINE}


def _docs(inputs: Mapping[str, Any]) -> list[dict[str, Any]]:
    """#2441 资料行（60-v10 kprod：资料 / 对应检查点 / 层）：检查点取产品配置 inputs.materials[].checkpoints；没配置时为空（界面写“待配置”）。"""
    return [{"id": str(m.get("id", "")), "name": str(m.get("name", "")), "provider": str(m.get("provider", "")),
             "required": bool(m.get("required")),
             "checkpoints": [str(c).strip() for c in m.get("checkpoints") or [] if str(c).strip()], "layer": BASELINE}
            for m in inputs.get("materials") or [] if isinstance(m, dict)]

