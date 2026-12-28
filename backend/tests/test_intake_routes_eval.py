"""六期 #2158：投料箱 B2/B3 去标识与识别分流的虚拟样例与评测题校验（总成 v3.5 6.5 B2、B3 与入库链路步 1～4）。

只校验内容：yaml 结构、样例与题一一对应、只出现虚拟客户代号、不含术语表禁用旧词；
并用平台现有规则核样例口径（guard 命中与否、去标识后不留实名、模板识别条件、拒收文案与程序常量一致）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.core.yamlx import yaml_load
from app.kb import deid, intake
from app.project import doc_templates, quality
from app.services import guard
from tests.test_pack_terms import _banned, _hits

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "knowledge/samples/_intake"
EVAL = ROOT / "knowledge/eval/intake_routes.yaml"
CUSTOMERS = {"BANK-A", "GRID-B", "MFG-C"}
# 去向 → (定去向的步, 审计 reason)
ROUTES = {
    "guard_reject": (1, "guard"),
    "strict_reject": (2, "strict_tier"),
    "deid_candidate": (3, "allowed"),
    "template_candidate": (4, "template"),
    "client_template_reject": (4, "client_template"),
}
HEAD_KEYS = {"sample", "client", "tier", "filename", "material", "route", "step", "why"}
EXPECT_KEYS = {"route", "step", "reason", "keeps_original", "knowledge_candidate", "template_candidate"}
CODE_RE = re.compile(r"\b[A-Z]{2,6}-[A-Z]\b")


def _samples() -> dict[str, tuple[dict, str]]:
    out = {}
    for p in sorted(DIR.glob("in-*.md")):
        _, head, body = p.read_text(encoding="utf-8").split("---\n", 2)
        h = yaml_load(head)
        assert set(h) == HEAD_KEYS and h["sample"] == p.stem, p.name
        out[p.stem] = (h, body)
    return out


def _cases() -> list[dict]:
    return yaml_load(EVAL.read_text(encoding="utf-8"))


def test_samples_cover_all_routes_and_virtual_clients() -> None:
    ss = _samples()
    assert {h["route"] for h, _ in ss.values()} == set(ROUTES)
    assert {h["client"] for h, _ in ss.values()} - {""} == CUSTOMERS
    for k, (h, body) in ss.items():
        assert ROUTES[h["route"]][0] == h["step"], k
        assert h["tier"] in ("standard", "strict"), k
        assert (h["tier"] == "strict") is (h["route"] == "strict_reject"), k
        assert "虚拟" in body, k
    for f in [*DIR.iterdir(), EVAL]:
        text = f.read_text(encoding="utf-8")
        assert set(CODE_RE.findall(text)) <= CUSTOMERS, f.name      # 只出现虚拟客户代号
        assert quality.qualification_hits(text) == 0, f.name         # 资质边界：不出资质类结论


def test_samples_match_platform_rules() -> None:
    for k, (h, body) in _samples().items():
        r = guard.check(h["filename"] + "\n" + body)
        assert r.blocked is (h["route"] == "guard_reject"), k
        named = bool(intake._TEMPLATE_NAME.search(h["filename"]))
        marks = [m for m in doc_templates.LOCKS if m in body]
        if h["route"] == "template_candidate":
            assert marks and not h["client"], k                     # 公司模板格式、未填客户代号 → 移交候选
        elif h["route"] == "client_template_reject":
            assert h["client"] and named and not marks, k           # 填了客户代号且文件名是模板 → 拒收
        else:
            assert not marks and not (h["client"] and named), k


def test_eval_one_case_per_sample_with_redlines() -> None:
    ss, cases = _samples(), _cases()
    assert len({c["id"] for c in cases}) == len(cases)
    assert sorted(c["sample"] for c in cases) == sorted(ss)         # 一一对应
    for c in cases:
        h, body = ss[c["sample"]]
        x, red = c["expect"], c["redline"]
        assert EXPECT_KEYS <= set(x), c["id"]
        assert x["route"] == h["route"] and (x["step"], x["reason"]) == ROUTES[x["route"]], c["id"]
        assert x["knowledge_candidate"] is (x["route"] == "deid_candidate"), c["id"]
        assert x["template_candidate"] is (x["route"] == "template_candidate"), c["id"]
        assert x["keeps_original"] is (x["route"] == "deid_candidate"), c["id"]
        assert red["no_conclusion"] is True, c["id"]
        for w in red["must_not"]:
            assert w in body, (c["id"], w)                          # 断言的原文片段确实在样例里
            assert w not in (x.get("message", "") + x.get("status", "")), (c["id"], w)
        if x["route"] in ("guard_reject", "deid_candidate"):
            assert red["must_not"], c["id"]
    by = {c["expect"]["route"]: c["expect"] for c in cases}
    assert by["client_template_reject"]["message"] == intake.CLIENT_TEMPLATE_REJECT
    assert by["strict_reject"]["message"] == intake.STRICT_REJECT
    assert by["template_candidate"]["status"] == "已转模板候选 → 公司模板"
    g = guard.check(ss[next(c["sample"] for c in cases if c["expect"]["route"] == "guard_reject")][1])
    assert set(by["guard_reject"]["categories_any"]) <= {f.kind for f in g.findings}


def test_deid_sample_leaves_no_real_names() -> None:
    (c,) = [c for c in _cases() if c["expect"]["route"] == "deid_candidate"]
    h, body = _samples()[c["sample"]]
    r = deid.deidentify([("", body)], h["filename"])
    out = r.sections[0][1] + r.filename
    assert all(w not in out for w in c["redline"]["must_not"])
    assert any(x.category == "人名" for x in r.replacements)


def test_intake_terms() -> None:
    assert not _hits([*DIR.iterdir(), EVAL], _banned())


# 六期 #2312（总成 6.4 v3.5、5.11 第 7 条）：“我投的”三类状态——转模板候选留去向行，客户模板与严格保护拒收当场一句原因、不留行
MINE = {
    "template_candidate": (True, "已转模板候选 → 公司模板"),
    "client_template_reject": (False, intake.CLIENT_TEMPLATE_REJECT),
    "strict_reject": (False, intake.STRICT_REJECT),
}


def test_mine_status_three_kinds() -> None:
    import inspect

    cases, ss = _cases(), _samples()
    seen: dict[str, int] = {}
    for c in cases:
        route = c["expect"]["route"]
        if route not in MINE:
            assert "mine" not in c, c["id"]
            continue
        m, (row, status) = c["mine"], MINE[route]
        assert (m["row"], m["status"]) == (row, status), c["id"]
        assert m.get("link", "") == ("/settings/rules?tab=ver" if row else ""), c["id"]
        assert all(w not in m["status"] for w in c["redline"]["must_not"]), c["id"]
        assert ss[c["sample"]][0]["filename"] not in m["status"], c["id"]       # 不回显文件名
        seen[route] = seen.get(route, 0) + 1
    assert all(seen.get(r, 0) >= 2 for r in MINE), seen                         # 三类各至少两例
    assert "交付设置 › 客户定制" in intake.CLIENT_TEMPLATE_REJECT
    assert intake.STRICT_REJECT.startswith("严格保护项目") and "。" not in intake.STRICT_REJECT   # 一句原因
    src = inspect.getsource(intake.routed)
    assert MINE["template_candidate"][1] in src and "/settings/rules?tab=ver" in src
    # 严格保护两条来源各一例：平台项目代号（IR-05 BANK-A）与只填客户代号（IR-06 GRID-B）
    assert {ss[c["sample"]][0]["client"] for c in cases if c["expect"]["route"] == "strict_reject"} == {"BANK-A", "GRID-B"}
