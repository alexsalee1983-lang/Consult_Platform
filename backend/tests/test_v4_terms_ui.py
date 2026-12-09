"""六期 A178（X8）：后端给界面的文案（字符串字面量，不含文档字符串与注释）统一知识四态 可写 / 勉强 / 不能写 / 未定义，
不出现 v4 禁用词（近期可写率、商机、⛔、够写、有短板、把握不大、够不够）。"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from app.kb import reconcile
from app.project import kb_writable

APP = Path(__file__).resolve().parents[1] / "app"
BANNED = re.compile(r"近期可写率|商机|⛔|够写|有短板|把握不大|够不够")


def _ui_strings(tree: ast.AST) -> list[ast.Constant]:
    docs: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docs.add(id(first.value))
    return [n for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]


def test_backend_ui_strings_have_no_banned_terms() -> None:
    hits = []
    for p in sorted(APP.rglob("*.py")):
        for n in _ui_strings(ast.parse(p.read_text(encoding="utf-8"))):
            if m := BANNED.search(n.value):
                hits.append(f"{p.relative_to(APP)}:{n.lineno}: {m.group(0)}")
    assert not hits, hits


def test_four_state_labels() -> None:
    assert set(kb_writable.STATUS_LABEL.values()) == {"可写", "勉强", "不能写", "未定义"}
    assert [reconcile.LABEL[k] for k in ("writable", "weak", "blocked", "grey")] == ["可写", "勉强", "不能写", "未定义"]
