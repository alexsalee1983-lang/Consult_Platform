"""#1299（依据 #1240）：承接上一期项目只承接去标识结论（app/project/carryover.py）。

入口：立项时选上一期项目（predecessor，立项人须是上一期项目成员，项目未删除），记进立项快照，立项后不变。
承接内容：上一期严格保护项目的有效摘要卡里，deid_check 结论为“通过”的评估项、现状、数量级；
不承接现场证据编号、签字单编号、同意文号、上传人，不承接任何原文；标准保护项目没有摘要卡，不承接。
新项目成员可看（非成员 404）；审计只记张数，不记内容。"""
import secrets
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal, utcnow
from app.main import app
from app.models import AuditLog, Project
from app.models.consent import SummaryCard

from .conftest import create_user, logged_in_client

TODAY = clock.today().isoformat()
CONSENT = {"doc_ref": "数据处理计划-07", "signed_on": (clock.today() - timedelta(days=3)).isoformat()}
CARDS = [
    {"item": "特权账号复核", "finding": "特权账号近 12 个月未复核，由【信息科技部负责人】口头确认。",
     "magnitude": "约 30 个", "onsite_refs": ["D-03"], "client_reviewed_on": TODAY},
    {"item": "夜间告警响应", "finding": "夜间告警依赖值班电话通知，没有工单闭环。", "client_reviewed_on": TODAY},
    {"item": "备份演练", "finding": "备份恢复演练未覆盖核心业务。", "client_reviewed_on": TODAY},
]


def _code(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(3).upper()}"


def _new(lead, code: str, **extra):
    return lead.post("/api/projects", json={"code": code, "tier": "strict", "product": "SOC", "industry": "银行",
                                            **extra})


@pytest.fixture()
def prev():
    """上一期严格保护项目：三张摘要卡，撤下第三张。"""
    code = _code("CO")
    with SessionLocal() as db:
        db.add(Project(code=code, service="SOC 运营体系设计", industry="银行", tier="strict"))
        db.commit()
    pm_u = create_user(("consultant",), {code: "manager"})
    lead_u = create_user(("project_lead", "consultant"), {code: "member"})
    outsider_u = create_user(("project_lead", "consultant"))
    pm, lead, outsider = (logged_in_client(app, u) for u in (pm_u, lead_u, outsider_u))
    base = f"/api/projects/{code}"
    assert pm.post(f"{base}/consents", json=CONSENT).status_code == 201
    r = pm.post(f"{base}/summary-cards", json={"sign_ref": "QZ-2026-031", "cards": CARDS})
    assert r.status_code == 201, r.text
    assert pm.post(f"{base}/summary-cards/S-03/withdraw").status_code == 200
    yield code, pm, lead, outsider, lead_u[0]
    for c in (pm, lead, outsider):
        c.__exit__(None, None, None)


def test_create_with_predecessor_and_read_carryover(prev):
    code, pm, lead, outsider, lead_name = prev
    new = _code("CO")
    assert _new(lead, new, predecessor="NOPE-X").status_code == 422             # 不存在
    assert _new(outsider, new, predecessor=code).status_code == 422              # 不是上一期成员：与不存在一样
    r = _new(lead, new, predecessor=code.lower())
    assert r.status_code == 201, r.text

    out = lead.get(f"/api/projects/{new}/carryover").json()
    assert out["predecessor"] == code
    assert [c["item"] for c in out["cards"]] == ["特权账号复核", "夜间告警响应"]     # 撤下的不承接
    assert all(c["deid"] == "通过" for c in out["cards"])
    assert set(out["cards"][0]) == {"item", "finding", "magnitude", "deid"}          # 不带现场编号、签字单、上传人
    assert out["cards"][0]["magnitude"] == "约 30 个"
    assert outsider.get(f"/api/projects/{new}/carryover").status_code == 404

    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.project_code == new)).all()
    text = " ".join((a.detail or "") for a in logs)
    assert "特权账号" not in text and "工单闭环" not in text
    assert any(a.action == "project.carryover" for a in logs)


