"""六期 A111：D3 事实清单客户确认（app/project/d3_confirm.py）。

导出客户确认版 Excel（只含事实与证据编号，隐藏编号列、下拉“认可/有异议”、异议说明列）；导入客户反馈按隐藏编号逐条对上，
异议说明过机密级检测；逐条处理异议（补证 / 修改 / 认可）；全部确认后结项清单不再卡（#2493，总成 5.13 v3.5：调研 → 分析只看回收六条，D3 客户确认移到收尾）。虚拟客户数据。
"""
import io
import secrets
import zipfile

import pytest
import xlsxwriter
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Meeting, Project, User
from app.models.survey import SurveyAnswer, SurveyPack, SurveyQuestion
from app.project import closeout, d3_confirm, post_interview, selfeval, stages

from .conftest import create_user, logged_in_client

TAG = "".join(secrets.choice("ABCDEFGHJKLMNP") for _ in range(4))
Q1, Q2 = f"SOC-A{TAG}-001", f"SOC-A{TAG}-002"
NOTE = "值班交接记录自 2026 年起改为电子台账（虚拟）"


@pytest.fixture(scope="module", autouse=True)
def _bank():
    with SessionLocal() as db:
        for qid, text, opts in ((Q1, "告警是否按级别规定处置时限？", [{"key": "C", "label": "有分级表且工单按级别计时"}]),
                                (Q2, "夜间值班交接是否有记录？", [{"key": "B", "label": "每班有交接记录"}])):
            if db.scalar(select(SurveyQuestion).where(SurveyQuestion.qid == qid)) is None:
                db.add(SurveyQuestion(qid=qid, control="SOC.PRC.01", kind="closed", text=text, options=opts))
        db.commit()


def _project(intake: bool = False) -> tuple[str, object]:
    code = f"BANK-A{secrets.token_hex(2).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard", intake=intake)
        db.add(p)
        db.flush()
        pack = SurveyPack(project_id=p.id, code="P-01", pack_hash="0" * 64, tier="standard", qids=[Q1, Q2],
                          created_by="t")
        db.add(pack)
        db.flush()
        db.add_all([
            SurveyAnswer(project_id=p.id, pack_id=pack.id, qid=Q1, control="SOC.PRC.01", respondent_role="安全运营负责人",
                         kind="closed", value="C", fact_status="confirmed", confirmed_role="信息科技部负责人"),
            SurveyAnswer(project_id=p.id, pack_id=pack.id, qid=Q1, control="SOC.PRC.01", respondent_role="资料预填",
                         kind="closed", value="", text="E-03、E-05", fact_status="superseded", channel="prefill",
                         source="document"),
            SurveyAnswer(project_id=p.id, pack_id=pack.id, qid=Q2, control="SOC.PRC.01", respondent_role="值班组长",
                         kind="closed", value="B", fact_status="evidence"),
        ])
        db.commit()
    return code, logged_in_client(app, create_user(("consultant",), {code: "member"}))


def _rows(data: bytes) -> list[list[str]]:
    return selfeval.read_xlsx(data)


def _feedback(rows: list[list[str]], opinions: dict[str, tuple[str, str]], extra_row: bool = False) -> bytes:
    """模拟客户填回：按隐藏编号填“您的意见”和“异议说明”，可插一行客户自己加的行。"""
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    ws = wb.add_worksheet("事实清单")
    out = [list(r) for r in rows]
    for r in out[2:]:
        if r and r[0] in opinions:
            r += [""] * (7 - len(r))
            r[5], r[6] = opinions[r[0]]
    if extra_row:
        out.insert(3, ["", "", "", "客户自己加的一行", "", "有异议", "不属于清单"])
    for i, r in enumerate(out):
        ws.write_row(i, 0, r)
    wb.close()
    return buf.getvalue()


def _export(c, code: str) -> bytes:
    r = c.get(f"/api/projects/{code}/d3/client-confirm/export.xlsx")
    assert r.status_code == 200, r.text
    assert "%E2%91%A9" in r.headers["content-disposition"] and "D3" not in r.headers["content-disposition"].replace(code, "")  # ⑩，#920；项目编号随机，可能含 D3
    return r.content


def _import(c, code: str, data: bytes):
    return c.post(f"/api/projects/{code}/d3/client-confirm/import",
                  files={"file": ("反馈.xlsx", data, "application/octet-stream")})


