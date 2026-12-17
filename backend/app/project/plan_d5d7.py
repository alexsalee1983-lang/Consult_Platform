"""⑮ 目标方案与实施路线图（六期 A115，`docs/项目交付整体框架.md` v0.3 第 ⑮ 步、示意 36）。

不建表、不迁移：D5、D7 仍是两件交付件（数据、质量门、交付链编号不变），本模块只把两件并成一个工作页和一份导出。
- 工作页（workpage）：沿用 A113 文稿型骨架，D5、D7 每章按 B70 对账给知识可写点与缺口，勉强只出骨架、不能写 blocked；
  只放待你处理：需更新的章、知识不能写 / 勉强的章、项目包缺四要素、追溯不到 D4 发现的措施、没有措施覆盖的 D4 发现、
  A68 D6 文件没有措施行；为 0 的不列。
- 起草前再取一次可写状态（writable）：每次现算 B70 对账，不用工作页打开时的旧结果；仍不足的章只出骨架。
- 路线图（roadmap）：程序从 D7 结构化真源（structured.load）出甘特数据（短 / 中 / 长期分段、起止月），逐项校验
  四要素（优先级、责任部门、周期、验收标准，公共规范 4.2）并追溯 D4 发现编号（发现表真源）。
- 合成 Word（export_docx）：D5 在前、D7 在后，一份文件；章节标题带原交付件编号（D5-1、D7-2），未签署一律标草稿；
  对外文本过资质边界与机密级硬规则、质量事件冻结同单件导出。
  六期 A117：开过方案评审回流的，末尾附“附件　评审意见处理表”（plan_review.table_rows，严格保护不含意见原文）。
- 评审 PPT（review_pptx）：复用 A113 中期汇报抽页版式（d4_midterm.open_deck）：目标方案要点 + 路线图（短 / 中 / 长期、
  甘特）+ 项目包（四要素与追溯）+ 请您评审。
- 六期 A129：取舍结果进目标方案与路线图——工作页带关键方向（tradeoffs.directions），改选晚于 D5 / D7 写入的列
  “方向改选后需更新”，未定的列“待您决定的取舍点”；合成 Word 在目标方案后加“关键方向取舍”一节；评审 PPT 加
  “待您决定的取舍点”页。
只写差距分析、符合性初判、整改建议，不出具任何测评、认证结论。审计只记计数、长度、编号，不记正文。
"""
from __future__ import annotations

import hashlib
import io
import secrets
from typing import Any

from docx.oxml.ns import qn
from lxml import etree
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..models import Deliverable, Project, User
from ..services import quality_incidents
from . import d4_midterm, findings, gap_judgement, multifile, outward, structured, tradeoffs
from . import deliverables as dsvc
from . import export as ex
from .export import ExportResult
from ..core.errors import ServiceError

CODES = ("D5", "D7")
NAME = "目标方案与实施路线图"
ELEMENTS = (("priority", "优先级"), ("owner", "责任部门"), ("period", "周期"), ("acceptance", "验收标准"))
PLACEHOLDERS = {"待定", "待补", "无", "—", "-", "TBD", "tbd"}
NO_TRACE = "（没有对应发现）"
REVIEW_POINTS = (
    "目标方案：运营模型、人员测算与流程是否符合贵方实际",
    "实施路线图：短 / 中 / 长期安排与资源是否可行",
    "项目包：每项的优先级、责任部门、周期、验收标准是否认可",
)


class PlanError(ServiceError):
    pass


def _deliverable(project: Project, code: str) -> Deliverable | None:
    return next((d for d in project.deliverables if d.code == code), None)


# ---- 工作页 ----

def _part(db: Session, project: Project, code: str) -> dict[str, Any]:
    d = _deliverable(project, code)
    kb = d4_midterm._kb_chapters(db, project, code)
    sections = [d4_midterm._section(seq, title, stale, kb.get(seq))
                for seq, title, stale in d4_midterm._chapters(d, code)]
    return {"code": code, "title": d.title if d is not None else "", "status": d.status if d is not None else "",
            "sections": sections}


def writable(db: Session, project: Project, code: str, seq: int) -> dict[str, Any]:
    """起草前再取一次可写状态（现算，不缓存）。"""
    code = code.strip().upper()
    if code not in CODES:
        raise PlanError(404, "本工作页只含 D5、D7")
    sec = next((s for s in _part(db, project, code)["sections"] if s["seq"] == seq), None)
    if sec is None:
        raise PlanError(404, f"{code} 没有第 {seq} 章")
    return {"deliverable": code, **sec}


