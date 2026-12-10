"""#1152 D39 平台管理：模板文件存储与备份（只读）、备份超时例外卡给系统管理员。"""

from datetime import timedelta

from sqlalchemy import select

from app.core.db import SessionLocal, utcnow
from app.main import app
from app.models import User
from app.project import my_tasks as mt
from app.services import ops

from .conftest import create_user, logged_in_client

H = timedelta(hours=1)


def test_backup_overdue_rule():
    now = utcnow()
    assert ops.backup_overdue(now - 2 * H, now - 100 * H, now) is False          # 2 小时前备份过
    assert ops.backup_overdue(now - 27 * H, now - 100 * H, now) is True          # 超过 26 小时
    assert ops.backup_overdue(None, now - 27 * H, now) is True                   # 平台跑了一天多从没备份
    assert ops.backup_overdue(None, now - 2 * H, now) is False                   # 刚部署，还没到第一次备份
    assert ops.backup_overdue(None, None, now) is False


def _sys_admin() -> User:
    name, *_ = create_user(("sys_admin",))
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == name))
        db.expunge(u)
        return u


def test_backup_card_for_sys_admin_only(monkeypatch):
    t0 = utcnow()
    monkeypatch.setattr(ops, "backup_state", lambda db, **_: {"last_success": t0 - 30 * H, "overdue": True,
                                                                    "keep_days": 30, "stale_hours": 26})
    u = _sys_admin()
    with SessionLocal() as db:
        [c] = [t for t in mt.collect(db, u) if t.kind == "backup_overdue"]
        assert c.group == "exception" and c.link == "/admin/storage" and "备份" in c.title
        lead, *_ = create_user(("project_lead",))
        lu = db.scalar(select(User).where(User.username == lead))
        assert not [t for t in mt.collect(db, lu) if t.kind == "backup_overdue"]
    monkeypatch.setattr(ops, "backup_state", lambda db, **_: {"last_success": t0, "overdue": False,
                                                                    "keep_days": 30, "stale_hours": 26})
    with SessionLocal() as db:                                                   # 备份恢复正常：卡自动消失
        assert not [t for t in mt.collect(db, u) if t.kind == "backup_overdue"]


def test_storage_endpoint_read_only_no_note():
    c = logged_in_client(app, create_user(("sys_admin",)))
    try:
        r = c.get("/api/admin/storage")
        assert r.status_code == 200, r.text
        b = r.json()
        assert set(b) == {"templates", "backup"}
        assert set(b["backup"]) >= {"last_success", "overdue", "keep_days", "stale_hours"}
        assert "storage" in b["templates"] and isinstance(b["templates"]["files"], list)
        for f in b["templates"]["files"]:                                        # 只给存储信息，不给修订说明
            assert "note" not in f and "reject_reason" not in f
    finally:
        c.__exit__(None, None, None)
