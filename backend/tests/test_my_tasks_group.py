"""五期 A64③：我的任务“全组”——知识工作队列（同一批知识待办的全组表，含派给谁、等了几天），只给知识专家 / 管理员。"""
import secrets

from app.core.db import SessionLocal
from app.main import app
from app.models import KbGap

from .conftest import create_user, logged_in_client


def test_group_queue_lists_others_items_for_knowledge_roles():
    key = f"grp-{secrets.token_hex(4)}"
    with SessionLocal() as db:
        db.add(KbGap(gap_key=key, need="条目", status="open", route="extract", assignee="expert_x", remind_stage=1))
        db.commit()
    expert = logged_in_client(app, create_user(("knowledge_expert",)))
    r = expert.get("/api/my-tasks/group")
    assert r.status_code == 200
    rows = [x for x in r.json()["rows"] if x["kind"] == "kb_gap" and key in x["title"]]
    assert len(rows) == 1
    row = rows[0]
    assert row["assignee"] == "expert_x" and row["kind_name"] == "知识缺口" and row["overdue"] == "已提醒"
    assert set(r.json()["kinds"]) >= {"kb_gap"}
    consultant = logged_in_client(app, create_user(("consultant",)))
    assert consultant.get("/api/my-tasks/group").status_code == 403
