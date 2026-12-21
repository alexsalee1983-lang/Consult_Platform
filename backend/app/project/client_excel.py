"""六期 A107：交给客户的 Excel 版式（问卷与资料清单同一套）与按隐藏编号导回（docs/项目交付整体框架.md v0.3 ⑥，示意 36）。

- 版式：封面与填写说明 → 填写进度（公式按领域统计已填与必填未填）→ 分领域页 → 隐藏的“_编号”表（包号、类型、校验码）。
  分领域页第 1 列为隐藏编号列，其后 序号、题目 / 资料、选项或说明、是否必填、回答（下拉）、备注；必填行回答格黄底；
  每页顶部提示“勿填口令、密钥、IP 规划、个人信息”。XlsxWriter 本地生成（已装依赖），客户在线填写不做。
- 导回（read_back，纯函数，消费方 A108）：读全部工作表，按隐藏编号逐题对上，不看行号和表名；
  客户改过题面 → text_changed；删掉的行 → missing；新加的行（无编号或编号不认识）→ added；同一编号出现两次 → duplicate。
  回答、备注、改过的题面、新加行的文字先合起来过 guard，命中机密级整份拒收（ClientExcelError 422），不返回原文。
- 导出接口：问卷按调研包（survey/packs/{pack}/client.xlsx），资料清单按产品配置 inputs.materials（survey/materials/client.xlsx）。
文件不保存；审计只记包号、条数与哈希。
"""
from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass, field

import xlsxwriter
from sqlalchemy.orm import Session

from ..core import audit
from ..models import Project, User
from ..services import guard
from . import survey
from .selfeval import read_sheets
from .survey import SurveyError

COVER, PROGRESS, META = "封面与填写说明", "填写进度", "_编号"
HEAD = ["编号", "序号", "题目", "选项 / 说明", "是否必填", "回答", "备注"]
ID_COL, NO_COL, TEXT_COL, HINT_COL, REQ_COL, ANS_COL, NOTE_COL = range(7)
FIRST_ROW = 3                                    # 第 1 行领域标题，第 2 行红线提示，第 3 行表头，第 4 行起条目
RED_LINE = "请勿填写口令、密钥、IP 规划（地址与网络拓扑）、个人信息或业务数据样本；需要时注明“现场查看”。"
KIND_TITLE = {"questionnaire": "调研问卷", "materials": "资料清单", "confirm": "离线确认表", "panorama": "项目全景",
              "session": "离线记录表", "written_ask": "书面追问表"}   # confirm：六期 A130 会后离线确认表；session：issue 1789 现场调研场次离线记录表；written_ask：#1846
MATERIAL_CHOICES = ["已提供", "后补", "无此资料", "不便提供"]
REQUIRED_FILL = "#FFF2CC"                        # 交给客户的 Excel 必填格黄底（Office 标准浅黄，不是平台界面配色）
MAX_ITEMS = 2000
MAX_VALUE = 2000                                 # 回答列读回上限（项目全景字段每项 ≤ 2000 字）


class ClientExcelError(SurveyError):
    pass


@dataclass
class Item:
    code: str                                     # 隐藏编号：问卷为题号，资料清单为 M-xxxxxx
    domain: str
    text: str
    choices: list[str] = field(default_factory=list)   # 下拉可选值（问卷为选项键 + X）
    hint: str = ""                                # 选项说明或提供方
    required: bool = True
    value: str = ""                               # 预填回答（项目全景导出当前值，issue 1687）；空 = 留空待填
    locked: bool = False                          # 只读行（合同要点基线）：回答格锁定，导回时不写回


def _sheet_name(name: str, used: set[str]) -> str:
    base = re.sub(r"[\[\]:*?/\\']", "", name).strip()[:28] or "其他"
    out, n = base, 2
    while out in used or out in (COVER, PROGRESS, META):
        out, n = f"{base[:26]}-{n}", n + 1
    used.add(out)
    return out


