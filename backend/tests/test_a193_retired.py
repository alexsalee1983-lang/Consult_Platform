"""六期 A193：前端无调用的旧路由已删、站内链接不再用已下线旧地址（虚拟数据）。"""
import re
from pathlib import Path

from app.main import app

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project

APP = Path(__file__).resolve().parents[1] / "app"


def test_retired_routes_gone_for_members():
    code = _new_project()
    with logged_in_client(app, create_user(("consultant",), {code: "manager"})) as c:
        for path in ("decisions", "knowledge-updates"):
            assert c.get(f"/api/projects/{code}/{path}").status_code == 404, path


def test_backend_links_use_live_addresses():
    """待办、对话帮助生成的站内链接不再指向已下线的旧地址（前端兼容跳转已删）。

    /deletions、/portfolio 按 60-v10 左栏三项重新成为正式页（issue 2071），不再算旧地址。"""
    old = re.compile(r"""["'](/kb/review|/kb/bench|/kb/signoff|/chat/|/advisor)[?"'{]"""
                     r"""|\{base\}/(input|output|analysis|kickoff|requirements|pm|survey)\b|/deliverables/\{""")
    hits = []
    for f in APP.rglob("*.py"):
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("#", 1)[0]
            if old.search(code) and "/api/" not in code and "@router" not in code and "…/" not in code:
                hits.append(f"{f.relative_to(APP)}:{i}")
    assert hits == []
