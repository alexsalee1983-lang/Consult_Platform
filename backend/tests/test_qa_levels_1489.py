"""六期 #1489（Agent 规划审视建议 7、3.6、3.10）：质量评审按审阅分级定深度，预判问答单源。

- 签级：全维度评审 + 挑战清单；审级：只查资质边界用语、机密级（程序判）和口径冲突、覆盖不足（评审 Agent 轻查），
  自检不过自动升签级重评；看级、免级不评审，门禁不要求评审。旧档案名 full = 签、light = 审。
- 预判问答：质量评审只出挑战清单，报告与客户沟通 Agent 以挑战清单为输入执笔，只出一份。虚拟客户数据。
"""
import json

import httpx
import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import AuditLog, Deliverable, Project, QualityReview
from app.products import config
from app.project import configs, quality, review_issues
from app.project import slides_qa as sq
from app.services import gateway

from .test_quality import BODY1, BODY2, _draft, _review, model, team  # noqa: F401
from .test_slides_qa_1231 import _fake, _seed, proj  # noqa: F401

pytestmark = pytest.mark.usefixtures("no_kb_slots")

LIGHT_OK = ("# 评审意见\n- 交付物：D4 ｜ 评审结论：通过\n- 统计：阻断 0 项，重要 0 项，建议 1 项\n\n"
            "| # | 位置 | 维度 | 严重度 | 问题 | 修改建议 |\n|---|---|---|---|---|---|\n"
            "| 1 | 第 2 章 | 覆盖不足 | 建议 | 可补一句范围说明 | 补充 |\n")
LIGHT_FAIL = ("# 评审意见\n- 交付物：D4 ｜ 评审结论：修改后通过\n- 统计：阻断 0 项，重要 1 项，建议 0 项\n\n"
              "| # | 位置 | 维度 | 严重度 | 问题 | 修改建议 |\n|---|---|---|---|---|---|\n"
              "| 1 | 第 1 章 | 口径冲突 | 重要 | 人数与确认卡不一致 | 按确认卡改 |\n")
CHALLENGES = ("\n## 挑战清单\n| 挑战者角色 | 可能的问题 | 当前稿件能否应对 | 建议补充 |\n|---|---|---|---|\n"
              "| 审计 | 夜间值守差距的证据是什么？ | 部分 | 补值班记录 |\n"
              "| 高管（CIO） | 投入多少能补上夜间值守？ | 不能 | 补投入测算 |\n")


def _level(monkeypatch, level: str, code: str = "D4") -> None:
    real = configs.snapshot

    def snap(db, project):
        s = dict(real(db, project))
        s["deliverables"] = [dict(d, review_profile=level) if d["code"] == code else d for d in s["deliverables"]]
        return s
    monkeypatch.setattr(quality.configs, "snapshot", snap)


def _task(req: dict) -> str:
    """发给评审 Agent 的任务消息（system 里的 md 本就写了各级说明，不算）。"""
    return req["messages"][-1]["content"]


def _last_audit(code: str) -> dict:
    with SessionLocal() as db:
        log = db.scalars(select(AuditLog).where(AuditLog.project_code == code, AuditLog.action == "quality.review")
                         .order_by(AuditLog.id)).all()[-1]
        return json.loads(log.detail)


# ---- 四级各自的检查项 ----

def test_four_levels_and_their_checks():
    assert review_issues.LEVELS == {"sign": "签", "review": "审", "glance": "看", "exempt": "免"}
    sign = review_issues.checks("sign")
    assert len(review_issues.DIMENSIONS) == 9 and set(review_issues.DIMENSIONS) <= set(sign) and "挑战清单" in sign
    assert review_issues.checks("review") == ("资质边界用语", "机密级", "口径冲突", "覆盖不足")
    assert review_issues.PROGRAM_CHECKS == ("资质边界用语", "机密级")      # 由程序判（quality 硬规则、guard）
    assert review_issues.checks("glance") == review_issues.checks("exempt") == ()
    assert review_issues.level_of("full") == "sign" and review_issues.level_of("light") == "review"
    assert review_issues.level_of("glance") == "glance" and review_issues.level_of("bogus") == "sign"
    for v in ("full", "light", "sign", "review", "glance", "exempt"):
        assert config.parse_review_profile(v) == (v, "")
    assert config.parse_review_profile("strict")[1]


def test_sign_level_full_dimensions_and_challenge_list(team, model, monkeypatch):  # noqa: F811
    code, member, *_ = team
    _draft(member, code)
    rv = _review(member, code)
    sent = _task(model.requests[-1])
    assert "签级" in sent and "“## 挑战清单”" in sent and "只查口径冲突" not in sent
    assert rv["status"] == "done" and _last_audit(code)["level"] == "sign"


def test_review_level_only_four_checks_no_challenge(team, model, monkeypatch):  # noqa: F811
    code, member, *_ = team
    _level(monkeypatch, "review")
    model.reply = LIGHT_OK
    _draft(member, code)
    rv = _review(member, code)
    assert len(model.requests) == 1
    sent = _task(model.requests[-1])
    assert "审级" in sent and "口径冲突" in sent and "覆盖不足" in sent
    assert "不出挑战清单" in sent and "签级" not in sent
    assert rv["conclusion"] == "pass"
    a = _last_audit(code)
    assert a["level"] == "review" and not a["escalated"]


