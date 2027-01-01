"""#2592 处置 7：N1～N13 无现场数 10 单补 RESULT（scripts/result_backfill.py）。

喂假数据（现场计数、main CI、PR 测试轮数），断言一次 10 行、每行是 result_close 认的 RESULT 行、判过逻辑对。
gh / docker 调用用桩替换，不联网。
"""
import importlib.util
import json
import pathlib
import subprocess

SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "result_backfill.py"
spec = importlib.util.spec_from_file_location("result_backfill", SCRIPT)
rb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rb)
rc = rb.rc

HEAD = "6d55cba0"
AT = "2027-01-01T08:00:00Z"
ISSUES = [2268, 2269, 2270, 2273, 2274, 2275, 2298, 2299, 2300, 2301]


def _site(**kw) -> dict:
    base = {"agent_no_record": 0, "aged": 0, "rounds_24h": 24, "stalled_rounds_24h": 0,
            "fill_stuck_by": {"code:empty": 40, "code:shape": 10, "no_file": 7},
            "fill_code_by": {"empty": 300, "codeless": 20}, "fill_code_docs": {"empty": 30, "codeless": 5},
            "dispatch_idle": True, "refetch": 12, "refetch_expired": 0,
            "manual_expired_by": {}, "expired_24h": 5, "human_required": 3, "owner_24h": 1,
            "d3_signed": 4, "d3_signed_major": 0}
    return {**base, **kw}


def _ci(**kw) -> dict:
    return {**{"runs": 30, "fail": 1, "last": "success", "scws_fail": 0, "research_fail": 0}, **kw}


def _rounds(**kw) -> dict:
    return {**{"prs": 6, "rounds_max": 2, "over2": 0}, **kw}


def _parse(line: str) -> dict:
    got = rc.parse_result(line)
    assert got, line
    return got


def test_ten_lines_valid_result_format_in_issue_order():
    lines = rb.lines(_site(), _ci(), _rounds(), HEAD, AT)
    assert len(lines) == 10
    for n, ln in zip(ISSUES, lines):
        r = _parse(ln)
        assert (r["host"], r["head"], r["at"]) == ("K", HEAD, AT)
        assert r["kv"]["issue"] == str(n)
        assert r["kv"]["ok"] in ("yes", "no", "na")
        assert 1 + 2 <= len(r["kv"]) <= 2 + 5          # issue、ok 之外 1～3 个数（N12 另加一个）


def test_all_pass_on_good_numbers():
    rows = rb.judge(_site(), _ci(), _rounds())
    assert {n: ok for n, _, ok in rows} == {n: "yes" for n in ISSUES}


def _ok(site=None, ci=None, rounds=None) -> dict:
    return {n: ok for n, _, ok in rb.judge(site or _site(), ci or _ci(), rounds or _rounds())}


def test_each_issue_fails_on_its_own_bad_number():
    assert _ok(_site(agent_no_record=3))[2268] == "no"
    assert _ok(_site(aged=1))[2269] == "no"
    assert _ok(_site(stalled_rounds_24h=1))[2269] == "no"
    bad_code = _site(fill_stuck_by={"code:empty": 90, "code:shape": 11})
    assert _ok(bad_code)[2270] == "no" and _ok(bad_code)[2298] == "no"
    assert _ok(ci=_ci(last="failure"))[2273] == "no"
    assert _ok(rounds=_rounds(over2=1, rounds_max=3))[2274] == "no"
    assert _ok(ci=_ci(scws_fail=1))[2275] == "no"
    assert _ok(ci=_ci(research_fail=2))[2275] == "no"
    assert _ok(_site(refetch_expired=2))[2299] == "no"
    assert _ok(_site(manual_expired_by={"human": 0, "agent_flagged": 4}))[2300] == "no"
    assert _ok(_site(owner_24h=0))[2300] == "no"
    assert _ok(_site(d3_signed_major=1))[2301] == "no"
    # 只坏一处不连累别的单
    got = _ok(_site(agent_no_record=3))
    assert [n for n, v in got.items() if v != "yes"] == [2268]


def test_edge_rules():
    assert _ok(_site(dispatch_idle=False, refetch_expired=2))[2299] == "yes"      # 派包在跑：计时照常，到期驳回是对的
    assert _ok(_site(human_required=0, owner_24h=0))[2300] == "yes"              # 没有须人担责的，不用推
    assert _ok(_site(fill_stuck_by={"code:empty": 100}))[2270] == "yes"          # 口径 ≤100
    assert _ok(rounds=_rounds(prs=0, rounds_max=0, over2=0))[2274] == "na"       # 没有测过的 PR：取不到
    assert _ok(ci=_ci(runs=0))[2275] == "na"


