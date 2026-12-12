"""D4 工作页与中期汇报（六期 A113，`docs/项目交付整体框架.md` v0.3 第 ⑫⑬ 步、示意 36）。

不建表、不迁移：评估项取发现表（findings，A112 差距判定清单同源），回流借用 A103 的 meetings / meeting_items（kind
midterm），变更单、定制项、“需更新”走各自已有模块。
⑫ D4 工作页（文稿型骨架，workpage）：
- 章节取 D4 已有大纲，没有大纲按结构化固定章（structured.TITLES["D4"]）；每章按 B70 对账（kb_writable）给知识可写点
  （state=ok 的槽位）与缺口：可写 / 需求未定义 → write 照常写；勉强 → skeleton 只出骨架（槽位小标题 + “待顾问补写”），
  不让 Agent 硬写；不能写 → blocked。
- 只放待你处理：差距判定“需你看”（A112）、未处理的证据不足卡、D4 需更新的章、知识不能写 / 勉强的章、进行中的中期回流
  未点项；为 0 的不列。
- 附录：发现表（不符合 / 部分符合的发现卡，A112 gap_judgement.card）与影响 × 可能性热力图（发现条数）。
- 依据口子：D3 客户确认（A111 借 meetings kind d3_client，合并前为 none）与 D4 客户确认记录（A69 client_ack）。
⑫ 中期汇报 PPT（midterm_pptx）由 D4 抽页：总体结论（D4 第 1 章正文，没有时程序按初判计数概括）+ 差距热力图 +
  前 5 项高风险 + 请您确认；版式复用 export_pptx（模板、草稿标、页脚），D4 未签署一律标草稿。
⑬ 中期汇报回流（复用 A103 生命周期：建会 → 逐项点选 → 影响预览 → 项目经理确认 → 程序刷新）：
- 确认项：H 每条不符合 / 部分符合的发现（accept 接受 / evidence 不接受，补证 / reword 改措辞，写新的现状措辞）；
  I 新增章节需求、J 口径与措辞要求（none 没有 / change 写内容）。文字过机密级检测。
- 确认后：改措辞写回发现现状（已签署的发现不改，只随 D4 需更新）；补证改证据不足并开证据不足卡（A112 同一规则）；
  新章转变更单候选（A73，项目经理在需求页处理）；口径进项目定制项（项目经理确认即生效，A30）；
  有任何改动 → D4 已写的章标“需更新”（刷新客户确认版），D5 / D7 / D8 一并标“需更新”；全部接受则都不动。
只写差距分析、符合性初判，不出具任何测评、认证结论。审计只记会议编号、项编号、结果、计数和长度，不记发现与回流原文。
"""
from __future__ import annotations

import io
import secrets
from dataclasses import replace
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..models import Confirmation, Deliverable, Finding, Meeting, MeetingItem, Project, User
from ..services import guard
from . import (client_ack, contract_checks, customizations, export_pptx, findings, gap_judgement, kb_writable, loops,
               outward, requirements, structured)
from . import deliverables as dsvc
from . import meetings as mt
from .export import STATUS_NAMES, TZ, ExportError, _xml_safe

