"""六期 D10（#1160）：对客文件统一经共享工作台（总成 5.7 第 5 条）。

交给客户的文件——周报、访谈日程（访谈计划与提纲）、变更单、数据处置确认书、验收单、离线确认表、删除确认书——都在同一个
工作台工具条里：在线编辑（各文件原有编辑处）、导入离线修改、导入客户批注、导出（自动登记）。

- 导出自动登记：各文件原有的导出接口出文件后调 register()，记一条审计 client_file.export
  （类别、编号、版本、大小、哈希、导出编号、操作人、时间），不另建表；ledger() 从审计里读出外发登记。
  版本 = 同一文件（类别 + 编号）的第几次导出。平台不发邮件，文件由顾问经公司渠道交客户。
- 导入离线修改与批注（read_offline）：只收 .docx，读出段落与批注，与当前版本逐段对照，返回新增 / 删去的段落和批注；
  不落库，改动回到各文件原有编辑处由人采用（周报可一键采用离线稿）。离线确认表是 Excel，走会议页原有“导入回填表”。
- 导入内容先过机密级检测；审计只记计数、大小、哈希，不记原文。
"""
from __future__ import annotations

import difflib
import hashlib
import json
import secrets
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..models import AuditLog, Project, User
from ..services import guard
from . import word_return
from ..core.errors import ServiceError

EXPORT_ACTION = "client_file.export"
IMPORT_ACTION = "client_file.import"

# 类别 → (名称, 格式)；顺序即工作台与外发登记的显示顺序
KINDS: dict[str, tuple[str, str]] = {
    "weekly": ("周报", "docx"),
    "interview": ("访谈日程", "docx"),
    "schedule": ("日程确认稿", "docx"),        # issue 1825：调研准备 › 日程“下载日程”（Word / Excel），ref = 日程版本 rev
    "change_order": ("变更单", "docx"),
    "disposal": ("数据处置确认书", "docx"),
    "acceptance": ("验收单", "docx"),
    "offline": ("离线确认表", "xlsx"),
    "deletion": ("删除确认书", "docx"),        # #1170：资料删除页终确认后导出，ref = 删除申请编号
    "docs_table": ("交付件总表", "xlsx"),      # issue 2048：交付管理 › 交付件总表导出
    "client_meetings": ("客户会议表", "xlsx"),  # issue 2048：交付设置 › 客户会议导出（登记即已外发）
    # issue 2526（总成附录 C）：其余交给客户 / 带去现场的文件同样导出即登记
    "questionnaire": ("问卷", "xlsx"),           # survey/packs/{pack}/client.xlsx，ref = 调研包编号
    "materials": ("资料清单", "xlsx"),           # survey/materials/client.xlsx
    "d3_confirm": ("事实清单客户确认版", "xlsx"),  # d3/client-confirm/export.xlsx，ref = 确认轮次
    "facts": ("项目全景", "xlsx"),               # facts/export.xlsx
    "session_offline": ("场次离线记录表", "xlsx"),  # research/sessions/{mid}/offline.xlsx，ref = 场次编号
    "session_pack": ("场次离线包", "zip"),        # research/sessions/{mid}/pack，ref = 场次编号
    "written_asks": ("书面追问表", "xlsx"),       # research/asks/written.xlsx
    "midterm": ("中期汇报", "pptx"),             # d4/midterm.pptx，ref = 版本 mgmt / dept；导出编号沿用页脚的
    "plan_review": ("方案评审汇报", "pptx"),      # plan/review.pptx；导出编号沿用页脚的
    "kickoff_pack": ("启动包会前版", "zip"),      # kickoff-pack/export
}


class ClientFileError(ServiceError):
    pass


def _same(detail: dict, kind: str, ref: str) -> bool:
    return detail.get("kind") == kind and str(detail.get("ref", "")) == ref


def _rows(db: Session, p: Project) -> list[tuple[AuditLog, dict]]:
    logs = db.scalars(select(AuditLog).where(AuditLog.project_code == p.code, AuditLog.action == EXPORT_ACTION,
                                             AuditLog.result == "allowed").order_by(AuditLog.id.desc())).all()
    out = []
    for x in logs:
        try:
            out.append((x, json.loads(x.detail or "{}")))
        except ValueError:
            continue
    return out


