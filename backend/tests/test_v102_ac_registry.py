"""#2581：总成 F.10 的 AC-v102-07～26 追踪表（编号源为总成 F.10「v10.2 新增行与全局交互」）。

07～16 健康总览与缺口列表，17～20 左栏组件异常，21～23 项目总览断点，24～26 同级折叠与悬停。
前端测试里另有同名前缀的旧编号（v102Global.test.jsx 的 AC-v102-01～06），含义以本表与总成为准，线 3/4 后续改名。
每条登记：已有覆盖它的前端测试文件，或“待实现”及负责工作项；文件必须真实存在。
"""
from __future__ import annotations

from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "frontend" / "src"
HEALTH = "pages/kbHealthV102.test.jsx"
GLOBAL = "v102Global.test.jsx"

REGISTRY: dict[str, tuple[str | None, str]] = {
    "AC-v102-07": (None, "待实现 #2566：格子点击按角色分流"),
    "AC-v102-08": (HEALTH, "先补这几格（部分）"),
    "AC-v102-09": (None, "待实现 #2566：缺口列表与先补这几格同序"),
    "AC-v102-10": (None, "待实现 #2566：去处理跳转"),
    "AC-v102-11": (None, "待实现 #2566：按产品 × 域看展开"),
    "AC-v102-12": (None, "待实现 #2566：依据层红色横幅"),
    "AC-v102-13": (None, "待实现 #2566：缺口默认筛选·知识侧“与我相关”"),
    "AC-v102-14": (None, "待实现 #2566：缺口默认筛选·其他角色“要人做”"),
    "AC-v102-15": (None, "待实现 #2566：Agent 在补（只看）芯片"),
    "AC-v102-16": (None, "待实现 #2566：全部筛选四类行"),
    "AC-v102-17": (GLOBAL, "左栏组件异常原因"),
    "AC-v102-18": (GLOBAL, "原因类别推断"),
    "AC-v102-19": (GLOBAL, "重排服务异常与恢复"),
    "AC-v102-20": (GLOBAL, "review_family 纳入组件表"),
    "AC-v102-21": (GLOBAL, "项目总览断点 >1300"),
    "AC-v102-22": (GLOBAL, "项目总览断点 ≤1300"),
    "AC-v102-23": (GLOBAL, "项目总览断点 ≤1100"),
    "AC-v102-24": (GLOBAL, "左栏同级手风琴"),
    "AC-v102-25": (GLOBAL, "工序栏同级折叠"),
    "AC-v102-26": (GLOBAL, "悬停反馈规范"),
}


def test_v102_ac_registry_points_to_real_tests() -> None:
    for ac, (path, note) in REGISTRY.items():
        assert note
        if path:
            assert (SRC / path).is_file(), f"{ac} 指向的测试不存在：{path}"
