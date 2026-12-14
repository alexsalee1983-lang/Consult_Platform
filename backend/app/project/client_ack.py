"""D4、D5 客户确认记录（五期 A69，docs/交付链人机分工与页面.md 第七节 8）。迁移 0071。

轻量关口证据，不加签字流程：D4、D5 签署后，顾问登记客户已确认的证据。
1. 一般档：上传客户确认邮件或会议纪要（PDF、Word、.eml、.txt 或图片），先过机密级检测（命中整份拒收、不保存），
   再经 storage.py 存项目区 `{项目}/client-acks/…`（项目删除时按前缀一并删除）；同一文件不重复登记。
2. 严格保护：资料不出现场，不收文件，只收一张有效的去标识摘要卡编号（S-xx，客户审阅过的）作为确认证据。
3. 都记确认人角色（固定选项，不写姓名）、确认日期（不晚于今天）、确认范围（过 guard，≤200 字）。
4. 冻结点（freeze.reasons，A66）：下游签署前，上游除了客户意见已处理，还须有一条晚于上游最近一次签署的确认记录；
   上游因客户意见重开、重签后，旧记录不再算数；上游还没写过或已整份去掉的不要求。
审计只记交付件编号、来源、角色、长度、大小、哈希前缀，不记范围原文、文件内容和文件名。
"""
from __future__ import annotations

import email
import hashlib
import uuid
from datetime import date, datetime, timezone
from email import policy

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..core import audit
from ..models import ClientAck, Deliverable, Project, SignOff, SummaryCard, User
from ..services import guard, storage
from . import cards, client_docs

AREA = "project"
CODES = ("D4", "D5")
SOURCES = {"email": "客户确认邮件", "minutes": "会议纪要", "card": "去标识摘要卡（严格保护）"}
ROLES = {"sponsor": "项目发起人", "security_head": "安全负责人", "it_head": "信息化负责人",
         "liaison": "项目对接人", "other": "其他客户代表"}
MAX_BYTES = 10 * 1024 * 1024
EXT = (".pdf", ".docx", ".eml", ".txt", ".jpg", ".jpeg", ".png")


class ClientAckError(Exception):
    def __init__(self, status: int, detail: object) -> None:
        super().__init__(str(detail))
        self.status, self.detail = status, detail


def out(x: ClientAck) -> dict:
    return {"id": x.id, "deliverable": x.deliverable_code, "source": x.source, "source_name": SOURCES.get(x.source, x.source),
            "role": x.role, "role_name": ROLES.get(x.role, x.role), "confirmed_on": x.confirmed_on.isoformat(),
            "scope": x.scope, "card": x.card_code, "size": x.size, "sha256": x.sha256, "created_by": x.created_by,
            "created_at": x.created_at.isoformat() if x.created_at else None}


def list_for(db: Session, p: Project, dcode: str) -> list[ClientAck]:
    return list(db.scalars(select(ClientAck).where(ClientAck.project_id == p.id, ClientAck.deliverable_code == dcode)
                           .order_by(ClientAck.id)))


def _aware(t: datetime | None) -> datetime | None:
    return t.replace(tzinfo=timezone.utc) if t is not None and t.tzinfo is None else t


def _last_signed(db: Session, d: Deliverable) -> datetime | None:
    return _aware(db.scalar(select(SignOff.created_at).where(SignOff.deliverable_id == d.id, SignOff.action == "sign")
                            .order_by(SignOff.id.desc()).limit(1)))


def confirmed(db: Session, p: Project, d: Deliverable) -> bool:
    """有一条晚于最近一次签署的客户确认记录（没签过的不算确认）。"""
    since = _last_signed(db, d)
    if since is None:
        return False
    return any((_aware(x.created_at) or since) >= since for x in list_for(db, p, d.code))


def required(db: Session, p: Project, d: Deliverable) -> bool:
    """冻结点要不要这条记录：上游签署后才要求（签署前下游照常起草、提交，A66）；项目经理已确认整份去掉的不要求。"""
    from . import customizations
    return d.code in CODES and d.status == "signed" and d.code not in customizations.dropped(db, p)


def state(db: Session, p: Project, d: Deliverable) -> dict:
    return {"applies": d.code in CODES, "strict": p.tier == "strict", "signed": d.status == "signed",
            "confirmed": d.code in CODES and confirmed(db, p, d),
            "acks": [out(x) for x in list_for(db, p, d.code)], "sources": SOURCES, "roles": ROLES}


def _text(filename: str, data: bytes) -> str:
    """取文字给 guard：邮件取正文与主题，纯文本直接解码，PDF / Word 与签字凭证同一套，图片没有文字。"""
    name = filename.lower()
    if name.endswith(".eml"):
        msg = email.message_from_bytes(data, policy=policy.default)
        parts = [str(msg.get("subject") or "")]
        for part in msg.walk():
            if part.get_content_type() in ("text/plain", "text/html"):
                try:
                    parts.append(part.get_content())
                except (LookupError, ValueError):
                    raise ClientAckError(422, "邮件正文无法解码") from None
        return "\n".join(parts)
    if name.endswith(".txt"):
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            raise ClientAckError(422, "文本文件请用 UTF-8 编码") from None
    try:
        return client_docs._proof_text(filename, data)[0]
    except client_docs.ClientDocError as e:
        raise ClientAckError(e.status, e.detail) from e


