"""知识投料：上传 → 解析检查 → 机密级检测 → 原件存知识区 → 后台解析切片。

入口（请求内，同步）：
1. 按文件内容判断类型并解析出文字；加密文件、超限文件直接拒绝。扫描件、图片（四期 A50）入口只核类型，
   文字识别放后台任务 kb.parse，识别出的正文在任务里再过机密级检测和写给 AI 的指令检测，命中则删原件、标失败。
2. 对文件名和全文做机密级检测（guard）；命中则**不存档**，只写审计（命中类别），返回打码的命中摘录。
3. 同一文件（sha256 相同）已上传过则拒绝重复投料。
4. 原件存入对象存储知识区，键为 intake/<随机编号>/original.<扩展名>（不用原文件名，文件名可能含客户信息）。
5. 排后台任务 kb.parse。

后台任务 kb.parse（worker）：重新解析原件、按章节切片，结果 JSON 存到 intake/<编号>/parsed.json，更新记录。
任务可重复执行。投料只是“原料”，进入知识库还要经过去标识、双人审核（后续 PR）。
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import SessionLocal, utcnow
from ..core.permissions import KNOWLEDGE_ADMIN, project_for_member, roles_of
from ..models import AuditLog, KbGap, KbUpload, Project, ProjectMember, User
from ..services import guard, jobs, storage
from . import parse
from ..core.errors import ServiceError

AREA = "knowledge"


class IntakeError(ServiceError, ValueError):
    summary = "投料被拒绝"


@dataclass
class IntakeResult:
    upload: KbUpload | None
    job_id: int
    golden_note: str = ""       # #1224 K1：勾了黄金样例时 hint_check 的核对结论（核不到降为写法参考）
    template: dict | None = None    # 六期 A219：识别为公司模板、已转新版候选时为候选条目（此时 upload 为空）


# 六期 A219（总成 v3.2 附录 B #8）：投料箱误投模板——带程序锁定区标记的 Word 按公司模板认，转新版候选；
# 客户来源（平台项目或平台外客户代号）的模板拒收，不进公司库。只看 Word，平台内部生成的 Markdown 不受影响。
# 只认“文档模板”式文件名：裸“模板”太宽（“值班交接写法模板”“检查表模板”是写法资料，照常进知识投料）
_TEMPLATE_NAME = re.compile(r"母版|版式|(报告|文档|交付件|word|文件)模板|template", re.I)
CLIENT_TEMPLATE_REJECT = "客户模板已拒收，请到交付设置 › 客户定制（客户模板只用于该客户项目导出，不进公司库）"   # 总成 6.4 v3.5
# 总成 5.11 第 7 条：识别来源项目为严格保护时直接拒收，写一句原因
STRICT_REJECT = "严格保护项目资料不出现场，不收投料"
NON_ADMIN_REJECT = "已拒收：识别为公司模板，模板请交知识管理员登记（规则与阈值 › 公司模板）"
TEMPLATE_NOTE = "投料箱识别为公司模板，转为新版候选（来源未声明，审核时请确认是公司模板）"


def _route_template(db: Session, user: User, filename: str, data: bytes, kind: str, project: str) -> dict | None:
    """是模板就分流：客户来源拒收（IntakeError 422），公司模板格式登记为新版候选并返回候选；不是模板返回 None。"""
    if kind != "docx":
        return None
    from ..project import doc_templates

    marks = doc_templates.lock_marks(data)
    if not marks and not (project and _TEMPLATE_NAME.search(filename)):
        return None
    if project:
        audit.record(db, actor=user.username, action="kb.intake", result="blocked", reason="client_template",
                     project_code=project, ext=_ext(filename), size=len(data), marks=len(marks))
        db.commit()
        raise IntakeError(422, CLIENT_TEMPLATE_REJECT)
    # 统筹初审 #1575：登记公司模板候选与原入口一致只给知识管理员，其他角色投了模板拒收
    if KNOWLEDGE_ADMIN not in roles_of(db, user.id):
        audit.record(db, actor=user.username, action="kb.intake", result="blocked", reason="template_not_admin",
                     ext=_ext(filename), size=len(data), marks=len(marks))
        db.commit()
        raise IntakeError(422, NON_ADMIN_REJECT)
    try:
        cand = doc_templates.register_candidate(db, user.username, data, TEMPLATE_NOTE, "upload")
    except doc_templates.TemplateError as e:
        detail = e.detail.get("summary", "") if isinstance(e.detail, dict) else str(e.detail)
        audit.record(db, actor=user.username, action="kb.intake", result="blocked", reason="template_invalid",
                     ext=_ext(filename), size=len(data), marks=len(marks))
        db.commit()
        raise IntakeError(e.status, f"识别为公司模板，但{detail}") from e
    audit.record(db, actor=user.username, action="kb.intake", result="routed", reason="template",
                 template_candidate=cand["id"], ext=_ext(filename), size=len(data))
    db.commit()
    return cand


# #1224 K1：投标方案入库只留方法结构——报价、商务价格和招标原文整节不收
_BID_FILE = re.compile(r"投标|应答|响应文件")
_BID_DROP = re.compile(r"报价|价格|费用|商务|招标(?:文件|公告|原文)|采购(?:文件|需求原文)")


def bid_method_only(filename: str, sections: list[parse.Section]) -> tuple[list[parse.Section], int]:
    """投标方案只留方法结构：标题路径命中报价 / 招标原文的整节去掉；非投标文件原样返回。"""
    if not _BID_FILE.search(filename):
        return sections, 0
    kept = [s for s in sections if not _BID_DROP.search(s.heading)]
    return kept, len(sections) - len(kept)


def _ext(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


EXTERNAL_PREFIX = "外:"                               # 平台外项目：source_project 记 外:<客户代号>
CLIENT_CODE = re.compile(r"[A-Z0-9][A-Z0-9-]{0,23}")
WANTED_NEEDS = ("方法", "实践", "样例")               # 投料能补的缺口；法规标准走自动采集，不在投料箱求
WANTED_MAX = 3


def wanted_gap(db: Session, gap_id: int) -> KbGap | None:
    g = db.get(KbGap, gap_id)
    return g if g is not None and g.status == "open" and g.need in WANTED_NEEDS else None


def wanted(db: Session) -> list[dict]:
    """“现在最缺”：仍开着、投料能补的缺口按统一紧迫度取前 3（B70 对账缺口，gap_loop 落表）；只给缺口键，不含项目信息。"""
    rows = db.scalars(select(KbGap).where(KbGap.status == "open", KbGap.need.in_(WANTED_NEEDS))
                      .order_by(KbGap.score.desc(), KbGap.demand.desc(), KbGap.id).limit(WANTED_MAX))
    return [{"id": g.id, "label": gap_label(g.gap_key), "key": gap_internal(g.gap_key), "need": g.need,
             "demand": g.demand, **gap_place(g.gap_key, g.need, g.demand)} for g in rows]


def gap_place(key: str, need: str, demand: int) -> dict[str, str]:
    """#2620（演示“现在最缺”第二行 域 · 层 · 影响）：槽位的控制域名、知识层、影响（第 N 章 · M 个项目）。
    影响只给章号与项目数，不出项目编号（投料箱对全体业务用户可见，红线 6）。"""
    from ..products import config
    from . import ontology

    parts = key.split(":", 2)
    slot: dict = {}
    if key.startswith("slot:") and len(parts) == 3 and (prod := config.catalog().products.get(parts[1])):
        slot = next((dict(x) for st in prod.chain for x in st.slots if str(x.get("id", "")) == parts[2]), {})
    onto = ontology.load()
    c = onto.controls.get(".".join(str(slot.get("checkpoint", "")).upper().split(".")[:3]))
    dom = next((d.name for d in onto.domains if c is not None and d.key == c.domain_key), "")
    ch = re.search(r"\.ch(\d+)$", str(slot.get("chapter", "")))
    impact = " · ".join(x for x in ((f"第 {ch.group(1)} 章" if ch else ""), (f"{demand} 个项目" if demand else "")) if x)
    return {"domain": dom, "layer": str(slot.get("layer") or need), "impact": impact}


CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"


def gap_internal(key: str) -> str:
    """内部键（只放悬停提示）：产品.槽位编号。"""
    parts = key.split(":", 2)
    return f"{parts[1]}.{parts[2]}" if key.startswith("slot:") and len(parts) == 3 else key


def gap_label(key: str) -> str:
    """#906：顾问看得懂的名称——产品 · 交付链第几步 步骤名 第 N 章（N 取槽位 chapter 的 chN）；不出内部编号。"""
    parts = key.split(":", 2)
    if not (key.startswith("slot:") and len(parts) == 3):
        return key
    from ..products import config

    prod = config.catalog().products.get(parts[1])
    for step in prod.chain if prod else ():
        for s in step.slots:
            if str(s.get("id", "")) == parts[2]:
                num = CIRCLED[step.number - 1] + " " if 1 <= step.number <= len(CIRCLED) else ""
                ch = re.search(r"\.ch(\d+)$", str(s.get("chapter", "")))
                return f"{parts[1]} · {num}{step.name}" + (f" 第 {ch.group(1)} 章" if ch else "")
    return f"{parts[1]} · 未登记章节"


