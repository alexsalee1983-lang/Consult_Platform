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
