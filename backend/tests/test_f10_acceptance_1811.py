"""六期 #1811：总成附录 F.10 续第二批（现场调研 › 回收、方案材料）验收用例的后端条件转 pytest。

只补已有测试没覆盖的 AC；已覆盖的见 PR 描述对照表。虚拟客户数据，项目现建。
"""
from app.main import app

from .conftest import create_user, logged_in_client
from .test_onsite_research_1585 import _base, _note, _session, _wrap
from .test_onsite_research_1585 import proj  # noqa: F401
from .test_research_asks_1687 import _ask


def test_ac_collect_04_open_asks_carry_done_count(proj):  # noqa: F811
    """AC-p59-onsite-collect-04：追问清单“已闭合 N”的 N 随未闭合清单一起返回，与 ?status=done 同源。"""
    code, lead, *_ = proj
    _ask(code, "Z-01")
    _ask(code, "Z-02", "closed", reason="下一场已问到")
    _ask(code, "Z-03", "dropped")
    d = lead.get(f"/api/projects/{code}/research/asks").json()
    assert [a["code"] for a in d["asks"]] == ["Z-01"]
    assert d["done"] == len(lead.get(f"/api/projects/{code}/research/asks", params={"status": "done"}).json()["asks"]) == 2


def test_ac_collect_07_badge_equals_ledger_rows_of_session(proj):  # noqa: F811
    """AC-p59-onsite-collect-07、-10：场次角标“应收 N”= 台账里来源 = 本场（S-场次编号）的行数，数据只有一份（2.12 ③）。"""
    code, lead, _, _, lu, _ = proj
    s = _session(lead, code, lead=lu)
    _note(lead, code, s["id"], "lead", lead_name="应急预案.docx", checkpoint="CP-1")
    _note(lead, code, s["id"], "lead", lead_name="值班记录表.xlsx", checkpoint="CP-2")
    _wrap(lead, code, s["id"])
    badge = next(x for x in lead.get(f"{_base(code)}/sessions").json()["sessions"] if x["id"] == s["id"])["receivables"]
    rows = [x for x in lead.get(f"/api/projects/{code}/materials").json()["items"] if x.get("source") == f"S-{s['seq']:02d}"]
    assert badge == len(rows) == 2


def test_ac_collect_09_and_plan_09_non_member_404(proj):  # noqa: F811
    """AC-p59-onsite-collect-09、AC-p59-plan-pack-09：非项目成员访问回收台账、催收与方案材料各写接口一律 404，不暗示项目存在。"""
    code, *_ = proj
    out = logged_in_client(app, create_user(("consultant",), {}))
    try:
        for r in (out.get(f"/api/projects/{code}/materials"),
                  out.post(f"/api/projects/{code}/materials/chase", json={}),
                  out.get(f"/api/projects/{code}/research/asks"),
                  out.post(f"/api/projects/{code}/plan/timeline/table", json={"edits": [{"id": "M-01", "start_q": 1}]}),
                  out.post(f"/api/projects/{code}/plan/timeline/schedule", json={"template": "三阶段"}),
                  out.post(f"/api/projects/{code}/plan/timeline/restore")):
            assert r.status_code == 404, r.request.url
            assert code not in r.text
    finally:
        out.__exit__(None, None, None)
