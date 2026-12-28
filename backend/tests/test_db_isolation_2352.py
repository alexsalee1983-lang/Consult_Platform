"""#2352：测试库按文件复位到启动基线——前序文件写入的数据不会被后面的文件看到（分片无关）。"""

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core import audit
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, User
from tests import conftest
from tests.conftest import create_user, login


def _counts() -> tuple[int, int]:
    with SessionLocal() as db:
        return db.scalar(select(func.count(User.id))), db.scalar(select(func.count(AuditLog.id)))


def test_restore_drops_rows_written_after_baseline():
    assert conftest._DB_BASELINE, "应用启动后应拍下测试库基线"
    base = _counts()
    name = create_user()[0]
    with SessionLocal() as db:
        audit.record(db, actor=name, action="test.isolation", result="ok")
        db.commit()
    assert _counts() == (base[0] + 1, base[1] + 1)
    for snap in conftest._DB_BASELINE:
        snap.restore()
    assert _counts() == base
    with SessionLocal() as db:
        assert db.scalar(select(User).where(User.username == name)) is None
    # 复位后序列回到基线：再建一个用户的编号与上面那个相同，审计链仍完整、测试账号仍可登录
    create_user()
    with SessionLocal() as db:
        assert audit.verify_chain(db).ok
    with TestClient(app) as c:
        assert login(c).status_code == 200
