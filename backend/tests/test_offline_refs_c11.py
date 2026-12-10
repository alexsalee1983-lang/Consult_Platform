"""六期 #1090 C11①：离线稿（Word 回传）删除事实引用不直接合并，转批注（框架 v0.5 D7）。"""
from .test_deliverables import _base
from .test_word_return import _bytes, _export, _para, _replace, _upload, proj  # noqa: F401


def _comments(c, code):
    return c.get(f"{_base(code)}/comments").json()["items"]


def _setup(c, code):
    body = "SOC 现有 6 人 [F-01]，全部白班 [I-02]。\n\n交接班记录为纸质 [D-03]。\n\n建议设立夜班 [推断]。"
    assert c.put(f"{_base(code)}/sections/3", json={"body": body}).status_code == 201


def test_removed_fact_refs_kept_and_turned_into_comment(proj):  # noqa: F811
    code, c, _ = proj
    _setup(c, code)
    doc = _export(c, code)
    _replace(doc, "SOC 现有 6 人 [F-01]，全部白班 [I-02]。", "SOC 现有 6 人，全部白班，无夜班。")   # 改写并删两处引用
    p = _para(doc, "交接班记录为纸质 [D-03]。")
    p._p.getparent().remove(p._p)                                                       # 整段删掉
    _replace(doc, "建议设立夜班 [推断]。", "建议设立夜班。")                               # [推断] 不是事实引用
    r = _upload(c, code, _bytes(doc))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["kept_refs"] == {"3": ["[D-03]", "[F-01]", "[I-02]"]}
    body = c.get(f"{_base(code)}/sections/3").json()["body"]
    assert "无夜班" in body and "[F-01]" in body and "[I-02]" in body and "[D-03]" in body   # 改写合并，引用不丢
    assert "[推断]" not in body
    items = [i for i in _comments(c, code) if i["source"] == "offline"]
    assert len(items) == 1 and items[0]["seq"] == 3 and items[0]["status"] == "open"
    assert "[F-01]" in items[0]["text"] and items[0]["source_name"] == "离线删引用"

    # 采纳 = 按离线稿删去这些引用（平台新建版本）；处理过不能再处理
    r = c.post(f"{_base(code)}/comments/{items[0]['key']}", json={"decision": "adopt"})
    assert r.status_code == 200, r.text
    s3 = c.get(f"{_base(code)}/sections/3").json()
    assert not any(x in s3["body"] for x in ("[F-01]", "[I-02]", "[D-03]")) and "无夜班" in s3["body"]
    assert "离线删引用" in s3["note"]
    assert c.post(f"{_base(code)}/comments/{items[0]['key']}", json={"decision": "adopt"}).status_code == 409


def test_decline_keeps_refs_and_no_card_without_deletion(proj):  # noqa: F811
    code, c, _ = proj
    _setup(c, code)
    doc = _export(c, code)
    _replace(doc, "交接班记录为纸质 [D-03]。", "交接班记录为纸质，未归档。")
    out = _upload(c, code, _bytes(doc)).json()
    key = next(i["key"] for i in _comments(c, code) if i["source"] == "offline")
    v = c.get(f"{_base(code)}/sections/3").json()["current_version"]
    assert c.post(f"{_base(code)}/comments/{key}", json={"decision": "decline", "reason": "引用要保留"}).status_code == 200
    s3 = c.get(f"{_base(code)}/sections/3").json()
    assert s3["current_version"] == v and "[D-03]" in s3["body"]
    assert out["kept_refs"] == {"3": ["[D-03]"]}

    doc = _export(c, code)                                       # 只改文字不删引用：不出批注
    _replace(doc, "建议设立夜班 [推断]。", "建议尽快设立夜班 [推断]。")
    out = _upload(c, code, _bytes(doc)).json()
    assert out["kept_refs"] == {}
    assert sum(1 for i in _comments(c, code) if i["source"] == "offline") == 1
