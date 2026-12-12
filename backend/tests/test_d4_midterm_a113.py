"""六期 A113：⑫ D4 工作页与中期汇报、⑬ 中期汇报回流（复用 A103 会议表）。只用虚拟数据。

依据：docs/工作项编号.md A113；docs/项目交付整体框架.md ⑫⑬、示意 36。
评估项与事实沿用 A112 测试的种子（test_gap_judgement._seed）：F-01 高风险不符合、F-03 部分符合（知识勉强）、
F-06 已签署不符合，其余符合。
"""
import io
import json

import pytest
from pptx import Presentation
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, ChangeOrder, Confirmation, Customization, Finding, Meeting, Project
from app.project import d4_midterm, kb_writable

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project
from .test_gap_judgement import _seed
from .test_meetings_a103 import _stale, _written

RET = "d4/midterm-return"


def _kb_result() -> dict:
    ok = {"slot": "SOC-D4-ok", "layer": "依据", "state": "ok", "reasons": [], "checkpoint": "X.1"}
    weak = {"slot": "SOC-D4-mtd", "layer": "方法", "state": "weak", "reasons": ["untrusted"], "checkpoint": "X.2"}
    miss = {"slot": "SOC-D4-basis", "layer": "依据", "state": "missing", "reasons": ["none"], "checkpoint": "X.3"}

    def ch(seq: int, status: str, slots: list[dict]) -> dict:
        return {"chapter": f"SOC.D4.ch{seq}", "title": "", "status": status, "slots": slots}
    return {"industry": "银行", "jurisdiction": "CN", "rate": 50, "chapter_list": [
        ch(1, "writable", [ok]), ch(2, "weak", [ok, weak]), ch(3, "blocked", [miss])]}


@pytest.fixture()
def proj(monkeypatch):
    monkeypatch.setattr(kb_writable, "_run", lambda db, p, eng=None: ("SOC", _kb_result()))
    code = _new_project()
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    pm = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    _seed(code)
    return code, member, pm


def _url(code: str, tail: str) -> str:
    return f"/api/projects/{code}/{tail}"


# ⑫ D4 文稿型骨架：章节知识可写点、知识勉强章节出骨架、只放待你处理、附录发现表与热力图
def test_workpage_skeleton_todo_and_appendix(proj):
    code, member, _ = proj
    r = member.get(_url(code, "d4/workpage"))
    assert r.status_code == 200, r.text
    w = r.json()
    secs = {s["seq"]: s for s in w["sections"]}
    assert [s["title"] for s in w["sections"]] == ["总体结论", "发现表", "成熟度初判", "差距热力图", "分域分析"]
    assert secs[1]["mode"] == "write" and secs[1]["points"] == ["SOC-D4-ok"]
    assert secs[2]["mode"] == "skeleton" and "SOC-D4-mtd" in secs[2]["skeleton"] and "待顾问补写" in secs[2]["skeleton"]
    assert secs[3]["mode"] == "blocked" and secs[3]["gaps"][0]["slot"] == "SOC-D4-basis"
    assert secs[4]["mode"] == "write" and secs[4]["skeleton"] == ""              # 需求未定义的章照常写
    kinds = {t["kind"] for t in w["todo"]}
    assert {"gap_review", "kb_blocked", "kb_weak"} <= kinds                     # 只放待你处理
    assert all(t["count"] > 0 for t in w["todo"])
    gap = next(t for t in w["todo"] if t["kind"] == "gap_review")
    assert set(gap["fids"]) == {"F-01", "F-03", "F-04", "F-05"}
    # 附录：发现表（不符合 / 部分符合）与影响 × 可能性热力图
    assert [f["fid"] for f in w["appendix"]["findings"]] == ["F-01", "F-03", "F-06"]
    heat = w["appendix"]["heatmap"]
    assert heat["levels"] == ["高", "中", "低"]
    assert heat["grid"][0][0] == 1                                              # F-01 影响高 × 可能性高
    assert sum(sum(row) for row in heat["grid"]) == 5                           # F-06 没有影响等级，不进格
    assert w["basis"]["d3_client"] == "none" and w["client_ack"]["confirmed"] is False