def clean_filename(name: str) -> str:
    """只保留文件名本身（去掉路径），限制长度，去掉控制字符。"""
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if ch.isprintable()).strip()
    return name[-200:] or "未命名"


def _strict_member(db: Session, code: str, user: User) -> bool:
    """客户代号是当前用户所在的严格保护项目（未删除）。"""
    return db.scalar(select(Project.id).join(ProjectMember, ProjectMember.project_id == Project.id)
                     .where(Project.code == code, ProjectMember.user_id == user.id, Project.tier == "strict",
                            Project.deleted_at.is_(None))) is not None


def routed(user: User) -> list[dict]:
    """#1869 AC-kfeed-08：投料人误投、已转公司模板候选的去向行（只给本人；不回显文件名与原文）。"""
    from ..project import doc_templates

    if not storage.enabled():
        return []
    rows = [v for v in doc_templates._index() if v.get("note") == TEMPLATE_NOTE and v.get("uploaded_by") == user.username]
    return [{"template_candidate": v["id"], "label": v["label"], "uploaded_at": v.get("uploaded_at"),
             "status": "已转模板候选 → 公司模板", "stage_name": doc_templates._out(v)["status_name"],
             "link": "/settings/rules?tab=ver"} for v in sorted(rows, key=lambda x: -x["id"])]


