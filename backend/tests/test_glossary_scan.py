"""六期 A194（#1438）：后端返回文案按 docs/术语表.md 扫禁用旧词。

只扫 app/ 下 Python 字符串字面量（接口报错、标签、导出件文字、发给模型的提示词）；注释和文档字符串不扫。
词表机读自术语表（与 test_glossary.load_glossary 同一读法），只取范围“全仓”的词条；范围“界面”的只扫前端
（frontend/src/glossaryScan.test.js）。代码标识符、数据库值、接口字段不改名（术语表第一节）。
"""

from __future__ import annotations

import ast
from pathlib import Path

from tests.test_glossary import load_glossary

APP = Path(__file__).resolve().parents[1] / "app"
# 术语表 T10 说明：客户方的“客户项目负责人”是对方职务，不在禁用之列
ALLOW = ("客户项目负责人",)


def _banned() -> list[str]:
    return sorted({b for r in load_glossary() if r["scope"] == "全仓" for b in r["banned"]}, key=len, reverse=True)  # type: ignore[union-attr]


def _literals(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = {
        id(n.body[0].value)
        for n in ast.walk(tree)
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)
    }
    # LEGACY_* 常量是“照认旧写法”的输入兼容表（如旧版签字页印的“标准档”），不对用户显示，不扫
    legacy = {
        id(c)
        for n in ast.walk(tree)
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id.startswith("LEGACY_") for t in n.targets)
        for c in ast.walk(n.value)
    }
    return [(n.lineno, n.value) for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs | legacy]


def _strip(s: str) -> str:
    for a in ALLOW:
        s = s.replace(a, "")
    return s


def test_backend_strings_use_glossary_terms() -> None:
    words = _banned()
    hits = [f"{p.relative_to(APP).as_posix()}:{line} {w}"
            for p in sorted(APP.rglob("*.py")) for line, s in _literals(p) for w in words if w in _strip(s)]
    assert not hits, f"后端文案仍有术语表禁用旧词：{hits[:20]}"


def test_scan_catches_old_words(tmp_path: Path) -> None:
    f = tmp_path / "x.py"
    f.write_text('"""严格档 文档字符串不扫"""\n# 严格档 注释不扫\nMSG = "严格档项目不收"\nLEGACY_X = {"严格档": "严格保护"}\n', encoding="utf-8")
    assert [(line, s) for line, s in _literals(f) if any(w in s for w in _banned())] == [(3, "严格档项目不收")]


def test_role_and_tier_labels() -> None:
    from app.core.permissions import ROLE_NAMES
    from app.project.configs import TIERS
    from app.project.depth import DEPTHS

    assert ROLE_NAMES["project_lead"] == "业务负责人"
    assert TIERS == {"standard": "标准保护", "strict": "严格保护"}
    assert DEPTHS == {"standard": "标准", "deep": "深度"}
