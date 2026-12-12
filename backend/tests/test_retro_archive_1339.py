"""#1339（迁移 0096）：收尾 › 复盘三问与团队补充、后续机会、生成归档包（54-v4 f-retro、f-archive）。

虚拟客户数据；夹具复用 test_retro（项目经理 c、成员 m、对象存储桩 s3）。规则在 app/project/retro.py。
"""
from __future__ import annotations

import io
import json
import zipfile

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import AuditLog, FollowupOpportunity, Project, RetroAnswer
from app.project import deletion, retro
from app.services import jobs, storage

from .test_retro import _seed_signed_d4, _u, pm, s3  # noqa: F401  （夹具复用）

SECRET = "管理员口令 password=Abc12345!"


def _tasks(client, code: str) -> list[dict]:
    r = client.get("/api/my-tasks")
    assert r.status_code == 200, r.text
    return [t for t in r.json()["tasks"] if t["kind"] == "retro_team" and t["project_code"] == code]


def test_three_questions_prefill_and_manager_only(pm):  # noqa: F811
    code, c, m = pm
    r = m.get(_u(code, "answers"))
    assert r.status_code == 200, r.text
    b = r.json()
    assert [q["key"] for q in b["questions"]] == ["diff", "keep", "next"] and not b["started"]
    assert "周期实际" in b["prefill_diff"] and b["can_edit"] is False and b["can_supplement"] is True
    assert m.put(_u(code, "answers"), json={"keep": "x"}).status_code == 403          # 成员不能填三问
    r = c.put(_u(code, "answers"), json={"diff": "访谈回收慢了一周", "keep": "启动会逐项确认", "next": f"{code} 牵头部门分歧启动会就挑明"})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["started"] and b["can_edit"] and {q["key"]: q["text"] for q in b["questions"]}["keep"] == "启动会逐项确认"
    assert c.put(_u(code, "answers"), json={"keep": ""}).json()["questions"][1]["text"] == ""   # 空串清空
    assert c.put(_u(code, "answers"), json={"next": "x" * 501}).status_code == 422
    assert c.put(_u(code, "answers"), json={"next": SECRET}).status_code == 422
    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                 AuditLog.action == "project.retro_answers")).all()
        assert logs and all("访谈回收" not in (x.detail or "") and "Abc12345" not in (x.detail or "") for x in logs)


def test_team_card_until_member_supplements(pm):  # noqa: F811
    code, c, m = pm
    assert _tasks(m, code) == []                                         # 项目经理还没填三问：不打扰
    c.put(_u(code, "answers"), json={"diff": "访谈回收慢了一周"})
    cards = _tasks(m, code)
    assert len(cards) == 1 and cards[0]["link"] == f"/project/{code}/n5-close?tab=retro"
    assert _tasks(c, code) == []                                         # 项目经理自己不出卡
    assert c.put(_u(code, "team"), json={"text": "x"}).status_code == 409   # 项目经理填三问，不走团队补充
    r = m.put(_u(code, "team"), json={"text": "问卷回收要每天跟"})
    assert r.status_code == 200, r.text
    assert r.json()["mine"] == "问卷回收要每天跟" and r.json()["pending"] == []
    assert _tasks(m, code) == []
    team = c.get(_u(code, "answers")).json()["team"]
    assert [t["done"] for t in team] == [True]


def test_submit_carries_answers_deidentified(pm, s3):  # noqa: F811
    code, c, m = pm
    _seed_signed_d4(code)
    c.put(_u(code, "answers"), json={"next": f"{code} 差距等级口径放进启动会确认项"})
    m.put(_u(code, "team"), json={"text": "问卷回收要每天跟"})
    assert c.post(_u(code, "preview")).status_code == 200
    r = c.post(_u(code, "submit"), json={"items": []})                  # 只有三问也可提交
    assert r.status_code == 200, r.text
    data = next(v for v in s3.values()).decode("utf-8")
    assert "## 下次怎么做（会变成候选）" in data and "差距等级口径" in data and code not in data
    assert "## 团队补充" in data and "问卷回收要每天跟" in data
    assert c.put(_u(code, "answers"), json={"keep": "x"}).status_code == 409   # 提交后不再改
    assert m.put(_u(code, "team"), json={"text": "y"}).status_code == 409
    assert _tasks(m, code) == []


def _opp(code: str, tail: str = "") -> str:
    return f"/api/projects/{code}/closeout/opportunities{tail}"


