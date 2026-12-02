"""五期 A68：D6、D7 并行起草（都只依赖 D5），D6 文件清单成 D7 措施行（docs/交付链人机分工与页面.md 第七节 7）。

- 编排：写 D6 的步骤排到写 D5 的步骤之后（与 D7 同批），D6、D7 的输入都补 D5；D6 多文件时后台逐份起草，交付链不等它直接起草 D7。
- D7 起草时拿到 D6 本次文件清单（每份要起草的文件一行，带来源编号 D6:文件编号）。
- D7 结构化：措施可带来源 files，平台从 D6 清单填 file_list（真源），清单里的文件没有措施行时校验不过。
- D6 清单增减生效时，D7 已有正文的给 D7 发影响卡（复用 A66），卡未处理门禁不放行，选 A 标 D7 受影响章“需更新”。
"""
from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import Confirmation, Project, User
from app.products import config
from app.project import deliverables, freeze, multifile, structured

from .test_multifile import D6_REPLY, _start, _work, proj  # noqa: F401  proj 是 fixture
from .test_runs import model  # noqa: F401  模拟模型夹具


def _chain(product: str) -> list[dict]:
    return config.compose_codes(product)["chain"]


def test_d6_moves_after_d5_and_both_read_d5():
    for product in ("SOC", "IRE"):
        chain = _chain(product)
        at = {s["output"]: i for i, s in enumerate(chain) if s["output"]}
        assert at["D5"] < at["D6"] < at["D7"], product
        by = {s["output"]: s for s in chain if s["output"]}
        assert "D5" in by["D6"]["inputs"] and "D5" in by["D7"]["inputs"]
        assert by["D6"]["inputs"][0] != "D5" and by["D7"]["inputs"][0] != "D5"   # D5 不是主输入：没正文时略过
        assert by["D6"]["number"] == 6                                            # 编号不改，只调先后


def _measure_rows():
    return {"measures": [
        {"id": "M1", "title": "建立安全运营管理办法", "priority": "高", "owner": "安全部", "period": "3 个月",
         "acceptance": "办法发布", "phase": "短期", "start_month": 1, "months": 3, "gaps": ["G-01"], "files": ["SOC-F02"]},
    ], "file_list": [{"id": "SOC-F02", "title": "安全运营管理办法"}, {"id": "SOC-F07", "title": "值班与交接班管理细则"}]}


def test_structured_d7_needs_a_measure_per_d6_file():
    r = structured.check("D7", _measure_rows())
    assert any("SOC-F07" in e for e in r.errors)
    data = _measure_rows()
    data["measures"][0]["files"] = ["SOC-F02", "SOC-F99"]
    r = structured.check("D7", data)
    assert any("SOC-F99" in e for e in r.errors)
    data = _measure_rows()
    data["file_list"] = data["file_list"][:1]
    r = structured.check("D7", data)
    assert not r.errors
    body = dict(structured.render("D7", r.model))["措施清单"]
    assert "安全运营管理办法" in body and "D6:SOC-F02" in body


def test_d7_draft_gets_d6_file_list_as_measure_rows(proj, model):  # noqa: F811
    code, _, user = proj
    model.replies["交付链第 6 步"] = D6_REPLY
    _start(code, user[0])
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        block = multifile.measure_block(db, p)
        data = structured.with_files(db, p, {"measures": []})
    assert "D6:SOC-F02" in block and "安全运营管理办法" in block
    assert "SOC-F01" not in block                       # 默认保留、不起草的不成措施行
    assert {"id": "SOC-F02", "title": "安全运营管理办法"} in data["file_list"]
    assert all(f["id"] != "SOC-F01" for f in data["file_list"])


def _draft_d7(code: str, username: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        me = db.scalar(select(User).where(User.username == username))
        d = deliverables.set_outline(db, me, p, deliverables.get_deliverable(db, p, "D7"), ["措施清单", "短中长期路线图"])
        deliverables.write_section(db, me, p, d, 1, "初稿 [推断]。")
        db.commit()


def test_d6_list_change_sends_impact_card_to_d7(proj, model):  # noqa: F811
    code, c, user = proj
    model.replies["交付链第 6 步"] = D6_REPLY
    _start(code, user[0])
    _work()
    _draft_d7(code, user[0])
    r = c.post(f"/api/projects/{code}/deliverables/D6/files/change",
               json={"add": [{"title": "安全运营数据分级细则", "tier": "细则", "action": "新建"}]})
    assert r.status_code == 201, r.text
    with SessionLocal() as db:
        card = db.scalar(select(Confirmation).where(Confirmation.kind == "定制项审批",
                                                    Confirmation.project.has(code=code)))
    assert c.post(f"/api/confirmations/{card.id}/resolve", json={"choice": "A"}).status_code == 200
    _work()                                             # 跑完新增文件的起草任务，不留给后面的用例
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        imp = db.scalar(select(Confirmation).where(Confirmation.project_id == p.id, Confirmation.kind == freeze.IMPACT))
        assert imp is not None and imp.deliverable_code == "D7" and imp.subject == freeze.FILES_SUBJECT
        assert "安全运营数据分级细则" not in imp.title + imp.reason      # 卡只写编号
        assert any("影响卡" in x for x in freeze.reasons(db, deliverables.get_deliverable(db, p, "D7")))
    assert c.post(f"/api/confirmations/{imp.id}/resolve", json={"choice": "A"}).status_code == 200
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d7 = deliverables.get_deliverable(db, p, "D7")
        assert d7.sections[0].stale_reason


def test_no_impact_card_when_d7_not_written(proj, model):  # noqa: F811
    code, c, user = proj
    model.replies["交付链第 6 步"] = D6_REPLY
    _start(code, user[0])
    _work()
    r = c.post(f"/api/projects/{code}/deliverables/D6/files/change",
               json={"add": [{"title": "安全运营数据分级细则", "tier": "细则", "action": "新建"}]})
    assert r.status_code == 201
    with SessionLocal() as db:
        card = db.scalar(select(Confirmation).where(Confirmation.kind == "定制项审批",
                                                    Confirmation.project.has(code=code)))
    assert c.post(f"/api/confirmations/{card.id}/resolve", json={"choice": "A"}).status_code == 200
    _work()                                             # 跑完新增文件的起草任务，不留给后面的用例
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert db.scalar(select(Confirmation).where(Confirmation.project_id == p.id,
                                                    Confirmation.kind == freeze.IMPACT)) is None
