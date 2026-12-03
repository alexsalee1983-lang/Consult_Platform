"""五期 A76：按关口合签——同一关口的几份交付件一次签完，签署记录与审计仍每份一条；任一份不能签则整批不签。"""
from .test_a26_deliv import BODY1, BODY2, _audit, _review, _url, model, team  # noqa: F401

DESIGN = 3        # schemas.PHASES 里“设计”的序号；SOC 产品设计关口是 D5、D6、D7
G = "gates/3/sign"


TITLES = {"D5": ["设计目标", "目标运营模型"]}     # SOC 产品规则要求设计方案有这两章


def _draft(c, code: str, d: str) -> None:
    assert c.put(_url(code, d, "outline"), json={"titles": TITLES.get(d, ["现状概述", "主要差距"])}).status_code == 200
    for i, b in enumerate((BODY1, BODY2), 1):
        assert c.put(_url(code, d, f"sections/{i}"), json={"body": b}).status_code == 201


def _ready(writer, code: str) -> None:
    assert writer.post(f"/api/projects/{code}/notes", json={"kind": "observation", "title": "值班室巡查",
                                                            "content": "值班台交接记录为纸质。"}).status_code == 201
    for d in ("D5", "D6", "D7"):
        _draft(writer, code, d)
        _review(writer, code, d)
        assert writer.post(_url(code, d, "signoff/submit"), json={}).status_code == 200


def test_gate_sign_all_or_nothing(team, model):  # noqa: F811
    code, _, member, mgr_a, mgr_b = team
    _ready(member, code)
    st = mgr_a.get(f"/api/projects/{code}/{G}").json()
    assert st["phase"] == DESIGN and st["name"] == "设计" and st["ready"] and st["is_manager"]
    assert [x["deliverable"] for x in st["items"]] == ["D5", "D6", "D7"]
    r = mgr_a.post(f"/api/projects/{code}/{G}", json={"comment": "设计关口合签"})
    assert r.status_code == 200 and [x["deliverable"] for x in r.json()["signed"]] == ["D5", "D6", "D7"]
    for d in ("D5", "D6", "D7"):
        h = mgr_a.get(_url(code, d, "signoff")).json()
        assert h["status"] == "signed" and [x["action"] for x in h["history"]] == ["submit", "sign"]
    signs = [a for a in _audit(code, "deliverable.sign") if "reason" not in a]
    assert sorted(a["deliverable"] for a in signs) == ["D5", "D6", "D7"]       # 审计每份一条
    assert {a.get("trigger") for a in signs} == {"gate-batch"}
    assert mgr_a.post(f"/api/projects/{code}/{G}", json={}).status_code == 409  # 已无待签


def test_gate_sign_refuses_whole_batch(team, model):  # noqa: F811
    code, _, member, mgr_a, mgr_b = team
    _ready(member, code)
    assert member.put(_url(code, "D6", "sections/1"), json={"body": "提交后又改了一句 [O-01]。"}).status_code == 201
    r = mgr_a.post(f"/api/projects/{code}/{G}", json={})
    assert r.status_code == 409
    bad = {x["deliverable"]: x["reasons"] for x in r.json()["detail"]["items"] if x["reasons"]}
    assert list(bad) == ["D6"]
    assert [mgr_a.get(_url(code, d, "signoff")).json()["status"] for d in ("D5", "D6", "D7")] ==         ["review", "drafting", "review"]                                          # 整批未签（D6 改后退回起草）
    assert [a for a in _audit(code, "deliverable.sign") if "reason" not in a] == []
    assert _audit(code, "deliverable.gate_sign")[-1]["reason"] == "not_ready"


def test_gate_sign_write_sign_separation_and_roles(team, model):  # noqa: F811
    code, _, member, mgr_a, mgr_b = team
    _ready(member, code)
    assert mgr_b.put(_url(code, "D5", "sections/2"), json={"body": "经理补一句 [推断]。"}).status_code == 201
    _review(member, code, "D5")
    assert member.post(_url(code, "D5", "signoff/submit"), json={}).status_code == 200
    r = mgr_b.post(f"/api/projects/{code}/{G}", json={})                        # mgr_b 是 D5 最后修改人
    assert r.status_code == 409 and "写签分离" in str(r.json()["detail"])
    assert member.post(f"/api/projects/{code}/{G}", json={}).status_code == 403   # 顾问不能签
    assert mgr_a.post(f"/api/projects/{code}/gates/9/sign", json={}).status_code == 404
    r = mgr_a.post(f"/api/projects/{code}/{G}", json={})                        # D5 在 D6、D7 起草后改过：
    bad = {x["deliverable"]: x["reasons"] for x in r.json()["detail"]["items"] if x["reasons"]}
    assert r.status_code == 409 and set(bad) == {"D6", "D7"} and "影响卡" in bad["D6"][0]   # 预判影响卡，整批不签
    assert mgr_a.get(_url(code, "D5", "signoff")).json()["status"] == "review"
    assert mgr_a.post(_url(code, "D5", "signoff/sign"), json={}).status_code == 200    # 先单独签 D5


def test_gate_list_only_gates_with_pending_sign(team, model):  # noqa: F811
    code, _, member, mgr_a, mgr_b = team
    assert mgr_a.get(f"/api/projects/{code}/gates/sign").json() == {"gates": []}   # 还没有待签的
    _ready(member, code)
    gs = mgr_a.get(f"/api/projects/{code}/gates/sign").json()["gates"]
    assert [g["phase"] for g in gs] == [DESIGN] and gs[0]["ready"] and gs[0]["is_manager"]
    assert member.get(f"/api/projects/{code}/gates/sign").json()["gates"][0]["is_manager"] is False
    assert mgr_a.post(f"/api/projects/{code}/{G}", json={}).status_code == 200
    assert mgr_a.get(f"/api/projects/{code}/gates/sign").json() == {"gates": []}