def workpage(db: Session, project: Project) -> dict[str, Any]:
    parts = [_part(db, project, c) for c in CODES]
    rm = roadmap(db, project)
    todo: list[dict[str, Any]] = []

    def add(kind: str, text: str, refs: list) -> None:
        if refs:
            todo.append({"kind": kind, "text": text, "count": len(refs), "refs": refs})

    def chapters(pred: Any) -> list[str]:
        return [f"{p['code']}-{s['seq']}" for p in parts for s in p["sections"] if pred(s)]
    add("stale", "需更新的章", chapters(lambda s: s["stale"]))
    add("kb_blocked", "知识不能写的章（补齐知识或由项目经理写理由驳回）", chapters(lambda s: s["mode"] == "blocked"))
    add("kb_weak", "知识勉强的章只出骨架，待你补写", chapters(lambda s: s["mode"] == "skeleton"))
    add("elements", "项目包缺四要素（优先级、责任部门、周期、验收标准）", [b["id"] for b in rm["bars"] if b["missing"]])
    add("untraced", "措施追溯不到 D4 发现编号", [b["id"] for b in rm["bars"] if b["untraced"]])
    add("uncovered", "D4 不符合 / 部分符合的发现还没有措施覆盖", rm["uncovered"])
    add("files", "D6 文件还没有对应措施行", rm["files_missing"])
    dirs = tradeoffs.directions(db, project)
    add("tradeoff_stale", "方向改选后目标方案、路线图需更新", [f"方向 {d['no']}" for d in dirs if d["stale"]])
    add("tradeoff_open", "未定方向已列入方案评审“待您决定的取舍点”",
        [f"方向 {d['no']}" for d in dirs if d["state"] == "pending"])
    d4 = _deliverable(project, "D4")
    return {"parts": parts, "todo": todo, "roadmap": {**rm, "measures": len(rm["bars"])},
            "basis": {"d4_status": d4.status if d4 is not None else ""},
            "tradeoffs": {"directions": dirs, "summary": tradeoffs.summary(dirs)}}


# ---- 路线图出图、四要素、追溯 ----

def _int(v: Any, default: int) -> int:
    try:
        return max(1, min(int(v), structured.HORIZON_MONTHS))
    except (TypeError, ValueError):
        return default


def _phase(start: int) -> str:
    return next((k for k, (lo, hi) in structured.PHASES.items() if lo <= start <= hi), "长期")


def roadmap(db: Session, project: Project) -> dict[str, Any]:
    data = structured.load(db, project.id, "D7") or {}
    rows = findings.list_for_project(db, project)
    fids = {f.fid for f in rows}
    bars: list[dict[str, Any]] = []
    for m in data.get("measures") or []:
        if not isinstance(m, dict):
            continue
        start = _int(m.get("start_month"), 1)
        end = min(start + _int(m.get("months"), 1) - 1, structured.HORIZON_MONTHS)
        gaps = [str(g) for g in m.get("gaps") or []]
        phase = m.get("phase") if m.get("phase") in structured.PHASES else _phase(start)
        bars.append({"id": str(m.get("id", "")), "title": str(m.get("title", "")), "phase": phase,
                     "start": start, "end": end,
                     **{k: str(m.get(k, "") or "").strip() for k, _ in ELEMENTS},
                     "missing": [label for k, label in ELEMENTS
                                 if str(m.get(k, "") or "").strip() in PLACEHOLDERS | {""}],
                     "trace": [g for g in gaps if g in fids],
                     "untraced": [g for g in gaps if g not in fids] or ([] if gaps else [NO_TRACE]),
                     "files": [str(f) for f in m.get("files") or []]})
    bars.sort(key=lambda b: (b["start"], b["id"]))
    covered = {g for b in bars for g in b["trace"]}
    done = {f for b in bars for f in b["files"]}
    files = [r.file_key for r in multifile.measure_files(db, project)] if bars else []
    return {"phases": [{"name": k, "start": lo, "end": hi, "count": sum(b["phase"] == k for b in bars)}
                       for k, (lo, hi) in structured.PHASES.items()],
            "bars": bars, "horizon": max((b["end"] for b in bars), default=0),
            "uncovered": [f.fid for f in rows if f.conclusion in gap_judgement.CARD and f.fid not in covered]
            if bars else [],
            "files_missing": [k for k in files if k not in done]}


# ---- 合成 Word ----

def _parts_for_export(project: Project) -> list[Deliverable]:
    ds = [d for c in CODES if (d := _deliverable(project, c)) is not None and d.sections]
    if not ds:
        raise PlanError(409, "D5、D7 都还没有大纲，不能导出")
    return ds


