"""平台压测脚本（M5 ⑥）。只在测试机本地运行，只用虚拟项目和压测账号，不用于生产环境。

用法见 loadtest/README.md。同一账号全程只登录一次，其余虚拟用户复用这次会话（#1245：动态码防重放，
同一时间步重复登录会累加失败次数锁号；登录接口另有按来源 IP 的限流）。角色账号登录后先核对角色，不符就停掉该角色。
401/403/429 单独计数（账号或配置问题），不混进性能失败。按顾问的日常操作比例访问（决策记录 2026-11-13）：项目列表与详情、证据、交付件、知识检索、确认卡、
顾问对话（经网关走模型）、录入观察、上传资料、写章节（D2，每人一章）、导出 Word（D2）、发起交付链（同一项目同时
只能有一个运行，409 视为正常）。
结束时按阈值判定（docs/压测方案.md）：失败数为 0；普通接口 p95 < 1 秒；知识检索 p95 < 2 秒；
顾问对话 p95 < CHAT_P95_MS（模拟模型默认 5 秒，真实模型轮次按需放宽）。不满足时退出码 1。
"""
import base64
import hashlib
import hmac
from collections import Counter
import json
import os
import secrets
import string
import struct
import threading
import time

from locust import HttpUser, between, events, task
from locust.exception import StopUser


def _tag() -> str:
    """上传文本的唯一标记：只用字母。带长串数字会被机密级检测当成银行卡号拦截（#78 首轮测试）。"""
    return "".join(secrets.choice(string.ascii_lowercase) for _ in range(12))

ACCOUNTS = os.environ.get("LOADTEST_ACCOUNTS", os.path.join(os.path.dirname(__file__), "accounts.json"))
API_P95_MS = int(os.environ.get("API_P95_MS", "1000"))
SEARCH_P95_MS = int(os.environ.get("SEARCH_P95_MS", "2000"))
CHAT_P95_MS = int(os.environ.get("CHAT_P95_MS", "5000"))
LOGIN_GAP_S = float(os.environ.get("LOGIN_GAP_S", "0.5"))   # 两次登录之间错开，避开登录限流
AGENT = os.environ.get("LOADTEST_AGENT", "consultant-lead")

# 检索词和提问都是通用的安全管理用语，不含任何客户信息
QUERIES = ["值班", "特权账号", "日志留存", "备份恢复", "应急预案", "访问控制", "漏洞管理", "安全培训"]
QUESTIONS = ["夜间值守安排一般怎么做差距分析？", "特权账号复核周期的常见整改建议有哪些？",
             "日志留存不足六个月时，整改建议怎么写？", "备份恢复演练的记录要包含哪些要素？"]

# accounts.json 只含顾问压测账号；其余角色（知识专家、业务负责人、系统管理员）的账号只从环境变量取，代码里不放凭据
if os.path.exists(ACCOUNTS):
    with open(ACCOUNTS, encoding="utf-8") as f:
        _DATA = json.load(f)
else:
    _DATA = {"project": os.environ.get("LOADTEST_PROJECT", ""), "users": [{}]}
PROJECT = _DATA["project"]
_lock = threading.Lock()
_next = 0
_sessions: dict[str, tuple[dict, str, list[str]] | None] = {}   # 账号 -> (cookies, csrf, 角色)；None = 登录失败
DENIED: Counter = Counter()        # (接口统计名, 状态码) -> 次数：401/403/429
CONFIG_ERRORS: list[str] = []
ROLE_REQUIRED = {"OWNER": "project_lead", "SYSADMIN": "sys_admin", "EXPERT": "knowledge_expert"}


