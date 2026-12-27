"""六期 A112 配套（#819、#1990）：虚拟客户差距判定素材评测——需你看清单与理由类别、发现卡与 D4 发现表条数一致、
只用“差距分析、符合性初判”。素材见 knowledge/virtual-clients/<产品>/gap-judgement-<虚拟客户>.yaml（SOC × BANK-A、
DSM × BANK-A、ISO × GRID-B、NSG × MFG-C、IRE × MFG-C，与 test_five_products_e2e 的 CASES 一致），只用虚拟数据。"""
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import Confirmation, Finding, Project, SurveyAnswer, SurveyPack
from app.project import findings, quality
from app.project import gap_judgement as gj
from app.services import guard

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project

VC = Path(__file__).resolve().parents[2] / "knowledge" / "virtual-clients"
CASES = [("SOC", "BANK-A"), ("DSM", "BANK-A"), ("ISO", "GRID-B"), ("NSG", "MFG-C"), ("IRE", "MFG-C")]
MIN_FINDINGS = {"SOC": 18, "DSM": 12, "ISO": 12, "NSG": 12, "IRE": 12}
CARD_LABELS = {"不符合", "部分符合"}
D4_HEADER = ("| 控制项编号 | 能力域 | 要求要点 | 现状 | 证据编号 | 符合性初判 | 业务影响 | 影响 | 可能性 | 依据 | 整改方向 | 需补证据 |\n"
             "|---|---|---|---|---|---|---|---|---|---|---|---|\n")


def _src(product: str, client: str) -> Path:
    return VC / product.lower() / f"gap-judgement-{client.lower()}.yaml"


@pytest.fixture(params=CASES, ids=[c[0] for c in CASES])
def case(request) -> tuple[Path, dict[str, Any]]:
    src = _src(*request.param)
    return src, yaml.safe_load(src.read_text(encoding="utf-8"))


@pytest.fixture()
def data(case) -> dict[str, Any]:
    return case[1]


@pytest.fixture()
def proj():
    code = _new_project()
    user = create_user(("consultant",), {code: "member"})
    c = logged_in_client(app, user)
    yield code, c
    c.__exit__(None, None, None)


def _finding(p: Project, f: dict[str, Any]) -> Finding:
    return Finding(project_id=p.id, fid=f["fid"], control_code=f["control"], domain=f["domain"], item=f["item"],
                   current=f["current"], evidence_refs=f["evidence"], conclusion=f["conclusion"],
                   agent_conclusion=f["conclusion"], impact=f["impact"], likelihood=f["likelihood"],
                   basis_clause=f["basis_clause"], basis_version=f["basis_version"], risk=f.get("risk", ""),
                   recommendation=f.get("recommendation", ""), status=f.get("status", "draft"))


def _facts(db, p: Project, data: dict[str, Any]) -> None:
    pack = SurveyPack(project_id=p.id, code="P-01", pack_hash="0" * 64, tier="standard", qids=[], created_by="t")
    db.add(pack)
    db.flush()
    db.add_all(SurveyAnswer(project_id=p.id, pack_id=pack.id, qid=a["qid"], control=a["control"],
                            respondent_role=a["role"], kind="closed", value=a["value"], fact_status=a["status"],
                            conflict=a.get("conflict", False)) for a in data["facts"])


def _seed(code: str, data: dict[str, Any]) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add_all(_finding(p, f) for f in data["findings"])
        _facts(db, p, data)
        db.commit()


def _d4_table(data: dict[str, Any]) -> str:
    rows = []
    for f in data["findings"]:
        basis = f"{f['basis_version']} {f['basis_clause']}".strip() or "—"
        label = gj.LABELS[f["conclusion"]]
        cells = [f["control"], f["domain"], f["item"], f["current"], "、".join(f["evidence"]) or "—", label,
                 f.get("risk", "") or "—", f["impact"], f["likelihood"], basis, f.get("recommendation", "") or "—", "—"]
        rows.append("| " + " | ".join(cells) + " |")
    return D4_HEADER + "\n".join(rows) + "\n"


def test_material_is_virtual_and_clean(case):
    src, data = case
    text = src.read_text(encoding="utf-8")
    assert _src(data["product"], data["client"]) == src
    assert not guard.check(text).blocked, guard.check(text)
    assert quality.qualification_hits(text) == 0 and "测评" not in str(data) and "认证" not in str(data)
    assert MIN_FINDINGS[data["product"]] <= len(data["findings"]) <= 22
    controls = {f["control"] for f in data["findings"]}
    assert len(controls) == len(data["findings"])           # 一个控制项一条发现
    catalog = yaml.safe_load((src.parents[2] / "controls" / "v0.yaml").read_text(encoding="utf-8"))
    assert controls <= {c["id"] for c in catalog["controls"] if c["product"] == data["product"]}
    # 素材覆盖：多角色互证、单一来源、相互矛盾各若干，含知识勉强项
    reasons = [r for rs in data["expected"]["needs_review"].values() for r in rs]
    assert all(reasons.count(r) >= 2 for r in gj.REASONS)


