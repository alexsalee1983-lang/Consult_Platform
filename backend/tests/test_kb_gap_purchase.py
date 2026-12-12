"""六期 #1234 K2 ②：决定采购卡——付费标准获取失败满 3 次（暂无可用来源）出卡给咨询业务负责人；
同意采购转需人工下载（原因 purchase），暂不采购关缺口（dropped）。只用虚拟编号。"""
import pytest
from sqlalchemy import delete, select

from app.core.db import SessionLocal
from app.core.permissions import KNOWLEDGE_ADMIN, PROJECT_LEAD
from app.kb import acquisition as acq
from app.kb import gap_pool
from app.kb.acquisition import Signal
from app.main import app
from app.models import AuditLog, KbGap

from .conftest import create_user, logged_in_client

STD, LAW, STD_OK = "GB/T 99901-2091", "示范国数据法 2091", "GB/T 99902-2091"


@pytest.fixture(scope="module")
def people():
    users = {"lead": create_user((PROJECT_LEAD,)), "admin": create_user((KNOWLEDGE_ADMIN,))}
    made = {k: logged_in_client(app, u) for k, u in users.items()}
    yield made
    for c in made.values():
        c.__exit__(None, None, None)


@pytest.fixture(autouse=True)
def seed():
    def wipe() -> None:
        with SessionLocal() as db:
            db.execute(delete(KbGap))
            db.commit()
    wipe()
    with SessionLocal() as db:
        gap_pool.record(db, [Signal(STD, "external", "EV-P1", impact=5), Signal(LAW, "external", "EV-P2", impact=3),
                             Signal(STD_OK, "external", "EV-P3", impact=2)])
        for key in (STD, LAW):
            row = db.scalar(select(KbGap).where(KbGap.gap_key == key))
            assert row is not None
            for _ in range(gap_pool.MAX_ATTEMPTS):
                gap_pool.note_failure(db, row)
    yield
    wipe()


def _gap(key: str) -> KbGap:
    with SessionLocal() as db:
        row = db.scalar(select(KbGap).where(KbGap.gap_key == key))
    assert row is not None
    return row


def test_only_unavailable_standards_get_cards(people):
    body = people["lead"].get("/api/kb/gaps/purchase").json()
    assert [c["gap_key"] for c in body["cards"]] == [STD]            # 法规不出卡，标准没失败满 3 次不出卡
    assert body["cards"][0]["attempts"] == gap_pool.MAX_ATTEMPTS
    tasks = people["lead"].get("/api/my-tasks").json()["tasks"]
    card = next(t for t in tasks if t["kind"] == "kb_purchase")
    assert card["link"] == f"/kb/card/buy?ref={_gap(STD).id}" and "决定采购" in card["title"]
    assert people["admin"].get("/api/kb/gaps/purchase").status_code == 403
    assert all(t["kind"] != "kb_purchase" for t in people["admin"].get("/api/my-tasks").json()["tasks"])


def test_buy_turns_gap_into_manual_upload(people):
    gid = _gap(STD).id
    r = people["lead"].post(f"/api/kb/gaps/{gid}/purchase", json={"choice": "buy"})
    assert r.status_code == 200 and r.json()["choice"] == "同意采购"
    row = _gap(STD)
    assert row.plan == gap_pool.MANUAL and row.manual_reason == "purchase" and row.status == "open"
    with SessionLocal() as db:
        item = next(i for i in gap_pool.manual_queue(db) if i["id"] == gid)
        assert item["reason_label"] == acq.MANUAL_REASONS["purchase"]
        log = db.scalars(select(AuditLog).where(AuditLog.action == "kb.gap.purchase")).all()[-1]
        assert STD not in str(log.detail)
    assert people["lead"].get("/api/kb/gaps/purchase").json()["cards"] == []
    assert people["lead"].post(f"/api/kb/gaps/{gid}/purchase", json={"choice": "buy"}).status_code == 404


def test_skip_closes_gap(people):
    gid = _gap(STD).id
    assert people["lead"].post(f"/api/kb/gaps/{gid}/purchase", json={"choice": "skip"}).status_code == 200
    row = _gap(STD)
    assert row.status == "closed" and row.close_reason == "dropped"


def test_rejects_bad_choice_and_other_gaps(people):
    assert people["lead"].post(f"/api/kb/gaps/{_gap(STD).id}/purchase", json={"choice": "maybe"}).status_code == 422
    assert people["lead"].post(f"/api/kb/gaps/{_gap(LAW).id}/purchase", json={"choice": "buy"}).status_code == 404
    assert people["admin"].post(f"/api/kb/gaps/{_gap(STD).id}/purchase", json={"choice": "buy"}).status_code == 403