# 中期汇报 PPT 由 D4 抽页：结论 + 热力图 + 前 5 项高风险 + 请您确认
def test_midterm_pptx_pages(proj):
    code, member, _ = proj
    r = member.get(_url(code, "d4/midterm.pptx"))
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.presentationml")
    prs = Presentation(io.BytesIO(r.content))
    texts = ["\n".join(sh.text_frame.text for sh in s.shapes if sh.has_text_frame) for s in prs.slides]
    tables = [[[c.text for c in row.cells] for row in sh.table.rows] for s in prs.slides for sh in s.shapes
              if sh.has_table]
    joined = "\n".join(texts)
    for title in ("总体结论", "差距热力图", "前 5 项高风险", "请您确认"):
        assert title in joined
    assert "草稿" in joined                                                       # D4 未签署
    top = next(t for t in tables if t[0][0] == "编号")
    assert 2 <= len(top) <= 6 and top[1][0] == "F-01"
    assert "接受" in joined and "补证" in joined and "改措辞" in joined
    assert "测评结论" not in joined and "认证结论" not in joined.replace("不是测评或认证结论", "")
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "d4.midterm_export")
                       .order_by(AuditLog.id.desc())).first()
        assert a is not None and "夜间无人值守" not in str(a.detail)


# issue 1361（54-v4 f-m3-pre）：管理层版 / 部门版；部门版逐能力域展开差距，管理层版不展开
def test_midterm_pptx_dept_version(proj):
    code, member, _ = proj

    def deck(q: str) -> tuple[list[str], int]:
        r = member.get(_url(code, f"d4/midterm.pptx{q}"))
        assert r.status_code == 200, r.text
        prs = Presentation(io.BytesIO(r.content))
        texts = ["\n".join(sh.text_frame.text for sh in s.shapes if sh.has_text_frame) for s in prs.slides]
        return texts, len(prs.slides)
    mgmt, n_mgmt = deck("")
    dept, n_dept = deck("?version=dept")
    for texts in (mgmt, dept):
        for title in ("调研开展情况", "总体结论", "差距热力图", "前 5 项高风险", "请您确认", "下一步"):
            assert any(title in t for t in texts)
    assert any("分领域差距" in t for t in mgmt) and not any("分领域差距 · " in t for t in mgmt)
    assert sum("分领域差距 · " in t for t in dept) >= 1 and n_dept > n_mgmt
    assert member.get(_url(code, "d4/midterm.pptx?version=x")).status_code == 422
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "d4.midterm_export")
                       .order_by(AuditLog.id.desc())).first()
        assert a is not None and json.loads(a.detail).get("version") == "dept"


