"""六期 C27 续（#2145）：模板包与交付件模板按 docs/术语表.md 扫禁用旧词。

五个模板包（products/packs/**）与交付件模板（design/templates/**）是交付件的直接来源，
其中的 md、yaml 不得出现术语表范围“全仓”的禁用旧词；读法与例外同 test_agent_md_terms。
"""

from __future__ import annotations

from pathlib import Path

from tests.test_glossary import load_glossary

ROOT = Path(__file__).resolve().parents[2]
DIRS = (ROOT / "products" / "packs", ROOT / "design" / "templates")
SUFFIXES = {".md", ".yaml", ".yml"}
ALLOW = ("客户项目负责人",)                             # 术语表 T10：客户方职务不在禁用之列


def _banned() -> list[str]:
    return sorted({b for r in load_glossary() if r["scope"] == "全仓" for b in r["banned"]}, key=len, reverse=True)  # type: ignore[union-attr]


def _hits(files: list[Path], words: list[str], root: Path = ROOT) -> list[str]:
    out = []
    for p in files:
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            for a in ALLOW:
                line = line.replace(a, "")
            out += [f"{p.relative_to(root).as_posix()}:{i} {w}" for w in words if w in line]
    return out


def test_pack_and_template_files_exist() -> None:
    for d in DIRS:
        assert any(p.suffix in SUFFIXES for p in d.rglob("*")), f"{d} 下没有 md/yaml"


def test_packs_and_templates_use_glossary_terms() -> None:
    files = sorted(p for d in DIRS for p in d.rglob("*") if p.is_file() and p.suffix in SUFFIXES)
    hits = _hits(files, _banned())
    assert not hits, f"模板包与交付件模板仍有术语表禁用旧词：{hits[:40]}"


def test_scan_catches_old_words(tmp_path: Path) -> None:
    f = tmp_path / "x.md"
    f.write_text("客户项目负责人签字\n严格档项目\n", encoding="utf-8")
    assert _hits([f], _banned(), tmp_path) == ["x.md:2 严格档"]
