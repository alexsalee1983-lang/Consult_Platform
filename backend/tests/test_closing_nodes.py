"""六期 A169：收尾阶段重排 验收 → 复盘 → 归档 → 处置。节点状态后端统一推导（deletion.closing_nodes），
驾驶舱（deletions/closing）与工序树（panorama.closing）同源；处置节点按保留期倒计时。"""
import secrets

from sqlalchemy import select

from app.core import clock
from app.cli import main as cli_main
from app.core.db import SessionLocal
from app.core.permissions import CONSULTANT
from app.main import app
from app.models import Project
from app.project import deletion, disposal, retention

from .conftest import create_user, logged_in_client
from .test_deletion_closing import sign_all


def _project(manager: str) -> str:
    code = f"QN-{secrets.token_hex(3).upper()}"
    assert cli_main(["create-project", "--code", code, "--tier", "standard", "--manager", manager]) == 0
    return code


def _set(code: str, **kw) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        for k, v in kw.items():
            setattr(p, k, v)
        db.commit()


def test_closing_nodes_order_countdown_and_same_source(monkeypatch):
    archived = {"v": False}
    real_gate = disposal.gate
    monkeypatch.setattr(disposal, "gate", lambda db, p: {**real_gate(db, p), "done": 2 if archived["v"] else 0})
    pm = create_user((CONSULTANT,))
    code = _project(pm[0])
    c = logged_in_client(app, pm)
    try:
        url = f"/api/projects/{code}/deletions/closing"
        st = c.get(url).json()
        nodes = st["nodes"]
        assert [n["name"] for n in nodes] == ["验收", "复盘", "归档", "处置"]          # 负责人 12-08 定顺序
        assert [n["state"] for n in nodes] == ["cur", "todo", "todo", "todo"]
        assert nodes[3]["due_on"] is None and nodes[3]["days_left"] is None
        assert all("⑲" not in n["name"] and "D" not in n["name"] for n in nodes)    # 顾问界面不显示节点编号

        # 验收先于复盘：未复盘也能登记验收（取代四期 A38“复盘后才能结项”）
        today = clock.today()
        r = c.post(f"/api/projects/{code}/acceptance", json={"accepted_on": today.isoformat()})
        assert r.status_code == 200, r.text
        nodes = c.get(url).json()["nodes"]
        assert [n["state"] for n in nodes] == ["ok", "cur", "todo", "todo"]
        with SessionLocal() as db:
            p = db.scalar(select(Project).where(Project.code == code))
            due, left = p.deletion_due_on, retention.status(p).days_left
        assert nodes[3]["due_on"] == due.isoformat() and nodes[3]["days_left"] == left > 0   # 倒计时与保留期一致

        _set(code, retro_state="skipped")
        assert [n["state"] for n in c.get(url).json()["nodes"]] == ["ok", "ok", "cur", "todo"]
        archived["v"] = True
        sign_all(code)
        st = c.get(url).json()
        assert [n["state"] for n in st["nodes"]] == ["ok", "ok", "ok", "cur"] and st["ready"] is True

        # 工序树（全景）与驾驶舱同源
        pano = c.get(f"/api/projects/{code}/panorama").json()
        assert pano["closing"] == st["nodes"]
    finally:
        c.__exit__(None, None, None)


def test_later_step_done_out_of_order_does_not_jump_current():
    """复盘先做了（旧流程遗留）：复盘显示已完成，当前节点仍是验收。"""
    p = Project(code="X", service="", industry="", tier="standard", retro_state="submitted")
    nodes = deletion.closing_nodes_from((False, True, False, False), p)
    assert [n["state"] for n in nodes] == ["cur", "ok", "todo", "todo"]
