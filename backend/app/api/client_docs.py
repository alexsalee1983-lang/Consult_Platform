"""客户意见 Word 批注导入、客户签字凭证（四期 A42）。要求业务角色；只有项目成员能用，非成员一律 404。

POST /api/projects/{code}/deliverables/{dcode}/client-comments   导入客户批注过的 Word（multipart：file），每条批注一张客户意见卡
GET  /api/projects/{code}/sign-proofs                            已登记的签字凭证（只有状态、日期、页数、哈希）
POST /api/projects/{code}/sign-proofs                            登记签字凭证（multipart：file、kind、signed_on、pages），文件不保存
GET  /api/projects/{code}/deliverables/{dcode}/client-acks       D4、D5 客户确认记录（五期 A69）
POST /api/projects/{code}/deliverables/{dcode}/client-acks       登记客户确认（multipart：role、confirmed_on、scope，
                                                                 一般档 source + file，严格保护 card = S-xx）

暂停 / 恢复见 app/api/projects.py；规则见 app/project/client_docs.py。
"""
from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import client_ack
from ..project import client_docs as svc
from ..project import deliverables as dsvc
from ..project import word_return

router = APIRouter(prefix="/api/projects", tags=["client-docs"], dependencies=[Depends(require_business)])


@router.post("/{code}/deliverables/{dcode}/client-comments", status_code=201)
def import_client_comments(code: str, dcode: str, file: UploadFile | None = File(default=None),
                           db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)          # 先判成员（非成员 404），再看文件
    try:
        d = dsvc.require_deliverable(db, p, dcode)
    except dsvc.DeliverableError as e:
        raise HTTPException(e.status, e.detail) from e
    if file is None:
        raise HTTPException(422, "请选择客户批注过的 Word 文件")
    data = file.file.read(word_return.MAX_BYTES + 1)
    try:
        return svc.import_comments(db, user, p, d, data)
    except svc.ClientDocError as e:
        raise HTTPException(e.status, e.detail) from e


@router.get("/{code}/sign-proofs")
def sign_proofs(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return {"proofs": [svc.proof_out(x) for x in svc.list_proofs(db, p)], "kinds": svc.PROOF_KINDS}


@router.post("/{code}/sign-proofs", status_code=201)
def add_sign_proof(code: str, file: UploadFile | None = File(default=None), kind: str = Form(default=""),
                   signed_on: date | None = Form(default=None), pages: int = Form(default=0),
                   db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    if file is None or signed_on is None:
        raise HTTPException(422, "请选择签字页文件并填写签字日期")
    data = file.file.read(svc.PROOF_MAX_BYTES + 1)
    try:
        return svc.proof_out(svc.add_proof(db, user, p, kind, signed_on, pages, file.filename or "", data))
    except svc.ClientDocError as e:
        raise HTTPException(e.status, e.detail) from e


def _deliverable(db: Session, p, dcode: str):
    try:
        return dsvc.require_deliverable(db, p, dcode)
    except dsvc.DeliverableError as e:
        raise HTTPException(e.status, e.detail) from e


@router.get("/{code}/deliverables/{dcode}/client-acks")
def client_acks(code: str, dcode: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return client_ack.state(db, p, _deliverable(db, p, dcode))


@router.post("/{code}/deliverables/{dcode}/client-acks", status_code=201)
def add_client_ack(code: str, dcode: str, file: UploadFile | None = File(default=None), source: str = Form(default=""),
                   role: str = Form(default=""), confirmed_on: date | None = Form(default=None),
                   scope: str = Form(default=""), card: str = Form(default=""),
                   db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)          # 先判成员（非成员 404），再看内容
    d = _deliverable(db, p, dcode)
    if confirmed_on is None:
        raise HTTPException(422, "请填写客户确认日期")
    data = file.file.read(client_ack.MAX_BYTES + 1) if file is not None else b""
    try:
        x = client_ack.add(db, user, p, d, role=role, confirmed_on=confirmed_on, scope=scope, source=source,
                           filename=(file.filename or "") if file is not None else "", data=data, card=card)
    except client_ack.ClientAckError as e:
        raise HTTPException(e.status, e.detail) from e
    return client_ack.out(x)
