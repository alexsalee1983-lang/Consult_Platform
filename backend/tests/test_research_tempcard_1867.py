"""六期 #1867（总成 5.13.3 动作表“+ 临时加卡”、附录 F.5 键 A）：场次记录台临时加卡。

临时卡须挂检查点或标“新发现”；卡上标“临时”；收尾时与本场其他记录一并锁定（一个事务）。不加表、不加迁移：
临时用 MeetingItem.source="temp"，新发现用 tag="new" 且检查点留空。虚拟客户数据。
"""
from app.main import app

from .conftest import create_user, logged_in_client
from .test_onsite_research_1585 import _base, _mark, _session, _wrap, proj  # noqa: F401  （proj 是夹具）


def _add(c, code: str, mid: int, status: int = 200, **kw) -> dict:
    r = c.post(f"{_base(code)}/sessions/{mid}/marks", json={"kind": "card", "temp": True, **kw})
    assert r.status_code == status, r.text
    return r.json()


def test_temp_card_needs_checkpoint_or_new_find(proj):  # noqa: F811
    code, lead, _s, _pm, lu, _su = proj
    s = _session(lead, code, lead=lu)
    _add(lead, code, s["id"], status=422, label="没挂点也没标新发现")
    _add(lead, code, s["id"], status=422, new_find=True)                       # 新发现要写一句标题
    a = _add(lead, code, s["id"], checkpoint="CP-9", label="外包人员权限")
    assert a["temp"] is True and a["new_find"] is False and a["checkpoint"] == "CP-9" and a["key"] == ""
    b = _add(lead, code, s["id"], new_find=True, label="机房门禁共用")
    c = _add(lead, code, s["id"], new_find=True, label="另一条新发现")
    assert b["new_find"] and b["temp"] and b["checkpoint"] == "" and b["id"] != c["id"]
    _add(lead, code, s["id"], status=409, checkpoint="CP-9", label="重复")       # 本场已有该检查点的卡
    # 按 item_id 标结果（新发现没有检查点，不能按检查点找）
    r = lead.post(f"{_base(code)}/sessions/{s['id']}/marks", json={"kind": "card", "item_id": b["id"], "result": "confirmed"})
    assert r.status_code == 200 and r.json()["key"] == "confirmed" and r.json()["id"] == b["id"]
    old = _mark(lead, code, s["id"], "card", "CP-1", "partial")
    assert old["temp"] is False and old["new_find"] is False
    items = lead.get(f"{_base(code)}/sessions/{s['id']}").json()["items"]
    assert sorted(i["id"] for i in items if i.get("temp")) == sorted([a["id"], b["id"], c["id"]])


def test_temp_card_only_live_and_locked_after_wrap(proj):  # noqa: F811
    code, lead, _s, _pm, lu, _su = proj
    planned = _session(lead, code, lead=lu, start=False)
    _add(lead, code, planned["id"], status=409, checkpoint="CP-1", label="会前不能临时加卡")
    s = _session(lead, code, lead=lu)
    t = _add(lead, code, s["id"], new_find=True, label="未问完的新发现")
    pv = lead.get(f"{_base(code)}/sessions/{s['id']}/wrap").json()
    assert t["id"] in {u["item_id"] for u in pv["unasked"]}
    _wrap(lead, code, s["id"])
    items = lead.get(f"{_base(code)}/sessions/{s['id']}").json()["items"]
    assert all(i["locked"] for i in items if i["kind"] == "card")
    _add(lead, code, s["id"], status=409, checkpoint="CP-2", label="收尾后")
    m = lead.get(f"{_base(code)}/matrix")
    assert m.status_code == 200 and all(r["checkpoint"] for r in m.json()["rows"])   # 新发现不进矩阵空行


def test_temp_card_non_member_404(proj):  # noqa: F811
    code, lead, _s, _pm, lu, _su = proj
    s = _session(lead, code, lead=lu)
    with logged_in_client(app, create_user(("consultant",))) as other:
        _add(other, code, s["id"], status=404, checkpoint="CP-1", label="外人")


def test_temp_card_strict_no_text():
    from .test_deliverables import _new_project
    code = _new_project("strict")
    lu = create_user(("consultant",), {code: "member"})
    c = logged_in_client(app, lu)
    try:
        s = _session(c, code, lead=lu[0])
        _add(c, code, s["id"], status=422, new_find=True, label="客户原话")
        assert _add(c, code, s["id"], new_find=True)["label"] == "新发现 1"
        assert _add(c, code, s["id"], checkpoint="CP-1")["label"] == "CP-1"
    finally:
        c.__exit__(None, None, None)
