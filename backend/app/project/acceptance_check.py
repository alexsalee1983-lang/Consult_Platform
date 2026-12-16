"""六期 A119 ⑲ 验收对照（docs/项目交付整体框架.md v0.3 ⑲、示意 36）。

1. 对照表 table()：已核对的合同要点卡（A100 / A32）“交付件清单”“验收标准”按行 / 分号拆条，逐条对平台证据：
   条目里写到的 D 编号或平台交付件标题 → 该件定稿签字（status=signed）、D4 / D5 另要客户确认版（client_ack，A66）；
   交付件条目对不上平台交付件的（如“培训 1 次”）算项目管理任务，由项目经理在结项清单逐条登记
   （复用 A79 勾选接口 closeout/acceptance，审计只记条目哈希）；验收标准条目照 A79 须项目经理逐条确认。
   缺什么逐条列在 missing，不判“合格”，不出具或暗示测评 / 认证结论。
2. 验收单 Word export_docx()：对照表 + 双方签字栏，只读库内数据、不调模型；审计 acceptance.export 只记条数、缺证据数与哈希。
3. 结项关口 gate()：验收单签字凭证（A42 sign-proofs kind=acceptance，文件不保存、只记状态与哈希）登记后 1 / 2；
   数据处置确认书（A120，kind=disposal）留口子，登记后 2 / 2。消费方 A99 结项关口。
"""
from __future__ import annotations

import hashlib
import io
import re

from docx import Document
from docx.shared import Pt
from sqlalchemy.orm import Session

from ..models import Deliverable, Project
from . import client_ack, client_docs, closeout

GATE_KINDS = ("acceptance", "disposal")          # 结项关口两份：验收单（A119）、数据处置确认书（A120）
_DCODE = re.compile(r"\bD(\d{1,2})\b")


def _split(value: str) -> list[str]:
    return [t for x in re.split(r"[\n；;]", value or "") if (t := closeout._ACCEPT_NO.sub("", x).strip())]


def _card_value(db: Session, p: Project, key: str) -> str:
    from . import intake

    card = intake._checked(db, p)
    return str(((card.fields or {}).get(key) or {}).get("value") or "") if card else ""


def _refs(text: str, dels: list[Deliverable]) -> list[Deliverable]:
    codes = {f"D{n}" for n in _DCODE.findall(text)}
    return [d for d in dels if d.code in codes or (d.title and d.title in text)]


def _evidence(db: Session, p: Project, d: Deliverable) -> tuple[list[str], list[str]]:
    have, miss = [], []
    (have if d.status == "signed" else miss).append(f"{d.code} 定稿签字")
    if d.code in client_ack.CODES:
        (have if client_ack.confirmed(db, p, d) else miss).append(f"{d.code} 客户确认版")
    return have, miss


def task_keys(db: Session, p: Project) -> set[str]:
    """交付件清单里对不上平台交付件的条目（项目管理任务）：可在结项清单登记的条目键。"""
    dels = list(p.deliverables)
    return {closeout._accept_key(t) for t in _split(_card_value(db, p, "deliverables")) if not _refs(t, dels)}


def gate(db: Session, p: Project) -> dict:
    kinds = {x.kind for x in client_docs.list_proofs(db, p)}
    got = {k: k in kinds for k in GATE_KINDS}
    return {"done": sum(got.values()), "total": len(GATE_KINDS),
            "acceptance_signed": got["acceptance"], "disposal_signed": got["disposal"]}


def table(db: Session, p: Project) -> dict:
    dels = sorted(p.deliverables, key=lambda d: d.id)
    ticks = closeout.acceptance_ticks(db, p)

    def row(text: str, criterion: bool) -> dict:
        key = closeout._accept_key(text)
        refs = _refs(text, dels)
        have: list[str] = []
        miss: list[str] = []
        for d in refs:
            h, m = _evidence(db, p, d)
            have += h
            miss += m
        checked = ticks.get(key, False)
        pm_task = not criterion and not refs
        if criterion and not checked:
            miss.append("项目经理逐条确认")
        if pm_task:
            (have if checked else miss).append("项目经理登记完成凭证（如签到表）")
        return {"key": key, "text": text, "platform": [d.code for d in refs], "pm_task": pm_task,
                "checked": checked, "evidence": have, "missing": miss, "ok": not miss}

    rows = [row(t, False) for t in _split(_card_value(db, p, "deliverables"))]
    crit = [row(t, True) for t in _split(_card_value(db, p, "acceptance"))]
    return {"deliverables": rows, "criteria": crit, "missing": sum(len(x["missing"]) for x in rows + crit),
            "gate": gate(db, p), "proof_kind": "acceptance"}


def export_docx(p: Project, t: dict, db: Session | None = None, actor: str = "") -> bytes:
    """A214：标题、声明与签字栏取模板库“验收单”生效版（无则内置版，文本未改）；对照表按合同要点卡生成。"""
    from . import template_kinds
    r = template_kinds.render(db, "acceptance", {"客户名": p.code}, p.code if actor else "", actor)
    doc = Document()
    doc.styles["Normal"].font.size = Pt(10.5)
    doc.add_heading(r["title"], level=1)
    doc.add_paragraph(r["intro"])
    for title, rows in (("一、合同交付件", t["deliverables"]), ("二、验收标准", t["criteria"])):
        doc.add_heading(title, level=2)
        if not rows:
            doc.add_paragraph("合同要点卡未写明。")
            continue
        tbl = doc.add_table(rows=1, cols=4)
        tbl.style = "Table Grid"
        for cell, h in zip(tbl.rows[0].cells, ("序号", "合同条目", "平台证据", "缺"), strict=True):
            cell.text = h
        for i, row in enumerate(rows, 1):
            cells = tbl.add_row().cells
            cells[0].text = str(i)
            cells[1].text = row["text"]
            cells[2].text = "；".join(row["evidence"]) or "—"
            cells[3].text = "；".join(row["missing"]) or "无"
    doc.add_heading(r["sign_head"], level=2)
    doc.add_paragraph(r["sign_a"])
    doc.add_paragraph(r["sign_b"])
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
