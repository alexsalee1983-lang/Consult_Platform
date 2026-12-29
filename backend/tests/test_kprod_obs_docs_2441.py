"""六期 #2441（母单 #2430 第 2 条，60-v10 kprod）：产品页观察页签列为 编号 / 观察项 / 两行提示，资料页签列为 资料 / 对应检查点 / 层。

观察行带题面（观察项）与题库 observe_tips 提示（最多两行）；题库没写提示时 tips 为空、tips_missing 为真（先列缺，内容由线2 补）。
资料行带产品配置 inputs.materials[].checkpoints；配置没写时 checkpoints 为空（界面写“待配置”）。只用虚拟数据。"""
import secrets

import pytest
from sqlalchemy import delete

from app.core.db import SessionLocal, utcnow
from app.main import app
from app.models import SurveyQuestion
from app.products import config
from app.project import survey

from .conftest import create_user, logged_in_client


def _page(code: str = "SOC") -> dict:
    with logged_in_client(app, create_user(("consultant",))) as c:
        r = c.get(f"/api/kb/products/{code}")
        assert r.status_code == 200
        return r.json()


def test_import_keeps_observe_tips_max_two():
    q = survey._validate({"id": "SOC-OPS-901", "product": "SOC", "control_ids": ["SOC.OPS.01"], "kind": "open",
                          "stem": "虚拟题面：值班现场", "channel": "onsite",
                          "observe_tips": ["看排班表与在岗人数", "常见坑：夜班一人兼多岗", "第三行不收"]})
    assert q["variants"][survey.META]["tips"] == ["看排班表与在岗人数", "常见坑：夜班一人兼多岗"]


def test_import_rejects_non_list_tips():
    with pytest.raises(survey.SurveyError):
        survey._validate({"id": "SOC-OPS-902", "product": "SOC", "control_ids": ["SOC.OPS.01"], "kind": "open",
                          "stem": "虚拟题面", "observe_tips": "一句话"})


def test_observe_rows_carry_stem_and_tips():
    tag = f"{secrets.randbelow(10**3):03d}"
    with_tip, no_tip = f"SOC-OBX-{tag}", f"SOC-OBY-{tag}"
    with SessionLocal() as db:
        db.add(SurveyQuestion(qid=with_tip, control="SOC.OPS.01", kind="open", text="虚拟观察：值班现场", options=[],
                              products=["SOC"], variants={survey.META: {"channel": "onsite",
                                                                         "tips": ["看排班表与在岗人数", "常见坑：夜班一人兼多岗"]}},
                              updated_at=utcnow()))
        db.add(SurveyQuestion(qid=no_tip, control="SOC.OPS.02", kind="open", text="虚拟观察：工单抽样", options=[],
                              products=["SOC"], variants={survey.META: {"channel": "onsite"}}, updated_at=utcnow()))
        db.commit()
    try:
        rows = {r["qid"]: r for r in _page()["tabs"]["observe"]}
        a, b = rows[with_tip], rows[no_tip]
        assert a["item"] == "虚拟观察：值班现场" and a["tips"] == ["看排班表与在岗人数", "常见坑：夜班一人兼多岗"]
        assert a["tips_missing"] is False and a["layer"] == "产品基线"
        assert b["item"] == "虚拟观察：工单抽样" and b["tips"] == [] and b["tips_missing"] is True
    finally:
        with SessionLocal() as db:
            db.execute(delete(SurveyQuestion).where(SurveyQuestion.qid.in_([with_tip, no_tip])))
            db.commit()


def test_docs_rows_carry_checkpoints_or_empty():
    prod = config.catalog().products["SOC"]
    mats = [m for m in prod.raw["inputs"]["materials"] if isinstance(m, dict)]
    docs = _page()["tabs"]["docs"]
    assert [d["id"] for d in docs] == [str(m["id"]) for m in mats]
    for d, m in zip(docs, mats):
        assert d["checkpoints"] == [str(x) for x in m.get("checkpoints") or []]
        assert d["layer"] == "产品基线"


def test_docs_checkpoints_from_config():
    from app.kb import product_page

    rows = product_page._docs({"materials": [{"id": "M-01", "name": "岗位说明书", "checkpoints": ["ORG.01", " ORG.03 "]},
                                             {"id": "M-02", "name": "排班表"}, "坏行"]})
    assert [r["checkpoints"] for r in rows] == [["ORG.01", "ORG.03"], []]