def register(db: Session, user: User, p: Project, kind: str, data: bytes, ref: str | int = "",
             export_id: str = "") -> dict[str, str]:
    """导出即登记：返回要加到下载响应上的头（X-Export-Id、X-Export-Version）。
    文件里已印导出编号的（汇报 PPT 页脚）传 export_id，登记沿用同一个编号。"""
    ref = str(ref)
    version = 1 + sum(1 for _, d in _rows(db, p) if _same(d, kind, ref))
    export_id = export_id or secrets.token_hex(4).upper()
    audit.record(db, actor=user.username, action=EXPORT_ACTION, result="allowed", project_code=p.code, kind=kind,
                 ref=ref, version=version, size=len(data), sha256=hashlib.sha256(data).hexdigest()[:16],
                 export_id=export_id)
    db.commit()
    return {"X-Export-Id": export_id, "X-Export-Version": str(version)}


def ledger(db: Session, p: Project, kind: str = "", ref: str = "") -> dict:
    """外发登记；带 kind 时只列这一类（再带 ref 只列这一份）。"""
    exports = [{"kind": d.get("kind", ""), "name": KINDS.get(d.get("kind", ""), ("", ""))[0], "ref": d.get("ref", ""),
                "version": d.get("version", 0), "size": d.get("size", 0), "sha256": d.get("sha256", ""),
                "export_id": d.get("export_id", ""), "actor": x.actor, "at": x.at.isoformat()}
               for x, d in _rows(db, p) if not kind or _same(d, kind, ref)]
    return {"kinds": [{"kind": k, "name": n, "format": f} for k, (n, f) in KINDS.items()], "exports": exports}


def _norm(s: str) -> str:
    s = " ".join(s.split())
    return s[2:].strip() if s.startswith("- ") else s


def docx_lines(doc: Any) -> list[str]:
    """段落与表格单元格的文字，按出现顺序；列表段落带“- ”前缀（周报正文的写法）。"""
    out: list[str] = []
    for para in doc.paragraphs:
        t = " ".join(para.text.split())
        if t:
            style = (para.style.name if para.style is not None else "") or ""
            out.append(f"- {t}" if style.startswith("List Bullet") else t)
    for t in doc.tables:
        for row in t.rows:
            seen: set[int] = set()
            for cell in row.cells:              # 合并单元格只取一次
                if id(cell._tc) in seen:
                    continue
                seen.add(id(cell._tc))
                s = " ".join(cell.text.split())
                if s:
                    out.append(s)
    return out


def _open(data: bytes) -> Any:
    try:
        return word_return._open(data)
    except word_return.WordReturnError as e:
        raise ClientFileError(e.status, str(e.detail)) from e


def text_lines(text: str) -> list[str]:
    return [s for s in (" ".join(ln.split()) for ln in text.splitlines()) if s]


def read_offline(db: Session, user: User, p: Project, kind: str, data: bytes, base: list[str], ref: str = "") -> dict:
    """导入离线修改与客户批注：与当前版本 base（逐段文字）对照，只返回差异和批注，不落库。"""
    if kind not in KINDS:
        raise ClientFileError(404, "没有这类对客文件")
    if KINDS[kind][1] != "docx":
        raise ClientFileError(422, "离线确认表是 Excel，请在会议页“导入回填表”逐项核对")
    doc = _open(data)
    lines = docx_lines(doc)
    comments = [" ".join((c.text or "").split()) for c in doc.comments]
    comments = [c for c in comments if c]
    g = guard.check("\n".join(lines + comments))
    meta = {"kind": kind, "ref": ref, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()[:16]}
    if g.blocked:
        audit.record(db, actor=user.username, action=IMPORT_ACTION, result="blocked", project_code=p.code, **meta,
                     categories=sorted({f.kind for f in g.findings}))
        db.commit()
        raise ClientFileError(422, "文件里有机密级内容（口令、密钥、漏洞细节、IP 规划或个人信息），删掉后再导入")
    a, b = [_norm(x) for x in base], [_norm(x) for x in lines]
    added: list[str] = []
    removed: list[str] = []
    hunks: list[dict[str, list[str]]] = []   # 六期 issue 1231（MD.diff）：按顺序的相同段 / 改动处，前端逐条采纳后合并
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if op == "equal":
            hunks.append({"same": lines[j1:j2]})
            continue
        removed += a[i1:i2]
        added += b[j1:j2]
        hunks.append({"removed": base[i1:i2], "added": lines[j1:j2]})
    audit.record(db, actor=user.username, action=IMPORT_ACTION, result="allowed", project_code=p.code, **meta,
                 added=len(added), removed=len(removed), comments=len(comments))
    db.commit()
    return {"kind": kind, "name": KINDS[kind][0], "added": added, "removed": removed,
            "comments": [{"text": c} for c in comments], "text": "\n".join(lines),
            "hunks": hunks}


def base_lines(data: bytes) -> list[str]:
    """平台按当前数据重出的文件 → 逐段文字（对照基线）。"""
    return docx_lines(_open(data))
