"""六期 #1234 K2 ③a：知识缺口卡（萃取题 / 征集卡）本人投料后格子没变好——卡的情况栏写处理到哪一步或对账原因
（没有 / 过时 / 不可信 / 找不到），按原因给下一步按钮。只用虚拟条目与虚拟用户。"""
import secrets

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import gap_plan
from app.main import app
from app.models import KbGap, KbItem, KbUpload, KbVersion, User
from app.services import jobs, storage

from .conftest import create_user, logged_in_client
from .kb_samples import SOC_MD


def _setup(route: str = "extract") -> tuple[str, int, str]:
    tag = secrets.token_hex(3)
    user = create_user(("consultant",))[0]
    key = f"slot:SOC:k2r-{tag}"
    with SessionLocal() as db:
        g = KbGap(gap_key=key, need="方法", status="open", route=route, assignee=user, events=[])
        db.add(g)
        db.commit()
        return user, g.id, key


def _upload(db, user: str, status: str) -> KbUpload:
    up = KbUpload(object_key=f"k2r/{secrets.token_hex(6)}", filename="x.md", sha256="0" * 64, status=status,
                  uploaded_by=user)
    db.add(up)
    db.commit()
    return up


def _card(db, user: str, gid: int) -> dict:
    u = db.scalar(select(User).where(User.username == user))
    return next(t for t in gap_plan.tasks(db, u, {"consultant"}) if t["ref_id"] == gid)


def test_no_intake_keeps_action():
    user, gid, _ = _setup()
    with SessionLocal() as db:
        c = _card(db, user, gid)
    assert c["situation"] == gap_plan.ACTION["extract"] and c["act"] == "" and c["link"] == f"/kb/intake?gap={gid}"


def test_intake_stages_processing_rejected_review(monkeypatch):
    user, gid, key = _setup()
    monkeypatch.setattr(gap_plan, "_reasons", lambda db, keys: pytest.fail("还在处理不该算对账"))
    with SessionLocal() as db:
        up = _upload(db, user, "parsed")
        gap_plan.note_intake(db, gid, up.id)
        c = _card(db, user, gid)
        assert "处理中" in c["situation"]
        up.status = "deid_rejected"
        db.commit()
        c = _card(db, user, gid)
        assert "没通过" in c["situation"] and c["act"] == "重新投料" and c["link"] == f"/kb/intake?gap={gid}"
        up.status = "deid_passed"
        item = KbItem(doc_id=f"L3-TST-K2R-{secrets.token_hex(3)}", layer="L3", domain="TST", product="SOC",
                      doc_type="SOP", stage="通用", import_key=f"k2r-{secrets.token_hex(3)}")
        db.add(item)
        db.flush()
        v = KbVersion(item_id=item.id, version=1, status="in_review", title="虚拟方法", source_type="project",
                      upload_id=up.id)
        db.add(v)
        db.commit()
        c = _card(db, user, gid)
        assert "审核中" in c["situation"] and c["link"] == f"/kb/intake?gap={gid}"


@pytest.mark.parametrize(("reason", "word", "act", "link"), [
    ("none", "没有", "再投料", "/kb/intake?gap={gid}"),
    ("stale", "过时", "投新版本", "/kb/intake?gap={gid}"),
    ("untrusted", "不可信", "看条目", "/kb/card/version?version={vid}"),
    ("notfound", "找不到", "去挂载", "/kb/card/low"),
])
def test_processed_but_still_unusable_writes_reason(monkeypatch, reason, word, act, link):
    user, gid, key = _setup("solicit")
    monkeypatch.setattr(gap_plan, "_reasons", lambda db, keys: {key: [reason]})
    with SessionLocal() as db:
        up = _upload(db, user, "deid_passed")
        item = KbItem(doc_id=f"L3-TST-K2R-{secrets.token_hex(3)}", layer="L3", domain="TST", product="SOC",
                      doc_type="SOP", stage="通用", import_key=f"k2r-{secrets.token_hex(3)}")
        db.add(item)
        db.flush()
        v = KbVersion(item_id=item.id, version=1, status="published", title="虚拟方法", source_type="project",
                      upload_id=up.id)
        db.add(v)
        db.commit()
        gap_plan.note_intake(db, gid, up.id)
        c = _card(db, user, gid)
    assert "对账仍不可用" in c["situation"] and word in c["situation"]
    assert c["act"] == act and c["link"] == link.format(gid=gid, vid=v.id)


def test_processed_and_reconciled_waits_for_close(monkeypatch):
    user, gid, _ = _setup()
    monkeypatch.setattr(gap_plan, "_reasons", lambda db, keys: {})
    with SessionLocal() as db:
        up = _upload(db, user, "deid_passed")
        gap_plan.note_intake(db, gid, up.id)
        c = _card(db, user, gid)
    assert "已补上" in c["situation"]


def test_intake_signal_count_unchanged():
    """投料记号不算缺口信号次数（不抬排序）。"""
    _, gid, _ = _setup()
    with SessionLocal() as db:
        gap_plan.note_intake(db, gid, 12345)
        gap_plan.note_intake(db, gid, 12345)
        g = db.get(KbGap, gid)
        assert g.events == ["intake:12345"]
        from app.kb import gap_pool
        assert gap_pool.signal_events(g) == []


def test_submit_for_gap_notes_intake(monkeypatch):
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "put", lambda *a, **k: None)
    monkeypatch.setattr(jobs, "enqueue", lambda *a, **k: 1)
    _, gid, _ = _setup()
    c = logged_in_client(app, create_user(("consultant",)))
    r = c.post("/api/kb/intake", files={"file": ("补缺口.md", SOC_MD.replace("值班", f"值班{gid}").encode(),
                                                 "application/octet-stream")}, data={"gap": str(gid)})
    c.__exit__(None, None, None)
    assert r.status_code == 201, r.text
    with SessionLocal() as db:
        assert db.get(KbGap, gid).events == [f"intake:{r.json()['id']}"]