def test_review_level_self_check_fail_escalates_to_sign(team, model, monkeypatch):  # noqa: F811
    code, member, *_ = team
    _level(monkeypatch, "light")                         # 旧名 light 即审级
    replies = iter([LIGHT_FAIL, LIGHT_OK + CHALLENGES])
    real = model.handler

    def handler(request):
        model.reply = next(replies)
        return real(request)
    gateway.set_transport(httpx.MockTransport(handler))
    _draft(member, code)
    rv = _review(member, code)
    assert len(model.requests) == 2
    assert "审级" in _task(model.requests[0])
    assert "签级" in _task(model.requests[1])
    assert "已升签级" in rv["report"]
    a = _last_audit(code)
    assert a["level"] == "sign" and a["escalated"]
    assert (a["prompt_tokens"], a["completion_tokens"]) == (200, 100)   # 两次调用都计
    assert len(quality.challenges(rv["report"])) == 2


def test_review_level_program_check_fail_escalates(team, model, monkeypatch):  # noqa: F811
    code, member, *_ = team
    _level(monkeypatch, "review")
    model.reply = REVIEW_WITH_CHALLENGES
    _draft(member, code, bodies=(BODY1 + "整改后可通过等保三级测评。", BODY2))
    _review(member, code)
    assert "签级" in _task(model.requests[-1]) and len(model.requests) == 1
    a = _last_audit(code)
    assert a["level"] == "sign" and a["escalated"]
    assert (a["prompt_tokens"], a["completion_tokens"]) == (100, 50)    # 只调一次，不重复计


REVIEW_WITH_CHALLENGES = LIGHT_OK + CHALLENGES


@pytest.mark.parametrize("level", ["glance", "exempt"])
def test_glance_exempt_not_reviewed_and_gate_skips_review(team, model, monkeypatch, level):  # noqa: F811
    code, member, *_ = team
    _level(monkeypatch, level)
    _draft(member, code)
    r = member.post(f"/api/projects/{code}/deliverables/D4/reviews")
    assert r.status_code == 409 and "不评审" in r.json()["detail"]
    assert model.requests == []
    with SessionLocal() as db:
        d = db.scalar(select(Deliverable).join(Project).where(Project.code == code, Deliverable.code == "D4"))
        assert not any("质量评审" in x for x in quality.gate(db, d).reasons)


# ---- 挑战清单解析 ----

def test_challenges_parsed_from_report_only_challenge_table():
    report = LIGHT_OK + CHALLENGES
    got = quality.challenges(report)
    assert got == [{"role": "审计", "question": "夜间值守差距的证据是什么？", "coverage": "部分", "supplement": "补值班记录"},
                   {"role": "高管（CIO）", "question": "投入多少能补上夜间值守？", "coverage": "不能",
                    "supplement": "补投入测算"}]
    assert quality.challenges(LIGHT_OK) == []
    old = "## 客户可能的挑战（预判 TOP 5）" + CHALLENGES.split("## 挑战清单", 1)[1]
    assert len(quality.challenges(old)) == 2               # 旧评审意见的标题也认


# ---- 预判问答：以挑战清单为输入，只出一份 ----

def _done_review(code: str, dcode: str, report: str) -> None:
    with SessionLocal() as db:
        d = db.scalar(select(Deliverable).join(Project).where(Project.code == code, Deliverable.code == dcode))
        db.add(QualityReview(project_id=d.project_id, deliverable_id=d.id, revision=d.revision, versions={},
                             status="done", conclusion="pass", report=report, created_by="t"))
        db.commit()


def test_slides_qa_takes_challenge_list(proj, monkeypatch):  # noqa: F811
    code, c = proj
    _seed(code)
    _done_review(code, "D4", LIGHT_OK + CHALLENGES)
    seen: list = []
    out = {"qa": [{"q": "夜间值守差距的证据是什么？", "a": "见 [F-01]。"}, {"q": "投入多少？", "a": "按路线图分期。"},
                  {"q": "多出来的第三条", "a": "不该出"}]}
    monkeypatch.setattr(sq.call, "call", _fake(out, seen))
    r = c.post(f"/api/projects/{code}/slides-qa/draft", json={"stage": "midterm"})
    assert r.status_code == 200, r.text
    msg = seen[0][1]
    assert "挑战清单" in msg and "夜间值守差距的证据是什么？" in msg and "补投入测算" in msg
    assert "挑战清单" in seen[0][2]
    d = r.json()
    assert d["challenges"] == 2 and len(d["qa"]) == 2          # 一条挑战一条问答，不另出一套


def test_slides_qa_without_challenge_list_409(proj, monkeypatch):  # noqa: F811
    code, c = proj
    _seed(code)
    _done_review(code, "D4", LIGHT_OK)                      # 评审意见里没有挑战清单
    monkeypatch.setattr(sq.call, "call", _fake({"qa": []}))
    r = c.post(f"/api/projects/{code}/slides-qa/draft", json={"stage": "midterm"})
    assert r.status_code == 409 and "挑战清单" in r.json()["detail"]
