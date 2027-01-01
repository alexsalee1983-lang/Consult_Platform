"""六期 #2480（总成附录 C 交付设置“改审阅级”、2.7 字段级版本、乐观锁口径）：审阅级行内编辑写版本。

- review-tier 视图带 rev（项目升级次数）、by / at（最近一次谁改、何时）。
- 写请求带所读 rev，不一致 409（conflict、current_rev、base_rev、by、at、fields），不写；不带 rev 照旧可写。
- 审计记对象类型、编号、字段名、版本号、操作者。虚拟客户数据。
"""
import json

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import AuditLog

from .test_quality import model, team  # noqa: F401
from .test_review_tiers_1523 import _approve, _clean_rules, _url  # noqa: F401

pytestmark = pytest.mark.usefixtures("no_kb_slots")


def test_rev_in_view_and_stale_rev_conflict(team):  # noqa: F811
    code, _member, pm, _ = team
    _approve({"review_tier.D4": "glance"})
    v = pm.get(_url(code, "review-tier")).json()
    assert v["rev"] == 0 and v["by"] == "" and v["at"] == ""
    r = pm.post(_url(code, "review-tier"), json={"level": "review", "rev": 0})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["rev"] == 1 and v["by"] and v["at"] and v["level"] == "review"
    r = pm.post(_url(code, "review-tier"), json={"level": "sign", "rev": 0})          # 基于旧版本
    assert r.status_code == 409
    d = r.json()["detail"]
    assert d["conflict"] is True and d["current_rev"] == 1 and d["base_rev"] == 0 and d["by"] and d["fields"] == ["审阅级"]
    assert pm.get(_url(code, "review-tier")).json()["level"] == "review"                # 冲突不写
    assert pm.post(_url(code, "review-tier"), json={"level": "sign"}).json()["rev"] == 2  # 不带 rev 兼容旧调用
    with SessionLocal() as db:
        log = [json.loads(x.detail) for x in db.scalars(
            select(AuditLog).where(AuditLog.project_code == code, AuditLog.action == "deliverable.review_tier_raise",
                                   AuditLog.result == "allowed").order_by(AuditLog.id))]
    assert [(x["object_type"], x["object_id"], x["field"], x["version"]) for x in log] == [
        ("deliverable", "D4", "review_tier", 1), ("deliverable", "D4", "review_tier", 2)]