def items_hash(items: list[Item]) -> str:
    body = "\n".join(f"{i.code}\t{i.text}" for i in items)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def build(kind: str, pack: str, project_label: str, items: list[Item], due: str = "", heading: str = "",
          footer: tuple[str, ...] = ()) -> bytes:
    """生成交给客户的 Excel。kind：questionnaire / materials；project_label 只放虚拟客户代号或项目名。
    A233：heading 替换封面标题，footer 逐行追加在封面末尾（离线记录表模板的密级、资质边界页脚、修订说明位）。"""
    title = KIND_TITLE[kind]
    domains: dict[str, list[Item]] = {}
    for it in items[:MAX_ITEMS]:
        domains.setdefault(it.domain or "其他", []).append(it)
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    bold = wb.add_format({"bold": True})
    big = wb.add_format({"bold": True, "font_size": 16})
    warn = wb.add_format({"bold": True, "font_color": "#C00000", "text_wrap": True})
    head = wb.add_format({"bold": True, "border": 1, "bg_color": "#D9D9D9", "text_wrap": True})
    wrap = wb.add_format({"text_wrap": True, "valign": "top", "border": 1})
    fill = wb.add_format({"bg_color": REQUIRED_FILL, "border": 1, "valign": "top", "locked": False})
    free = wb.add_format({"border": 1, "valign": "top", "locked": False})

    cover = wb.add_worksheet(COVER)
    cover.set_column(0, 0, 100)
    lines = [(heading or f"{project_label} {title}", big), (f"包号：{pack}" + (f"　交回日期：{due}" if due else ""), bold), ("", None),
             ("填写说明", bold),
             ("1. 按“填写进度”页看各领域还差几项；每个领域一页，在“回答”列填写，黄色格为必填。", None),
             ("2. “回答”列点单元格右侧下拉选择；问卷不清楚选 X，资料清单按实际选“已提供 / 后补 / 无此资料 / 不便提供”，"
              "离线确认表选“确认 / 按备注修改 / 仍待定”（按备注修改请在“备注”列写改后内容）。", None),
             ("3. 可在“备注”列补充说明；题面有歧义可直接改题面或加行，我们导回时会逐条识别。", None),
             ("4. 不要删除或改动隐藏列与“_编号”表，以便导回时逐题对上。", None),
             (RED_LINE, warn), *((t, None) for t in footer)]
    for r, (text, fmt) in enumerate(lines):
        cover.write(r, 0, text, fmt) if fmt else cover.write(r, 0, text)

    prog = wb.add_worksheet(PROGRESS)
    prog.set_column(0, 0, 30)
    prog.set_column(1, 4, 14)
    prog.write_row(0, 0, ["领域", "条目数", "已填", "必填条目", "必填未填"], head)

    used: set[str] = set()
    for n, (domain, rows) in enumerate(domains.items(), start=1):
        name = _sheet_name(domain, used)
        ws = wb.add_worksheet(name)
        ws.write(0, NO_COL, f"{title} · {domain}", big)
        ws.write(1, NO_COL, RED_LINE, warn)
        ws.write_row(2, 0, HEAD, head)
        ws.set_column(ID_COL, ID_COL, 16, None, {"hidden": True})
        ws.set_column(NO_COL, NO_COL, 6)
        ws.set_column(TEXT_COL, HINT_COL, 48)
        ws.set_column(REQ_COL, REQ_COL, 9)
        ws.set_column(ANS_COL, ANS_COL, 16)
        ws.set_column(NOTE_COL, NOTE_COL, 36)
        ws.freeze_panes(FIRST_ROW, 0)
        for i, it in enumerate(rows):
            r = FIRST_ROW + i
            ws.write_string(r, ID_COL, it.code)
            ws.write_number(r, NO_COL, i + 1, wrap)
            ws.write_string(r, TEXT_COL, it.text, wrap)
            ws.write_string(r, HINT_COL, it.hint, wrap)
            ws.write_string(r, REQ_COL, "是" if it.required else "否", wrap)
            if it.value:
                ws.write_string(r, ANS_COL, it.value, wrap if it.locked else free)
            else:
                ws.write_blank(r, ANS_COL, None, fill if it.required else free)
            ws.write_blank(r, NOTE_COL, None, free)
            if it.choices:
                ws.data_validation(r, ANS_COL, r, ANS_COL, {"validate": "list", "source": it.choices[:30],
                                                            "error_type": "warning"})
        last = FIRST_ROW + len(rows)
        ref = f"'{name}'!"
        ans = f"{ref}$F${FIRST_ROW + 1}:$F${last}"
        req = f"{ref}$E${FIRST_ROW + 1}:$E${last}"
        prog.write(n, 0, domain)
        prog.write_number(n, 1, len(rows))
        prog.write_formula(n, 2, f"=COUNTA({ans})", None, 0)
        prog.write_number(n, 3, sum(1 for it in rows if it.required))
        prog.write_formula(n, 4, f'=COUNTIFS({req},"是",{ans},"")', None, sum(1 for it in rows if it.required))

    meta = wb.add_worksheet(META)
    meta.write_row(0, 0, ["类型", kind, "包号", pack, "校验码", items_hash(items[:MAX_ITEMS]), "项目", project_label])
    meta.hide()
    wb.close()
    return buf.getvalue()


@dataclass
class ReadBack:
    kind: str
    pack: str
    items_hash: str
    answers: list[dict]                           # 逐题：code, value（下拉值或原文）, key（认出的下拉值，认不出为空）, note, text_changed, text
    missing: list[str]                            # 客户删掉的条目编号
    added: list[dict]                             # 客户新加的行：sheet, row, code, text, value, note
    duplicate: list[str]


def _cell(r: list[str], i: int) -> str:
    return r[i] if i < len(r) else ""


