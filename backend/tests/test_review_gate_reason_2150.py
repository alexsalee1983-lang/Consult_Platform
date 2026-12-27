"""issue 2150 B：签署前置里分清“评审在排队 / 在跑 / 上次失败”，不再一律写“还没有完成的质量评审”。

第 14 轮 e2e 里 D5～D8 点了“重新核对”后 180 秒门禁仍只报“还没有完成的质量评审”，看不出是评审任务排在别的后台任务后面、
还在跑，还是失败了。本机同一写法评审都能跑完（D7、D8 通过，D4、D6 是可驳回的知识阻断）。
- 排队中：写“质量评审排队中（前面还有 N 个后台任务）”，不出“重新核对”按钮（再发起是 409）；
- 失败：写“上次质量评审失败（原因类别），请重新评审”，“重新核对”按钮照出。
虚拟客户数据。
"""
import pytest

from app.project import quality
from app.services import jobs

from .test_quality import _draft, _url, model, team  # noqa: F401  fixture


def _reasons(c, code: str) -> list[str]:
    return c.get(_url(code, "signoff")).json()["reasons"]


def test_queued_review_reports_queue_position(team, model):  # noqa: F811
    code, member, *_ = team
    _draft(member, code)
    assert "还没有完成的质量评审" in _reasons(member, code)
    assert member.post(_url(code, "reviews")).status_code == 202
    rs = _reasons(member, code)
    assert "还没有完成的质量评审" not in rs
    assert any(r.startswith("质量评审排队中（前面还有") for r in rs), rs
    assert not any("重新评审" in r for r in rs)


def test_failed_review_says_failed_and_asks_rereview(team, model):  # noqa: F811
    code, member, *_ = team
    _draft(member, code)
    model.reply = "好的，我看过了。"
    rid = member.post(_url(code, "reviews")).json()["id"]
    ctx = jobs.JobContext(job_id=0, kind=quality.JOB_KIND, attempt=quality.MAX_ATTEMPTS, project_code=code,
                          created_by="")
    with pytest.raises(jobs.JobError):
        quality._review_job({"review_id": rid}, ctx)
    rs = _reasons(member, code)
    assert any(r.startswith("上次质量评审失败（") and r.endswith("请重新评审") for r in rs), rs
