"""六期 F.10（issue 1789，AC-p59-onsite-06）：现场调研场次的离线记录表——场次导出，只从回收页签统一导入。

- 导出（export）：交给现场的 Excel 沿用 client_excel 版式（类型 session），隐藏“_编号”表记场次编号（S<场次 id>）与项目代号；
  访谈场次逐张题卡一行（回答列选 证实 / 推翻 / 部分 / 需补证，没问到留空）+ 速记空行 N-01～N-20（回答列选标签，备注列写内容，
  可自行加行，加的行回答列是标签也收）；观察场次逐项一行（符合 / 部分 / 不符 / 未看到）。严格保护项目不导出（资料不出现场）。
- 识别（preview，unified_import.identify 调用）：按隐藏场次编号对位到本项目场次，逐处列变更（题卡、观察项按条目编号，速记按行），不写库。
- 写回（apply，unified_import.apply 调用）：只写接受的各处——题卡、观察项走 research.mark，速记走 research.add_note
  （各自过机密级检测；挂点按题卡默认或后台 Agent 挂点）；未开始的场次先开始，进行中的结束 → 待收尾，收尾一屏三块（应收 / 没问完 /
  要点提示）由 research.wrap_preview 按写回的记录预填。场次页不设导入（总成 5.15.2）。
审计只记场次编号、条数、标签计数、文件哈希，不记速记原文（红线 4）。不加表：场次编号在导出件隐藏页里，不需迁移。
"""
from __future__ import annotations

import hashlib
import io
import re
import zipfile
from typing import Any

from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..models import Meeting, Project, User
from . import client_excel, research
from .client_excel import Item

KIND = "session"
NOTE_SLOTS = 20
DOMAIN = {"card": "题卡", "obs": "观察项", "note": "速记"}
TAG_OF = {v: k for k, v in research.NOTE_TAGS.items()}
OPEN = ("planned", "live", "wrap_pending")
_PACK = re.compile(r"^S(\d+)$")


class OfflineRecordError(research.ResearchError):
    pass


def pack(m: Meeting) -> str:
    return f"S{m.id}"


def items(db: Session, m: Meeting) -> list[Item]:
    out: list[Item] = []
    kind = "obs" if m.kind == "observe" else "card"
    names = research.OBS_RESULTS if kind == "obs" else research.CARD_RESULTS
    hint = ("按现场所见选 符合 / 部分 / 不符 / 未看到；看到 IP、口令的写“已查看，未记录”" if kind == "obs"
            else "问到了选 证实 / 推翻 / 部分 / 需补证；没问到留空（收尾进“没问完”）")
    for i in research._items(db, m, kind):
        out.append(Item(code=f"{kind[0].upper()}-{i.id}", domain=DOMAIN[kind], text=f"{i.label}（{i.checkpoint}）",
                        choices=list(names.values()), hint=hint, required=False, value=names.get(i.result, "")))
    if m.kind == "interview":
        tags = list(research.NOTE_TAGS.values())
        for n in range(1, NOTE_SLOTS + 1):
            out.append(Item(code=f"N-{n:02d}", domain=DOMAIN["note"], text=f"速记 {n}", choices=tags, required=False,
                            hint="回答列选标签，备注列写内容（证据线索写资料名）；不够可在下面加行"))
    return out


def export(db: Session, user: User, project: Project, m: Meeting) -> tuple[str, bytes]:
    if research._strict(project):
        raise OfflineRecordError(422, "严格保护项目资料不出现场，不导出离线记录表，用现场工具带回摘要卡")
    if m.status not in OPEN:
        raise OfflineRecordError(409, f"场次{research.STATUS.get(m.status, m.status)}，不用再导出离线记录表")
    if m.kind == "tech":
        raise OfflineRecordError(422, "技术验证场次按验证记录表记，不出离线记录表")
    its, data = _xlsx(db, project, m)
    audit.record(db, actor=user.username, action="research.offline_export", result="ok", project_code=project.code,
                 session=m.id, items=len(its), items_hash=client_excel.items_hash(its))
    db.commit()
    return f"{project.code}-场次{m.seq:02d}-离线记录表.xlsx", data


