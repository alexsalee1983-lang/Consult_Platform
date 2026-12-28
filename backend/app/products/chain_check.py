"""六期 issue 2351（12-29 综合诊断第 10 条）：交付链无死路不变式。

对每个产品的全部交付件检查三件事，返回问题清单（空 = 无死路），纯函数、只读配置：
1. 每个工序可达：chain 每一步的输入（evidence、前面交付件、run:某步）都有来源，且按链序能走到；
2. 每个交付件有产出路径与签署出口：D1 由表单成稿（products/forms），D2 由程序生成（d2pack，D1 签署后），
   其余由某一步的 output 产出；审阅级合法、outputs 有组成件；冻结点上游（freeze.UPSTREAM）都在本产品内且无环；
3. 确认卡都有处理出口：每类卡都归顾问或项目经理处理（平台上有人能点），不只卡在客户那里。
CI 的 chain-deadend job 跑 tests/test_chain_no_deadend.py；前端 vitest 用同一份产物（frontend/src/chainProducts.json）查页面动作。
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from pathlib import Path

from .config import REVIEW_PROFILES, Product, catalog_dir

FORM_DELIVERABLES = ("D1",)        # 表单成稿（forms.load_form）
PROGRAM_DELIVERABLES = ("D2",)     # 程序生成（d2pack.generate，D1 签署后）
SOURCES = ("evidence",)            # 链外输入：本项目证据
RESOLVERS = ("consultant", "manager")   # 平台上能点“处理”的角色


def producer_of(prod: Product, code: str, forms_dir: Path | None = None) -> str:
    """交付件的产出路径：form / program / chain:<步> ；空串 = 没有产出路径。"""
    if code in FORM_DELIVERABLES:
        base = forms_dir or catalog_dir() / "products" / "forms"
        ok = (base / prod.code.lower() / f"{code}.yaml").is_file() or (base / f"{code}.yaml").is_file()
        return "form" if ok else ""
    if code in PROGRAM_DELIVERABLES:
        return "program"
    step = next((s for s in prod.chain if s.output == code), None)
    return f"chain:{step.key}" if step else ""


def _cycle(graph: Mapping[str, Iterable[str]]) -> list[str]:
    """有环返回环上一条路径，无环返回空。"""
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(n: str) -> list[str]:
        state[n] = 1
        stack.append(n)
        for m in graph.get(n, ()):
            if state.get(m) == 1:
                return stack[stack.index(m):] + [m]
            if state.get(m) is None and (found := visit(m)):
                return found
        stack.pop()
        state[n] = 2
        return []

    for n in sorted(graph):
        if state.get(n) is None and (found := visit(n)):
            return found
    return []


def chain_dead_ends(prod: Product, upstream: Mapping[str, Iterable[str]],
                    forms_dir: Path | None = None) -> list[str]:
    out: list[str] = []
    codes = [d.code for d in prod.deliverables]
    keys = [s.key for s in prod.chain]
    if len(set(keys)) != len(keys):
        out.append(f"{prod.code}：交付链步骤 key 重复")
    # 1. 工序可达：按链序，已有的来源 = 证据 + 链外产出的交付件 + 前面各步（及其产出）
    have = set(SOURCES) | {c for c in codes if producer_of(prod, c, forms_dir) in ("form", "program")}
    for s in prod.chain:
        for i in s.inputs:
            if i not in have:
                where = "后面的步骤" if (i.removeprefix("run:") in keys or i in {x.output for x in prod.chain}) else "任何来源"
                out.append(f"{prod.code}：第 {s.number} 步 {s.key} 的输入 {i} 在{where}，这一步走不到")
        have.add(f"run:{s.key}")
        if s.output:
            if s.output not in codes:
                out.append(f"{prod.code}：第 {s.number} 步 {s.key} 产出 {s.output}，产品里没有这个交付件")
            have.add(s.output)
    # 2. 产出路径与签署出口
    for d in prod.deliverables:
        if not producer_of(prod, d.code, forms_dir):
            out.append(f"{prod.code}：{d.code} 没有产出路径（无表单、非程序生成、交付链没有一步产出它）")
        if d.review_profile not in REVIEW_PROFILES:
            out.append(f"{prod.code}：{d.code} 审阅级 {d.review_profile} 不合法，签署出口不明")
        if not (prod.raw.get("outputs") or {}).get(d.code):
            out.append(f"{prod.code}：{d.code} 在 outputs 里没有组成件，签署后没有可交付的产出")
    for down, ups in upstream.items():
        for up in ups:
            if down in codes and up not in codes:
                out.append(f"{prod.code}：{down} 的冻结点上游 {up} 不在本产品，{down} 永远签不了")
    if loop := _cycle({k: tuple(v) for k, v in upstream.items()}):
        out.append(f"冻结点上游成环（{' → '.join(loop)}），环上交付件互相等待签署")
    return out


def card_dead_ends(kinds: Iterable[str], owner_of: Callable[[str], str]) -> list[str]:
    """每类确认卡都要有平台上的处理人（顾问或项目经理）。"""
    return [f"确认卡 {k} 归 {owner_of(k)} 处理，平台上没人能点处理" for k in sorted(set(kinds))
            if owner_of(k) not in RESOLVERS]
