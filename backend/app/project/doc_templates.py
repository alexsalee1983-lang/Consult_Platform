"""六期 A168（#985，平台整体设计总成 v2 第 290 行、54-v4 规则与阈值 › 公司模板）：公司模板审批与客户模板。

公司模板（Word 报告母版）：
- 知识管理员上传新版本并写修订说明，可“试导出”看样张、与当前生效版对比；业务负责人审批后生效
  （批准前旧版继续用；不需要专家认可，负责人 12-08 定）。上传人不能审批自己上传的版本；退回必须写理由。
- 程序锁定区：模板里必须留 {{资质边界}}（页脚）、{{密级}}、{{修订说明}} 三个位置，导出时由程序填写固定内容，
  模板不能改写；缺任何一个即拒收。文件里的文字还要过机密级检测。
- 存储只经 storage.py（知识区 company-templates/），版本清单是同前缀下的 index.json，不新增表、无迁移；
  系统管理员只负责存储与备份，不进审批。
客户模板（项目 交付设置 › 对外格式）：
- 本项目项目经理上传，存项目区 {项目代号}/templates/，项目资料删除时按前缀一并删除；同样做锁定区检查和机密级检测；
  严格保护项目资料不出客户现场，不收客户模板。
新版候选（六期 A209，#1496；调研与数据同步优化方案 6.3，负责人 12-15 同意）：
- 四种来源：依据变了 / 项目里改过 / 复盘沉淀 / 主动上传，都只生成“新版候选”，不直接生效；
  同一改动（文件摘要相同）在多个项目里出现时合并计数，涉及项目多的排前。
- 两级：知识管理员审 → 业务负责人批 → 生效为新版，上一版自动停用；跳过审直接批拒绝。
  版式变更（页面设置、页眉、页脚、样式与生效版不同，或登记时声明）和签级模板另需知识专家认可，没有认可记录拒批。
  复盘沉淀只刷新内容写法，带版式变更拒收。知识管理员主动上传的视为已审，直接等业务负责人批。
- source_ref 只写触发它的条款号或项目数，不含客户原文；审计只记长度、摘要哈希、类别。
导出链（app/project/export.py）：客户模板 → 生效的公司模板 → EXPORT_TEMPLATE → 内置模板。
审计只记版本号、大小、摘要哈希、说明长度，不记文件名和文字。
"""
from __future__ import annotations

import difflib
import hashlib
import io
import json
import zipfile
from typing import Any

from docx import Document
from docx.document import Document as DocxDocument
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..core.permissions import require_manager
from ..models import Project, User
from ..services import guard, storage
from ..core.errors import ServiceError

COMPANY_AREA = "knowledge"
COMPANY_PREFIX = "company-templates/"
INDEX_KEY = COMPANY_PREFIX + "index.json"
CLIENT_DIR = "templates/"
MAX_BYTES = 10 * 1024 * 1024
MAX_UNZIPPED = 20 * MAX_BYTES          # 二轮渗透 R2-03：解压后总大小上限，同 Word 回传
MAX_NOTE = 500

QUAL_MARK, LEVEL_MARK, REVISION_MARK = "{{资质边界}}", "{{密级}}", "{{修订说明}}"
LOCKS = {QUAL_MARK: "资质边界页脚", LEVEL_MARK: "密级标识", REVISION_MARK: "修订说明位"}
QUAL_TEXT = "本文件为差距分析、符合性初判与整改建议，不构成等级保护测评、商用密码应用安全性评估或认证结论。"
PENDING, ACTIVE, REJECTED, SUPERSEDED = "pending", "active", "rejected", "superseded"
STATUS_NAMES = {PENDING: "待业务负责人审批", ACTIVE: "生效中", REJECTED: "已退回", SUPERSEDED: "已被新版替代"}
ORIGINS = {"basis": "依据变了", "project": "项目里改过", "retro": "复盘沉淀", "upload": "主动上传"}
CANDIDATE, REVIEWED = "candidate", "reviewed"
STAGE_NAMES = {CANDIDATE: "候选，待知识管理员审", REVIEWED: "待业务负责人审批", ACTIVE: "生效",
               REJECTED: "已退回", SUPERSEDED: "已停用"}
