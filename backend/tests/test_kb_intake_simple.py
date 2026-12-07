"""六期 A96：投料箱极简——只问“来自哪个项目”（平台外项目填客户代号 / 不涉及客户）、“现在最缺”、内部资料测试期免授权。"""
import json

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import intake, intake_draft, meta
from app.main import app
from app.models import AuditLog, KbGap, KbUpload
from app.services import jobs, storage

from .conftest import create_user, logged_in_client
from .kb_samples import SOC_MD


@pytest.fixture()
def consultant():
    c = logged_in_client(app, create_user(("consultant",)))
    yield c
    c.__exit__(None, None, None)


@pytest.fixture()
def fake_storage(monkeypatch):
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "put", lambda *a, **k: None)
    monkeypatch.setattr(jobs, "enqueue", lambda *a, **k: 1)


def _upload(c, name: str, data: bytes, **form):
    return c.post("/api/kb/intake", files={"file": (name, data, "application/octet-stream")}, data=form)


def _last_audit() -> dict:
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "kb.intake").order_by(AuditLog.id.desc())).first()
        return json.loads(a.detail)


def test_internal_source_no_authorization_number_in_test_period():
    """负责人 12-04：内部资料测试期不卡、不逐份填授权编号。"""
    meta.check_source("internal", "")
    meta.check_source("internal", "  ")


def test_offplatform_client_code_stored_with_prefix(consultant, fake_storage):
    r = _upload(consultant, "告警分级复盘（A96）.md", SOC_MD.replace("值班", "值班A96-1").encode(), client="mfg-c")
    assert r.status_code == 201, r.text
    with SessionLocal() as db:
        up = db.get(KbUpload, r.json()["id"])
        assert up.source_project == intake.EXTERNAL_PREFIX + "MFG-C"
        assert intake_draft._source(up) == ("project", f"投料 #{up.id}（项目沉淀 · 平台外项目 MFG-C）")
        assert intake_draft.source_info(db, up).missing == ["来源行业", "保密协议"]   # 平台外项目推不出，交上传人补


@pytest.mark.parametrize("code", ["某银行", "A B", "x" * 30, "-A"])
def test_client_code_must_be_code_not_name(consultant, fake_storage, code):
    r = _upload(consultant, "x.md", SOC_MD.encode(), client=code)
    assert r.status_code == 422


def test_client_and_platform_project_exclusive(consultant, fake_storage):
    r = _upload(consultant, "x.md", SOC_MD.encode(), client="MFG-C", project="BANK-A")
    assert r.status_code == 422


def _gap(key: str, need: str, score: float, status: str = "open") -> int:
    with SessionLocal() as db:
        g = KbGap(gap_key=key, need=need, score=score, status=status, demand=2)
        db.add(g)
        db.commit()
        return g.id


def test_wanted_top3_only_supplyable_open_gaps(consultant):
    with SessionLocal() as db:
        for g in db.scalars(select(KbGap)):
            db.delete(g)
        db.commit()
    _gap("slot:SOC:d4-ch3-method", "方法", 9)
    _gap("slot:IRE:d4-ch3-obj", "实践", 8)
    _gap("GB/T 99999", "标准", 99)                 # 法规标准走自动采集，不在投料箱求
    _gap("slot:DSM:DSM.DAT.01-c", "样例", 7)
    _gap("slot:SOC:SOC.ORG.03", "方法", 6)
    _gap("slot:SOC:SOC.OLD.01", "方法", 50, status="published")
    rows = consultant.get("/api/kb/intake/wanted").json()
    assert [w["key"] for w in rows] == ["SOC.d4-ch3-method", "IRE.d4-ch3-obj", "DSM.DSM.DAT.01-c"]
    assert [w["label"] for w in rows] == [intake.gap_label("slot:SOC:d4-ch3-method"),
                                          intake.gap_label("slot:IRE:d4-ch3-obj"), "DSM · 未登记章节"]
    assert rows[0]["need"] == "方法" and rows[0]["demand"] == 2


def test_upload_for_gap_recorded_and_unknown_gap_404(consultant, fake_storage):
    gid = _gap("slot:SOC:SOC.MET.09-z", "方法", 5)
    r = _upload(consultant, "补缺口（A96）.md", SOC_MD.replace("值班", "值班A96-2").encode(), gap=str(gid))
    assert r.status_code == 201, r.text
    assert _last_audit()["gap_id"] == gid
    closed = _gap("slot:SOC:SOC.MET.09-y", "方法", 5, status="published")
    assert _upload(consultant, "y.md", SOC_MD.replace("值班", "值班A96-3").encode(), gap=str(closed)).status_code == 404