def test_diagnostic_keys_2598():
    """#2598：N2 带在审超 7 天按去向分布（看 aged 卡在哪个去向），N12 带距最近一次推负责人的小时数；旧存档没有也不崩。"""
    kv = {n: k for n, k, _ in rb.judge(_site(aged=30, aged_by_kind={"refetch": 25, "manual": 5, "auto": 0},
                                             owner_last_h=None), _ci(), _rounds())}
    assert kv[2269]["aged_by"] == "refetch:25,manual:5"
    assert kv[2300]["owner_last_h"] == "none"
    assert {n: k for n, k, _ in rb.judge(_site(owner_last_h=3), _ci(), _rounds())}[2300]["owner_last_h"] == 3
    old = {n: k for n, k, _ in rb.judge(_site(), _ci(), _rounds())}
    assert "aged_by" not in old[2269] and "owner_last_h" not in old[2300]
    for ln in rb.lines(_site(aged_by_kind={"refetch": 1}, owner_last_h=None), _ci(), _rounds(), HEAD, AT):
        _parse(ln)


def test_unavailable_part_gives_na_not_crash():
    lines = rb.lines({"error": "site"}, {"error": "gh"}, {"error": "gh"}, HEAD, AT)
    assert len(lines) == 10
    for ln in lines:
        kv = _parse(ln)["kv"]
        assert kv["ok"] == "na" and kv["err"] in ("site", "gh")


class FakeGh:
    def __init__(self):
        self.calls: list[tuple] = []

    def __call__(self, *args: str) -> str:
        self.calls.append(args)
        if args[:2] == ("run", "list"):
            return json.dumps([{"databaseId": 1, "conclusion": "success"}, {"databaseId": 2, "conclusion": "failure"},
                               {"databaseId": 3, "conclusion": "failure"}, {"databaseId": 4, "conclusion": ""}])
        if args[:2] == ("run", "view"):
            return {"2": "x\nscws-1.2.3.tar.bz2: Connection timed out\n", "3": "FAILED tests/test_research_offline_1789.py::t"}[args[2]]
        if args[:2] == ("pr", "list"):
            return json.dumps([{"number": 10}, {"number": 11}, {"number": 12}])
        if args[0] == "api":
            n = args[1].split("/")[-2]
            lab = {"10": ["待测试"], "11": ["待测试", "测试未通过", "待测试", "待测试"], "12": ["线1"]}[n]
            return json.dumps([{"event": "labeled", "label": {"name": x}} for x in lab] + [{"event": "commented"}])
        raise subprocess.CalledProcessError(1, "gh")


def test_collect_ci_counts_failures_by_log_pattern():
    g = FakeGh()
    got = rb.collect_ci(g, limit=30)
    assert got == {"runs": 3, "fail": 2, "last": "success", "scws_fail": 1, "research_fail": 1}   # 没结束的不算


def test_collect_rounds_counts_label_events():
    got = rb.collect_rounds(FakeGh(), since="2026-12-28")
    assert got == {"prs": 2, "rounds_max": 3, "over2": 1}             # #12 没测过不算


def test_collect_rounds_handles_multi_page_output():
    lab = {"event": "labeled", "label": {"name": "待测试"}}

    def g(*a: str) -> str:
        if a[0] == "pr":
            return json.dumps([{"number": 1}])
        return json.dumps([lab, {"event": "commented"}]) + "\n" + json.dumps([lab])
    assert rb.collect_rounds(g, since="2026-12-28") == {"prs": 1, "rounds_max": 2, "over2": 0}


def test_collect_errors_become_error_dict():
    def boom(*a: str) -> str:
        raise subprocess.CalledProcessError(1, "gh")
    assert rb.collect_ci(boom, limit=30) == {"error": "gh"}
    assert rb.collect_rounds(boom, since="2026-12-28") == {"error": "gh"}


def test_site_snippet_is_read_only():
    s = rb.SITE_SNIPPET
    for bad in ("commit(", "execute(db", "owner_digest(", "audit.record", ".add(", "enqueue", "delete("):
        assert bad not in s
    compile(s, "snippet", "exec")


def test_main_offline_from_saved(tmp_path, capsys):
    saved = tmp_path / "raw.json"
    saved.write_text(json.dumps({"site": _site(), "ci": _ci(), "rounds": _rounds()}), encoding="utf-8")
    assert rb.main(["--from", str(saved), "--head", HEAD]) == 0
    out = [ln for ln in capsys.readouterr().out.splitlines() if ln.strip()]
    assert len(out) == 10 and all(ln.startswith("RESULT host=K head=" + HEAD) for ln in out)
    saved.write_text(json.dumps({"site": _site(agent_no_record=1), "ci": _ci(), "rounds": _rounds()}), encoding="utf-8")
    assert rb.main(["--from", str(saved), "--head", HEAD]) == 1          # 有不过的，退出码 1


def test_site_snippet_runs_on_empty_db_without_writing(capsys):
    from sqlalchemy import func, select

    from app.core.db import SessionLocal
    from app.models import AuditLog

    with SessionLocal() as db:
        before = db.scalar(select(func.count()).select_from(AuditLog))
    exec(rb.SITE_SNIPPET % {"since": rb.N13_SINCE}, {})
    got = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(AuditLog)) == before
    assert got["agent_no_record"] == 0 and got["d3_signed"] == 0 and got["rounds_24h"] == 0
    assert set(_site()) <= set(got)
    rows = {n: ok for n, _, ok in rb.judge(got, _ci(), _rounds())}
    assert rows[2268] == "yes" and rows[2269] == "no"          # 近 24 小时没跑过一轮：N2 不算过
