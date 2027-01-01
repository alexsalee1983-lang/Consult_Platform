import os
import secrets
import sys
import time
from pathlib import Path

import pyotp
import pytest

# 测试环境隔离：容器或测试机 .env 的配置不漏进测试——先清掉所有对应 Settings 字段的环境变量、不读 .env 文件，
# 下面再只设测试需要的值（tests/test_env_isolation.py）
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.core.config import Settings  # noqa: E402
from tests.dblock import BUSY_HINT, hold_file_lock, hold_pg_lock  # noqa: E402
from tests.envguard import clean_settings_env  # noqa: E402

Settings.model_config["env_file"] = None
clean_settings_env(os.environ)

# 数据库：设了 TEST_DATABASE_URL（CI 用平台数据库镜像，含 pgvector + zhparser）就用 PostgreSQL，
# 每次运行前清空 public 模式；否则用本地 SQLite 文件快速跑（中文全文检索等 PostgreSQL 专属测试会跳过）。
# 会话用内存，不依赖 Redis；不配置模型地址，走演示回复。
# 清库前先拿测试库独占锁（issue #382）：同一库同时跑两份 pytest 会互相清库，拿不到锁就直接退出。
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")
_db_lock = (hold_pg_lock(TEST_DATABASE_URL) if TEST_DATABASE_URL
            else hold_file_lock(Path(__file__).parent / "test.db.lock"))
if _db_lock is None:
    pytest.exit(BUSY_HINT.format(where=TEST_DATABASE_URL.rsplit("/", 1)[-1] if TEST_DATABASE_URL
                                 else "backend/tests/test.db"), returncode=4)
if TEST_DATABASE_URL:
    from sqlalchemy import create_engine, text

    _eng = create_engine(TEST_DATABASE_URL)
    with _eng.begin() as _conn:
        _conn.execute(text("DROP SCHEMA public CASCADE"))
        _conn.execute(text("CREATE SCHEMA public"))
    _eng.dispose()
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL
else:
    _db_file = Path(__file__).parent / "test.db"
    if _db_file.exists():
        _db_file.unlink()
    os.environ["DATABASE_URL"] = f"sqlite:///{_db_file}"
# 知识区分库（M5 ③）：设了 TEST_KB_DATABASE_URL（CI 用同一 PostgreSQL 里的第二个库）或 TEST_KB_SPLIT=1（第二个 SQLite 文件）
# 就把知识区表放到单独的库里跑全部测试；都不设则同库
TEST_KB_DATABASE_URL = os.environ.get("TEST_KB_DATABASE_URL", "")
_kb_db_lock = None
if TEST_KB_DATABASE_URL and TEST_KB_DATABASE_URL != TEST_DATABASE_URL:
    _kb_db_lock = hold_pg_lock(TEST_KB_DATABASE_URL)
    if _kb_db_lock is None:
        pytest.exit(BUSY_HINT.format(where=TEST_KB_DATABASE_URL.rsplit("/", 1)[-1]), returncode=4)
if TEST_KB_DATABASE_URL:
    from sqlalchemy import create_engine, text

    _eng = create_engine(TEST_KB_DATABASE_URL)
    with _eng.begin() as _conn:
        _conn.execute(text("DROP SCHEMA public CASCADE"))
        _conn.execute(text("CREATE SCHEMA public"))
    _eng.dispose()
    os.environ["KB_DATABASE_URL"] = TEST_KB_DATABASE_URL
elif os.environ.get("TEST_KB_SPLIT") == "1":
    _kb_file = Path(__file__).parent / "test_kb.db"
    if _kb_file.exists():
        _kb_file.unlink()
    os.environ["KB_DATABASE_URL"] = f"sqlite:///{_kb_file}"
else:
    os.environ["KB_DATABASE_URL"] = ""