def submit(db: Session, user: User, filename: str, data: bytes, content_type: str = "",
           project: str = "", *, client: str = "", gap: int = 0, golden: bool = False) -> IntakeResult:
    """project：来源项目代号（选填，二期 P16），只能是自己所在的项目，否则同项目不存在一样 404。
    六期 A96 投料箱极简：client 为平台外项目的客户代号（只收代号，不收名称），记为 外:<代号>，与平台项目代号不会撞；
    gap 为“现在最缺”点“补这个”的缺口编号，须是仍开着、可投料补的缺口，否则 404；只进审计计数，挂到哪由平台核对。
    golden：投料人勾“我觉得可以推荐为黄金样例”（#922，决定 10），只作参考，不改审核流程；
    #1224 K1：勾了就用 golden_nominate.hint_check 核签章页与终版标记，核不到降为写法参考（不记为黄金样例推荐）。"""
    filename = clean_filename(filename)
    project, client = project.strip(), client.strip().upper()
    if project and client:
        raise IntakeError(422, "平台上的项目不用投，结项时平台自动带走；平台外项目只填客户代号")
    if client and not CLIENT_CODE.fullmatch(client):
        raise IntakeError(422, "客户代号只填字母、数字和短横线（如 MFG-C），不要填客户名称")
    # 二轮渗透 R2-02 / #1869 AC-kfeed-06：严格保护资料不出客户现场（红线 5），投料箱不收来源是严格保护项目的文件，
    # 不存、不解析。投料箱只问客户代号，代号是自己所在的严格保护项目也拒收；不是成员的照平台外项目收，不暴露项目（红线 6）
    if (project and project_for_member(db, project, user).tier == "strict") or (client and _strict_member(db, client, user)):
        audit.record(db, actor=user.username, action="kb.intake", result="blocked", project_code=project or client,
                     reason="strict_tier", ext=_ext(filename), size=len(data))
        db.commit()
        raise IntakeError(422, STRICT_REJECT)
    if client:
        project = EXTERNAL_PREFIX + client
    if gap and wanted_gap(db, gap) is None:
        raise IntakeError(404, "这个缺口已补上或不存在")
    needs_ocr = False
    try:
        doc = parse.parse(filename, data, allow_ocr=False)
    except parse.NeedsOcr:
        needs_ocr, doc = True, parse.ParsedDoc(parse.detect_kind(filename, data))
    except parse.ParseError as e:
        audit.record(db, actor=user.username, action="kb.intake", result="blocked", reason="unsupported",
                     ext=_ext(filename), size=len(data))
        raise IntakeError(422, str(e)) from e

    result = guard.check(filename + "\n" + doc.full_text())
    if result.blocked:
        kinds = sorted({f.kind for f in result.findings})
        audit.record(db, actor=user.username, action="kb.intake", result="blocked", reason="guard",
                     categories=kinds, ext=_ext(filename), size=len(data))
        raise IntakeError(422, {"blocked": True, "summary": result.summary() + "，文件没有保存",
                                "findings": [{"kind": f.kind, "label": f.label, "excerpt": f.excerpt}
                                             for f in result.findings[:10]]})

    from . import poison                    # 四期 B42：限流、写给 AI 的指令整份退回

    try:
        poison.check_intake(db, user, filename, doc.full_text())
    except poison.PoisonError as e:
        raise IntakeError(e.status, str(e)) from e

    if not storage.enabled():
        raise IntakeError(503, "对象存储未启用，暂时不能投料")
    tpl = _route_template(db, user, filename, data, doc.kind, project)
    if tpl is not None:
        return IntakeResult(None, 0, template=tpl)
    sha = hashlib.sha256(data).hexdigest()
    dup = db.scalar(select(KbUpload).where(KbUpload.sha256 == sha))
    if dup is not None:
        raise IntakeError(409, f"这个文件已经投料过（投料编号 {dup.id}）")

    golden_kind, golden_note = "", ""
    if golden:
        from .golden_nominate import hint_check

        golden_kind, golden_note = hint_check(doc.full_text())
        golden = golden_kind == "golden"

    key = f"intake/{uuid.uuid4().hex}/original.{_ext(filename)}"
    storage.put(AREA, key, data, content_type or "application/octet-stream")
    up = KbUpload(object_key=key, filename=filename, content_type=content_type[:128], size=len(data), sha256=sha,
                  status="received", kind=doc.kind, uploaded_by=user.username, source_project=project,
                  golden_hint=golden)
    db.add(up)
    db.commit()
    job_id = jobs.enqueue(db, "kb.parse", {"upload_id": up.id}, created_by=user.username, max_attempts=3)
    up.job_id = job_id
    db.commit()
    if gap:                                            # #1234 K2 ③a：缺口卡据此看投料处理到哪、对账为何仍不可用
        from . import gap_plan
        gap_plan.note_intake(db, gap, up.id)
    audit.record(db, actor=user.username, action="kb.intake", result="allowed", project_code=project,
                 upload_id=up.id, **({"gap_id": gap} if gap else {}), **({"golden": golden_kind, "golden_note": golden_note} if golden_kind else {}), ext=_ext(filename),
                 size=len(data), sha256=sha[:16], job_id=job_id, hidden=doc.hidden, ocr=needs_ocr)
    return IntakeResult(up, job_id, golden_note)


