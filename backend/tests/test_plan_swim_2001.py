"""六期 issue #2001（60-v10 驾驶舱进度泳道）：GET /api/projects/{code}/plan/adjust 当前计划每段补 state 与子工序 subs，
顶层补一句泳道结论 chartnote。状态按当前用户由节点状态（node_states）读时推导，不建表。只用虚拟客户。
"""
from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import Deliverable, Project
from app.project import plan_adjust

from .test_plan_adjust_a217 import proj  # noqa: F401  复用 A217 的项目夹具（主计划四段）


def _get(c, code: str) -> dict:
    r = c.get(f"/api/projects/{code}/plan/adjust")
    assert r.status_code == 200, r.text
    return r.json()


def _deliv(code: str, dcode: str, status: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d = db.scalar(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.code == dcode))
        d.status = status
        db.commit()


def test_segments_have_state_and_subs(proj):  # noqa: F811
    code, member, _ = proj
    b = _get(code=code, c=member)
    cur = {s["name"]: s for s in b["current"]}
    assert list(cur) == ["启动", "调研", "分析", "验收"]
    for s in b["current"]:
        assert s["state"] in plan_adjust.LANE
        for x in s["subs"]:
            assert x["state"] in plan_adjust.LANE and x["name"]
            assert x["to"].startswith(f"/project/{code}/")
    # 立项与启动会挂“启动”，现场访谈挂“调研”，中期挂“分析”，方案评审与结项（阶段在计划里没有）落最后一段
    # issue 2013：立项三页并入项目全景 p0-facts
    assert [x["to"].rsplit("/", 1)[1] for x in cur["启动"]["subs"]][:3] == [
        "p0-facts", "n1-mat", "n1-meet"]
    assert {x["name"] for x in cur["调研"]["subs"]} == {"调研准备", "现场调研"}
    assert "n3-report" in {x["to"].rsplit("/", 1)[1] for x in cur["分析"]["subs"]}
    assert "n5-close" in {x["to"].rsplit("/", 1)[1] for x in cur["验收"]["subs"]}
    assert cur["调研"]["state"] == "wait"                         # 阶段未到 → 等前置
    st = {x["to"].rsplit("/", 1)[1]: x["state"] for x in cur["启动"]["subs"]}
    assert st["p0-facts"] == "done" and st["n1-mat"] == "draft"    # 立项已过；当前阶段交付件未开始 → 起草中
    assert isinstance(b["chartnote"], str) and b["chartnote"]


def test_mine_segment_and_chartnote(proj):  # noqa: F811
    code, _, pm = proj
    _deliv(code, "D1", "review")                                 # 待签署卡落到启动会 · 材料
    b = _get(pm, code)
    start = b["current"][0]
    assert [x["name"] for x in start["subs"] if x["state"] == "mine"] == ["材料"]
    assert start["state"] == "mine"
    assert b["chartnote"] == "启动（材料）待你处理 1 项。点泳道进节点。"


def test_client_and_done_states(proj):  # noqa: F811
    code, member, _ = proj
    _deliv(code, "D3", "signed")                                 # issue 2024：事实清单与报告同在中期材料一页
    _deliv(code, "D4", "signed")                                 # 签署后等客户确认 → 待客户
    b = _get(member, code)
    ana = next(s for s in b["current"] if s["name"] == "分析")
    rep = next(x for x in ana["subs"] if x["to"].endswith("/n3-report"))
    assert rep["state"] == "client" and ana["state"] == "client"
    assert "分析" in b["chartnote"] and "等客户" in b["chartnote"]


def test_seg_state_rules():
    S = plan_adjust._seg_state
    assert S([{"state": "done"}, {"state": "mine"}, {"state": "client"}], 1, 0) == "mine"
    assert S([{"state": "done"}, {"state": "client"}], 1, 0) == "client"
    assert S([{"state": "done"}], 1, 0) == "done"
    assert S([{"state": "done"}, {"state": "draft"}], 1, 0) == "draft"
    assert S([{"state": "wait"}], 1, 0) == "wait"
    assert S([], 0, 1) == "done" and S([], 1, 1) == "draft" and S([], 2, 1) == "wait" and S([], None, 1) == "wait"
