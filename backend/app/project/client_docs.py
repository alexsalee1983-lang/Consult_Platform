"""四期 A42：客户意见 Word 批注导入、客户签字凭证只存状态、项目暂停（docs/交付链输入输出方案.md 8.4）。

1. 客户意见 Word 批注导入 import_comments()：客户不登录；顾问把客户批注过的 Word（本平台导出的交付件）传回，
   平台按批注自动拆条，按批注所在的“序号　标题”章（与 word_return 同一切章规则）对到章节，对不上的算全文，
   再走 A26 客户意见回路（confirmations.create_feedback，每条一张确认卡 = 进修订指令队列）。
   全部批注先整批过机密级检测，任何一条命中整批不保存；文件不保存。严格保护拒收（导出件带回现场回填真名，不能传回）。
2. 客户签字凭证 add_proof()：范围确认单、验收单签字页回传只记“已签”状态、签字日期、页数、大小和摘要哈希，
   不存正文和文件；有文字的（PDF / Word）先过 guard，命中拒收；同一文件（同哈希）不重复登记。
   结项核对清单（closeout.checklist）要求至少一份验收单凭证。
3. 项目暂停 pause() / 恢复 resume()：只有项目经理；暂停冻结关口推进与提醒（autoflow 自动发起交付链、自动评审，
   loops 确认卡提醒与升级都跳过暂停中的项目），恢复后照常；终止或提前结项见 closeout.terminate。
审计只记长度、条数、哈希前缀，不记批注、原因原文。
"""
from __future__ import annotations

import hashlib
import io
from datetime import date

from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..core import clock
from ..core import audit
from ..core.permissions import require_manager
from ..models import ClientSignProof, Deliverable, Project, User
from ..services import guard
from . import confirmations, word_return
from ..core.errors import ServiceError

PROOF_KINDS = {"scope": "范围确认单", "acceptance": "验收单", "disposal": "数据处置确认书"}   # 六期 A120 加处置确认书
PROOF_MAX_BYTES = 10 * 1024 * 1024
PROOF_EXT = (".pdf", ".docx", ".jpg", ".jpeg", ".png")
MAX_PAGES = 200
MAX_COMMENTS = 100
SIGN_MARK = "签回:"                     # #1846：验收单、处置确认书导出件文档属性“标识” = 签回:<类型>:<项目代号>
SIGN_NAMES = (("数据处置确认书", "disposal"), ("处置确认书", "disposal"), ("范围确认单", "scope"),
              ("范围确认", "scope"), ("验收单", "acceptance"))


class ClientDocError(ServiceError):
    pass


# ---- 1. 客户意见 Word 批注导入 ----

def comment_sections(doc, seqs: set[int]) -> dict[str, int | None]:
    """批注编号 → 所在章号（批注起点所在段落之前最近的“序号　标题”；第一章之前的算全文 None）。"""
    out: dict[str, int | None] = {}
    current: int | None = None
    body = doc.element.body
    for el in body.iter(qn("w:p"), qn("w:commentRangeStart"), qn("w:commentReference")):
        if el.tag == qn("w:p"):
            m = word_return._SECTION_HEAD.match(Paragraph(el, doc).text.strip())
            if m and int(m.group(1)) in seqs and (current is None or int(m.group(1)) > current):
                current = int(m.group(1))
            continue
        cid = el.get(qn("w:id"))
        if cid is not None and cid not in out:
            out[cid] = current
    return out


def read_comments(data: bytes, d: Deliverable) -> list[tuple[int | None, str]]:
    try:
        doc = word_return._open(data)
    except word_return.WordReturnError as e:
        raise ClientDocError(e.status, e.detail) from e
    seqs = {s.seq for s in d.sections}
    where = comment_sections(doc, seqs)
    items: list[tuple[int | None, str]] = []
    for c in doc.comments:
        text = (c.text or "").strip()
        if text:
            items.append((where.get(str(c.comment_id)), text))
    return items


