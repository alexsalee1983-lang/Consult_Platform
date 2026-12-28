"""issue 1681（六期 E4）：资料台账约定日期为明天、今天刚逾期的项，各出一张卡给项目经理，带程序生成的催收文本；
已登记“已发”的不出卡，补齐后卡消失，非项目经理看不到。"""
import secrets
from datetime import date, timedelta

from app.core import clock
from app.core.db import SessionLocal, utcnow
from app.main import app
from app.models import MaterialChase, Project

from .conftest import create_user, logged_in_client

KIND = "material_chase"


def _setup():
    code = f"MCT-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        db.add(Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard"))
        db.commit()
    pm = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    return code, pm, member


def _cards(c, code: str) -> list[dict]:
    r = c.get("/api/my-tasks")
    assert r.status_code == 200, r.text
    return [t for t in r.json()["tasks"] if t["kind"] == KIND and t["project_code"] == code]


def _text(t: dict) -> str:
    return next(f["value"] for f in t["fields"] if f["name"] == "text")


def _due(c, code: str, item: str, d: date | None) -> None:
    r = c.put(f"/api/projects/{code}/materials/{item}/due", json={"due_on": d.isoformat() if d else None})
    assert r.status_code == 200, r.text


def test_due_tomorrow_and_overdue_today_each_one_card_for_manager_only():
    code, pm, member = _setup()
    today = clock.today()
    _due(pm, code, "M-01", today + timedelta(days=1))
    _due(pm, code, "M-02", today)
    _due(pm, code, "M-03", today + timedelta(days=3))            # 还早，不出卡
    cards = _cards(pm, code)
    assert len(cards) == 2, cards
    by = {("soon" if "明天" in t["title"] else "late"): t for t in cards}
    assert set(by) == {"soon", "late"}
    for t in cards:
        assert t["link"] == f"/project/{code}/n2-run?tab=collect"
        assert t["action"] == "去催收"
        assert t["group"] == "material"
        assert "咨询项目组" in _text(t)                        # 程序生成的催收文本（模板）
    assert "组织架构与安全岗位职责文件" in _text(by["soon"]) and "明天" in _text(by["soon"])
    assert "安全运营相关制度与流程清单" in _text(by["late"]) and "已到约定" in _text(by["late"])
    assert "安全运营相关制度与流程清单" not in _text(by["soon"])
    assert not _cards(member, code)                               # 非项目经理看不到
    pm.__exit__(None, None, None)
    member.__exit__(None, None, None)


def test_sent_chase_and_received_items_drop_card():
    code, pm, member = _setup()
    today = clock.today()
    _due(pm, code, "M-01", today + timedelta(days=1))
    _due(pm, code, "M-02", today)
    assert len(_cards(pm, code)) == 2
    with SessionLocal() as db:                                    # 逾期项的催收已登记“已发”
        pid = db.query(Project).filter_by(code=code).one().id
        db.add(MaterialChase(project_id=pid, items="M-02", recipient="信息科技部", body="x", status="ready",
                             created_by="t", sent_by="t", sent_at=utcnow()))
        db.commit()
    cards = _cards(pm, code)
    assert len(cards) == 1 and "明天" in cards[0]["title"]
    r = pm.put(f"/api/projects/{code}/materials/M-01", json={"status": "substitute", "note": "以制度目录替代"})
    assert r.status_code == 200, r.text                           # 补齐（替代）后卡消失
    assert not _cards(pm, code)
    pm.__exit__(None, None, None)
    member.__exit__(None, None, None)
