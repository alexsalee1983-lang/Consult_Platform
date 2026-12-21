"""#1869（总成附录 F.10 续第四批）：投料箱（6.4）与产品页（6.6）验收用例里后端可判的条件。
只用虚拟数据；其余用例对照见 PR 描述。"""
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import intake
from app.main import app
from app.models import AuditLog, KbUpload, Project
from app.services import owner_gate

from .conftest import create_user, logged_in_client
from .kb_samples import SOC_MD
from .test_doc_templates import _tpl, mem  # noqa: F401  公司模板夹具与样例


def _strict(code: str) -> None:
    with SessionLocal() as db:
        db.add(Project(code=code, service="SOC 运营体系设计", industry="制造", tier="strict"))
        db.commit()


def _drop(c: TestClient, name: str, data: bytes, client: str = ""):
    return c.post("/api/kb/intake", data={"client": client} if client else {},
                  files={"file": (name, data, "application/octet-stream")})


def test_ac_kfeed_06_strict_project_by_client_code_refused() -> None:
    """AC-kfeed-06（5.11 第 7 条）：投料箱只问客户代号；代号是自己所在的严格保护项目时直接拒收，
    写一句原因，不存不解析，审计记 strict_tier。"""
    code = f"MFG-{uuid.uuid4().hex[:6].upper()}"
    _strict(code)
    name = create_user(("consultant",), projects={code: "member"})
    with logged_in_client(app, name) as c, SessionLocal() as db:
        before = db.scalar(select(KbUpload.id).order_by(KbUpload.id.desc()).limit(1)) or 0
        r = _drop(c, "做法.md", SOC_MD.encode(), client=code.lower())
        assert r.status_code == 422 and r.json()["detail"] == intake.STRICT_REJECT
        assert intake.STRICT_REJECT == "严格保护项目资料不出现场，不收投料"
        assert db.scalar(select(KbUpload.id).where(KbUpload.id > before)) is None
        a = db.scalars(select(AuditLog).where(AuditLog.action == "kb.intake", AuditLog.actor == name[0])
                       .order_by(AuditLog.id.desc())).first()
        assert a is not None and a.result == "blocked" and "strict_tier" in str(a.detail)
        r = c.post("/api/kb/intake", data={"project": code},
                   files={"file": ("做法.md", SOC_MD.encode(), "application/octet-stream")})
        assert r.status_code == 422 and r.json()["detail"] == intake.STRICT_REJECT


def test_ac_kfeed_06_non_member_not_told_project_exists(mem) -> None:  # noqa: F811
    """AC-kfeed-06 / 红线 6：不是该严格项目成员，代号照平台外项目收，不暴露平台上有这个项目。"""
    code = f"MFG-{uuid.uuid4().hex[:6].upper()}"
    _strict(code)
    with logged_in_client(app, create_user(("consultant",))) as c:
        r = _drop(c, "做法.md", SOC_MD.encode(), client=code)
        assert r.status_code == 201, r.text
        assert "严格" not in r.text


def test_ac_kfeed_07_client_template_message() -> None:
    """AC-kfeed-07：客户模板拒收原因一句话指到交付设置 › 客户定制。"""
    assert intake.CLIENT_TEMPLATE_REJECT.startswith("客户模板已拒收，请到交付设置 › 客户定制")


def test_ac_kfeed_08_routed_template_row_in_mine(mem) -> None:  # noqa: F811
    """AC-kfeed-08：误投的公司模板转候选后，“我投的”留一行去向（已转模板候选 → 公司模板），
    只给投料人本人；别人看不到。"""
    km = create_user(("knowledge_admin",))
    with logged_in_client(app, km) as c:
        r = _drop(c, "报告母版.docx", _tpl(cover="投料误投的公司报告母版"))
        assert r.status_code == 201 and r.json()["routed"] == "template_candidate"
        rows = c.get("/api/kb/intake/routed").json()
        mine = [x for x in rows if x["template_candidate"] == r.json()["template_candidate"]]
        assert len(mine) == 1
        assert mine[0]["status"] == "已转模板候选 → 公司模板" and mine[0]["link"] == "/settings/rules?tab=ver"
        assert "母版" not in str(mine[0])                  # 不回显文件名与原文
    with logged_in_client(app, create_user(("knowledge_admin",))) as c:
        assert all(x["template_candidate"] != r.json()["template_candidate"] for x in c.get("/api/kb/intake/routed").json())


def test_ac_kfeed_09_wanted_at_most_three() -> None:
    """AC-kfeed-09：“现在最缺”最多 3 条。"""
    assert intake.WANTED_MAX == 3
    with logged_in_client(app, create_user(("consultant",))) as c:
        assert len(c.get("/api/kb/intake/wanted").json()) <= 3


def test_ac_kfeed_10_and_kprod_09_roles() -> None:
    """AC-kfeed-10、AC-kprod-09：未登录 401；系统管理员、安全审计员、无角色读投料箱与产品页 403；不存在的产品 404。"""
    for url in ("/api/kb/intake", "/api/kb/intake/routed", "/api/kb/products/SOC"):
        assert TestClient(app).get(url).status_code == 401, url
    for roles in (("sys_admin",), ("security_auditor",), ()):
        with logged_in_client(app, create_user(roles)) as c:
            for url in ("/api/kb/intake", "/api/kb/intake/routed", "/api/kb/products/SOC"):
                assert c.get(url).status_code == 403, (roles, url)
    with logged_in_client(app, create_user(("consultant",))) as c:
        assert c.get("/api/kb/products/NOPE").status_code == 404


def test_ac_kprod_10_candidates_same_source_as_version_list() -> None:
    """AC-kprod-10（2.12 唯一数据源）：页头“待审基线候选 N”与版本与审批里该产品待审候选取同一份（owner_gate 待审）。"""
    with SessionLocal() as db:
        owner_gate.propose_template(db, "test", uuid.uuid4().hex[:16], {
            "target": "IRE-BASE", "trigger": "依据变了", "kind": "题库", "draft": "虚拟草稿", "basis": [], "agent": ""})
        db.commit()
    with logged_in_client(app, create_user(("knowledge_admin",))) as c:
        n = c.get("/api/kb/products/IRE").json()["candidates"]
    with SessionLocal() as db:
        rows = owner_gate._pending(db, owner_gate.TPL)
        listed = sum(1 for _, i in rows if str((i.value or {}).get("target", "")).startswith("IRE-"))
    assert n == listed >= 1