def import_comments(db: Session, user: User, p: Project, d: Deliverable, data: bytes) -> dict:
    action = "deliverable.client_comments"
    from .evidence import _require_auth
    _require_auth(db, user, p, action, ClientDocError)       # 五期 A79 授权不先行
    if p.tier == "strict":
        raise ClientDocError(422, "严格保护导出件带回现场回填，不能传回平台；客户意见请在现场整理成去标识摘要后逐条录入")
    items = read_comments(data, d)
    if not items:
        raise ClientDocError(422, "文件里没有批注；客户意见请用 Word 的“批注”功能写，或在下面逐条录入")
    if len(items) > MAX_COMMENTS:
        raise ClientDocError(422, f"批注超过 {MAX_COMMENTS} 条，请分批导入")
    too_long = [i for i, (_, t) in enumerate(items, 1) if len(t) > confirmations.MAX_TEXT]
    if too_long:
        raise ClientDocError(422, f"第 {too_long[0]} 条批注超过 {confirmations.MAX_TEXT} 字，请拆短后再导入")
    g = guard.check("\n".join(t for _, t in items))
    if g.blocked:
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=p.code,
                     deliverable=d.code, categories=sorted({f.kind for f in g.findings}), items=len(items))
        db.commit()
        raise ClientDocError(422, {"summary": g.summary() + "，整批未导入，请让客户删改后再传",
                                   "findings": [{"kind": f.kind, "label": f.label} for f in g.findings]})
    ids: list[int] = []
    step = confirmations.MAX_FEEDBACK_ITEMS
    for i in range(0, len(items), step):
        ids += [c.id for c in confirmations.create_feedback(db, user, p, d, items[i:i + step])]
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, deliverable=d.code,
                 items=len(items), sections=len({s for s, _ in items if s is not None}),
                 whole=sum(1 for s, _ in items if s is None), size=len(data),
                 sha256=hashlib.sha256(data).hexdigest()[:16])
    db.commit()
    return {"confirmations": ids, "sections": sorted({s for s, _ in items if s is not None}),
            "whole": sum(1 for s, _ in items if s is None)}


# ---- 2. 客户签字凭证 ----

def proof_out(x: ClientSignProof) -> dict:
    return {"id": x.id, "kind": x.kind, "kind_name": PROOF_KINDS.get(x.kind, x.kind),
            "signed_on": x.signed_on.isoformat(), "pages": x.pages, "size": x.size, "sha256": x.sha256,
            "created_by": x.created_by, "created_at": x.created_at.isoformat() if x.created_at else None}


def list_proofs(db: Session, p: Project) -> list[ClientSignProof]:
    return list(db.scalars(select(ClientSignProof).where(ClientSignProof.project_id == p.id)
                           .order_by(ClientSignProof.id)))


def _proof_text(filename: str, data: bytes) -> tuple[str, int | None]:
    """PDF / Word 取文字（给 guard）和 PDF 页数；图片没有文字。"""
    name = filename.lower()
    if name.endswith((".jpg", ".jpeg", ".png")):
        return "", None
    if name.endswith(".pdf"):
        import pypdf

        try:
            reader = pypdf.PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                raise ClientDocError(422, "PDF 已加密，请提供未加密的签字页")
            n = len(reader.pages)
            if n > MAX_PAGES:
                raise ClientDocError(422, f"签字页超过 {MAX_PAGES} 页")
            return "\n".join((pg.extract_text() or "") for pg in reader.pages), n
        except ClientDocError:
            raise
        except Exception as e:  # noqa: BLE001
            raise ClientDocError(422, "PDF 无法打开（可能已损坏）") from e
    try:
        doc = word_return._open(data)
    except word_return.WordReturnError as e:
        raise ClientDocError(e.status, e.detail) from e
    return "\n".join(par.text for par in doc.paragraphs), None


def sign_mark(kind: str, code: str) -> str:
    return f"{SIGN_MARK}{kind}:{code}"


def read_mark(ident: str) -> tuple[str, str] | None:
    """文档属性“标识”里的签回件隐藏编号 → (类型, 项目代号)；不是签回件编号返回 None。"""
    ident = (ident or "").strip()
    if not ident.startswith(SIGN_MARK):
        return None
    kind, _, code = ident[len(SIGN_MARK):].partition(":")
    return (kind, code) if kind in PROOF_KINDS else None


def kind_from_name(filename: str) -> str:
    """#1846：按文件名认签回件类型（扫描件、照片没有隐藏编号）；认不出返回空。"""
    return next((k for word, k in SIGN_NAMES if word in (filename or "")), "")


