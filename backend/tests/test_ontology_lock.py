"""六期 #1584（总成 v3.5 5.x 本体版本锁定）：关口 0 放行锁本体版本；本体升版出影响清单，项目经理选升级 / 保持，审计原 / 新版本。
只用虚拟客户；本体升版用打桩的目录模拟。"""
from __future__ import annotations

import copy

from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Finding, Project
from app.project import ontology_lock

from .conftest import create_user, logged_in_client
from .test_gate0 import _choose_all, gate  # noqa: F401  （fixture 复用）


def _release(c, code: str) -> None:
    _choose_all(c, code)
    assert c.post(f"/api/projects/{code}/gate0/release").status_code == 200


def _bump(monkeypatch) -> tuple[str, str]:
    """模拟本体升版：改一个 SOC 检查点的目标、删一个 SOC 检查点；返回（改动的检查点、它的控制项）。"""
    cat = copy.deepcopy(ontology_lock._catalog())
    soc = [c for c in cat["controls"] if c.get("product") == "SOC" and len(c.get("checkpoints") or []) >= 2]
    first, second = soc[0], soc[1]
    first["checkpoints"][0] = {**first["checkpoints"][0], "objective": "改过的检查目标"}
    second["checkpoints"].pop()
    cat["version"] = "v1"
    monkeypatch.setattr(ontology_lock, "_catalog", lambda: cat)
    return f"{first['id']}.{first['checkpoints'][0]['id']}", first["id"]


def test_not_locked_before_gate0(gate):  # noqa: F811
    code, c, _ = gate
    v = c.get(f"/api/projects/{code}/ontology-lock").json()
    assert v["locked"] is None and v["impact"] is None and "decide" not in v["allowed_actions"]
    assert c.post(f"/api/projects/{code}/ontology-lock/decide", json={"choice": "keep"}).status_code == 409


def test_gate0_locks_ontology_and_no_change_no_prompt(gate):  # noqa: F811
    code, c, _ = gate
    _release(c, code)
    assert c.get(f"/api/projects/{code}/gate0").json()["released"]["ontology_version"] == "v0"
    v = c.get(f"/api/projects/{code}/ontology-lock").json()
    assert v["locked"]["version"] == "v0" and v["locked"]["digest"] == v["current"]["digest"]
    assert v["upgrade_available"] is False and v["impact"] is None
    assert c.post(f"/api/projects/{code}/ontology-lock/decide", json={"choice": "upgrade"}).status_code == 409


def test_bump_lists_impact_member_cannot_decide(gate, monkeypatch):  # noqa: F811
    code, c, m = gate
    _release(c, code)
    node, ctrl = _bump(monkeypatch)
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add(Finding(project_id=p.id, fid="F-01", control_code=ctrl, item="要点", evidence_refs=["E-1", "E-2"]))
        db.commit()
    v = c.get(f"/api/projects/{code}/ontology-lock").json()
    assert v["upgrade_available"] is True and v["current"]["version"] == "v1"
    imp = v["impact"]
    kinds = {x["node"]: x["change"] for x in imp["nodes"]}
    assert kinds[node] == "changed" and "removed" in kinds.values()
    assert ctrl in imp["controls"]
    assert imp["evidence_rows"] == [{"fid": "F-01", "control": ctrl, "evidence": 2}]
    assert [s["seq"] for s in imp["report_sections"]] == [2, 5]       # 被报告引用 → 发现表、分域分析
    assert "decide" in v["allowed_actions"]
    mv = m.get(f"/api/projects/{code}/ontology-lock").json()
    assert "decide" not in mv["allowed_actions"]
    assert m.post(f"/api/projects/{code}/ontology-lock/decide", json={"choice": "upgrade"}).status_code == 403
    assert c.post(f"/api/projects/{code}/ontology-lock/decide", json={"choice": "x"}).status_code == 422


def test_keep_then_upgrade_audits_versions(gate, monkeypatch):  # noqa: F811
    code, c, _ = gate
    _release(c, code)
    _bump(monkeypatch)
    r = c.post(f"/api/projects/{code}/ontology-lock/decide", json={"choice": "keep"})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["locked"]["version"] == "v0" and v["kept"] is True and v["history"][-1]["choice"] == "keep"
    r = c.post(f"/api/projects/{code}/ontology-lock/decide", json={"choice": "upgrade"})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["locked"]["version"] == "v1" and v["upgrade_available"] is False and len(v["history"]) == 2
    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                 AuditLog.action == "project.ontology.decide",
                                                 AuditLog.result == "allowed")).all()
        assert len(logs) == 2
        assert all("v0" in (a.detail or "") and "v1" in (a.detail or "") for a in logs)
        assert all("改过的检查目标" not in (a.detail or "") for a in logs)      # 不记原文


def test_non_member_404(gate):  # noqa: F811
    code, _, _ = gate
    with logged_in_client(app, create_user(("consultant",))) as o:
        assert o.get(f"/api/projects/{code}/ontology-lock").status_code == 404
        assert o.post(f"/api/projects/{code}/ontology-lock/decide", json={"choice": "keep"}).status_code == 404
