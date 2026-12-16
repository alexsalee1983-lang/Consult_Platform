"""六期 工序 v2 5.1（#1499）：项目全景 project_facts + 修订表。

依据 docs/工序作业设计-v2.md 5.1、6.1、13.5 第 3～6 条：字段清单按产品 × 9 维度配置；读时预填合同要点卡与画像；
三维度只读；If-Match 修订号冲突 409；机密级检测；审计只记哈希与类别；修订表随项目删除；严格保护不预填。
"""
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, insert, inspect, select, text

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, ContractCard, Project, ProjectFact, ProjectFactRevision, ProjectProfileValue
from app.project import deletion, facts

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project

NINE = ["客户概况", "驱动", "范围", "交付与验收", "周期里程碑", "干系人", "约束", "期望与口径", "风险假设"]


@pytest.fixture()
def proj():
    code = _new_project()
    user = create_user(("consultant",), {code: "member"})
    c = logged_in_client(app, user)
    yield code, c, user[0]
    c.__exit__(None, None, None)


def _card(code: str, fields: dict, status: str = "checked") -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add(ContractCard(project_id=p.id, version=1, basis_kind="contract", status=status, fields=fields,
                            created_by="pm"))
        db.commit()


def _field(body: dict, key: str) -> dict:
    return next(f for d in body["dimensions"] for f in d["fields"] if f["key"] == key)


def _url(code: str, key: str = "") -> str:
    return f"/api/projects/{code}/facts" + (f"/{key}" if key else "")


def test_nine_dimensions_and_no_manday_field(proj):
    code, c, _ = proj
    body = c.get(_url(code)).json()
    assert [d["name"] for d in body["dimensions"]] == NINE
    keys = [f["key"] for d in body["dimensions"] for f in d["fields"]]
    assert not any("manday" in k or "人日" in f for d in body["dimensions"] for f in d["fields"] for k in [f["key"]])
    assert "client.core_systems" not in keys and "drivers.timeline_known" not in keys     # 产品过滤：SOC 没有
    assert "schedule.meetings" in keys
    assert {d["key"] for d in body["dimensions"] if d["readonly"]} == {"scope", "delivery", "schedule"}
    t = body["totals"]
    assert sum(d["total"] for d in body["dimensions"]) == t["confirmed"] + t["pending"] + t["gap"] == len(keys)


def test_prefill_from_card_and_counts(proj):
    code, c, _ = proj
    _card(code, {"scope": {"value": "安全运营现状评估", "state": "verified", "source": "合同第 3 条"},
                 "acceptance": {"value": "专家评审", "state": "", "source": "合同"},
                 "payments": {"value": "", "state": "clarify", "source": ""}})
    body = c.get(_url(code)).json()
    s = _field(body, "scope.scope")
    assert (s["value"], s["status"], s["group"], s["source_type"], s["source_ref"], s["prefilled"]) == (
        "安全运营现状评估", "confirmed", "confirmed", "contract", "合同第 3 条", True)
    assert _field(body, "delivery.acceptance")["group"] == "pending"
    assert _field(body, "constraints.payments")["status"] == "gap_client"
    scope = next(d for d in body["dimensions"] if d["key"] == "scope")
    assert scope["counts"] == {"confirmed": 1, "pending": 0, "gap": 2}


def test_strict_project_not_prefilled():
    code = _new_project(tier="strict")
    user = create_user(("consultant",), {code: "member"})
    _card(code, {"scope": {"value": "某范围", "state": "verified", "source": "合同"}})
    with logged_in_client(app, user) as c:
        body = c.get(_url(code)).json()
    assert body["strict"] is True and body["card_version"] is None
    assert all(not f["value"] and not f["prefilled"] for d in body["dimensions"] for f in d["fields"])