KIND = "midterm"
DCODE = "D4"
LEVELS = structured.LEVELS
RISK_RANK = {"高": 0, "中": 1, "低": 2}
TOP_N = 5
NEW_KEY, WORDING_KEY = "new_chapters", "wording"
H_RESULTS = {"accept": "接受", "evidence": "不接受，补证", "reword": "改措辞"}
X_RESULTS = {"none": "没有", "change": "写内容"}
SOURCE = "中期汇报回流"                     # 变更单来源（≤16 字）
UPSTREAM = "中期汇报回流"
DOWNSTREAM = ("D5", "D7", "D8")
FINDING_SOURCE = "D4 发现表"
MAX_VALUE = 500                             # 改措辞写回发现现状（findings.TEXT_FIELDS current 500）
D3_KIND = "d3_client"                       # A111 D3 客户确认轮次借用 meetings 的 kind（#852）
CONFIRM_POINTS = (
    "发现表：每条不符合 / 部分符合的发现请选 接受 / 不接受（补证）/ 改措辞",
    "新增章节需求：合同外的转变更单，由项目经理评估工期与费用",
    "口径与措辞要求：确认后进项目定制项，D4 客户确认版及后续交付件按此统一",
)
DISCLAIMER = "以上为差距分析与符合性初判，不是测评或认证结论。"
NEXT_STEPS = ("会上意见逐条记录，会后逐条处理（接受 / 修改 / 补证）\n"
              "意见处理完出差距分析报告客户确认版，补证项按回收清单跟进\n"
              "进入目标方案设计，方案评审会上请您决定关键取舍点")


class MidtermError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


# ---- ⑫ D4 工作页 ----

def _d4(project: Project) -> Deliverable | None:
    return next((d for d in project.deliverables if d.code == DCODE), None)


def _chapters(d: Deliverable | None, dcode: str = DCODE) -> list[tuple[int, str, bool]]:
    """(章序号, 标题, 需更新)；没有大纲按结构化固定章。A115 D5 / D7 复用。"""
    if d is not None and d.sections:
        return [(s.seq, s.title, bool(s.stale_reason)) for s in d.sections]
    return [(i + 1, t, False) for i, t in enumerate(structured.TITLES[dcode])]


def _kb_chapters(db: Session, project: Project, dcode: str = DCODE) -> dict[int, dict[str, Any]]:
    """B70 对账按章取可写状态；每次调用都重算（A115 起草前再取一次）。"""
    product, result = kb_writable._run(db, project)
    prefix = f"{product}.{dcode}.ch"
    out: dict[int, dict[str, Any]] = {}
    for c in (result or {}).get("chapter_list", []):
        key = c["chapter"]
        if not key.startswith(prefix) or c["status"] == "grey" or not key[len(prefix):].isdigit():
            continue
        out[int(key[len(prefix):])] = c
    return out


def _skeleton(title: str, slots: list[dict]) -> str:
    lines = [f"## {title}（骨架：本章知识勉强，按要点由顾问补写）"]
    for s in slots:
        mark = "可写，按知识起草" if s["state"] == "ok" else "待顾问补写（知识勉强，核对后再写结论）"
        lines.append(f"### {s['slot']}（{s.get('layer', '')}）\n\n- {mark}")
    return "\n\n".join(lines)


def _section(seq: int, title: str, stale: bool, c: dict[str, Any] | None) -> dict[str, Any]:
    status = c["status"] if c else "grey"
    slots = c["slots"] if c else []
    mode = {"weak": "skeleton", "blocked": "blocked"}.get(status, "write")
    gaps = [{"slot": s["slot"], "layer": s.get("layer", ""), "state": s["state"]} for s in slots if s["state"] != "ok"]
    return {"seq": seq, "title": title, "status": status, "label": kb_writable.STATUS_LABEL[status], "mode": mode,
            "points": [s["slot"] for s in slots if s["state"] == "ok"], "gaps": gaps[:20], "stale": stale,
            "skeleton": _skeleton(title, slots) if mode == "skeleton" else ""}


def _risk(f: Finding) -> str:
    return gap_judgement._risk_level(f)


def heatmap(rows: list[Finding]) -> dict[str, Any]:
    grid = [[sum(1 for f in rows if f.impact == i and f.likelihood == lk) for lk in LEVELS] for i in LEVELS]
    return {"levels": list(LEVELS), "rows": "影响", "cols": "可能性", "grid": grid}


