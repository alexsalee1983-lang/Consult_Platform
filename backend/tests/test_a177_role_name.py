"""六期 A177：角色名统一“项目经理”（负责人 12-08，54-v4 分诊第三节）。

后端提示、帮助与导出件不再把我方角色叫“项目负责人”：项目内角色叫“项目经理”，
project_lead 角色叫“咨询业务负责人”。客户方职务（客户项目负责人、双方项目负责人）是对方称谓，保留。
"""
import re
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
OURS = re.compile(r"(?<!客户)(?<!双方)(?<!客户方｜)项目负责人")


def test_backend_app_has_no_our_side_project_lead_wording() -> None:
    bad = [
        f"{p.relative_to(APP).as_posix()}:{i}"
        for p in sorted(APP.rglob("*.py"))
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
        if OURS.search(line)
    ]
    assert bad == []
