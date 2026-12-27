"""六期 #1115：N+1 修复的回归断言（探测见 test_n1_probe.py）。

/api/projects、/api/my-tasks、/api/portfolio 在 3 个和 30 个虚拟项目下各数一次 SQL 语句数，
语句数不得随项目数增长（允许少量常数差）。
"""
import collections

import pytest

from app.core.permissions import KNOWLEDGE_EXPERT, PROJECT_LEAD
from app.main import app

from .conftest import create_user, logged_in_client
from .test_n1_probe import LARGE, SMALL, _add_projects

SLACK = 3   # 允许的常数差（与项目数无关的分支，如首次出现某类卡）


@pytest.mark.parametrize("path", ["/api/projects", "/api/my-tasks", "/api/portfolio",
                                  "/api/projects/health", "/api/my-tasks/meetings", "/api/portfolio/team-load"])   # #2017 负载补会议场次
def test_statement_count_bounded(count_sql, path):
    lead, expert = create_user({PROJECT_LEAD}), create_user({KNOWLEDGE_EXPERT})
    client = logged_in_client(app, lead)
    counts: dict[int, list[str]] = {}
    try:
        for n in (SMALL, LARGE):
            _add_projects(n - (SMALL if n == LARGE else 0), [lead[0], expert[0]])
            assert client.get(path).status_code == 200
            with count_sql() as stmts:
                assert client.get(path).status_code == 200
            counts[n] = stmts
    finally:
        client.close()
    a, b = len(counts[SMALL]), len(counts[LARGE])
    top = collections.Counter(counts[LARGE]).most_common(5)
    assert b <= a + SLACK, f"{path}: {a} -> {b}；重复最多的语句：" + " | ".join(f"{c}× {s[:160]}" for s, c in top)
