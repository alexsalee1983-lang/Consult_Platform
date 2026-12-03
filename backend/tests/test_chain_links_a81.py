"""五期 A81：交付链连线补齐（交付链数据流审计 2026-12-03 第三节第 6、12、15、17 条）。虚拟客户，模型打桩。

- 第 6 条：冻结点与影响卡补 D1→D2、D3→D4、D4/D5/D7→D8；发现表改优先级 / 驳回标 D5～D7“需更新”，
  事实确认改了已定事实标 D3“需更新”。
- 第 12 条：输出包组件叠加结构类定制项（增删组件，项目经理确认生效后才算）。
- 第 15 条：资料导入后按题库 prefill.source 关键词匹配证据编号，生成 channel=prefill 的待核对答案（程序规则，不调模型）。
- 第 16 条：D2 程序生成读 D2 的生效定制项，作为不访谈范围 / 重点深挖的补充。
- 第 17 条：变更单转生效时工期周数累加到项目总周数，并按 D1 回写计划（不被 D1 原周期冲掉）。
"""
import secrets

from sqlalchemy import select

from app.core.db import SessionLocal, utcnow
from app.main import app
from app.models import ChangeOrder, Confirmation, Customization, Deliverable, Project, User
from app.models.survey import SurveyAnswer, SurveyPack
from app.project import deliverables as dsvc
from app.project import d2pack, freeze, outputs, survey
from app.seed import DELIVERABLES

from .conftest import create_user, logged_in_client
from .test_a26_deliv import _draft, model, team  # noqa: F401  model、team 是 fixture
from .test_component_edit import PPT_BODY, _findings
from .test_local_only import DOC, team as lo_team  # noqa: F401
from .test_rework import _agent_write, _outline


def _project(service: str = "SOC 运营体系设计") -> str:
    code = f"A81-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service=service, industry="银行", tier="standard", total_weeks=12)
        p.deliverables = [Deliverable(code=f"D{i + 1}", title=t) for i, t in enumerate(DELIVERABLES)]
        db.add(p)
        db.commit()
    return code


def _stale(code: str, dcode: str) -> list[str]:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d = next(x for x in p.deliverables if x.code == dcode)
        return [s.stale_reason for s in d.sections]


# ---- 第 6 条：上游 → 下游连线 ----

def test_freeze_upstream_covers_d1_d3_and_d8():
    assert freeze.UPSTREAM["D2"] == ("D1",)
    assert freeze.UPSTREAM["D4"] == ("D3",)
    assert freeze.UPSTREAM["D8"] == ("D4", "D5", "D7")
    assert freeze.downstream_of("D1") == ["D2"]
    assert freeze.downstream_of("D3") == ["D4"]
    assert freeze.downstream_of("D4") == ["D5", "D8"]
    assert freeze.downstream_of("D7") == ["D8"]


def test_d3_and_d7_signed_after_change_send_impact_cards(team, model):  # noqa: F811
    code, _, member, _, _ = team
    _draft(member, code, "D4")                         # 下游先起草
    _draft(member, code, "D8")
    _draft(member, code, "D3")                         # 上游之后才写
    _draft(member, code, "D7")
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        by = {d.code: d for d in p.deliverables}
        assert freeze.on_signed(db, p, by["D3"]) == 1
        assert freeze.on_signed(db, p, by["D7"]) == 1
        db.commit()
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        subjects = {c.subject for c in db.scalars(select(Confirmation).where(
            Confirmation.project_id == p.id, Confirmation.kind == freeze.IMPACT))}
    assert subjects == {"D3>D4", "D7>D8"}


def test_finding_priority_and_reject_mark_d5_to_d7_stale():
    code = _project()
    user = create_user(("consultant",), {code: "member"})
    c = logged_in_client(app, user)
    _outline(c, code)
    _agent_write(code, user[0], 1, PPT_BODY)
    for dc in ("D5", "D6", "D7"):
        _outline(c, code, dc, ("方案",))
        _agent_write(code, user[0], 1, "目标运营模型按发现表排定 [推断]。", dcode=dc)
    _findings(code)
    base = f"/api/projects/{code}/components/findings"
    r = c.post(f"{base}/F-01", json={"action": "priority", "priority": "中", "reason": "客户已有夜班外包合同"})
    assert r.status_code == 201, r.text
    for dc in ("D5", "D6", "D7"):
        assert all(_stale(code, dc)), dc
    assert not any(_stale(code, "D4"))               # 发现表本身所在的 D4 不标
    with SessionLocal() as db:                        # 清掉标记再试驳回
        p = db.scalar(select(Project).where(Project.code == code))
        for d in p.deliverables:
            for s in d.sections:
                s.stale_reason = ""
        db.commit()
    assert c.post(f"{base}/F-02", json={"action": "reject"}).status_code == 201
    assert all(_stale(code, "D5"))
    c.__exit__(None, None, None)


