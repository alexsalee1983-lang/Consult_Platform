"""#1129 投料箱“我投的”：名称、状态（已收 / 已发布 / 退回加一句原因）、被引用次数（口径复用 B80 cite_archive）。"""
import secrets

from sqlalchemy import select

from app.core.db import SessionLocal, utcnow
from app.main import app
from app.models import KbDeidReport, KbItem, KbUpload, KbVersion

from .conftest import create_user, logged_in_client
from .test_kb_feedback import _publish, people  # noqa: F401 - people 是 fixture


def _upload(owner: str, status: str) -> int:
    with SessionLocal() as db:
        up = KbUpload(object_key=f"kb/1129/{secrets.token_hex(6)}", filename="示范.md", sha256="0" * 64,
                      status=status, uploaded_by=owner)
        db.add(up)
        db.flush()
        db.commit()
        return up.id


def test_mine_shows_published_and_reject_reason(people):  # noqa: F811
    owner = create_user(("consultant",))
    pub = _upload(owner[0], "deid_passed")
    x = _publish(people, f"I1129-{secrets.token_hex(4)}")
    with SessionLocal() as db:
        item = db.scalar(select(KbItem).where(KbItem.doc_id == x))
        db.get(KbVersion, item.current_version_id).upload_id = pub
        db.commit()
    waiting = _upload(owner[0], "deid_passed")
    rej = _upload(owner[0], "deid_rejected")
    with SessionLocal() as db:
        db.add(KbDeidReport(upload_id=rej, status="rejected", reviewed_by="admin", reviewed_at=utcnow(),
                            comment="含完整网络拓扑，属机密级。原文已删除，请去掉拓扑后重投。"))
        db.commit()
    rows = {r["id"]: r for r in logged_in_client(app, owner).get("/api/kb/intake").json()}
    assert rows[pub]["published"] is True and rows[pub]["cited"] == 0
    assert rows[waiting]["published"] is False
    assert rows[rej]["published"] is False
    assert rows[rej]["reject_reason"] == "含完整网络拓扑，属机密级。"     # 只取一句
    assert rows[waiting]["reject_reason"] == ""
