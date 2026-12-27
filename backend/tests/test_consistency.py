"""五期 A62 跨交付件一致性核对：从 D1、D3 自动建项目术语表与关键数字表（D3 优先），交付链起草时交给 Agent，
提交签署前比对 D4～D8，数字或称呼与表里不同出“一致性核对”卡；卡没处理完门禁不放行，选 A 该章标需更新、选 B 保留不再提示；
审计不记正文；删除项目连表一起删。"""
from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import AuditLog, Confirmation, DeliverableFile, Project, ProjectTerm
from app.project import consistency, deliverables, quality

from .test_quality import team  # noqa: F401  项目成员、项目经理夹具

D1 = "BANK-A 安全运营中心现有值班人员 5 人，信息科技部负责 SIEM平台 运维。"
D3 = "安全运营中心（简称SOC）现有值班人员 6 人 [O-01]。一级事件 15 分钟内上报 [O-02]。"
D4_BAD = "值班人员共 8 人，信息科技处负责 SIEM平台 运维 [O-01]。一级事件 15 分钟内上报。"


def _write(c, code: str, d: str, bodies: list[str]) -> None:
    titles = [f"第{i}章" for i in range(1, len(bodies) + 1)]
    assert c.put(f"/api/projects/{code}/deliverables/{d}/outline", json={"titles": titles}).status_code == 200
    for i, b in enumerate(bodies, 1):
        r = c.put(f"/api/projects/{code}/deliverables/{d}/sections/{i}", json={"body": b})
        assert r.status_code == 201, r.text


def _project(db, code: str) -> Project:
    return db.scalar(select(Project).where(Project.code == code))


def test_extract_rules():
    assert consistency.terms_in("信息科技部负责 SIEM平台 运维；安全运营部门") == [("信息科技部", "部门"), ("SIEM平台", "系统")]
    assert consistency.numbers_in("现有值班人员共 8 人；一级事件应在30分钟内上报；年预算 300 万元") == [
        ("值班人员", "人数", "8人"), ("一级事件", "时限", "30分钟"), ("年预算", "金额", "300万元")]


def test_build_from_d1_d3_and_prompt_block(team):  # noqa: F811
    code, member, _, _ = team
    _write(member, code, "D1", [D1])
    _write(member, code, "D3", [D3])
    with SessionLocal() as db:
        p = _project(db, code)
        rows = consistency.build(db, p)
        db.commit()
        nums = {r.name: r for r in rows if r.kind == "number"}
        terms = {r.name: r for r in rows if r.kind == "term"}
        assert nums["值班人员"].value == "6人" and nums["值班人员"].source == "D3"      # D3 优先
        assert nums["一级事件"].value == "15分钟"
        assert terms["信息科技部"].category == "部门" and terms["SIEM平台"].category == "系统"
        assert terms["SOC"].category == "简称" and terms["SOC"].value == "安全运营中心"
        again = consistency.build(db, p)                                          # 整表重算，可重复
        db.commit()
        assert len(again) == len(rows)
        block = consistency.prompt_block(db, p, "D6")
        assert "术语表" in block and "值班人员 6人" in block and "信息科技部（部门）" in block
        assert consistency.prompt_block(db, p, "D1") == ""                        # D1、D3 自己起草不给


