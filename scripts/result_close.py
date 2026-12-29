#!/usr/bin/env python3
"""#2350 按结果结单的脚本强制（12-29 综合诊断处置第 6 条，负责人 12-29“同意！”；规则见 docs/测试交接规范.md 第 9 节）。

只用标准库；GitHub 操作都经 gh 命令（CI 里用 GITHUB_TOKEN，部署机用已登录的 gh）。
  M1 guard   PR 正文对带标签“按结果结单”的 issue 写 Closes / Fixes / Resolves 就失败（只能写 Refs）。
             CI：.github/workflows/result-guard.yml，PR 打开、编辑、推送时跑。
     tag     给知识、环境、测试机、试用机类的打开单补上标签（默认只列出，--apply 才打）。
  M2 close   读 kb-flow --daily 的日报（审计 kb.flow_daily，#2272），单上“达标：”行的条件连续 2 天成立才 gh issue close；
     reopen  带标签的单被人手关掉（没有任何一条评论以 RESULT 行开头）就重开；按“不计划做”关的（重复、作废）不动。
     daily   tag --apply + close + reopen，部署机每天跑一次（scripts/result_daily.sh）。
  M3 fetch   读 kb-flow --daily --json，首行输出 RESULT host=<K|trial> head=<提交> at=<时间> 键=值，其后原样输出 JSON。
     check    台账：文件（或评论正文）首个非空行是 RESULT 行才算有现场数，返回 0；否则返回 1。
“达标：”行写法（一行，条件用逗号或顿号分隔，全部成立才算当天达标）：
  达标：publish.out>=200，review.stock 降
  环节.键 是 kb-flow 的 STAGES（collect ingest review sample publish）与 in / out / stock / manual；
  比较符 >= <= > < ==；“降”= 当天比前一天小（要多一天日报）。可另写“连续：3 天”改天数，默认 2。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import date, datetime, timezone
from typing import Any, Callable

LABEL = "按结果结单"
DEFAULT_DAYS = 2
TAG_LABELS = ("测试机", "试用机")
TAG_TITLE = re.compile(r"知识(积压|生产|产出|流水线|发布量)|环境 ?K|日产出|现场数")
RESULT_RE = re.compile(r"^RESULT host=(K|trial) head=([0-9a-f]{7,40}) at=(\S+)((?: [^\s=]+=\S+)+)$")
CLOSE_RE = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b\s*:?\s+(?:[\w.-]+/[\w.-]+)?#(\d+)", re.I)
CRIT_LINE = re.compile(r"^\s*达标[：:]\s*(.+)$", re.M)
DAYS_LINE = re.compile(r"^\s*连续[：:]\s*(\d+)\s*天", re.M)
TERM_RE = re.compile(r"^(\w+)\.(\w+)\s*(?:(>=|<=|==|>|<)\s*(-?\d+)|(降))$")
OPS: dict[str, Callable[[int, int], bool]] = {">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b,
                                             ">": lambda a, b: a > b, "<": lambda a, b: a < b, "==": lambda a, b: a == b}
MARK = "<!-- result-close -->"

Gh = Callable[..., str]


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True, encoding="utf-8").stdout


# ---------- M3：RESULT 行 ----------
def result_line(host: str, head: str, at: str, kv: dict[str, Any]) -> str:
    if host not in ("K", "trial"):
        raise ValueError("host 只能是 K 或 trial")
    if not kv:
        raise ValueError("RESULT 行至少要一个 键=值")
    pairs = " ".join(f"{k}={str(v).replace(' ', '_')}" for k, v in kv.items())
    line = f"RESULT host={host} head={head} at={at} {pairs}"
    if not RESULT_RE.match(line):
        raise ValueError(f"RESULT 行格式不对：{line}")
    return line


def parse_result(text: str) -> dict[str, Any] | None:
    """首个非空行是 RESULT 行就返回 host / head / at / kv，否则 None。"""
    first = next((ln.strip() for ln in (text or "").splitlines() if ln.strip()), "")
    m = RESULT_RE.match(first)
    if not m:
        return None
    kv = dict(p.split("=", 1) for p in m.group(4).split())
    return {"host": m.group(1), "head": m.group(2), "at": m.group(3), "kv": kv}


def report_kv(report: dict[str, Any]) -> dict[str, Any]:
    kv: dict[str, Any] = {"day": report.get("day", "")}
    for stage, vals in (report.get("flows") or {}).items():
        for k, v in vals.items():
            kv[f"{stage}.{k}"] = v
    kv["stalled_6h"] = ",".join(report.get("stalled_6h") or []) or "无"
    return kv


# ---------- M1：PR 正文 ----------
def closing_refs(body: str) -> list[int]:
    return sorted({int(n) for n in CLOSE_RE.findall(body or "")})


def labels_of(issue: dict[str, Any]) -> set[str]:
    return {lb["name"] if isinstance(lb, dict) else str(lb) for lb in issue.get("labels") or []}


def guard(body: str, run: Gh = gh) -> list[int]:
    """返回 PR 正文里写了 Closes 的结果单号（应为空）。"""
    bad = []
    for n in closing_refs(body):
        try:
            got = json.loads(run("issue", "view", str(n), "--json", "number,labels"))
        except subprocess.CalledProcessError:
            continue                     # 不是 issue（如 PR 号）
        if LABEL in labels_of(got):
            bad.append(n)
    return bad


def should_tag(issue: dict[str, Any]) -> bool:
    names = labels_of(issue)
    return LABEL not in names and (bool(names & set(TAG_LABELS)) or bool(TAG_TITLE.search(issue.get("title") or "")))


# ---------- M2：判达标 ----------
def criteria(body: str) -> tuple[list[tuple[str, str, str, int | None]], int]:
    m = CRIT_LINE.search(body or "")
    if not m:
        return [], DEFAULT_DAYS
    terms = []
    for raw in re.split(r"[，,、；;]", m.group(1)):
        raw = raw.strip()
        if not raw:
            continue
        t = TERM_RE.match(raw)
        if not t:
            raise ValueError(f"达标条件看不懂：{raw}")
        stage, key, op, num, down = t.groups()
        terms.append((stage, key, "降" if down else op, None if down else int(num)))
    d = DAYS_LINE.search(body or "")
    return terms, int(d.group(1)) if d else DEFAULT_DAYS


def _val(report: dict[str, Any], stage: str, key: str) -> int | None:
    v = ((report.get("flows") or {}).get(stage) or {}).get(key)
    return int(v) if isinstance(v, (int, float)) else None


def met(reports: list[dict[str, Any]], terms: list[tuple[str, str, str, int | None]], days: int) -> tuple[bool, str]:
    """reports 按日期新到旧；最近 days 份日报要日期连续、每份都满足全部条件（“降”与前一天比）。"""
    if not terms:
        return False, "单上没写“达标：”行"
    rs = sorted(reports, key=lambda r: str(r.get("day")), reverse=True)
    need = days + (1 if any(op == "降" for _, _, op, _ in terms) else 0)
    if len(rs) < need:
        return False, f"日报只有 {len(rs)} 份，要 {need} 份"
    rs = rs[:need]
    ds = [date.fromisoformat(str(r["day"])) for r in rs]
    if any((ds[i] - ds[i + 1]).days != 1 for i in range(len(ds) - 1)):
        return False, "日报日期不连续：" + "、".join(str(d) for d in ds)
    for i in range(days):
        for stage, key, op, num in terms:
            v = _val(rs[i], stage, key)
            if v is None:
                return False, f"{rs[i]['day']} 日报没有 {stage}.{key}"
            if op == "降":
                prev = _val(rs[i + 1], stage, key)
                if prev is None or not v < prev:
                    return False, f"{rs[i]['day']} {stage}.{key}={v}，前一天 {prev}，没降"
            elif not OPS[op](v, int(num or 0)):
                return False, f"{rs[i]['day']} {stage}.{key}={v}，未达 {op}{num}"
    return True, f"连续 {days} 天达标（{rs[days - 1]['day']}～{rs[0]['day']}）"


def load_reports(path: str) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """读 fetch 的输出（首行 RESULT、其后 JSON）或直接是 JSON。"""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    res = parse_result(text)
    body = text.split("\n", 1)[1] if res else text
    data = json.loads(body)
    return (data["reports"] if isinstance(data, dict) else data), res


def _list(run: Gh, state: str, fields: str) -> list[dict[str, Any]]:
    return json.loads(run("issue", "list", "--state", state, "--label", LABEL, "--limit", "200", "--json", fields))


def close_due(reports: list[dict[str, Any]], result: str, run: Gh = gh, apply: bool = True) -> list[tuple[int, bool, str]]:
    out = []
    for it in _list(run, "open", "number,body"):
        try:
            terms, days = criteria(it.get("body") or "")
        except ValueError as e:
            out.append((it["number"], False, str(e)))
            continue
        ok, why = met(reports, terms, days)
        out.append((it["number"], ok, why))
        if ok and apply:
            run("issue", "close", str(it["number"]), "--comment", f"{result}\n\n{MARK}按结果结单脚本：{why}，自动关闭。")
    return out


def reopen_manual(run: Gh = gh, apply: bool = True) -> list[int]:
    out = []
    for it in _list(run, "closed", "number,stateReason,comments"):
        if str(it.get("stateReason") or "").upper() == "NOT_PLANNED":
            continue
        if any(parse_result(c.get("body") or "") for c in it.get("comments") or []):
            continue
        out.append(it["number"])
        if apply:
            run("issue", "reopen", str(it["number"]), "--comment",
                f"{MARK}按结果结单脚本：本单带“{LABEL}”，关单前没有 RESULT 现场数（docs/测试交接规范.md 第 9 节），已重开。"
                "达标由每日脚本自动关；非日报类的结果，先贴一条首行为 RESULT 的评论再关。")
    return out


def tag_open(run: Gh = gh, apply: bool = False) -> list[int]:
    got = json.loads(run("issue", "list", "--state", "open", "--limit", "500", "--json", "number,title,labels"))
    nums = [it["number"] for it in got if should_tag(it)]
    if apply:
        for n in nums:
            run("issue", "edit", str(n), "--add-label", LABEL)
    return nums


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="#2350 按结果结单的脚本强制")
    sub = p.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("guard")
    g.add_argument("--body-file", help="PR 正文文件；不给就读环境变量 PR_BODY")
    t = sub.add_parser("tag")
    t.add_argument("--apply", action="store_true")
    f = sub.add_parser("fetch")
    f.add_argument("--host", required=True, choices=("K", "trial"))
    f.add_argument("--head", required=True)
    for name in ("close", "daily"):
        c = sub.add_parser(name)
        c.add_argument("--reports", required=True, help="fetch 的输出文件")
        c.add_argument("--dry-run", action="store_true")
    sub.add_parser("reopen").add_argument("--dry-run", action="store_true")
    sub.add_parser("check").add_argument("file", help="取数输出或评论正文；- 读标准输入")
    a = p.parse_args(argv)

    if a.cmd == "guard":
        body = open(a.body_file, encoding="utf-8").read() if a.body_file else os.environ.get("PR_BODY", "")
        bad = guard(body)
        for n in bad:
            print(f"::error::#{n} 带标签“{LABEL}”：PR 正文只能写 Refs #{n}，不能写 Closes / Fixes / Resolves"
                  "（结果达标由每日脚本关单，docs/测试交接规范.md 第 9 节）")
        print("按结果结单检查：" + ("不通过" if bad else "通过"))
        return 1 if bad else 0
    if a.cmd == "tag":
        nums = tag_open(apply=a.apply)
        print(("已补标签：" if a.apply else "应补标签：") + ("、".join(f"#{n}" for n in nums) or "无"))
        return 0
    if a.cmd == "fetch":
        data = json.loads(sys.stdin.read())
        reports = data["reports"] if isinstance(data, dict) else data
        if not reports:
            print("没有日报（kb.flow_daily），取不到现场数", file=sys.stderr)
            return 1
        latest = max(reports, key=lambda r: str(r.get("day")))
        at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        print(result_line(a.host, a.head, at, report_kv(latest)))
        print(json.dumps(data, ensure_ascii=False))
        return 0
    if a.cmd == "check":
        text = sys.stdin.read() if a.file == "-" else open(a.file, encoding="utf-8").read()
        res = parse_result(text)
        print(("有现场数：" + json.dumps(res, ensure_ascii=False)) if res else "无现场数（首行不是 RESULT 行）")
        return 0 if res else 1
    apply = not a.dry_run
    if a.cmd == "daily":
        nums = tag_open(apply=apply)
        print("补标签：" + ("、".join(f"#{n}" for n in nums) or "无"))
    if a.cmd in ("close", "daily"):
        reports, res = load_reports(a.reports)
        if not res:
            print("日报文件首行不是 RESULT 行，不关单", file=sys.stderr)
            return 1
        for n, ok, why in close_due(reports, text_of(res), apply=apply):
            print(f"#{n} {'关单' if ok else '保持打开'}：{why}")
    if a.cmd in ("reopen", "daily"):
        nums = reopen_manual(apply=apply)
        print("重开：" + ("、".join(f"#{n}" for n in nums) or "无"))
    return 0


def text_of(res: dict[str, Any]) -> str:
    return result_line(res["host"], res["head"], res["at"], res["kv"])


if __name__ == "__main__":
    sys.exit(main())
