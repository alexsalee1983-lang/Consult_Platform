"""死接口对账（六期 #1110，只读）：后端 FastAPI 路由 × 前端调用 × 测试调用。

列出“只有测试在用”和“前端、测试都没引用”的接口，供人工判断是否下线或补前端。
只做静态字符串匹配（路径按段对齐，{参数} 当通配，不区分方法），可能漏报或多报，结论仅供参考。

用法：python scripts/route_audit.py [输出文件]    默认写到 out/route_audit.txt（out/ 不入库）。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_PATH = re.compile(r"""["'`](/api/[^"'`\s]*)""")
_PARAM = re.compile(r"\$\{[^}]*\}|\{[^}]*\}")


def _segments(path: str) -> tuple[str, ...]:
    path = path.split("?", 1)[0].rstrip("/")
    return tuple("{}" if _PARAM.fullmatch(s) or s == "{}" else s
                 for s in _PARAM.sub("{}", path).split("/"))


def _same(a: tuple[str, ...], b: tuple[str, ...]) -> bool:
    return len(a) == len(b) and all(x == y or "{}" in (x, y) for x, y in zip(a, b))


def _calls(root: Path, suffixes: tuple[str, ...]) -> set[tuple[str, ...]]:
    out: set[tuple[str, ...]] = set()
    if not root.exists():
        return out
    for f in root.rglob("*"):
        if f.suffix in suffixes and "node_modules" not in f.parts:
            for m in _PATH.finditer(f.read_text(encoding="utf-8", errors="ignore")):
                out.add(_segments(m.group(1)))
    return out


def audit(app=None, root: Path = ROOT) -> dict:
    """返回 {"total", "frontend", "tests_only", "unreferenced"}，后三项是 [(方法, 路径)] 列表。"""
    if app is None:
        sys.path.insert(0, str(root / "backend"))
        from app.main import app
    front = _calls(root / "frontend" / "src", (".js", ".jsx", ".ts", ".tsx"))
    tests = _calls(root / "backend" / "tests", (".py",))
    res: dict = {"total": 0, "frontend": [], "tests_only": [], "unreferenced": []}
    # 用 OpenAPI 取路由：新版 FastAPI 的 app.routes 里是嵌套的 include 对象，不好直接遍历
    for path, ops in app.openapi()["paths"].items():
        if not path.startswith("/api/"):
            continue
        seg = _segments(path)
        for method in sorted(m.upper() for m in ops if m in ("get", "post", "put", "patch", "delete")):
            res["total"] += 1
            item = (method, path)
            if any(_same(seg, c) for c in front):
                res["frontend"].append(item)
            elif any(_same(seg, c) for c in tests):
                res["tests_only"].append(item)
            else:
                res["unreferenced"].append(item)
    return res


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "out" / "route_audit.txt"
    res = audit()
    lines = [f"接口总数 {res['total']}：前端引用 {len(res['frontend'])}，只有测试引用 {len(res['tests_only'])}，"
             f"都没引用 {len(res['unreferenced'])}", "", "## 只有测试引用"]
    lines += [f"{m} {p}" for m, p in sorted(res["tests_only"], key=lambda x: x[1])]
    lines += ["", "## 前端和测试都没引用"]
    lines += [f"{m} {p}" for m, p in sorted(res["unreferenced"], key=lambda x: x[1])]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")   # Windows 终端默认编码打不出中文
    print(lines[0], "->", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