# ⑬ 回流复用 A103：接受 / 不接受补证 / 改措辞，新章转变更单，口径进定制项，刷新 D4 并给 D5 / D7 / D8 标需更新
def test_midterm_return_flow(proj):
    code, member, pm = proj
    _written(code, "D4", "D5", "D6", "D7", "D8")
    r = member.post(_url(code, RET))
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["kind"] == "midterm" and m["status"] == "open"
    items = {i["key"]: i for i in m["items"]}
    assert set(items) == {"F-01", "F-03", "F-06", d4_midterm.NEW_KEY, d4_midterm.WORDING_KEY}
    assert member.post(_url(code, RET)).json()["id"] == m["id"]                  # 未确认前不重复建
    # 通用会议接口能看，但不能按启动会规则点选或确认
    assert member.get(_url(code, f"meetings/{m['id']}")).status_code == 200
    g = member.post(_url(code, f"meetings/{m['id']}/items/{items['F-01']['id']}"), json={"result": "confirm"})
    assert g.status_code == 409

    def mark(key: str, result: str, value: str = "") -> object:
        return member.post(_url(code, f"{RET}/items/{items[key]['id']}"), json={"result": result, "value": value})
    assert mark("F-01", "maybe").status_code == 422
    assert mark("F-01", "reword").status_code == 422                            # 改措辞必须写新措辞
    assert mark("F-01", "reword", "口令是 P@ssw0rd!2026 请勿外传").status_code == 422
    assert mark(d4_midterm.NEW_KEY, "accept").status_code == 422                 # 新章项只能 无 / 写需求
    assert pm.post(_url(code, f"{RET}/confirm")).status_code == 409             # 还有没点的
    assert mark("F-01", "reword", "夜间由值班经理远程值守（虚拟）").status_code == 200
    assert mark("F-03", "evidence").status_code == 200
    assert mark("F-06", "accept").status_code == 200
    assert mark(d4_midterm.NEW_KEY, "change", "增加一章“数据安全专题”（D4）").status_code == 200
    assert mark(d4_midterm.WORDING_KEY, "change", "统一称“安全运营中心”，不用“SOC 平台”").status_code == 200
    pv = member.get(_url(code, f"{RET}/preview")).json()
    kinds = {e["kind"] for e in pv["effects"]}
    assert {"reword", "evidence", "change_order", "customization", "stale"} <= kinds
    assert member.post(_url(code, f"{RET}/confirm")).status_code == 403          # 只有项目经理能确认
    r = pm.post(_url(code, f"{RET}/confirm"))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "confirmed" and out["stale_sections"] == 4
    assert _stale(code) == {"D4", "D5", "D7", "D8"}
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        f = {x.fid: x for x in db.scalars(select(Finding).where(Finding.project_id == p.id))}
        assert f["F-01"].current == "夜间由值班经理远程值守（虚拟）"
        assert f["F-03"].conclusion == "insufficient"
        assert db.scalar(select(Confirmation).where(Confirmation.project_id == p.id, Confirmation.kind == "证据不足",
                                                    Confirmation.title.like("F-03%"))) is not None
        co = db.scalar(select(ChangeOrder).where(ChangeOrder.project_id == p.id))
        assert co is not None and co.source == d4_midterm.SOURCE and co.affects == ["D4"]
        cz = db.scalar(select(Customization).where(Customization.project_id == p.id))
        assert cz is not None and cz.source == "midterm" and cz.kind == "wording" and cz.status == "active"
        assert db.scalar(select(Meeting).where(Meeting.project_id == p.id, Meeting.kind == "midterm")).status \
            == "confirmed"
        a = db.scalars(select(AuditLog).where(AuditLog.action == "d4.midterm_confirm")).all()
        assert a and "远程值守" not in str(a[-1].detail) and "安全运营中心" not in str(a[-1].detail)
    assert mark("F-01", "accept").status_code == 409                             # 已确认的不能再改
    # 确认后可再开下一轮
    assert member.post(_url(code, RET)).json()["id"] != m["id"]


# 客户全部接受：不刷新 D4、不标下游、不出变更单和定制项
def test_midterm_all_accepted_no_refresh(proj):
    code, member, pm = proj
    _written(code, "D4", "D5")
    m = member.post(_url(code, RET)).json()
    for i in m["items"]:
        res = "accept" if i["category"] == "K" else "none"
        assert member.post(_url(code, f"{RET}/items/{i['id']}"), json={"result": res}).status_code == 200
    r = pm.post(_url(code, f"{RET}/confirm"))
    assert r.status_code == 200 and r.json()["stale_sections"] == 0
    assert _stale(code) == set()
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert db.scalar(select(ChangeOrder).where(ChangeOrder.project_id == p.id)) is None
        assert db.scalar(select(Customization).where(Customization.project_id == p.id)) is None


def test_non_member_404(proj):
    code, _, _ = proj
    other = logged_in_client(app, create_user(("consultant",), {}))
    for path in ("d4/workpage", "d4/midterm.pptx", RET):
        assert other.get(_url(code, path)).status_code == 404
    assert other.post(_url(code, RET)).status_code == 404
