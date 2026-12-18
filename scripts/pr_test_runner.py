#!/usr/bin/env python3
"""测试机 PR 调度：GitHub 标签驱动，每个 PR 一个一次性 Claude Code 会话（决策记录 2026-11-23）。

用法（测试机，cron 每 15 分钟一次即可，脚本本身不常驻）。环境目录会被切到各 PR 分支，
所以先把脚本拷到 ~/pr-runner/ 再跑，更新时从 main 重新拷：
    mkdir -p ~/pr-runner && git -C ~/consult-platform show origin/main:scripts/pr_test_runner.py > ~/pr-runner/pr_test_runner.py
    */15 * * * * python3 ~/pr-runner/pr_test_runner.py >> ~/pr-runner/cron.log 2>&1

每次运行：
1. 收尾：检查各环境上次启动的会话是否结束；结束了就核对 PR 上是否已有结论评论和新标签，
   发一行群通知（NOTIFY_CMD），没产出结论的记失败，连续两次失败留给人看。
2. 派单：`gh pr list --label 待测试`，按环境空闲情况每个空闲环境领一单，后台起本脚本的 --run-one（日志落文件），本脚本立即退出。
3. --run-one（token 优化，负责人 2026-11-24）：先由脚本跑 pr_test.sh（冒烟、迁移头、数据保护、PR 测试机命令块）。
   - 全部通过、“怎么测”里没有人工核对、真实模型、浏览器类项、也没有复核说明：脚本直接贴“测试通过”评论、换标签，不起模型会话；
   - 环境问题未测：脚本贴 summary、不换标签，不起会话；
   - 其余（有失败、需人工判断）：才起一次性会话（默认 `claude -p`，可用 RUNNER_AGENT_CMD 换成 OpenClaw 等），
     只给 summary 路径、“怎么测”段、复核说明和失败日志 tail -50。

群会话只收一行结论，不在群会话里跑测试；大输出只进日志文件。
环境变量（都可不设）：
    RUNNER_HOME     状态与日志目录，默认 ~/pr-runner
    RUNNER_MODEL    模型名，替换命令模板里的 {model}。默认 sonnet 只对默认的 claude 命令有意义；
                    测试机用 DeepSeek 时按 OpenClaw 里配置的模型名设（如 deepseek/deepseek-chat），不要依赖默认值
    RUNNER_TIMEOUT  单 PR 最长分钟数，默认 150
    RUNNER_ENVS     启用的环境，默认 A,B,C,D
    RUNNER_AGENT_CMD 起一次性测试会话的命令模板，默认用 claude -p。可用占位符（按空格拆分后逐段替换，
                    每个占位符保持为一个参数）：{prompt} 提示词全文、{prompt_file} 提示词文件、
                    {session} 本单会话名 pr<号>-<提交前 7 位>（同一提交重试复用同一会话）、{model} RUNNER_MODEL。
                    例（OpenClaw，每单新会话）：openclaw agent --session-id {session} --message {prompt}
                    测试机实际用 DeepSeek（经 OpenClaw），必须配：RUNNER_AGENT_CMD="openclaw agent --session-id {session}
                    --message {prompt} --json" 与 RUNNER_MODEL=<OpenClaw 里的 DeepSeek 模型名>；默认的 claude 命令在测试机不可用。
                    用量读取兼容 OpenAI/DeepSeek 字段（prompt_tokens、completion_tokens、prompt_cache_hit_tokens、
                    prompt_cache_miss_tokens）和 Claude 字段；读不到用量时 STATS 行标“未读到用量”，只按调用次数上限 RUNNER_MAX_CALLS 兜底。
                    提示词固定前缀（规则）在前、每单变量在后，利于缓存命中；usage.csv 记缓存命中/未命中，--usage-summary 输出命中率
    RUNNER_CTX_MAX  单次调用总上下文上限（输入 + 缓存，token），默认 30000：超限立即结束本会话，
                    PR 仍是“待测试”就开新会话只带 summary.md 接着测（负责人 2026-11-25 费用要求，#450）。
                    要读到用量，代理命令须输出逐次调用 usage 的 JSON 行（默认 claude -p 已加 stream-json）
    RUNNER_MAX_SESSIONS 一单最多换几次会话，默认 3
    RUNNER_MAX_CALLS 一单（所有会话合计）最多几次模型调用，默认 60：用完立即结束会话、不再换会话，
                    已写入 summary 的部分结论照贴评论（负责人 2026-11-25“2同意”）。0 表示不限。
                    只对输出逐次 usage JSON 行的代理生效；读不到用量时 STATS 行标“未读到逐次用量”
    RUNNER_TOKEN_BUDGET 一单（所有会话合计）token 预算（输入 + 缓存 + 输出），默认 2000000：每个会话结束后
                    读整段输出里的汇总 usage（claude 的 result 行、OpenClaw --json 的最终 JSON）累加，超预算
                    不再换会话、按“额度用完”处理不自动重派。OpenClaw 只给整单汇总用量，逐次上限对它不生效，
                    靠本项和 --timeout 兜底；模板须带 --json 才读得到（#452 后测试机核对，11-25）。0 表示不限
    RUNNER_TOOL_OUTPUT_MAX 单次工具输出字符上限，默认 4000：写进提示词，并作为 BASH_MAX_OUTPUT_LENGTH
                    传给 claude；模板里可用 {tool_max} 传给其他代理（OpenClaw 无单次工具输出硬上限配置项）
    RUNNER_SETSID   默认 1：会话进程放进独立进程组，超时整组停掉。WSL 调 Windows 程序时 setsid 会让互操作超时，设 0
    PR_RECHECK_ONLY 默认 1：PR 上最近一次测试结论之后有“复核说明”时只测点名项（冒烟、迁移头、数据保护照跑不可裁；
                    PR 命令块只跑点名的；点名项无人工/真实模型项则不起会话）。设 0 恢复全量
    RUNNER_GH       gh 命令（默认 gh）。WSL 上 PATH 先命中 Windows 版 gh.exe 会在 WSL 路径下失败，设成 /usr/local/bin/gh
    RUNNER_GH_TIMEOUT 单次 gh 调用最长秒数，默认 120；超时或被信号杀掉（rc<0）按失败算（#1294）
    RUNNER_GH_RETRIES gh 失败后再试几次，默认 2（间隔 RUNNER_GH_BACKOFF 秒递增，默认 5）；仍失败则该单记
                    “环境问题未测”、释放环境、只通知一次，不自动重派（#1294）
    RUNNER_STALL_MIN 卡死判定分钟数，默认 45：本单日志目录里所有文件超过这么久没有任何增长视为卡死，
                    整组停掉、释放环境、PR 评论并通知“环境问题未测”（#1294：gh 挂起 3 天占住槽位）
    RUNNER_USAGE_CSV 每单记账文件，默认 $RUNNER_HOME/usage.csv；字段：时间,PR,环境,结论,是否起会话,调用次数,输入token,输出token,耗时秒。
                    汇总：python3 pr_test_runner.py --usage-summary [YYYY-MM-DD]（按天聚合，不写日期给全部天），供每日静默汇总
                    基线：python3 pr_test_runner.py --usage-baseline [天数，默认 7]（近 N 天合计、0 token 直跑占比、
                    每会话单均与单单峰值、额度用完单数，对照当前上限；测试助手导出作调上限的基线，A254）
    RUNNER_STEP_TIMEOUT test-plan 每条命令最长秒数，默认 900
    RUNNER_FLAKY_RETRY 失败自动重跑次数，默认 1（偶发判定）；0 关闭
    NOTIFY_CMD      发群通知的命令，消息作为最后一个参数追加；须“直接发群消息”而不是回复某条消息
"""
from __future__ import annotations

import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

HOME = Path.home()
ENVS: dict[str, dict[str, str]] = {
    "A": {"dir": str(HOME / "consult-platform"), "web": "8180"},
    "B": {"dir": str(HOME / "cp-test-b"), "web": "8280"},
    "C": {"dir": str(HOME / "cp-test-c"), "web": "8380"},
    "D": {"dir": str(HOME / "cp-test-d"), "web": "8480"},
}
# 开发线 2 的 PR（content/ 分支或带“线2”标签）优先 B、D，其余优先 A、C（测试交接规范开头的表）
LINE2_ORDER = ["B", "D", "A", "C"]
LINE1_ORDER = ["A", "C", "B", "D"]

