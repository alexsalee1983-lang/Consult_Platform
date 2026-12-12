"""#1245：压测脚本账号与角色（不跑压测，只测脚本里的登录复用、角色核对、拒绝单独计数）。

locust 不在后端依赖里，这里用桩模块导入 loadtest/locustfile.py。
"""
import importlib.util
import pathlib
import sys
import types

import pytest

LOCUSTFILE = pathlib.Path(__file__).resolve().parents[2] / "loadtest" / "locustfile.py"


class _StopUser(Exception):
    pass


def _stub_locust() -> dict:
    class _Hook:
        def add_listener(self, fn):
            return fn

    class HttpUser:
        abstract = True
        tasks: list = []

    loc = types.ModuleType("locust")
    loc.HttpUser = HttpUser
    loc.between = lambda a, b: None
    loc.task = lambda w: (lambda f: f)
    loc.events = types.SimpleNamespace(quitting=_Hook(), request=_Hook())
    exc = types.ModuleType("locust.exception")
    exc.StopUser = _StopUser
    return {"locust": loc, "locust.exception": exc}


@pytest.fixture
def lf(monkeypatch, tmp_path):
    for name, mod in _stub_locust().items():
        monkeypatch.setitem(sys.modules, name, mod)
    monkeypatch.setenv("LOADTEST_ACCOUNTS", str(tmp_path / "none.json"))
    monkeypatch.setenv("LOGIN_GAP_S", "0")
    spec = importlib.util.spec_from_file_location("locustfile_under_test", LOCUSTFILE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Resp:
    def __init__(self, code: int, body: dict):
        self.status_code = code
        self._body = body

    def json(self) -> dict:
        return self._body


class _Client:
    def __init__(self, login_code: int = 200, roles: tuple[str, ...] = ("consultant",)):
        self.cookies: dict = {}
        self.posts = 0
        self.login_code = login_code
        self.roles = list(roles)

    def post(self, path, **_kw):
        self.posts += 1
        if self.login_code == 200:
            self.cookies["cp_session"] = "s1"
        return _Resp(self.login_code, {"csrf_token": "c1"})

    def get(self, path, **_kw):
        return _Resp(200, {"roles": self.roles})


ACC = {"username": "lt-01", "password": "x", "totp_secret": "JBSWY3DPEHPK3PXP"}


def test_same_account_logs_in_once_and_shares_session(lf):
    first, second, third = _Client(), _Client(), _Client()
    assert lf._session(first, ACC) is not None
    s2 = lf._session(second, ACC)
    lf._session(third, ACC)
    assert first.posts == 1 and second.posts == 0 and third.posts == 0   # 同一动态码步不重复登录
    assert second.cookies == {"cp_session": "s1"} and s2[0] == "c1"


def test_failed_login_not_retried(lf):
    bad, again = _Client(login_code=401), _Client(login_code=401)
    assert lf._session(bad, ACC) is None
    assert lf._session(again, ACC) is None
    assert again.posts == 0   # 失败不反复重试，免得累加失败次数锁号


def test_role_check(lf):
    assert lf._role_ok("OWNER", ["project_lead"])
    assert lf._role_ok("SYSADMIN", ["sys_admin"])
    assert lf._role_ok("EXPERT", ["knowledge_expert"])
    assert not lf._role_ok("SYSADMIN", ["consultant"])
    assert not lf._role_ok("OWNER", ["consultant"])


def test_denied_counted_separately(lf):
    lf._on_request(name="admin.users", response=_Resp(403, {}), exception=RuntimeError("403"))
    lf._on_request(name="auth.login", response=_Resp(429, {}), exception=RuntimeError("429"))
    lf._on_request(name="projects.list", response=_Resp(500, {}), exception=RuntimeError("500"))
    lf._on_request(name="runs.start", response=_Resp(409, {}), exception=None)   # 业务上正常
    assert dict(lf.DENIED) == {("admin.users", 403): 1, ("auth.login", 429): 1}
