"""六期 A199（#1443）：并发编辑带修订号，基于旧修订号的保存返回 409，不再静默覆盖。"""
from app.main import app

from .conftest import create_user, logged_in_client
from .test_a78_card_checks import _fields
from .test_intake import _new, lead  # noqa: F401  fixture
from .test_kb_review import _payload


def test_kb_draft_stale_edit_conflicts():
    c = logged_in_client(app, create_user(("knowledge_expert",)))
    v = c.post("/api/kb/items", json=_payload(title="并发编辑测试规程")).json()
    assert v["rev"] == 0
    r = c.patch(f"/api/kb/versions/{v['id']}", json={"summary": "第一处修改", "base_rev": 0})
    assert r.status_code == 200 and r.json()["rev"] == 1
    r = c.patch(f"/api/kb/versions/{v['id']}", json={"summary": "基于旧稿的修改", "base_rev": 0})
    assert r.status_code == 409
    d = r.json()["detail"]
    assert d["conflict"] is True and d["current_rev"] == 1 and "summary" in d
    assert c.get(f"/api/kb/versions/{v['id']}").json()["summary"] == "第一处修改"     # 没被覆盖
    r = c.patch(f"/api/kb/versions/{v['id']}", json={"summary": "不带修订号照旧可存"})
    assert r.status_code == 200 and r.json()["rev"] == 2
    c.close()


def test_intake_card_stale_save_conflicts(lead):  # noqa: F811
    code = _new(lead)
    url = f"/api/projects/{code}/intake/card"
    r = lead.put(url, json={"fields": _fields(goal=("目标甲", "")), "checked": False})
    assert r.status_code == 200, r.text
    rev = r.json()["rev"]
    r = lead.put(url, json={"fields": _fields(goal=("目标乙", "")), "checked": False, "base_rev": rev})
    assert r.status_code == 200 and r.json()["rev"] == rev + 1
    r = lead.put(url, json={"fields": _fields(goal=("目标丙", "")), "checked": False, "base_rev": rev})
    assert r.status_code == 409 and r.json()["detail"]["current_rev"] == rev + 1
    assert lead.get(f"/api/projects/{code}/intake").json()["card"]["fields"]["goal"]["value"] == "目标乙"


def _stale_cycle(put, url, body_of, rev_of, read):
    """公共：带正确 base_rev → 200 且 rev+1；再带过期 base_rev → 409；不带 base_rev 照旧可存。"""
    r = put(url, body_of("甲"))
    assert r.status_code in (200, 201), r.text
    rev = rev_of(r)
    r = put(url, {**body_of("乙"), "base_rev": rev})
    assert r.status_code in (200, 201) and rev_of(r) == rev + 1, r.text
    r = put(url, {**body_of("丙"), "base_rev": rev})
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["conflict"] is True and r.json()["detail"]["current_rev"] == rev + 1
    assert read() == "乙"                                     # 没被覆盖
    r = put(url, body_of("丁"))
    assert r.status_code in (200, 201) and rev_of(r) == rev + 2


def test_outline_stale_edit_conflicts():
    from .test_deliverables import _base, _new_project
    code = _new_project()
    c = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    url = f"{_base(code)}/outline"
    _stale_cycle(lambda u, b: c.put(u, json=b), url, lambda t: {"titles": [f"章{t}"]}, lambda r: r.json()["revision"],
                 lambda: c.get(_base(code)).json()["sections"][0]["title"][1:])
    c.close()


def test_d2_basis_stale_edit_conflicts():
    from .test_d2pack import _project
    code, c, _ = _project()
    url = f"/api/projects/{code}/survey/d2/basis"
    _stale_cycle(lambda u, b: c.put(u, json=b), url, lambda t: {"focus": t}, lambda r: r.json()["basis"]["rev"],
                 lambda: c.get(f"/api/projects/{code}/survey/d2").json()["basis"]["focus"])


def test_interview_schedule_stale_save_conflicts():
    c = logged_in_client(app, create_user(("consultant",), {"BANK-A": "member"}))
    role = c.get("/api/projects/BANK-A/survey/interview-plan").json()["cards"][0]["role"]

    def body(t):
        return {"sessions": [{"name": f"虚拟{t}", "role": role, "date": "2027-03-08", "start": "09:00", "end": "10:00"}]}
    _stale_cycle(lambda u, b: c.put(u, json=b), "/api/projects/BANK-A/survey/interview-plan/saved", body, lambda r: r.json()["rev"],
                 lambda: c.get("/api/projects/BANK-A/survey/interview-plan/saved").json()["sessions"][0]["name"][2:])
    c.close()
