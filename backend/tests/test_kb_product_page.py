"""六期 #1751 知识中心 › 产品页（总成 6.6）：四个页头指标可复算；待审基线候选数只给知识管理员；六个页签每行带层；
黄金样例单列；没有这个产品 404。只用虚拟数据（BANK-A 类代号）。"""
import secrets
import uuid

from app.core.db import SessionLocal, utcnow
from app.kb import ontology
from app.main import app
from app.models import Project, ProjectConfig, SurveyQuestion
from app.products import config
from app.project import survey
from app.services import owner_gate

from .conftest import create_user, logged_in_client

LAYERS = ("公司格式骨架", "产品基线", "行业包")


def _get(roles: tuple[str, ...], code: str = "SOC") -> tuple[int, dict]:
    c = logged_in_client(app, create_user(roles))
    try:
        r = c.get(f"/api/kb/products/{code}")
        return r.status_code, r.json()
    finally:
        c.__exit__(None, None, None)


def _cps() -> list[str]:
    prod = config.catalog().products["SOC"]
    return [f"{s.id}.{cp}" for s in ontology.view_of(prod, ontology.load()).controls for cp in s.checkpoints]


def _project(code: str, product: str = "SOC", **kw) -> None:
    with SessionLocal() as db:
        p = Project(code=code, service="虚拟服务", industry="银行", **kw)
        db.add(p)
        db.flush()
        db.add(ProjectConfig(project_id=p.id, product=product, modules=[], product_version="v0", module_versions={},
                             snapshot={"product": product}, created_by="test"))
        db.commit()


def test_import_keeps_question_checkpoints():
    q = survey._validate({"id": "SOC-ORG-901", "product": "SOC", "control_ids": ["SOC.ORG.01"],
                          "checkpoints": ["SOC.ORG.01.a"], "kind": "open", "stem": "虚拟题面：值班如何交接？"})
    assert q["variants"][survey.META]["checkpoints"] == ["SOC.ORG.01.a"]


def test_coverage_counts_checkpoints_with_bank_question():
    cps = _cps()
    _, before = _get(("consultant",))
    assert before["coverage"]["total"] == len(cps) > 0
    covered = {s["checkpoint"] for s in before["tabs"]["questions"] if s["status"] == "题库"}
    free = next(cp for cp in cps if cp not in covered)
    other = next(cp for cp in cps if cp not in covered | {free})
    with SessionLocal() as db:
        for i, (prod, cp) in enumerate((("SOC", free), ("IRE", other))):   # 别的产品的题不算
            db.add(SurveyQuestion(qid=f"SOC-TST-{secrets.randbelow(10**6):06d}{i}", control=cp.rsplit(".", 1)[0],
                                  kind="open", text="虚拟题面", options=[], products=[prod],
                                  variants={survey.META: {"checkpoints": [cp]}}, updated_at=utcnow()))
        db.commit()
    _, after = _get(("consultant",))
    cov = after["coverage"]
    assert cov["covered"] == before["coverage"]["covered"] + 1
    assert cov["rate"] == round(100 * cov["covered"] / cov["total"])
    slot = next(s for s in after["tabs"]["questions"] if s["checkpoint"] == free)
    assert slot["status"] == "题库" and slot["questions"] >= 1


def test_baseline_version_and_in_use_count():
    prod = config.catalog().products["SOC"]
    _, before = _get(("consultant",))
    assert before["baseline"]["version"] == prod.version
    assert before["baseline"]["pack"]["version"] == "v1"           # 模板包当前生效版（A218）
    tag = secrets.token_hex(3).upper()
    _project(f"BANK-U{tag}")
    _project(f"BANK-V{tag}", deleted_at=utcnow())                  # 已删除不算
    _project(f"GRID-W{tag}", product="IRE")                       # 别的产品不算
    _, after = _get(("consultant",))
    assert after["in_use"] == before["in_use"] + 1
    assert "BANK-U" not in str(after)                              # 只给数，不列项目代号


def test_candidates_only_for_knowledge_admin():
    """AC-kprod-07：待审基线候选数只给知识管理员；顾问、知识专家、项目经理接口不给该字段。"""
    _, before = _get(("knowledge_admin",))
    with SessionLocal() as db:
        for target in ("SOC-BASE", "SOC 全景字段清单", "SOCX 题库", "IRE-BASE"):
            owner_gate.propose_template(db, "test", uuid.uuid4().hex[:16], {
                "target": target, "trigger": "依据变了", "kind": "题库", "draft": "虚拟草稿", "basis": [], "agent": ""})
        db.commit()
    _, after = _get(("knowledge_admin",))
    assert after["candidates"] == before["candidates"] + 2
    for roles in (("consultant",), ("knowledge_expert",), ("project_lead",)):
        status, body = _get(roles)
        assert status == 200 and "candidates" not in body