os.environ["APP_ENV"] = "test"
os.environ["KB_OCR_ENABLED"] = "false"   # 四期 A50：默认不识别，扫描件用例结果不随本机有没有装 tesseract 变；识别用例自己打开
# Agent md 一律读本仓库 agents/：测试机容器里的 /srv/agents 是部署挂载的副本，版本可能不同（test_env_isolation.py）
os.environ["AGENTS_DIR"] = str(Path(__file__).resolve().parents[2] / "agents")
os.environ["LLM_TOOL_CALLING"] = "false"   # 对话工具调用（A7）默认关，test_chat_tools.py 里打开
os.environ["AUTO_FLOW"] = "false"   # 交付流程自动推进（C5）默认关，test_autoflow.py 里按需打开
os.environ["TASKS_READ_STALE"] = "false"   # #1998：已有用例写完即读要见新卡；先给旧数据的读路径在 test_my_tasks_speed_1998.py 打开
os.environ["TASKS_SUMMARY_CACHE_SECONDS"] = "0"   # 同上：排序结果缓存只在该文件打开
os.environ["KB_CITATION_GATE"] = "false"   # 二期 B8：已有测试的示范解读没有依据原文；test_kb_citations 单独打开
os.environ["KB_CANDIDATE_SHADOW"] = "false"   # 三期 B24①：已有测试按自动发布直接 published（即开关关闭等价现状）；test_kb_candidate 单独打开
os.environ["LLM_BASE_URL"] = ""
os.environ["REDIS_URL"] = "redis://127.0.0.1:1/0"
# 对象存储：设了 TEST_S3_ENDPOINT（CI 用平台 MinIO 镜像）就连真实存储，否则不启用（相关测试跳过）
os.environ["MINIO_ENDPOINT"] = os.environ.get("TEST_S3_ENDPOINT", "")
os.environ["MINIO_ACCESS_KEY"] = os.environ.get("TEST_S3_ACCESS_KEY", "")
os.environ["MINIO_SECRET_KEY"] = os.environ.get("TEST_S3_SECRET_KEY", "")
os.environ["SESSION_BACKEND"] = "memory"
os.environ["COOKIE_SECURE"] = "false"  # TestClient 走 http://testserver
# TOTP 密钥加密存储（core/secretbox.py）：每次随机生成，测试走加密路径
os.environ["TOTP_KEYS"] = "t1:" + __import__("base64").b64encode(secrets.token_bytes(32)).decode()

# 测试账号每次随机生成，代码里没有固定口令
TEST_USER = "tester"
TEST_PASSWORD = "Aa1!" + secrets.token_urlsafe(16)
TEST_TOTP_SECRET = pyotp.random_base32()
os.environ["TEST_ACCOUNT_USERNAME"] = TEST_USER
os.environ["TEST_ACCOUNT_PASSWORD"] = TEST_PASSWORD
os.environ["TEST_ACCOUNT_TOTP_SECRET"] = TEST_TOTP_SECRET
for k in ("BOOTSTRAP_ADMIN_USERNAME", "BOOTSTRAP_ADMIN_PASSWORD", "BOOTSTRAP_ADMIN_TOTP_SECRET"):
    os.environ.pop(k, None)


on_s3 = pytest.mark.skipif(not os.environ.get("TEST_S3_ENDPOINT"), reason="需要对象存储（设置 TEST_S3_ENDPOINT）")
on_postgres = pytest.mark.skipif(not TEST_DATABASE_URL, reason="需要 PostgreSQL（设置 TEST_DATABASE_URL）")


def totp_code(secret: str, step_offset: int = 0) -> str:
    """step_offset=1 取下一个 30 秒时间步的动态码，用于同一用户在一个测试里第二次登录（防重放会拒绝同一步）。"""
    return pyotp.TOTP(secret).at(time.time() + 30 * step_offset)


_USED_STEP: dict[str, int] = {}  # 密钥 → 已登录成功用过的最大时间步（服务端防重放拒绝 ≤ 它的步，#505）