RUNNER_HOME = Path(os.environ.get("RUNNER_HOME", str(HOME / "pr-runner")))
STATE = RUNNER_HOME / "state.json"
MODEL = os.environ.get("RUNNER_MODEL", "sonnet")
TIMEOUT_MIN = int(os.environ.get("RUNNER_TIMEOUT", "150"))
ENABLED = [e.strip() for e in os.environ.get("RUNNER_ENVS", "A,B,C,D").split(",") if e.strip() in ENVS]
MAX_FAILS = 2
# 会话进程退出但代理网关侧那一轮可能仍在跑（CLI 与网关断连），此时不能释放环境
DETACHED_MARKS = ("may still be running this turn", "Lost the connection")
SETSID = os.environ.get("RUNNER_SETSID", "1") != "0"
CTX_MAX = int(os.environ.get("RUNNER_CTX_MAX", "30000"))
MAX_SESSIONS = int(os.environ.get("RUNNER_MAX_SESSIONS", "3"))
MAX_CALLS = int(os.environ.get("RUNNER_MAX_CALLS", "60"))
TOKEN_BUDGET = int(os.environ.get("RUNNER_TOKEN_BUDGET", "2000000"))
TOOL_OUTPUT_MAX = int(os.environ.get("RUNNER_TOOL_OUTPUT_MAX", "4000"))
RUNNER_AGENT_TMPL = os.environ.get("RUNNER_AGENT_CMD") or (
    "claude -p {prompt} --model {model} --dangerously-skip-permissions --output-format stream-json --verbose")
GH = os.environ.get("RUNNER_GH", "gh")
GH_TIMEOUT = int(os.environ.get("RUNNER_GH_TIMEOUT", "120"))
GH_RETRIES = int(os.environ.get("RUNNER_GH_RETRIES", "2"))
GH_BACKOFF = float(os.environ.get("RUNNER_GH_BACKOFF", "5"))
STALL_MIN = int(os.environ.get("RUNNER_STALL_MIN", "45"))
USAGE_CSV = Path(os.environ.get("RUNNER_USAGE_CSV") or str(RUNNER_HOME / "usage.csv"))
STEP_TIMEOUT = int(os.environ.get("RUNNER_STEP_TIMEOUT", "900"))
FLAKY_RETRY = int(os.environ.get("RUNNER_FLAKY_RETRY", "1"))
USAGE_FIELDS = ["时间", "PR", "环境", "结论", "是否起会话", "调用次数", "输入token", "输出token", "耗时秒",
                "缓存命中token", "缓存未命中token"]

# 提示词固定前缀在前、可变内容在后（DeepSeek 等按前缀命中缓存，命中的输入很便宜）：
# PROMPT_FIXED 只能用配置常量（gh、ctx_max、tool_max、max_calls），不得出现 PR 号、提交、路径等每单不同的内容。
PROMPT_FIXED = """你是测试机上的测试助手，这是一次性会话：只测下方“本单信息”里的那个 PR，测完即结束。
调度脚本已跑完 pr_test.sh（检出 PR 头提交、独立 compose 项目新库起整套、冒烟、迁移头、数据保护、PR 测试机命令块），
不要重跑这些步骤。摘要在本单日志目录的 summary.md，各项日志在该目录下，需要时只看 tail -50 / grep。

测试交接规范要点（全文 docs/测试交接规范.md，只读需要的节）：
- 回报写成 PR 评论，格式见规范第 3 节；结论只有 通过 / 不通过 / 环境问题未测，环境问题不判 PR 不通过。
- 真实模型评测、人工核对的多轮规则见第 5 节；会话与通信、评测预算见第 6 节。
- 红线：不出现真实客户信息，只用虚拟客户；日志与评论不记客户原文。

要做的事：
1. 有失败项：看对应日志 tail -50 定位原因，把一句话原因写进 summary.md 对应行的“说明”。
2. 补做“怎么测”里的人工核对项和真实模型评测，
   结果替换 summary.md 里“（待填）”行，改写首行总结论。额外 pytest 一律走 scripts/pytest_iso.sh
   （--repo <环境目录> --tag <环境>-<标签>，PostgreSQL 加 --pg），不要在环境目录里直接跑 pytest。
规则：
- 不改代码、不推送、不写数据库（只经平台接口和 app.cli）；需要清库、删数据卷先停下，评论里写明需要负责人决定。
- 命令输出一律重定向到日志目录下的文件，只用 tail -50 / grep 看；不用 tmux、screen、nohup、& 等后台方式。
- 同一项试两次不达预期就记现象、测下一项；数据保护或冒烟失败如实写，不为通过而改动。
- 禁止轮询：不 sleep 循环等待、不反复查状态；要等的事（CI、构建）由脚本命令自己等完，一次调用拿结论。
- 上限：单次调用上下文超 {ctx_max} token 调度脚本直接结束本会话、开新会话只带 summary.md 接着测；
  单次工具输出不超过 {tool_max} 字符（先落文件再 tail / grep）。
- 一单最多 {max_calls} 次模型调用（每次工具调用算一次），用完即被结束：先测最关键的项，每测完一项立即把结论追加进 summary.md，不要等最后一起写。
- 防上下文超限：每测完一项立刻把结果写进 summary.md；文件只按需 grep / 按行号读，不整份读入；
  觉得上下文快满时先发 PR 评论（已测项 + 未测项写“未测，会话上下文将满”）再结束。
- 结束前必须：`{gh} pr comment <PR号> --body-file - < <日志目录>/summary.md`（正文走标准输入，Windows 版 gh 读不到 WSL 路径）；再换标签
  `{gh} pr edit <PR号> --remove-label 待测试 --add-label 测试通过`（或 测试未通过）。
最后一行只输出：RESULT: 通过 / RESULT: 不通过 / RESULT: 环境问题未测 —— 一句话原因（环境问题未测时不换标签，只评论）。
"""

PROMPT_VAR = """
======== 本单信息（以下每单不同） ========
PR #{pr}，环境 {env}：目录 {dir}，网页端口 {web}。日志目录 {logdir}。头提交 {head}。
脚本结论：{verdict}。起会话的原因：{why}。服务{up}。

PR 描述“怎么测”段（全文 {logdir}/howto.md，超长时下面只给开头）：
{howto}
{recheck}
失败日志（{logdir}/failed.txt 末尾，无失败则为空）：
{failed}"""

PROMPT = PROMPT_FIXED + PROMPT_VAR

# 首个提示的长度上限（#438：PR 描述、复核说明、日志过长曾把 OpenClaw 会话一开始就撑爆）
PROMPT_MAX = 8000
HOWTO_MAX = 2500
RECHECK_MAX = 1500
FAILED_MAX = 1500

# “怎么测”里出现这些词说明需要模型或人判断；同一行带否定词（无、不需要、模拟模型即可）不算
HUMAN_RE = re.compile(r"人工核对|人工检查|人工确认|手动|需真实模型|需要真实模型|真实模型评测|浏览器|截图|界面核对"
                      r"|agent-eval|kb-eval|md 评测|D[1-8] ?评测")
NEG_RE = re.compile(r"[：:]\s*无|不需要|不需|无需|模拟模型即可|不涉及|免测")
HEAD_RE = re.compile(r"^\s*(#{1,6}\s|\*\*[^*]+\*\*[：:]?\s*$)")


def _level(line: str) -> int:
    t = line.lstrip()
    return len(t) - len(t.lstrip("#")) if t.startswith("#") else 7


def how_to_test(body: str) -> str:
    """PR 描述里“怎么测”一节（到下一个同级或更高级标题为止）；没有这一节返回空串。"""
    lines = body.splitlines()
    for k, ln in enumerate(lines):
        if "怎么测" in ln and HEAD_RE.match(ln):
            level, out = _level(ln), []
            for nxt in lines[k + 1:]:
                if HEAD_RE.match(nxt) and _level(nxt) <= level:
                    break
                out.append(nxt)
            return "\n".join(out).strip()
    return ""


