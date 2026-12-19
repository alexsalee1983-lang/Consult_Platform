"""六期 A240（v3.5 5.13.4，#1597）：全屏陪填——取题与未答数、提交进问卷汇总、不清楚 / 不适用、有证据加应收、
跳题条件下发、重算追问、只访谈场次、非成员 404。虚拟客户数据。"""
import secrets

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import AuditLog, MaterialReceipt, SurveyAnswer, SurveyPack, SurveyQuestion
from app.project import survey

from .test_onsite_research_1585 import _base, _project, _session, proj  # noqa: F401
from .conftest import create_user, logged_in_client
from app.main import app

OPTS = [{"key": "A", "label": "未标注"}, {"key": "B", "label": "个别系统标注"}, {"key": "C", "label": "主要系统按标准标注"},
        {"key": "D", "label": "全部标注有记录"}]


def _pack(code: str, n: int = 3) -> list[str]:
    with SessionLocal() as db:
        p = _project(db, code)
        qids = []
        for k in range(n):
            qid = f"CF-T-{secrets.token_hex(3).upper()}"
            meta: dict = {"respondent_roles": ["数据管理岗"]}
            if k == 0:
                meta["skip"] = {"A": []}
            db.add(SurveyQuestion(qid=qid, control=f"CLS.{k:02d}", kind="closed", text=f"虚拟题 {k}", options=OPTS,
                                  variants={survey.META: meta}))
            qids.append(qid)
        db.add(SurveyPack(project_id=p.id, code=f"P-{secrets.token_hex(2)}", pack_hash="h", tier="standard",
                          qids=qids, created_by="t"))
        db.commit()
    return qids


def test_view_and_submit(proj):  # noqa: F811
    code, lead, *_ = proj
    qids = _pack(code)
    s = _session(lead, code, dept="信用卡中心", start=False)
    url = f"{_base(code)}/sessions/{s['id']}/cofill"
    r = lead.get(url)
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["unanswered"] == 3 and v["open"] is True
    q0 = v["questions"][0]
    assert q0["roles"] == ["数据管理岗"] and [o["key"] for o in q0["options"]] == ["A", "B", "C", "D"]
    assert q0["skip"] == {"A": []} and q0["checkpoint"] == "CLS.00"

    r = lead.post(url, json={"answers": [{"qid": qids[0], "value": "C", "evidence": True},
                                         {"qid": qids[1], "value": "X"}, {"qid": qids[2], "value": "NA"}]})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["facts"] == 1 and out["unclear"] == 1 and out["not_applicable"] == 1 and out["receivables"] == 1
    assert out["unanswered"] == 0
    with SessionLocal() as db:
        p = _project(db, code)
        ans = list(db.scalars(select(SurveyAnswer).where(SurveyAnswer.project_id == p.id, SurveyAnswer.qid.in_(qids))))
        assert [(a.qid, a.value, a.channel) for a in ans] == [(qids[0], "C", "onsite")]
        assert ans[0].respondent_role.startswith("信用卡中心·陪填·第")
        rc = list(db.scalars(select(MaterialReceipt).where(MaterialReceipt.project_id == p.id)))
        assert len(rc) == 1 and rc[0].item_code == f"R-{s['seq']:02d}-01" and rc[0].due_on is not None
        log = db.scalar(select(AuditLog).where(AuditLog.action == "research.cofill").order_by(AuditLog.id.desc()))
        assert log is not None and "虚拟题" not in log.detail
    # 再提交同题不重复加应收；场次详情不混入陪填记录
    r = lead.post(url, json={"answers": [{"qid": qids[0], "value": "D", "evidence": True}]})
    assert r.status_code == 200 and r.json()["receivables"] == 0
    det = lead.get(f"{_base(code)}/sessions/{s['id']}").json()
    assert all(i["kind"] != "cofill" for i in det["items"])
    # 同部门下一场看到已答
    s2 = _session(lead, code, dept="信用卡中心", start=False)
    assert lead.get(f"{_base(code)}/sessions/{s2['id']}/cofill").json()["unanswered"] == 0


def test_bad_option_and_kind(proj):  # noqa: F811
    code, lead, *_ = proj
    qids = _pack(code, 1)
    s = _session(lead, code, dept="审计部")
    url = f"{_base(code)}/sessions/{s['id']}/cofill"
    assert lead.post(url, json={"answers": [{"qid": qids[0], "value": "Z"}]}).status_code == 422
    assert lead.post(url, json={"answers": [{"qid": "CF-NOPE-001", "value": "A"}]}).status_code == 422
    ob = _session(lead, code, kind="observe", dept="机房")
    r = lead.post(f"{_base(code)}/sessions/{ob['id']}/cofill", json={"answers": [{"qid": qids[0], "value": "A"}]})
    assert r.status_code == 422


def test_non_member_404(proj):  # noqa: F811
    code, lead, *_ = proj
    _pack(code, 1)
    s = _session(lead, code, start=False)
    with logged_in_client(app, create_user(("consultant",), {})) as other:
        assert other.get(f"{_base(code)}/sessions/{s['id']}/cofill").status_code == 404


def test_done_dept_exact_match(proj):  # noqa: F811
    code, lead, *_ = proj
    qids = _pack(code, 1)
    s = _session(lead, code, dept="信息", start=False)
    assert lead.post(f"{_base(code)}/sessions/{s['id']}/cofill", json={"answers": [{"qid": qids[0], "value": "C"}]}).status_code == 200
    for dept in ("信息安全部", "信%"):
        s2 = _session(lead, code, dept=dept, start=False)
        assert lead.get(f"{_base(code)}/sessions/{s2['id']}/cofill").json()["unanswered"] == 1
