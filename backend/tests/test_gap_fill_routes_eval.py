"""六期 #2164：缺口“怎么来的”与“去补”分流的虚拟样例与评测题校验（总成 v3.5 6.3、6.0 第 3、4 条）。

只校验内容：yaml 结构、样例与题对应、只出现虚拟客户代号、不含术语表禁用旧词、资质用语为 0；
并用平台现有规则核样例口径（gap_route.kind_of 定去补类型、reconcile.gap_status 定状态与待认可、gap_board._origin 生成“怎么来的”）。
"""
from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

from app.core.yamlx import yaml_load
from app.kb import acquisition, gap_board, gap_route, reconcile
from app.project import quality
from tests.test_pack_terms import _banned, _hits

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "knowledge/samples/_gaps"
EVAL = ROOT / "knowledge/eval/gap_fill_routes.yaml"
CUSTOMERS = {"BANK-A", "GRID-B", "MFG-C"}
# 去补 → gap_route.kind_of 的资料类型（define 看状态“未定义”，endorse 看待认可）
FILL_KIND = {"experience": "practice", "basis": "basis", "sample": "case"}
TARGET = {"experience": "卡内口述或填写（知识建设与萃取 Agent 模式 J、K 整理）",
          "basis": "知识运营 › 来源与采集 › 该缺口所在下发包那一行",
          "sample": "投料箱（预填挂载位置）", "define": "知识管理员“需求定义”卡", "endorse": "后补清单（认可，不阻塞）"}
HEAD_KEYS = {"sample", "client", "product", "layer", "doc_type", "red", "reasons", "signals", "how", "tags", "fill_to",
             "mount", "why"}
TAG = {"experience": "补经验", "basis": "依据层", "sample": "样例", "define": "需求未定义", "endorse": "待认可"}
CODE_RE = re.compile(r"\b[A-Z]{2,6}-[A-Z]\b")


def _samples() -> dict[str, dict]:
    out = {}
    for p in sorted(DIR.glob("gp-*.md")):
        _, head, body = p.read_text(encoding="utf-8").split("---\n", 2)
        h = yaml_load(head)
        assert set(h) == HEAD_KEYS and h["sample"] == p.stem, p.name
        assert "虚拟" in body, p.name
        out[p.stem] = h
    return out


def _cases() -> list[dict]:
    return yaml_load(EVAL.read_text(encoding="utf-8"))


def _status(h: dict) -> dict:
    if h["fill_to"] == "define":
        return {"status_label": reconcile.LABEL["grey"], "endorse_pending": False, "reason_label": ""}
    return reconcile.gap_status({"layer": h["layer"], "red": h["red"], "reasons": h["reasons"]})


def test_samples_cover_four_fills_and_virtual_clients() -> None:
    ss = _samples()
    assert {h["fill_to"] for h in ss.values()} == set(TARGET)
    assert {h["client"] for h in ss.values()} == CUSTOMERS
    for f in [*DIR.iterdir(), EVAL]:
        text = f.read_text(encoding="utf-8")
        assert set(CODE_RE.findall(text)) <= CUSTOMERS, f.name        # 只出现虚拟客户代号
        assert quality.qualification_hits(text) == 0, f.name           # 资质边界
        assert "短板" not in text and "无知识" not in text, f.name      # 6.0 第 4 条不用的说法


def test_samples_match_platform_rules() -> None:
    for k, h in _samples().items():
        assert TAG[h["fill_to"]] in h["tags"], k                        # 分类标签
        assert set(h["signals"]) <= set(acquisition.KIND_LABELS) and set(h["reasons"]) <= set(reconcile.REASONS), k
        st = _status(h)
        _, how = gap_board._origin(SimpleNamespace(kinds=h["signals"]), st["reason_label"])
        assert how == h["how"], k                                       # “怎么来的”与程序生成的一致
        assert st["endorse_pending"] is (h["fill_to"] == "endorse"), k
        if h["fill_to"] in FILL_KIND:
            assert gap_route.kind_of(h["doc_type"], "L4" if h["layer"] == "依据" else "") == FILL_KIND[h["fill_to"]], k
        if h["fill_to"] == "define":
            assert not h["doc_type"] and not h["layer"] and "define" not in h["signals"], k   # 还没定义过需求
        if h["fill_to"] == "sample":
            assert h["mount"].startswith(h["product"] + ":"), k          # 投料箱预填挂载位置


def test_route_and_pending_cases() -> None:
    ss = _samples()
    cases = [c for c in _cases() if c["check"] in ("route", "pending")]
    assert sorted(c["sample"] for c in cases) == sorted(ss)            # 一样例一题
    for c in cases:
        h, x = ss[c["sample"]], c["expect"]
        st = _status(h)
        assert x["fill_to"] == h["fill_to"] and x["target"] == TARGET[h["fill_to"]], c["id"]
        assert x["state"] == st["status_label"] and x["how"] == h["how"], c["id"]
        assert x["blocking"] is (not st["endorse_pending"]), c["id"]
        if "mount" in x:
            assert x["mount"] == h["mount"], c["id"]
        if c["check"] == "pending":
            assert x["reason"] == st["reason_label"] == "不可信" and x["tag"] in h["tags"], c["id"]
            assert "没有" not in x["how"], c["id"]


def test_rank_ignores_projects_and_demand() -> None:
    cases = [c for c in _cases() if c["check"] == "rank"]
    assert cases
    for c in cases:
        gs = c["given"]["gaps"]
        got = [g["key"] for g in sorted(gs, key=lambda g: (-g["sort"], -g["waited_days"]))]   # 同 gap_board.board
        assert got == c["expect"]["order"], c["id"]
        weighted = [g["key"] for g in sorted(gs, key=lambda g: (-g["projects"] - g["demand"], -g["sort"]))]
        assert weighted != got, c["id"]                                 # 题有区分度：按项目加权会排错


def test_expert_pool_only_own_specialty() -> None:
    cases = [c for c in _cases() if c["check"] == "pool"]
    assert cases
    for c in cases:
        e = c["given"]["expert"]
        mine = (e["user"], set(e["products"]))
        got = [r["id"] for r in c["given"]["rows"]
               if r["who"] == mine[0] or r["cell"].split(":")[0] in mine[1]]   # 同 gap_board.board 的 related
        assert got == c["expect"]["visible"], c["id"]


def test_ids_unique_and_terms() -> None:
    cases = _cases()
    assert len({c["id"] for c in cases}) == len(cases)
    assert not _hits([*DIR.iterdir(), EVAL], _banned())
