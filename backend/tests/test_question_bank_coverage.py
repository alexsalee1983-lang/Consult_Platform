"""题库覆盖率脚本自检（六期 #1805）：覆盖率 = 有槽位题的检查点占比。"""
from __future__ import annotations

import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("qb_cov", REPO / "scripts" / "question_bank_coverage.py")
assert _spec and _spec.loader
qb_cov = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(qb_cov)


def test_coverage_report_for_samples() -> None:
    res = qb_cov.analyse(REPO / "knowledge" / "question_bank")
    assert set(res) == {"SOC", "IRE", "DSM", "ISO", "NSG"}
    for prod, r in res.items():
        assert r["total"] > 0 and r["hit"] + len(r["gaps"]) == r["total"], prod
        assert not r["generic"], f"{prod} 有通用题（不挂检查点）：{r['generic']}"
        assert not r["levels"], f"{prod} 评分级别异常：{r['levels']}"
