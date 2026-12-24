"""六期 A256（#2138）：e2e 分段种子造数 CLI——按关口造“该关口已放行”的项目状态，只在开发、测试环境。
每段造完断言下一关口前置条件就绪；生产环境拒绝并审计。只用虚拟客户。"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from app.cli.e2e_seed import ACTION
from app.cli import main as cli_main
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import AuditLog, Project, QualityReview
from app.project import collect_summary, gate0, gates, kb_precheck, quality
from app.services import storage

from .conftest import create_user

LATE = {"blocked": 2, "chapters": [], "gaps": 2, "expected_by": None, "undated": 2, "late": True}


@pytest.fixture()
def users(monkeypatch):
    monkeypatch.setattr(kb_precheck, "view", lambda db, p, pre=None: {"tradeoff": LATE, "need_by": "2027-03-01",
                                                                       "chapters": [], "gaps": []})
    pm = create_user(("consultant",), {})[0]
    lead = create_user(("consultant", "project_lead"), {})[0]
    writer = create_user(("consultant",), {})[0]
    return pm, lead, writer


def _run(capsys, stage: str, pm: str, lead: str, *extra: str) -> tuple[int, dict]:
    rc = cli_main(["e2e-seed", "--product", "SOC", "--stage", stage, "--manager", pm, "--lead", lead, *extra])
    out = capsys.readouterr().out.strip().splitlines()
    return rc, json.loads(out[-1]) if out else {}


def _project(code: str):
    db = SessionLocal()
    p = db.scalar(select(Project).where(Project.code == code))
    return db, p


def test_gate0_released_and_gate1_preconditions_next(users, capsys):
    pm, lead, _ = users
    rc, out = _run(capsys, "gate0", pm, lead)
    assert rc == 0, out
    assert out["stage"] == "gate0" and out["project"].startswith("BANK-") and out["manager"] == pm
    db, p = _project(out["project"])
    with db:
        assert gate0.state(db, p) is not None                      # 关口 0 已放行（锁了合同要点基线）
        from app.project import intake
        assert intake.gate1_missing(db, p) == []                   # 段 2（启动会）D1 签署的关口 1 进入条件齐
        assert not intake.data_missing(db, p)                      # 授权已登记，客户资料入口不拦
        g1 = gates.brief(db, p, "1")
        assert g1["status"] == "open"                              # 关口① 只差会后签回的范围确认单
        assert [c["key"] for c in gates.checks(db, p, "1") if not c["met"]] == ["scope_signed"]


def test_gate1_released_collect_next(users, capsys):
    pm, lead, _ = users
    rc, out = _run(capsys, "gate1", pm, lead)
    assert rc == 0, out
    db, p = _project(out["project"])
    with db:
        assert gates.brief(db, p, "1")["status"] == "passed"
        assert collect_summary.released(db, p) is None
        keys = [c["key"] for c in collect_summary.gate(db, p) if not c["ok"]]
        assert keys == ["materials"]                               # 段 3 在现场调研里回收资料后放行


def test_collect_released_d4_next(users, capsys):
    pm, lead, _ = users
    rc, out = _run(capsys, "collect", pm, lead)
    assert rc == 0, out
    db, p = _project(out["project"])
    with db:
        assert collect_summary.released(db, p) is not None
        from app.project import stages
        assert p.phase >= stages.ANALYSIS                          # 进分析段：段 4 做 D3 / D4
        assert all(c["ok"] for c in collect_summary.gate(db, p))
        assert gates.brief(db, p, "2")["status"] == "open"


def test_d4_signed_with_client_ack_gate2_ready(users, capsys, monkeypatch):
    pm, lead, writer = users
    done = {}

    def fake_execute(review_id, ctx):                              # 评审由模型做，本测试打桩为通过（同 test_d2pack）
        with SessionLocal() as db:
            r = db.get(QualityReview, review_id)
            r.status = "done"
            db.commit()
            done[review_id] = True

    monkeypatch.setattr(quality, "execute_review", fake_execute)
    monkeypatch.setattr(storage, "enabled", lambda: True)          # 客户确认文件进对象存储，本测试打桩
    monkeypatch.setattr(storage, "put", lambda area, key, data, content_type="": None)
    monkeypatch.setattr(quality, "gate", lambda db, d: quality.Gate(
        ok=True, reasons=[], review=db.scalar(select(QualityReview).where(
            QualityReview.deliverable_id == d.id).order_by(QualityReview.id.desc())), waived=0))
    rc, out = _run(capsys, "d4", pm, lead, "--writer", writer)
    assert rc == 0, out
    assert len(done) == 2                                          # D3、D4 各跑一次评审
    db, p = _project(out["project"])
    with db:
        st = {d.code: d.status for d in p.deliverables}
        assert st["D3"] == "signed" and st["D4"] == "signed"
        g2 = gates.brief(db, p, "2")
        assert g2["ready"] is True and g2["status"] == "ready"     # 中期汇报会后关口② 可放行


def test_d4_needs_writer(users, capsys):
    pm, lead, _ = users
    rc, out = _run(capsys, "d4", pm, lead)
    assert rc == 2 and out["ok"] is False and "写签分离" in out["reason"]


def test_knowledge_late_without_lead_says_why(users, capsys):
    pm, _, _ = users
    rc = cli_main(["e2e-seed", "--product", "SOC", "--stage", "gate0", "--manager", pm, "--lead", ""])
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert rc == 2 and out["ok"] is False and out["step"] == "knowledge" and "业务负责人" in out["reason"]


def test_refused_in_prod(users, capsys, monkeypatch):
    pm, lead, _ = users
    monkeypatch.setattr(get_settings(), "app_env", "prod")
    with SessionLocal() as db:
        before = db.scalar(select(Project.id).order_by(Project.id.desc()).limit(1))
    rc = cli_main(["e2e-seed", "--product", "SOC", "--stage", "gate0", "--manager", pm, "--lead", lead])
    assert rc == 1 and "测试环境" in capsys.readouterr().err
    with SessionLocal() as db:
        assert db.scalar(select(Project.id).order_by(Project.id.desc()).limit(1)) == before
        row = db.scalars(select(AuditLog).where(AuditLog.action == ACTION)
                         .order_by(AuditLog.id.desc())).first()
        assert row is not None and row.result == "denied"


def test_unknown_manager(capsys):
    rc = cli_main(["e2e-seed", "--product", "SOC", "--stage", "gate0", "--manager", "nobody-x"])
    assert rc == 1 and "没有用户" in capsys.readouterr().err
