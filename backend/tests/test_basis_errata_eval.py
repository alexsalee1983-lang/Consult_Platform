"""六期 #1987：总成 6.7 项目侧勘误 / 6.8 补齐回通知评测题 basis-errata.yaml 与 kb-renew 依据层题覆盖面。"""
from __future__ import annotations

from pathlib import Path

from app.agents import evalset
from app.project import quality
from app.services import guard

ROOT = Path(__file__).resolve().parents[2] / "knowledge/eval/agents"


def test_basis_errata_eval_covers():
    cases = evalset.validate(evalset.load(ROOT / "basis-errata.yaml"))
    assert {c["id"][:4] for c in cases} == {"BE-E", "BE-K", "BE-G", "BE-O", "BE-U", "BE-S"}
    for c in cases:
        assert any(k in c["prompt"] for k in ("BANK-A", "GRID-B", "MFG-C")), c["id"]
        assert not guard.check(c["prompt"]).blocked, c["id"]
        assert quality.qualification_hits(c["prompt"]) == 0, c["id"]
        assert c.get("must") or c.get("points"), c["id"]


def test_kb_renew_covers_basis_layer_and_no_duplicate_ids():
    cases = evalset.validate(evalset.load(ROOT / "kb-renew.yaml"))
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids))
    basis = [c for c in cases if "层级：依据层" in c["prompt"]]
    assert len(basis) >= 3
    assert any('"renew"\s*:\s*true' in "".join(c["must"]) for c in basis)   # 到期无异常自动续期
    assert sum('"renew"\s*:\s*false' in "".join(c["must"]) for c in basis) >= 2   # 依据异常进例外清单
