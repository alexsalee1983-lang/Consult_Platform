"""#2465：工序组 AC（survey-prep / plan-pack / onsite-collect / wrapup / onsite / onsite-ov）逐条有专门测试。

盘点结论：90 条均已有后端或前端专门测试覆盖，无未覆盖的纯规则判定，故不新增评测题。
本守卫比 test_f10_ac_coverage 更严：编号须出现在“守卫文件之外”的测试里，且这些组条数不得少于盘点值。
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GROUPS = {"survey-prep": 27, "plan-pack": 16, "onsite-collect": 15, "wrapup": 17, "onsite": 8, "onsite-ov": 7}
SKIP = {"test_f10_ac_coverage.py", "test_p59_ac_process_groups_2465.py"}


def _blob() -> str:
    parts = []
    for d, pat in (("backend/tests", "*.py"), ("frontend/src", "*.test.jsx"), ("frontend/src", "*.test.js")):
        for f in (ROOT / d).rglob(pat):
            if f.name not in SKIP and "node_modules" not in f.parts:
                parts.append(f.read_text(encoding="utf-8", errors="ignore"))
    return "\n".join(parts)


def test_process_group_ids_have_dedicated_tests() -> None:
    blob = _blob()
    missing = [
        f"AC-p59-{g}-{i:02d}"
        for g, n in GROUPS.items()
        for i in range(1, n + 1)
        if not re.search(rf"AC-p59-{g}-{i:02d}(?!\d)", blob)
    ]
    assert not missing, "缺专门测试：" + " ".join(missing)
