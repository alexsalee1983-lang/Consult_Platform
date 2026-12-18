"""六期 A243（总成 v3.5 5.13.5、5.15.3；工序 v2 6.8）：中期材料右栏“依据”页签。

项目级问卷 / 访谈 / 观察汇总按检查点列三类来源；事实清单每条能追到来源（问卷题号 · 访谈纪要 I- · 观察 O- · 资料 D-）。
只读聚合、免审；不返回访谈与观察正文（只给编号、角色、日期、标题）。非项目成员 404。虚拟客户数据。
"""
import secrets
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import Evidence, Finding, Project
from app.models.survey import SurveyAnswer, SurveyPack, SurveyQuestion

from .conftest import create_user, logged_in_client

TAG = "".join(secrets.choice("ABCDEFGHJKLMNP") for _ in range(4))
Q1, Q2, Q3 = f"SOC-B{TAG}-001", f"SOC-B{TAG}-002", f"SOC-B{TAG}-003"
C1, C2 = f"SOC.LOG.{TAG}", f"SOC.RSK.{TAG}"
SECRET_NOTE = "受访人口述的原话（虚拟，不应出现在汇总里）"


@pytest.fixture(scope="module", autouse=True)
def _bank():
    with SessionLocal() as db:
        for qid, ctl, opts, dom in ((Q1, C1, [{"key": "C", "label": "日志留存 180 天"}], "日志"),
                                    (Q2, C2, [{"key": "A", "label": "每年评估"}, {"key": "B", "label": "未评估"}], "风险评估"),
                                    (Q3, C2, [{"key": "A", "label": "有清单"}], "风险评估")):
            if db.scalar(select(SurveyQuestion).where(SurveyQuestion.qid == qid)) is None:
                db.add(SurveyQuestion(qid=qid, control=ctl, kind="closed", text="题面（虚拟）", options=opts,
                                      variants={"_meta": {"domain": dom}}))
        db.commit()


def _project() -> tuple[str, object, object]:
    code = f"BANK-A{secrets.token_hex(2).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard")
        db.add(p)
        db.flush()
        pack = SurveyPack(project_id=p.id, code="P-01", pack_hash="0" * 64, tier="standard", qids=[Q1, Q2, Q3],
                          created_by="t")
        db.add(pack)
        db.flush()
        a = dict(project_id=p.id, pack_id=pack.id, kind="closed")
        db.add_all([
            SurveyAnswer(**a, qid=Q1, control=C1, respondent_role="信息科技部负责人", value="C",
                         fact_status="confirmed", channel="self_assess", source="self"),
            SurveyAnswer(**a, qid=Q1, control=C1, respondent_role="资料预填", value="", fact_status="superseded",
                         channel="prefill", source="document"),
            SurveyAnswer(**a, qid=Q2, control=C2, respondent_role="风险管理部负责人", value="B",
                         fact_status="pending", conflict=True, channel="self_assess", source="self"),
            SurveyAnswer(**a, qid=Q2, control=C2, respondent_role="信息科技部负责人", value="A",
                         fact_status="pending", conflict=True, channel="onsite", source="oral"),
            SurveyAnswer(**a, qid=Q3, control=C2, respondent_role="风险管理部负责人", value="X", fact_status=""),
        ])
        db.add_all([
            Evidence(project_id=p.id, code="I-01", kind="interview", seq=1, title="风险管理部访谈",
                     interviewee_role="风险管理部负责人", occurred_on=date(2027, 1, 12), content=SECRET_NOTE,
                     created_by="t"),
            Evidence(project_id=p.id, code="O-01", kind="observation", seq=1, title="运维中心特权操作",
                     occurred_on=date(2027, 1, 13), content=SECRET_NOTE, created_by="t"),
            Evidence(project_id=p.id, code="D-01", kind="document", seq=1, title="日志管理办法", created_by="t"),
            Evidence(project_id=p.id, code="D-02", kind="document", seq=2, title="已删资料", created_by="t",
                     deleted_at=datetime.now(timezone.utc)),
        ])
        db.add_all([
            Finding(project_id=p.id, fid="F-01", control_code=C1, domain="日志", item="留存", current="资料 90 天",
                    evidence_refs=["D-01"]),
            Finding(project_id=p.id, fid="F-02", control_code=C2, domain="风险评估", item="评估覆盖",
                    current="未覆盖处理活动", evidence_refs=["I-01", "O-01", "D-99"]),
        ])
        db.commit()
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    outsider = logged_in_client(app, create_user(("consultant",), {}))
    return code, member, outsider


@pytest.fixture(scope="module")
def ctx():
    code, member, outsider = _project()
    yield code, member, outsider
    member.close()
    outsider.close()


def test_non_member_404(ctx):
    code, _, outsider = ctx
    assert outsider.get(f"/api/projects/{code}/mid-basis").status_code == 404


def test_questionnaire_kpis_and_triggers(ctx):
    code, member, _ = ctx
    d = member.get(f"/api/projects/{code}/mid-basis").json()
    q = d["questionnaire"]
    assert q["roles"] == 2                    # 两个受访角色（资料预填不算）
    assert q["answered"] == 3                 # 有效答案：Q1 一条 + Q2 两条（被取代的、不清楚的不算）
    assert q["conflict"] == 1                 # 矛盾按题计
    assert q["unclear"] == 1
    trig = {(t["control"], t["trigger"]) for t in q["triggers"]}
    assert (C2, "部门间矛盾") in trig and (C2, "不清楚 / 未答") in trig


def test_by_control_three_sources(ctx):
    code, member, _ = ctx
    rows = {r["control"]: r for r in member.get(f"/api/projects/{code}/mid-basis").json()["controls"]}
    assert rows[C1]["domain"] == "日志"
    assert rows[C1]["q"] == [Q1] and rows[C1]["d"] == ["D-01"] and rows[C1]["i"] == [] and rows[C1]["o"] == []
    assert rows[C2]["q"] == [Q2, Q3] and rows[C2]["i"] == ["I-01"] and rows[C2]["o"] == ["O-01"]
    assert rows[C2]["d"] == []                # 不存在的 D-99 不列


def test_interviews_observations_no_raw_text(ctx):
    code, member, _ = ctx
    r = member.get(f"/api/projects/{code}/mid-basis")
    assert SECRET_NOTE not in r.text
    d = r.json()
    assert d["interviews"] == [{"code": "I-01", "role": "风险管理部负责人", "date": "2027-01-12",
                                "title": "风险管理部访谈", "controls": [C2]}]
    assert [o["code"] for o in d["observations"]] == ["O-01"]
    assert [x["code"] for x in d["documents"]] == ["D-01"]   # 已删的 D-02 不列


def test_every_fact_traces_to_sources(ctx):
    code, member, _ = ctx
    facts = member.get(f"/api/projects/{code}/mid-basis").json()["facts"]
    assert {f["qid"] for f in facts} == {Q1, Q2}          # 被取代、不清楚不成事实
    assert all(f["sources"] for f in facts)
    f1 = next(f for f in facts if f["qid"] == Q1)
    assert f1["label"] == "日志留存 180 天"
    assert [(s["kind"], s["ref"]) for s in f1["sources"]] == [("q", Q1), ("d", "D-01")]
    assert f1["sources"][0]["label"] == f"问卷 {Q1} · 信息科技部负责人 · 客户自评"
    f2 = [f for f in facts if f["qid"] == Q2]
    assert len(f2) == 2 and all(f["conflict"] for f in f2)
    assert {(s["kind"], s["ref"]) for s in f2[0]["sources"]} == {("q", Q2), ("i", "I-01"), ("o", "O-01")}