LAYOUT_PARTS = ("页面设置", "页眉", "页脚", "样式")
MAX_REF = 100


class TemplateError(ServiceError):
    pass


def _require_storage() -> None:
    if not storage.enabled():
        raise TemplateError(503, "对象存储未启用，模板无法保存，请系统管理员检查存储配置")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


# ---- 锁定区检查 ----

def _footer_paragraphs(doc: DocxDocument):
    from .export import _walk
    for s in doc.sections:
        for f in (s.footer, s.first_page_footer, s.even_page_footer):
            if not f.is_linked_to_previous:
                yield from _walk(f)


def open_checked(data: bytes) -> DocxDocument:
    """打开并检查模板：能打开、有页面设置、三个锁定位置齐全、文字无机密级内容。不合格抛 TemplateError(422)。"""
    from .export import _paragraphs_everywhere

    if not data:
        raise TemplateError(422, "请选择模板文件（.docx）")
    if len(data) > MAX_BYTES:
        raise TemplateError(413, f"模板文件超过 {MAX_BYTES // 1024 // 1024} MB")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            unzipped = sum(i.file_size for i in z.infolist())
    except Exception:
        raise TemplateError(422, "模板无法打开，需要 Word（.docx）文件") from None
    if unzipped > MAX_UNZIPPED:
        raise TemplateError(422, "模板解压后过大")
    try:
        doc = Document(io.BytesIO(data))
    except Exception:
        raise TemplateError(422, "模板无法打开，需要 Word（.docx）文件") from None
    if not doc.sections:
        raise TemplateError(422, "模板缺少页面设置（用 Word 另存一次可修复）")
    texts = [p.text for p in _paragraphs_everywhere(doc)]
    footer = "\n".join(p.text for p in _footer_paragraphs(doc))
    whole = "\n".join(texts)
    missing = [name for mark, name in LOCKS.items() if mark not in (footer if mark == QUAL_MARK else whole)]
    if missing:
        raise TemplateError(422, {"summary": "缺少程序锁定区：" + "、".join(missing) + "，拒收",
                                  "missing": missing,
                                  "hint": f"在页脚写 {QUAL_MARK}，在版本页或页眉写 {LEVEL_MARK} 和 {REVISION_MARK}，"
                                          "导出时由平台填写，模板不能改写这三处"})
    g = guard.check(whole)
    if g.blocked:
        raise TemplateError(422, {"summary": g.summary() + "，拒收", "missing": [],
                                  "findings": [{"kind": f.kind, "label": f.label} for f in g.findings]})
    return doc


def lock_marks(data: bytes) -> list[str]:
    """六期 A219：文件里出现了哪些程序锁定区标记（正文、表格、页眉页脚）；打不开或不是 Word 返回空。
    出现任一标记即按公司模板格式认（投料箱误投识别用），只读不校验。"""
    from .export import _paragraphs_everywhere

    try:
        doc = Document(io.BytesIO(data))
    except Exception:
        return []
    text = "\n".join(p.text for p in [*_paragraphs_everywhere(doc), *_footer_paragraphs(doc)])
    return [m for m in LOCKS if m in text]


def lock_values(level: str, revision_note: str) -> dict[str, str]:
    return {QUAL_MARK: QUAL_TEXT, LEVEL_MARK: level, REVISION_MARK: revision_note}


# ---- 公司模板 ----

def _index() -> list[dict[str, Any]]:
    if storage.stat(COMPANY_AREA, INDEX_KEY) is None:
        return []
    return list(json.loads(storage.get(COMPANY_AREA, INDEX_KEY).decode("utf-8")))


TASKS_DEP = "ext:company_templates"   # 六期 A195：索引在对象存储，待办表靠这个名字判断审批卡过期


def _save_index(items: list[dict[str, Any]]) -> None:
    from . import task_store

    storage.put(COMPANY_AREA, INDEX_KEY, json.dumps(items, ensure_ascii=False).encode("utf-8"), "application/json")
    task_store.bump({TASKS_DEP})