def test_put_if_match_conflict_and_revisions(proj):
    code, c, name = proj
    url = _url(code, "risks.assumptions")
    assert c.put(url, json={"value": "客户按期提供资料"}).status_code == 428
    r = c.put(url, json={"value": "客户按期提供资料"}, headers={"If-Match": "0"})
    assert r.status_code == 200, r.text
    assert (r.json()["revision"], r.json()["status"], r.json()["source_type"]) == (1, "confirmed", "consultant")
    stale = c.put(url, json={"value": "另一个人的改动"}, headers={"If-Match": "0"})   # 并发：拿旧修订号改
    assert stale.status_code == 409 and stale.json()["detail"]["revision"] == 1
    assert c.put(url, json={"value": "客户两周内提供资料"}, headers={"If-Match": "1"}).status_code == 200
    revs = c.get(f"{url}/revisions").json()
    assert [x["revision"] for x in revs] == [2, 1] and revs[0]["value"] == "客户两周内提供资料"
    with SessionLocal() as db:
        rows = list(db.scalars(select(ProjectFactRevision).where(ProjectFactRevision.key == "risks.assumptions")
                               .order_by(ProjectFactRevision.revision)))
        rows = [x for x in rows if x.actor == name]
    assert rows[0].old_hash == "" and rows[1].old_hash == facts._hash("客户按期提供资料")
    # 缺口分类：不填值只改状态
    r = c.put(_url(code, "risks.risks"), json={"status": "gap_client"}, headers={"If-Match": "0"})
    assert r.status_code == 200 and r.json()["group"] == "gap"
    assert c.put(_url(code, "risks.risks"), json={"status": "乱写"}, headers={"If-Match": "1"}).status_code == 422
    assert c.put(_url(code, "nope.nope"), json={"value": "x"}, headers={"If-Match": "0"}).status_code == 404


def test_readonly_dimensions_and_meetings_editable(proj):
    code, c, _ = proj
    r = c.put(_url(code, "scope.scope"), json={"value": "改范围"}, headers={"If-Match": "0"})
    assert r.status_code == 422 and "变更" in r.json()["detail"]
    assert c.put(_url(code, "schedule.meetings"), json={"value": "启动会 2027-01-05"},
                 headers={"If-Match": "0"}).status_code == 200


def test_deactivate_not_delete(proj):
    code, c, _ = proj
    url = _url(code, "drivers.reasons")
    assert c.put(url, json={"value": "监管检查"}, headers={"If-Match": "0"}).status_code == 200
    assert c.put(url, json={"active": False}, headers={"If-Match": "1"}).status_code == 200
    body = c.get(_url(code)).json()
    assert not any(f["key"] == "drivers.reasons" for d in body["dimensions"] for f in d["fields"])
    with SessionLocal() as db:
        row = db.scalar(select(ProjectFact).join(Project).where(Project.code == code, ProjectFact.key == "drivers.reasons"))
        assert row is not None and row.active is False and row.value == "监管检查"


def test_guard_blocks_and_audit_only_hash(proj):
    code, c, name = proj
    secret = "管理口令 Passw0rd!2026"
    r = c.put(_url(code, "client.overview"), json={"value": secret}, headers={"If-Match": "0"})
    assert r.status_code == 422 and r.json()["detail"]["blocked"]
    assert c.put(_url(code, "client.overview"), json={"value": "城商行，总分行两级"}, headers={"If-Match": "0"}).status_code == 200
    with SessionLocal() as db:
        logs = list(db.scalars(select(AuditLog).where(AuditLog.action == "facts.save", AuditLog.actor == name)))
    assert {x.result for x in logs} == {"blocked", "allowed"}
    for x in logs:
        assert "Passw0rd" not in (x.detail or "") and "城商行" not in (x.detail or "")
    ok = next(x for x in logs if x.result == "allowed")
    assert facts._hash("城商行，总分行两级")[:16] in ok.detail