def golden_notes(db: Session, upload_ids: list[int]) -> dict[int, str]:
    """#1293 “我投的”状态：投料时勾黄金样例的核对结论（取自 kb.intake 审计，只有程序生成的一句话，不含正文）。"""
    want = set(upload_ids)
    if not want:
        return {}
    out: dict[int, str] = {}
    for d in db.scalars(select(AuditLog.detail).where(AuditLog.action == "kb.intake", AuditLog.result == "allowed",
                                                      AuditLog.detail.contains('"golden"'))):
        try:
            x = json.loads(d or "{}")
        except ValueError:
            continue
        uid = x.get("upload_id")
        if uid in want and x.get("golden"):
            out[uid] = x.get("golden_note") or _GOLDEN_FALLBACK.get(x["golden"], "")
    return out


_GOLDEN_FALLBACK = {"golden": "已核到签章页与终版标记", "writing_ref": "核不到签章页或终版标记，降为写法参考"}


def parsed_result(up: KbUpload) -> dict | None:
    if not up.parsed_key:
        return None
    return json.loads(storage.get(AREA, up.parsed_key))


@jobs.handler("kb.parse")
def _parse_job(payload: dict, ctx: jobs.JobContext) -> None:
    with SessionLocal() as db:
        up = db.get(KbUpload, int(payload["upload_id"]))
        if up is None:
            return                      # 投料已删除（去标识确认后清理），任务无事可做
        data = storage.get(AREA, up.object_key)
        try:
            doc = parse.parse(up.filename, data)
        except parse.ParseError as e:
            up.status, up.error = "failed", str(e)[:200]
            db.commit()
            raise jobs.JobError(str(e), retry=False) from e
        if doc.ocr and not _ocr_screen(db, up, doc):
            raise jobs.JobError("文字识别出的正文未通过检测", retry=False)
        doc.sections, bid_dropped = bid_method_only(up.filename, doc.sections)
        chunks = parse.chunk(doc.sections)
        body = doc.to_json()
        if bid_dropped:
            body["bid_dropped"] = bid_dropped      # 只记节数，不记内容
        body["chunks"] = [{"heading": c.heading, "text": c.text} for c in chunks]
        key = up.object_key.rsplit("/", 1)[0] + "/parsed.json"
        storage.put(AREA, key, json.dumps(body, ensure_ascii=False).encode(), "application/json")
        up.parsed_key, up.status, up.error = key, "parsed", ""
        up.page_count, up.section_count, up.chunk_count, up.char_count = (
            doc.pages, len(doc.sections), len(chunks), doc.chars)
        up.parsed_at = utcnow()
        db.commit()
        # 接着自动去标识（规则 + 脱敏检查），结果待知识管理员确认
        jobs.enqueue(db, "kb.deid", {"upload_id": up.id}, created_by=up.uploaded_by, max_attempts=2)


