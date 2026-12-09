"""六期 A129：方案取舍——关键方向条与抽屉（目标方案页签内，示意 47 / 54-v4 n4-plan）。只用虚拟数据。

依据：docs/工作项编号.md A129；后端利旧 A114 取舍卡（tradeoffs.py），不建表、不迁移。
- 关键方向（directions）：每道取舍题一个方向，状态 已定 / 自定义 / 待定；待定的自动列入方案评审“待您决定的取舍点”。
- 自定义：都不合适时不选选项、写一句自定义方案（过机密级检测）。
- 改选：已定方向可改选（须写理由除非改回推荐），改选后目标方案、路线图标“需更新”。
- 取舍结果进目标方案与路线图：工作页列方向与需更新、合成 Word 带“关键方向取舍”、评审 PPT 列待决取舍点。
"""
import io
from datetime import timedelta

import pytest
from docx import Document
from pptx import Presentation
from sqlalchemy import select

from app.core.db import SessionLocal, utcnow
from app.main import app
from app.models import AuditLog, Confirmation, Deliverable, Project
from app.project import kb_writable
from app.project import tradeoffs as tr

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project
from .test_gap_judgement import _seed
from .test_plan_a115 import _kb_result, _roadmap, _write


@pytest.fixture()
def proj(monkeypatch):
    monkeypatch.setattr(kb_writable, "_run", lambda db, p, eng=None: ("SOC", _kb_result()))
    code = _new_project()
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    _seed(code)
    return code, member


def _opts(*texts: str) -> list[dict]:
    return [{"key": "ABC"[i], "text": t, "pros": f"{t}的好处", "cons": f"{t}的代价",
             "impact": {"D5": f"{t}测算", "D6": "", "D7": f"{t}项目包"}} for i, t in enumerate(texts)]


def _cards(code: str) -> list[int]:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        cs = [Confirmation(project_id=p.id, kind=tr.KIND, title="牵头部门", agent=tr.AGENT_NAME, agent_code=tr.AGENT,
                           options=_opts("风险部统筹", "科技部统筹"), recommendation="A", reason="监管关注统筹",
                           deliverable_code="D5"),
              Confirmation(project_id=p.id, kind=tr.KIND, title="分级与访问控制联动", agent=tr.AGENT_NAME,
                           agent_code=tr.AGENT, options=_opts("改造现有平台", "先管住三级以上", "管理措施先行"),
                           recommendation="B", reason="三个月见效", deliverable_code="D5"),
              Confirmation(project_id=p.id, kind=tr.KIND, title="出境评估", agent=tr.AGENT_NAME, agent_code=tr.AGENT,
                           options=_opts("本期补做", "下期专项"), recommendation="", reason="",
                           deliverable_code="D5")]
        db.add_all(cs)
        db.commit()
        return [c.id for c in cs]


def _url(code: str, tail: str = "") -> str:
    return f"/api/projects/{code}/tradeoffs{tail}"


def _touch(code: str, dcode: str, delta: timedelta) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d = db.scalar(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.code == dcode))
        d.updated_at = utcnow() + delta
        db.commit()


# 关键方向条：每道题一个方向，带编号、状态、已选候选；待定的列入评审待决取舍点
def test_directions_bar(proj):
    code, member = proj
    a, b, c = _cards(code)
    assert member.post(_url(code, f"/{a}"), json={"choice": "A"}).status_code == 200
    v = member.get(_url(code)).json()
    ds = v["directions"]
    assert [d["no"] for d in ds] == [1, 2, 3]
    assert ds[0]["state"] == "decided" and ds[0]["choice"] == "A" and ds[0]["option"] == "风险部统筹"
    assert ds[1]["state"] == "pending" and ds[1]["candidates"] == ["改造现有平台", "先管住三级以上", "管理措施先行"]
    assert v["summary"] == {"total": 3, "decided": 1, "pending": 2, "stale": 0}
    assert [x["no"] for x in v["review_points"]] == [2, 3]


# 都不合适：不选选项、写自定义方案；空白不收、命中机密级检测拒收
def test_custom_choice(proj):
    code, member = proj
    a, b, c = _cards(code)
    assert member.post(_url(code, f"/{b}"), json={"choice": "", "reason": ""}).status_code == 422
    r = member.post(_url(code, f"/{b}"), json={"choice": "", "reason": "密码是 P@ssw0rd123，先联动三级系统"})
    assert r.status_code == 422
    r = member.post(_url(code, f"/{b}"), json={"choice": "", "reason": "领导小组审批 + 10 个工作日内更新分级目录"})
    assert r.status_code == 200, r.text
    d = next(x for x in member.get(_url(code)).json()["directions"] if x["id"] == b)
    assert d["state"] == "custom" and d["custom"] == "领导小组审批 + 10 个工作日内更新分级目录"
    decided = member.get(_url(code)).json()["decided"]
    assert any(x["id"] == b and x["choice"] == tr.CUSTOM and "领导小组" in x["option"] for x in decided)


