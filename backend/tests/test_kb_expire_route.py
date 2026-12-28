"""#1586 总成 6.7“谁处理”：到期有异常按层分流——依据层进知识管理员例外清单（到期异常），
方法层、实践层仍是知识专家的“到期异常复核”卡；知识管理员可在卡内了结依据层的到期异常。虚拟数据。"""
import secrets
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.permissions import KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT
from app.kb import auto_renew, autopublish, ingest_run
from app.kb import review as rv
from app.models import KbItem, KbVersion, User
from app.project import my_tasks as mt

from .conftest import create_user


def _flagged(doc_type: str, reason: str = auto_renew.REASON + "签字改动 2 处；需人工复核") -> int:
    with SessionLocal() as db:
        item = KbItem(doc_id=f"KB-EXP{secrets.token_hex(4)}", layer="L4" if doc_type == "REF" else "L3", domain="OPS",
                      product="SOC", doc_type=doc_type, stage="通用")
        db.add(item)
        db.flush()
        v = KbVersion(item_id=item.id, version=1, status="published", title="示范条目", body="正文", source_type="public",
                      review_date=date.today() - timedelta(days=1), published_at=datetime.now(UTC) - timedelta(days=800),
                      recheck_state="pending", recheck_at=datetime.now(UTC), recheck_reason=reason, created_by="someone")
        db.add(v)
        db.flush()
        item.current_version_id = v.id
        db.commit()
        return v.id


def _exc_ids(db) -> dict[int, dict]:
    return {r["version_id"]: r for r in ingest_run.exceptions(db) if r.get("version_id")}


def _recheck_cards(db, user: User) -> set[int]:
    return {t.ref_id for t in mt.collect_items(db, user) if t.kind == "recheck"}


def test_basis_layer_expiry_goes_to_admin_exception_list():
    basis = _flagged("REF")
    method = _flagged("MTD")
    other = _flagged("REF", reason="使用反馈：顾问删掉引用 3 次")   # 非到期原因的依据层待复查不动（B13 照旧）
    with SessionLocal() as db:
        rows = _exc_ids(db)
        assert rows[basis]["kind"] == "expire_flag" and rows[basis]["label"] == "到期异常"
        assert rows[basis]["tab"] == "sample"
        assert method not in rows and other not in rows
        expert = db.scalar(select(User).where(User.username == create_user((KNOWLEDGE_EXPERT,))[0]))
        cards = _recheck_cards(db, expert)
        assert basis not in cards                                             # 依据层不再给知识专家出复核卡
        assert method in cards                                                # 方法层照旧是知识专家的复核卡


def test_recheck_queue_excludes_basis_expiry():
    basis = _flagged("REF")
    method = _flagged("PIT")
    with SessionLocal() as db:
        ids = {v.id for v in mt._recheck_queue(db)}
        assert basis not in ids and method in ids


def test_admin_clears_basis_expiry_but_not_method():
    """AC-fresh-11：知识管理员能清依据层的到期异常，不能清方法层的（403，归知识专家）。"""
    basis = _flagged("REF")
    method = _flagged("MTD")
    with SessionLocal() as db:
        admin = db.scalar(select(User).where(User.username == create_user((KNOWLEDGE_ADMIN,))[0]))
        v = autopublish.sample_check(db, admin, db.get(KbVersion, basis), "pass")
        assert v.recheck_state == "passed"
        with pytest.raises(rv.ReviewError) as e:
            autopublish.sample_check(db, admin, db.get(KbVersion, method), "pass")
        assert e.value.status == 403
    with SessionLocal() as db:
        assert basis not in _exc_ids(db)                                      # 处理完即出清单


def test_expiry_recheck_diff_against_previous_version():
    """总成 6.0 第 5 条、6.7：到期异常复核用差异视图——左上次复审时的版本、右现行版本（auto_renew 不改正文）。"""
    vid = _flagged("MTD")
    with SessionLocal() as db:
        cur = db.get(KbVersion, vid)
        cur.version = 2
        cur.body = "第一行\n第二行改过"
        db.add(KbVersion(item_id=cur.item_id, version=1, status="superseded", title="示范条目", body="第一行\n第二行",
                         source_type="public", created_by="someone"))
        db.commit()
        lines = rv.diff_with_current(db, cur)
        assert lines[:2] == ["--- v1", "+++ v2"] and "-第二行" in lines and "+第二行改过" in lines
        assert rv.expiry_diff(cur)
        cur.recheck_reason = "使用反馈待复查"                 # 不是到期复核：现行版本对自己没有差异
        assert rv.diff_with_current(db, cur) == [] and not rv.expiry_diff(cur)