def test_opportunities_manager_confirms_handover(pm):  # noqa: F811
    code, c, m = pm
    assert m.post(_opp(code), json={"name": "整改实施"}).status_code == 403
    assert c.post(_opp(code), json={"name": "", "scale": "x"}).status_code == 422
    assert c.post(_opp(code), json={"name": SECRET}).status_code == 422
    r = c.post(_opp(code), json={"name": "整改实施：路线图一期 6 项", "scale": "约 60 人日"})
    assert r.status_code == 201, r.text
    oid = r.json()["id"]
    assert r.json()["status"] == "draft"
    b = m.get(_opp(code)).json()
    assert b["can_edit"] is False and b["items"][0]["scale"] == "约 60 人日"
    assert m.post(_opp(code, f"/{oid}/handover")).status_code == 403
    r = c.post(_opp(code, f"/{oid}/handover"))
    assert r.status_code == 200 and r.json()["status"] == "handed" and r.json()["status_name"] == "已转商务"
    assert c.delete(_opp(code, f"/{oid}")).status_code == 409           # 已转商务不能删
    oid2 = c.post(_opp(code), json={"name": "年度复评"}).json()["id"]
    assert c.delete(_opp(code, f"/{oid2}")).status_code == 204
    assert c.post(_opp(code, "/999999/handover")).status_code == 404
    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                 AuditLog.action.like("project.opportunity%"))).all()
        assert len(logs) >= 4 and all("整改实施" not in (x.detail or "") for x in logs)


def _arc(code: str, tail: str = "") -> str:
    return f"/api/projects/{code}/closeout/archive{tail}"


def _work() -> None:
    with SessionLocal() as db:
        while jobs.run_once(db, "test-worker", kinds=[retro.JOB_ARCHIVE]):
            pass


def test_archive_package(pm, s3, monkeypatch):  # noqa: F811
    code, c, m = pm
    monkeypatch.setattr(storage, "get", lambda area, key: s3[(area, key)])
    monkeypatch.setattr(storage, "stat", lambda area, key: None)          # 没有客户 / 公司模板，用内置模板
    b = m.get(_arc(code)).json()
    assert b["contents"] == ["终版交付件", "签字页登记", "外发登记", "验收对照表"] and "Q9" in b["note"]
    assert c.post(_arc(code)).status_code == 409                         # 还没有已签署交付件
    _seed_signed_d4(code)
    assert m.post(_arc(code)).status_code == 403
    r = c.post(_arc(code))
    assert r.status_code == 202, r.text
    jid = r.json()["job_id"]
    assert c.get(_arc(code, f"/{jid}/download")).status_code == 409    # 还没生成好
    _work()
    assert c.get(_arc(code)).json()["items"][0]["status"] == "done"
    assert ("project", f"{code}/archive/归档包-{jid}.zip") in s3          # 在项目区前缀下，随项目删除
    assert m.get(_arc(code, f"/{jid}/download")).status_code == 403
    r = c.get(_arc(code, f"/{jid}/download"))
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    assert any(n.startswith("终版交付件/") and n.endswith(".docx") for n in names)
    assert {"签字页登记.csv", "外发登记.csv", "验收对照表.docx", "清单.txt"} <= set(names)
    listing = z.read("清单.txt").decode("utf-8")
    assert "终版交付件 1 份" in listing and "不含：访谈纪要" in listing
    with SessionLocal() as db:
        done = db.scalar(select(AuditLog).where(AuditLog.project_code == code, AuditLog.action == "closeout.archive",
                                                AuditLog.result == "done"))
        assert json.loads(done.detail)["deliverables"] == 1


def test_archive_needs_storage(pm, monkeypatch):  # noqa: F811
    code, c, _ = pm
    _seed_signed_d4(code)
    monkeypatch.setattr(storage, "enabled", lambda: False)
    assert c.post(_arc(code)).status_code == 503


def test_non_member_404_and_purge(pm):  # noqa: F811
    code, c, m = pm
    from .test_requirements_a73 import _clients
    _, outsider, _ = _clients()
    for path in (_u(code, "answers"), _opp(code), _arc(code)):
        assert outsider.get(path).status_code == 404
    c.put(_u(code, "answers"), json={"diff": "访谈回收慢了一周"})
    m.put(_u(code, "team"), json={"text": "问卷回收要每天跟"})
    c.post(_opp(code), json={"name": "年度复评"})
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        counts = deletion.purge(db, p)
        db.commit()
        assert counts["retro"] == 3
        assert db.scalar(select(RetroAnswer).where(RetroAnswer.project_id == p.id)) is None
        assert db.scalar(select(FollowupOpportunity).where(FollowupOpportunity.project_id == p.id)) is None
