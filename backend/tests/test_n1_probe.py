"""六期 #1110：N+1 探测（报告模式）。

同一批高频接口，在 3 个虚拟项目和 30 个虚拟项目下各数一次 SQL 语句数；语句数随项目数近似线性增长的列为可疑。
现在只出报告、不判失败（#1092 压测前先摸底）；报告打印出来，设了 N1_REPORT_FILE 时同时写进该文件。
"""
import os
import secrets

from app.core.db import SessionLocal
from app.core.permissions import KNOWLEDGE_EXPERT, PROJECT_LEAD, SYS_ADMIN
from app.main import app
from app.models import Deliverable, Project, ProjectMember, User

from .conftest import create_user, logged_in_client

SMALL, LARGE = 3, 30
# 角色 -> 高频只读接口（与 loadtest/locustfile.py 的各角色场景一致）
ENDPOINTS = {
    "lead": ["/api/projects", "/api/my-tasks", "/api/portfolio", "/api/indicators?days=30", "/api/confirmations"],
    "expert": ["/api/my-tasks", "/api/my-tasks/group", "/api/kb/panorama"],
    "admin": ["/api/admin/users", "/api/admin/jobs", "/api/admin/usage"],
}


def _add_projects(n: int, user_names: list[str]) -> list[str]:
    codes = []
    with SessionLocal() as db:
        uids = [db.query(User.id).filter(User.username == u).scalar() for u in user_names]
        for _ in range(n):
            code = f"N1-{secrets.token_hex(3).upper()}"
            p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard")
            p.deliverables = [Deliverable(code="D4", title="现状评估报告", status="review")]
            db.add(p)
            db.flush()
            for uid in uids:
                db.add(ProjectMember(project_id=p.id, user_id=uid, project_role="manager", added_by="test"))
            codes.append(code)
        db.commit()
    return codes


def test_n1_probe_report_only(count_sql, tmp_path):
    users = {"lead": create_user({PROJECT_LEAD}), "expert": create_user({KNOWLEDGE_EXPERT}),
             "admin": create_user({SYS_ADMIN})}
    names = [users["lead"][0], users["expert"][0]]
    clients = {k: logged_in_client(app, u) for k, u in users.items()}
    counts: dict[str, dict[int, int]] = {}
    status: dict[str, int] = {}
    try:
        for n in (SMALL, LARGE):
            _add_projects(n - (SMALL if n == LARGE else 0), names)
            for role, paths in ENDPOINTS.items():
                for path in paths:
                    clients[role].get(path)   # 预热（缓存、懒加载）不计数
                    with count_sql() as stmts:
                        r = clients[role].get(path)
                    counts.setdefault(path, {})[n] = len(stmts)
                    status[path] = r.status_code
    finally:
        for c in clients.values():
            c.close()
    lines = [f"N+1 探测（报告模式）：{SMALL} 个 vs {LARGE} 个虚拟项目的 SQL 语句数", ""]
    suspicious = []
    for path, c in counts.items():
        a, b = c[SMALL], c[LARGE]
        slope = (b - a) / (LARGE - SMALL)
        flag = slope >= 0.5 and b >= a * 1.5
        if flag:
            suspicious.append(path)
        lines.append(f"{'可疑' if flag else '    '} {path:<32} HTTP {status[path]}  {a:>4} -> {b:>4}  约 {slope:.2f} 条/项目")
    lines += ["", "可疑接口：" + ("、".join(suspicious) or "无")]
    report = "\n".join(lines)
    (tmp_path / "n1_report.txt").write_text(report, encoding="utf-8")
    if os.environ.get("N1_REPORT_FILE"):
        with open(os.environ["N1_REPORT_FILE"], "w", encoding="utf-8") as f:
            f.write(report)
    print(report.encode("ascii", "backslashreplace").decode())   # 终端编码可能不是 UTF-8，完整报告看文件
    assert all(s < 500 for s in status.values()), status   # 只保证接口没炸；语句数暂不判失败