def test_export_facts_only_hidden_ids_and_dropdown():
    code, c = _project()
    data = _export(c, code)
    rows = _rows(data)
    assert rows[0][0] == d3_confirm.MARK
    assert rows[1][:7] == list(d3_confirm.HEADER)
    keys = {r[0] for r in rows[2:] if r}
    assert keys == {Q1, Q2}
    q1 = next(r for r in rows if r and r[0] == Q1)
    assert "有分级表且工单按级别计时" in q1[3] and q1[4] == "E-03、E-05"
    q2 = next(r for r in rows if r and r[0] == Q2)
    assert q2[4] == "待补证"
    raw = zipfile.ZipFile(io.BytesIO(data))
    sheet = raw.read("xl/worksheets/sheet1.xml").decode("utf-8")
    assert 'hidden="1"' in sheet and "认可,有异议" in sheet          # 编号列隐藏，意见列下拉
    names = raw.read("xl/workbook.xml").decode("utf-8")
    assert "封面与填写说明" in names
    text = " ".join(" ".join(r) for r in rows)
    for word in ("测评结论", "认证结论", "差距", "等级", "风险"):            # 只含事实，不含判断与资质结论
        assert word not in text
    st = c.get(f"/api/projects/{code}/d3/client-confirm").json()
    assert st["status"] == "open" and st["counts"]["total"] == 2 and st["counts"]["unanswered"] == 2


def test_import_matches_hidden_id_guard_and_resolve_until_gate_green():
    code, c = _project(intake=True)
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert d3_confirm.missing(db, p) == [d3_confirm.NOT_EXPORTED]
    rows = _rows(_export(c, code))
    # 异议说明命中机密级：整份拒收，不落库
    bad = _feedback(rows, {Q1: ("有异议", "口令是 P@ssw0rd123，密钥 " + "AKIA" + "ABCDEFGHIJKLMNOP")})
    r = _import(c, code, bad)
    assert r.status_code == 422
    st = c.get(f"/api/projects/{code}/d3/client-confirm").json()
    assert st["counts"]["unanswered"] == 2
    # 正常反馈：按隐藏编号对上，客户插的行不认
    r = _import(c, code, _feedback(rows, {Q1: ("认可", ""), Q2: ("有异议", NOTE)}, extra_row=True))
    assert r.status_code == 200, r.text
    assert r.json()["agree"] == 1 and r.json()["dispute"] == 1 and r.json()["skipped"] == 1
    st = c.get(f"/api/projects/{code}/d3/client-confirm").json()
    item = next(i for i in st["items"] if i["key"] == Q2)
    assert item["result"] == "dispute" and item["value"] == NOTE
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert d3_confirm.missing(db, p) and d3_confirm.missing(db, p) != [d3_confirm.NOT_EXPORTED]
    url = f"/api/projects/{code}/d3/client-confirm/items/{item['id']}"
    assert c.post(url, json={"action": "change"}).status_code == 422             # 修改要写改后的事实
    assert c.post(url, json={"action": "evidence"}).json()["result"] == "evidence"   # 补证：仍未闭环
    with SessionLocal() as db:
        assert d3_confirm.missing(db, db.scalar(select(Project).where(Project.code == code)))
    r = c.post(url, json={"action": "change", "value": "每班有电子交接台账"})
    assert r.status_code == 200 and r.json()["result"] == "change"
    st = c.get(f"/api/projects/{code}/d3/client-confirm").json()
    assert st["status"] == "confirmed" and st["done"] is True
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert d3_confirm.missing(db, p) == []
        logs = db.scalars(select(AuditLog).where(AuditLog.project_code == code)).all()
        assert {"d3.client_export", "d3.client_import", "d3.client_resolve"} <= {a.action for a in logs}
        assert all(NOTE not in (a.detail or "") and "P@ss" not in (a.detail or "") for a in logs)
        # 客户确认版轮次不出现在客户会议回流清单里
        assert all(m["kind"] != d3_confirm.KIND for m in c.get(f"/api/projects/{code}/meetings").json()["items"])
        assert db.scalar(select(Meeting).where(Meeting.project_id == p.id, Meeting.kind == d3_confirm.KIND))