def top_risks(rows: list[Finding], n: int = TOP_N) -> list[Finding]:
    def rank(f: Finding) -> tuple:
        return (RISK_RANK.get(_risk(f), 3), RISK_RANK.get(f.impact, 3), RISK_RANK.get(f.likelihood, 3),
                f.conclusion != "unmet", f.fid)
    return sorted((f for f in rows if f.conclusion in gap_judgement.CARD), key=rank)[:n]


def _open_meeting(db: Session, project: Project) -> Meeting | None:
    return db.scalar(select(Meeting).where(Meeting.project_id == project.id, Meeting.kind == KIND,
                                           Meeting.status == "open"))


def _d3_client(db: Session, project: Project) -> str:
    """A111 口子：D3 客户确认轮次 none 没开 / open 进行中 / confirmed 已全部闭环（取最近一轮）。"""
    st = db.scalar(select(Meeting.status).where(Meeting.project_id == project.id, Meeting.kind == D3_KIND)
                   .order_by(Meeting.id.desc()).limit(1))
    return st or "none"


def workpage(db: Session, project: Project) -> dict[str, Any]:
    d = _d4(project)
    kb = _kb_chapters(db, project)
    sections = [_section(seq, title, stale, kb.get(seq)) for seq, title, stale in _chapters(d)]
    rows = findings.list_for_project(db, project)
    gj = gap_judgement.view(db, project)
    todo: list[dict[str, Any]] = []

    def add(kind: str, text: str, count: int, **extra: Any) -> None:
        if count:
            todo.append({"kind": kind, "text": text, "count": count, **extra})
    add("gap_review", "差距判定需你看（高风险、单一来源低置信、知识勉强、有冲突）", gj["needs_review"],
        fids=[x["fid"] for x in gj["items"]])
    cards = db.scalar(select(func.count(Confirmation.id)).where(
        Confirmation.project_id == project.id, Confirmation.status == "open",
        Confirmation.kind == gap_judgement.EVIDENCE_KIND)) or 0
    add("evidence_cards", "证据不足卡待处理", cards)
    add("stale", "D4 需更新的章", sum(s["stale"] for s in sections), seqs=[s["seq"] for s in sections if s["stale"]])
    add("kb_blocked", "知识不能写的章（补齐知识或由项目经理写理由驳回）", sum(s["mode"] == "blocked" for s in sections),
        seqs=[s["seq"] for s in sections if s["mode"] == "blocked"])
    add("kb_weak", "知识勉强的章只出骨架，待你补写", sum(s["mode"] == "skeleton" for s in sections),
        seqs=[s["seq"] for s in sections if s["mode"] == "skeleton"])
    m = _open_meeting(db, project)
    if m is not None:
        add("midterm_return", "中期汇报回流还有未点选的项", sum(1 for i in mt.items(db, m) if not i.result), meeting=m.id)
    ack = client_ack.state(db, project, d) if d is not None else {"signed": False, "confirmed": False}
    return {"deliverable": DCODE, "status": d.status if d is not None else "", "sections": sections, "todo": todo,
            "appendix": {"findings": [gap_judgement.card(f) for f in rows if f.conclusion in gap_judgement.CARD],
                         "heatmap": heatmap(rows)},
            "basis": {"d3_status": next((x.status for x in project.deliverables if x.code == "D3"), ""),
                      "d3_client": _d3_client(db, project)},
            "client_ack": {"signed": ack["signed"], "confirmed": ack["confirmed"]}}


# ---- ⑫ 中期汇报 PPT ----