def _xlsx(db: Session, project: Project, m: Meeting) -> tuple[list[Item], bytes]:
    its = items(db, m)
    head = f"{project.code} 离线记录表 · 场次 {m.seq:02d} {research.SESSION_KINDS[m.kind]} {m.dept}".strip()
    data = client_excel.build(KIND, pack(m), project.code, its, heading=head,
                              footer=("本表只记现场所见所闻的文字，回公司后在 回收 页签导入；场次页不设导入。",
                                      "本表用于差距分析与符合性初判，不构成测评或认证结论。"))
    return its, data


def _print_docx(db: Session, project: Project, m: Meeting) -> bytes:
    """打印形态：本场提纲（本场先确认 + 题卡）与观察表，逐条留结果、备注两栏手写。"""
    from sqlalchemy import select

    from ..models import ResearchAsk
    from . import export

    doc, kind = export._load_template(project)
    title = f"场次 {m.seq:02d} 提纲与观察表"
    info = " · ".join(x for x in (research.SESSION_KINDS[m.kind], m.dept, m.role_layer,
                                  m.day.isoformat() if m.day else "") if x)
    if kind == "builtin":
        export._cover(doc, title, [project.code, info])
    safe = export._xml_safe
    asks = db.scalars(select(ResearchAsk).where(ResearchAsk.target_meeting_id == m.id, ResearchAsk.status == "open")
                      .order_by(ResearchAsk.id)).all()
    doc.add_paragraph("一、本场先确认", style="Heading 1")
    for a in asks:
        doc.add_paragraph(safe(f"{a.code} {research.ASK_KINDS.get(a.kind, '')} · {a.checkpoint}"
                               + (f" · {a.text}" if a.text else "")), style="List Number")
    if not asks:
        doc.add_paragraph("本场没有遗留追问。")
    for n, (ik, head) in enumerate((("card", "二、本场提纲（题卡）"), ("obs", "三、观察表")), 1):
        rows = research._items(db, m, ik)
        doc.add_paragraph(head, style="Heading 1")
        if not rows:
            doc.add_paragraph("本场没有" + ("题卡。" if ik == "card" else "观察项。"))
            continue
        t = doc.add_table(rows=1, cols=4)
        for c, h in zip(t.rows[0].cells, ("编号", "题卡" if ik == "card" else "观察项", "结果", "备注"), strict=True):
            c.text = h
        for i in rows:
            cells = t.add_row().cells
            for c, v in zip(cells, (f"{ik[0].upper()}-{i.id}", f"{i.label}（{i.checkpoint}）", "", ""), strict=True):
                c.text = safe(v)
    doc.add_paragraph("现场只记所见所闻的文字；看到 IP、口令写“已查看，未记录”，不拍屏、不记拓扑。"
                      "本表用于差距分析与符合性初判，不构成测评或认证结论。")
    export._mark_pages(doc, False, f"{project.code} · {title}")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def session_pack(db: Session, user: User, project: Project, m: Meeting) -> tuple[str, bytes]:
    """issue 2526（总成 5.13.3 会前 ④、5.12.12）：按场次导出离线包 zip——打印形态（提纲与观察表 Word）+
    离线记录表 Excel（技术验证场次只出 Word）。严格保护不导出；审计只记场次编号、大小、哈希。"""
    if research._strict(project):
        raise OfflineRecordError(422, "严格保护项目资料不出现场，不导出离线包，用现场工具带回摘要卡")
    if m.status not in OPEN:
        raise OfflineRecordError(409, f"场次{research.STATUS.get(m.status, m.status)}，不用再导出离线包")
    stem = f"{project.code}-场次{m.seq:02d}"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"{stem}-提纲与观察表.docx", _print_docx(db, project, m))
        if m.kind != "tech":
            z.writestr(f"{stem}-离线记录表.xlsx", _xlsx(db, project, m)[1])
    data = buf.getvalue()
    audit.record(db, actor=user.username, action="research.session_pack", result="ok", project_code=project.code,
                 session=m.id, size=len(data), sha256=hashlib.sha256(data).hexdigest()[:16])
    db.commit()
    return f"{stem}-离线包.zip", data


def locate(db: Session, project: Project, pack_code: str) -> Meeting:
    mt = _PACK.match(pack_code or "")
    m = db.get(Meeting, int(mt.group(1))) if mt else None
    if m is None or m.project_id != project.id or m.kind not in research.SESSION_KINDS:
        raise OfflineRecordError(422, "离线记录表对应的场次不在本项目里，请用本项目场次导出的记录表")
    if research._strict(project):
        raise OfflineRecordError(422, "严格保护项目不收离线记录表，用现场工具带回摘要卡")
    if m.status not in OPEN:
        raise OfflineRecordError(409, f"场次{research.STATUS.get(m.status, m.status)}，离线记录不能再导入（已收尾只能追加更正）")
    return m


