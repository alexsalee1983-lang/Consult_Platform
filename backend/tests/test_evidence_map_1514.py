"""六期 E5（issue 1514）：调研准备 › 信息源地图（控制项 × 部门矩阵，总成 v3.5 5.12.2、5.13.2，附录 B #17、#18）。

- 列 = 项目全景 › 干系人里在用的部门（列头只放部门名，接口人不进矩阵）；
- 行 = 调研准备问卷清单的控制项；格子 = 主责 / 印证 + 取证方式（问卷包、答案渠道，程序推算）；
- 每行五态（待获取 / 已答未证 / 已证实 / 有冲突 / 待追问），矩阵上方细条按五态计数；
- 实时检查：每项至少两个部门、有主责；没有任何部门的行标缺口；
- 行可标“不适用”须写理由并留痕（survey_prep_changes + 审计只记长度），可恢复；增删行只走全景 › 变更；
- 非项目成员 404。
"""
from datetime import date

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Project
from app.models.survey import SelfEvalPack, SurveyAnswer, SurveyPack, SurveyPrepChange, SurveyPrepItem

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project
from .test_source_map_1529 import _put

KEY = "stakeholders.departments"


@pytest.fixture()
def proj():
    code = _new_project()
    user = create_user(("consultant",), {code: "member"})
    c = logged_in_client(app, user)
    yield code, c
    c.__exit__(None, None, None)


def _seed(code: str) -> None:
    """虚拟客户：三个控制项。
    ORG-1：审计部问卷包 + 信息科技部现场答案（已确认）→ 两个部门，已证实；
    PRC-1：只有信息科技部问卷包，答案矛盾 → 有冲突、部门不足两个；
    LOG-1：没有任何部门 → 缺口、待获取。"""
    with SessionLocal() as db:
        pid = db.scalar(select(Project.id).where(Project.code == code))
        for n, (qid, ctl, dom) in enumerate([("Q-ORG-1", "ORG-1", "组织"), ("Q-ORG-2", "ORG-1", "组织"),
                                             ("Q-PRC-1", "PRC-1", "流程"), ("Q-LOG-1", "LOG-1", "日志")]):
            db.add(SurveyPrepItem(project_id=pid, kind="question", code=qid, origin="standard", control=ctl,
                                  domain=dom, std_text=f"题 {n}", text=f"题 {n}"))
        db.add(SurveyPrepItem(project_id=pid, kind="question", code="Q-X", origin="standard", status="deleted",
                              control="DEL-1", domain="其他", std_text="删掉的", text="删掉的"))
        pack = SurveyPack(project_id=pid, code="P-01", pack_hash="h" * 64, tier="standard", qids=[], created_by="t")
        db.add(pack)
        db.flush()
        for n, (role, qids, st) in enumerate([("审计部负责人", ["Q-ORG-1"], "sent"),
                                              ("信息科技部", ["Q-PRC-1"], "issued"),
                                              ("信息科技部", ["Q-LOG-1"], "superseded")]):
            db.add(SelfEvalPack(project_id=pid, pack_id=pack.id, code=f"S-0{n + 1}", respondent_role=role,
                                pack_hash="h" * 64, qids=qids, due_date=date(2026, 12, 20), status=st,
                                created_by="t"))
        db.add(SurveyAnswer(project_id=pid, pack_id=pack.id, qid="Q-ORG-2", control="ORG-1",
                            respondent_role="信息科技部", kind="closed", value="B", channel="onsite",
                            fact_status="confirmed"))
        db.add(SurveyAnswer(project_id=pid, pack_id=pack.id, qid="Q-PRC-1", control="PRC-1",
                            respondent_role="信息科技部", kind="closed", value="A", channel="self",
                            fact_status="pending", conflict=True))
        db.commit()


def _map(c, code: str) -> dict:
    r = c.get(f"/api/projects/{code}/survey/prep/map")
    assert r.status_code == 200, r.text
    return r.json()


def test_map_columns_are_department_names_only(proj):
    code, c = proj
    _put(c, code, KEY, "信息科技部｜赵工\n审计部｜吴主任\n运营管理部｜刘主管｜已退出调研（2026-12-10）")
    _seed(code)
    m = _map(c, code)
    assert m["departments"] == ["信息科技部", "审计部"]          # 停用部门不出列；接口人不进矩阵
    assert "contact" not in str(m["departments"]) and "赵工" not in str(m)
    assert [r["control"] for r in m["rows"]] == ["LOG-1", "ORG-1", "PRC-1"]   # 删掉的题不出行


