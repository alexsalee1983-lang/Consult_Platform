"""六期 A214（#1501；工序作业设计 v2 5.6、design/templates/模板库清单-v1.md）：模板库五类文本模板。

授权与告知书、范围与计划确认单、验收单、数据处置确认书、会议纪要（客户版 / 内部版）原来写死在代码里，
改为“取生效模板 + 变量填充”：
- 每类一个壳：固定的段落槽位（key），每段要么是锁定区（条款、声明、签字栏，项目里不能改），要么是可写段；
  段落里只能用本类变量表里的 {{变量}}。生成文件的表格等结构化内容仍由各生成函数按库内数据写。
- 内置版（BUILTIN）就是原来写死的文本，逐字未改；没有生效模板、存储未启用时回退内置版，保证不断档。
- 模板版本与公司 Word 母版同一份索引（company-templates/index.json，条目 kind 区分），同样走
  “知识管理员维护 → 业务负责人批 → 生效，上一版停用”（doc_templates.decide）；同类只有一个生效版。
- 锁定区：与当前生效版（无则内置版）逐字不同即拒收；授权与告知书、数据处置确认书是对客户的承诺，
  条款改动须登记时声明“条款改动”，照样只有业务负责人批准后才生效，不能绕过；其他类锁定区一律不许改。
- 变量取值校验（客户名、数据保护等级、保存期限、处置方式、资料范围等），越界 422；保存期限读 retention.py。
- “哪些项目在用”：生成时审计记下项目与所用版本号（template.kind.use，0 = 内置版），按审计计数，不存副本；
  只给项目数，不给项目代号（非项目成员看不到项目）。
审计只记类别、版本号、长度与摘要哈希，不记模板文字和变量取值。

六期 A233（#1533）：另三类版式模板——离线记录表、PPT 母版、Word 样式（layout=True）：
- 锁定区一律三段：密级、资质边界页脚、修订说明位（“模板版本：{{模板版本}}”，生成时自动填所用版本号，内置版填“内置版”）；
  缺锁定区或被改拒收，不接受条款改动声明。
- 版式类与生效版（无则内置版）任一段不同即“版式变更”，须知识专家认可后业务负责人才能批（doc_templates.decide）。
- 字体槽位（*font）只收 1～32 字、单行、不含变量。
- 离线记录表接入会后离线确认表导出（onsite_daily.offline_export），PPT 母版接入幻灯导出（export_pptx）；
  Word 样式本单只入模板库（版本、锁定区、专家认可），接入 Word 导出另单。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..models import AuditLog, User
from ..services import guard, storage
from . import doc_templates as dt
from . import retention

USE_ACTION = "template.kind.use"
UPLOAD_ACTION = "template.kind.upload"
WORD = "word"
VAR = re.compile(r"\{\{([^{}]+)\}\}")
MAX_SECTION = 2000
MAX_VALUE = 200

LEGAL_PENDING = "待法务"
NOTICE_POINTS = (
    "平台只接收完成本次咨询所需的资料；口令、密钥、可利用的漏洞细节、完整网络拓扑与 IP 规划、业务数据和个人信息样本不收。",
    "严格保护项目资料不出客户现场，平台只接收客户书面同意后的去标识摘要卡。",
    "资料按约定保留期保存，到期或客户书面要求时删除，并出具删除说明。",
    "咨询输出为差距分析、符合性初判与整改建议，不出具等保测评、密评或认证意见。",
)
SIGN_BOTH = ("甲方（客户）代表：____________　日期：____________",
             "乙方（咨询方）项目经理：____________　日期：____________")

LEVELS = {"standard": "标准保护", "strict": "严格保护"}
DISPOSAL_WAYS = {"delete": "删除", "archive": "按合同归档", "retain": "保留", "onsite": "现场删除"}
AUTO_VERSION = "模板版本"
BUILTIN_LABEL = "内置版"
MAX_FONT = 32
LEVEL_TEXT = "密级：客户与咨询方之间保密，仅限本项目使用"


@dataclass(frozen=True)
class Var:
    name: str
    source: str
    required: bool = True
    example: str = ""                                # #2043：变量表“本项目取值”列的示例（虚拟客户），只作展示


@dataclass(frozen=True)
class Kind:
    key: str
    name: str
    variables: tuple[Var, ...]
    sections: tuple[tuple[str, str, bool], ...]      # (槽位, 内置文本, 是否锁定区)
    clause_change: bool = False                      # 条款改动可经业务负责人批（对客户的承诺）
    outward: bool = True
    note: str = ""
    layout: bool = False                             # A233：版式类，任一段改动都算版式变更，须知识专家认可

    def builtin(self) -> dict[str, str]:
        return {k: t for k, t, _ in self.sections}

    def locked_keys(self) -> tuple[str, ...]:
        return tuple(k for k, _, lk in self.sections if lk)


V_CLIENT = Var("客户名", "项目全景 · 客户代号", example="BANK-A")
V_LEVEL = Var("数据保护等级", "交付设置 · 数据保护等级", example="标准保护")
V_MONTHS = Var("保存期限", "平台保留期（月）", example="6")
V_WAY = Var("处置方式", "数据处置约定", example="删除")
V_SCOPE = Var("资料范围", "产品基线 · 资料清单", example="制度文件")
V_MEETING = Var("会议名", "会议", example="启动会")
V_TIME = Var("时间", "会议", example="2026-11-26 14:00")
V_AUTO = Var(AUTO_VERSION, "平台自动填（所用模板版本）", required=False, example="v2")


def _layout_locked(footer: str) -> tuple[tuple[str, str, bool], ...]:
    """A233 版式类三段锁定区：密级、资质边界页脚、修订说明位。"""
    return (("level", LEVEL_TEXT, True), ("footer", footer, True),
            ("revision", f"{AUTO_VERSION}：{{{{{AUTO_VERSION}}}}}", True))

KINDS: dict[str, Kind] = {k.key: k for k in (
    Kind("notice", "授权与告知书", (V_CLIENT, V_LEVEL, V_MONTHS, V_WAY, V_SCOPE), (
        ("title", f"{{{{客户名}}}} 客户数据授权与告知书（{LEGAL_PENDING}）", False),
        ("legal", f"【{LEGAL_PENDING}】正式模板待法务定稿（issue #767 第 3 项），本稿用现有告知条款，签署前替换。", True),
        *((f"clause{n}", f"{n}. {p}", True) for n, p in enumerate(NOTICE_POINTS, 1)),
        ("sign", "授权人（客户）签字：____________　日期：____________", True),
    ), clause_change=True, note="条款全文锁定；项目里只改 5 个变量；条款改动须业务负责人批准"),
    Kind("scope_confirm", "范围与计划确认单", (V_CLIENT,), (
        ("title", "{{客户名}} 范围与计划确认单", False),
        ("intro", "请您确认：以下建议值由平台按合同要点、立项与产品基线预填，会上逐项勾选“确认 / 改为 / 待定”；"
                  "本项目输出为差距分析、符合性初判与整改建议。", True),
        ("sign", "客户项目负责人签字：____________　日期：____________", True),
    ), note="确认声明与签字栏锁定；A～G 表格按项目数据生成"),
    Kind("acceptance", "验收单", (V_CLIENT,), (
        ("title", "{{客户名}} 项目验收单", False),
        ("intro", "按合同约定的交付件与验收标准逐条列出平台留存的证据；“缺”栏列出尚缺的证据，请双方核对后签字。"
                  "本单只记录交付与验收事实，不构成任何测评或认证意见。", True),
        ("sign_head", "三、签字", True),
        ("sign_a", SIGN_BOTH[0], True),
        ("sign_b", SIGN_BOTH[1], True),
    ), note="声明与签字栏锁定；对照表按合同要点卡生成"),
    Kind("disposal", "数据处置确认书", (V_CLIENT, V_MONTHS, Var("验收日", "保留期 · 验收日", example="2027-03-12"),
                                     Var("到期删除日", "保留期 · 到期删除日", example="2027-09-12")), (
        ("title", "{{客户名}} 数据处置确认书", False),
        ("intro", "依据《客户数据授权与告知书》及合同数据处理条款，列出本项目平台留存的客户资料类别、数量与处置方式，"
                  "请双方核对后签字。本确认书只记录数据处置事实。", True),
        ("retention", "保留期：验收后 {{保存期限}} 个月；验收日 {{验收日}}；到期删除日 {{到期删除日}}。", False),
        ("note", "删除完成后，平台生成删除记录（编号、日期、计数、确认人），甲方需要时由乙方提供；"
                 "备份中的副本在下一轮覆盖周期内清除。法律法规要求保留的工作底稿按合同保密义务继续保护。", True),
        ("sign_a", SIGN_BOTH[0], True),
        ("sign_b", SIGN_BOTH[1], True),
    ), clause_change=True, note="处置说明与签字栏锁定；条款改动须业务负责人批准"),
    Kind("minutes_client", "会议纪要（客户版）", (V_CLIENT, V_MEETING, V_TIME), (
        ("title", "{{客户名}} {{会议名}}纪要", False),
        ("info", "时间：{{时间}}", False),
        ("objection", "如对本纪要有异议，请于收到后 3 个工作日内告知项目组；逾期视为确认。", True),
    ), note="异议期条款锁定；决定、行动项、待定按会议条目生成"),
    Kind("minutes_internal", "会议纪要（内部版）", (V_CLIENT, V_MEETING, V_TIME), (
        ("title", "{{客户名}} {{会议名}}纪要（内部版，不外发）", False),
        ("info", "时间：{{时间}}", False),
        ("level", "密级：内部", True),
    ), outward=False, note="密级固定“内部”、不外发"),
    Kind("offline_form", "离线记录表", (V_CLIENT, V_AUTO), (
        ("title", "{{客户名}} 离线确认表", False),
        *_layout_locked("本表只记录会议待定事项的确认情况，不构成任何测评或认证意见。"),
    ), layout=True, note="封面标题可改；密级、资质边界页脚、修订说明位锁定；版式改动须知识专家认可"),
    Kind("ppt_master", "PPT 母版", (V_AUTO,), (
        ("font", "微软雅黑", False),
        *_layout_locked("本材料为差距分析、符合性初判与整改建议，不构成任何测评或认证意见。"),
    ), layout=True, note="幻灯字体可改；每页页脚加密级、资质边界与模板版本；版式改动须知识专家认可"),
    Kind("word_style", "Word 样式", (V_AUTO,), (
        ("body_font", "宋体", False),
        ("heading_font", "黑体", False),
        *_layout_locked("本文件为差距分析、符合性初判与整改建议，不构成任何测评或认证意见。"),
    ), layout=True, note="正文与标题字体可改；密级、资质边界页脚、修订说明位锁定；版式改动须知识专家认可"),
)}


class KindError(dt.TemplateError):
    pass


def _kind(key: str) -> Kind:
    k = KINDS.get(key)
    if k is None:
        raise KindError(404, "没有这类模板")
    return k


# ---- 变量校验 ----

def _check_value(name: str, value: Any) -> str:
    if name == "数据保护等级":
        if value not in LEVELS.values():
            raise KindError(422, f"数据保护等级只能是：{'、'.join(LEVELS.values())}")
        return str(value)
    if name == "保存期限":
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= retention.MAX_MONTHS:
            raise KindError(422, f"保存期限须为 0～{retention.MAX_MONTHS} 个月")
        return str(value)
    if name == "处置方式":
        if value not in DISPOSAL_WAYS.values():
            raise KindError(422, f"处置方式只能是：{'、'.join(DISPOSAL_WAYS.values())}")
        return str(value)
    text = str(value or "").strip() if isinstance(value, str) else None
    if not text:
        raise KindError(422, f"{name}不能为空")
    limit = 32 if name == "客户名" else MAX_VALUE
    if len(text) > limit:
        raise KindError(422, f"{name}不超过 {limit} 字")
    if guard.check(text).blocked:
        raise KindError(422, f"{name}含机密级内容")
    return text


def check_values(kind: str, values: dict[str, Any]) -> dict[str, str]:
    k = _kind(kind)
    extra = set(values) - {v.name for v in k.variables}
    if extra:
        raise KindError(422, f"{k.name}没有这些变量：{'、'.join(sorted(extra))}")
    out = {}
    for v in k.variables:
        if v.name == AUTO_VERSION:                  # 平台自动填，调用方给了也不用
            continue
        if v.name not in values:
            if v.required:
                raise KindError(422, f"缺少变量：{v.name}")
            continue
        out[v.name] = _check_value(v.name, values[v.name])
    return out


def months(p: Any) -> int:
    """保存期限单一来源：项目登记的保留月数（库默认 6），没有时取 retention.DEFAULT_MONTHS。"""
    m = getattr(p, "retention_months", None)
    return int(m) if m is not None else retention.DEFAULT_MONTHS


# ---- 生效模板与填充 ----

def _kind_of(v: dict[str, Any]) -> str:
    return v.get("kind") or WORD


def _active(kind: str) -> tuple[int, dict[str, str], str] | None:
    if not storage.enabled():
        return None
    v = next((x for x in dt._index() if x["status"] == dt.ACTIVE and _kind_of(x) == kind), None)
    if v is None:
        return None
    body = json.loads(storage.get(dt.COMPANY_AREA, f"{dt.COMPANY_PREFIX}{v['id']}.json").decode("utf-8"))
    return v["id"], dict(body["sections"]), v["label"]


@dataclass
class Rendered:
    kind: str
    version: int | None                     # None = 内置版
    sections: dict[str, str]
    variables: dict[str, str]
    locked: dict[str, str] = field(default_factory=dict)

    def __getitem__(self, key: str) -> str:
        return self.sections[key]


def fill(text: str, values: dict[str, str]) -> str:
    return VAR.sub(lambda m: values.get(m.group(1), m.group(0)), text)


def render(db: Session | None, kind: str, values: dict[str, Any], project_code: str = "",
           actor: str = "") -> Rendered:
    """取生效模板（无则内置版）填变量。给了 project_code 就在审计记下所用版本号（“哪些项目在用”）。"""
    k = _kind(kind)
    vals = check_values(kind, values)
    act = _active(kind)
    version, body = (act[0], act[1]) if act else (None, k.builtin())
    if any(v.name == AUTO_VERSION for v in k.variables):
        vals[AUTO_VERSION] = act[2] if act else BUILTIN_LABEL
    sections = {key: fill(body.get(key, text), vals) for key, text, _ in k.sections}
    r = Rendered(kind, version, sections, vals, {key: sections[key] for key in k.locked_keys()})
    if db is not None and project_code:
        audit.record(db, actor=actor or "system", action=USE_ACTION, result="allowed", project_code=project_code,
                     kind=kind, version=version or 0)
    return r


# ---- 登记新版（知识管理员） ----

def upload(db: Session, user: User, kind: str, sections: dict[str, str], note: str,
           clause_change: bool = False) -> dict[str, Any]:
    """登记某类模板的新版本：槽位齐全、只用本类变量、锁定区与生效版一致（条款改动须声明且仅限承诺类）；
    视为知识管理员已审，等业务负责人批（doc_templates.decide），批准前生效版或内置版照用。"""
    k = _kind(kind)
    dt._require_storage()
    note = (note or "").strip()
    try:
        if not note or len(note) > dt.MAX_NOTE:
            raise KindError(422, f"请写修订说明（不超过 {dt.MAX_NOTE} 字）")
        keys = [key for key, _, _ in k.sections]
        if not isinstance(sections, dict):
            raise KindError(422, {"summary": "段落槽位须与本类一致", "slots": keys})
        missing = [key for key in k.locked_keys() if key not in sections]
        if missing:
            raise KindError(422, {"summary": "缺锁定区，拒收：" + "、".join(missing), "slots": keys,
                                  "missing_locked": missing})
        if set(sections) != set(keys):
            raise KindError(422, {"summary": "段落槽位须与本类一致", "slots": keys})
        if any(not isinstance(t, str) or len(t) > MAX_SECTION for t in sections.values()):
            raise KindError(422, f"每段不超过 {MAX_SECTION} 字")
        allowed = {v.name for v in k.variables}
        unknown = sorted({m for t in sections.values() for m in VAR.findall(t)} - allowed)
        if unknown:
            raise KindError(422, {"summary": "用了本类变量表之外的变量：" + "、".join(unknown), "unknown": unknown})
        for key, t in sections.items():
            if key.endswith("font") and (not t.strip() or len(t) > MAX_FONT or "\n" in t or "{" in t):
                raise KindError(422, f"字体名须为 1～{MAX_FONT} 字的单行文字")
        act = _active(kind)
        base = act[1] if act else k.builtin()
        changed = [key for key in k.locked_keys() if sections[key] != base.get(key)]
        if changed and not (clause_change and k.clause_change):
            raise KindError(422, {"summary": "锁定区被改，拒收" + ("" if k.clause_change else "（本类锁定区不允许改）")
                                  + "；条款改动请声明并由业务负责人批准", "locked": changed})
        if guard.check(note + "\n" + "\n".join(sections.values())).blocked:
            raise KindError(422, "模板文字或修订说明含机密级内容，拒收")
        layout = k.layout and any(sections[key] != base.get(key) for key in keys)
    except dt.TemplateError:
        audit.record(db, actor=user.username, action=UPLOAD_ACTION, result="blocked", kind=kind)
        db.commit()
        raise
    data = json.dumps({"sections": sections}, ensure_ascii=False, sort_keys=True).encode("utf-8")
    items = dt._index()
    now = utcnow()
    vid = max((v["id"] for v in items), default=0) + 1
    n = sum(1 for v in items if _kind_of(v) == kind and v["label"].startswith(f"v{now.year}.")) + 1
    v = {"id": vid, "label": f"v{now.year}.{n}", "kind": kind, "status": dt.PENDING, "note": note,
         "size": len(data), "sha": dt._sha(data), "uploaded_by": user.username, "uploaded_at": now.isoformat(),
         "decided_by": "", "decided_at": None, "reject_reason": "", "origin": "upload", "stage": dt.REVIEWED,
         "reviewed_by": user.username, "reviewed_at": now.isoformat(), "layout_change": layout, "sign_level": False,
         "source_ref": "", "project_count": 0, "expert_by": "", "expert_at": None,
         "clause_change": bool(changed), "locked_changed": changed}
    storage.put(dt.COMPANY_AREA, f"{dt.COMPANY_PREFIX}{vid}.json", data, "application/json")
    items.append(v)
    dt._save_index(items)
    audit.record(db, actor=user.username, action=UPLOAD_ACTION, result="allowed", kind=kind, version=vid,
                 size=len(data), sha=v["sha"], note_len=len(note), clause_change=bool(changed), layout_change=layout)
    db.commit()
    return dt._out(v)


# ---- 哪些项目在用 ----

_WORD_TPL = re.compile(r"^company-v(\d+)$")


def usage(db: Session) -> dict[int, int]:
    """版本号 → 用过它的项目数（读审计里记下的版本号；0 = 内置版不计）。Word 母版读交付件导出审计的模板字段。"""
    seen: dict[int, set[str]] = {}
    rows = db.execute(select(AuditLog.project_code, AuditLog.action, AuditLog.detail)
                      .where(AuditLog.action.in_((USE_ACTION, "deliverable.export")), AuditLog.result == "allowed",
                             AuditLog.project_code != ""))
    for code, action, detail in rows:
        try:
            d = json.loads(detail or "{}")
        except ValueError:
            continue
        if action == USE_ACTION:
            vid = int(d.get("version") or 0)
        else:
            m = _WORD_TPL.match(str(d.get("template") or ""))
            vid = int(m.group(1)) if m else 0
        if vid:
            seen.setdefault(vid, set()).add(code)
    return {vid: len(codes) for vid, codes in seen.items()}


def catalog(db: Session) -> dict[str, Any]:
    """各类模板的变量表、锁定区、生效版本号与内置文本（只读展示）。"""
    items = dt._index() if storage.enabled() else []
    out = []
    for k in KINDS.values():
        active = next((x["id"] for x in items if x["status"] == dt.ACTIVE and _kind_of(x) == k.key), None)
        out.append({"kind": k.key, "name": k.name, "outward": k.outward, "clause_change": k.clause_change,
                    "note": k.note, "active": active, "layout": k.layout,
                    "variables": [{"name": v.name, "source": v.source, "required": v.required, "example": v.example}
                                  for v in k.variables],
                    "locked": list(k.locked_keys()),
                    "sections": [{"key": key, "text": text, "locked": lk} for key, text, lk in k.sections]})
    return {"kinds": out, "word_name": "公司 Word 母版", "usage": usage(db)}


def compare_text(items: list[dict[str, Any]], v: dict[str, Any]) -> dict[str, Any]:
    """文本模板逐段与同类生效版（无则内置版）对比；锁定区标出。"""
    k = _kind(_kind_of(v))
    new = json.loads(storage.get(dt.COMPANY_AREA, f"{dt.COMPANY_PREFIX}{v['id']}.json").decode("utf-8"))["sections"]
    base_v = next((x for x in items if x["status"] == dt.ACTIVE and _kind_of(x) == k.key and x["id"] != v["id"]), None)
    old = (json.loads(storage.get(dt.COMPANY_AREA, f"{dt.COMPANY_PREFIX}{base_v['id']}.json").decode("utf-8"))["sections"]
           if base_v else k.builtin())
    locked = set(k.locked_keys())
    rows = [{"part": key + ("（锁定区）" if key in locked else ""), "changed": old.get(key) != new.get(key),
             "layout": k.layout and old.get(key) != new.get(key), "locked": key in locked and old.get(key) != new.get(key),
             "diff": dt._diff(old.get(key), new.get(key, ""))} for key, _, _ in k.sections]
    return {"version": v["label"], "base": base_v["label"] if base_v else "内置版", "rows": rows}
