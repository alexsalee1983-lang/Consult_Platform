"""六期 A247（总成 2.10）：“待你处理”卡片要显示截止日（逾期红字），我的任务接口每张卡带 due（ISO 日期，无则空）。"""
from datetime import date

from app.main import app
from app.project import my_tasks as mt

from .conftest import create_user, logged_in_client


def test_my_tasks_cards_carry_due_date(monkeypatch):
    real = mt.summary

    def fake(db, user):
        s = real(db, user)
        s["tasks"] = [mt.Task(kind="selfeval", ref_id=1, title="补自评", link="/project/BANK-A/n2-prep", project_code="BANK-A",
                              due=date(2026, 12, 20)),
                      mt.Task(kind="selfeval", ref_id=2, title="补自评 2", link="/project/BANK-A/n2-prep", project_code="BANK-A")]
        return s

    monkeypatch.setattr(mt, "summary", fake)
    u = create_user(("consultant",), {})
    with logged_in_client(app, u) as c:
        for q in ("", "?brief=true"):
            body = c.get(f"/api/my-tasks{q}").json()
            assert [t["due"] for t in body["tasks"]] == ["2026-12-20", ""]