def _changes(db: Session, m: Meeting, data: bytes) -> list[dict[str, Any]]:
    """逐处变更（纯读，read_back 内整份过机密级检测）。"""
    its = items(db, m)
    rb = client_excel.read_back(data, its)
    known = {it.code: it for it in its}
    cur = {f"{i.kind[0].upper()}-{i.id}": i for k in ("card", "obs") for i in research._items(db, m, k)}
    out: list[dict[str, Any]] = []
    for a in rb.answers:
        it, value = known[a["code"]], a["value"].strip()
        if not value or value == it.value:
            continue
        ok = value in it.choices
        if a["code"].startswith("N-"):
            out.append({"id": a["code"], "kind": "note", "where": f"速记 {a['code'][2:]}", "old": "",
                        "new": f"{value}：{a['note'].strip()}" if a["note"].strip() else value,
                        "tag": TAG_OF.get(value, ""), "text": a["note"].strip(), "source": pack(m),
                        "status": "matched" if ok else "readonly", "hint": "" if ok else "标签认不出，不写回"})
        else:
            i = cur[a["code"]]
            out.append({"id": a["code"], "kind": i.kind, "where": f"{DOMAIN[i.kind]} {i.label}（{i.checkpoint}）",
                        "old": it.value, "new": value, "checkpoint": i.checkpoint, "source": pack(m),
                        "status": "matched" if ok else "readonly", "hint": "" if ok else "结果认不出，不写回"})
    if m.kind == "interview":
        for n, a in enumerate(rb.added, 1):
            value = a["value"].strip()
            if value not in TAG_OF:
                continue
            out.append({"id": f"A-{n:02d}", "kind": "note", "where": f"加的行（{a['sheet']} 第 {a['row']} 行）", "old": "",
                        "new": f"{value}：{a['note'].strip()}" if a["note"].strip() else value, "tag": TAG_OF[value],
                        "text": a["note"].strip(), "source": pack(m), "status": "matched", "hint": ""})
    return out


def preview(db: Session, project: Project, m: Meeting, data: bytes) -> list[dict[str, Any]]:
    keys = ("id", "where", "old", "new", "source", "status", "hint")
    return [{k: x[k] for k in keys} for x in _changes(db, m, data)]


def apply(db: Session, user: User, project: Project, m: Meeting, data: bytes, accept: list[str],
          reject: list[str]) -> dict[str, Any]:
    acc = set(accept) - set(reject)
    todo = [x for x in _changes(db, m, data) if x["id"] in acc and x["status"] == "matched"]
    if not todo:
        raise OfflineRecordError(422, "没有接受任何一处，未写回")
    if m.status == "planned":
        m.status, m.started_at = "live", utcnow()
        db.commit()
    names = {"card": {v: k for k, v in research.CARD_RESULTS.items()},
             "obs": {v: k for k, v in research.OBS_RESULTS.items()}}
    n_notes = n_marks = 0
    tags: dict[str, int] = {}
    for x in todo:
        if x["kind"] == "note":
            text = x["text"][:research.MAX_TEXT]   # 严格档已在 locate 拒收
            research.add_note(db, user, project, m, x["tag"], text, lead_name=text[:120] if x["tag"] == "lead" else "")
            n_notes += 1
            tags[x["tag"]] = tags.get(x["tag"], 0) + 1
        else:
            research.mark(db, user, project, m, x["kind"], x["checkpoint"], names[x["kind"]][x["new"]])
            n_marks += 1
    if m.status == "live":
        research.end(db, user, project, m)
    audit.record(db, actor=user.username, action="research.offline_import", result="ok", project_code=project.code,
                 session=m.id, notes=n_notes, marks=n_marks, tags=tags,
                 file_sha=hashlib.sha256(data).hexdigest()[:16])
    db.commit()
    return {"target": f"场次 {m.seq:02d}", "session": m.id, "status": m.status,
            "status_name": research.STATUS.get(m.status, m.status), "notes": n_notes, "marks": n_marks, "changed": todo,
            "review": None, "review_note": "场次已待收尾：到场次页收尾，应收、没问完、要点提示已按离线记录预填"}