def totp(secret: str, at: float | None = None) -> str:
    s = secret.strip().upper()
    s += "=" * (-len(s) % 8)
    h = hmac.new(base64.b32decode(s), struct.pack(">Q", int(at or time.time()) // 30), hashlib.sha1).digest()
    o = h[-1] & 15
    return "%06d" % ((struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % 1_000_000)


def _session(client, acc: dict) -> tuple[str, list[str]] | None:
    """同一账号只登录一次：第一个虚拟用户登录并查角色，后来的复制会话 cookie。登录失败也记住，不再重试。"""
    name = acc["username"]
    with _lock:
        if name not in _sessions:
            r = client.post("/api/auth/login", name="auth.login",
                            json={"username": name, "password": acc["password"], "totp": totp(acc["totp_secret"])})
            if r.status_code != 200:
                _sessions[name] = None
                CONFIG_ERRORS.append(f"{name} 登录失败 HTTP {r.status_code}")
            else:
                me = client.get("/api/auth/me", name="auth.me")
                roles = me.json().get("roles", []) if me.status_code == 200 else []
                _sessions[name] = (dict(client.cookies), r.json().get("csrf_token", ""), roles)
            time.sleep(LOGIN_GAP_S)
        else:
            cached = _sessions[name]
            if cached is not None:
                client.cookies.update(cached[0])
        cached = _sessions[name]
    return None if cached is None else (cached[1], cached[2])


def _role_ok(role: str, roles: list[str]) -> bool:
    need = ROLE_REQUIRED.get(role)
    return need is None or need in roles


def _on_request(name: str = "", response=None, exception=None, **_kw) -> None:
    code = getattr(response, "status_code", None)
    if exception is not None and code in (401, 403, 429):
        DENIED[(name, code)] += 1


events.request.add_listener(_on_request)


class Consultant(HttpUser):
    wait_time = between(3, 10)   # 模拟人操作的间隔

    def on_start(self) -> None:
        global _next
        with _lock:
            acc = _DATA["users"][_next % len(_DATA["users"])]   # 账号不够时轮流，但同一账号只登录一次
            _next += 1
        self.username = acc["username"]
        self.manager = acc["username"] == _DATA["users"][0].get("username")   # 第一个压测账号是项目经理
        self.conv = 0
        self.n = 0
        self.seq = int(acc["username"].rsplit("-", 1)[1])   # lt-03 写 D2 第 3 章
        s = _session(self.client, acc)
        if s is None:
            raise StopUser()
        self.csrf = s[0]
        r = self.client.post(f"/api/projects/{PROJECT}/conversations", name="conversation.create",
                             json={"agent_code": AGENT}, headers=self._h())
        if r.status_code == 201:
            self.conv = r.json()["id"]

    def _h(self) -> dict:
        return {"X-CSRF-Token": self.csrf}

    @task(4)
    def projects(self) -> None:
        self.client.get("/api/projects", name="projects.list")

    @task(4)
    def project(self) -> None:
        self.client.get(f"/api/projects/{PROJECT}", name="projects.detail")

    @task(2)
    def me(self) -> None:
        self.client.get("/api/auth/me", name="auth.me")

    @task(3)
    def evidences(self) -> None:
        self.client.get(f"/api/projects/{PROJECT}/evidences", name="evidences.list")

    @task(3)
    def deliverable(self) -> None:
        self.client.get(f"/api/projects/{PROJECT}/deliverables/D4", name="deliverables.detail")

    @task(2)
    def confirmations(self) -> None:
        self.client.get("/api/confirmations", name="confirmations.list")

    @task(3)
    def search(self) -> None:
        self.n += 1
        self.client.get("/api/kb/search", params={"q": QUERIES[self.n % len(QUERIES)]}, name="kb.search")

    @task(1)
    def note(self) -> None:
        self.n += 1
        self.client.post(f"/api/projects/{PROJECT}/notes", name="notes.create", headers=self._h(), json={
            "kind": "observation", "title": f"压测观察 {self.username}-{self.n}",
            "content": "压测用的虚拟现场观察：机房巡检记录按周归档，未发现异常。"})

    @task(1)
    def upload(self) -> None:
        self.n += 1
        text = f"压测用的虚拟资料 {self.username}-{self.n}-{_tag()}：值班表按周排班，交接班有签字记录。"
        self.client.post(f"/api/projects/{PROJECT}/documents", name="documents.upload", headers=self._h(),
                         files={"file": ("loadtest.txt", text.encode("utf-8"), "text/plain")},
                         data={"title": "压测资料"})

    @task(2)
    def section(self) -> None:
        self.n += 1
        with self.client.put(f"/api/projects/{PROJECT}/deliverables/D2/sections/{self.seq}", name="sections.write",
                             headers=self._h(), catch_response=True,
                             json={"body": f"压测正文第 {self.n} 稿：夜间值守安排需补充交接记录。[推断]"}) as r:
            # 409 是业务上的版本冲突（同章同时修改），接口正确拒绝，不算失败
            if r.status_code in (200, 201, 409):
                r.success()
            else:
                r.failure(f"HTTP {r.status_code}")

    @task(1)
    def export(self) -> None:
        with self.client.get(f"/api/projects/{PROJECT}/deliverables/D2/export", name="deliverables.export",
                             catch_response=True) as r:
            if r.status_code == 200 and r.content[:2] == b"PK":
                r.success()
            else:
                r.failure(f"HTTP {r.status_code}")

    @task(1)
    def start_run(self) -> None:
        if not self.manager:   # 四期 A29：发起交付链只给项目经理，项目成员只读（403）
            return
        with self.client.post(f"/api/projects/{PROJECT}/runs", name="runs.start", headers=self._h(),
                              catch_response=True) as r:
            if r.status_code in (202, 409):   # 409：已有未结束的运行，属于正常业务结果
                r.success()
            else:
                r.failure(f"HTTP {r.status_code}")

    @task(1)
    def chat(self) -> None:
        if not self.conv:
            return
        self.n += 1
        with self.client.post(f"/api/conversations/{self.conv}/messages", name="chat.stream", headers=self._h(),
                              json={"message": QUESTIONS[self.n % len(QUESTIONS)]}, stream=True,
                              catch_response=True) as r:
            body = r.content.decode("utf-8", "replace")   # 读完整个流，计时到最后一段
            if r.status_code != 200:
                r.failure(f"HTTP {r.status_code}")
            elif "event: done" not in body:
                r.failure("流式回复没有正常结束")
            else:
                r.success()


def _env_account(role: str) -> dict | None:
    """角色账号：LT_<ROLE>_USER / LT_<ROLE>_PASSWORD / LT_<ROLE>_TOTP（动态码密钥）。缺任何一项返回 None。"""
    acc = {k: os.environ.get(f"LT_{role}_{k.upper()}", "") for k in ("user", "password", "totp")}
    if not all(acc.values()):
        return None
    return {"username": acc["user"], "password": acc["password"], "totp_secret": acc["totp"]}


class _RoleUser(HttpUser):
    """角色场景基类（六期 #1110）：按环境变量里的角色账号登录，高频只读接口按角色各一组。
    没配置账号的角色直接停掉，所以可以只跑其中几个角色：locust ... Consultant KnowledgeExpert。"""
    abstract = True
    wait_time = between(3, 10)
    role = ""          # 环境变量里的角色名：PM / EXPERT / OWNER / SYSADMIN
    tasks_get: tuple[tuple[int, str, str], ...] = ()   # (权重, 统计名, 路径)

    def on_start(self) -> None:
        acc = _env_account(self.role)
        if acc is None and self.role == "PM":   # 项目经理默认用 accounts.json 的第一个压测账号
            acc = _DATA["users"][0] or None
        if acc is None:
            print(f"{self.role} 未配置账号（LT_{self.role}_USER/PASSWORD/TOTP），跳过该角色")
            raise StopUser()
        s = _session(self.client, acc)
        if s is None:
            raise StopUser()
        if not _role_ok(self.role, s[1]):
            with _lock:
                msg = f"{self.role} 账号 {acc['username']} 没有 {ROLE_REQUIRED[self.role]} 角色，跳过该角色"
                if msg not in CONFIG_ERRORS:
                    CONFIG_ERRORS.append(msg)
                    print(msg)
            raise StopUser()

    def _get(self, name: str, path: str) -> None:
        self.client.get(path.replace("{P}", PROJECT), name=name)


def _role_tasks(cls):
    """把 tasks_get 里的每条路径登记成按权重抽取的任务。"""
    for weight, name, path in cls.tasks_get:
        def make(n=name, p=path):
            return lambda self: self._get(n, p)
        cls.tasks.append(task(weight)(make()))
    return cls


@_role_tasks
class ProjectManager(_RoleUser):
    """项目经理：我的任务、项目驾驶舱/全景、项目详情。"""
    role = "PM"
    tasks_get = ((4, "pm.my_tasks", "/api/my-tasks"), (3, "pm.project", "/api/projects/{P}"),
                 (3, "pm.cockpit", "/api/projects/{P}/pm"), (2, "pm.panorama", "/api/projects/{P}/panorama"),
                 (2, "pm.projects", "/api/projects"), (1, "pm.confirmations", "/api/confirmations"))


@_role_tasks
class KnowledgeExpert(_RoleUser):
    """知识专家：我的任务、全组队列、知识全景、知识健康、检索。"""
    role = "EXPERT"
    tasks_get = ((4, "expert.my_tasks", "/api/my-tasks"), (2, "expert.my_tasks_group", "/api/my-tasks/group"),
                 (3, "expert.kb_panorama", "/api/kb/panorama"), (2, "expert.kb_health", "/api/kb/health/overview"),
                 (2, "kb.search", "/api/kb/search?q=%E5%80%BC%E7%8F%AD"))


@_role_tasks
class BusinessOwner(_RoleUser):
    """咨询业务负责人：项目组合、指标看板、季度复盘、我的任务。"""
    role = "OWNER"
    tasks_get = ((3, "owner.portfolio", "/api/portfolio"), (3, "owner.indicators", "/api/indicators?days=30"),
                 (1, "owner.quarter", "/api/indicators/quarter"), (3, "owner.my_tasks", "/api/my-tasks"),
                 (2, "owner.projects", "/api/projects"))


@_role_tasks
class SysAdmin(_RoleUser):
    """系统管理员：用户、模型、后台任务、用量、运行状态。"""
    role = "SYSADMIN"
    tasks_get = ((3, "admin.users", "/api/admin/users"), (2, "admin.models", "/api/admin/models"),
                 (3, "admin.jobs", "/api/admin/jobs"), (2, "admin.usage", "/api/admin/usage"),
                 (2, "admin.health", "/api/health"))


@events.quitting.add_listener
def _judge(environment, **_kw) -> None:
    stats = environment.stats
    problems = list(CONFIG_ERRORS)
    denied = sum(DENIED.values())
    if stats.total.num_failures - denied:
        problems.append(f"失败 {stats.total.num_failures - denied} 次")
    if denied:   # 账号、权限或限流问题，单独列出，不算性能失败
        problems.append("登录/权限/限流拒绝 " + "，".join(f"{n} {c}×{k}" for (n, c), k in sorted(DENIED.items())))
    for entry in stats.entries.values():
        if not entry.num_requests:
            continue
        p95 = entry.get_response_time_percentile(0.95)
        print(f"{entry.name:<28} n={entry.num_requests:<6} p50={entry.get_response_time_percentile(0.5):.0f}ms p95={p95:.0f}ms")
        limit = SEARCH_P95_MS if entry.name == "kb.search" else CHAT_P95_MS if entry.name == "chat.stream" \
            else API_P95_MS
        if p95 > limit:
            problems.append(f"{entry.name} p95 {p95:.0f}ms > {limit}ms")
    if problems:
        print("压测未达标：" + "；".join(problems))
        environment.process_exit_code = 1
    else:
        print("压测达标：失败 0，各接口 p95 均在阈值内")
        environment.process_exit_code = 0