def _guard(db: Session, user: User, project: Project, ds: list[Deliverable], action: str, extra: list[str]) -> None:
    for d in ds:
        if (frozen := quality_incidents.export_frozen(db, project.code, d.code)) is not None:
            audit.record(db, actor=user.username, action=action, result="blocked", project_code=project.code,
                         deliverable=d.code, reason="quality_incident_frozen", incident=frozen)
            db.commit()
            raise PlanError(409, f"{d.code} 因质量事件 #{frozen} 冻结导出，事件复盘关闭后恢复")
    text = "\n".join([*(f"{s.title}\n{v.body if (v := dsvc.get_version(s)) else ''}" for d in ds for s in d.sections),
                      *extra])
    if hits := outward.check(text):
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=project.code,
                     reason="outward_rule", categories=hits)
        db.commit()
        raise PlanError(422, f"{NAME}正文命中对外硬规则（{'、'.join(hits)}），改正后再导出")


def export_docx(db: Session, user: User, project: Project) -> ExportResult:
    from . import plan_review                                 # 六期 A117：评审意见处理表作附件
    ds = _parts_for_export(project)
    appendix = plan_review.table_rows(db, project)
    table = plan_review.table_markdown(appendix) if appendix else ""
    dir_lines = [tradeoffs.direction_line(d) for d in tradeoffs.directions(db, project)]
    unpicked = [tradeoffs.appendix_line(x) for x in tradeoffs.appendix(db, project)]   # A244：未选项进附录留痕
    _guard(db, user, project, ds, "plan.export", [*dir_lines, *unpicked, table])
    try:
        doc, template_kind = ex._load_template()
    except ex.ExportError as e:
        raise PlanError(e.status, str(e.detail)) from e
    now = utcnow().astimezone(ex.TZ)
    export_id = secrets.token_hex(4).upper()
    draft = any(d.status != "signed" for d in ds) or len(ds) < len(CODES)
    rev = " / ".join(f"{d.code} v{d.revision}" for d in ds)
    status = "、".join(f"{d.code} {ex.STATUS_NAMES.get(d.status, d.status)}" for d in ds)
    values = {"{{项目代号}}": project.code, "{{服务}}": project.service, "{{行业}}": project.industry,
              "{{交付件编号}}": "+".join(d.code for d in ds), "{{交付件名称}}": NAME, "{{修订}}": rev,
              "{{导出日期}}": now.strftime("%Y-%m-%d"), "{{状态}}": status}
    values = {k: ex._xml_safe(v) for k, v in values.items()}
    anchor = None
    for p in list(ex._paragraphs_everywhere(doc)):
        if p.text.strip() == ex.BODY_MARK and anchor is None and p._parent is doc._body:
            anchor = p
            continue
        ex._replace_in_paragraph(p, values)
    notes = ex._Footnotes(doc)
    labels: dict[str, str] = {}
    for d in ds:
        labels.update(ex._source_labels(db, project, d))
    w = ex._Writer(doc, anchor, notes, labels)
    if anchor is None and template_kind == "builtin":
        ex._cover(doc, NAME, [f"项目：{project.code}", f"服务：{ex._xml_safe(project.service)}",
                              f"修订：{rev}　状态：{status}", f"导出日期：{now:%Y-%m-%d}"])
    versions: dict[str, int] = {}
    pending_dirs = bool(dir_lines)

    def write_dirs() -> None:                                # A129：取舍结果写进目标方案
        w.noted = set()
        w.heading("关键方向取舍", 2)
        for line in dir_lines:
            w._inline(w._para(), ex._xml_safe(line))
        if unpicked:
            w.heading("附录　取舍决策未选选项", 2)
            for line in unpicked:
                w._inline(w._para(), ex._xml_safe(line))
    for d in ds:
        if d.code == "D7" and pending_dirs:
            write_dirs()
            pending_dirs = False
        w.heading(f"{d.code}　{ex._xml_safe(d.title)}", 1)
        for s in d.sections:
            w.noted = set()
            w.heading(f"{d.code}-{s.seq}　{ex._xml_safe(s.title)}", 2)
            v = dsvc.get_version(s)
            versions[f"{d.code}-{s.seq}"] = v.version if v else 0
            if v is None:
                w._inline(w._para(), "（本章还没有正文）")
                continue
            w.body(ex._xml_safe(v.body))
        if d.code == "D5" and pending_dirs:
            write_dirs()
            pending_dirs = False
    if table:
        w.noted = set()
        w.heading("附件　评审意见处理表", 1)
        w.body(ex._xml_safe(table))
    if anchor is not None:                                     # 同单件导出：正文结束书签
        for tag in ("w:bookmarkEnd", "w:bookmarkStart"):
            el = etree.Element(qn(tag))
            el.set(qn("w:id"), "9999")
            if tag == "w:bookmarkStart":
                el.set(qn("w:name"), ex.BODY_END_BOOKMARK)
            anchor._p.addnext(el)
        anchor._p.getparent().remove(anchor._p)
    notes.save()
    doc.core_properties.identifier = ex.EXPORT_MARK + export_id
    ex._mark_pages(doc, draft, f"导出：{user.username}　{now:%Y-%m-%d %H:%M}　导出编号 {export_id}　{project.code} {NAME}")
    buf = io.BytesIO()
    doc.save(buf)
    data = buf.getvalue()
    audit.record(db, actor=user.username, action="plan.export", result="allowed", project_code=project.code,
                 deliverables=[d.code for d in ds], versions=versions, size=len(data),
                 file_sha=hashlib.sha256(data).hexdigest()[:16], template=template_kind, draft=draft,
                 footnotes=notes.count, export_id=export_id, review_rows=len(appendix))
    db.commit()
    suffix = "-草稿" if draft else ""
    return ExportResult(data=data, filename=f"{project.code}-{NAME}{suffix}.docx", export_id=export_id, draft=draft)