def open_deck(project: Project, d: Deliverable | None, dcode: str, name: str, stage: str) -> tuple[Any, Any, str, Any, str]:
    """汇报类 PPT 的公共开头（A113 中期汇报、A115 评审 PPT 复用）：模板、占位符、没有封面时平台生成封面。"""
    try:
        prs, template_kind = export_pptx._load_template()
    except ExportError as e:
        raise MidtermError(e.status, str(e.detail)) from e
    now = utcnow().astimezone(TZ)
    export_id = secrets.token_hex(4).upper()
    status = STATUS_NAMES.get(d.status, d.status) if d is not None else "草稿"
    values = {"{{项目代号}}": project.code, "{{服务}}": project.service, "{{行业}}": project.industry,
              "{{交付件编号}}": dcode, "{{交付件名称}}": name, "{{修订}}": f"v{d.revision}" if d else "",
              "{{导出日期}}": now.strftime("%Y-%m-%d"), "{{状态}}": status}
    export_pptx._replace_placeholders(prs, {k: _xml_safe(v) for k, v in values.items()})
    deck = export_pptx._Deck(prs)
    if not len(prs.slides):
        s = deck.slide(f"{project.code} {name}")
        tf = deck._box(s).text_frame
        deck._runs(tf.paragraphs[0], f"{_xml_safe(project.service)} · {stage} · {now:%Y-%m-%d}", 20)
    return prs, deck, template_kind, now, export_id


def _summary(d: Deliverable | None, rows: list[Finding]) -> str:
    if d is not None:
        sec = next((s for s in d.sections if s.seq == 1), None)
        v = dsvc.get_version(sec) if sec is not None else None
        if v is not None and v.body.strip():
            return v.body
    n = {k: sum(1 for f in rows if f.conclusion == k) for k in gap_judgement.LABELS}
    high = sum(1 for f in rows if f.conclusion in gap_judgement.CARD and _risk(f) == "高")
    return (f"本次共评估 {len(rows)} 项：符合 {n['met']} 项、部分符合 {n['partial']} 项、不符合 {n['unmet']} 项、"
            f"证据不足 {n['insufficient']} 项；其中高风险差距 {high} 项。\n\n{DISCLAIMER}")


VERSIONS = {"mgmt": "管理层版", "dept": "部门版"}   # issue 1361（54-v4 f-m3-pre）：部门版逐能力域展开差距