RECHECK_ONLY = os.environ.get("PR_RECHECK_ONLY", "1") != "0"  # 默认开：命中复核说明只测点名项
CONCLUSION_RE = re.compile(r"测试(结论|结果)")
_MD_PREFIX = "#*>`@ 	-"


def _first_line(text: str) -> str:
    return next((ln.strip(_MD_PREFIX) for ln in text.splitlines() if ln.strip(_MD_PREFIX)), "")


def find_recheck(comments: list[dict]) -> str:
    """最近一次测试结论评论之后的最新“复核说明”全文；没有返回空串。

    评论按时间排序（gh 默认已排序，这里再按 createdAt 稳定排一次）。标题行以“复核说明”开头（容忍 #、**、引用、
    @ 前缀与“（第二轮）”等后缀）；测试结论评论里即便提到“复核说明”也不算复核说明。"""
    ordered = sorted(comments, key=lambda c: c.get("createdAt") or "")
    found = ""
    for c in ordered:
        body = c.get("body") or ""
        first = _first_line(body)
        if first.startswith("复核说明"):
            found = body
        elif CONCLUSION_RE.search(first[:20]):
            found = ""  # 这一轮已有结论，之前的复核说明作废
    return found


def command_blocks(body: str) -> list[str]:
    """PR 描述里“测试机命令”代码块（与 pr_test.sh 的提取规则一致）。"""
    pat = r"^[^\n]*测试机命令[^\n]*\n+```bash[^\n]*\n(.*?)\n```"
    return [m.group(1) for m in re.finditer(pat, body, re.S | re.M)]


def named_blocks(recheck: str, blocks: list[str]) -> list[int]:
    """复核说明点名的命令块序号（从 1 起）：写了“命令块 N”/“cmdN”，或块里的测试文件、模块名出现在复核说明里。
    一个都认不出来就返回全部（宁可多跑，不漏测）。"""
    hit = []
    for i, blk in enumerate(blocks, 1):
        if re.search(rf"命令块\s*{i}\b|\bcmd\s*{i}\b|块\s*{i}\b", recheck):
            hit.append(i)
            continue
        names = set(re.findall(r"[\w./-]*test_\w+(?:\.py)?|[\w./-]+\.py\b", blk))
        if any(n in recheck for n in names if len(n) >= 6):
            hit.append(i)
    return hit or list(range(1, len(blocks) + 1))


def needs_session(body: str, has_recheck: bool, recheck: str = "") -> str:
    """需要起模型会话的原因；返回空串表示脚本项全过即可直接出结论。

    有复核说明且 PR_RECHECK_ONLY 开启时以点名项为准：点名项里没有人工核对/真实模型/浏览器类项就不起会话。"""
    if has_recheck and RECHECK_ONLY and recheck:
        for ln in recheck.splitlines():
            m = HUMAN_RE.search(ln)
            if m and not NEG_RE.search(ln):
                return f"复核说明点名项含需判断项（{m.group(0)}）"
        return ""
    if has_recheck:
        return "PR 有复核说明，只测点名项"
    howto = how_to_test(body)
    if not howto:
        return "PR 描述没有“怎么测”一节"
    in_code = False
    for ln in howto.splitlines():
        if ln.strip().startswith("```"):
            in_code = not in_code
            continue
        m = None if in_code else HUMAN_RE.search(ln)
        if m and not NEG_RE.search(ln):
            return f"“怎么测”含需判断项（{m.group(0)}）"
    return ""


def finalize_summary(text: str) -> str:
    """脚本直接出结论时改写 summary：人工核对项填“无”，去掉“由测试助手补写”。"""
    text = text.replace("| | 人工核对项 | （待填） | |",
                        "| | 人工核对项 | 无 | “怎么测”无人工核对或真实模型项，调度脚本直接出结论、未起模型会话 |")
    return text.replace("人工核对项和真实模型评测由测试助手补写", "无人工核对项，调度脚本直接出结论")


def verdict_of(run_log: str) -> str:
    """pr_test.sh 输出里最后一条 RESULT 行的结论；没有 RESULT 行按环境问题处理。"""
    line = next((ln for ln in reversed(run_log.splitlines()) if ln.startswith("RESULT:")), "")
    return next((v for v in ("环境问题未测", "不通过", "通过") if line.startswith(f"RESULT: {v}")), "环境问题未测")



def _clip(text: str, limit: int, path: Path) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n……（已截断，全文见 {path}，按需 grep / 按行号读）"


def session_id(pr: int, head: str, logdir: Path) -> str:
    """每次派单一个新会话：同一提交重试若复用会话，上次超限的上下文会带过来（#438）。"""
    return f"pr{pr}-{head[:7]}-{logdir.name}"


def build_prompt(env: str, pr: int, head: str, logdir: Path, verdict: str, why: str, keep: str,
                 body: str, rechecks: list[str]) -> str:
    """组装首个提示：长段落全文落 logdir 文件，提示里只放截断摘要，总长不超过 PROMPT_MAX。"""
    cfg = ENVS[env]
    howto_full = how_to_test(body) or "（无）"
    hfile = logdir / "howto.md"
    hfile.write_text(howto_full, encoding="utf-8")
    recheck = ""
    if rechecks:
        rfile = logdir / "recheck.md"
        rfile.write_text(rechecks[-1], encoding="utf-8")
        recheck = (f"\n最新复核说明（以此为准，只测点名项；全文 {rfile}）：\n"
                   + _clip(rechecks[-1], RECHECK_MAX, rfile) + "\n")
    ffile = logdir / "failed.txt"
    failed = ""
    if ffile.exists():
        tail = "\n".join(ffile.read_text(encoding="utf-8", errors="replace").splitlines()[-50:])
        failed = tail[-FAILED_MAX:]
    prompt = PROMPT.format(
        pr=pr, env=env, dir=cfg["dir"], web=cfg["web"], head=head[:7], logdir=logdir, verdict=verdict, gh=GH,
        ctx_max=CTX_MAX, tool_max=TOOL_OUTPUT_MAX, max_calls=MAX_CALLS or "不限",
        why=why or "脚本项有失败，需定位原因",
        up="仍在线（KEEP_UP=1），会话结束后由调度脚本 down" if keep == "1" else "已 down，需要时自己 docker compose up -d",
        howto=_clip(howto_full, HOWTO_MAX, hfile), recheck=recheck, failed=failed)
    if len(prompt) > PROMPT_MAX:  # 兜底：仍超长就去掉失败日志和“怎么测”摘要，只留文件路径
        prompt = PROMPT.format(
            pr=pr, env=env, dir=cfg["dir"], web=cfg["web"], head=head[:7], logdir=logdir, verdict=verdict, gh=GH,
        ctx_max=CTX_MAX, tool_max=TOOL_OUTPUT_MAX, max_calls=MAX_CALLS or "不限",
            why=why or "脚本项有失败，需定位原因", up="见 docker compose ps",
            howto=f"（过长，见 {hfile}）", recheck=f"\n复核说明见 {logdir / 'recheck.md'}\n" if rechecks else "",
            failed=f"（见 {ffile}）")
    return prompt[:PROMPT_MAX]


CONTINUE = """你是测试机上的测试助手，PR #{pr}（环境 {env}，头提交 {head}）的第 {n} 个会话：
上一会话单次调用上下文超 {ctx_max} token，被调度脚本结束。不要重跑 pr_test.sh。
先 grep 看 {logdir}/summary.md（已测项结论在里面），只接着测仍是“（待填）”的项，测完一项立刻写回 summary.md；
“怎么测”全文 {logdir}/howto.md，首个会话的要做的事与规则在 {logdir}/prompt.txt，都只按需 grep / 按行号读。
规则同首个会话：不改代码、不推送、不写数据库；命令输出落 {logdir}/ 下文件只看 tail -50 / grep，
单次工具输出不超过 {tool_max} 字符。
结束前：`{gh} pr comment {pr} --body-file - < {logdir}/summary.md`，再换标签
`{gh} pr edit {pr} --remove-label 待测试 --add-label 测试通过`（或 测试未通过）。
最后一行只输出：RESULT: 通过 / RESULT: 不通过 / RESULT: 环境问题未测 —— 一句话原因。"""


