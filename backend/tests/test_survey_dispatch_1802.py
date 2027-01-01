"""六期 issue 1802（总成 5.13.2 动作表 · 调研准备 › 发放；AC-p59-survey-prep-23、25）：
导出 Excel（某部门）与一键发放（全部部门）。只用虚拟客户。"""

import hashlib
import io
import json
import secrets
import zipfile
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Project, SelfEvalPack, SurveyPack, SurveyQuestion

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project


def _seed(code: str, roles: tuple[str, ...] = ("信息科技部", "运营管理部"), status: str = "issued") -> list[str]:
    tag = secrets.token_hex(3).upper()
    qids = [f"E4-{tag}-1"]
    out = []
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add(SurveyQuestion(qid=qids[0], control=f"CP-{tag}", kind="closed", text="虚拟题", options=[]))
        pack = SurveyPack(project_id=p.id, code=f"P-{tag[:4]}", pack_hash="x", tier="standard", qids=qids, created_by="t")
        db.add(pack)
        db.flush()
        for i, role in enumerate(roles):
            sc = f"S-{tag[:3]}{i}"
            db.add(SelfEvalPack(project_id=p.id, pack_id=pack.id, code=sc, respondent_role=role, version=1,
                                pack_hash="x", qids=qids, due_date=clock.today() + timedelta(days=7), status=status,
                                created_by="t"))
            out.append(sc)
        db.commit()
    return out


@pytest.fixture()
def proj():
    code = _new_project()
    pm = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    mb = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    yield code, pm, mb
    pm.__exit__(None, None, None)
    mb.__exit__(None, None, None)


def _url(code: str, tail: str) -> str:
    return f"/api/projects/{code}/survey/selfeval/{tail}"


def _status(code: str, s: str) -> str:
    with SessionLocal() as db:
        return db.scalar(select(SelfEvalPack.status).where(SelfEvalPack.code == s))


def _audits(code: str, action: str) -> list[dict]:
    with SessionLocal() as db:
        return [json.loads(x.detail) for x in db.scalars(select(AuditLog).where(
            AuditLog.action == action, AuditLog.project_code == code))]


def _survey_ring(c, code: str) -> dict:
    r = c.get(f"/api/projects/{code}/collect/summary")
    assert r.status_code == 200, r.text
    return {x["key"]: x for x in r.json()["rings"]}["survey"]


def test_dispatch_one_dept_marks_sent_and_audits_hash(proj):
    """AC-p59-survey-prep-23：下载 Excel；发放表“已发”；回收台账生成应收；审计文件哈希、部门码、版本，不记部门原文。"""
    code, _, mb = proj
    s0, _s1 = _seed(code)
    assert _survey_ring(mb, code)["total"] == 0                  # 只生成、没发出的不算应收
    r = mb.post(_url(code, f"{s0}/dispatch"))
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert _status(code, s0) == "sent"
    assert r.headers["X-Export-Version"] == "1"                     # issue 2526：给客户文件统一外发登记
    assert _survey_ring(mb, code)["total"] == 1
    [a] = _audits(code, "survey.selfeval_dispatch")
    assert a["file_hash"] == hashlib.sha256(r.content).hexdigest()
    assert a["version"] == 1 and a["selfeval"] == s0 and len(a["dept"]) == 8
    assert "信息科技部" not in json.dumps(a, ensure_ascii=False)
    assert mb.post(_url(code, f"{s0}/dispatch")).status_code == 200   # 已发可重新导出


def test_dispatch_refused_when_needs_update(proj):
    """需更新（已作废）或已导入的问卷不能再导出。"""
    code, _, mb = proj
    [s0] = _seed(code, ("信息科技部",), status="superseded")
    assert mb.post(_url(code, f"{s0}/dispatch")).status_code == 409


def test_dispatch_all_pm_only_zip_per_dept(proj):
    """AC-p59-survey-prep-25：项目经理一键发放，逐部门同导出；审计部门数、版本。"""
    code, pm, mb = proj
    s0, s1 = _seed(code)
    assert mb.post(_url(code, "dispatch-all")).status_code == 403
    r = pm.post(_url(code, "dispatch-all"))
    assert r.status_code == 200, r.text
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert len(names) == 2 and all(n.endswith(".xlsx") for n in names)
    assert _status(code, s0) == _status(code, s1) == "sent"
    assert len(_audits(code, "survey.selfeval_dispatch")) == 2
    [a] = _audits(code, "survey.selfeval_dispatch_all")
    assert a["depts"] == 2 and a["versions"] == [1, 1]


def test_dispatch_all_needs_all_reviewed(proj):
    """有部门问卷需更新（最新一版已作废）时不能一键发放。"""
    code, pm, _ = proj
    _seed(code, ("信息科技部",))
    _seed(code, ("运营管理部",), status="superseded")
    r = pm.post(_url(code, "dispatch-all"))
    assert r.status_code == 409 and "运营管理部" in r.json()["detail"]
