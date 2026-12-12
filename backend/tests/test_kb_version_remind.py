"""#1234 K2 ③b：知识待审版本 3 个工作日提醒、7 天升级落库（kb_versions.remind_stage，知识区迁移 k0031）。"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import review as rv
from app.kb.items import ItemMeta, VersionContent, create_item
from app.models import AuditLog, KbVersion

from .conftest import create_user

SUBMIT = datetime(2026, 12, 1, 2, tzinfo=timezone.utc)          # 北京时间周二上午


def _in_review(submitted: datetime) -> int:
    author = create_user(("knowledge_expert",))[0]
    with SessionLocal() as db:
        m = ItemMeta(layer="L2", domain="OPS", product="SOC", doc_type="MTD", stage="设计", capabilities=["运营"])
        c = VersionContent(title=f"示范提醒{uuid.uuid4().hex[:6]}", body="## 做法\n\n示范。", source_type="expert",
                           source_detail="专家萃取：示范")
        v = create_item(db, m, c, created_by=author)
        v.status, v.submitted_by, v.submitted_at, v.deid_status = "in_review", author, submitted, "passed"
        db.commit()
        return v.id


def _stage(vid: int) -> int:
    with SessionLocal() as db:
        return db.get(KbVersion, vid).remind_stage


def test_remind_then_escalate_persisted_once():
    vid = _in_review(SUBMIT)
    assert _stage(vid) == 0
    with SessionLocal() as db:
        assert vid not in rv.remind(db, SUBMIT + timedelta(days=1))
        assert _stage(vid) == 0
        assert rv.remind(db, SUBMIT + timedelta(days=3))[vid] == 1         # 周五：满 3 个工作日
        assert _stage(vid) == 1
        assert vid not in rv.remind(db, SUBMIT + timedelta(days=4))        # 同一级不重复记
        assert rv.remind(db, SUBMIT + timedelta(days=7))[vid] == 2
        assert _stage(vid) == 2
        assert vid not in rv.remind(db, SUBMIT + timedelta(days=9))
        log = db.scalars(select(AuditLog).where(AuditLog.action == "kb.review.remind")
                         .order_by(AuditLog.id.desc()).limit(5)).all()
    hits = [json.loads(a.detail) for a in log if vid in json.loads(a.detail).get("escalated", [])]
    assert hits and hits[0]["n_escalated"] >= 1                           # 升级进审计，只记版本号与条数


def test_leaving_review_or_resubmit_resets_stage():
    vid = _in_review(SUBMIT)
    with SessionLocal() as db:
        rv.remind(db, SUBMIT + timedelta(days=8))
        assert _stage(vid) == 2
        v = db.get(KbVersion, vid)
        v.status = "returned"
        db.commit()
        rv.remind(db, SUBMIT + timedelta(days=9))
        assert _stage(vid) == 0                                             # 退回后清零
        v = db.get(KbVersion, vid)
        v.status, v.submitted_at = "in_review", SUBMIT + timedelta(days=9)   # 重新提交，从新提交时间重算
        db.commit()
        rv.remind(db, SUBMIT + timedelta(days=10))
        assert _stage(vid) == 0