def _ocr_screen(db: Session, up: KbUpload, doc: parse.ParsedDoc) -> bool:
    """文字识别件（A50）：识别出的正文补过机密级检测和写给 AI 的指令检测；审计只记页数、字数、置信度和命中类别。"""
    text = up.filename + "\n" + doc.full_text()
    stats = {"pages": doc.pages, "chars": doc.chars, "ocr_confidence": doc.ocr_confidence}
    hit = guard.check(text)
    kinds = sorted({f.kind for f in hit.findings}) if hit.blocked else sorted({h.kind for h in guard.instructions(text)})
    if not kinds:
        audit.record(db, actor=up.uploaded_by, action="kb.ocr", result="allowed", upload_id=up.id, **stats)
        return True
    reason = "guard" if hit.blocked else "instruction"
    storage.delete(AREA, up.object_key)
    up.status, up.error = "failed", ("文字识别出的正文命中机密级检测，原件已删除" if hit.blocked
                                     else "文字识别出的正文含写给 AI 的指令，原件已删除")
    db.commit()
    audit.record(db, actor=up.uploaded_by, action="kb.ocr", result="blocked", reason=reason, categories=kinds,
                 upload_id=up.id, **stats)
    return False


def withdraw(db: Session, up: KbUpload, actor: str, reason: str = "uploader") -> None:
    """#906 撤回投料（冒烟测试收尾、上传人撤回）：删原件、解析结果、去标识结果和报告，再删记录。
    已起草条目草稿的不能撤回（409，草稿在知识条目里处理）。审计只记编号、状态和删除对象数。"""
    from ..models import KbDeidReport, KbVersion

    if db.scalar(select(KbVersion.id).where(KbVersion.upload_id == up.id).limit(1)):
        raise IntakeError(409, "这份投料已自动起草条目草稿，不能撤回；请在知识条目草稿里处理")
    reports = list(db.scalars(select(KbDeidReport).where(KbDeidReport.upload_id == up.id)))
    keys = [k for k in [up.object_key, up.parsed_key, *(r.deid_key for r in reports)] if k]
    for k in keys:
        storage.delete(AREA, k)
    uid, status = up.id, up.status
    for r in reports:
        db.delete(r)
    db.flush()
    db.delete(up)
    db.commit()
    audit.record(db, actor=actor, action="kb.intake_withdraw", result="allowed", upload_id=uid, status=status,
                 deleted_objects=len(keys), reason=reason)


def purge(db: Session, filename: str, uploader: str, actor: str, dry_run: bool = False) -> tuple[list[int], list[int]]:
    """#906 运维一次性清理（试用机冒烟残留）：按文件名 + 上传人逐份撤回；返回（已清理, 已起草跳过）。"""
    rows = list(db.scalars(select(KbUpload).where(KbUpload.filename == filename, KbUpload.uploaded_by == uploader)
                           .order_by(KbUpload.id)))
    done, kept = [], []
    for up in rows:
        if dry_run:
            from ..models import KbVersion

            drafted = db.scalar(select(KbVersion.id).where(KbVersion.upload_id == up.id).limit(1))
            (kept if drafted else done).append(up.id)
            continue
        try:
            uid = up.id
            withdraw(db, up, actor, reason="purge")
            done.append(uid)
        except IntakeError:
            db.rollback()
            kept.append(up.id)
    return done, kept