def add_proof(db: Session, user: User, p: Project, kind: str, signed_on: date, pages: int,
              filename: str, data: bytes) -> ClientSignProof:
    action = "project.sign_proof"
    from .evidence import _require_auth
    _require_auth(db, user, p, action, ClientDocError)       # 五期 A79 授权不先行
    if p.deleted_at is not None:
        raise ClientDocError(409, "项目资料已删除")
    if kind not in PROOF_KINDS:
        raise ClientDocError(422, "凭证类型只能是范围确认单、验收单或数据处置确认书")
    if kind == "disposal":                                   # 六期 A120：处置清单确认有效后才收客户签收
        from . import disposal
        try:
            disposal.require_confirmed(db, p)
        except disposal.DisposalError as e:
            raise ClientDocError(e.status, e.detail) from e
    if signed_on > clock.today():
        raise ClientDocError(422, "签字日期不能晚于今天")
    if not data:
        raise ClientDocError(422, "请选择签字页文件")
    if len(data) > PROOF_MAX_BYTES:
        raise ClientDocError(413, f"文件超过 {PROOF_MAX_BYTES // 1024 // 1024}MB")
    if not filename.lower().endswith(PROOF_EXT):
        raise ClientDocError(422, "签字页只收 PDF、Word（.docx）或图片（.jpg / .png）")
    text, n = _proof_text(filename, data)
    pages = n or pages
    if not 1 <= pages <= MAX_PAGES:
        raise ClientDocError(422, f"请填写签字页页数（1～{MAX_PAGES}）")
    sha = hashlib.sha256(data).hexdigest()
    if text.strip():
        g = guard.check(text)
        if g.blocked:
            audit.record(db, actor=user.username, action=action, result="blocked", project_code=p.code,
                         kind=kind, categories=sorted({f.kind for f in g.findings}), sha256=sha[:16])
            db.commit()
            raise ClientDocError(422, g.summary() + "，签字页不登记；请只传签字页，不带正文")
    if db.scalar(select(ClientSignProof.id).where(ClientSignProof.project_id == p.id,
                                                  ClientSignProof.sha256 == sha)) is not None:
        raise ClientDocError(409, "这份签字页已经登记过")
    x = ClientSignProof(project_id=p.id, kind=kind, signed_on=signed_on, pages=pages, size=len(data), sha256=sha,
                        created_by=user.username)
    db.add(x)
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, kind=kind,
                 proof_id=x.id, pages=pages, size=len(data), sha256=sha[:16])
    db.commit()
    if kind in ("acceptance", "disposal"):                   # 六期 A120：验收单 + 处置确认书都登记 → 项目归档（归档条件，不是关口，#1503）
        from . import disposal
        disposal.after_proof(db, user, p)
    db.refresh(x)
    return x


def delete_for_project(db: Session, project_id: int) -> int:
    return db.execute(delete(ClientSignProof).where(ClientSignProof.project_id == project_id)).rowcount or 0


# ---- 3. 项目暂停 / 恢复 ----

def _require_manager(db: Session, user: User, p: Project, action: str) -> None:
    require_manager(db, user, p, "只有本项目的项目经理能暂停或恢复项目", err=ClientDocError, action=action, commit=True)


def pause(db: Session, user: User, p: Project, reason: str, today: date | None = None) -> Project:
    action = "project.pause"
    _require_manager(db, user, p, action)
    if p.deleted_at is not None or p.terminated_on is not None or p.accepted_on is not None:
        raise ClientDocError(409, "项目已验收、已终止或资料已删除")
    if p.paused_on is not None:
        raise ClientDocError(409, "项目已经暂停")
    reason = reason.strip()
    if not reason:
        raise ClientDocError(422, "请填写暂停原因")
    if guard.check(reason).blocked:
        raise ClientDocError(422, "原因里有机密级内容，请删改后再提交")
    p.paused_on, p.pause_reason = today or clock.today(), reason
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code,
                 reason_len=len(reason))
    db.commit()
    return p


def resume(db: Session, user: User, p: Project, today: date | None = None) -> Project:
    action = "project.resume"
    _require_manager(db, user, p, action)
    if p.paused_on is None:
        raise ClientDocError(409, "项目没有暂停")
    days = ((today or clock.today()) - p.paused_on).days
    p.paused_on, p.pause_reason = None, ""
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, paused_days=days)
    db.commit()
    return p
