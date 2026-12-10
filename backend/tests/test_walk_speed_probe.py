"""六期 #1092：线 1 走查页面接口耗时探测（报告模式）。

立项三页（合同 / 团队 / 预检）、设置（规则与阈值 / 公司模板 / 账号）、对客文件工作台、我的任务：
在 30 个虚拟项目（BANK-A 式虚拟数据）下，按角色取这些页面首屏会调的只读接口，各跑 3 次取中位数，
同时数 SQL 语句数。超过 1 秒的列为“慢”（走查口径；正式阈值以 M5 压测为准）。
只出报告、只判接口不报 5xx；设了 WALK_SPEED_FILE 时报告同时写进该文件。
"""
import os
import secrets
import statistics
import time

from app.core.db import SessionLocal
from app.core.permissions import CONSULTANT, KNOWLEDGE_EXPERT, PROJECT_LEAD, SYS_ADMIN
from app.main import app
from app.models import Deliverable, Project, ProjectMember, User

from .conftest import create_user, logged_in_client

N_PROJECTS = 30
SLOW_SECONDS = 1.0
# 页面 -> (角色, 接口)；{code} 换成顾问担任项目经理的虚拟项目
PAGES = {
    "立项 › 合同": ("consultant", ["/api/projects/{code}", "/api/projects/{code}/intake"]),
    "立项 › 团队": ("consultant", ["/api/projects/{code}/members", "/api/projects/{code}/key-persons"]),
    "立项 › 预检": ("consultant", ["/api/projects/{code}/kb-precheck"]),
    "对客文件工作台": ("consultant", ["/api/projects/{code}/client-files", "/api/projects/{code}/client-template"]),
    "我的任务 · 顾问": ("consultant", ["/api/my-tasks", "/api/my-tasks/meetings"]),
    "我的任务 · 业务负责人": ("lead", ["/api/my-tasks", "/api/my-tasks/meetings", "/api/kb/deid/weekly"]),
    "我的任务 · 知识专家": ("expert", ["/api/my-tasks", "/api/my-tasks/group", "/api/kb/samples"]),
    "设置 › 规则与阈值": ("lead", ["/api/settings/rules", "/api/settings/approvals", "/api/catalog/products"]),
    "设置 › 公司模板": ("lead", ["/api/settings/templates"]),
    "设置 › 账号": ("admin", ["/api/admin/users", "/api/auth/me"]),
}


def _add_projects(n: int, uids: list[int]) -> list[str]:
    codes = []
    with SessionLocal() as db:
        for _ in range(n):
            code = f"WALK-{secrets.token_hex(3).upper()}"
            p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard")
            p.deliverables = [Deliverable(code="D4", title="现状评估报告", status="review")]
            db.add(p)
            db.flush()
            for uid in uids:
                db.add(ProjectMember(project_id=p.id, user_id=uid, project_role="manager", added_by="test"))
            codes.append(code)
        db.commit()
    return codes


def test_walk_speed_probe_report_only(count_sql, tmp_path):
    users = {"consultant": create_user({CONSULTANT}), "lead": create_user({PROJECT_LEAD}),
             "expert": create_user({KNOWLEDGE_EXPERT}), "admin": create_user({SYS_ADMIN})}
    with SessionLocal() as db:
        uids = [db.query(User.id).filter(User.username == users[k][0]).scalar() for k in ("consultant", "lead")]
    code = _add_projects(N_PROJECTS, uids)[0]
    clients = {k: logged_in_client(app, u) for k, u in users.items()}
    rows: list[tuple[str, str, int, float, int]] = []
    try:
        for page, (role, paths) in PAGES.items():
            for raw in paths:
                path = raw.format(code=code)
                clients[role].get(path)   # 预热
                times, stmts_n, status = [], 0, 0
                for _ in range(3):
                    with count_sql() as stmts:
                        t0 = time.perf_counter()
                        r = clients[role].get(path)
                        times.append(time.perf_counter() - t0)
                    stmts_n, status = len(stmts), r.status_code
                rows.append((page, raw, status, statistics.median(times), stmts_n))
    finally:
        for c in clients.values():
            c.close()
    lines = [f"线 1 走查接口耗时（{N_PROJECTS} 个虚拟项目，中位数 / 3 次，慢 = >{SLOW_SECONDS:.0f}s）", "",
             "| 页面 | 接口 | HTTP | 耗时 ms | SQL 条数 |", "|---|---|---|---|---|"]
    lines += [f"| {p} | `{u}` | {s} | {t * 1000:.0f}{' 慢' if t > SLOW_SECONDS else ''} | {n} |"
              for p, u, s, t, n in rows]
    slow = [u for _, u, _, t, _ in rows if t > SLOW_SECONDS]
    lines += ["", "超过 1 秒：" + ("、".join(slow) or "无")]
    report = "\n".join(lines)
    (tmp_path / "walk_speed.txt").write_text(report, encoding="utf-8")
    if os.environ.get("WALK_SPEED_FILE"):
        with open(os.environ["WALK_SPEED_FILE"], "w", encoding="utf-8") as f:
            f.write(report)
    print(report.encode("ascii", "backslashreplace").decode())
    bad = {u: s for _, u, s, _, _ in rows if s >= 500}
    assert not bad, bad   # 只保证接口没炸；耗时暂不判失败
