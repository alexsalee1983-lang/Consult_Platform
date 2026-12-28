"""六期 A90、A91：交付件与项目页按 B70 对账三态显示知识能不能写（docs/知识健康口径v3.3.md 第四节、第七节第 10 行）。

- A90 章节：本项目产品在项目实际行业（地域暂按中国大陆）上对账，章节键“产品.交付件.ch章号”（C10 槽位 chapter 写法）
  取对账章节状态：可写 / 勉强（把握不大）/ ⛔不能写 / 需求未定义（灰，不提示）。
- A90 引用：正文引用的知识条目按对账同一可信、时效规则逐条判：即将生效、未达可信等级、冲突未决、待复查 → 把握不大；
  下线、废止仍由质量门禁 kb_ref_states 判阻断，这里不重复。
- 质量门禁：把握不大的章与引用只出“建议”提示（不阻断）；⛔不能写的章出可驳回阻断（rule=kb_blocked），
  由项目经理写理由驳回（复用评审驳回，理由进 ReviewWaiver 与审计），或补齐知识后重新评审。
- A91 项目页一行：知识 N 章不能写（本产品已定义需求的章节里不能写的章数）· 客户资料 N 项未到（待客户补证的事实卡），分开显示；
  另给本项目可写率（项目实际行业 × 地域）与点开定位的健康总览格子，只出计数与编号，不带槽位明细。
纯程序、只读、不调模型；只出编号、计数与状态，不含正文与客户原文。资质边界：只说知识够不够支撑差距分析与整改建议。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import clock
from ..kb import meta, reconcile
from ..kb import refs as kb_refs
from ..models import Deliverable, KbItem, KbVersion, Project, ProjectConfig
from . import bulk

RULE = "kb_blocked"
WEAK_RULE = "kb_weak"
DIMENSION = "知识可写"
JURISDICTION = "CN"                    # 项目暂无辖区字段，按中国大陆
STATUS_LABEL = {"writable": "可写", "weak": "勉强", "blocked": "不能写", "grey": "未定义"}
LAYER_OF = {t: layer for layer, types in meta.KNOWLEDGE_LAYERS.items() for t in types}


def context(db: Session, p: Project) -> tuple[str, str, str]:
    """项目的 产品、行业（别名归一）、地域（立项预检按本项目组合当场对账，口径 v3.4 X21）。"""
    from ..services.indicators_v4 import _industry_of

    got = bulk.rows(db, "config_product", p.id, lambda ids: bulk.group(db.execute(select(
        ProjectConfig.project_id, ProjectConfig.product).where(ProjectConfig.project_id.in_(ids))).all(), lambda r: r[0]))
    prod = (got[0][1] if got else None) if got is not None else db.scalar(
        select(ProjectConfig.product).where(ProjectConfig.project_id == p.id))
    return str(prod or (p.service or "").strip().split(" ")[0]).upper(), _industry_of(p.industry), JURISDICTION


def chapter_key(product: str, dcode: str, seq: int) -> str:
    return f"{product}.{dcode}.ch{seq}"


def _run(db: Session, p: Project, eng: reconcile.Engine | None = None) -> tuple[str, dict[str, Any] | None]:
    """本项目产品在项目行业 × 地域上的对账结果；产品没有新格式槽位（需求未定义）返回 None，不读供给。"""
    product, industry, jur = context(db, p)
    if eng is None:
        dem = reconcile.demands().get(product)
        if dem is None or not dem.chapters:
            return product, None
        eng = bulk.shared(db, "reconcile_engine", lambda: reconcile.Engine(db))   # 列表批量时整次请求共用一个
    if product not in eng.demands or not eng.demands[product].chapters:
        return product, None
    return product, eng.run(product, industry, jur)


def chapter_states(result: dict[str, Any] | None, product: str, dcode: str) -> dict[str, dict[str, Any]]:
    """对账结果里本交付件各章：{章节键: {status, label, slots（非可用槽位编号与原因）}}。"""
    if not result:
        return {}
    prefix = f"{product}.{dcode}.ch"
    out = {}
    for c in result["chapter_list"]:
        if not c["chapter"].startswith(prefix) or c["status"] == "grey":
            continue
        weak = [{"slot": s["slot"], "layer": s["layer"], "state": s["state"],
                 "reasons": [reconcile.REASONS[r] for r in s["reasons"]]} for s in c["slots"] if s["state"] != "ok"]
        out[c["chapter"]] = {"status": c["status"], "label": STATUS_LABEL[c["status"]], "slots": weak[:20]}
    return out


def ref_marks(db: Session, refs: set[str], today: date | None = None) -> dict[str, str]:
    """引用的知识条目里把握不大的：{编号: 原因}。可信与时效规则同 B70 对账；不在三层类型里的条目不判。"""
    if not refs:
        return {}
    today = today or clock.today()
    rules = reconcile.load_rules()
    resolved = {k: r for k, r in kb_refs.resolve(db, refs).items() if not r.retired and r.current_version_id}
    items = {i.id: i for i in db.scalars(select(KbItem).where(KbItem.id.in_({r.item_id for r in resolved.values()})))}
    vers = {v.id: v for v in db.scalars(select(KbVersion).where(
        KbVersion.id.in_({r.current_version_id for r in resolved.values()})))}
    out: dict[str, str] = {}
    for ref, r in resolved.items():
        i, v = items.get(r.item_id), vers.get(r.current_version_id or 0)
        layer = LAYER_OF.get(i.doc_type) if i is not None else None
        if i is None or v is None or layer is None:
            continue
        s = reconcile.supply_of(i, v, today, rules)
        if s.state == "upcoming":
            out[ref] = f"即将生效（{s.effective}）" if s.effective else "即将生效"
        elif s.state == "stale":
            out[ref] = "过时，待复查"
        elif s.conflict:
            out[ref] = "做法有冲突未决"
        elif not reconcile.is_trusted(s, layer, rules):
            out[ref] = "未经核验或专家认可"
    return out


def chapter_status(db: Session, p: Project, dcode: str, seq: int) -> str:
    """本章此刻的知识状态（writable / weak / blocked）；需求未定义返回空串。写正文时记进版本来源（总成 6.8 A3）。"""
    product, result = _run(db, p)
    st = chapter_states(result, product, dcode).get(chapter_key(product, dcode, seq))
    return st["status"] if st else ""


def _written_status(d: Deliverable) -> dict[int, str]:
    """各章当前版本写正文时记下的知识状态（老版本没记为空串）。"""
    from . import deliverables

    out: dict[int, str] = {}
    for s in d.sections:
        v = deliverables.get_version(s)
        out[s.seq] = str((v.sources or {}).get("kb_status", "")) if v is not None else ""
    return out


def _cited(d: Deliverable, versions: dict | None) -> dict[int, set[str]]:
    from . import deliverables

    out: dict[int, set[str]] = {}
    for s in d.sections:
        if versions is None:
            v = deliverables.get_version(s)
        else:
            ver = int(versions.get(str(s.seq), 0) or 0)
            v = deliverables.get_version(s, ver) if ver else None
        if v is not None:
            out[s.seq] = {x["ref"] for x in (v.sources or {}).get("knowledge", []) if x.get("found")}
    return out


def deliverable_view(db: Session, p: Project, d: Deliverable) -> dict[str, Any]:
    """GET …/deliverables/{dcode}/kb-writable：各章知识三态与把握不大的引用。"""
    product, result = _run(db, p)
    states = chapter_states(result, product, d.code)
    cited = _cited(d, None)
    marks = ref_marks(db, set().union(*cited.values()) if cited else set())
    was = _written_status(d)
    sections = []
    for s in d.sections:
        st = states.get(chapter_key(product, d.code, s.seq))
        weak = [{"ref": x, "why": marks[x]} for x in sorted(cited.get(s.seq, set())) if x in marks]
        sections.append({"seq": s.seq, "status": st["status"] if st else "grey",
                         "label": st["label"] if st else STATUS_LABEL["grey"],
                         "slots": st["slots"] if st else [], "weak_refs": weak,
                         # 总成 6.8 A3：写正文时不能写 / 勉强，现在可写 → 工作台“知识有更新 · 重写本章”；重写即消失
                         "kb_updated": bool(st) and st["status"] == "writable" and was.get(s.seq) in ("weak", "blocked")})
    return {"product": product, "sections": sections}


def _issue(severity: str, loc: str, problem: str, suggestion: str, rule: str) -> dict:
    return {"location": loc, "dimension": DIMENSION, "severity": severity, "problem": problem,
            "suggestion": suggestion, "by": "rule", "rule": rule, "category": DIMENSION}


def review_issues(db: Session, p: Project, d: Deliverable, versions: dict) -> list[dict]:
    """质量评审的知识可写问题：⛔ 章可驳回阻断（写理由），把握不大的章与引用只作“建议”提示。"""
    product, result = _run(db, p)
    states = chapter_states(result, product, d.code)
    cited = _cited(d, versions)
    marks = ref_marks(db, set().union(*cited.values()) if cited else set())
    out: list[dict] = []
    for s in d.sections:
        loc = f"第 {s.seq} 章 {s.title}"
        st = states.get(chapter_key(product, d.code, s.seq))
        if st and st["status"] == "blocked":
            slots = "、".join(x["slot"] for x in st["slots"] if x["state"] == "missing")[:200]
            out.append(_issue("阻断", loc, f"本章知识不能写：必填或依据槽位缺（{slots}）",
                              "等平台补齐知识后重新评审；确需先交付，由项目经理写理由驳回", RULE))
        elif st and st["status"] == "weak":
            out.append(_issue("建议", loc, "本章知识勉强：有槽位只达勉强",
                              "核对本章结论与依据，必要时请产品专家复核", WEAK_RULE))
        weak = sorted(x for x in cited.get(s.seq, set()) if x in marks)
        if weak:
            out.append(_issue("建议", loc, f"引用的知识勉强：{'、'.join(f'{x}（{marks[x]}）' for x in weak[:10])}",
                              "核对这些引用，或改引已认可的现行条目", WEAK_RULE))
    return out


def project_line(db: Session, p: Project) -> dict[str, Any]:
    """GET /api/projects/{code}/kb-line：知识 N 章不能写 · 客户资料 N 项未到（分开计）。"""
    from . import card_model

    product, result = _run(db, p)
    prefix = f"{product}."
    chapters = [c for c in (result or {}).get("chapter_list", []) if c["status"] != "grey" and c["chapter"].startswith(prefix)]
    blocked = sorted(c["chapter"] for c in chapters if c["status"] == "blocked")
    client = sum(1 for c in card_model.fact_cards(db, p) if c["owner"] == "client")
    jur = (result or {}).get("jurisdiction", "")
    return {"product": product, "defined": bool(chapters), "chapters": len(chapters),
            "knowledge_blocked": len(blocked), "blocked_chapters": blocked[:50], "client_missing": client,
            "industry": (result or {}).get("industry", ""), "rate": (result or {}).get("rate"),
            "region": reconcile.region_name(jur) if jur else "", "cell": focus_cell(result, product)}


def focus_cell(result: dict[str, Any] | None, product: str) -> str:
    """A91 点开要定位的健康总览格子（“产品:控制域”）：不能写的章最多的域，没有就取勉强可写最多的；都没有给空。"""
    cells = (result or {}).get("cells") or {}
    score = {d: (c.get("chapters", {}).get("blocked", 0), c.get("chapters", {}).get("weak", 0)) for d, c in cells.items()}
    best = max(sorted(score), key=lambda d: score[d], default="")
    return f"{product}:{best}" if best and any(score[best]) else ""
