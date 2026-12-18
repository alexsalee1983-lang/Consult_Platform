"""启动包会前版（六期 A102，D1 会前版；`docs/项目交付整体框架.md` v0.3 第 ③ 步、示意 36）。

四件：启动会 PPT（D1 按 A53 模板导出，含“请您确认”页）、范围与计划确认单 Word、资料清单 Excel（版式同 A107，
随 #811 接入）、客户数据授权与告知书 Word（模板待法务，issue #767 第 3 项，先用现有告知条款并标“待法务”）。

- “请您确认”A～G：与 A103 回流同一份清单（meetings.CATALOG），建议值先取已核对合同要点卡与立项（meetings._suggest），
  空的再按产品基线（C21 inputs：受访角色、资料清单）和档位规则（传递方式、能否带离）补；都没有的标“待补”。
- 右栏只放三样：存疑（待补项）、与黄金样例差异（B61 黄金样例提名合并前为空）、质量门。
- 内部评审签字（D1 已签署）后一键导出全部（zip）；导出只记审计计数，不记内容。
"""
from __future__ import annotations

import io
import zipfile
from typing import Any

from docx import Document
from docx.shared import Pt
from sqlalchemy.orm import Session

from ..core import audit
from ..models import Project, User
from ..services import guard
from . import agenda, contract_checks, meetings, template_kinds
from .template_kinds import LEGAL_PENDING          # A214：告知条款移入模板库内置版，文本未改
from .quality import qualification_hits
from ..core.errors import ServiceError

BASELINE, TIER_RULE = "产品基线", "档位规则"
# issue 1335（54-v4 m1“在哪确认”）：需客户内部请示 / 协调的项默认会后确认（进离线确认表），其余会上当场确认
AFTER = {"exec_audience": "需客户内部请示", "decision": "需客户内部请示", "interviewees": "需客户内部协调",
         "line_contacts": "需客户内部协调", "signer": "需客户签字人确认"}
ITEMS: tuple[tuple[str, str, str, str], ...] = (
    ("ppt", "启动会 PPT", "pptx", "按 A53 模板 14 页，含“请您确认”页；议程含授权书说明与签署安排"),
    ("confirm_sheet", "范围与计划确认单", "docx", "“请您确认”A～G 逐项，会上勾选或改写"),
    ("materials", "资料清单", "xlsx", "按产品基线；版式同 A107（#811 合并后接入导出）"),
    ("notice", "客户数据授权与告知书", "docx", f"模板{LEGAL_PENDING}（issue #767 第 3 项），先用现有告知条款"),
)
DOWNLOADS = {"confirm_sheet": "范围与计划确认单", "notice": "客户数据授权与告知书"}
TIER_TRANSFER = {"standard": ("平台上传（入平台前过机密级检测；机密级资料不收）", "可带离，按告知书保留期处置"),
                 "strict": ("资料不出客户现场，平台只收客户书面同意后的去标识摘要卡", "不能带离现场")}


class PackError(ServiceError):
    pass


def _inputs(project: Project) -> dict[str, Any]:
    from .d2pack import _product_inputs
    return _product_inputs(project)


def _baseline(project: Project, key: str) -> str:
    if key == "interviewees":
        return "、".join(r for r, _ in agenda.personas(project))
    if key == "materials":
        mats = _inputs(project).get("materials") or []
        return "；".join(str(m.get("name")) for m in mats if isinstance(m, dict) and m.get("required") and m.get("name"))
    return ""


def confirm_list(db: Session, project: Project) -> list[dict]:
    """A～G 建议值与来源（字段名同 A103 回流）。"""
    from . import meeting_returns

    card = contract_checks.card_input(db, project)
    tier = TIER_TRANSFER.get(project.tier)
    marks = meeting_returns.where_map(db, project, "kickoff")       # issue 1342：顾问会前改过的会上 / 会后打标
    out = []
    for s in meetings.CATALOG["kickoff"]:
        value, source = meetings._suggest(s, card, project)
        if not value and (base := _baseline(project, s.key)):
            value, source = base, BASELINE
        if not value and tier and s.key in ("transfer", "take_away"):
            value, source = tier[0 if s.key == "transfer" else 1], TIER_RULE
        default = "after" if s.key in AFTER else "on"
        out.append({"category": s.category, "category_name": meetings.CATEGORIES[s.category], "key": s.key,
                    "label": s.label, "suggested": value, "source": source, "where": marks.get(s.key, default),
                    "default_where": default, "why": AFTER.get(s.key, "")})
    return out


def _d1(project: Project):
    return next((d for d in project.deliverables if d.code == "D1"), None)


def _gates(db: Session, project: Project, confirm: list[dict]) -> list[dict]:
    text = "\n".join(i["suggested"] for i in confirm)
    return [
        {"key": "card", "name": "合同要点卡已核对", "ok": bool(contract_checks.card_input(db, project))},
        {"key": "tier", "name": "档位已定", "ok": project.tier in TIER_TRANSFER},
        {"key": "guard", "name": "无机密级内容", "ok": not (text and guard.check(text).blocked)},
        {"key": "qualification", "name": "无测评 / 认证意见用语", "ok": not qualification_hits(text)},
    ]


