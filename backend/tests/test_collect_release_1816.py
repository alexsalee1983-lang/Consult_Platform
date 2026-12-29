"""issue 1816（总成附录 F.10 续第二批续单）：回收完成关口“放行”、台账行“催办”。

- AC-p59-onsite-collect-08：项目经理、六条全满足才可放行 → 关口快照（放行人、时间、条件清单哈希），进分析段（中期材料解锁）；
  审计关口与条件清单哈希；非项目经理 / 条件未满足拒绝并审计。
- AC-p59-onsite-collect-12：台账行逾期或临期可“催办”→ 程序生成通知文本（复制），台账行记“已催 MM-DD”；审计台账行号与渠道。
虚拟客户数据。
"""
import json
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.core import clock
from app.core.audit_names import NAMES
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Project
from app.project import collect_summary
from app.project.research import bj_today
from app.schemas import PHASES

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project


@pytest.fixture()
def proj():
    code = _new_project()
    pm = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    yield code, pm, member
    pm.__exit__(None, None, None)
    member.__exit__(None, None, None)


def _all_ok(monkeypatch) -> None:
    monkeypatch.setattr(collect_summary, "gate", lambda db, p, survey_missing=None: [
        collect_summary._cond(k, k, []) for k in collect_summary.GO])


def _audit(code: str, action: str) -> list[AuditLog]:
    with SessionLocal() as db:
        return list(db.scalars(select(AuditLog).where(AuditLog.project_code == code, AuditLog.action == action)
                               .order_by(AuditLog.id)))


def _phase(code: str) -> int:
    with SessionLocal() as db:
        return db.scalar(select(Project.phase).where(Project.code == code))


def test_release_unmet_denied_and_listed(proj):
    code, pm, _ = proj
    g = pm.get(f"/api/projects/{code}/collect/summary").json()["gate"]
    assert g["ok"] is False and g["released"] is None
    assert "release" not in g["allowed_actions"] and g["blocked_reason"]
    r = pm.post(f"/api/projects/{code}/collect/release")
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["unmet"]
    assert _audit(code, "project.collect.release")[-1].result == "denied"


def test_release_only_manager(proj, monkeypatch):
    code, _, member = proj
    _all_ok(monkeypatch)
    g = member.get(f"/api/projects/{code}/collect/summary").json()["gate"]
    assert "release" not in g["allowed_actions"] and "项目经理" in g["blocked_reason"]
    assert member.post(f"/api/projects/{code}/collect/release").status_code == 403
    assert _audit(code, "project.collect.release")[-1].result == "denied"


def test_release_snapshot_unlocks_analysis_and_audits_hash(proj, monkeypatch):
    code, pm, _ = proj
    _all_ok(monkeypatch)
    g = pm.get(f"/api/projects/{code}/collect/summary").json()["gate"]
    assert g["ok"] and "release" in g["allowed_actions"]
    r = pm.post(f"/api/projects/{code}/collect/release")
    assert r.status_code == 200, r.text
    rel = r.json()["gate"]["released"]
    assert rel["by"] and rel["at"] and len(rel["hash"]) == 16
    assert [c["key"] for c in rel["conditions"]] == list(collect_summary.GO)
    assert _phase(code) >= PHASES.index("分析")                      # 中期材料解锁
    a = _audit(code, "project.collect.release")[-1]
    d = json.loads(a.detail)
    assert a.result == "allowed" and d["gate"] == "回收完成" and d["conditions"] == rel["hash"]
    assert "project.collect.release" in NAMES
    assert pm.post(f"/api/projects/{code}/collect/release").status_code == 409   # 已放行
    assert "release" not in pm.get(f"/api/projects/{code}/collect/summary").json()["gate"]["allowed_actions"]


def test_release_non_member_404(proj):
    code, _, _ = proj
    other = logged_in_client(app, create_user(("consultant",), {}))
    assert other.post(f"/api/projects/{code}/collect/release").status_code == 404
    assert other.post(f"/api/projects/{code}/materials/M-01/nudge", json={"channel": "email"}).status_code == 404


def _due(c, code: str, item: str, d: date) -> None:
    assert c.put(f"/api/projects/{code}/materials/{item}/due", json={"due_on": d.isoformat()}).status_code == 200


def test_nudge_overdue_row_records_date_and_audits(proj):
    code, pm, member = proj
    _due(pm, code, "M-01", bj_today() - timedelta(days=2))
    r = member.post(f"/api/projects/{code}/materials/M-01/nudge", json={"channel": "im"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "您好" in body["text"] and body["item"]["code"] == "M-01"
    assert body["item"]["nudged_on"] == bj_today().isoformat()
    row = next(x for x in pm.get(f"/api/projects/{code}/materials").json()["items"] if x["code"] == "M-01")
    assert row["nudged_on"] == bj_today().isoformat()
    a = _audit(code, "project.material_nudge")[-1]
    d = json.loads(a.detail)
    assert d["item"] == "M-01" and d["channel"] == "im" and "text" not in d
    assert "project.material_nudge" in NAMES


def test_nudge_not_due_or_bad_channel_rejected(proj):
    code, pm, _ = proj
    _due(pm, code, "M-02", clock.today() + timedelta(days=10))
    assert pm.post(f"/api/projects/{code}/materials/M-02/nudge", json={"channel": "email"}).status_code == 409
    assert pm.post(f"/api/projects/{code}/materials/M-01/nudge", json={"channel": "fax"}).status_code == 422
    assert pm.post(f"/api/projects/{code}/materials/M-XX/nudge", json={"channel": "email"}).status_code == 404
    row = next(x for x in pm.get(f"/api/projects/{code}/materials").json()["items"] if x["code"] == "M-02")
    assert row["nudged_on"] == ""


def test_nudge_uses_beijing_today(proj, monkeypatch):
    """issue 1850：nudge() 不传日期时按北京时间（research.bj_today）判逾期 / 临期，不随服务器时区差一天。"""
    from app.project import materials
    code, pm, member = proj
    bj = date(2099, 1, 2)
    monkeypatch.setattr(materials, "bj_today", lambda: bj)
    _due(pm, code, "M-01", bj)  # 按服务器本地日期是远期、不能催；按（模拟的）北京今天是今天到期
    r = member.post(f"/api/projects/{code}/materials/M-01/nudge", json={"channel": "email"})
    assert r.status_code == 200, r.text


def test_nudged_on_is_beijing_date():
    """issue 1850：台账“已催 MM-DD”按北京日期折算；UTC 17:00 已是北京次日。"""
    from datetime import UTC, datetime

    from app.project import materials
    assert materials._bj_date(datetime(2099, 1, 1, 17, 0, tzinfo=UTC)) == date(2099, 1, 2)
    assert materials._bj_date(datetime(2099, 1, 1, 15, 59)) == date(2099, 1, 1)  # SQLite 读回无时区按 UTC