def _fresh_step(secret: str) -> int:
    """取一个服务端还没用过的时间步：当前步已用就取下一步（服务端接受 ±1 步），下一步也用了就等到下一个 30 秒。"""
    while True:
        cur = int(time.time() // 30)
        step = max(cur, _USED_STEP.get(secret, -1) + 1)
        if step <= cur + 1:
            return step
        time.sleep(30 - time.time() % 30 + 0.05)


def login(client, username: str = TEST_USER, password: str = TEST_PASSWORD, secret: str = TEST_TOTP_SECRET,
          step_offset: int | None = None):
    """step_offset 不传时自动避开同一密钥已用过的时间步；显式传入则照用（测重放的用例需要）。"""
    step = _fresh_step(secret) if step_offset is None else int(time.time() // 30) + step_offset
    r = client.post("/api/auth/login", json={"username": username, "password": password,
                                             "totp": pyotp.TOTP(secret).at(step * 30)})
    if r.status_code == 200:
        _USED_STEP[secret] = max(step, _USED_STEP.get(secret, -1))
    return r


@pytest.fixture(scope="session", autouse=True)
def _app_started():
    """先完整启动一次应用（迁移、测试账号、演示数据），单独运行某个测试文件时也有完整的库。"""
    from fastapi.testclient import TestClient

    from app.main import app
    from app.api import health as health_api
    from app.products import config as product_config

    product_config.STAMP_TTL = 0   # 测试里会改配置文件后立即读，关掉指纹限频；限频本身由 test_perf_dedupe 单测
    health_api.HEALTH_TTL = 0      # 同上：各测试改探测状态后立即查 /api/health
    from app.services import indicators_snapshot
    indicators_snapshot.SNAPSHOT_TTL = 0   # #2396：各测试改数据或打桩后立即查看板；快照本身由 test_indicators_snapshot 单测
    with TestClient(app):
        pass
    if os.environ.get("TEST_DB_RESET", "1") != "0":
        from app.core.db import KB_SPLIT, engine, kb_engine
        from tests.dbreset import snapshot

        _DB_BASELINE.extend(snapshot(e) for e in ((engine, kb_engine) if KB_SPLIT else (engine,)))


_DB_BASELINE: list = []   # #2352：应用启动后的库基线（tests/dbreset.py）


@pytest.fixture(scope="module", autouse=True)
def _db_per_file(_app_started):
    """#2352：每个测试文件开始前把测试库复位到启动基线，结果与分片方式、前序文件无关。"""
    if not _DB_BASELINE:
        return
    for snap in _DB_BASELINE:
        snap.restore()
    # 进程内镜像库内状态的缓存一并清掉（复位后库里没有了、编号会重用）
    from app.project import notifications
    from app.services import agent_md, runtime_config

    agent_md._seen.clear()
    notifications._mem.clear()
    from app.services import indicators_snapshot
    indicators_snapshot.clear()
    runtime_config.reset_process_state()


def create_user(roles=(), projects=None, username: str | None = None):
    """在库里直接建一个用户，返回 (用户名, 口令, TOTP 密钥)。

    roles：系统角色代码；projects：{项目代号: "manager" / "member"}。
    """
    from sqlalchemy import select

    from app.core.db import SessionLocal
    from app.core.permissions import set_roles
    from app.core.security import hash_password
    from app.models import Project, ProjectMember, User

    # 中间插字母：连续数字最多 8 位，不会被对外硬规则误判成手机号 / 银行卡号（#1226 CI 偶发）
    username = username or f"u_{secrets.token_hex(4)}x{secrets.token_hex(4)}"
    password = "Aa1!" + secrets.token_urlsafe(16)
    secret = pyotp.random_base32()
    with SessionLocal() as db:
        user = User(username=username, display_name=username, password_hash=hash_password(password),
                    totp_secret=secret)
        db.add(user)
        db.commit()
        if roles:
            set_roles(db, user, roles, granted_by="test")
        for code, role in (projects or {}).items():
            p = db.scalar(select(Project).where(Project.code == code))
            db.add(ProjectMember(project_id=p.id, user_id=user.id, project_role=role, added_by="test"))
        db.commit()
    return username, password, secret


@pytest.fixture()
def make_user():
    return create_user


def user_row(roles=(), projects=None):
    """建用户并返回库里的 User 行（A196：替代各测试文件自写的 _user）。"""
    from sqlalchemy import select

    from app.core.db import SessionLocal
    from app.models import User

    name = create_user(roles, projects)[0]
    with SessionLocal() as db:
        return db.scalar(select(User).where(User.username == name))


def logged_in_client(app, user):
    """登录后的 TestClient（已带 CSRF 头）。调用方负责 close。"""
    from fastapi.testclient import TestClient

    c = TestClient(app)
    c.__enter__()
    r = login(c, *user)
    assert r.status_code == 200, r.text
    c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    return c


def ask(client, project: str, message: str, agent: str = "consultant-lead"):
    """顾问提问只经 Agent 对话（/api/chat 已删除，决策记录 2026-11-16）：新建对话后发一条，返回流式响应。"""
    conv = client.post(f"/api/projects/{project}/conversations", json={"agent_code": agent})
    if conv.status_code != 201:
        return conv
    return client.post(f"/api/conversations/{conv.json()['id']}/messages", json={"message": message})


def sse(r) -> list[tuple[str, dict]]:
    import json
    return [(b.split("\n")[0][7:], json.loads(b.split("\n")[1][6:])) for b in r.text.strip().split("\n\n")]


def survey_pack(code: str) -> dict:
    """五期 A59：调研包只由平台在 D2 生成时内部生成（不再有对外生成接口），测试直接调服务层生成一包。"""
    from sqlalchemy import select

    from app.core.db import SessionLocal
    from app.models import Project, User
    from app.project import survey

    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        return survey.build_pack(db, User(username="platform"), p)


@pytest.fixture()
def no_kb_slots(monkeypatch):
    """#751：产品配置有了新格式槽位后，空知识库的项目会出“知识⛔不能写”可驳回阻断（A90）；
    只测签署 / 审阅链的模块用它把对账需求置空（需求未定义，不出知识可写问题），知识可写本身见 test_kb_writable。"""
    from app.project import kb_writable

    monkeypatch.setattr(kb_writable.reconcile, "demands", lambda: {})


@pytest.fixture()
def count_sql():
    """N+1 探测用（六期 #1110）：with count_sql() as stmts: ... 期间主库和知识库的所有 SQL 语句文本收进 stmts。"""
    from contextlib import contextmanager

    from sqlalchemy import event

    from app.core.db import SessionLocal
    from app.models import KbVersion

    @contextmanager
    def _count():
        stmts: list[str] = []

        def hook(conn, cursor, statement, *args) -> None:
            stmts.append(statement)

        with SessionLocal() as db:
            binds = {db.get_bind(), db.get_bind(KbVersion)}
        for b in binds:
            event.listen(b, "before_cursor_execute", hook)
        try:
            yield stmts
        finally:
            for b in binds:
                event.remove(b, "before_cursor_execute", hook)

    return _count


def pytest_collection_modifyitems(items):
    """全接口模糊测试会真改共享库（跳过复盘、删模板等），排到最后跑，免得污染其他测试（#1124 W-01 修好后它才真正跑遍接口）。"""
    items.sort(key=lambda i: "test_pentest_fuzz" in i.nodeid)


# #2186：官方来源白名单只读来源登记表的正式来源；测试库里没有登记，统一垫一份测试用正式来源（含库里实际登记的），
# 专测白名单口径的用例用 sources.official_whitelist(...) 或 monkeypatch 覆盖。
TEST_OFFICIAL_SOURCES = ("https://gov.cn/", "https://nist.gov/", "https://jdih.komdigi.go.id/", "https://gov.za/")


@pytest.fixture(autouse=True)
def _official_sources(monkeypatch):
    from app.kb import sources

    real = sources._registry_whitelist
    monkeypatch.setattr(sources, "_registry_whitelist", lambda: TEST_OFFICIAL_SOURCES + real())
    yield


@pytest.fixture(autouse=True)
def _gateway_rate_cool(monkeypatch):
    """#2517：429 冷却截止是进程级全局量，每个测试从“未冷却”开始，免得前一个测试的 429 让后面知识侧调用真等。"""
    from app.services import gateway

    monkeypatch.setattr(gateway, "_rate_until", 0.0)
