"""六期 A210（#1497）：统一导入——一个入口、隐藏编号自动对位、逐处接受（工序作业设计 v2 5.5，调研与数据同步优化方案 3.8）。

只统一入口和对位，不另起服务：
1. 识别（identify）：单份 ≤ component_return.MAX_BYTES；先整份过机密级检测（命中整份拦截，审计 project.import 只记
   类别、大小、哈希，不记原文）；再读隐藏编号判类型：
   - Word / PPT 文档属性“标识”或页脚的导出编号 → 审计里本项目的交付件导出记录 → 材料编辑稿，分派给
     word_return.preview / component_return.apply(dry_run) 出逐处变更（新值、旧值、来源编号、对位状态）；
   - 交给客户的 Excel（client_excel 版式）的隐藏页 → 问卷回填 / 资料清单 / 离线确认表；按条目隐藏编号对位，不看行号，
     导出时的条目哈希（版本）不同也照样对上（旧版对位到新版只在对位层处理，不改模板）；写回仍走原页面的导入回填；
   - 现场调研场次离线记录表（client_excel 类型 session，issue 1789）→ 按隐藏场次编号对位到场次，逐处列速记、题卡标记；
     apply 写回后场次变“待收尾”（research_offline）；
   - 书面追问表（client_excel 类型 written_ask，#1846）→ 按隐藏追问编号逐条列答复，apply 写回后追问闭合（research_written）；
   - 签回件（#1846）：验收单、处置确认书导出件文档属性“标识”= 签回:<类型>:<项目>，扫描件 / 照片按文件名认类型
     （范围确认单、验收单、数据处置确认书）→ apply 带签字日期去签字凭证登记（client_docs.add_proof，文件不保存）；
     未对位的手选“签回件”并选类型也可直接登记；
   - 编号在别的项目导出记录里 → 拒收并说明“用本项目导出的文件”（不透露是哪个项目）；
   - 没有编号 → 未对位清单，由顾问手选类型与归属；Agent 按日期、部门、内容归类（import.match）待 #1492，留 MATCHER 扩展点。
2. 批次 = 文件摘要哈希前 16 位（无状态，不加表、文件不保存）：apply 时把同一文件与逐处接受 / 拒绝一起再传，
   哈希对不上 409；写回走原服务（版本只追加、导出后平台里已改同一章 409、写完自动发起质量评审）。
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from collections.abc import Callable
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import clock
from ..core import audit
from ..core.errors import ServiceError
from ..models import AuditLog, Deliverable, Project, User
from ..services import guard
from . import client_docs, client_excel, component_return, facts_excel, research_offline, research_written, word_return
from . import deliverables as dsvc
from .survey import SurveyError

ACTION = "project.import"
_HEX64 = re.compile(r"[0-9a-f]{64}")
MAX_BYTES = component_return.MAX_BYTES          # 沿用现有回传上限（PPT 20MB，Word 在 word_return 里另卡 10MB）
TYPES = {"questionnaire": "问卷回填", "interview": "访谈记录", "observation": "观察记录", "signback": "签回件",
         "material": "资料", "edit": "材料编辑稿", "panorama": "项目全景", "ask": "书面追问回复"}
EXCEL_TYPE = {"questionnaire": "questionnaire", "materials": "material", "confirm": "interview"}
EXCEL_ROUTE = {"questionnaire": "到调研页“导入回填”逐题核对写回", "materials": "到资料回流页逐项登记",
               "confirm": "到会议页“导入回填表”逐项确认"}
PPT_ACCEPT = {"事实": "here", "口径": "here", "结构": "apply"}
FOREIGN = "这份文件不是本项目导出的：请用本项目导出的模板或文件改好后再导入"
MATCHER: Callable[[Session, Project, str, bytes], dict | None] | None = None   # #1492 import.match 接入点（本单不调模型）


class UnifiedImportError(ServiceError):
    pass


def batch_id(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


def _fmt(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = set(z.namelist())
    except zipfile.BadZipFile:
        return "other"
    if "word/document.xml" in names:
        return "docx"
    if "ppt/presentation.xml" in names:
        return "pptx"
    if "xl/workbook.xml" in names:
        return "xlsx"
    return "other"


def _text(fmt: str, data: bytes) -> tuple[str, Any]:
    """整份文字（只用于机密级检测，不落库）与打开后的对象。"""
    try:
        if fmt == "docx":
            doc = word_return._open(data)
            parts = [p.text for p in doc.paragraphs]
            parts += [c.text for t in doc.tables for r in t.rows for c in r.cells]
            return "\n".join(parts), doc
        if fmt == "pptx":
            prs = component_return._open(data)
            parts = [sh.text_frame.text for s in prs.slides for sh in s.shapes if getattr(sh, "has_text_frame", False)]
            parts += [s.notes_slide.notes_text_frame.text for s in prs.slides
                      if s.has_notes_slide and s.notes_slide.notes_text_frame is not None]
            return "\n".join(parts), prs
        if fmt == "xlsx":
            sheets = client_excel.read_sheets(data)
            # issue 2275：隐藏页“校验码”是平台写的 sha256 十六进制摘要，偶含 11 位数字串会被当成手机号整份拒收，检测时跳过这一格
            return "\n".join("\t".join(c for i, c in enumerate(r) if not (name == client_excel.META and i == 5
                                                                          and _HEX64.fullmatch(c)))
                             for name, rows in sheets for r in rows), sheets
    except (word_return.WordReturnError, component_return.ReturnError, SurveyError) as e:
        raise UnifiedImportError(e.status, e.detail) from e
    return data[:MAX_BYTES].decode("utf-8", errors="ignore"), None


def _exports(db: Session, eid: str) -> list[AuditLog]:
    return list(db.scalars(select(AuditLog).where(AuditLog.action == "deliverable.export", AuditLog.result == "allowed",
                                                  AuditLog.detail.like(f'%"export_id": "{eid}"%'))).all())


def _locate(db: Session, p: Project, ids: list[str], fmt: str) -> tuple[str, Deliverable | None, dict] | None:
    """导出编号 → (编号, 本项目交付件或 None=别的项目, 导出记录)；多个编号时本项目优先。"""
    foreign: tuple[str, Deliverable | None, dict] | None = None
    for eid in ids:
        for a in _exports(db, eid):
            try:
                det = json.loads(a.detail or "{}")
            except ValueError:
                continue
            if det.get("export_id") != eid or det.get("format", "docx") != fmt:
                continue
            if a.project_code != p.code:
                foreign = foreign or (eid, None, det)
                continue
            d = next((x for x in p.deliverables if x.code == det.get("deliverable")), None)
            if d is not None:
                return eid, d, det
    return foreign


def _excel_meta(sheets: list[tuple[str, list[list[str]]]]) -> dict[str, str]:
    row = next((rows[0] for name, rows in sheets if name == client_excel.META and rows), [])
    return {"kind": client_excel._cell(row, 1), "pack": client_excel._cell(row, 3),
            "items_hash": client_excel._cell(row, 5), "project": client_excel._cell(row, 7)}


def _refuse(db: Session, user: User, p: Project, reason: str, status: int, detail: object, **meta: Any) -> None:
    audit.record(db, actor=user.username, action=ACTION, result="blocked", project_code=p.code, reason=reason, **meta)
    db.commit()
    raise UnifiedImportError(status, detail)


def _word_items(r: dict) -> list[dict]:
    return [{"id": f"s{x['seq']}", "where": f"第 {x['seq']} 章 {x['title']}", "old": x["old"], "new": x["new"],
             "source": r["export_id"], "status": "conflict" if x["conflict"] else "matched"} for x in r["items"]]


def _ppt_items(r: dict) -> list[dict]:
    return [{"id": x["id"], "where": f"第 {x['no']} 页（第 {x['seq']} 章）", "category": x["category"],
             "old": x["old"], "new": x["new"], "hint": x["hint"], "source": r["export_id"], "status": "matched"}
            for x in r["items"]]


def _sign(fmt: str, obj: Any, filename: str, p: Project) -> tuple[str, str]:
    """签回件类型与识别依据；别的项目的签回件编号 → ("foreign", "")；认不出 → ("", "")。"""
    if fmt == "docx" and obj is not None:
        m = client_docs.read_mark(obj.core_properties.identifier or "")
        if m is not None:
            return (m[0], "隐藏编号") if m[1] == p.code else ("foreign", "")
    if fmt in ("docx", "other"):
        k = client_docs.kind_from_name(filename)
        if k:
            return k, "文件名"
    return "", ""


def _sign_out(out: dict[str, Any], kind: str, by: str) -> None:
    name = client_docs.PROOF_KINDS[kind]
    out.update(type="signback", type_name=TYPES["signback"], target=name, kind=kind, status="matched",
               items=[{"id": "proof", "where": f"签字凭证 · {name}", "old": "未登记", "new": "已签（登记签字日期）",
                       "source": by, "status": "matched"}],
               note=f"已按{by}认出{name}签回件；填签字日期后登记到签字凭证（只记状态、日期、页数、哈希，文件不保存）")


def identify(db: Session, user: User, p: Project, filename: str, data: bytes) -> dict:
    meta = {"size": len(data), "file_sha": batch_id(data)}
    if len(data) > MAX_BYTES:
        _refuse(db, user, p, "too_large", 413, f"文件超过 {MAX_BYTES // 1024 // 1024}MB", **meta)
    fmt = _fmt(data)
    try:
        text, obj = _text(fmt, data)
    except UnifiedImportError as e:
        _refuse(db, user, p, "bad_file", e.status, e.detail, **meta)
        raise
    g = guard.check(text)
    if g.blocked:
        _refuse(db, user, p, "guard", 422, {"blocked": True, "summary": f"{g.summary()}，整份未收",
                                            "categories": sorted({f.kind for f in g.findings})},
                categories=sorted({f.kind for f in g.findings}), **meta)
    out: dict[str, Any] = {"batch": meta["file_sha"], "filename": filename[:200], "format": fmt, "type": "",
                           "type_name": "", "target": "", "status": "unmatched", "items": [], "note": ""}
    if fmt in ("docx", "pptx"):
        ids = word_return.export_ids(obj) if fmt == "docx" else component_return._export_ids(obj)
        found = _locate(db, p, ids, fmt)
        if found is not None and found[1] is None:
            _refuse(db, user, p, "foreign", 422, FOREIGN, **meta)
        if found is not None:
            eid, d, det = found
            assert d is not None
            out.update(type="edit", type_name=TYPES["edit"], target=d.code, export_id=eid,
                       template=det.get("template", "") or det.get("edition", ""), status="matched")
            try:
                if fmt == "docx":
                    out["items"] = _word_items(word_return.preview(db, user, p, d, data))
                else:
                    out["items"] = _ppt_items(component_return.apply(db, user, p, d, data, {}, dry_run=True))
            except (word_return.WordReturnError, component_return.ReturnError) as e:
                raise UnifiedImportError(e.status, e.detail) from e
    elif fmt == "xlsx":
        m = _excel_meta(obj)
        if m["kind"] in EXCEL_TYPE and m["project"] and m["project"] != p.code:   # 隐藏页项目标识（旧文件无此栏照旧对位）
            _refuse(db, user, p, "foreign", 422, FOREIGN, **meta)
        if m["kind"] == facts_excel.KIND:          # issue 1687：项目全景导出件，逐项出变更（合同要点基线只读）
            if m["project"] != p.code:
                _refuse(db, user, p, "foreign", 422, FOREIGN, **meta)
            try:
                its = facts_excel.preview(db, p, data)
            except client_excel.ClientExcelError as e:
                _refuse(db, user, p, "guard", e.status, e.detail, **meta)
                raise
            out.update(type="panorama", type_name=TYPES["panorama"], target="项目全景", status="matched",
                       template=m["items_hash"], items=its,
                       note="已按隐藏编号对上（字段键@修订号）；只列改过的格，合同要点基线几列只读不写回")
        elif m["kind"] == research_offline.KIND:   # issue 1789：现场调研场次离线记录表，按隐藏场次编号对位到场次
            if m["project"] != p.code:
                _refuse(db, user, p, "foreign", 422, FOREIGN, **meta)
            try:
                sm = research_offline.locate(db, p, m["pack"])
                its = research_offline.preview(db, p, sm, data)
            except (research_offline.OfflineRecordError, client_excel.ClientExcelError) as e:
                _refuse(db, user, p, "session", e.status, e.detail, **meta)
                raise
            t = "observation" if sm.kind == "observe" else "interview"
            out.update(type=t, type_name=TYPES[t], target=f"场次 {sm.seq:02d} {sm.dept}".strip(), status="matched",
                       session=sm.id, template=m["items_hash"], items=its,
                       note="已按隐藏场次编号对上场次；写回后场次变“待收尾”，到场次页收尾（应收、没问完、要点提示已预填）")
        elif m["kind"] == research_written.KIND:   # #1846：书面追问表，按隐藏追问编号逐条闭合
            if m["project"] != p.code:
                _refuse(db, user, p, "foreign", 422, FOREIGN, **meta)
            try:
                its = research_written.preview(db, p, data)
            except (research_written.WrittenAskError, client_excel.ClientExcelError) as e:
                _refuse(db, user, p, "written_ask", e.status, e.detail, **meta)
                raise
            out.update(type="ask", type_name=TYPES["ask"], target="书面追问表", status="matched",
                       template=m["items_hash"], items=its,
                       note="已按隐藏追问编号对上；接受的各条写回后追问闭合（不适用的放弃，后补的保留）")
        elif m["kind"] in EXCEL_TYPE:
            t = EXCEL_TYPE[m["kind"]]
            out.update(type=t, type_name=TYPES[t], target=m["pack"], status="matched", template=m["items_hash"],
                       note=f"已按隐藏编号对上（不看行号，旧版条目也照样对上）；{EXCEL_ROUTE[m['kind']]}")
    if out["status"] == "unmatched":
        sk, by = _sign(fmt, obj, filename, p)
        if sk == "foreign":
            _refuse(db, user, p, "foreign", 422, FOREIGN, **meta)
        if sk:
            _sign_out(out, sk, by)
    if out["status"] == "unmatched":
        hint = MATCHER(db, p, filename, data) if MATCHER is not None else None
        out["note"] = "没有找到本平台的隐藏编号：请选类型与归属" if hint is None else hint.get("note", "")
        out["types"] = [{"type": k, "name": v} for k, v in TYPES.items()]
    audit.record(db, actor=user.username, action=ACTION, result="allowed", project_code=p.code, format=fmt,
                 type=out["type"], target=out["target"], status=out["status"], items=len(out["items"]), **meta)
    db.commit()
    return out


def _proof(db: Session, user: User, p: Project, batch: str, kind: str, filename: str, data: bytes,
           signed_on: str, pages: int) -> dict:
    try:
        day = date.fromisoformat(signed_on) if signed_on else clock.today()
    except ValueError as e:
        raise UnifiedImportError(422, "签字日期格式不对") from e
    try:
        x = client_docs.add_proof(db, user, p, kind, day, pages or 1, filename, data)
    except client_docs.ClientDocError as e:
        raise UnifiedImportError(e.status, e.detail) from e
    audit.record(db, actor=user.username, action=ACTION, result="allowed", project_code=p.code, stage="apply",
                 format="signback", target=f"sign_proof:{x.id}", accepted=1, changed=1, size=len(data), file_sha=batch)
    db.commit()
    out = client_docs.proof_out(x)
    return {"target": out["kind_name"], "proof": out, "changed": [out], "review": None,
            "review_note": f"已登记签字凭证（{out['kind_name']}，签字日期 {out['signed_on']}）"}


def apply(db: Session, user: User, p: Project, batch: str, data: bytes, accept: list[str], reject: list[str],
          filename: str = "", kind: str = "", signed_on: str = "", pages: int = 0) -> dict:
    """kind：未对位时顾问手选“签回件”给的凭证类型；signed_on / pages 只用于签回件登记。"""
    if batch_id(data) != batch:
        raise UnifiedImportError(409, "文件与导入批次对不上，请重新导入")
    fmt = _fmt(data)
    _, obj = _text(fmt, data)
    if fmt == "xlsx" and _excel_meta(obj)["kind"] == facts_excel.KIND:
        if _excel_meta(obj)["project"] != p.code:
            raise UnifiedImportError(422, FOREIGN)
        if not set(accept) - set(reject):
            raise UnifiedImportError(422, "没有接受任何一处，未写回")
        res = facts_excel.apply(db, user, p, data, batch, accept, reject)
        audit.record(db, actor=user.username, action=ACTION, result="allowed", project_code=p.code, stage="apply",
                     format=fmt, target="panorama", accepted=len(set(accept) - set(reject)), changed=len(res["changed"]),
                     size=len(data), file_sha=batch)
        db.commit()
        return res
    if fmt == "xlsx" and _excel_meta(obj)["kind"] == research_offline.KIND:   # issue 1789
        em = _excel_meta(obj)
        if em["project"] != p.code:
            raise UnifiedImportError(422, FOREIGN)
        sm = research_offline.locate(db, p, em["pack"])
        res = research_offline.apply(db, user, p, sm, data, accept, reject)
        audit.record(db, actor=user.username, action=ACTION, result="allowed", project_code=p.code, stage="apply",
                     format=fmt, target=f"session:{sm.id}", accepted=len(res["changed"]), changed=len(res["changed"]),
                     size=len(data), file_sha=batch)
        db.commit()
        return res
    if fmt == "xlsx" and _excel_meta(obj)["kind"] == research_written.KIND:   # #1846
        if _excel_meta(obj)["project"] != p.code:
            raise UnifiedImportError(422, FOREIGN)
        try:
            res = research_written.apply(db, user, p, data, accept, reject)
        except (research_written.WrittenAskError, client_excel.ClientExcelError) as e:
            raise UnifiedImportError(e.status, e.detail) from e
        audit.record(db, actor=user.username, action=ACTION, result="allowed", project_code=p.code, stage="apply",
                     format=fmt, target="written_ask", accepted=len(res["changed"]), changed=len(res["changed"]),
                     size=len(data), file_sha=batch)
        db.commit()
        return res
    ids = (word_return.export_ids(obj) if fmt == "docx" else component_return._export_ids(obj)) \
        if fmt in ("docx", "pptx") else []
    found = _locate(db, p, ids, fmt) if ids else None
    if found is None and fmt in ("docx", "other"):          # #1846 签回件：隐藏编号 / 文件名，或未对位时手选类型
        sk, _ = _sign(fmt, obj, filename, p)
        if sk == "foreign":
            raise UnifiedImportError(422, FOREIGN)
        sk = sk or (kind if kind in client_docs.PROOF_KINDS else "")
        if sk:
            if "proof" not in set(accept) - set(reject):
                raise UnifiedImportError(422, "没有接受任何一处，未写回")
            return _proof(db, user, p, batch, sk, filename, data, signed_on, pages)
    if found is None or found[1] is None:
        raise UnifiedImportError(422, "只有对上隐藏编号的材料编辑稿能在这里逐处写回；其余请按提示到原页面处理")
    d = found[1]
    try:
        if fmt == "docx":
            only = {int(x[1:]) for x in accept if x.startswith("s") and x[1:].isdigit()}
            if not only:
                raise UnifiedImportError(422, "没有接受任何一处，未写回")
            r = word_return.apply(db, user, p, d, data, only=only)
            res = {"target": d.code, "changed": r.changed, "review": r.review, "review_note": r.review_note}
            n = len(only)
        else:
            prev = component_return.apply(db, user, p, d, data, {}, dry_run=True)
            acc = set(accept) - set(reject)
            if not acc:
                raise UnifiedImportError(422, "没有接受任何一处，未写回")
            decisions = {x["id"]: (PPT_ACCEPT.get(x["category"], "") if x["id"] in acc else "skip")
                         for x in prev["items"]}
            r2 = component_return.apply(db, user, p, d, data, {k: v for k, v in decisions.items() if v})
            res = {"target": d.code, "changed": r2["changed"], "review": r2["review"], "review_note": r2["review_note"]}
            n = len(acc)
    except (word_return.WordReturnError, component_return.ReturnError, dsvc.DeliverableError) as e:
        raise UnifiedImportError(e.status, e.detail) from e
    audit.record(db, actor=user.username, action=ACTION, result="allowed", project_code=p.code, stage="apply",
                 format=fmt, target=d.code, accepted=n, changed=len(res["changed"]), size=len(data), file_sha=batch)
    db.commit()
    return res
