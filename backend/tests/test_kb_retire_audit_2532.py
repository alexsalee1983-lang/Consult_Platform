"""#2532（#2524 ④ 后续）：知识区分库下 retire 的审计必须写到主库；审计写不进就不下线（不留“已下线、缺审计”）。
另给 kb-retire 命令行（按条目号或 import_key 前缀下线）与 --audit-only 补记缺失审计。只用虚拟数据。"""
import json
import secrets
from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cli import main as cli_main
from app.core import audit
from app.core.db import KB_SPLIT, SessionLocal, engine, kb_engine
from app.kb import review as rv
from app.models import AuditLog, KbItem, KbVersion, User

from .conftest import create_user


def _item(key: str = "") -> str:
    with SessionLocal() as db:
        item = KbItem(doc_id=f"KB-RT-{secrets.token_hex(4)}", layer="L4", domain="OPS", product="SOC",
                      doc_type="SRC", stage="通用", import_key=key or None)
        db.add(item)
        db.flush()
        v = KbVersion(item_id=item.id, version=1, status="published", title="日志留存（虚拟）",
                      body="## 要求\n\n日志留存不少于六个月。", source_type="public", published_at=datetime.now(UTC))
        db.add(v)
        db.flush()
        item.current_version_id = v.id
        db.commit()
        return item.doc_id


def _retired(doc: str) -> bool:
    with SessionLocal() as db:
        return db.scalar(select(KbItem.retired).where(KbItem.doc_id == doc))


def _logs(doc: str) -> list[dict]:
    with Session(engine) as db:      # 只连主库：审计必须在主库
        rows = db.scalars(select(AuditLog).where(AuditLog.action == "kb.retire")).all()
    return [d for d in (json.loads(r.detail) | {"actor": r.actor} for r in rows) if d.get("doc_id") == doc]


def _admin() -> str:
    return create_user(("knowledge_admin",))[0]


def test_retire_audit_goes_to_main_db() -> None:
    doc, admin = _item(), _admin()
    with SessionLocal() as db:
        rv.retire(db, db.scalar(select(User).where(User.username == admin)),
                  db.scalar(select(KbItem).where(KbItem.doc_id == doc)), "#2532 去重")
    assert _retired(doc)
    assert [(d["actor"], d["reason"]) for d in _logs(doc)] == [(admin, "#2532 去重")]


def test_retire_not_committed_when_audit_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    doc, admin = _item(), _admin()

    def boom(db: Session, **_: object) -> None:
        db.rollback()
        raise RuntimeError("audit down")

    monkeypatch.setattr(audit, "record", boom)
    with SessionLocal() as db:
        with pytest.raises(RuntimeError):
            rv.retire(db, db.scalar(select(User).where(User.username == admin)),
                      db.scalar(select(KbItem).where(KbItem.doc_id == doc)), "审计失败")
    assert not _retired(doc)


@pytest.mark.skipif(not KB_SPLIT, reason="只在知识区分库模式下有意义（TEST_KB_SPLIT=1 / TEST_KB_DATABASE_URL）")
def test_kb_only_session_retire_fails_loudly_and_keeps_item() -> None:
    """复现 K：脚本只连知识区库开会话调 retire，主库表 audit_logs 不在该库 → 报错且条目不下线。"""
    doc, admin = _item(), _admin()
    with SessionLocal() as main:
        user = main.scalar(select(User).where(User.username == admin))
        main.expunge(user)
    with Session(kb_engine) as db:
        with pytest.raises(Exception):  # noqa: B017  主库表不存在，数据库驱动报错
            rv.retire(db, user, db.scalar(select(KbItem).where(KbItem.doc_id == doc)), "只连知识区")
    assert not _retired(doc) and _logs(doc) == []


def test_cli_kb_retire_by_import_key_prefix(capsys: pytest.CaptureFixture) -> None:
    pre = f"src-{secrets.token_hex(4)}"
    docs, admin = [_item(f"{pre}-{i}") for i in range(2)], _admin()
    keep = _item(f"src-{secrets.token_hex(4)}-0")
    assert cli_main(["kb-retire", "--import-key-prefix", pre, "--by", admin, "--reason", "去重", "--dry-run"]) == 0
    assert "将下线 2 条" in capsys.readouterr().out and not any(_retired(d) for d in docs)
    assert cli_main(["kb-retire", "--import-key-prefix", pre, "--by", admin, "--reason", "去重"]) == 0
    assert "下线 2 条" in capsys.readouterr().out
    assert all(_retired(d) and len(_logs(d)) == 1 for d in docs) and not _retired(keep)
    assert cli_main(["kb-retire", "--import-key-prefix", pre, "--by", admin, "--reason", "去重"]) == 0
    assert "已下线跳过 2 条" in capsys.readouterr().out
    assert all(len(_logs(d)) == 1 for d in docs)


def test_cli_audit_only_backfills_missing_once(capsys: pytest.CaptureFixture) -> None:
    doc, has, live, admin = _item(), _item(), _item(), _admin()
    with SessionLocal() as db:   # 模拟 K 前两轮：已下线但缺审计
        db.scalar(select(KbItem).where(KbItem.doc_id == doc)).retired = True
        db.commit()
        rv.retire(db, db.scalar(select(User).where(User.username == admin)),
                  db.scalar(select(KbItem).where(KbItem.doc_id == has)), "已有审计")
    args = ["kb-retire", "--doc-id", doc, "--doc-id", has, "--doc-id", live, "--by", admin,
            "--reason", "#2524 去重补记", "--audit-only"]
    assert cli_main(args) == 0
    out = capsys.readouterr().out
    assert "补记审计 1 条" in out and "已有审计跳过 1 条" in out and "未下线跳过 1 条" in out
    got = _logs(doc)
    assert len(got) == 1 and got[0]["backfill"] is True and got[0]["actor"] == admin
    assert got[0]["reason"] == "#2524 去重补记" and not _retired(live)
    assert cli_main(args) == 0 and len(_logs(doc)) == 1     # 再跑不重复补记


def test_cli_kb_retire_rejects_non_admin_and_system(capsys: pytest.CaptureFixture) -> None:
    doc = _item()
    expert = create_user(("knowledge_expert",))[0]
    assert cli_main(["kb-retire", "--doc-id", doc, "--by", expert, "--reason", "x"]) == 1
    assert cli_main(["kb-retire", "--doc-id", doc, "--by", "platform", "--reason", "x"]) == 1
    assert cli_main(["kb-retire", "--doc-id", doc, "--by", _admin(), "--reason", " "]) == 1
    capsys.readouterr()
    assert not _retired(doc)