def test_accept_resolves_and_stage_gate_blocks_until_done():
    code, c = _project(intake=True)
    rows = _rows(_export(c, code))
    _import(c, code, _feedback(rows, {Q1: ("有异议", "时限口径不同（虚拟）"), Q2: ("认可", "")}))
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert closeout.d3_missing(db, p)
    st = c.get(f"/api/projects/{code}/d3/client-confirm").json()
    item = next(i for i in st["items"] if i["key"] == Q1)
    r = c.post(f"/api/projects/{code}/d3/client-confirm/items/{item['id']}", json={"action": "accept"})
    assert r.status_code == 200
    assert c.post(f"/api/projects/{code}/d3/client-confirm/items/{item['id']}",
                  json={"action": "bogus"}).status_code == 409                  # 已确认的轮次不能再改
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert closeout.d3_missing(db, p) == []


def test_post_interview_decisions_included_and_old_projects_not_gated():
    code, c = _project()
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert closeout.d3_missing(db, p) == []                      # 旧流程、没开过确认的不卡
        assert stages.phase2_exit_missing(db, p) == []
        # 生产方 A110：访谈后补充的决定记录（真实写入路径）
        user = db.scalar(select(User))
        post_interview._record(db, user, p, "告警分级口径以制度为准", "keep", [], "按制度口径")
        db.commit()
    keys = {r[0] for r in _rows(_export(c, code))[2:] if r}
    assert any(k.startswith("C-") for k in keys)


def test_wrong_round_or_not_xlsx_rejected():
    code, c = _project()
    rows = _rows(_export(c, code))
    rows[0][1] = "999999"
    assert _import(c, code, _feedback(rows, {})).status_code == 422
    assert _import(c, code, b"not a zip").status_code == 422


def test_gate_shift_q3_materials_then_d3(monkeypatch):
    """#2493（总成 5.13 v3.5，#1228 第 3 项）：调研 → 分析只看资料回收；D3 客户确认不卡任何阶段推进，
    移到收尾：结项清单列 d3_confirm_missing，未闭环 ready=False；闭环后清单不再列。"""
    from app.models import MaterialReceipt
    from app.project import materials

    code, c = _project(intake=True)
    monkeypatch.setattr(materials, "items", lambda project: [
        materials.Item(code="M-01", name="安全运营制度（虚拟）", provider="贵方接口人", required=True),
        materials.Item(code="M-02", name="值班表（虚拟）", provider="贵方接口人", required=False)])
    empty = {i: [] for i in range(len(stages.PHASES))}            # 交付件全签（没有交付件的段视为满足）
    analysis = stages.PHASES.index("分析")
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        p.phase = 1
        db.commit()
        assert stages.phase2_exit_missing(db, p) == ["必需资料还有 1 项未回收（未提供或被拦截退回）"]
        assert stages.target(db, p, empty) == 1                       # 资料没回收完：不进分析
        assert stages.overview(db, p)["exit_missing"] == stages.phase2_exit_missing(db, p)
        db.add(MaterialReceipt(project_id=p.id, item_code="M-01", status="substitute", note="以周报替代（虚拟）",
                               blocked_count=0))
        db.commit()
        assert stages.phase2_exit_missing(db, p) == []                # 可选项 M-02 未提供不卡
        assert closeout.d3_missing(db, p)                              # D3 还没交客户确认
        assert stages.target(db, p, empty) >= stages.DESIGN           # 不卡分析，也不卡设计
        p.phase = analysis
        db.commit()
        assert stages.overview(db, p)["exit_missing"] == []           # 分析段退出不再列 D3
        cl = closeout.checklist(db, p)
        assert cl["d3_confirm_missing"] == closeout.d3_missing(db, p) and cl["ready"] is False
    rows = _rows(_export(c, code))
    assert _import(c, code, _feedback(rows, {Q1: ("认可", ""), Q2: ("认可", "")})).status_code == 200
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert closeout.d3_missing(db, p) == []
        assert closeout.checklist(db, p)["d3_confirm_missing"] == []


def test_gate_shift_q3_legacy_project_unchanged():
    code, _ = _project()
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        p.phase = 1
        db.commit()
        empty = {i: [] for i in range(len(stages.PHASES))}
        assert stages.phase2_exit_missing(db, p) == [] and closeout.d3_missing(db, p) == []
        assert stages.target(db, p, empty) > stages.DESIGN             # 旧流程没开过确认：不加关口
        assert closeout.checklist(db, p)["d3_confirm_missing"] == []