def midterm_pptx(db: Session, user: User, project: Project, version: str = "mgmt") -> export_pptx.ExportResult:
    d = _d4(project)
    rows = findings.list_for_project(db, project)
    if not rows:
        raise MidtermError(409, "发现表还是空的，先做差距判定再出中期汇报")
    summary, top = _summary(d, rows), top_risks(rows)
    gaps = [f for f in rows if f.conclusion in gap_judgement.CARD] if version == "dept" else []
    hits = outward.check("\n".join([summary, *(f"{f.domain} {f.item} {f.recommendation}" for f in [*top, *gaps])]))
    if hits:                                       # 对外文本过资质边界与机密级硬规则（同交付件导出）
        audit.record(db, actor=user.username, action="d4.midterm_export", result="blocked", project_code=project.code,
                     reason="outward_rule", categories=hits)
        db.commit()
        raise MidtermError(422, f"中期汇报内容命中对外硬规则（{'、'.join(hits)}），改正后再导出")
    prs, deck, template_kind, now, export_id = open_deck(project, d, DCODE, "中期汇报", "差距分析阶段")
    draft = d is None or d.status != "signed"
    domains = list(dict.fromkeys(f.domain for f in rows))
    n_gap = sum(1 for f in rows if f.conclusion in gap_judgement.CARD)
    deck.section("调研开展情况", f"本阶段共评估 {len(rows)} 项、覆盖 {len(domains)} 个能力域；其中不符合或部分符合 {n_gap} 项，"
                               "每条附证据编号，详见发现表。")
    deck.section("总体结论", _xml_safe(summary))
    grid = heatmap(rows)["grid"]
    deck.table_slide("差距热力图（影响 × 可能性，发现条数）",
                     [["影响＼可能性", *LEVELS]] + [[lv, *[str(x) for x in grid[i]]] for i, lv in enumerate(LEVELS)])
    deck.table_slide(f"前 {TOP_N} 项高风险",
                     [["编号", "能力域", "差距", "符合性初判", "风险等级", "整改方向"]]
                     + [[f.fid, _xml_safe(f.domain), _xml_safe(f.item), gap_judgement.LABELS.get(f.conclusion, ""),
                         _risk(f), _xml_safe(f.recommendation)] for f in top]
                     if top else [["编号", "说明"], ["—", "没有不符合或部分符合的发现"]])
    if version == "mgmt":                                    # 管理层版：各域差距计数一页
        deck.table_slide("分领域差距", [["能力域", "评估项", "不符合", "部分符合", "证据不足"]]
                         + [[_xml_safe(dom or "未分域"),
                             *(str(sum(1 for f in rows if f.domain == dom and (not k or f.conclusion == k)))
                               for k in ("", "unmet", "partial", "insufficient"))] for dom in domains])
    for dom in dict.fromkeys(f.domain for f in gaps):       # 部门版：逐能力域展开差距
        deck.table_slide(f"分领域差距 · {_xml_safe(dom or '未分域')}",
                         [["编号", "差距", "符合性初判", "风险等级", "整改方向"]]
                         + [[f.fid, _xml_safe(f.item), gap_judgement.LABELS.get(f.conclusion, ""), _risk(f),
                             _xml_safe(f.recommendation)] for f in gaps if f.domain == dom])
    asks = [(f"{i + 1}. {t}", 0, False) for i, t in enumerate(CONFIRM_POINTS)]
    fids = [f.fid for f in rows if f.conclusion in gap_judgement.CARD]
    if fids:
        asks.append((f"待确认发现：{'、'.join(fids[:30])}", 0, False))
    asks.append((DISCLAIMER, 0, False))
    deck.text_slide("请您确认", asks, [])
    deck.section("下一步", NEXT_STEPS)
    deck.mark(draft, f"导出：{user.username}　{now:%Y-%m-%d %H:%M}　导出编号 {export_id}　{project.code} 中期汇报")
    buf = io.BytesIO()
    prs.save(buf)
    data = buf.getvalue()
    audit.record(db, actor=user.username, action="d4.midterm_export", result="allowed", project_code=project.code,
                 deliverable=DCODE, findings=len(rows), top=len(top), slides=len(prs.slides), draft=draft, version=version,
                 template=template_kind, size=len(data), export_id=export_id)
    db.commit()
    suffix = "-草稿" if draft else ""
    return export_pptx.ExportResult(data=data, filename=f"{project.code}-中期汇报-{VERSIONS[version]}{suffix}.pptx",
                                    export_id=export_id, draft=draft)


# ---- ⑬ 中期汇报回流（借 A103 会议表） ----

def _item_out(i: MeetingItem) -> dict[str, Any]:
    names = H_RESULTS if i.category == "K" else X_RESULTS
    return {"id": i.id, "category": i.category, "category_name": mt.CATEGORIES[i.category], "key": i.key,
            "label": i.label, "suggested": i.suggested, "source": i.source, "result": i.result,
            "result_name": names.get(i.result, ""), "value": i.value, "decided_by": i.decided_by,
            "decided_at": i.decided_at.isoformat() if i.decided_at else None}


def meeting_out(db: Session, m: Meeting) -> dict[str, Any]:
    out = mt.meeting_out(db, m, with_items=False)
    out["items"] = [_item_out(i) for i in mt.items(db, m)]
    return out


def current(db: Session, project: Project) -> Meeting | None:
    return db.scalar(select(Meeting).where(Meeting.project_id == project.id, Meeting.kind == KIND)
                     .order_by(Meeting.id.desc()).limit(1))


