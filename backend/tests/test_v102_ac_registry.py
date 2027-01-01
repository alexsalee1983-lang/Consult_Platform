"""#2581/#2588：总成 F.10 的 AC-v102-01～26 追踪表（编号源为总成 F.10「v10.2 新增行与全局交互」）。

每条登记覆盖它的前端测试文件，测试标题必须带对应 AC-v102-NN 编号（本测试会读文件核对）；
没有实测的登记为 None 并写明负责工作项，不得写成已覆盖。
"""
from __future__ import annotations

from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "frontend" / "src"
HEALTH = "pages/kbHealthV102.test.jsx"
GAPS = "pages/kbGapsV102.test.jsx"
GLOBAL = "v102Global.test.jsx"

PANO = "pages/kbPanoramaV102.test.jsx"
PANO_OLD = "pages/KbPanorama.test.jsx"
ENTRIES = "pages/kbPanoramaEntriesV102.test.jsx"   # #2590
PROJ_NAV = "v102ProjectsNav.test.jsx"   # #2590

REGISTRY: dict[str, str | None] = {
    "AC-v102-01": PANO,
    "AC-v102-02": PANO,
    "AC-v102-03": PANO_OLD,
    "AC-v102-04": PANO,
    "AC-v102-05": ENTRIES,
    "AC-v102-06": HEALTH,
    "AC-v102-07": HEALTH,
    "AC-v102-08": HEALTH,
    "AC-v102-09": GAPS,
    "AC-v102-10": HEALTH,
    "AC-v102-11": HEALTH,
    "AC-v102-12": HEALTH,
    "AC-v102-13": GAPS,
    "AC-v102-14": GAPS,
    "AC-v102-15": GAPS,
    "AC-v102-16": GAPS,
    "AC-v102-17": GLOBAL,
    "AC-v102-18": GLOBAL,
    "AC-v102-19": GLOBAL,
    "AC-v102-20": GLOBAL,
    "AC-v102-21": GLOBAL,
    "AC-v102-22": GLOBAL,
    "AC-v102-23": GLOBAL,
    "AC-v102-24": PROJ_NAV,
    "AC-v102-25": GLOBAL,
    "AC-v102-26": GLOBAL,
}


def test_v102_ac_registry_points_to_real_tests() -> None:
    assert sorted(REGISTRY) == [f"AC-v102-{n:02d}" for n in range(1, 27)]
    for ac, path in REGISTRY.items():
        if path:
            f = SRC / path
            assert f.is_file(), f"{ac} 指向的测试不存在：{path}"
            assert ac in f.read_text(encoding="utf-8"), f"{ac} 未出现在 {path}"


def test_v102_ac_all_covered() -> None:
    """#2590：05/06/12/24 补齐专测后，26 条全部有实测，不再留 None。"""
    assert [ac for ac, path in REGISTRY.items() if not path] == []


def test_v102_global_old_numbers_gone() -> None:
    text = (SRC / GLOBAL).read_text(encoding="utf-8")
    for n in range(1, 7):
        assert f"AC-v102-{n:02d} " not in text