def read_back(data: bytes, items: list[Item]) -> ReadBack:
    """按隐藏编号导回；items 为导出时的条目（调用方按包号重建）。机密级命中整份拒收。"""
    sheets = read_sheets(data)
    meta = next((rows[0] for name, rows in sheets if name == META and rows), [])
    known = {it.code: it for it in items}
    answers: dict[str, dict] = {}
    added: list[dict] = []
    duplicate: list[str] = []
    for name, rows in sheets:
        if name in (COVER, PROGRESS, META):
            continue
        start = next((i + 1 for i, r in enumerate(rows) if _cell(r, ID_COL) == HEAD[0] and _cell(r, TEXT_COL)), None)
        if start is None:
            continue
        for n, r in enumerate(rows[start:], start=start + 1):
            code, text = _cell(r, ID_COL), _cell(r, TEXT_COL)
            value, note = _cell(r, ANS_COL), _cell(r, NOTE_COL)
            if not any(x for i, x in enumerate(r) if i != NO_COL):
                continue
            it = known.get(code)
            if it is None:
                added.append({"sheet": name, "row": n, "code": code[:32], "text": text[:2000],
                              "value": value[:MAX_VALUE], "note": note[:2000]})
                continue
            if code in answers:
                duplicate.append(code)
                continue
            key = next((c for c in it.choices if value.upper() == c.upper()
                        or value.upper().startswith(f"{c.upper()}：")), "")
            answers[code] = {"code": code, "value": value[:MAX_VALUE], "key": key, "note": note[:2000],
                             "text_changed": bool(text) and text != it.text, "text": text[:2000] if text != it.text else ""}
    pool = [*(f"{a['value']}\n{a['note']}\n{a['text']}" for a in answers.values()),
            *(f"{a['text']}\n{a['value']}\n{a['note']}" for a in added)]
    if guard.check("\n".join(pool)).blocked:
        raise ClientExcelError(422, "回填内容含机密级内容（口令、密钥、IP 规划、个人信息等），整份未收，请客户删除后重交")
    return ReadBack(kind=_cell(meta, 1), pack=_cell(meta, 3), items_hash=_cell(meta, 5),
                    answers=[answers[it.code] for it in items if it.code in answers],
                    missing=[it.code for it in items if it.code not in answers],
                    added=added, duplicate=sorted(set(duplicate)))


# ---------- 条目来源 ----------

def _domain(control: str) -> str:
    parts = [p for p in re.split(r"[.\-]", control or "") if p]
    return parts[1] if len(parts) > 2 else (parts[0] if parts else "其他")


def questionnaire_items(questions: list[dict]) -> list[Item]:
    """调研包题目（survey.question_json 格式）→ 条目；领域取控制项中段，下拉为选项键（含 X 不清楚）。"""
    out: list[Item] = []
    for q in questions:
        opts = q.get("options") or []
        keys = [str(o.get("key", "")) for o in opts if o.get("key")]
        hint = "；".join(f"{o.get('key')}：{o.get('label') or o.get('text') or ''}" for o in opts)
        out.append(Item(code=q["qid"], domain=_domain(q.get("control", "")), text=q.get("text", ""),
                        choices=keys, hint=hint if q.get("kind") == "closed" else "开放题：在“回答”或“备注”列写文字",
                        required=q.get("kind") == "closed"))
    return out


def material_code(name: str) -> str:
    return "M-" + hashlib.sha256(name.encode("utf-8")).hexdigest()[:8].upper()


def materials_items(materials: list[dict]) -> list[Item]:
    """产品配置 inputs.materials → 条目；编号用配置里的 id（M-01），没有时按资料名派生，顺序变了也对得上。"""
    seen: set[str] = set()
    out: list[Item] = []
    for m in materials:
        name = str(m.get("name") or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        out.append(Item(code=str(m.get("id") or material_code(name))[:32], domain=str(m.get("domain") or "资料"), text=name,
                        choices=MATERIAL_CHOICES, hint=f"提供方：{m.get('provider') or '贵方接口人'}",
                        required=bool(m.get("required", True))))
    return out


# ---------- 导出（接口调用） ----------

def export_questionnaire(db: Session, user: User, project: Project, pack_code: str) -> tuple[str, bytes]:
    pack = next((k for k in survey.list_packs(db, project) if k.code == pack_code), None)
    if pack is None:
        raise ClientExcelError(404, "调研包不存在")
    payload = survey.pack_payload(db, project, pack)
    items = questionnaire_items(payload["questions"])
    data = build("questionnaire", pack.code, project.code, items)
    audit.record(db, actor=user.username, action="survey.client_excel", result="ok", project_code=project.code,
                 kind="questionnaire", pack=pack.code, items=len(items), items_hash=items_hash(items))
    return f"{project.code}-{pack.code}-调研问卷.xlsx", data


def export_materials(db: Session, user: User, project: Project) -> tuple[str, bytes]:
    from .d2pack import _product_inputs
    items = materials_items([m for m in _product_inputs(project).get("materials") or [] if isinstance(m, dict)])
    if not items:
        raise ClientExcelError(422, "本项目服务产品没有配置资料清单（产品配置 inputs.materials）")
    data = build("materials", "M", project.code, items)
    audit.record(db, actor=user.username, action="survey.client_excel", result="ok", project_code=project.code,
                 kind="materials", items=len(items), items_hash=items_hash(items))
    return f"{project.code}-资料清单.xlsx", data