def _answers(code: str, values: list[tuple[str, str]]) -> list[int]:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        pack = db.scalar(select(SurveyPack).where(SurveyPack.project_id == p.id))
        if pack is None:
            pack = SurveyPack(project_id=p.id, code="P-01", pack_hash="x" * 64, tier="standard",
                              qids=["SOC-ORG-901"], created_by="x")
            db.add(pack)
            db.flush()
        rows = [SurveyAnswer(project_id=p.id, pack_id=pack.id, qid="SOC-ORG-901", control="SOC.ORG.01",
                             respondent_role=f"角色{i}", kind="closed", value=v, fact_status=st, source="document",
                             channel="prefill") for i, (v, st) in enumerate(values)]
        db.add_all(rows)
        db.commit()
        return [r.id for r in rows]


def test_confirm_fact_that_changes_settled_fact_marks_d3_stale():
    code = _project()
    user = create_user(("consultant",), {code: "member"})
    c = logged_in_client(app, user)
    _outline(c, code, "D3", ("事实清单",))
    _agent_write(code, user[0], 1, "安全运营由信息科技部牵头 [D-01]。", dcode="D3")
    first, = _answers(code, [("A", "pending")])
    with SessionLocal() as db:                        # 第一次确认：没有改已定事实，不标
        p = db.scalar(select(Project).where(Project.code == code))
        u = db.scalar(select(User).where(User.username == user[0]))
        survey.confirm_fact(db, u, p, db.get(SurveyAnswer, first), "安全负责人")
    assert not any(_stale(code, "D3"))
    second, = _answers(code, [("B", "pending")])
    with SessionLocal() as db:                        # 改成另一个选项：已定事实变了，D3 标“需更新”
        p = db.scalar(select(Project).where(Project.code == code))
        u = db.scalar(select(User).where(User.username == user[0]))
        survey.confirm_fact(db, u, p, db.get(SurveyAnswer, second), "安全负责人")
    assert all(_stale(code, "D3"))
    c.__exit__(None, None, None)


# ---- 第 12 条：输出包组件叠加结构类定制项 ----

def _custom(code: str, dcode: str, action: str, title: str, status: str = "active") -> int:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        i = Customization(project_id=p.id, source="d1", kind="structure", action=action, section_title=title,
                          deliverable_code=dcode, text=f"{'增加' if action == 'add' else '去掉'}“{title}”",
                          status=status, created_by="x", changed_at=utcnow())
        db.add(i)
        db.commit()
        return i.id


def _comps(code: str) -> dict[str, dict]:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        data = outputs.packs(p)
    return {c["id"]: c for st in data["stages"] for d in st["deliverables"] for c in d["components"]}


def test_outputs_components_follow_structural_customizations():
    code = _project()
    comps = _comps(code)
    assert comps["D1-C03"]["included"] is True and comps["D5-C07"]["included"] is False
    rm = _custom(code, "D1", "remove", "启动会 PPT")
    add = _custom(code, "D5", "add", "外包管理方案")
    _custom(code, "D6", "add", "值班与处置手册", status="pending_pm")      # 项目经理未确认：不生效
    comps = _comps(code)
    assert comps["D1-C03"]["included"] is False and comps["D1-C03"]["customization"] == f"C-{rm}"
    assert comps["D5-C07"]["included"] is True and comps["D5-C07"]["customization"] == f"C-{add}"
    assert comps["D6-C05"]["included"] is False and comps["D6-C05"]["customization"] == ""
    assert comps["D1-C01"]["included"] is True                            # 没对上组件名的不动


def test_component_customization_not_checked_as_section():
    """组件增删不当成章节增删核对（不出“缺章节”阻断）。"""
    from app.project import customizations
    code = _project()
    _custom(code, "D5", "add", "外包管理方案")
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d5 = next(d for d in p.deliverables if d.code == "D5")
        from app.project import quality  # noqa: F401  review_issues 延迟导入 quality._issue
        assert customizations.review_issues(db, p, d5, {}) == []


# ---- 第 15 条：资料导入后自动预填 ----

PQ = f"SOC-PRF-{secrets.randbelow(900) + 100}"


