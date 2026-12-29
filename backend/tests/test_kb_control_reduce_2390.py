"""#2390：扩展点规则第 4、5 项落库——删减 / 降级须产品专家认可并进审计；扩展映射批次作者不能自审、新视角须业务负责人批。"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import delete, select

from app.core.db import SessionLocal
from app.core.permissions import KNOWLEDGE_EXPERT, PROJECT_LEAD
from app.kb import controls
from app.models import AuditLog, KbControl, KbControlCheckpoint, KbControlMapping, KbExpertProfile, KbFramework
from tests.conftest import create_user

CAT = {"version": "r0", "controls": [{"id": "EXTR.MON.01", "name": "监测覆盖（虚拟）", "product": "SOC", "domain": "监测",
                                      "status": "active",
                                      "checkpoints": [{"id": "a", "objective": "已覆盖核心资产（虚拟）", "methods": ["examine"]}]}]}


def _maps(batch: dict, fw: str = "EXTRFW") -> dict:
    return {"frameworks": {fw: {"name": "虚拟依据", "version": "2025"}}, "batch": batch,
            "mappings": {"EXTR.MON.01": [{"fw": fw, "clause": "R.1", "rel": "交集", "strength": 6, "why": "监测对应"}]}}


@pytest.fixture()
def db():
    s = SessionLocal()
    yield s
    s.rollback()
    ids = select(KbControl.id).where(KbControl.code.like("EXTR.%"))
    s.execute(delete(KbControlMapping).where(KbControlMapping.control_id.in_(ids)))
    s.execute(delete(KbControlCheckpoint).where(KbControlCheckpoint.control_id.in_(ids)))
    s.execute(delete(KbControl).where(KbControl.code.like("EXTR.%")))
    s.execute(delete(KbFramework).where(KbFramework.code.like("EXTR%")))
    s.commit()
    s.close()


def _expert(db, products: list[str]) -> str:
    name = create_user([KNOWLEDGE_EXPERT])[0]
    db.add(KbExpertProfile(username=name, products=products, industries=[]))
    db.commit()
    return name


def _last(db, action: str) -> AuditLog:
    return db.scalar(select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.id.desc()))


def test_reduce_needs_product_expert_and_audits(db):
    controls.import_catalog(db, CAT)
    db.commit()
    soc, ire = _expert(db, ["SOC"]), _expert(db, ["IRE"])
    with pytest.raises(controls.ControlDataError, match="不是 SOC 的产品专家"):
        controls.reduce(db, "EXTR.MON.01", version="r0", action="删减", actor="km1", approver=ire, reason="重复")
    with pytest.raises(controls.ControlDataError, match="提议人不能自己认可"):
        controls.reduce(db, "EXTR.MON.01", version="r0", action="删减", actor=soc, approver=soc, reason="重复")
    out = controls.reduce(db, "EXTR.MON.01", version="r0", checkpoint="a", action="删减", actor="km1",
                          approver=soc, reason="检查点并入上一项")
    assert (out["code"], out["to"]) == ("EXTR.MON.01.a", "retired")
    out = controls.reduce(db, "EXTR.MON.01", version="r0", action="删减", actor="km1", approver=soc, reason="与另一项合并")
    assert (out["kind"], out["from"], out["to"]) == ("删减", "active", "retired")
    row = db.scalar(select(KbControl).where(KbControl.code == "EXTR.MON.01"))
    assert row is not None and row.status == "retired"            # 中枢只增不改：行不删
    a = _last(db, "kb.control.reduce")
    d = json.loads(a.detail)
    assert d["approver"] == soc and d["reason_len"] == len("与另一项合并") and d["code"] == "EXTR.MON.01"
    assert "与另一项合并" not in a.detail                         # 审计不记原文
    with pytest.raises(controls.ControlDataError, match="已删减"):
        controls.reduce(db, "EXTR.MON.01", version="r0", action="删减", actor="km1", approver=soc, reason="再删")


def test_downgrade_only_active(db):
    controls.import_catalog(db, {**CAT, "controls": [{**CAT["controls"][0], "status": "draft"}]})
    db.commit()
    soc = _expert(db, ["SOC"])
    with pytest.raises(controls.ControlDataError, match="只有在用"):
        controls.reduce(db, "EXTR.MON.01", version="r0", action="降级", actor="km1", approver=soc, reason="退回")


def test_import_batch_reviewer_and_view_approver(db):
    author, other = _expert(db, ["SOC"]), _expert(db, ["SOC"])
    lead = create_user([PROJECT_LEAD])[0]
    with pytest.raises(controls.ControlDataError, match="作者不能自审"):
        controls.import_batch(db, CAT, _maps({"reviewer": author}), actor=author)
    with pytest.raises(controls.ControlDataError, match="不是在用知识专家"):
        controls.import_batch(db, CAT, _maps({"reviewer": lead}), actor=author)
    with pytest.raises(controls.ControlDataError, match="须由业务负责人批"):
        controls.import_batch(db, CAT, _maps({"reviewer": other, "view_approver": other}), actor=author)
    assert db.scalar(select(KbControl.id).where(KbControl.code == "EXTR.MON.01")) is None   # 拒收不落库
    added = controls.import_batch(db, CAT, _maps({"reviewer": other, "view_approver": lead}), actor=author)
    assert added["frameworks"] == 1 and added["mappings"] == 1
    a = _last(db, "kb.mapping_batch.import")
    d = json.loads(a.detail)
    assert a.actor == author and d["reviewer"] == other and d["new_frameworks"] == ["EXTRFW"]
    again = _maps({"reviewer": other})                                 # 框架已登记：不再要业务负责人批
    again["mappings"]["EXTR.MON.01"][0]["clause"] = "R.2"
    assert controls.import_batch(db, CAT, again, actor=author)["mappings"] == 1