def test_map_cells_roles_ways_and_five_states(proj):
    code, c = proj
    _put(c, code, KEY, "信息科技部｜赵工\n审计部｜吴主任")
    _seed(code)
    rows = {r["control"]: r for r in _map(c, code)["rows"]}
    org = rows["ORG-1"]
    assert org["domain"] == "组织" and org["questions"] == 2
    cells = {x["dept"]: x for x in org["cells"]}
    assert cells["审计部"]["ways"] == ["问"] and cells["信息科技部"]["ways"] == ["谈"]
    assert sorted(x["role"] for x in org["cells"]) == ["lead", "witness"]
    assert org["state"] == "proven" and org["check"] == ""
    prc = rows["PRC-1"]
    assert prc["state"] == "conflict" and prc["check"] == "few_depts"
    assert {x["dept"]: x["role"] for x in prc["cells"]}["信息科技部"] == "lead"
    log = rows["LOG-1"]                                  # 作废的问卷包不算
    assert log["state"] == "todo" and log["check"] == "gap" and all(not x["role"] for x in log["cells"])


def test_map_state_bar_and_checks_summary(proj):
    code, c = proj
    _put(c, code, KEY, "信息科技部\n审计部")
    _seed(code)
    m = _map(c, code)
    assert [s["key"] for s in m["states"]] == ["todo", "answered", "proven", "conflict", "followup"]
    assert {s["key"]: s["n"] for s in m["states"]} == {"todo": 1, "answered": 0, "proven": 1, "conflict": 1,
                                                       "followup": 0}
    assert m["summary"] == {"rows": 3, "gaps": 1, "few_depts": 1, "na": 0, "edited": 0}


def test_mark_row_not_applicable_needs_reason_and_leaves_trace(proj):
    code, c = proj
    _put(c, code, KEY, "信息科技部\n审计部")
    _seed(code)
    url = f"/api/projects/{code}/survey/prep/map/na"
    assert c.post(url, json={"control": "LOG-1", "reason": " "}).status_code == 422
    assert c.post(url, json={"control": "NOPE", "reason": "客户本期无该场景"}).status_code == 404
    r = c.post(url, json={"control": "LOG-1", "reason": "客户本期无该场景"})
    assert r.status_code == 200, r.text
    log = next(x for x in r.json()["rows"] if x["control"] == "LOG-1")
    assert log["na"] is True and log["na_reason"] == "客户本期无该场景" and log["check"] == ""
    assert r.json()["summary"]["na"] == 1 and r.json()["summary"]["gaps"] == 0
    assert c.post(url, json={"control": "LOG-1", "reason": "再标一次"}).status_code == 409
    with SessionLocal() as db:
        pid = db.scalar(select(Project.id).where(Project.code == code))
        it = db.scalar(select(SurveyPrepItem).where(SurveyPrepItem.project_id == pid, SurveyPrepItem.code == "Q-LOG-1"))
        assert it.status == "na"                         # 不再进问卷（只认 active）
        ch = db.scalars(select(SurveyPrepChange).where(SurveyPrepChange.item_id == it.id)).all()
        assert [x.action for x in ch] == ["na"] and ch[0].reason == "客户本期无该场景"
        assert ch[0].candidate != "pending"              # 适用性例外不是题库候选
        a = db.scalars(select(AuditLog).where(AuditLog.action == "survey.prep", AuditLog.project_code == code)).all()[-1]
        assert "客户本期" not in a.detail and '"reason_length": 8' in a.detail
    r = c.post(f"{url}/restore", json={"control": "LOG-1"})
    assert r.status_code == 200, r.text
    assert next(x for x in r.json()["rows"] if x["control"] == "LOG-1")["na"] is False
    assert c.post(f"{url}/restore", json={"control": "LOG-1"}).status_code == 409


def test_reason_goes_through_guard(proj):
    code, c = proj
    _put(c, code, KEY, "信息科技部\n审计部")
    _seed(code)
    r = c.post(f"/api/projects/{code}/survey/prep/map/na",
               json={"control": "LOG-1", "reason": "请提供管理员口令"})
    assert r.status_code == 422


def test_non_member_404(proj):
    code, _ = proj
    other = logged_in_client(app, create_user(("consultant",), {}))
    assert other.get(f"/api/projects/{code}/survey/prep/map").status_code == 404
    assert other.post(f"/api/projects/{code}/survey/prep/map/na",
                      json={"control": "LOG-1", "reason": "x"}).status_code == 404
    assert other.post(f"/api/projects/{code}/survey/prep/map/na/restore", json={"control": "LOG-1"}).status_code == 404
    other.__exit__(None, None, None)
