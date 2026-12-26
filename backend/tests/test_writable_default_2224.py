"""#2224（总成 6.2 第 1 条）：可写率默认组合（产品 × 行业 × 地域）由业务负责人设定；健康总览与缺口页无参数时用它，
地址参数优先（2.4）；改默认组合进审计（只记键与值哈希、操作人），非业务负责人 403。只用虚拟数据。"""
import pytest
from sqlalchemy import delete, select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, RuntimeConfigItem, RuntimeConfigVersion
from app.services import runtime_config

from .conftest import create_user, logged_in_client

URL = "/api/settings/rules/writable-default"
OV = "/api/kb/health/overview"
BOARD = "/api/kb/gaps/board"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(get_settings(), "kb_health_default_combo", "")    # 平台设置留空：起点 = 规则文件 SOC × 银行 × 中国大陆

    def wipe() -> None:
        with SessionLocal() as db:
            db.execute(delete(RuntimeConfigItem))
            db.execute(delete(RuntimeConfigVersion))
            db.commit()
        runtime_config.reset_process_state()

    wipe()
    yield
    wipe()


@pytest.fixture
def c():
    made = {"lead": create_user(("project_lead",)), "kadmin": create_user(("knowledge_admin",)),
            "expert": create_user(("knowledge_expert",)), "consultant": create_user(("consultant",))}
    clients = {k: logged_in_client(app, u) for k, u in made.items()}
    yield clients
    for x in clients.values():
        x.__exit__(None, None, None)


def _set(c, **combo) -> None:
    r = c["lead"].post(URL, json={"reason": "本季度主推", "product": "", "industry": "", "region": "", **combo})
    assert r.status_code == 201, r.text


def test_overview_without_params_uses_lead_default_and_params_override(c):
    before = c["kadmin"].get(OV).json()
    assert before["combo"] == {"product": "SOC", "industry": "银行", "region": "中国大陆", "is_default": True}
    _set(c, product="IRE", industry="电力")
    ov = c["consultant"].get(OV).json()                                    # 其他业务角色只读，同样看到默认组合
    assert ov["combo"] == {"product": "IRE", "industry": "电力", "region": "中国大陆", "is_default": True}
    assert ov["filters"]["default"] == {"product": "IRE", "industry": "电力", "region": "中国大陆"}
    assert ov["applied"]["industry"] == "电力"
    sel = c["kadmin"].get(f"{OV}?product=SOC&industry=银行").json()          # 地址参数优先
    assert sel["combo"]["product"] == "SOC" and sel["combo"]["industry"] == "银行" and sel["combo"]["is_default"] is False


def test_gap_board_without_params_uses_lead_default(c):
    b = c["kadmin"].get(BOARD).json()
    assert b["filter"]["product"] == "" and b["default"] == {"product": "", "industry": "", "region": ""}   # 没设：全部
    _set(c, product="SOC", industry="银行")
    b = c["kadmin"].get(BOARD).json()
    assert b["filter"]["product"] == "SOC" and b["filter"]["industry"] == "银行" and b["filter"]["region"] == ""
    assert b["default"] == {"product": "SOC", "industry": "银行", "region": ""}
    b = c["kadmin"].get(f"{BOARD}?product=IRE").json()                     # 显式参数覆盖，未给的项不再套默认
    assert b["filter"]["product"] == "IRE" and b["filter"]["industry"] == ""
    b = c["kadmin"].get(f"{BOARD}?product=&industry=&region=").json()      # 空值 = 明确选“全部”
    assert b["filter"]["product"] == "" and b["filter"]["industry"] == ""


def test_only_lead_can_set_and_change_is_audited(c):
    body = {"reason": "本季度主推", "product": "SOC", "industry": "银行", "region": "中国大陆"}
    for who in ("kadmin", "expert", "consultant"):
        assert c[who].post(URL, json=body).status_code == 403
    with SessionLocal() as db:
        n0 = len(db.scalars(select(AuditLog).where(AuditLog.action == "config.rules.writable_default")).all())
    assert c["lead"].post(URL, json=body).status_code == 201
    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.action == "config.rules.writable_default")
                          .order_by(AuditLog.id)).all()
    assert len(logs) == n0 + 1
    log = logs[-1]
    detail = str(log.detail)
    assert log.actor and "本季度主推" not in detail                          # 理由只记长度
    assert "rule:writable_default.product" in detail
