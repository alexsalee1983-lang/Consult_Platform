"""总成 6.8 A3、附录 F.6：补齐回通知——章节写正文时知识不能写 / 勉强，现在可写，
给文件负责人发一条通知（只进通知中心、不建卡），同项目每日合并一条；重写后消失。只用虚拟项目。"""

from app.core import clock
from app.main import app
from app.project import kb_writable

from .conftest import create_user, logged_in_client
from .test_deliverables import _base, _new_project
from .test_kb_writable import _result


def _writable() -> dict:
    return {**_result(), "chapter_list": [
        {"chapter": f"SOC.D4.ch{i}", "title": "", "status": "writable", "slots": []} for i in (1, 2, 3)]}


def test_kb_updated_note_only_in_notify_center(monkeypatch):
    state = {"now": _result()}
    monkeypatch.setattr(kb_writable, "_run", lambda db, p, eng=None: ("SOC", state["now"]))
    code = _new_project()
    owner = create_user(("consultant",), {code: "member"})
    other = create_user(("consultant",), {code: "member"})
    with logged_in_client(app, owner) as c, logged_in_client(app, other) as o:
        c.put(f"{_base(code)}/outline", json={"titles": ["现状", "差距", "建议"]})
        for i in (1, 2, 3):
            assert c.put(f"{_base(code)}/sections/{i}", json={"body": f"第 {i} 章。[推断]"}).status_code == 201
        assert not [x for x in c.get("/api/notifications").json()["items"] if x["kind"] == "kb_updated"]
        state["now"] = _writable()
        d = c.get("/api/notifications").json()
        notes = [x for x in d["items"] if x["kind"] == "kb_updated"]
        assert len(notes) == 1                                              # 同项目每日一条
        n = notes[0]
        assert n["key"] == f"kb_updated:{notes[0]['key'].split(':')[1]}:{clock.today():%Y%m%d}"
        assert n["project_code"] == code and "2 章" in n["title"] and n["link"] == f"/project/{code}/docs?d=D4"
        assert not n["read"] and d["unread"] >= 1
        # 只进通知中心，不建卡
        assert not [t for t in c.get("/api/my-tasks").json().get("tasks", []) if t.get("kind") == "kb_updated"]
        # 不是文件负责人的成员收不到
        assert not [x for x in o.get("/api/notifications").json()["items"] if x["kind"] == "kb_updated"]
        # 标已读后不再算未读
        assert c.post("/api/notifications/read", json={"keys": [n["key"]]}).status_code == 200
        assert next(x for x in c.get("/api/notifications").json()["items"] if x["kind"] == "kb_updated")["read"]
        # 两章都重写后消失
        for i in (1, 2):
            assert c.put(f"{_base(code)}/sections/{i}", json={"body": f"第 {i} 章，按新知识重写。[推断]"}).status_code == 201
        assert not [x for x in c.get("/api/notifications").json()["items"] if x["kind"] == "kb_updated"]

