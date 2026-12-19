"""六期 issue 1687 第 3、4 条：回收 › 追问清单“转交其他部门”与“已闭合追问”（演示 v10 P9H.xfer、P9H.folclosed）。

- GET /research/asks?status=done 列已闭合（closed + dropped），每条带闭合日期与方式（reason）；
- POST /research/asks/{id}/transfer：未闭合追问转给另一个在用部门——原条闭合（方式“转交 部门”），
  对新部门生成一条追问（origin=transfer，origin_ref=原编号，按该部门下一场派发，没有则书面追问表）；
  部门须是项目全景 › 干系人里在用的部门，不能转给原部门，已闭合的不能转，补充说明过机密级检测；
- 审计只记编号与部门，不记追问原文；非项目成员 404。只用虚拟客户。
"""
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Project, ResearchAsk

from .conftest import create_user, logged_in_client
from .test_collect_summary_1505 import proj  # noqa: F401
from .test_source_map_1529 import _put

KEY = "stakeholders.departments"


def _ask(code: str, no: str, status: str = "open", dept: str = "信息科技部", reason: str = "") -> int:
    with SessionLocal() as db:
        pid = db.scalar(select(Project.id).where(Project.code == code))
        a = ResearchAsk(project_id=pid, code=no, checkpoint="CP-1", dept=dept, kind="ask", text="虚拟追问：评估结果如何进预算",
                        origin="note", status=status, reason=reason, created_by="t")
        db.add(a)
        db.commit()
        return a.id


def test_closed_list_has_date_and_way(proj):  # noqa: F811
    code, c = proj
    _ask(code, "Z-01")
    _ask(code, "Z-02", "closed", reason="下一场已问到")
    _ask(code, "Z-03", "dropped", reason="客户确认不涉及")
    r = c.get(f"/api/projects/{code}/research/asks", params={"status": "done"})
    assert r.status_code == 200, r.text
    got = {a["code"]: a for a in r.json()["asks"]}
    assert set(got) == {"Z-02", "Z-03"}
    assert got["Z-02"]["reason"] == "下一场已问到" and "closed_at" in got["Z-02"]
    assert [a["code"] for a in c.get(f"/api/projects/{code}/research/asks").json()["asks"]] == ["Z-01"]


def test_transfer_closes_and_makes_new_ask(proj):  # noqa: F811
    code, c = proj
    _put(c, code, KEY, "信息科技部\n风险管理部\n运营管理部｜刘主管｜已退出调研（2026-12-10）")
    aid = _ask(code, "Z-01")
    u = f"/api/projects/{code}/research/asks/{aid}/transfer"
    assert c.post(u, json={"dept": "信息科技部"}).status_code == 422          # 原部门
    assert c.post(u, json={"dept": "运营管理部"}).status_code == 422          # 停用部门
    assert c.post(u, json={"dept": "风险管理部", "note": "口令是 password=Abc123456!"}).status_code == 422
    r = c.post(u, json={"dept": "风险管理部", "note": "预算口径归风险管理部"})
    assert r.status_code == 200, r.text
    new = r.json()["ask"]
    assert new["dept"] == "风险管理部" and new["origin"] == "transfer" and new["origin_ref"] == "Z-01"
    assert new["status"] == "open" and new["checkpoint"] == "CP-1" and "预算口径" in new["text"]
    done = {a["code"]: a for a in c.get(f"/api/projects/{code}/research/asks", params={"status": "done"}).json()["asks"]}
    assert done["Z-01"]["reason"] == "转交 风险管理部"
    opened = c.get(f"/api/projects/{code}/research/asks").json()["asks"]
    assert [a["dept"] for a in opened] == ["风险管理部"]
    assert c.post(u, json={"dept": "风险管理部"}).status_code == 409           # 已闭合不能再转
    assert c.post(f"/api/projects/{code}/research/asks/999999/transfer", json={"dept": "风险管理部"}).status_code == 404
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "research.ask_transfer",
                                              AuditLog.project_code == code)).all()
        assert len(a) == 1 and "评估结果" not in a[0].detail and "预算口径" not in a[0].detail


def test_non_member_404(proj):  # noqa: F811
    code, _ = proj
    aid = _ask(code, "Z-01")
    other = logged_in_client(app, create_user(("consultant",), {}))
    assert other.get(f"/api/projects/{code}/research/asks", params={"status": "done"}).status_code == 404
    assert other.post(f"/api/projects/{code}/research/asks/{aid}/transfer", json={"dept": "风险管理部"}).status_code == 404
    other.__exit__(None, None, None)