def _bank_pack(code: str) -> None:
    with SessionLocal() as db:
        survey.import_bank(db, [{"id": PQ, "product": "SOC", "domain": "流程", "control_ids": ["SOC.PRC.09"],
                                 "kind": "closed", "stem": "是否有书面值班制度", "channel": "prefill",
                                 "options": [{"key": "A", "text": "没有"}, {"key": "B", "text": "有并执行"}],
                                 "prefill": [{"source": "policy_docs"}]}])
        p = db.scalar(select(Project).where(Project.code == code))
        db.add(SurveyPack(project_id=p.id, code="P-01", pack_hash="y" * 64, tier="standard", qids=[PQ],
                          created_by="x"))
        db.commit()


def test_document_upload_prefills_matching_questions(lo_team):  # noqa: F811
    code, c, _, _, _ = lo_team
    _bank_pack(code)
    r = c.post(f"/api/projects/{code}/documents", files={"file": ("值班制度.docx", DOC, "application/octet-stream")})
    assert r.status_code == 201, r.text
    ev = r.json()["code"]
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        rows = list(db.scalars(select(SurveyAnswer).where(SurveyAnswer.project_id == p.id, SurveyAnswer.qid == PQ)))
    assert len(rows) == 1
    a = rows[0]
    assert (a.channel, a.source, a.fact_status, a.value) == ("prefill", "document", survey.PREFILL_STATUS, "")
    assert ev in a.text
    # 不自动确认、不当成事实确认
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        u = db.scalar(select(User).where(User.username == lo_team[3]))
        try:
            survey.confirm_fact(db, u, p, db.get(SurveyAnswer, a.id), "安全负责人")
            raise AssertionError("预填候选不能直接确认")
        except survey.SurveyError as e:
            assert e.status == 422


def test_prefill_matches_by_keywords_and_dedupes():
    code = _project()
    _bank_pack(code)
    user = create_user(("consultant",), {code: "member"})
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        u = db.scalar(select(User).where(User.username == user[0]))
        assert survey.prefill_from_evidence(db, u, p, "D-01", "网络拓扑图说明") == 0     # 关键词对不上
        assert survey.prefill_from_evidence(db, u, p, "D-02", "信息安全管理制度汇编") == 1
        assert survey.prefill_from_evidence(db, u, p, "D-03", "值班管理办法") == 0       # 同题已有候选：只追加编号
        rows = list(db.scalars(select(SurveyAnswer).where(SurveyAnswer.project_id == p.id, SurveyAnswer.qid == PQ)))
        assert len(rows) == 1 and "D-02" in rows[0].text and "D-03" in rows[0].text


# ---- 第 17 条：变更单工期回写 ----

def test_effective_change_order_adds_weeks_and_survives_plan_writeback():
    from app.project import stages
    code = _project()
    pm_user = create_user(("consultant",), {code: "manager"})
    pm = logged_in_client(app, pm_user)
    _outline(pm, code, "D1", ("项目周期",))
    _agent_write(code, pm_user[0], 1, "**项目周期**：12 周", dcode="D1")
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        o = ChangeOrder(project_id=p.id, request="D6 加一份值班手册", affects=["D6"], weeks=2, source="会上勾选",
                        created_by="x")
        db.add(o)
        db.commit()
        oid = o.id
    r = pm.post(f"/api/projects/{code}/change-orders/{oid}/decide", json={"decision": "confirm"})
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert p.total_weeks == 14
        stages.plan_writeback(db, p, "platform")         # 再按 D1 回写：D1 周期 + 已生效变更单周数
        assert p.total_weeks == 14
        assert dsvc.get_version(next(d for d in p.deliverables if d.code == "D1").sections[0]) is not None
    pm.__exit__(None, None, None)


# ---- 第 16 条：D2 程序生成读定制项 ----

def test_d2_basis_merges_effective_d2_customizations():
    code = _project()
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        rows = [("D2", "wording", "不访谈管理层", "active"), ("D2", "wording", "重点看夜间与节假日值守", "active"),
                ("D2", "wording", "不访谈安全负责人", "rejected"), ("D5", "wording", "不访谈运营值班", "active")]
        for dcode, kind, text, status in rows:
            db.add(Customization(project_id=p.id, source="d1", kind=kind, deliverable_code=dcode, text=text,
                                 status=status, created_by="x", changed_at=utcnow()))
        db.commit()
        basis = d2pack.effective_basis(db, p)
        assert "不访谈管理层" in basis["exclude"] and "重点看夜间与节假日值守" in basis["focus"]
        assert "安全负责人" not in basis["exclude"] and "运营值班" not in basis["exclude"]   # 未生效 / 别的交付件不算
        assert "管理层" not in d2pack.roles(p, basis)
