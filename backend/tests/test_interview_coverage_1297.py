"""六期 #1297（#1240 二b）：访谈提纲场次覆盖检查——访谈问题对控制项的覆盖，只把覆盖不足的场次推给人。

覆盖口径：角色议程里待办的控制项（议程 / 快速确认 / 补问三段，按控制项去重）里，提纲题目问到的比例；
关键控制项一个都不能漏，比例不低于 COVERAGE_MIN；没有待问控制项的提纲、没有提纲的角色都算覆盖不足。"""
from app.main import app
from app.project import interview_plan as ip

from .conftest import create_user, logged_in_client


def _item(n: int, key: bool = False, control: str | None = None) -> dict:
    return {"qid": f"Q{n:03d}", "control": control or f"C{n}", "text": f"题{n}", "key_control": key}


def _items(agenda=(), quick=(), follow=()) -> dict:
    return {"agenda": list(agenda), "quick_confirm": list(quick), "followup": list(follow)}


def test_full_coverage_auto_pass():
    card = ip._card("安全负责人", None, _items([_item(1, True), _item(2)], [_item(3)], [_item(4)]))
    cov = card["coverage"]
    assert cov["ok"] and cov["controls"] == 4 and cov["covered"] == 4 and cov["missing"] == []


def test_truncated_main_leaves_controls_uncovered():
    agenda = [_item(n) for n in range(1, 13)]          # 12 个非关键控制项，主问题只取 8 个
    cov = ip._card("IT运维", None, _items(agenda))["coverage"]
    assert cov["controls"] == 12 and cov["covered"] == ip.MAX_MAIN
    assert not cov["ok"] and len(cov["missing"]) == 12 - ip.MAX_MAIN and cov["reason"]


def test_same_control_dedup_and_threshold():
    agenda = [_item(n) for n in range(1, 10)] + [_item(20, control="C1")]   # 10 题、9 个控制项，C9 没问到
    cov = ip._card("IT运维", None, _items(agenda))["coverage"]
    assert cov["controls"] == 9 and cov["covered"] == 8 and cov["missing"] == ["C9"]
    assert cov["ok"] == (8 / 9 >= ip.COVERAGE_MIN)


def test_empty_card_needs_human():
    cov = ip._card("运营值班", None, None)["coverage"]
    assert not cov["ok"] and cov["controls"] == 0 and "没有待问" in cov["reason"]


def test_review_only_pushes_insufficient_sessions():
    good = ip._card("安全负责人", None, _items([_item(1, True)]))
    bad = ip._card("IT运维", None, _items([_item(n) for n in range(1, 13)]))
    sessions = [{"name": "虚拟甲", "role": "安全负责人", "date": "2027-03-08", "start": "09:00", "end": "10:00"},
                {"name": "虚拟乙", "role": "IT运维", "date": "2027-03-08", "start": "10:15", "end": "11:15"},
                {"name": "虚拟丙", "role": "无提纲角色", "date": "2027-03-09", "start": "09:00", "end": "10:00"}]
    out = ip.review([good, bad], sessions)
    assert out["counts"] == {"sessions": 3, "auto_passed": 1, "to_review": 2}
    assert [s["name"] for s in out["to_review"]] == ["虚拟乙", "虚拟丙"]
    assert all(s["reason"] for s in out["to_review"])
    assert out["to_review"][0]["missing"]


def test_api_outline_and_saved_carry_coverage():
    c = logged_in_client(app, create_user(("consultant",), {"BANK-A": "member"}))
    cards = c.get("/api/projects/BANK-A/survey/interview-plan").json()["cards"]
    assert cards and all({"ok", "controls", "covered", "missing", "reason"} <= set(x["coverage"]) for x in cards)
    sessions = [{"name": "虚拟甲", "role": cards[0]["role"], "date": "2027-03-08", "start": "09:00", "end": "10:00"}]
    r = c.put("/api/projects/BANK-A/survey/interview-plan/saved", json={"sessions": sessions})
    assert r.status_code == 200, r.text
    assert r.json()["review"]["counts"]["sessions"] == 1
    rv = c.get("/api/projects/BANK-A/survey/interview-plan/saved").json()["review"]
    assert rv["counts"]["sessions"] == 1
    assert rv["counts"]["auto_passed"] + rv["counts"]["to_review"] == 1