def open_return(db: Session, user: User, project: Project) -> Meeting:
    m = _open_meeting(db, project)
    if m is not None:
        return m
    rows = [f for f in findings.list_for_project(db, project) if f.conclusion in gap_judgement.CARD]
    if not rows:
        raise MidtermError(409, "发现表里没有不符合或部分符合的发现，不需要中期汇报回流")
    m = Meeting(project_id=project.id, kind=KIND, status="open", created_by=user.username)
    db.add(m)
    db.flush()
    for f in rows:
        db.add(MeetingItem(meeting_id=m.id, category="K", key=f.fid, label=f"{f.fid} {f.item}"[:64],
                           suggested=f"现状：{f.current}；符合性初判：{gap_judgement.LABELS.get(f.conclusion, '')}；"
                                     f"风险等级：{_risk(f)}", source=FINDING_SOURCE))
    db.add(MeetingItem(meeting_id=m.id, category="L", key=NEW_KEY, label="新增章节需求（合同外转变更单）"))
    db.add(MeetingItem(meeting_id=m.id, category="M", key=WORDING_KEY, label="口径与措辞要求（进项目定制项）"))
    audit.record(db, actor=user.username, action="d4.midterm_open", result="allowed", project_code=project.code,
                 meeting=m.id, items=len(rows) + 2)
    db.commit()
    return m


def _get_open(db: Session, project: Project) -> Meeting:
    m = current(db, project)
    if m is None:
        raise MidtermError(404, "还没有中期汇报回流")
    return m


def mark(db: Session, user: User, project: Project, iid: int, result: str, value: str = "") -> MeetingItem:
    m = _get_open(db, project)
    item = db.get(MeetingItem, iid)
    if item is None or item.meeting_id != m.id:
        raise MidtermError(404, "确认项不存在")
    if m.status != "open":
        raise MidtermError(409, "这次中期汇报回流已确认，不能再改")
    allowed = H_RESULTS if item.category == "K" else X_RESULTS
    if result not in allowed:
        raise MidtermError(422, "结果只能是：" + " / ".join(allowed.values()))
    value = (value or "").strip()
    needs = result in ("reword", "change")
    if needs and not value:
        raise MidtermError(422, "选“改措辞”或“写内容”要写具体文字")
    if len(value) > MAX_VALUE:
        raise MidtermError(422, f"文字不超过 {MAX_VALUE} 字")
    if needs and guard.check(value).blocked:
        audit.record(db, actor=user.username, action="d4.midterm_mark", result="blocked", project_code=project.code,
                     meeting=m.id, item=item.id, reason="guard")
        db.commit()
        raise MidtermError(422, "文字命中机密级检测，没有保存（勿填口令、密钥、IP 规划、个人信息样本）")
    item.result, item.value, item.draft = result, value if needs else "", False
    item.decided_by, item.decided_at = user.username, utcnow()
    audit.record(db, actor=user.username, action="d4.midterm_mark", result="allowed", project_code=project.code,
                 meeting=m.id, item=item.id, category=item.category, choice=result, length=len(item.value))
    db.commit()
    db.refresh(item)
    return item