def test_cards_block_submit_then_resolve(team):  # noqa: F811
    code, member, manager, _ = team
    _write(member, code, "D1", [D1])
    _write(member, code, "D3", [D3])
    _write(member, code, "D4", [D4_BAD, "建议引入托管夜间初筛 [推断]。"])
    r = member.post(f"/api/projects/{code}/deliverables/D4/signoff/submit", json={})
    assert r.status_code == 409
    assert any("一致性核对" in x for x in r.json()["detail"]["reasons"])
    with SessionLocal() as db:
        p = _project(db, code)
        cards = db.scalars(select(Confirmation).where(Confirmation.project_id == p.id,
                                                      Confirmation.kind == consistency.KIND)).all()
        subjects = sorted(c.subject for c in cards)
        assert subjects == ["D4:num:值班人员", "D4:term:信息科技处"]
        num = next(c for c in cards if "num" in c.subject)
        term = next(c for c in cards if "term" in c.subject)
        assert num.section_seq == 1 and "6人" in num.options[0]["text"] and "8人" in num.reason
        d = deliverables.get_deliverable(db, p, "D4")
        assert any("一致性核对" in x for x in quality.gate(db, d).reasons)
        logs = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                 AuditLog.action == "deliverable.consistency_check")).all()
        assert logs and all("值班人员" not in str(x.detail) for x in logs)        # 审计不记正文
        num_id, term_id = num.id, term.id
    assert member.post(f"/api/confirmations/{num_id}/resolve", json={"choice": "A"}).status_code == 200
    assert member.post(f"/api/confirmations/{term_id}/resolve", json={"choice": "B", "resolution": "按现场口径保留"}).status_code == 200
    with SessionLocal() as db:
        p = _project(db, code)
        d = deliverables.get_deliverable(db, p, "D4")
        assert d.sections[0].stale_reason == consistency.STALE                     # 选 A：该章需更新
        assert not any("一致性核对还有" in x for x in quality.gate(db, d).reasons)
        assert consistency.raise_cards(db, "platform", p, d) == 0                  # 处理过的不再出
    r = member.put(f"/api/projects/{code}/deliverables/D4/sections/1", json={"body": D4_BAD.replace("8 人", "6 人")})
    assert r.status_code == 201, r.text
    with SessionLocal() as db:
        p = _project(db, code)
        d = deliverables.get_deliverable(db, p, "D4")
        assert d.sections[0].stale_reason == ""                                    # 改写后清除
        assert [i.subject for i in consistency.check(db, p, d)] == ["D4:term:信息科技处"]   # 数字已改对
        assert consistency.raise_cards(db, "platform", p, d) == 0                  # 信息科技处选了保留，不再出卡
        assert consistency.gate_reason(db, d) == ""


def test_d1_d2_not_checked_and_delete(team):  # noqa: F811
    code, member, _, _ = team
    _write(member, code, "D1", [D1])
    _write(member, code, "D3", [D3])
    with SessionLocal() as db:
        p = _project(db, code)
        d2 = deliverables.get_deliverable(db, p, "D2")
        assert consistency.check(db, p, d2) == [] and consistency.gate_reason(db, d2) == ""
        consistency.build(db, p)
        db.commit()
        assert consistency.delete_for_project(db, p.id) > 0
        db.commit()
        assert db.scalars(select(ProjectTerm).where(ProjectTerm.project_id == p.id)).all() == []


def test_multifile_titles_not_compared(team):  # noqa: F811
    """#2273：多文件交付件的章名是产品配置的文件名，不是正文写法，文件名里的称呼不与术语表比对。"""
    code, member, _, _ = team
    _write(member, code, "D1", [D1])
    _write(member, code, "D3", [D3])
    title = "信息科技处值班管理办法"
    assert member.put(f"/api/projects/{code}/deliverables/D6/outline", json={"titles": [title]}).status_code == 200
    r = member.put(f"/api/projects/{code}/deliverables/D6/sections/1", json={"body": "值班长每班核对执行情况 [O-01]。"})
    assert r.status_code == 201, r.text
    with SessionLocal() as db:
        p = _project(db, code)
        consistency.build(db, p)
        d = deliverables.get_deliverable(db, p, "D6")
        assert [i.subject for i in consistency.check(db, p, d)] == ["D6:term:信息科技处"]    # 普通章名照常比对
        db.add(DeliverableFile(project_id=p.id, deliverable_code="D6", component_id="docs", file_key="F-01",
                               title=title, action="新建", section_seq=1))
        db.flush()
        assert consistency.check(db, p, d) == []
        db.rollback()
