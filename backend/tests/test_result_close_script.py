"""#2350 按结果结单的脚本强制（M1～M3）：PR 正文拦 Closes、日报连续达标才关、人手关的重开、RESULT 首行。

scripts/result_close.py 只用标准库，gh 调用用桩替换，不联网。
"""
import importlib.util
import json
import pathlib
import subprocess

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "result_close.py"
spec = importlib.util.spec_from_file_location("result_close", SCRIPT)
rc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rc)

HEAD = "35d817d7"


def _rep(day: str, pub: int = 250, review_stock: int = 100) -> dict:
    flows = {s: {"in": 1, "out": 1, "stock": 1} for s in ("collect", "ingest", "review", "sample", "publish")}
    flows["publish"]["out"] = pub
    flows["review"]["stock"] = review_stock
    return {"day": day, "flows": flows, "stalled_6h": []}


class FakeGh:
    def __init__(self, issues: dict[int, dict]):
        self.issues = issues
        self.calls: list[tuple] = []

    def __call__(self, *args: str) -> str:
        self.calls.append(args)
        if args[:2] == ("issue", "view"):
            n = int(args[2])
            if n not in self.issues:
                raise subprocess.CalledProcessError(1, "gh")
            return json.dumps(self.issues[n])
        if args[:2] == ("issue", "list"):
            state = args[args.index("--state") + 1]
            want = args[args.index("--label") + 1] if "--label" in args else None
            return json.dumps([it for it in self.issues.values() if it.get("state", "open") == state
                               and (want is None or want in rc.labels_of(it))])
        return ""

    def did(self, verb: str) -> list[int]:
        return [int(c[2]) for c in self.calls if c[:2] == ("issue", verb)]


def _issue(n: int, *labels: str, **kw) -> dict:
    return {"number": n, "title": kw.pop("title", "虚拟单"), "labels": [{"name": x} for x in labels], **kw}


# ---------- M1 ----------
def test_closing_refs_only_close_words():
    body = "改了什么\nCloses #12\nfixes: #13\nResolved owner/repo#14\nRefs #15\ndiscloses #16\n#17"
    assert rc.closing_refs(body) == [12, 13, 14]


def test_guard_blocks_closes_on_result_issue_but_allows_refs():
    g = FakeGh({1: _issue(1, rc.LABEL), 2: _issue(2, "线1")})
    assert rc.guard("Closes #1\nCloses #2\nCloses #999", g) == [1]       # 999 不是 issue（如 PR 号）不算
    assert rc.guard("Refs #1\nCloses #2", g) == []


def test_guard_cli_exit_code(tmp_path, monkeypatch):
    g = FakeGh({1: _issue(1, rc.LABEL)})
    monkeypatch.setattr(rc, "gh", g)
    monkeypatch.setattr(rc.guard, "__defaults__", (g,))
    monkeypatch.setenv("PR_BODY", "Fixes #1")
    assert rc.main(["guard"]) == 1
    monkeypatch.setenv("PR_BODY", "Refs #1")
    assert rc.main(["guard"]) == 0


def test_should_tag_by_label_or_title():
    assert rc.should_tag(_issue(1, "试用机"))
    assert rc.should_tag(_issue(2, "线1", title="知识积压：近 24h 新发布不足"))
    assert rc.should_tag(_issue(3, title="环境 K 夜间停摆"))
    assert not rc.should_tag(_issue(4, "线1", title="知识中心页面按钮"))
    assert not rc.should_tag(_issue(5, "测试机", rc.LABEL))


# ---------- M2 ----------
def test_criteria_parse():
    terms, days = rc.criteria("正文\n达标：publish.out>=200，review.stock 降\n连续：3 天\n")
    assert terms == [("publish", "out", ">=", 200), ("review", "stock", "降", None)] and days == 3
    assert rc.criteria("没写") == ([], 2)
    with pytest.raises(ValueError):
        rc.criteria("达标：发布很多")