def test_profile_dual_write(proj):
    code, c, _ = proj
    assert c.put(f"/api/projects/{code}/profile", json={"values": {"budget": "200 万，一年"}}).status_code == 200
    f = _field(c.get(_url(code)).json(), "constraints.budget")
    assert (f["value"], f["revision"], f["status"]) == ("200 万，一年", 1, "confirmed")
    assert c.put(_url(code, "constraints.budget"), json={"value": "300 万"}, headers={"If-Match": "1"}).status_code == 200
    prof = c.get(f"/api/projects/{code}/profile").json()
    assert next(x for x in prof["fields"] if x["key"] == "budget")["value"] == "300 万"


def test_stale_keys_read_time(proj):
    code, c, _ = proj
    assert c.put(_url(code, "risks.risks"), json={"value": "工期紧"}, headers={"If-Match": "0"}).status_code == 200
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert facts.stale_keys(db, p, {"facts": {"risks.risks": 1}}) == []
    assert c.put(_url(code, "risks.risks"), json={"value": "工期很紧"}, headers={"If-Match": "1"}).status_code == 200
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert facts.stale_keys(db, p, {"facts": {"risks.risks": 1, "risks.assumptions": 0}}) == ["risks.risks"]
        assert facts.stale_keys(db, p, {"blocks": []}) == []


def test_revisions_deleted_with_project(proj, monkeypatch):
    from app.services import storage
    monkeypatch.setattr(storage, "enabled", lambda: False)
    code, c, _ = proj
    assert c.put(_url(code, "risks.risks"), json={"value": "工期紧"}, headers={"If-Match": "0"}).status_code == 200
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        counts = deletion.purge(db, p)
        db.commit()
        assert counts["project_facts"] == 1
        assert not db.scalars(select(ProjectFactRevision).where(ProjectFactRevision.project_id == p.id)).first()


def test_non_member_404(proj):
    code, _, _ = proj
    other = create_user(("consultant",))
    with logged_in_client(app, other) as c:
        assert c.get(_url(code)).status_code == 404
        assert c.put(_url(code, "risks.risks"), json={"value": "x"}, headers={"If-Match": "0"}).status_code == 404
        assert c.get(_url(code, "risks.risks") + "/revisions").status_code == 404


def test_migration_moves_profile_values(tmp_path):
    """迁移 0107：画像值迁入全景，前后一致；回滚删表、画像表不动。"""
    from alembic import command
    from app.core.migrate import alembic_config, upgrade_to_head
    eng = create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    upgrade_to_head(eng)
    with eng.begin() as conn:
        command.downgrade(alembic_config(conn), "0104_audit_project_idx")
    assert "project_facts" not in inspect(eng).get_table_names()
    now = datetime.now(UTC)
    with eng.begin() as conn:
        pid = conn.execute(insert(Project.__table__).values(code="MIG-A", service="SOC 运营体系设计", industry="银行",
                                                            tier="standard")).inserted_primary_key[0]
        for k, v in (("budget", "200 万"), ("audience", "CISO 关注运营指标"), ("avoid_topics", "")):
            conn.execute(insert(ProjectProfileValue.__table__).values(project_id=pid, key=k, value=v, updated_by="pm",
                                                                      updated_at=now))
    with eng.begin() as conn:
        command.upgrade(alembic_config(conn), "0107_project_facts")
    with eng.connect() as conn:
        got = {r.key: r.value for r in conn.execute(select(ProjectFact.__table__))}
        revs = conn.execute(text("SELECT count(*) FROM project_fact_revisions")).scalar()
    assert got == {"constraints.budget": "200 万", "stakeholders.audience": "CISO 关注运营指标"}
    assert revs == 2
    with eng.begin() as conn:
        command.downgrade(alembic_config(conn), "0104_audit_project_idx")
    names = inspect(eng).get_table_names()
    assert "project_facts" not in names and "project_fact_revisions" not in names
    with eng.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM project_profile_values")).scalar() == 3
    eng.dispose()
