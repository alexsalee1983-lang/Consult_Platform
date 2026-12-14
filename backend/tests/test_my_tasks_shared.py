"""#950：“我的任务”给负责人算取舍卡要逐位知识专家收集一遍；与人无关的读取（槽位认可卡、待审版本等）
一次请求只做一次，不随专家人数成倍重读，也不每次重解析产品配置 yaml。"""
from app.kb import expert_signoff
from app.main import app
from app.products import config
from app.project import my_tasks as mt

from .conftest import create_user, logged_in_client


def test_shared_reads_once_per_request_regardless_of_expert_count(monkeypatch):
    for _ in range(3):
        create_user(("knowledge_expert",))
    lead = create_user(("project_lead", "knowledge_expert", "knowledge_admin"))
    calls = {"signoff": 0, "usage": 0, "load": 0}
    orig_signoff, orig_usage, orig_load = expert_signoff.tasks, mt._live_usage, config.load

    def count(name, fn):
        def wrapped(*a, **k):
            calls[name] += 1
            return fn(*a, **k)
        return wrapped
    monkeypatch.setattr(expert_signoff, "tasks", count("signoff", orig_signoff))
    monkeypatch.setattr(mt, "_live_usage", count("usage", orig_usage))
    monkeypatch.setattr(config, "load", count("load", orig_load))
    config.catalog()                                       # 先暖缓存：之后配置文件不变就不再解析
    calls["load"] = 0
    with logged_in_client(app, lead) as c:
        assert c.get("/api/my-tasks").status_code == 200
        assert calls == {"signoff": 1, "usage": 1, "load": 0}, calls
        assert c.get("/api/my-tasks").status_code == 200
    assert calls == {"signoff": 1, "usage": 1, "load": 0}, calls   # 六期 A195：第二次只读待办表，不再重算
    assert mt._SHARED.get() is None                        # 请求结束即丢弃，不跨请求缓存