def _kind(v: dict[str, Any]) -> str:
    """A214：条目 kind 区分公司 Word 母版（word，A214 之前的条目）与五类文本模板（template_kinds.KINDS）。"""
    return v.get("kind") or "word"


def _stage(v: dict[str, Any]) -> str:
    """A209 之前的条目没有 stage：待审批的都是知识管理员上传的，视为已审。"""
    return v.get("stage") or (REVIEWED if v["status"] == PENDING else v["status"])


def _needs_expert(v: dict[str, Any]) -> bool:
    return bool(v.get("layout_change") or v.get("sign_level"))


def _out(v: dict[str, Any]) -> dict[str, Any]:
    stage = _stage(v)
    status_name = STAGE_NAMES[stage] if v["status"] == PENDING else STATUS_NAMES.get(v["status"], v["status"])
    from .template_kinds import KINDS
    kind = _kind(v)
    return {"origin": "upload", "source_ref": "", "project_count": 0, "layout_change": False, "sign_level": False,
            "expert_by": "", "reviewed_by": "", "clause_change": False, **v, "kind": kind,
            "kind_name": KINDS[kind].name if kind in KINDS else "公司 Word 母版", "stage": stage, "stage_name": STAGE_NAMES[stage],
            "origin_name": ORIGINS.get(v.get("origin", "upload"), ""), "needs_expert": _needs_expert(v),
            "status_name": status_name}


def list_company() -> dict[str, Any]:
    if not storage.enabled():
        return {"storage": False, "versions": [], "active": None}
    items = _index()
    active = next((v["id"] for v in items if v["status"] == ACTIVE and _kind(v) == "word"), None)
    return {"storage": True, "versions": [_out(v) for v in reversed(items)], "active": active}


def approval_tasks() -> list[dict[str, Any]]:
    """#1150 D20：待审批的公司模板版本，给业务负责人出审批卡（上传人不能自批，由调用方按 uploaded_by 滤掉本人）。
    只给版本号，不带修订说明。"""
    if not storage.enabled():
        return []
    return [{"kind": "template_approval", "ref_id": v["id"],
             "title": f"公司模板 {_out(v)['kind_name'] if _kind(v) != 'word' else ''}{v['label']} 待审批",
             "link": "/settings/rules?tab=tpl", "uploaded_at": v.get("uploaded_at"), "uploaded_by": v["uploaded_by"]}
            for v in _index() if v["status"] == PENDING and _stage(v) == REVIEWED
            and (not _needs_expert(v) or v.get("expert_by"))]


def layout_tasks() -> list[dict[str, Any]]:
    """#1586 总成 6.10、附录 A12：知识管理员已审、含版式变更或为签级模板、还没有专家认可的版本，给知识专家出“版式认可”卡，
    直达卡内差异视图。作者（上传人、审核人）不能自审，由调用方滤掉本人。只给版本号，不带修订说明。"""
    if not storage.enabled():
        return []
    return [{"kind": "template_layout", "ref_id": v["id"],
             "title": f"公司模板 {_out(v)['kind_name'] if _kind(v) != 'word' else ''}{v['label']} 版式变更待认可",
             "link": f"/kb/card/layout?ref={v['id']}", "uploaded_at": v.get("uploaded_at"),
             "authors": {v["uploaded_by"], v.get("reviewed_by") or ""} - {""}}
            for v in _index() if v["status"] == PENDING and _stage(v) == REVIEWED and _needs_expert(v)
            and not v.get("expert_by")]


def _find(items: list[dict[str, Any]], vid: int) -> dict[str, Any]:
    v = next((x for x in items if x["id"] == vid), None)
    if v is None:
        raise TemplateError(404, "模板版本不存在")
    return v