def test_tabs_layers_and_samples():
    """AC-kprod-01（页签与每行层）、AC-kprod-06（黄金样例 samples 与页签表分开）。"""
    status, body = _get(("knowledge_expert",))
    assert status == 200
    tabs = body["tabs"]
    assert set(tabs) == {"scope", "roles", "questions", "observe", "docs", "outputs"}
    for k in ("scope", "roles", "docs", "outputs"):
        assert tabs[k], k
        assert all(any(row["layer"].startswith(x) or x in row["layer"] for x in LAYERS) for row in tabs[k]), k
    layers = {r["layer"] for r in tabs["scope"]}
    assert "产品基线" in layers and "公司格式骨架" in layers and any(x.startswith("行业包 · ") for x in layers)
    assert [d["code"] for d in tabs["outputs"]] == [d.code for d in config.catalog().products["SOC"].deliverables]
    assert body["samples"] and all("示例" in s["title"] for s in body["samples"])
    assert all(s["source"].startswith("产品模板包") and s["purpose"] for s in body["samples"])   # #2040 来源、用途


def test_unknown_product_404():
    status, _ = _get(("consultant",), "NOPE")
    assert status == 404




def test_question_slot_closed_options():
    """#2430（v10 kprod 问卷页签“闭合选项 1～5 级”）：槽位带本产品封闭题的选项（按级排序、去掉“不清楚”）；
    只有开放题或空槽的检查点 options 为空。"""
    cps = _cps()
    _, before = _get(("consultant",))
    covered = {s["checkpoint"] for s in before["tabs"]["questions"] if s["status"] == "题库"}
    free = next(cp for cp in cps if cp not in covered)
    opts = [{"key": "A", "label": "虚拟：未建立"}, {"key": "B", "label": "虚拟：临时做法"}, {"key": "C", "label": "虚拟：有制度并执行"}]
    with SessionLocal() as db:
        db.add(SurveyQuestion(qid=f"SOC-TST-{secrets.randbelow(10**6):06d}c", control=free.rsplit(".", 1)[0],
                              kind="closed", text="虚拟封闭题面", options=opts, products=["SOC"],
                              variants={survey.META: {"checkpoints": [free]}}, updated_at=utcnow()))
        db.commit()
    _, after = _get(("consultant",))
    slots = {s["checkpoint"]: s for s in after["tabs"]["questions"]}
    assert slots[free]["options"] == ["虚拟：未建立", "虚拟：临时做法", "虚拟：有制度并执行"]
    assert all(s["options"] == [] for s in slots.values() if s["status"] == "空槽")


def test_question_slot_pending_candidate_status():
    """#2442（v10 kprod 问卷第三态）：待审基线候选卡 basis 指向某检查点（或其控制项）→ 该槽状态“待审候选”并给张数；
    只给知识管理员，其他角色仍是题库 / 空槽、不带张数；别的产品的卡不算。"""
    cp = _cps()[0]
    ctrl = cp.rsplit(".", 1)[0]
    with SessionLocal() as db:
        for target, basis in (("SOC", [cp]), ("SOC", [ctrl]), ("IRE", [cp])):
            owner_gate.propose_template(db, "test", uuid.uuid4().hex[:16], {
                "target": target, "trigger": "项目里改过", "kind": "题库", "draft": "虚拟草稿", "basis": basis, "agent": ""})
        db.commit()
    _, body = _get(("knowledge_admin",))
    slot = next(s for s in body["tabs"]["questions"] if s["checkpoint"] == cp)
    assert slot["status"] == "待审候选" and slot["candidates"] >= 2
    _, other = _get(("consultant",))
    slot = next(s for s in other["tabs"]["questions"] if s["checkpoint"] == cp)
    assert slot["status"] in ("题库", "空槽") and "candidates" not in slot


def test_outputs_chapter_source_per_deliverable():
    """#2442（v10 kprod 交付件结构“章节来源”）：逐行写——文稿类有格式骨架、工具类写程序生成；产品基线章节带节数；
    行业包监管段只在分析阶段交付件（差距分析）。"""
    prod = config.catalog().products["SOC"]
    _, body = _get(("consultant",))
    rows = {r["code"]: r for r in body["tabs"]["outputs"]}
    for d in prod.deliverables:
        src = rows[d.code]["source"]
        assert ("格式骨架" in src) == (d.edit == "doc"), d.code
        assert ("程序生成" in src) == (d.edit == "tool"), d.code
        assert (f"产品基线章节 {len(d.outline)} 节" in src) if d.outline else ("产品基线" in src)
        assert ("行业包监管段" in src) == (d.stage == "分析" and bool(prod.industry_basis)), d.code
    assert len({r["source"] for r in rows.values()}) > 1     # 不是整列同一口径


