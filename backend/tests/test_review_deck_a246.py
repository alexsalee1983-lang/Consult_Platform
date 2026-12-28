"""六期 A246（总成 v3.5 5.14.2、动作表·方案材料）：评审 PPT 工作台。只用虚拟数据（BANK-A 类虚拟项目）。

- 前三份（取舍决策卡、目标方案、路线图）未就绪：状态 wait，列缺哪份，不出幻灯；
- 就绪后自动出草稿：幻灯从目标方案、路线图、决策卡汇总，每页带来源，审阅级“审”，版式锁定母版；
- 幻灯文字改（新版本、过机密级检测、审计只记页号版本长度）、批注（右栏）；
- 改过的页上游再变 → “需更新”，可“用上游”或“忽略”；导出 PPT 与工作台同一数据源（改过的字进导出）。
"""
import io

from pptx import Presentation
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Deliverable, DeliverableSection, Project, SectionVersion

from .conftest import create_user, logged_in_client
from .test_plan_a115 import _roadmap, _write, proj  # noqa: F401
from .test_tradeoffs_a129 import _cards


def _deck(member, code: str):
    r = member.get(f"/api/projects/{code}/plan/review-deck")
    assert r.status_code == 200, r.text
    return r.json()


def _ready(code: str) -> None:
    _cards(code)
    _write(code, "D5", [("目标运营模型", "建设统一的安全运营中心（虚拟）。\n先夯基础，再常态化。")])
    _roadmap(code)


def _texts(content: bytes) -> str:
    prs = Presentation(io.BytesIO(content))
    return "\n".join(sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.has_text_frame)


def test_wait_lists_missing(proj):  # noqa: F811
    """AC-p59-plan-pack-04：前三份未就绪，评审 PPT 等前置并列缺哪份，不出幻灯。"""
    code, member = proj
    d = _deck(member, code)
    assert d["status"] == "wait" and d["slides"] == []
    assert [x["name"] for x in d["ready"] if not x["ok"]] == ["取舍决策卡", "目标方案", "整改建议路线图"]
    _write(code, "D5", [("目标运营模型", "建设统一的安全运营中心（虚拟）。")])
    d = _deck(member, code)
    assert [x["name"] for x in d["ready"] if not x["ok"]] == ["取舍决策卡", "整改建议路线图"]


def test_draft_from_three_sources(proj):  # noqa: F811
    """AC-p59-plan-pack-04：前三份就绪后自动出草稿。"""
    code, member = proj
    _ready(code)
    d = _deck(member, code)
    assert d["status"] == "draft" and d["level"] == "审" and d["master"]
    keys = [s["key"] for s in d["slides"]]
    assert keys[0] == "target" and keys[-1] == "ask" and "points" in keys and "gantt" in keys
    target = d["slides"][0]
    assert target["points"] == ["建设统一的安全运营中心（虚拟）。", "先夯基础，再常态化。"]
    assert target["src"][0]["dcode"] == "D5"
    pts = next(s for s in d["slides"] if s["key"] == "points")
    assert pts["src"][0]["label"] == "取舍决策卡" and len(pts["points"]) == 3
    pack = next(s for s in d["slides"] if s["key"] == "pack")
    assert pack["table"][1][0] == "M-01" and pack["src"][0]["dcode"] == "D7"
    assert all(s["version"] == 0 and not s["stale"] for s in d["slides"])


def test_edit_comment_export_and_stale(proj):  # noqa: F811
    """AC-p59-plan-pack-15（改字存新版本、批注、审计不记原文）、AC-p59-plan-pack-16（导出 PPT 含改后文字，同一份数据）。"""
    code, member = proj
    _ready(code)
    url = f"/api/projects/{code}/plan/review-deck/slides/target"
    body = {"title": "目标蓝图", "points": ["三年建成运营体系（虚拟）"], "notes": "先讲结论", "version": 0}
    r = member.put(url, json=body)
    assert r.status_code == 200, r.text
    s = next(x for x in r.json()["slides"] if x["key"] == "target")
    assert s["title"] == "目标蓝图" and s["version"] == 1 and s["edited"] and not s["stale"]
    assert member.put(url, json=body).status_code == 409                      # 旧版本号：别人已改过
    bad = {**body, "points": ["管理口令 password=Abc12345!xyz"], "version": 1}
    assert member.put(url, json=bad).status_code == 422                       # 机密级检测
    r = member.post(f"{url}/comments", json={"text": "第 1 页结论再短一点"})
    assert r.status_code == 200, r.text
    s = next(x for x in r.json()["slides"] if x["key"] == "target")
    assert s["comments"][0]["text"] == "第 1 页结论再短一点"
    r = member.get(f"/api/projects/{code}/plan/review.pptx")
    assert r.status_code == 200, r.text
    assert "目标蓝图" in _texts(r.content) and "三年建成运营体系（虚拟）" in _texts(r.content)
    with SessionLocal() as db:                                                # 上游目标方案改了 → 需更新
        p = db.scalar(select(Project).where(Project.code == code))
        dd = db.scalar(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.code == "D5"))
        sec = db.scalar(select(DeliverableSection).where(DeliverableSection.deliverable_id == dd.id))
        sec.current_version = 2
        db.add(SectionVersion(section_id=sec.id, version=2, body="改为两年建成（虚拟）。", char_count=9,
                              body_sha="1" * 64, sources={}, author="t"))
        db.commit()
    s = next(x for x in _deck(member, code)["slides"] if x["key"] == "target")
    assert s["stale"] and s["title"] == "目标蓝图" and s["upstream"]["points"] == ["改为两年建成（虚拟）。"]
    r = member.post(f"{url}/stale", json={"action": "ignore"})
    s = next(x for x in r.json()["slides"] if x["key"] == "target")
    assert not s["stale"] and s["title"] == "目标蓝图"
    r = member.post(f"{url}/stale", json={"action": "use_source"})
    s = next(x for x in r.json()["slides"] if x["key"] == "target")
    assert not s["edited"] and s["points"] == ["改为两年建成（虚拟）。"] and s["comments"]   # 批注保留
    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.action.like("plan.review_slide%"))).all()
        assert {x.action for x in logs} >= {"plan.review_slide_edit", "plan.review_slide_comment"}
        assert all("三年建成" not in str(x.detail) and "再短一点" not in str(x.detail) for x in logs)


def test_edit_before_ready_409_and_bad_key(proj):  # noqa: F811
    code, member = proj
    url = f"/api/projects/{code}/plan/review-deck/slides/target"
    assert member.put(url, json={"title": "x", "points": [], "notes": "", "version": 0}).status_code == 409
    _ready(code)
    bad = f"/api/projects/{code}/plan/review-deck/slides/nope"
    assert member.put(bad, json={"title": "x", "points": [], "notes": "", "version": 0}).status_code == 404


def test_non_member_404(proj):  # noqa: F811
    code, _ = proj
    other = logged_in_client(app, create_user(("consultant",), {}))
    assert other.get(f"/api/projects/{code}/plan/review-deck").status_code == 404
    assert other.post(f"/api/projects/{code}/plan/review-deck/slides/target/comments",
                      json={"text": "x"}).status_code == 404
