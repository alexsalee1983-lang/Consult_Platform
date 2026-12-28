"""六期 A220（issue 1516）严格保护五步（总成 5.11，负责人 12-17 拍板）的平台侧约束：
② 未经客户对接人审签的摘要卡整批拒收，不进入 ③ 上传和 ④ Agent 占位符写稿；⑤ 换回后的真名不进平台；非项目成员 404。只用虚拟数据。"""
import secrets
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core import clock
from app.agents import tools
from app.core.db import SessionLocal
from app.main import app
from app.models import Project, User

from .conftest import create_user, logged_in_client

TODAY = clock.today().isoformat()
CONSENT = {"doc_ref": "TY-2026-07", "signed_on": (clock.today() - timedelta(days=2)).isoformat()}
CARD = {"item": "夜间告警响应", "finding": "〔部门 4〕夜间值守为 5×8，〔系统 2〕的告警由值班人次日处理。",
        "client_reviewed_on": TODAY}


@pytest.fixture()
def grid():
    code = f"GRID-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        db.add(Project(code=code, service="SOC 运营体系设计", industry="电力", tier="strict"))
        db.commit()
    member, manager = create_user(("consultant",), {code: "member"}), create_user(("consultant",), {code: "manager"})
    outsider = create_user(("consultant",), {})
    clients = [logged_in_client(app, u) for u in (member, manager, outsider)]
    yield code, *clients, member[0]
    for c in clients:
        c.__exit__(None, None, None)


def _agent_cards(code: str, username: str) -> list[str]:
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == username))
        return [e["code"] for e in tools.invoke(db, user, "research-interview", "project.evidence", {}, code)["evidences"]]


def test_unsigned_card_never_reaches_upload_or_drafting(grid):
    code, c, pm, _, member = grid
    base = f"/api/projects/{code}"
    assert pm.post(f"{base}/consents", json=CONSENT).status_code == 201
    unsigned = {k: v for k, v in CARD.items() if k != "client_reviewed_on"}
    r = c.post(f"{base}/summary-cards", json={"sign_ref": "QZ-2026-07", "cards": [CARD, {**unsigned, "item": "演练"}]})
    assert r.status_code == 422
    assert any(p["field"] == "client_reviewed_on" for p in r.json()["detail"]["problems"])
    assert c.get(f"{base}/summary-cards").json() == []          # 整批不保存
    assert _agent_cards(code, member) == []                       # Agent 写稿读不到
    r = c.post(f"{base}/summary-cards", json={"sign_ref": "QZ-2026-07", "cards": [CARD]})
    assert r.status_code == 201, r.text
    assert _agent_cards(code, member) == ["S-01"]


def test_real_names_do_not_enter_platform(grid):
    code, c, pm, _, member = grid
    base = f"/api/projects/{code}"
    assert pm.post(f"{base}/consents", json=CONSENT).status_code == 201
    restored = {**CARD, "finding": "江北农商银行运维部由张经理值守，告警由值班人次日处理。"}
    assert c.post(f"{base}/summary-cards", json={"sign_ref": "QZ-2026-07", "cards": [restored]}).status_code == 422
    assert c.get(f"{base}/summary-cards").json() == [] and _agent_cards(code, member) == []


@pytest.mark.parametrize("path", ["consents", "summary-cards", "summary-cards/template"])
def test_non_member_404(grid, path):
    code, _, _, outsider, _ = grid
    assert outsider.get(f"/api/projects/{code}/{path}").status_code == 404