def upload_company(db: Session, user: User, data: bytes, note: str) -> dict[str, Any]:
    action = "template.company.upload"
    _require_storage()
    note = (note or "").strip()
    if not note:
        raise TemplateError(422, "请写修订说明（这一版改了什么）")
    if len(note) > MAX_NOTE:
        raise TemplateError(422, f"修订说明不超过 {MAX_NOTE} 字")
    try:
        open_checked(data)
        if guard.check(note).blocked:
            raise TemplateError(422, "修订说明含机密级内容，拒收")
    except TemplateError as e:
        missing = e.detail.get("missing", []) if isinstance(e.detail, dict) else []
        audit.record(db, actor=user.username, action=action, result="blocked", size=len(data), missing=missing)
        db.commit()
        raise
    items = _index()
    now = utcnow()
    vid = max((v["id"] for v in items), default=0) + 1
    n = sum(1 for v in items if _kind(v) == "word" and v["label"].startswith(f"v{now.year}.")) + 1
    v = {"id": vid, "label": f"v{now.year}.{n}", "kind": "word", "status": PENDING, "note": note,
         "size": len(data), "sha": _sha(data), "uploaded_by": user.username, "uploaded_at": now.isoformat(),
         "decided_by": "", "decided_at": None, "reject_reason": "",
         # A209：知识管理员主动上传，视为已审；版式与生效版不同则另需知识专家认可
         "origin": "upload", "stage": REVIEWED, "reviewed_by": user.username, "reviewed_at": now.isoformat(),
         "layout_change": _layout_changed(items, data), "sign_level": False, "source_ref": "", "project_count": 0,
         "expert_by": "", "expert_at": None}
    storage.put(COMPANY_AREA, f"{COMPANY_PREFIX}{vid}.docx", data,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    items.append(v)
    _save_index(items)
    audit.record(db, actor=user.username, action=action, result="allowed", version=vid, size=len(data),
                 sha=v["sha"], note_len=len(note))
    db.commit()
    return _out(v)


def decide(db: Session, user: User, vid: int, approve: bool, reason: str = "") -> dict[str, Any]:
    action = "template.company.approve" if approve else "template.company.reject"
    _require_storage()
    items = _index()
    v = _find(items, vid)
    if v["status"] != PENDING:
        raise TemplateError(409, "该版本已处理")
    if approve and _stage(v) != REVIEWED:
        audit.record(db, actor=user.username, action=action, result="denied", version=vid, reason="not_reviewed")
        db.commit()
        raise TemplateError(409, "这一版还没经知识管理员审，不能直接批")
    if approve and _needs_expert(v) and not v.get("expert_by"):
        audit.record(db, actor=user.username, action=action, result="denied", version=vid, reason="no_expert")
        db.commit()
        raise TemplateError(409, "这一版含版式变更或为签级模板，须先有知识专家认可记录才能批")
    if v["uploaded_by"] == user.username:
        audit.record(db, actor=user.username, action=action, result="denied", version=vid, reason="self")
        db.commit()
        raise TemplateError(403, "上传人不能审批自己上传的模板，请由另一位业务负责人审批")
    reason = (reason or "").strip()
    if not approve and not reason:
        raise TemplateError(422, "退回请写理由")
    if guard.check(reason).blocked:
        raise TemplateError(422, "理由含机密级内容")
    now = utcnow().isoformat()
    if approve:
        for x in items:
            if x["status"] == ACTIVE and _kind(x) == _kind(v):      # A214：同类只停用同类的上一版
                x["status"] = SUPERSEDED
    if approve:
        for x in items:
            if x["status"] == SUPERSEDED and _kind(x) == _kind(v):
                x["stage"] = SUPERSEDED
    v.update(status=ACTIVE if approve else REJECTED, stage=ACTIVE if approve else REJECTED, decided_by=user.username,
             decided_at=now, reject_reason=reason[:MAX_NOTE])
    _save_index(items)
    audit.record(db, actor=user.username, action=action, result="allowed", version=vid, reason_len=len(reason))
    db.commit()
    return _out(v)


def _layout_changed(items: list[dict[str, Any]], data: bytes) -> bool:
    """与生效版比页面设置、页眉、页脚、样式；还没有生效版时不算版式变更（首版）。"""
    base = next((x for x in items if x["status"] == ACTIVE and _kind(x) == "word"), None)
    if base is None:
        return False
    old = _parts(Document(io.BytesIO(company_bytes(base["id"]))))
    new = _parts(Document(io.BytesIO(data)))
    return any(old.get(k) != new.get(k) for k in LAYOUT_PARTS)


def register_candidate(db: Session, actor: str, data: bytes, note: str, origin: str, source_ref: str = "",
                       project_count: int = 0, layout_change: bool = False, sign_level: bool = False
                       ) -> dict[str, Any]:
    """登记新版候选（供依据修订、baseline.propose、项目改动汇集、复盘沉淀与知识管理员调用）。不直接生效。
    同一来源下文件摘要相同的待审候选合并：涉及项目数累加，不重复登记。"""
    action = "template.company.candidate"
    _require_storage()
    note, source_ref = (note or "").strip(), (source_ref or "").strip()
    try:
        if origin not in ORIGINS:
            raise TemplateError(422, "来源只能是：" + "、".join(ORIGINS.values()))
        if not note or len(note) > MAX_NOTE:
            raise TemplateError(422, f"请写修订说明（不超过 {MAX_NOTE} 字）")
        if len(source_ref) > MAX_REF:
            raise TemplateError(422, f"触发依据不超过 {MAX_REF} 字，只写条款号或项目数，不写客户原文")
        if project_count < 0:
            raise TemplateError(422, "涉及项目数不能为负")
        open_checked(data)
        if guard.check(note + "\n" + source_ref).blocked:
            raise TemplateError(422, "修订说明或触发依据含机密级内容，拒收")
        items = _index()
        layout = bool(layout_change) or _layout_changed(items, data)
        if origin == "retro" and layout:
            raise TemplateError(422, "复盘沉淀只刷新内容写法，不改版式；版式变更请走主动上传")
    except TemplateError as e:
        missing = e.detail.get("missing", []) if isinstance(e.detail, dict) else []
        audit.record(db, actor=actor, action=action, result="blocked", origin=origin, size=len(data), missing=missing)
        db.commit()
        raise
    sha = _sha(data)
    # 同一改动按内容指纹（文字与页面设置）认，Word 每次保存的字节不同
    fp = _sha(json.dumps(_parts(Document(io.BytesIO(data))), ensure_ascii=False, sort_keys=True).encode("utf-8"))
    same = next((x for x in items if x["status"] == PENDING and _kind(x) == "word" and x.get("origin") == origin and x.get("fp") == fp), None)
    if same is not None:
        same["project_count"] = int(same.get("project_count") or 0) + project_count
        _save_index(items)
        audit.record(db, actor=actor, action=action, result="merged", version=same["id"], origin=origin, sha=sha,
                     project_count=same["project_count"])
        db.commit()
        return _out(same)
    now = utcnow()
    vid = max((v["id"] for v in items), default=0) + 1
    n = sum(1 for v in items if _kind(v) == "word" and v["label"].startswith(f"v{now.year}.")) + 1
    v = {"id": vid, "label": f"v{now.year}.{n}", "kind": "word", "status": PENDING, "note": note,
         "size": len(data), "sha": sha, "uploaded_by": actor, "uploaded_at": now.isoformat(),
         "decided_by": "", "decided_at": None, "reject_reason": "",
         "fp": fp, "origin": origin, "stage": CANDIDATE, "reviewed_by": "", "reviewed_at": None, "source_ref": source_ref,
         "project_count": project_count, "layout_change": layout, "sign_level": bool(sign_level),
         "expert_by": "", "expert_at": None}
    storage.put(COMPANY_AREA, f"{COMPANY_PREFIX}{vid}.docx", data,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    items.append(v)
    _save_index(items)
    audit.record(db, actor=actor, action=action, result="allowed", version=vid, origin=origin, size=len(data),
                 sha=sha, note_len=len(note), ref_len=len(source_ref), project_count=project_count,
                 layout_change=layout)
    db.commit()
    return _out(v)


def list_candidates() -> list[dict[str, Any]]:
    """待处理的新版候选：涉及项目多的排前，其次新的在前。"""
    if not storage.enabled():
        return []
    rows = [_out(v) for v in _index() if v["status"] == PENDING]
    return sorted(rows, key=lambda v: (-int(v["project_count"] or 0), -v["id"]))


def review(db: Session, user: User, vid: int, approve: bool, reason: str = "") -> dict[str, Any]:
    """知识管理员审：通过 → 待业务负责人批；不通过 → 退回（须写理由）。"""
    action = "template.company.review"
    _require_storage()
    items = _index()
    v = _find(items, vid)
    if v["status"] != PENDING or _stage(v) != CANDIDATE:
        raise TemplateError(409, "该版本不在待审状态")
    reason = (reason or "").strip()
    if not approve and not reason:
        raise TemplateError(422, "退回请写理由")
    if guard.check(reason).blocked:
        raise TemplateError(422, "理由含机密级内容")
    now = utcnow().isoformat()
    if approve:
        v.update(stage=REVIEWED, reviewed_by=user.username, reviewed_at=now)
    else:
        v.update(status=REJECTED, stage=REJECTED, decided_by=user.username, decided_at=now,
                 reject_reason=reason[:MAX_NOTE])
    _save_index(items)
    audit.record(db, actor=user.username, action=action, result="allowed" if approve else "returned", version=vid,
                 reason_len=len(reason))
    db.commit()
    return _out(v)


def expert_ack(db: Session, user: User, vid: int) -> dict[str, Any]:
    """知识专家认可版式变更或签级模板（只对需要的版本记录）。"""
    action = "template.company.expert"
    _require_storage()
    items = _index()
    v = _find(items, vid)
    if v["status"] != PENDING:
        raise TemplateError(409, "该版本已处理")
    if not _needs_expert(v):
        raise TemplateError(409, "这一版没有版式变更，不需要专家认可")
    if _stage(v) != REVIEWED:      # 总成 6.10：前一环（知识管理员审）已过才认可
        raise TemplateError(409, "知识管理员审过后才能认可版式")
    if user.username in {v["uploaded_by"], v.get("reviewed_by")}:
        raise TemplateError(403, "作者不能自审，请由另一位知识专家认可")
    v.update(expert_by=user.username, expert_at=utcnow().isoformat())
    _save_index(items)
    audit.record(db, actor=user.username, action=action, result="allowed", version=vid)
    db.commit()
    return _out(v)


def company_bytes(vid: int) -> bytes:
    _require_storage()
    if _kind(_find(_index(), vid)) != "word":
        raise TemplateError(409, "这是文本模板，没有 Word 母版，不能试导出或对比")
    return storage.get(COMPANY_AREA, f"{COMPANY_PREFIX}{vid}.docx")


def template_version(kind: str) -> int | None:
    """A213：导出模板类别 company-vN → N（只记版本号）；客户模板、内置模板等 → None。"""
    return int(kind[9:]) if kind.startswith("company-v") and kind[9:].isdigit() else None


def active_company() -> tuple[int, bytes] | None:
    """生效中的公司模板（版本号, 文件）；没有或存储未启用时 None。"""
    if not storage.enabled():
        return None
    v = next((x for x in _index() if x["status"] == ACTIVE and _kind(x) == "word"), None)
    if v is None:
        return None
    return v["id"], storage.get(COMPANY_AREA, f"{COMPANY_PREFIX}{v['id']}.docx")


def trial_export(db: Session, user: User, vid: int) -> bytes:
    """试导出：用虚拟样张（BANK-A 差距分析报告）套这一版模板，看版式。"""
    from .export import render_sample

    data = render_sample(Document(io.BytesIO(company_bytes(vid))))
    audit.record(db, actor=user.username, action="template.company.trial", result="allowed", version=vid,
                 size=len(data))
    db.commit()
    return data


def _parts(doc: DocxDocument | None) -> dict[str, str]:
    """各部位的指纹（文字与页面设置），用于版本对比。"""
    if doc is None:
        return {}
    from .export import _walk

    def text(container) -> str:
        return "\n".join(p.text for p in _walk(container))

    s = doc.sections[0]
    return {
        "页面设置": f"{s.page_width}x{s.page_height} {s.top_margin},{s.bottom_margin},{s.left_margin},{s.right_margin}",
        "页眉": "\n".join(text(x.header) for x in doc.sections),
        "页脚": "\n".join(text(x.footer) for x in doc.sections),
        "样式": ",".join(sorted(st.name or "" for st in doc.styles)),
        "封面与正文": text(doc),
    }


MAX_DIFF = 40


def _diff(old: str | None, new: str) -> list[dict[str, str]]:
    """逐处差异（A209）：按行列出删去（-）与新增（+），每部位最多 MAX_DIFF 处。"""
    if old == new:
        return []
    out = [{"op": line[0], "text": line[2:]} for line in difflib.ndiff((old or "").splitlines(), new.splitlines())
           if line[:1] in "+-" and line[2:].strip()]
    return out[:MAX_DIFF]


def compare(vid: int) -> dict[str, Any]:
    """与当前生效版逐部位对比；没有生效版时与内置模板（全部算改动）对比。锁定区只说明“锁定”。"""
    _require_storage()   # 未启用时与试导出、审批同样 503，不抛到 500（#1124 白盒渗透 W-08）
    items = _index()
    v = _find(items, vid)
    if _kind(v) != "word":
        from .template_kinds import compare_text
        return compare_text(items, v)
    new = _parts(Document(io.BytesIO(company_bytes(vid))))
    base = next((x for x in items if x["status"] == ACTIVE and _kind(x) == "word" and x["id"] != vid), None)
    old = _parts(Document(io.BytesIO(company_bytes(base["id"])))) if base else {}
    rows = [{"part": k, "changed": old.get(k) != val, "layout": k in LAYOUT_PARTS, "diff": _diff(old.get(k), val)}
            for k, val in new.items()]
    rows.append({"part": "程序锁定区（资质边界页脚、密级、修订说明位）", "changed": False, "locked": True})
    return {"version": v["label"], "base": base["label"] if base else "内置模板", "rows": rows}


# ---- 客户模板（项目 交付设置 › 对外格式） ----

def _client_keys(p: Project) -> tuple[str, str]:
    return f"{p.code}/{CLIENT_DIR}client-word.docx", f"{p.code}/{CLIENT_DIR}client-word.json"


def client_state(p: Project) -> dict[str, Any]:
    if not storage.enabled():
        return {"storage": False, "template": None, "strict": p.tier == "strict"}
    _, meta_key = _client_keys(p)
    meta = json.loads(storage.get("project", meta_key)) if storage.stat("project", meta_key) else None
    return {"storage": True, "template": meta, "strict": p.tier == "strict"}


def _require_manager(db: Session, user: User, p: Project, action: str) -> None:
    require_manager(db, user, p, "只有本项目的项目经理能维护客户模板", err=TemplateError, action=action, commit=True)


def upload_client(db: Session, user: User, p: Project, data: bytes) -> dict[str, Any]:
    action = "template.client.upload"
    _require_manager(db, user, p, action)
    _require_storage()
    if p.tier == "strict":
        raise TemplateError(409, "严格保护项目资料不出客户现场，不接收客户模板；导出使用公司模板")
    try:
        open_checked(data)
    except TemplateError as e:
        missing = e.detail.get("missing", []) if isinstance(e.detail, dict) else []
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=p.code,
                     size=len(data), missing=missing)
        db.commit()
        raise
    doc_key, meta_key = _client_keys(p)
    meta = {"size": len(data), "sha": _sha(data), "uploaded_by": user.username, "uploaded_at": utcnow().isoformat()}
    storage.put("project", doc_key, data, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    storage.put("project", meta_key, json.dumps(meta, ensure_ascii=False).encode("utf-8"), "application/json")
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, size=len(data),
                 sha=meta["sha"])
    db.commit()
    return client_state(p)


def delete_client(db: Session, user: User, p: Project) -> None:
    action = "template.client.delete"
    _require_manager(db, user, p, action)
    _require_storage()
    for k in _client_keys(p):
        storage.delete("project", k)
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code)
    db.commit()


def client_bytes(p: Project) -> bytes | None:
    if not storage.enabled() or p.tier == "strict":
        return None
    doc_key, _ = _client_keys(p)
    return storage.get("project", doc_key) if storage.stat("project", doc_key) else None