def _effects(db: Session, project: Project, rows: list[MeetingItem]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i in rows:
        if i.category == "K" and i.result == "reword":
            out.append({"kind": "reword", "item": i.key, "text": f"{i.key} 现状改用客户确认的措辞"})
        elif i.category == "K" and i.result == "evidence":
            out.append({"kind": "evidence", "item": i.key, "text": f"{i.key} 改为证据不足，开证据不足卡补证"})
        elif i.key == NEW_KEY and i.result == "change":
            out.append({"kind": "change_order", "item": i.key, "text": "新增章节成变更单候选，项目经理在需求页处理"})
        elif i.key == WORDING_KEY and i.result == "change":
            out.append({"kind": "customization", "item": i.key, "text": "口径进项目定制项，确认即生效"})
    if out:
        written = [d.code for d in project.deliverables if d.code in (DCODE, *DOWNSTREAM)
                   and any(s.current_version > 0 and not s.stale_reason for s in d.sections)]
        out.append({"kind": "stale", "deliverables": written,
                    "text": "刷新 D4 客户确认版，D5 / D7 / D8 已写的章标“需更新”" if written
                    else "下游交付件还没写正文，无需标记"})
    return out


def preview(db: Session, project: Project) -> dict[str, Any]:
    m = _get_open(db, project)
    rows = mt.items(db, m)
    return {"meeting": m.id, "effects": _effects(db, project, rows), "unmarked": sum(1 for i in rows if not i.result)}


def _customize(db: Session, user: User, project: Project, text: str) -> int:
    codes = {d.code for d in project.deliverables}
    n = 0
    for t in customizations.split_items(text)[:customizations.MAX_ITEMS]:
        p = customizations.classify(t[:customizations.MAX_TEXT], codes)
        if p.kind == "form":
            p = replace(p, kind="wording")                 # 本项就是口径与措辞
        if not p.deliverable and DCODE in codes:
            p = replace(p, deliverable=DCODE)
        item = customizations._new(db, user, project, p, "midterm")
        if item.status == "proposed":                      # 项目经理确认回流即确认，直接生效
            customizations._activate(item, user.username)
            customizations._upstream(db, project, item)
        customizations._record(db, user, project, "customization.create", item)
        n += 1
    return n


def confirm(db: Session, user: User, project: Project) -> dict[str, Any]:
    action = "d4.midterm_confirm"
    m = _get_open(db, project)
    if not requirements._is_manager(db, project, user):
        audit.record(db, actor=user.username, action=action, result="denied", project_code=project.code,
                     meeting=m.id, reason="not_manager")
        db.commit()
        raise MidtermError(403, "中期汇报回流只有本项目项目经理能确认")
    if m.status != "open":
        raise MidtermError(409, "这次中期汇报回流已确认")
    rows = mt.items(db, m)
    unmarked = sum(1 for i in rows if not i.result)
    if unmarked:
        raise MidtermError(409, f"还有 {unmarked} 项没点选")
    effects = _effects(db, project, rows)
    by_key = {i.key: i for i in rows}
    fs = {f.fid: f for f in findings.list_for_project(db, project)}
    stale = locked = orders = custom = 0
    try:
        for e in sorted(effects, key=lambda x: x["kind"] != "stale"):   # 先标需更新，计数不被定制项抢先
            f = fs.get(e.get("item", ""))
            if e["kind"] in ("reword", "evidence"):
                if f is None or f.status not in findings.EDITABLE:
                    locked += 1                            # 已签署的发现不改，随 D4 需更新由顾问重开处理
                elif e["kind"] == "reword":
                    findings.update(db, f, {"current": by_key[f.fid].value})
                else:
                    gap_judgement.request_evidence(db, user, project, f, agent=SOURCE)
            elif e["kind"] == "change_order":
                text = by_key[NEW_KEY].value
                dlv = [{"code": d.code, "title": d.title} for d in project.deliverables]
                order = contract_checks.change_order({"text": text, "deliverables": mt._DCODE.findall(text)}, dlv)
                requirements.save_change_orders(db, user, project, [order], SOURCE)
                orders += 1
            elif e["kind"] == "customization":
                custom = _customize(db, user, project, by_key[WORDING_KEY].value)
            elif e["kind"] == "stale" and e["deliverables"]:
                stale += loops.on_upstream_change(db, project, UPSTREAM, [(dc, None) for dc in e["deliverables"]])
    except findings.FindingError as e:
        db.rollback()
        raise MidtermError(e.status, str(e)) from e
    m.status, m.confirmed_by, m.confirmed_at = "confirmed", user.username, utcnow()
    counts = {r: sum(1 for i in rows if i.category == "K" and i.result == r) for r in H_RESULTS}
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code, meeting=m.id,
                 stale_sections=stale, locked=locked, change_orders=orders, customizations=custom, **counts)
    db.commit()
    db.refresh(m)
    return {**mt.meeting_out(db, m, with_items=False), "stale_sections": stale, "locked": locked,
            "change_orders": orders, "customizations": custom, "effects": effects}
