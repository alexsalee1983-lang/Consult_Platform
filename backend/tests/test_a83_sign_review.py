"""五期 A83：写签分离按章判断，另一位项目经理复核某章当前版本后，起草人 / 修改人可签（决策记录 2026-12-04）。"""
from __future__ import annotations

from app.core.config import get_settings

from .test_a26_deliv import BODY1, BODY2, _audit, _review, _url, model, team  # noqa: F401


def _outline(c, code: str) -> None:
    assert c.post(f"/api/projects/{code}/notes", json={"kind": "observation", "title": "值班室巡查",
                                                       "content": "值班台交接记录为纸质。"}).status_code == 201
    assert c.put(_url(code, "D4", "outline"), json={"titles": ["现状概述", "主要差距"]}).status_code == 200


def _write(c, code: str, seq: int, body: str) -> int:
    r = c.put(_url(code, "D4", f"sections/{seq}"), json={"body": body})
    assert r.status_code == 201
    return r.json()["version"]


def _check(c, code: str, seq: int, version: int):
    return c.post(_url(code, "D4", "signoff/review"), json={"seq": seq, "version": version})


def _submit(c, code: str) -> None:
    _review(c, code)
    assert c.post(_url(code, "D4", "signoff/submit"), json={}).status_code == 200


def test_drafter_reviews_peer_change_then_peer_signs(team, model):  # noqa: F811
    """(a) A 起草两章，B 改了第 2 章，A 复核第 2 章，B 能签；A 仍不能签。"""
    code, (_, name_a, name_b), member, mgr_a, mgr_b = team
    _outline(mgr_a, code)
    _write(mgr_a, code, 1, BODY1)
    _write(mgr_a, code, 2, BODY2)
    v2 = _write(mgr_b, code, 2, BODY2 + "（B 补一句）")
    _submit(member, code)
    st = mgr_b.get(_url(code, "D4", "signoff")).json()
    assert st["sign_conflicts"] == [2] and "第 2 章" in st["sign_block"] and name_a in st["sign_block"]
    r = mgr_b.post(_url(code, "D4", "signoff/sign"), json={})
    assert r.status_code == 403 and "第 2 章" in r.json()["detail"]
    # A 看到“要你复核第 2 章”；B 是第 2 章当前版本作者看不到第 2 章，只看到 A 要签时等复核的第 1 章
    assert [x["seq"] for x in mgr_a.get(_url(code, "D4", "signoff")).json()["reviewable"]] == [2]
    assert [x["seq"] for x in st["reviewable"]] == [1]
    # 当前版本作者不能复核自己；成员不能复核；版本号对不上 409
    assert _check(mgr_b, code, 2, v2).status_code == 403
    assert _check(member, code, 2, v2).status_code == 403
    assert _check(mgr_a, code, 2, v2 - 1).status_code == 409
    r = _check(mgr_a, code, 2, v2)
    assert r.status_code == 200 and r.json()["status"] == "review"       # 复核不改签署状态
    assert _check(mgr_a, code, 2, v2).status_code == 200                 # 重复复核不重复记
    st = mgr_b.get(_url(code, "D4", "signoff")).json()
    assert st["sign_block"] == "" and st["sign_conflicts"] == []
    assert [(x["seq"], x["version"], x["actor"]) for x in st["section_reviews"]] == [(2, v2, name_a)]
    assert "第 1、2 章" in mgr_a.get(_url(code, "D4", "signoff")).json()["sign_block"]   # A 自己复核的不算
    audits = _audit(code, "deliverable.section_review")
    assert [(a["section"], a["version"]) for a in audits if a.get("result", "allowed") == "allowed" and "section" in a] \
        == [(2, v2)]
    assert all("body" not in a and "comment" not in a for a in audits)
    r = mgr_b.post(_url(code, "D4", "signoff/sign"), json={})
    assert r.status_code == 200 and r.json()["status"] == "signed"


def test_two_managers_review_each_other(team, model):  # noqa: F811
    """(b) A、B 各写一章并互相复核，任一人都能签。"""
    code, _, member, mgr_a, mgr_b = team
    _outline(mgr_a, code)
    va = _write(mgr_a, code, 1, BODY1)
    vb = _write(mgr_b, code, 2, BODY2)
    _submit(member, code)
    for c in (mgr_a, mgr_b):
        assert c.post(_url(code, "D4", "signoff/sign"), json={}).status_code == 403
    assert _check(mgr_a, code, 2, vb).status_code == 200
    assert _check(mgr_b, code, 1, va).status_code == 200
    assert mgr_a.get(_url(code, "D4", "signoff")).json()["sign_block"] == ""
    assert mgr_b.get(_url(code, "D4", "signoff")).json()["sign_block"] == ""
    assert mgr_a.post(_url(code, "D4", "signoff/sign"), json={}).status_code == 200


def test_review_voided_by_new_version(team, model):  # noqa: F811
    """(c) 复核后该章又写了新版本，复核作废，签署 403。"""
    code, _, member, mgr_a, mgr_b = team
    _outline(mgr_a, code)
    v1 = _write(mgr_a, code, 1, BODY1)
    v2 = _write(mgr_a, code, 2, BODY2)
    assert _check(mgr_b, code, 1, v1).status_code == 200
    assert _check(mgr_b, code, 2, v2).status_code == 200
    assert mgr_a.get(_url(code, "D4", "signoff")).json()["sign_block"] == ""
    _write(mgr_a, code, 1, BODY1 + "（A 又改了）")
    _submit(member, code)
    st = mgr_a.get(_url(code, "D4", "signoff")).json()
    assert st["sign_conflicts"] == [1]
    r = mgr_a.post(_url(code, "D4", "signoff/sign"), json={})
    assert r.status_code == 403 and "第 1 章" in r.json()["detail"] and "第 2 章" not in r.json()["detail"]


def test_exempt_deliverable_needs_no_review(team, model, monkeypatch):  # noqa: F811
    code, _, member, mgr_a, mgr_b = team
    monkeypatch.setattr(get_settings(), "sign_separation_exempt", "D3,D4")
    _outline(mgr_a, code)
    _write(mgr_a, code, 1, BODY1)
    st = mgr_a.get(_url(code, "D4", "signoff")).json()
    assert st["sign_block"] == "" and st["sign_conflicts"] == [] and st["reviewable"] == []
    assert mgr_b.get(_url(code, "D4", "signoff")).json()["reviewable"] == []