def set_where(db: Session, user: User, project: Project, key: str, where: str) -> dict:
    """issue 1342：会前改“在哪确认”；启动会开了以后 409。"""
    from . import meeting_returns

    try:
        meeting_returns.set_where(db, user, project, "kickoff", key, where, {s.key for s in meetings.CATALOG["kickoff"]})
    except meeting_returns.ReturnError as e:
        raise PackError(e.status, e.detail) from e
    return view(db, project)


def view(db: Session, project: Project) -> dict:
    confirm = confirm_list(db, project)
    d1 = _d1(project)
    signed = d1 is not None and d1.status == "signed"
    return {
        "items": [{"key": k, "name": n, "format": f, "note": note} for k, n, f, note in ITEMS],
        "confirm": confirm,
        "rail": {
            "doubts": [{"key": i["key"], "label": i["label"], "category": i["category"]}
                       for i in confirm if i["source"] == meetings.MISSING],
            "golden": [],                    # B61 黄金样例提名合并后填“与黄金样例差异”
            "gates": _gates(db, project, confirm),
        },
        "export": {"ready": signed, "note": "" if signed else "内部评审签字（D1 已签署）后可一键导出全部"},
        "where_locked": any(m.kind == "kickoff" for m in meetings.list_meetings(db, project)),
    }


# ---- Word ----

def _doc(title: str) -> Any:
    doc = Document()
    doc.styles["Normal"].font.size = Pt(10.5)
    doc.add_heading(title, level=1)
    return doc


def _bytes(doc: Any) -> bytes:
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def confirm_sheet_docx(db: Session, project: Project, actor: str = "") -> bytes:
    """A214：标题、确认声明、签字栏取模板库“范围与计划确认单”生效版（无则内置版）；A～G 表格按项目数据生成。"""
    r = template_kinds.render(db, "scope_confirm", {"客户名": project.code}, project.code if actor else "", actor)
    doc = _doc(r["title"])
    doc.add_paragraph(r["intro"])
    for cat, name in meetings.CATEGORIES.items():
        rows = [i for i in confirm_list(db, project) if i["category"] == cat]
        doc.add_heading(f"{cat}　{name}", level=2)
        t = doc.add_table(rows=1, cols=4)
        t.style = "Table Grid"
        for c, h in zip(t.rows[0].cells, ("事项", "建议值", "来源", "确认 / 改为 / 待定"), strict=True):
            c.text = h
        for i in rows:
            cells = t.add_row().cells
            cells[0].text, cells[1].text, cells[2].text = i["label"], i["suggested"] or "（会上补）", i["source"]
            cells[3].text = "☐ 确认　☐ 改为：______　☐ 待定"
    doc.add_paragraph(r["sign"])
    return _bytes(doc)


def notice_values(project: Project) -> dict[str, Any]:
    """授权与告知书只有 5 个变量；保存期限读平台保留期单一来源（retention.py），不改告知条款文本。"""
    scope = _baseline(project, "materials") or "按资料清单"
    return {"客户名": project.code, "数据保护等级": template_kinds.LEVELS.get(project.tier, "标准保护"),
            "保存期限": template_kinds.months(project),
            "处置方式": template_kinds.DISPOSAL_WAYS["onsite" if project.tier == "strict" else "delete"],
            "资料范围": scope if len(scope) <= template_kinds.MAX_VALUE else scope[:template_kinds.MAX_VALUE - 1] + "…"}


def notice_docx(project: Project, db: Session | None = None, actor: str = "") -> bytes:
    """A214：取模板库“授权与告知书”生效版（条款改动须业务负责人批准才生效），无则内置版（原告知条款，逐字未改）。"""
    from .template_kinds import KINDS
    r = template_kinds.render(db, "notice", notice_values(project), project.code if actor else "", actor)
    doc = _doc(r["title"])
    for key, _, _ in KINDS["notice"].sections[1:]:
        doc.add_paragraph(r[key])
    return _bytes(doc)


def download(db: Session, project: Project, key: str, actor: str = "") -> tuple[str, bytes]:
    if key == "confirm_sheet":
        return f"{project.code}-{DOWNLOADS[key]}.docx", confirm_sheet_docx(db, project, actor)
    if key == "notice":
        return f"{project.code}-{DOWNLOADS[key]}.docx", notice_docx(project, db, actor)
    raise PackError(404, "没有这件材料（PPT 在 D1 交付件页导出；资料清单 Excel 随 A107 接入）")


def export_all(db: Session, user: User, project: Project) -> bytes:
    d1 = _d1(project)
    if d1 is None or d1.status != "signed":
        raise PackError(409, "内部评审签字（D1 已签署）后才能一键导出全部")
    from . import export_pptx
    from .export import ExportError
    files = [download(db, project, k, user.username) for k in DOWNLOADS]
    try:
        r = export_pptx.export_deliverable(db, user, project, d1)
        files.append((f"{project.code}-启动会PPT.pptx", r.data))
    except ExportError:            # PPT 导不出（无章节或模板缺）时其余照常打包，计数里体现
        pass
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files:
            z.writestr(name, data)
    audit.record(db, actor=user.username, action="kickoff_pack.export", result="allowed", project_code=project.code,
                 files=len(files))
    return buf.getvalue()