def test_needs_review_and_cards(proj, data):
    code, c = proj
    _seed(code, data)
    exp = data["expected"]
    v = c.get(f"/api/projects/{code}/gap-judgement").json()
    assert (v["total"], v["judged"], v["needs_review"]) == (exp["total"], exp["judged"], len(exp["needs_review"]))
    assert {x["fid"]: x["reasons"] for x in v["items"]} == exp["needs_review"]
    for x in v["items"]:
        assert x["pending_check"] and x["reason_labels"] == [gj.REASONS[r] for r in x["reasons"]]
    allv = c.get(f"/api/projects/{code}/gap-judgement?all=true").json()
    scores = {x["fid"]: x["score"] for x in allv["items"]}
    assert {k: scores[k] for k in exp["scores"]} == exp["scores"]
    assert all(x["reason_text"].startswith("符合性初判：") for x in allv["items"])
    # 发现卡 = D4 发现表里不符合 / 部分符合的条数
    assert {k["fid"]: k["risk_level"] for k in v["cards"]} == exp["cards"]
    d4 = [f["fid"] for f in data["findings"] if gj.LABELS[f["conclusion"]] in CARD_LABELS]
    assert [k["fid"] for k in v["cards"]] == d4
    assert all(k["current"] and k["gap"] and k["direction"] and k["impact"] for k in v["cards"])
    text = str(v) + str(allv)
    assert quality.qualification_hits(text) == 0 and "测评" not in text and "认证" not in text


def test_actions(proj, data):
    code, c = proj
    _seed(code, data)
    base = f"/api/projects/{code}/gap-judgement"
    for a in data["actions"]:
        r = c.post(f"{base}/{a['fid']}", json={"action": a["action"], "conclusion": a.get("conclusion", "")})
        assert r.status_code == 201, r.text
    after = data["after_actions"]
    v = c.get(base).json()
    assert sorted(x["fid"] for x in v["items"]) == after["needs_review"]
    assert [k["fid"] for k in v["cards"]] == after["cards"]
    allv = {x["fid"]: x["conclusion"] for x in c.get(f"{base}?all=true").json()["items"]}
    assert {k: allv[k] for k in after["conclusions"]} == after["conclusions"]
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        cards = db.scalars(select(Confirmation).where(Confirmation.project_id == p.id, Confirmation.kind == gj.EVIDENCE_KIND))
        assert sorted(x.title.split(" ", 1)[0] for x in cards) == after["evidence_confirmations"]


def test_d4_table_sync_gives_same_cards(proj, data):
    """D4 差距分析表经 sync_from_gap 落发现后，发现卡条数与表里不符合 / 部分符合行数一致、F 编号顺序一致。"""
    code, c = proj
    table = _d4_table(data)
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert findings.sync_from_gap(db, p, table)["added"] == len(data["findings"])
        db.commit()
    v = c.get(f"/api/projects/{code}/gap-judgement?all=true").json()
    assert v["total"] == len(data["findings"])
    d4 = [f["fid"] for f in data["findings"] if gj.LABELS[f["conclusion"]] in CARD_LABELS]
    assert [k["fid"] for k in v["cards"]] == d4
    assert {k["fid"]: k["risk_level"] for k in v["cards"]} == data["expected"]["cards"]


def test_d4_sync_keeps_basis_version(proj, data):
    code, c = proj
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        findings.sync_from_gap(db, p, _d4_table(data))
        db.commit()
    items = c.get(f"/api/projects/{code}/gap-judgement?all=true").json()["items"]
    weak = sorted(x["fid"] for x in items if "weak_basis" in x["reasons"])
    assert weak == sorted(f["fid"] for f in data["findings"] if not (f["basis_clause"] and f["basis_version"]))


def test_split_basis_forms():
    """#901：依据列拆成条款与版本；只有条款或空白时版本留空。"""
    assert findings.split_basis("GB/T 22239-2019 第 8.1.7.1 条") == ("第 8.1.7.1 条", "GB/T 22239-2019")
    assert findings.split_basis("银保监办发〔2021〕141号 第 23 条") == ("第 23 条", "银保监办发〔2021〕141号")
    assert findings.split_basis("GB/T 22239-2019 8.1.4.1 身份鉴别") == ("8.1.4.1 身份鉴别", "GB/T 22239-2019")
    assert findings.split_basis("JR/T 0071-2020 6.2.3.1、6.2.3.2") == ("6.2.3.1、6.2.3.2", "JR/T 0071-2020")
    assert findings.split_basis("第 8.1.7.1 条") == ("第 8.1.7.1 条", "")
    assert findings.split_basis("—") == ("", "")