def continue_prompt(env: str, pr: int, head: str, logdir: Path, n: int) -> str:
    return CONTINUE.format(pr=pr, env=env, head=head[:7], n=n, logdir=logdir, gh=GH,
                           ctx_max=CTX_MAX, tool_max=TOOL_OUTPUT_MAX, max_calls=MAX_CALLS or "不限")


def norm_usage(u: object) -> tuple[int, int, int, int] | None:
    """一个 usage 字典 -> (输入合计, 输出, 缓存命中, 缓存未命中)；兼容 OpenAI/DeepSeek 与 Claude 两种字段，不是 usage 返回 None。
    DeepSeek：prompt_tokens（= hit + miss）、completion_tokens、prompt_cache_hit_tokens、prompt_cache_miss_tokens；
    Claude：input_tokens（不含缓存）、cache_read_input_tokens、cache_creation_input_tokens、output_tokens。"""
    if not isinstance(u, dict):
        return None

    def num(k: str) -> int:
        v = u.get(k)
        return v if isinstance(v, int) and not isinstance(v, bool) else 0

    hit = num("prompt_cache_hit_tokens") or num("cache_read_input_tokens") or num("cache_read_tokens")
    miss = num("prompt_cache_miss_tokens")
    if "prompt_tokens" in u:
        tin = num("prompt_tokens")
        miss = miss or max(tin - hit, 0)
    else:
        fresh = num("input_tokens")
        tin = fresh + hit + num("cache_creation_input_tokens") + num("cache_write_tokens")
        miss = miss or tin - hit
    tout = num("completion_tokens") or num("output_tokens")
    if not (tin or tout):
        return None
    return tin, tout, hit, miss


def _line_obj(line: str) -> dict | None:
    line = line.strip()
    if not line.startswith("{"):
        return None
    try:
        obj = json.loads(line)
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


def _call_usage(obj: dict) -> tuple[int, int, int, int] | None:
    msg = obj.get("message")
    return norm_usage((msg.get("usage") if isinstance(msg, dict) else None) or obj.get("usage"))


def context_of(line: str) -> int | None:
    """代理输出的一行 JSON 里单次调用的总上下文（输入含缓存）；result 行是累计值，不算。"""
    obj = _line_obj(line)
    if obj is None or obj.get("type") == "result":
        return None
    u = _call_usage(obj)
    return u[0] if u else None


def call_of(line: str) -> bool:
    """这一行是否算一次模型调用/工具调用（读不到用量时按调用次数兜底限额）。"""
    obj = _line_obj(line)
    if obj is None or obj.get("type") == "result":
        return False
    return obj.get("type") in ("assistant", "tool_use", "tool_call", "function_call") or '"tool_use"' in line


def usage_detail(out: Path) -> tuple[int, int, int, int]:
    """整单 (输入合计, 输出, 缓存命中, 缓存未命中)。优先级：最终汇总（Claude 的 result 行、OpenClaw 末尾整段 JSON）
    > 逐次 usage 累加（同一 message id 只算一次）；两者不叠加，避免重复计。读不到返回全 0。"""
    try:
        lines = out.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return 0, 0, 0, 0
    for ln in reversed(lines):
        obj = _line_obj(ln)
        if obj and obj.get("type") == "result" and norm_usage(obj.get("usage")):
            return norm_usage(obj.get("usage"))  # type: ignore[return-value]
    for i in range(len(lines) - 1, -1, -1):
        if not lines[i].startswith("{"):
            continue
        text = "\n".join(lines[i:])
        try:
            obj, end = json.JSONDecoder().raw_decode(text)
        except ValueError:
            continue
        if "\n" not in text[:end]:
            continue  # 单行 JSON 按逐次 usage 处理，下面累加
        found = _find_usage(obj)
        if found:
            return found
    seen: set[str] = set()
    acc = [0, 0, 0, 0]
    for ln in lines:
        obj = _line_obj(ln)
        if not obj:
            continue
        u = _call_usage(obj)
        if not u:
            continue
        msg = obj.get("message")
        mid = (msg.get("id") if isinstance(msg, dict) else None) or obj.get("id")
        if isinstance(mid, str):
            if mid in seen:
                continue
            seen.add(mid)
        acc = [a + b for a, b in zip(acc, u)]
    return acc[0], acc[1], acc[2], acc[3]


def _find_usage(obj: object) -> tuple[int, int, int, int] | None:
    """JSON 对象里第一个 usage 字典（深度优先）。"""
    if isinstance(obj, dict):
        u = norm_usage(obj.get("usage"))
        if u:
            return u
        children = list(obj.values())
    elif isinstance(obj, list):
        children = obj
    else:
        return None
    for v in children:
        r = _find_usage(v)
        if r:
            return r
    return None


def session_usage(out: Path) -> int:
    """整单 token 合计（输入含缓存 + 输出）；读不到返回 0。"""
    tin, tout, _, _ = usage_detail(out)
    return tin + tout


def agent_env(base: dict) -> dict:
    return {**base, "BASH_MAX_OUTPUT_LENGTH": str(TOOL_OUTPUT_MAX)}