def test_only_deid_pass_cards_carried(prev):
    """库里残留直接标识（如历史数据）的卡，deid_check 不是“通过”就不承接，只计数。"""
    code, pm, lead, outsider, lead_name = prev
    with SessionLocal() as db:
        card = db.scalar(select(SummaryCard).join(Project).where(Project.code == code, SummaryCard.code == "S-02"))
        card.finding = "夜间告警由 13812345678 值班电话通知。"
        db.commit()
    new = _code("CO")
    assert _new(lead, new, predecessor=code).status_code == 201
    out = lead.get(f"/api/projects/{new}/carryover").json()
    assert [c["item"] for c in out["cards"]] == ["特权账号复核"]
    assert out["skipped"] == 1


def test_no_predecessor_and_deleted_predecessor(prev):
    code, pm, lead, outsider, lead_name = prev
    plain = _code("CO")
    assert _new(lead, plain).status_code == 201
    out = lead.get(f"/api/projects/{plain}/carryover").json()
    assert out["predecessor"] == "" and out["cards"] == []

    new = _code("CO")
    assert _new(lead, new, predecessor=code).status_code == 201
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        p.deleted_at = utcnow()                      # 删除后摘要卡已清空；这里只看标记
        db.commit()
    out = lead.get(f"/api/projects/{new}/carryover").json()
    assert out["predecessor"] == code and out["cards"] == [] and "已删除" in out["note"]
    assert _new(lead, _code("CO"), predecessor=code).status_code == 422          # 已删除的不能再选


def test_standard_predecessor_carries_nothing():
    code = _code("CO")
    with SessionLocal() as db:
        db.add(Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard"))
        db.commit()
    lead = logged_in_client(app, create_user(("project_lead", "consultant"), {code: "member"}))
    new = _code("CO")
    assert _new(lead, new, predecessor=code).status_code == 201
    out = lead.get(f"/api/projects/{new}/carryover").json()
    assert out["cards"] == [] and "标准保护" in out["note"]
    lead.__exit__(None, None, None)


def _carry_logs(code: str) -> list[AuditLog]:
    with SessionLocal() as db:
        return db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                 AuditLog.action == "project.carryover")).all()


def test_reader_must_still_be_predecessor_member(prev):
    """issue 2280：读取时再核对上一期成员资格；立项后退出上一期（或新项目里其他成员不是上一期成员）只给计数与说明。"""
    from app.models import ProjectMember, User

    code, pm, lead, outsider, lead_name = prev
    new = _code("CO")
    assert _new(lead, new, predecessor=code).status_code == 201
    with SessionLocal() as db:
        p_prev = db.scalar(select(Project).where(Project.code == code))
        u = db.scalar(select(User).where(User.username == lead_name))
        db.delete(db.get(ProjectMember, (p_prev.id, u.id)))
        db.commit()
    out = lead.get(f"/api/projects/{new}/carryover").json()
    assert out["predecessor"] == code and out["cards"] == []
    assert out["withheld"] == 2 and "不是上一期项目" in out["note"]
    assert "特权账号" not in str(out)


def test_carryover_audited_once_at_create_not_per_get(prev):
    """issue 2280：承接审计只在立项承接时记一次，每次 GET 不再写。"""
    code, pm, lead, outsider, lead_name = prev
    new = _code("CO")
    assert _new(lead, new, predecessor=code).status_code == 201
    assert len(_carry_logs(new)) == 1
    for _ in range(3):
        assert lead.get(f"/api/projects/{new}/carryover").status_code == 200
    logs = _carry_logs(new)
    assert len(logs) == 1 and code in (logs[0].detail or "")
    plain = _code("CO")
    assert _new(lead, plain).status_code == 201
    lead.get(f"/api/projects/{plain}/carryover")
    assert _carry_logs(plain) == []