def test_met_needs_two_consecutive_days():
    terms, days = rc.criteria("达标：publish.out>=200")
    assert rc.met([_rep("2026-12-28"), _rep("2026-12-27")], terms, days)[0]
    assert not rc.met([_rep("2026-12-28")], terms, days)[0]                               # 只有一天
    assert not rc.met([_rep("2026-12-28"), _rep("2026-12-27", pub=199)], terms, days)[0]   # 前一天不达标
    assert not rc.met([_rep("2026-12-28"), _rep("2026-12-26")], terms, days)[0]            # 日期不连续
    assert not rc.met([_rep("2026-12-28"), _rep("2026-12-27")], [], days)[0]               # 没写达标行不关


def test_met_down_compares_previous_day():
    terms, days = rc.criteria("达标：publish.out>=200、review.stock 降")
    ok = [_rep("2026-12-28", review_stock=80), _rep("2026-12-27", review_stock=90), _rep("2026-12-26", review_stock=100)]
    assert rc.met(ok, terms, days)[0]
    flat = [_rep("2026-12-28", review_stock=90), _rep("2026-12-27", review_stock=90), _rep("2026-12-26", review_stock=100)]
    assert not rc.met(flat, terms, days)[0]
    assert not rc.met(ok[:2], terms, days)[0]                                             # “降”要多一天


def test_close_due_closes_only_met_issue_with_result_comment():
    g = FakeGh({1: _issue(1, rc.LABEL, body="达标：publish.out>=200"),
                2: _issue(2, rc.LABEL, body="达标：publish.out>=300"),
                3: _issue(3, rc.LABEL, body="环境类，没写达标行")})
    line = rc.result_line("K", HEAD, "2026-12-28T01:30:00Z", {"publish.out": 250})
    got = rc.close_due([_rep("2026-12-28"), _rep("2026-12-27")], line, g)
    assert [(n, ok) for n, ok, _ in got] == [(1, True), (2, False), (3, False)]
    assert g.did("close") == [1]
    comment = next(c for c in g.calls if c[:2] == ("issue", "close"))[-1]
    assert rc.parse_result(comment)                                                       # 关单评论首行就是 RESULT 行


def test_reopen_manual_close_without_result():
    res = rc.result_line("trial", HEAD, "2026-12-28T01:30:00Z", {"published24h": 210})
    g = FakeGh({1: _issue(1, rc.LABEL, state="closed", comments=[{"body": "已合并，完成"}]),
                2: _issue(2, rc.LABEL, state="closed", comments=[{"body": res + "\n达标"}]),
                3: _issue(3, rc.LABEL, state="closed", stateReason="NOT_PLANNED", comments=[]),
                4: _issue(4, "线1", state="closed", comments=[])})
    assert rc.reopen_manual(g) == [1]
    assert g.did("reopen") == [1]


# ---------- M3 ----------
def test_result_line_roundtrip_and_check():
    line = rc.result_line("K", HEAD, "2026-12-28T01:30:00Z", {"publish.out": 250, "stalled_6h": "无"})
    assert line == f"RESULT host=K head={HEAD} at=2026-12-28T01:30:00Z publish.out=250 stalled_6h=无"
    got = rc.parse_result("\n" + line + "\n{}")
    assert got["host"] == "K" and got["kv"]["publish.out"] == "250"
    assert rc.parse_result("近 24h 发布 250\n" + line) is None                             # 必须是首行
    assert rc.parse_result("RESULT host=X head=abc at=now a=1") is None
    with pytest.raises(ValueError):
        rc.result_line("dev", HEAD, "t", {"a": 1})


def test_fetch_then_close_reads_result_file(tmp_path, monkeypatch, capsys):
    src = tmp_path / "daily.json"
    src.write_text(json.dumps({"reports": [_rep("2026-12-28"), _rep("2026-12-27")]}), encoding="utf-8")
    monkeypatch.setattr("sys.stdin", src.open(encoding="utf-8"))
    assert rc.main(["fetch", "--host", "K", "--head", HEAD]) == 0
    out = tmp_path / "result.txt"
    out.write_text(capsys.readouterr().out, encoding="utf-8")
    assert rc.main(["check", str(out)]) == 0
    reports, res = rc.load_reports(str(out))
    assert res["kv"]["publish.out"] == "250" and res["kv"]["day"] == "2026-12-28" and len(reports) == 2
    assert rc.main(["check", str(src)]) == 1                                              # 纯 JSON 无 RESULT 首行