# ---- 评审 PPT ----

def _gantt(bars: list[dict[str, Any]], horizon: int) -> list[list[str]]:
    quarters = range(1, (horizon + 2) // 3 + 1)
    return [["措施", *[f"Q{q}" for q in quarters]]] + [
        [f"{b['id']} {b['title']}", *["■" if b["start"] <= q * 3 and b["end"] > (q - 1) * 3 else "" for q in quarters]]
        for b in bars]


def review_pptx(db: Session, user: User, project: Project) -> ExportResult:
    d5, d7 = _deliverable(project, "D5"), _deliverable(project, "D7")
    rm = roadmap(db, project)
    sec = next((s for s in d5.sections if s.seq == 1), None) if d5 is not None else None
    v = dsvc.get_version(sec) if sec is not None else None
    summary = v.body if v is not None and v.body.strip() else ""
    if not summary and not rm["bars"]:
        raise PlanError(409, "D5 第 1 章和 D7 路线图都还没有，先起草再出评审 PPT")
    bars = rm["bars"]
    points = tradeoffs.review_points(tradeoffs.directions(db, project))
    point_lines = [f"方向 {x['no']} · {x['title']}：候选 {' / '.join(x['candidates'])}" for x in points]
    extra = [summary, *(f"{b['title']} {b['acceptance']}" for b in bars), *point_lines]
    _guard(db, user, project, [], "plan.review_export", extra)
    prs, deck, template_kind, now, export_id = d4_midterm.open_deck(project, d7, "D5+D7", f"{NAME}评审", "方案评审")
    draft = any(d is None or d.status != "signed" for d in (d5, d7))
    deck.section("目标方案要点", ex._xml_safe(summary or "（D5 第 1 章还没有正文）"))
    deck.text_slide("实施路线图（短 / 中 / 长期）",
                    [(f"{p['name']}（第 {p['start']}～{p['end']} 月）：{p['count']} 项", 0, False) for p in rm["phases"]],
                    [])
    if bars:
        deck.table_slide("实施路线图（甘特，按季度）", [[ex._xml_safe(c) for c in r] for r in _gantt(bars, rm["horizon"])])
    deck.table_slide("项目包（四要素与追溯 D4 发现）",
                     [["编号", "措施", "优先级", "责任部门", "周期", "验收标准", "追溯 D4 发现"]]
                     + [[b["id"], ex._xml_safe(b["title"]),
                         *[ex._xml_safe(b[k]) if label not in b["missing"] else "缺" for k, label in ELEMENTS],
                         "、".join(b["trace"]) or "—"] for b in bars]
                     if bars else [["编号", "说明"], ["—", "D7 路线图还没有结构化措施"]])
    if point_lines:                                           # A129：未定方向请客户在评审会上定
        deck.text_slide("待您决定的取舍点", [(ex._xml_safe(t), 0, False) for t in point_lines], [])
    asks = [(f"{i + 1}. {t}", 0, False) for i, t in enumerate(REVIEW_POINTS)]
    if rm["uncovered"]:
        asks.append((f"尚无措施覆盖的发现：{'、'.join(rm['uncovered'][:30])}", 0, False))
    asks.append((d4_midterm.DISCLAIMER, 0, False))
    deck.text_slide("请您评审", asks, [])
    deck.mark(draft, f"导出：{user.username}　{now:%Y-%m-%d %H:%M}　导出编号 {export_id}　{project.code} {NAME}评审")
    buf = io.BytesIO()
    prs.save(buf)
    data = buf.getvalue()
    audit.record(db, actor=user.username, action="plan.review_export", result="allowed", project_code=project.code,
                 measures=len(bars), uncovered=len(rm["uncovered"]), slides=len(prs.slides), draft=draft,
                 template=template_kind, size=len(data), export_id=export_id)
    db.commit()
    suffix = "-草稿" if draft else ""
    return ExportResult(data=data, filename=f"{project.code}-{NAME}评审{suffix}.pptx", export_id=export_id, draft=draft)