def _get_user(user) -> dict:
    c = logged_in_client(app, user)
    try:
        return c.get("/api/kb/products/SOC").json()
    finally:
        c.__exit__(None, None, None)


def test_roles_tab_default_lead_witness_and_ways():
    """#2453（v10 kprod 分工）：按控制项一行——默认主责 / 默认印证取产品访谈角色（关注含该控制项所在域，
    题库受访角色命中多的在前、并列按配置顺序），适合方式由本产品题库渠道推（自评→问、访谈/讨论→谈、预填→料、观察→看）。"""
    prod = config.catalog().products["SOC"]
    personas = [p for p in prod.raw["inputs"]["personas"]]
    view = ontology.view_of(prod, ontology.load())
    tag = secrets.token_hex(3).upper()
    ctrl = view.controls[0].id
    with SessionLocal() as db:
        db.add(SurveyQuestion(qid=f"SOC-TSR-{tag}", control=ctrl, kind="open", text="虚拟题面", options=[], products=["SOC"],
                              variants={survey.META: {"roles": ["管理层"], "channel": "prefill"}}, updated_at=utcnow()))
        db.commit()
    _, body = _get(("consultant",))
    rows = body["tabs"]["roles"]
    assert [r["control"] for r in rows] == [s.id for s in view.controls]
    row = rows[0]
    dom = row["domain"]
    fit = [p["role"] for p in personas if dom in (p.get("focus") or [])]
    assert row["lead"] in fit and set(row["witness"]) == set(fit) - {row["lead"]}
    assert "料" in row["ways"] and row["layer"] == "产品基线"
    assert body["roles_note"].startswith("项目立项后成为信息源地图")


def test_import_keeps_observe_hints():
    q = survey._validate({"id": "SOC-ORG-902", "product": "SOC", "control_ids": ["SOC.ORG.03"], "kind": "open",
                          "stem": "虚拟题面：值班现场", "channel": "onsite",
                          "observe": {"look": "看排班表与在岗人数", "pitfall": "夜班一人兼多岗"}})
    assert q["variants"][survey.META]["observe"] == {"look": "看排班表与在岗人数", "pitfall": "夜班一人兼多岗"}


def test_observe_tab_item_and_two_hints():
    tag = secrets.token_hex(3).upper()
    with SessionLocal() as db:
        db.add(SurveyQuestion(qid=f"SOC-OBS-{tag}", control="SOC.ORG.03", kind="open", text="值班现场（虚拟）", options=[],
                              products=["SOC"], updated_at=utcnow(),
                              variants={survey.META: {"channel": "onsite", "observe": {"look": "看排班表", "pitfall": "只看白班"}}}))
        db.commit()
    _, body = _get(("consultant",))
    row = next(r for r in body["tabs"]["observe"] if r["qid"] == f"SOC-OBS-{tag}")
    assert row["item"] == "值班现场（虚拟）" and row["look"] == "看排班表" and row["pitfall"] == "只看白班"


def test_docs_tab_checkpoints_from_prefill_questions():
    """#2453：资料“对应检查点”= 题库里预填来源等于该资料 prefill 键的题的检查点（没登记检查点的题记控制项）。"""
    prod = config.catalog().products["SOC"]
    mat = next(m for m in prod.raw["inputs"]["materials"] if m.get("prefill"))
    cp = _cps()[-1]
    tag = secrets.token_hex(3).upper()
    with SessionLocal() as db:
        db.add(SurveyQuestion(qid=f"SOC-PFD-{tag}", control=cp.rsplit(".", 1)[0], kind="open", text="虚拟题面", options=[],
                              products=["SOC"], updated_at=utcnow(),
                              variants={survey.META: {"prefill": [mat["prefill"]], "checkpoints": [cp]}}))
        db.commit()
    _, body = _get(("consultant",))
    row = next(r for r in body["tabs"]["docs"] if r["id"] == mat["id"])
    assert cp in row["checkpoints"]
    assert all(isinstance(r["checkpoints"], list) for r in body["tabs"]["docs"])


def test_in_use_codes_only_for_members():
    """#2453（v10 KPI“在用项目 1 BANK-A”）：只列当前用户是成员的在用项目代号；非成员只见数（红线 6）。"""
    tag = secrets.token_hex(3).upper()
    code = f"BANK-M{tag}"
    _project(code)
    mine = _get_user(create_user(("consultant",), projects={code: "member"}))
    assert code in mine["in_use_codes"]
    other = _get_user(create_user(("consultant",)))
    assert code not in other["in_use_codes"] and code not in str(other)
