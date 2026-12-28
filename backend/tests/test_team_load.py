"""六期 #1152 D36：团队负载（我的项目页底部面板，只给咨询业务负责人）。

按平台内记录估算：每人参与的进行中项目数（已验收、已终止、已删除不算）+ 本周人工审阅知识条目数（Agent、平台不算）。
不返回项目内容、知识正文、审阅意见。
"""
import json
import secrets
from datetime import timedelta

from app.core import clock
from app.core.db import SessionLocal, utcnow
from app.main import app
from app.models import KbItem, KbReview, KbVersion, Project

from .conftest import create_user, logged_in_client


def _project(**kw) -> str:
    code = f"TL-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        db.add(Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard", **kw))
        db.commit()
    return code


def _reviews(reviewer: str, n: int, days_ago: int = 0, role: str = "content") -> None:
    with SessionLocal() as db:
        for _ in range(n):
            item = KbItem(doc_id=f"KB-TL{secrets.token_hex(4)}", layer="L2", domain="OPS", product="SOC",
                          doc_type="MTD", stage="通用")
            db.add(item)
            db.flush()
            v = KbVersion(item_id=item.id, version=1, status="in_review", title="虚拟方法", body="不应出现在负载里",
                          source_type="expert", created_by="importer", submitted_by="importer")
            db.add(v)
            db.flush()
            db.add(KbReview(version_id=v.id, reviewer=reviewer, review_role=role, decision="approve",
                            comment="审阅意见不应出现", created_at=utcnow() - timedelta(days=days_ago)))
        db.commit()


def _row(rows: list[dict], name: str) -> dict | None:
    return next((r for r in rows if r["name"] == name), None)


def test_lead_sees_team_load_estimated_from_platform_records():
    a, b, c, d = (_project() for _ in range(4))
    done = _project(accepted_on=clock.today())                    # 已验收不算进行中
    stopped = _project(terminated_on=clock.today())               # 已终止不算
    busy = create_user(("consultant",), {a: "manager", b: "member", c: "member", d: "member", done: "member"})[0]
    light = create_user(("consultant",), {a: "member", stopped: "member"})[0]
    expert = create_user(("knowledge_expert",))[0]
    idle = create_user(("consultant",))[0]
    _reviews(expert, 5)
    _reviews(expert, 2, days_ago=10)                              # 上上周的不算
    _reviews(expert, 3, role="agent")                             # Agent 审核不算人工审阅
    lead = create_user(("consultant", "project_lead"))
    with logged_in_client(app, lead) as cl:
        r = cl.get("/api/portfolio/team-load")
        assert r.status_code == 200
        body = r.json()
        rows = body["rows"]
        assert body["normal"] == {"projects": 3, "reviews": 3}
        hb = _row(rows, busy)
        assert hb["projects"] == 4 and hb["managing"] == 1 and hb["reviews"] == 0 and hb["over"] is True and hb["pct"] == 100
        hl = _row(rows, light)
        assert hl["projects"] == 1 and hl["over"] is False and 0 < hl["pct"] < 100
        he = _row(rows, expert)
        assert he["reviews"] == 5 and he["projects"] == 0 and he["over"] is True
        assert _row(rows, idle) is None                              # 没有项目也没有审阅的不列
        text = json.dumps(body, ensure_ascii=False)
        assert "不应出现" not in text and a not in text           # 不带项目代号与正文、意见
        assert rows == sorted(rows, key=lambda x: (-x["pct"], x["name"]))   # 负载高的在前


def test_team_load_only_for_project_lead():
    for roles in (("consultant",), ("knowledge_expert",), ("sys_admin",), ("security_auditor",)):
        with logged_in_client(app, create_user(roles)) as cl:
            assert cl.get("/api/portfolio/team-load").status_code == 403
