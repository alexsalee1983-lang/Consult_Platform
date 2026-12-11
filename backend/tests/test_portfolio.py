"""项目总览（负责人 11-15 定方案 A）：咨询业务负责人不是成员也能看元数据，但仍进不了项目。"""
import json
import secrets

from app.core.db import SessionLocal
from app.main import app
from app.models import Deliverable, Project

from .conftest import create_user, logged_in_client

CONTENT_KEYS = {"title", "body", "content", "evidences", "confirmations", "conversations", "request_ref", "members"}


def _project() -> str:
    code = f"PF-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard")
        p.deliverables = [Deliverable(code="D1", title="启动包（不应出现在总览）", status="signed"),
                          Deliverable(code="D4", title="现状评估报告", status="drafting")]
        db.add(p)
        db.commit()
    return code


def test_lead_sees_metadata_of_all_projects_but_not_content():
    code = _project()
    mgr = create_user(("consultant",), {code: "manager"})
    lead = create_user(("consultant", "project_lead", "knowledge_expert", "knowledge_admin"), {})
    with logged_in_client(app, lead) as c:
        r = c.get("/api/portfolio")
        assert r.status_code == 200
        item = next(i for i in r.json() if i["code"] == code)
        assert item["deliverables"] == {"signed": 1, "drafting": 1} and item["member_count"] == 1
        assert item["managers"] and item["is_member"] is False and item["retention_state"] == "active"
        assert not CONTENT_KEYS & set(item) and "不应出现在总览" not in json.dumps(r.json(), ensure_ascii=False)
        assert c.get(f"/api/projects/{code}").status_code == 404          # 不是成员仍然进不去
        assert c.get(f"/api/projects/{code}/evidences").status_code == 404
    with logged_in_client(app, mgr) as c:
        assert c.get("/api/portfolio").status_code == 403                  # 项目经理不是负责人


def test_portfolio_card_has_radar_gate_progress_expert_and_kb_line_without_content():
    """单 1250（54-v4 PORT）：每项目一张卡——五维雷达、下一关口、专家队列、进度%；下方知识可写情况每项目一行。只给计数和灯。"""
    code = _project()
    with SessionLocal() as db:
        p = db.query(Project).filter_by(code=code).one()
        p.deliverables.append(Deliverable(code="D5", title="差距分析（不应出现在总览）", status="review"))
        db.commit()
    lead = create_user(("consultant", "project_lead"), {})
    with logged_in_client(app, lead) as c:
        r = c.get("/api/portfolio")
        assert r.status_code == 200
        item = next(i for i in r.json() if i["code"] == code)
        assert [x["axis"] for x in item["radar"]] == ["进度", "范围", "证据", "客户", "投入"]
        assert all(x["light"] in {"ok", "y", "r", "g"} and 0 < x["score"] <= 100 and set(x) == {"axis", "light", "score"}
                   for x in item["radar"])
        assert 0 <= item["progress"] <= 100 and isinstance(item["next_gate"], str)
        assert item["expert_queue"] == 0                        # 标准档不走专家审阅
        kb = item["kb"]
        assert {"defined", "chapters", "knowledge_blocked", "rate", "product", "client_missing"} <= set(kb)
        assert "blocked_chapters" not in kb                     # 总览只给计数，不给章名
        assert "不应出现在总览" not in json.dumps(r.json(), ensure_ascii=False)
