"""六期 F.11（#1839）：v3.5 四类判断数据埋点——挂点被改、要点认 / 改 / 删、合并被拆、矩阵格子人改。

只记类别、数字和布尔，不记速记、要点正文（红线 4）；受 JUDGMENT_CAPTURE 管（默认关）；埋点失败不阻断保存；
项目删除随 judgment.delete_for_project 一并清空。虚拟客户数据。
"""
import json

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import JudgmentEvent, ResearchPoint
from app.project import judgment

from .test_onsite_research_1585 import _base, _note, _project, _run_jobs, _session, _survey, proj  # noqa: F401

SECRET = ("告警七乘二十四值守", "未见演练记录台账", "改后的要点陈述文字")


@pytest.fixture()
def capture(monkeypatch):
    monkeypatch.setattr(get_settings(), "judgment_capture", True)


def _events(code: str, kind: str | None = None) -> list[JudgmentEvent]:
    with SessionLocal() as db:
        q = select(JudgmentEvent).where(JudgmentEvent.project_id == _project(db, code).id)
        if kind:
            q = q.where(JudgmentEvent.kind == kind)
        return list(db.scalars(q.order_by(JudgmentEvent.id)))


def _no_text(evs: list[JudgmentEvent]) -> None:
    for e in evs:
        blob = json.dumps([e.kind, e.deliverable_code, e.agent_code, e.category, e.attrs], ensure_ascii=False)
        assert not any(s in blob for s in SECRET), blob
        assert all(isinstance(v, (bool, int, float, str)) for v in (e.attrs or {}).values())
        assert all(isinstance(v, (bool, int, float)) or k == "bucket" for k, v in (e.attrs or {}).items())


def _ops(code: str, lead) -> None:
    """四类操作各做一次。"""
    s = _session(lead, code)
    n = _note(lead, code, s["id"], "fact", text=SECRET[0], checkpoint="CP-1")
    _note(lead, code, s["id"], "gap", text=SECRET[1], checkpoint="CP-2")
    r = lead.post(f"{_base(code)}/sessions/{s['id']}/items/{n['id']}/checkpoint", json={"checkpoint": "CP-2", "rev": 0})
    assert r.status_code == 200, r.text
    r = lead.post(f"{_base(code)}/sessions/{s['id']}/wrap", json={})
    assert r.status_code == 200, r.text
    _run_jobs()
    pts = lead.get(f"{_base(code)}/points?session={s['id']}").json()
    flat = [p for g in pts["groups"] for p in g["points"]]
    assert len(flat) == 2
    a, b = flat
    r = lead.post(f"{_base(code)}/points/{a['id']}", json={"action": "edit", "statement": SECRET[2], "rev": 0})
    assert r.status_code == 200, r.text
    with SessionLocal() as db:                           # 造一条被合并进 b 的要点，再拆开
        pid = _project(db, code).id
        db.add(ResearchPoint(project_id=pid, code="I-99-01", statement="虚拟被合并要点", checkpoint="CP-2",
                             dept="信息科技部", role_layer="管理层", kind="fact", evidence_state="said",
                             lead_names=[], source_items=[], sessions=[s["id"]], conflict_with=[], status="merged",
                             merged_into=b["id"], rev=0, agent_made=False))
        db.commit()
    r = lead.post(f"{_base(code)}/points/{b['id']}", json={"action": "split"})
    assert r.status_code == 200, r.text
    r = lead.post(f"{_base(code)}/points/{b['id']}", json={"action": "delete"})
    assert r.status_code == 200, r.text
    _survey(code, {"CP-1": ("oral", "B")})
    r = lead.post(f"{_base(code)}/matrix/cell", json={"checkpoint": "CP-1", "source": "survey", "state": "verified"})
    assert r.status_code == 200, r.text


def test_off_by_default_writes_nothing(proj):  # noqa: F811
    code, lead, *_ = proj
    assert get_settings().judgment_capture is False
    _ops(code, lead)
    assert _events(code) == []


def test_four_kinds_recorded_without_text(proj, capture):  # noqa: F811
    code, lead, *_ = proj
    _ops(code, lead)
    evs = _events(code)
    kinds = [e.kind for e in evs]
    assert kinds.count("anchor") == 1 and kinds.count("unmerge") == 1 and kinds.count("cell") == 1
    assert [e.category for e in evs if e.kind == "point"] == ["edit", "delete"]
    anchor = _events(code, "anchor")[0]
    assert anchor.attrs == {"was_agent": False, "same": False} and anchor.category == "user"
    edit = next(e for e in evs if e.kind == "point" and e.category == "edit")
    assert edit.magnitude is not None and edit.attrs["bucket"] in judgment.EDIT_BUCKETS
    assert edit.attrs["chars_after"] == len(SECRET[2])
    assert _events(code, "unmerge")[0].attrs == {"children": 1}
    cell = _events(code, "cell")[0]
    assert cell.category == "auto>verified" and cell.attrs == {"whole_row": False, "restore": False}
    _no_text(evs)


def test_capture_failure_does_not_block_save(proj, capture, monkeypatch):  # noqa: F811
    code, lead, *_ = proj
    real = JudgmentEvent
    monkeypatch.setattr(judgment, "JudgmentEvent", lambda **kw: real(**{**kw, "project_id": None}))   # 写入必失败
    _survey(code, {"CP-1": ("oral", "B")})
    r = lead.post(f"{_base(code)}/matrix/cell", json={"checkpoint": "CP-1", "source": "survey", "state": "verified"})
    assert r.status_code == 200, r.text
    rows = {x["checkpoint"]: x for x in lead.get(f"{_base(code)}/matrix").json()["rows"]}
    assert rows["CP-1"]["cells"][0]["manual"] is True                    # 主流程已保存
    assert _events(code) == []


def test_project_deletion_clears_v35_events(proj, capture):  # noqa: F811
    code, lead, *_ = proj
    _ops(code, lead)
    assert len(_events(code)) == 5
    with SessionLocal() as db:
        judgment.delete_for_project(db, _project(db, code).id)
        db.commit()
    assert _events(code) == []