def _blocked(db: Session, user: User, p: Project, d: Deliverable, text: str, **extra: object) -> bool:
    g = guard.check(text)
    if g.blocked:
        audit.record(db, actor=user.username, action="project.client_ack", result="blocked", project_code=p.code,
                     deliverable=d.code, categories=sorted({f.kind for f in g.findings}), **extra)
        db.commit()
    return g.blocked


def add(db: Session, user: User, p: Project, d: Deliverable, *, role: str, confirmed_on: date, scope: str,
        source: str = "", filename: str = "", data: bytes = b"", card: str = "") -> ClientAck:
    action = "project.client_ack"
    from .evidence import _require_auth
    _require_auth(db, user, p, action, ClientAckError)       # 五期 A79 授权不先行
    if p.deleted_at is not None:
        raise ClientAckError(409, "项目资料已删除")
    if d.code not in CODES:
        raise ClientAckError(422, "客户确认记录只用于 D4、D5")
    if d.status != "signed":
        raise ClientAckError(409, f"{d.code} 签署后再登记客户确认")
    if role not in ROLES:
        raise ClientAckError(422, "请选择确认人角色（不写姓名）")
    if confirmed_on > date.today():
        raise ClientAckError(422, "确认日期不能晚于今天")
    scope = (scope or "").strip() or "全文"
    if len(scope) > 200:
        raise ClientAckError(422, "确认范围不超过 200 字")
    if _blocked(db, user, p, d, scope, field="scope", length=len(scope)):
        raise ClientAckError(422, "确认范围命中机密级检测，请只写章号或“全文”")

    if p.tier == "strict":
        if data:
            raise ClientAckError(422, "严格保护资料不出现场：不收邮件或纪要原件，只填客户审阅过的去标识摘要卡编号")
        card = (card or "").strip().upper()
        if cards.active_consent(db, p) is None:
            raise ClientAckError(422, "严格保护项目还没有有效的客户书面同意，不能登记")
        sc = db.scalar(select(SummaryCard).where(SummaryCard.project_id == p.id, SummaryCard.code == card,
                                                 SummaryCard.withdrawn.is_(False)))
        if sc is None:
            raise ClientAckError(422, "请填写本项目有效的摘要卡编号（S-xx）")
        x = ClientAck(project_id=p.id, deliverable_code=d.code, source="card", role=role, confirmed_on=confirmed_on,
                      scope=scope, card_code=sc.code, sha256=sc.sha256, created_by=user.username)
    else:
        if source not in ("email", "minutes"):
            raise ClientAckError(422, "来源只能是客户确认邮件或会议纪要")
        if not data:
            raise ClientAckError(422, "请选择客户确认邮件或会议纪要文件")
        if len(data) > MAX_BYTES:
            raise ClientAckError(413, f"文件超过 {MAX_BYTES // 1024 // 1024}MB")
        ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
        if f".{ext}" not in EXT:
            raise ClientAckError(422, "只收 PDF、Word（.docx）、邮件（.eml）、文本（.txt）或图片（.jpg / .png）")
        sha = hashlib.sha256(data).hexdigest()
        text = _text(filename, data)
        if text.strip() and _blocked(db, user, p, d, text, source=source, size=len(data), sha256=sha[:16]):
            raise ClientAckError(422, "文件命中机密级检测，没有保存；请只传确认意见那一页或去掉敏感内容后再传")
        if db.scalar(select(ClientAck.id).where(ClientAck.project_id == p.id, ClientAck.sha256 == sha)) is not None:
            raise ClientAckError(409, "这份确认文件已经登记过")
        if not storage.enabled():
            raise ClientAckError(503, "对象存储未启用，暂时不能上传确认文件")
        key = f"{p.code}/client-acks/{uuid.uuid4().hex}/original.{ext}"
        storage.put(AREA, key, data)
        x = ClientAck(project_id=p.id, deliverable_code=d.code, source=source, role=role, confirmed_on=confirmed_on,
                      scope=scope, object_key=key, size=len(data), sha256=sha, created_by=user.username)
    db.add(x)
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, deliverable=d.code,
                 ack_id=x.id, source=x.source, role=role, scope_length=len(scope), size=x.size, sha256=x.sha256[:16])
    db.commit()
    db.refresh(x)
    return x


def delete_for_project(db: Session, project_id: int) -> int:
    """项目删除时清行；原件在项目区 `{项目}/` 前缀下，由删除流程统一删。"""
    return db.execute(delete(ClientAck).where(ClientAck.project_id == project_id)).rowcount or 0