# 改选：已定方向可改选，不选推荐须写理由；改选后目标方案、路线图标需更新；审计不记原文
def test_change_after_drafting_marks_plan_stale(proj):
    code, member = proj
    a, b, c = _cards(code)
    assert member.post(_url(code, f"/{b}"), json={"choice": "B"}).status_code == 200
    assert member.post(_url(code, f"/{b}"), json={"choice": "A"}).status_code == 409        # 未声明改选仍按已处理拒
    _write(code, "D5", [("目标运营模型", "分级联动先管住三级以上系统（虚拟）。")])
    _roadmap(code)
    _touch(code, "D5", timedelta(0))                         # 方向 2 定在起草之前，不算需更新
    _touch(code, "D7", timedelta(0))
    assert member.get(_url(code)).json()["summary"]["stale"] == 0
    assert member.post(_url(code, f"/{b}"), json={"choice": "A", "change": True}).status_code == 422   # 推翻推荐须写理由
    r = member.post(_url(code, f"/{b}"), json={"choice": "A", "change": True, "reason": "客户决定沿用现有平台"})
    assert r.status_code == 200, r.text
    assert r.json()["choice"] == "A"
    v = member.get(_url(code)).json()
    d = next(x for x in v["directions"] if x["id"] == b)
    assert d["state"] == "decided" and d["option"] == "改造现有平台" and d["stale"] == ["D5", "D7"]
    assert v["summary"]["stale"] == 1
    assert member.post(_url(code, f"/{c}"), json={"choice": "A", "change": True}).status_code == 409   # 未定的不能改选
    w = member.get(f"/api/projects/{code}/plan/workpage").json()
    assert [x["no"] for x in w["tradeoffs"]["directions"]] == [1, 2, 3]
    stale = next(t for t in w["todo"] if t["kind"] == "tradeoff_stale")
    assert stale["refs"] == ["方向 2"]
    pending = next(t for t in w["todo"] if t["kind"] == "tradeoff_open")
    assert pending["refs"] == ["方向 1", "方向 3"]
    _touch(code, "D5", timedelta(seconds=5))                 # 目标方案改过之后只剩路线图需更新
    d = next(x for x in member.get(_url(code)).json()["directions"] if x["id"] == b)
    assert d["stale"] == ["D7"]
    with SessionLocal() as db:
        log = db.scalars(select(AuditLog).where(AuditLog.action == "tradeoff.change")).all()
        assert len(log) == 1 and "沿用现有平台" not in str(log[0].detail)


# 取舍结果写进合成 Word（关键方向取舍一节），评审 PPT 列待决取舍点
def test_results_in_word_and_review_pptx(proj):
    code, member = proj
    a, b, c = _cards(code)
    member.post(_url(code, f"/{a}"), json={"choice": "A"})
    member.post(_url(code, f"/{b}"), json={"choice": "", "reason": "先联动六个三级以上系统，其余次年"})
    _write(code, "D5", [("目标运营模型", "建设统一的安全运营中心（虚拟）。")])
    _roadmap(code)
    r = member.get(f"/api/projects/{code}/plan/export.docx")
    assert r.status_code == 200, r.text
    text = "\n".join(p.text for p in Document(io.BytesIO(r.content)).paragraphs)
    assert "关键方向取舍" in text
    assert "牵头部门：风险部统筹" in text and "分级与访问控制联动：自定义——先联动六个三级以上系统" in text
    assert "出境评估：待客户决定" in text
    assert text.index("关键方向取舍") < text.index("M-01 建立夜间值守")
    r = member.get(f"/api/projects/{code}/plan/review.pptx")
    assert r.status_code == 200, r.text
    prs = Presentation(io.BytesIO(r.content))
    texts = "\n".join(sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.has_text_frame)
    assert "待您决定的取舍点" in texts and "出境评估" in texts and "本期补做" in texts


def test_change_other_project_404(proj):
    code, member = proj
    a, _, _ = _cards(code)
    other = logged_in_client(app, create_user(("consultant",), {}))
    assert other.post(_url(code, f"/{a}"), json={"choice": "A", "change": True}).status_code == 404