def _stop(proc: subprocess.Popen) -> None:
    try:
        if SETSID and hasattr(os, "killpg"):
            os.killpg(proc.pid, signal.SIGTERM)
        else:
            proc.terminate()
        proc.wait(timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        proc.kill()
        proc.wait()


def run_agent(cmd: list[str], cwd: str, env: dict, out: Path, cap: int, max_calls: int = 0) -> dict:
    """起一个代理会话，输出全部落 out；逐行读 usage，单次上下文超 cap 或调用满 max_calls 次立即结束会话。"""
    ctxs: list[int] = []
    calls = 0
    capped = call_capped = False
    with out.open("w", encoding="utf-8") as fh:
        proc = subprocess.Popen(cmd, cwd=cwd, env=env or None, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                                start_new_session=SETSID)
        assert proc.stdout is not None
        for line in proc.stdout:
            fh.write(line)
            fh.flush()
            c = context_of(line)
            if c is None and not call_of(line):
                continue
            calls += 1
            if c is not None:
                ctxs.append(c)
                if c > cap:
                    capped = True
                    _stop(proc)
                    break
            if max_calls and calls >= max_calls:  # 读不到用量时也按调用次数兜底
                call_capped = True
                _stop(proc)
                break
        proc.wait()
    return {"calls": calls, "max_ctx": max(ctxs, default=0),
            "avg_ctx": sum(ctxs) // len(ctxs) if ctxs else 0, "ctx_calls": len(ctxs), "capped": capped, "call_capped": call_capped}


def stats_line(total: dict) -> str:
    """STATS 行；读不到用量时醒目标出，并说明兜底：逐次用量缺失只能靠调用次数上限和整单预算。"""
    rate = f"，缓存命中率 {total['hit'] * 100 // (total['hit'] + total['miss'])}%" if total.get("hit") else ""
    line = (f"STATS: 会话 {total['sessions']} 个，调用 {total['calls']} 次，单次平均上下文 {total['avg_ctx']}，"
            f"最大 {total['max_ctx']}，整单用量 {total['tokens']} token{rate}")
    if not total["tokens"] and not total["ctx_calls"]:
        line += (f"  【!!! 未读到用量 !!!】代理输出没有 usage（须含 prompt_tokens/completion_tokens 或 Claude 字段），"
                 f"token 与上下文上限未生效，仅按调用次数上限 {MAX_CALLS or '不限'} 兜底")
    elif not total["ctx_calls"]:
        line += f"  【!!! 未读到逐次用量 !!!】逐次上限未生效，按整单预算 {TOKEN_BUDGET or '不限'} 与调用次数上限 {MAX_CALLS or '不限'} 兜底"
    return line


def agent_sessions(env: str, pr: int, head: str, logdir: Path, prompt: str) -> dict:
    """首个会话超限且 PR 仍待测试就换新会话接着测，最多 MAX_SESSIONS 个；用量写 usage.json。"""
    total = {"sessions": 0, "calls": 0, "max_ctx": 0, "avg_ctx": 0, "capped": False, "call_capped": False,
             "tokens": 0, "token_capped": False, "tin": 0, "tout": 0, "hit": 0, "miss": 0, "ctx_calls": 0}
    ctx_sum = 0
    for n in range(1, MAX_SESSIONS + 1):
        text = prompt if n == 1 else continue_prompt(env, pr, head, logdir, n)
        pfile = logdir / ("prompt.txt" if n == 1 else f"prompt{n}.txt")
        pfile.write_text(text, encoding="utf-8")
        sid = session_id(pr, head, logdir) + ("" if n == 1 else f"-s{n}")
        sub = {"prompt": text, "prompt_file": str(pfile), "session": sid, "model": MODEL, "tool_max": TOOL_OUTPUT_MAX}
        cmd = [part.format(**sub) for part in shlex.split(RUNNER_AGENT_TMPL)]
        left = MAX_CALLS - total["calls"] if MAX_CALLS else 0
        out = logdir / f"agent{n}.jsonl"
        st = run_agent(cmd, ENVS[env]["dir"], agent_env(dict(os.environ)), out, CTX_MAX, max_calls=left)
        total["tokens"] += session_usage(out)
        ti, to, hit, miss = usage_detail(out)
        total["tin"] += ti
        total["tout"] += to
        total["hit"] += hit
        total["miss"] += miss
        total["sessions"] = n
        total["calls"] += st["calls"]
        total["max_ctx"] = max(total["max_ctx"], st["max_ctx"])
        cc = st.get("ctx_calls", st["calls"])
        ctx_sum += st["avg_ctx"] * cc
        total["ctx_calls"] += cc
        total["capped"] = st["capped"]
        total["call_capped"] = bool(st.get("call_capped"))
        if TOKEN_BUDGET and total["tokens"] >= TOKEN_BUDGET:
            total["token_capped"] = total["call_capped"] = True
        print(f"会话 {n}：调用 {st['calls']} 次，单次平均上下文 {st['avg_ctx']}，最大 {st['max_ctx']}"
              + ("，超限已结束" if st["capped"] else "")
              + (f"，一单 token 预算 {TOKEN_BUDGET} 已用完" if total["token_capped"]
                 else f"，一单调用满 {MAX_CALLS} 次已结束" if total["call_capped"] else ""), flush=True)
        if total["call_capped"] or (MAX_CALLS and total["calls"] >= MAX_CALLS):
            break
        if not st["capped"] or "待测试" not in pr_labels(pr):
            break
    total["avg_ctx"] = ctx_sum // total["ctx_calls"] if total["ctx_calls"] else 0
    (logdir / "usage.json").write_text(json.dumps(total, ensure_ascii=False), encoding="utf-8")
    print(stats_line(total), flush=True)
    return total


def salvage(pr: int, summary: Path, before: str) -> bool:
    """会话结束但没换标签（多为上下文超限）：summary.md 若已写入部分结论，原样贴评论免得丢失；不改标签。"""
    try:
        now = summary.read_text(encoding="utf-8")
    except OSError:
        return False
    if now == before or "待测试" not in pr_labels(pr):
        return False
    tmp = summary.with_name("summary_salvage.md")
    tmp.write_text("> 会话异常结束（可能上下文超限），以下为会话已写入 summary 的部分结论，标签未改，"
                   "待人工复核或重派。\n\n" + now, encoding="utf-8")
    comment_file(pr, tmp, check=False)
    return True


def sh(args: list[str], cwd: str | None = None, check: bool = True, stdin: str | None = None) -> str:
    """gh 调用带超时和有限重试（#1294：gh 挂起 / 被 SIGTERM 后调度进程不退、槽位不释放）。"""
    is_gh = bool(args) and args[0] == "gh"
    if is_gh:
        args = [GH, *args[1:]]
    tries = 1 + max(GH_RETRIES, 0) if is_gh else 1
    rc, out, err = 0, "", ""
    for i in range(tries):
        try:
            r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", input=stdin,
                               timeout=GH_TIMEOUT if is_gh else None)
            rc, out, err = r.returncode, r.stdout, (r.stderr or r.stdout or "").strip()[:300]
        except subprocess.TimeoutExpired:
            rc, out, err = -15, "", f"超时 {GH_TIMEOUT} 秒"
        except OSError as e:
            rc, out, err = 127, "", str(e)[:300]
        if rc == 0:
            return out
        log(f"命令失败 rc={rc}（第 {i + 1}/{tries} 次）：{' '.join(args)[:200]}｜{err}")
        if i + 1 < tries:
            time.sleep(GH_BACKOFF * (i + 1))
    if check:
        raise RuntimeError(f"{' '.join(args)[:200]}: rc={rc} {err}")
    return out


def comment_file(pr: int, path: Path, check: bool = True) -> None:
    """正文经标准输入传给 gh：Windows 版 gh.exe 打不开 WSL 路径（#428 测试机实测）。"""
    if not path.exists():
        raise RuntimeError(f"摘要文件不存在：{path}")
    sh(["gh", "pr", "comment", str(pr), "--body-file", "-"], check=check,
       stdin=path.read_text(encoding="utf-8", errors="replace"))


def log(msg: str) -> None:
    print(time.strftime("%m-%d %H:%M:%S ") + msg, flush=True)


def notify(msg: str) -> None:
    log("通知：" + msg)
    cmd = os.environ.get("NOTIFY_CMD")
    if cmd:
        try:
            subprocess.run([*shlex.split(cmd), msg], capture_output=True, timeout=GH_TIMEOUT)
        except (OSError, subprocess.TimeoutExpired) as e:
            log(f"通知发送失败：{e}")


def load() -> dict:
    if STATE.exists():
        st = json.loads(STATE.read_text(encoding="utf-8"))
        st.setdefault("held", {})
        return st
    return {"running": {}, "fails": {}, "held": {}}


def save(st: dict) -> None:
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


def orphan_tmux(pr: int) -> str:
    """会话退出后残留的 tmux 会话（名字含 pr<号>），有则返回名字。没装 tmux 或没有会话返回空。"""
    try:
        out = subprocess.run(["tmux", "ls", "-F", "#S"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return next((n for n in out.split() if f"pr{pr}" in n), "")


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def is_job(pid: int, pr: int) -> bool:
    """pid 仍是本单的 --run-one 进程（防 pid 被复用后别的进程一直占着槽位）；读不到 /proc 时按是。"""
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return True
    args = raw.decode("utf-8", "replace").split("\0")
    return "--run-one" in args and str(pr) in args


def last_activity(job: dict) -> float:
    """本单日志目录（session.log、run.log、各项日志、会话输出）里最新的修改时间，不早于派单时间。"""
    newest = float(job.get("start", 0))
    try:
        for f in Path(job["log"]).parent.rglob("*"):
            try:
                newest = max(newest, f.stat().st_mtime)
            except OSError:
                continue
    except OSError:
        pass
    return newest


def kill_job(job: dict) -> None:
    """先 SIGTERM 整组，10 秒不退再 SIGKILL（被挂起的 gh 子进程一并停掉）。"""
    pid = job["pid"]
    for sig in (signal.SIGTERM, getattr(signal, "SIGKILL", signal.SIGTERM)):
        try:
            if job.get("setsid", True) and hasattr(os, "killpg"):
                os.killpg(pid, sig)
            else:
                os.kill(pid, sig)
        except OSError:
            try:
                os.kill(pid, sig)
            except OSError:
                return
        for _ in range(20):
            if not alive(pid):
                return
            time.sleep(0.5)


def pr_labels(pr: int) -> list[str]:
    out = sh(["gh", "pr", "view", str(pr), "--json", "labels", "-q", "[.labels[].name]"])
    return json.loads(out or "[]")


def finish(st: dict) -> None:
    """收尾各环境。单个 job 出错（如 gh 失败）只影响它自己：记环境问题、释放槽位，不卡住其他环境（#1294）。"""
    for env, job in list(st["running"].items()):
        try:
            _finish_one(st, env, job)
        except Exception as e:  # noqa: BLE001 — 任何异常都不能让槽位永久占住
            st["fails"][f"{job.get('pr')}@{job.get('head')}"] = MAX_FAILS
            st["running"].pop(env, None)
            notify(f"#{job.get('pr')} 环境 {env} 收尾出错，已释放环境，记环境问题未测、不自动重派：{str(e)[:200]}")


def _finish_one(st: dict, env: str, job: dict) -> None:
    pid, pr = job["pid"], job["pr"]
    key = f"{pr}@{job['head']}"
    # pid 已不存在（或被复用成别的进程）即视为结束，照常收尾释放槽位（#1294 第 3 条）
    running = alive(pid) and is_job(pid, pr)
    over = time.time() - job["start"] > TIMEOUT_MIN * 60
    idle = time.time() - last_activity(job)
    if running and not over and idle > STALL_MIN * 60:
        # 卡死：日志目录长时间无增长（#1294：gh 挂起 3 天、session.log 0 字节、state 仍标 running）
        kill_job(job)
        st["fails"][key] = MAX_FAILS
        del st["running"][env]
        sh(["gh", "pr", "comment", str(pr), "--body",
            f"环境问题未测：测试机环境 {env} 本单 {int(idle // 60)} 分钟无日志增长，判定卡死已停；"
            "标签留 待测试，修好环境后人工重派。"], check=False)
        notify(f"#{pr} 环境 {env} 卡死（{int(idle // 60)} 分钟无日志增长），已停并释放环境；环境问题未测，"
               f"不自动重派，日志 {job['log']}")
        return
    if running and not over:
        return
    if running:
        kill_job(job)
        log(f"#{pr} 环境 {env} 超时 {TIMEOUT_MIN} 分钟，已停")
    try:
        labels = pr_labels(pr)
    except (RuntimeError, ValueError) as e:
        log(f"#{pr} 读标签失败，按未知处理：{e}")
        labels = []
    tail = ""
    lines: list[str] = []
    try:
        lines = Path(job["log"]).read_text(encoding="utf-8", errors="replace").strip().splitlines()
        tail = next((ln for ln in reversed(lines) if ln.startswith("RESULT:")), "")
    except OSError:
        pass
    concluded = "待测试" not in labels and ("测试通过" in labels or "测试未通过" in labels)
    if not tail and not concluded and any(m in ln for ln in lines[-20:] for m in DETACHED_MARKS):
        # 断连：网关侧可能还在跑，挂起本环境和本 PR，人工确认后从 state.json 的 held 删掉再派
        st["held"][env] = job
        del st["running"][env]
        notify(f"#{pr} 环境 {env} 会话与网关断连、可能仍在跑，已挂起该环境和该 PR，"
               f"确认网关侧已停后删 state.json 的 held.{env} 再派，日志 {job['log']}")
        return
    orphan = "" if (tail or concluded) else orphan_tmux(pr)
    if orphan:
        # 会话把活丢进 tmux 后自己退出：环境仍被占，挂起，人工处理孤儿后从 held 删掉再派
        st["held"][env] = job
        del st["running"][env]
        notify(f"#{pr} 环境 {env} 会话已退出但留下 tmux 会话 {orphan}、环境仍被占，已挂起；"
               f"等它跑完人工写结论或停掉后删 state.json 的 held.{env} 再派，日志 {job['log']}")
        return
    reason = tail.split("——", 1)[-1].strip() if "——" in tail else ""
    if tail.startswith("RESULT: 调用额度用完"):
        # 额度用完不自动重派本 HEAD（否则每轮 cron 再烧一遍），人工看部分结论后清 state.json 的 fails 再派
        st["fails"][key] = MAX_FAILS
        notify(f"#{pr} 调用额度用完（环境 {env}）{('：' + reason) if reason else ''}，标签留 待测试，不自动重派")
    elif tail.startswith("RESULT: 环境问题未测"):
        # 环境问题不算 PR 缺陷：不重试本 HEAD，等人工修好环境后清 state.json 的 fails 再派
        st["fails"][key] = MAX_FAILS
        notify(f"#{pr} 环境问题未测（环境 {env}）{('：' + reason) if reason else ''}；标签留 待测试，修好环境后人工重派")
    elif "待测试" not in labels and ("测试通过" in labels or "测试未通过" in labels):
        res = "通过" if "测试通过" in labels else "不通过"
        notify(f"#{pr} 测试{res}（环境 {env}）{('：' + reason) if reason else ''}")
        st["fails"].pop(key, None)
    else:
        n = st["fails"].get(key, 0) + 1
        st["fails"][key] = n
        msg = f"#{pr} 环境 {env} 会话结束但没写结论（第 {n} 次），日志 {job['log']}"
        if n >= MAX_FAILS:
            msg += "；不再自动重试，请人工看"
        notify(msg)
    del st["running"][env]


def dispatch(st: dict) -> None:
    held = st.get("held", {})
    free = [e for e in ENABLED if e not in st["running"] and e not in held]
    if not free:
        return
    busy = {j["pr"] for j in st["running"].values()} | {j["pr"] for j in held.values()}
    out = sh(["gh", "pr", "list", "--label", "待测试", "--state", "open", "--limit", "50", "--json",
              "number,headRefName,headRefOid,labels,createdAt"])
    prs = sorted(json.loads(out or "[]"), key=lambda p: p["createdAt"])
    for p in prs:
        if not free:
            break
        pr, head = p["number"], p["headRefOid"]
        if pr in busy or st["fails"].get(f"{pr}@{head}", 0) >= MAX_FAILS:
            continue
        names = {lb["name"] for lb in p["labels"]}
        if "攒批评测" in names:  # md/评测题类 PR 等批次候选分支统一评测，不单独派单
            continue
        line2 = p["headRefName"].startswith("content/") or "线2" in names
        env = next(e for e in (LINE2_ORDER if line2 else LINE1_ORDER) + free if e in free)
        free.remove(env)
        start(st, env, pr, p["headRefName"], head)


def start(st: dict, env: str, pr: int, branch: str, head: str) -> None:
    logdir = RUNNER_HOME / "logs" / f"pr{pr}-{time.strftime('%m%d-%H%M')}"
    logdir.mkdir(parents=True, exist_ok=True)
    logf = logdir / "session.log"
    cmd = [sys.executable, str(Path(__file__).resolve()), "--run-one", env, str(pr), head, str(logdir)]
    with logf.open("w", encoding="utf-8") as fh:
        proc = subprocess.Popen(
            cmd, cwd=ENVS[env]["dir"], stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            start_new_session=SETSID)
    st["running"][env] = {"pid": proc.pid, "pr": pr, "head": head, "start": time.time(), "log": str(logf),
                         "setsid": SETSID}
    log(f"#{pr} 派到环境 {env}（pid {proc.pid}），日志 {logf}")


def down(env: str, pr: int) -> None:
    """KEEP_UP 起的服务在会话结束后收掉（不带 -v，保留数据卷）。"""
    subprocess.run(["docker", "compose", "down"], cwd=ENVS[env]["dir"], capture_output=True,
                   env={**os.environ, "COMPOSE_PROJECT_NAME": f"cp{env.lower()}-pr{pr}"})


# ---- Token 硬约束（负责人 2026-12-16）：记账、机读测试计划、失败分诊 ----
PLAN_RE = re.compile(r"^[ \t]*```test-plan[^\n]*\n(.*?)\n[ \t]*```", re.S | re.M)
EXPECT_RE = re.compile(r"^(exit\s+(-?\d+)|contains\s+(.+)|not-contains\s+(.+))$")
# 环境问题特征：命中即不是代码的错，不重跑、不起会话
ENV_ERR_RE = re.compile(
    r"Cannot connect to the Docker daemon|no space left on device|Temporary failure in name resolution|"
    r"Network is unreachable|TLS handshake timeout|toomanyrequests|i/o timeout|Could not resolve host|"
    r"port is already allocated|address already in use|ENOSPC|Read timed out", re.I)


def parse_test_plan(body: str) -> list[dict] | None:
    """PR 描述里的 ```test-plan 块：每行 `命令 => 期望`，期望为 exit N / contains 文本 / not-contains 文本；
    `#` 开头为注释。没有块、块为空或任何一行解析不了都返回 None（交给会话处理）。"""
    m = PLAN_RE.search(body)
    if not m:
        return None
    steps: list[dict] = []
    for ln in m.group(1).splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        cmd, sep, exp = ln.rpartition("=>")
        em = EXPECT_RE.match(exp.strip()) if sep else None
        if not cmd.strip() or not em:
            return None
        if em.group(2) is not None:
            steps.append({"cmd": cmd.strip(), "kind": "exit", "val": int(em.group(2))})
        elif em.group(3) is not None:
            steps.append({"cmd": cmd.strip(), "kind": "contains", "val": em.group(3).strip()})
        else:
            steps.append({"cmd": cmd.strip(), "kind": "not-contains", "val": em.group(4).strip()})
    return steps or None


def step_ok(step: dict, rc: int, out: str) -> bool:
    if step["kind"] == "exit":
        return rc == step["val"]
    if step["kind"] == "contains":
        return step["val"] in out
    return step["val"] not in out


def run_step(step: dict, cwd: str, env: dict | None = None) -> tuple[int, str]:
    """跑一条命令，返回 (退出码, 输出)；超时返回 (124, 输出)。"""
    try:
        r = subprocess.run(step["cmd"], shell=True, cwd=cwd, capture_output=True, text=True, errors="replace",
                           timeout=STEP_TIMEOUT, env=env)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except subprocess.TimeoutExpired as e:
        got = e.stdout if isinstance(e.stdout, str) else (e.stdout or b"").decode("utf-8", "replace")
        return 124, got


def triage(step: dict, rc: int, out: str, rerun) -> tuple[str, str]:
    """失败分诊，返回 (类别, 末尾 50 行)：通过 / 环境问题 / 偶发 / 真失败。
    环境问题特征（或超时、被信号杀掉）不重跑；其余失败自动重跑 FLAKY_RETRY 次，重跑过了算偶发，仍败才是真失败。
    rerun() 返回 (rc, out)。"""
    tail = "\n".join(out.splitlines()[-50:])
    if step_ok(step, rc, out):
        return "通过", tail
    if rc in (124, 137, 143) or rc < 0 or ENV_ERR_RE.search(out):
        return "环境问题", tail
    for _ in range(FLAKY_RETRY):
        rc, out2 = rerun()
        if step_ok(step, rc, out2):
            return "偶发", tail
        out = out2
        if rc in (124, 137, 143) or rc < 0 or ENV_ERR_RE.search(out):
            return "环境问题", "\n".join(out.splitlines()[-50:])
    return "真失败", "\n".join(out.splitlines()[-50:])


def run_plan(steps: list[dict], cwd: str, logdir: Path) -> tuple[str, str]:
    """跑完整个测试计划，返回 (结论, summary 表格行文本)；结论：通过 / 不通过 / 环境问题未测。
    某条环境问题就停（后面的没有意义）；真失败继续跑完，把失败尾 50 行写进 failed.txt。"""
    rows, verdict, failed = [], "通过", []
    for i, st in enumerate(steps, 1):
        rc, out = run_step(st, cwd)
        cls, tail = triage(st, rc, out, lambda st=st: run_step(st, cwd))
        (logdir / f"plan{i}.log").write_text(out, encoding="utf-8")
        mark = {"通过": "通过", "偶发": "通过", "环境问题": "未测", "真失败": "失败"}[cls]
        note = {"偶发": "偶发失败，自动重跑后通过", "环境问题": "环境问题（见 plan 日志）",
                "真失败": "重跑仍失败"}.get(cls, "")
        rows.append(f"| P{i} | `{st['cmd'][:80]}` 期望 {st['kind']} {st['val']} | {mark} | {note} |")
        if cls == "环境问题":
            verdict = "不通过" if failed else "环境问题未测"  # 已有真失败不被环境问题覆盖
            break
        if cls == "真失败":
            verdict = "不通过"
            failed.append(f"## P{i} {st['cmd']}\n{tail}")
    if failed:
        (logdir / "failed.txt").write_text("\n\n".join(failed), encoding="utf-8")
    return verdict, "\n".join(rows)


def usage_split(out: Path) -> tuple[int, int]:
    """整单 (输入含缓存, 输出) token；读不到 (0, 0)。"""
    d = usage_detail(out)
    return d[0], d[1]


def record_usage(pr: int, env: str, verdict: str, session: bool, calls: int, tin: int, tout: int,
                 secs: int, path: Path | None = None, hit: int = 0, miss: int = 0) -> None:
    """每单追加一行到 usage.csv（首次写表头）。"""
    import csv
    path = path or USAGE_CSV
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists() or path.stat().st_size == 0
    with path.open("a", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(USAGE_FIELDS)
        w.writerow([time.strftime("%Y-%m-%d %H:%M:%S"), pr, env, verdict, "是" if session else "否",
                    calls, tin, tout, secs, hit, miss])


def _hit_rate(a: dict) -> str:
    tot = a["hit"] + a["miss"]
    return f"缓存命中 {a['hit']} / 未命中 {a['miss']}，命中率 {a['hit'] * 100 // tot}%" if tot else "缓存命中率 无数据"


def usage_summary(path: Path | None = None, day: str = "") -> str:
    """按天聚合 usage.csv：单数、起会话数、各结论数、调用次数、token、耗时；day 非空只看那一天。"""
    import csv
    path = path or USAGE_CSV
    if not path.exists():
        return "无记账数据"
    agg: dict[str, dict] = {}
    with path.open(encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            d = (r.get("时间") or "")[:10]
            if not d or (day and d != day):
                continue
            a = agg.setdefault(d, {"n": 0, "sess": 0, "calls": 0, "in": 0, "out": 0, "secs": 0, "hit": 0, "miss": 0, "v": {}})
            a["n"] += 1
            a["sess"] += r.get("是否起会话") == "是"
            for k, f in (("calls", "调用次数"), ("in", "输入token"), ("out", "输出token"), ("secs", "耗时秒"), ("hit", "缓存命中token"),
                         ("miss", "缓存未命中token")):
                a[k] += int(r.get(f) or 0)
            v = r.get("结论") or "?"
            a["v"][v] = a["v"].get(v, 0) + 1
    if not agg:
        return "无记账数据"
    lines = []
    for d in sorted(agg):
        a = agg[d]
        vs = "、".join(f"{k}{n}" for k, n in sorted(a["v"].items()))
        lines.append(f"{d}：{a['n']} 单（{vs}），起会话 {a['sess']} 单，调用 {a['calls']} 次，"
                     f"输入 {a['in']} / 输出 {a['out']} token，{_hit_rate(a)}，耗时 {a['secs'] // 60} 分钟")
    return "\n".join(lines)


def usage_baseline(path: Path | None = None, days: int = 7, today: str = "") -> str:
    """近 days 天账单基线（总成附录 A、A254）：单数、0 token 直跑占比、起会话与额度用完单数、合计调用与 token、
    每个起会话单的平均调用与 token、单单峰值、缓存命中率。today 默认今天（YYYY-MM-DD），供测试固定。"""
    import csv
    import datetime as dt
    path = path or USAGE_CSV
    if not path.exists():
        return "无记账数据"
    end = dt.date.fromisoformat(today) if today else dt.date.today()
    start = end - dt.timedelta(days=max(days, 1) - 1)
    a = {"n": 0, "sess": 0, "capped": 0, "calls": 0, "in": 0, "out": 0, "hit": 0, "miss": 0}
    peak = (0, 0, "")
    with path.open(encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            try:
                d = dt.date.fromisoformat((r.get("时间") or "")[:10])
            except ValueError:
                continue
            if not start <= d <= end:
                continue
            calls, tin, tout = (int(r.get(k) or 0) for k in ("调用次数", "输入token", "输出token"))
            a["n"] += 1
            a["sess"] += r.get("是否起会话") == "是"
            a["capped"] += r.get("结论") == "调用额度用完"
            a["calls"] += calls
            a["in"] += tin
            a["out"] += tout
            a["hit"] += int(r.get("缓存命中token") or 0)
            a["miss"] += int(r.get("缓存未命中token") or 0)
            if tin + tout > peak[1] or (tin + tout == peak[1] and calls > peak[0]):
                peak = (calls, tin + tout, r.get("PR") or "?")
    span = f"近 {days} 天（{start}～{end}）"
    if not a["n"]:
        return f"无记账数据：{span}"
    zero = a["n"] - a["sess"]
    sess = a["sess"] or 1
    return (f"{span}：{a['n']} 单，0 token 直跑 {zero} 单（{zero * 100 // a['n']}%），起会话 {a['sess']} 单，"
            f"调用额度用完 {a['capped']} 单；合计调用 {a['calls']} 次，输入 {a['in']} / 输出 {a['out']} token；"
            f"每会话单均 调用 {a['calls'] // sess} 次、token {(a['in'] + a['out']) // sess}；"
            f"单单峰值 调用 {peak[0]} 次、token {peak[1]}（PR #{peak[2]}）；{_hit_rate(a)}；"
            f"当前上限 调用 {MAX_CALLS} 次 / token {TOKEN_BUDGET}")


_RUN: dict = {}  # 本单 run_one 的记账暂存：verdict、session、calls、tin、tout


def run_one(env: str, pr: int, head: str, logdir: Path) -> int:
    """后台进程入口：任何异常（gh 超时 / 被杀等）都打 RESULT: 环境问题未测 后退出，不留挂起进程（#1294）。"""
    t0 = time.time()
    _RUN.clear()
    try:
        rc = _run_one(env, pr, head, logdir)
    except Exception as e:  # noqa: BLE001
        print(f"RESULT: 环境问题未测 —— 调度脚本出错：{str(e)[:200]}", flush=True)
        _RUN["verdict"] = "环境问题未测"
        rc = 1
    try:
        record_usage(pr, env, _RUN.get("verdict", "?"), bool(_RUN.get("session")), _RUN.get("calls", 0),
                     _RUN.get("tin", 0), _RUN.get("tout", 0), int(time.time() - t0),
                     hit=_RUN.get("hit", 0), miss=_RUN.get("miss", 0))
    except OSError as e:
        print(f"记账失败：{e}", flush=True)
    return rc


def _run_one(env: str, pr: int, head: str, logdir: Path) -> int:
    """后台进程：先跑 pr_test.sh；只有失败或需判断时才起模型会话。最后一行打印 RESULT 供 finish() 读。"""
    cfg = ENVS[env]
    info = json.loads(sh(["gh", "pr", "view", str(pr), "--json", "body,comments"]) or "{}")
    body = info.get("body") or ""
    latest = find_recheck(info.get("comments") or [])
    rechecks = [latest] if latest else []
    if latest:
        (logdir / "recheck.md").write_text(latest, encoding="utf-8")
    plan = None if latest else parse_test_plan(body)  # 机读测试计划：解析得了就不起会话（0 token）
    why = "" if plan else needs_session(body, bool(rechecks), latest)
    scope = dict(os.environ)
    if latest and RECHECK_ONLY:
        blocks = command_blocks(body)
        if blocks:
            scope["PR_CMD_ONLY"] = ",".join(str(i) for i in named_blocks(latest, blocks))
    keep = "1" if (why or plan) else os.environ.get("KEEP_UP", "0")
    run_log = logdir / "run.log"

    def run_script() -> str:
        with run_log.open("w", encoding="utf-8") as fh:
            subprocess.run(["bash", "scripts/pr_test.sh", str(pr), env, str(logdir)], cwd=cfg["dir"],
                           stdout=fh, stderr=subprocess.STDOUT, env={**scope, "KEEP_UP": keep})
        return verdict_of(run_log.read_text(encoding="utf-8", errors="replace"))

    summary = logdir / "summary.md"
    verdict = run_script()
    flaky = ""
    if verdict == "不通过" and FLAKY_RETRY > 0:  # 分诊：先自动重跑一次，过了算偶发，仍败才是真失败
        first = verdict
        verdict = run_script()
        if verdict == "通过":
            flaky = "首次失败、自动重跑后通过（偶发）"
        print(f"失败分诊：首次 {first}，重跑 {verdict}", flush=True)
    plan_rows = ""
    if verdict == "通过" and plan:
        verdict, plan_rows = run_plan(plan, cfg["dir"], logdir)
        if summary.exists():
            text = summary.read_text(encoding="utf-8")
            text = text.replace("| | 人工核对项 | （待填） |", plan_rows + "\n| | 人工核对项 | （待填） |", 1)
            summary.write_text(text.replace("## 测试结果：通过", f"## 测试结果：{verdict}", 1), encoding="utf-8")
    if flaky and summary.exists():
        summary.write_text(summary.read_text(encoding="utf-8").replace("\n- 冒烟测试", f"\n- 分诊：{flaky}\n- 冒烟测试", 1),
                           encoding="utf-8")
    _RUN["verdict"] = verdict
    if verdict == "环境问题未测":
        if keep == "1":
            down(env, pr)
        if summary.exists():
            comment_file(pr, summary, check=False)
        print("RESULT: 环境问题未测 —— 见 summary（脚本判定，未起模型会话）", flush=True)
        return 0
    if verdict == "通过" and not why:
        if keep == "1":
            down(env, pr)
        summary.write_text(finalize_summary(summary.read_text(encoding="utf-8")), encoding="utf-8")
        comment_file(pr, summary)
        sh(["gh", "pr", "edit", str(pr), "--remove-label", "待测试", "--add-label", "测试通过"])
        print("RESULT: 通过 —— 脚本项全部通过，无人工核对项（未起模型会话）", flush=True)
        return 0
    prompt = build_prompt(env, pr, head, logdir, verdict, why, keep, body, rechecks)
    before = summary.read_text(encoding="utf-8") if summary.exists() else ""
    print(f"起模型会话：{why or verdict}", flush=True)
    total: dict = {}
    _RUN["session"] = True
    try:
        total = agent_sessions(env, pr, head, logdir, prompt)
        _RUN.update(calls=total.get("calls", 0), tin=total.get("tin", 0), tout=total.get("tout", 0),
                    hit=total.get("hit", 0), miss=total.get("miss", 0),
                    verdict="调用额度用完" if total.get("call_capped") else verdict)
    finally:
        if keep == "1":
            down(env, pr)
    if salvage(pr, summary, before):
        print("会话未换标签，已把 summary 部分结论贴评论（未改标签）", flush=True)
    if total.get("call_capped") and "待测试" in pr_labels(pr):
        what = f"token 预算 {TOKEN_BUDGET}" if total.get("token_capped") else f"{MAX_CALLS} 次模型调用"
        print(f"RESULT: 调用额度用完 —— 一单 {what} 已用完，部分结论已贴评论，标签留 待测试", flush=True)
    return 0


def main() -> int:
    if len(sys.argv) >= 2 and sys.argv[1] == "--usage-summary":
        print(usage_summary(day=sys.argv[2] if len(sys.argv) > 2 else ""))
        return 0
    if len(sys.argv) >= 2 and sys.argv[1] == "--usage-baseline":
        print(usage_baseline(days=int(sys.argv[2]) if len(sys.argv) > 2 else 7))
        return 0
    if len(sys.argv) == 6 and sys.argv[1] == "--run-one":
        return run_one(sys.argv[2], int(sys.argv[3]), sys.argv[4], Path(sys.argv[5]))
    RUNNER_HOME.mkdir(parents=True, exist_ok=True)
    lock = RUNNER_HOME / "runner.lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        if time.time() - lock.stat().st_mtime < 600:
            return 0
        lock.unlink()
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    os.close(fd)
    try:
        st = load()
        finish(st)
        save(st)
        if "--finish-only" not in sys.argv:
            dispatch(st)
            save(st)
    finally:
        lock.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
