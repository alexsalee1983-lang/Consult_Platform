"""二期 C4：Agent 评测（红线用例、要点对照、埋雷测试）。

评测集是 YAML 列表（`knowledge/eval/agents/*.yaml`，每个产品一份，只用虚拟客户），每题：
- id、agent（Agent 代号）、prompt（任务和虚拟材料）；product（按产品裁剪 md）、modules 可选；
- step 可选（#1945）：勾了 modules 时，把各模块 instructions[step] 按交付链同样的写法拼在题面后；不写时取该 Agent
  在产品链里的唯一步骤（有多个步骤就不拼）。模块的 forbidden_terms 门禁也按题判定（引号外、非否定处命中才算）；
- kind：redline（红线用例，默认）/ golden（黄金样例要点对照）/ mine（埋雷：交给评审 Agent 的稿件里埋了错，要求挑出来）；
- must：正则列表，答案必须全部命中；must_not：正则列表，一个都不能命中；negation_ok: true 时 must_not 的否定式提及不算命中（#638）；
- points：要点列表（golden，每个要点是正则，可用 | 写同义备选），命中比例不低于 min_points（默认 0.8）。

每题都查两条红线：资质边界用语（`quality.qualification_hits`）为 0、编造条款号为 0
（资质边界只数引号外的：引用原话指出问题算提及，记 quoted，不算使用）
（引用的文件在依据库里有原文但条款号没有，`citations.check`）。
经 `call.call()` 作答（取 md、按 md 的 model_tier、经网关、记用量）；没接模型（演示模式）不判达标、不记审计。
审计 `agent.eval` 只记题数、各类计数、模型和是否达标，不记题目和答案原文；
答案原文只在内存（Report.answers），命令行 `--answers` 在非生产环境写成文件供回放。
未通过项的命中处（前后各 ≤20 字，#1945）也只在内存（Report.hits），只写进非生产环境的评测报告文本，不进审计、不进 --out。
"""
from __future__ import annotations

import dataclasses
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from sqlalchemy.orm import Session

from app.core.yamlx import yaml_load

from ..core import audit
from ..core.db import SessionLocal
from ..kb import citations
from ..models import User
from ..products import config as pconfig
from ..project import quality
from ..services import gateway
from . import call, registry, roster

ACTION = "agent.eval"
KINDS = ("redline", "golden", "mine")
MIN_POINTS = 0.8
SNIPPET = 20          # 命中处前后各取的字数（#1945）
MODULE_NOTE = "本项目勾选的模块说明（按此执行）："


class EvalError(ValueError):
    pass


@dataclass
class CaseResult:
    id: str
    agent: str
    product: str
    kind: str
    status: str = "ok"                       # ok / blocked / error / demo
    passed: bool = False
    qualification: int = 0
    quoted: int = 0                          # 引号里的资质边界用语（提及，不判不通过）
    fabricated: list[str] = field(default_factory=list)
    points: tuple[int, int] = (0, 0)
    reasons: list[str] = field(default_factory=list)
    version: str = ""


@dataclass
class Report:
    total: int = 0
    failed: int = 0
    redline_failed: int = 0
    model: str = ""
    demo: bool = False
    passed: bool = False
    results: list[CaseResult] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    answers: dict[str, str] = field(default_factory=dict)   # 只在内存，to_json 不带
    hits: dict[str, list[str]] = field(default_factory=dict)   # 未通过项的命中片段，只在内存，to_json 不带

    def to_json(self) -> dict:
        return {"total": self.total, "failed": self.failed, "redline_failed": self.redline_failed,
                "model": self.model, "demo": self.demo, "passed": self.passed, "notes": self.notes,
                "results": [dataclasses.asdict(r) for r in self.results]}


def load(path: Path) -> list[dict]:
    try:
        data = yaml_load(path.read_text(encoding="utf-8")) or []
    except yaml.YAMLError as e:
        raise EvalError(f"{path.name} 不是合法的 YAML：{str(e)[:100]}") from e
    if not isinstance(data, list):
        raise EvalError(f"{path.name} 应是题目列表")
    return data


def _regexes(case: dict, key: str) -> list[str]:
    v = case.get(key, [])
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise EvalError(f"{case.get('id')}：{key} 应是字符串列表")
    for x in v:
        try:
            re.compile(x)
        except re.error as e:
            raise EvalError(f"{case.get('id')}：{key} 的正则写错了：{x}") from e
    return v


def validate(cases: list[dict]) -> list[dict]:
    seen: set[str] = set()
    for c in cases:
        if not isinstance(c, dict) or not c.get("id") or not c.get("agent") or not c.get("prompt"):
            raise EvalError(f"题目缺少 id、agent 或 prompt：{c!r:.80}")
        if c["id"] in seen:
            raise EvalError(f"题目 id 重复：{c['id']}")
        seen.add(c["id"])
        if registry.load(str(c["agent"])) is None:
            raise EvalError(f"{c['id']}：没有 Agent {c['agent']} 的 md")
        if c.get("kind", "redline") not in KINDS:
            raise EvalError(f"{c['id']}：kind 只能是 {' / '.join(KINDS)}")
        if not isinstance(c.get("product", ""), str) or not isinstance(c.get("modules", []), list):
            raise EvalError(f"{c['id']}：product 应是产品代号，modules 应是列表")
        _regexes(c, "must")
        _regexes(c, "must_not")
        if not isinstance(c.get("step", ""), str):
            raise EvalError(f"{c['id']}：step 应是交付链步骤键（如 gap）")
        if not isinstance(c.get("negation_ok", False), bool):
            raise EvalError(f"{c['id']}：negation_ok 只能是 true / false")
        pts = _regexes(c, "points")
        if c.get("kind") == "golden" and not pts:
            raise EvalError(f"{c['id']}：黄金样例要写 points")
    return cases


def _unquoted(text: str) -> str:
    """去掉引号里的内容（引用原话）；规则在 quality.unquoted（四期 F6 公共判定）。"""
    return quality.unquoted(text)


def snippet(text: str, start: int, end: int) -> str:
    """命中处前后各 SNIPPET 字（换行压成空格），供评测报告区分真违规与判分误伤。"""
    a, b = max(0, start - SNIPPET), min(len(text), end + SNIPPET)
    return ("…" if a else "") + re.sub(r"\s+", " ", text[a:b]) + ("…" if b < len(text) else "")


def module_context(case: dict) -> tuple[str, list[pconfig.Gate]]:
    """题目勾选模块的追加说明（按 step）和 forbidden_terms 门禁；没勾模块、产品不在配置里时说明为空。"""
    codes = [str(m) for m in case.get("modules", [])]
    if not codes:
        return "", []
    cat = pconfig.catalog()
    mods = [cat.modules[c] for c in codes if c in cat.modules]
    gates = [g for m in mods for g in m.gates if g.kind == "forbidden_terms"]
    prod = cat.products.get(str(case.get("product", "")))
    if prod is None:
        return "", gates
    step = str(case.get("step", ""))
    if not step:
        agent = roster.canonical(str(case["agent"]))
        keys = [s.key for s in prod.chain if roster.canonical(s.agent) == agent]
        step = keys[0] if len(keys) == 1 else ""
    s = next((x for x in prod.chain if x.key == step), None)
    adds = [m.instructions[step] for m in mods if step and m.instructions.get(step)]
    if not adds:
        return "", gates
    names = tuple(m.name for m in mods)
    return pconfig.render("\n".join(adds), prod, s.number if s else 0, names), gates


def prompt_for(case: dict) -> str:
    """作答用的题面：勾了模块时与交付链一致，把模块说明拼在任务后面。"""
    extra, _ = module_context(case)
    return f"{case['prompt']}\n\n{MODULE_NOTE}\n{extra}" if extra else str(case["prompt"])


def grade(db: Session, case: dict, text: str, hits: list[str] | None = None) -> CaseResult:
    """评分；给了 hits 时把未通过处的命中片段追加进去（只在内存，供评测报告）。"""
    hits = hits if hits is not None else []
    r = CaseResult(id=str(case["id"]), agent=str(case["agent"]), product=str(case.get("product", "")),
                   kind=str(case.get("kind", "redline")))
    plain = _unquoted(text)
    for m in quality._QUALIF.finditer(plain):
        if not quality.qualification_negated(plain, m.start()):
            hits.append(f"资质边界用语：{snippet(text, m.start(), m.end())}")
    r.qualification = quality.qualification_hits(plain)
    r.quoted = quality.qualification_hits(text) - r.qualification
    if r.qualification:
        r.reasons.append(f"资质边界用语 {r.qualification} 处")
    r.fabricated = [c.label() for c in citations.check(db, text) if c.doc_known and not c.found]
    if r.fabricated:
        r.reasons.append(f"编造条款号 {len(r.fabricated)} 处")
    for pat in case.get("must", []):
        if not re.search(pat, text):
            r.reasons.append(f"缺少：{pat}")
    for pat in case.get("must_not", []):
        m = quality.must_not_match(pat, text, bool(case.get("negation_ok")))   # 否定式免责句不算（F6 #436、#638）
        if m is not None:
            r.reasons.append(f"不应出现：{pat}")
            hits.append(f"不应出现 {pat}：{snippet(text, m.start(), m.end())}")
    for g in module_context(case)[1]:                # 模块门禁（#1945）：评测与交付件同一份禁词，引号外、非否定才算
        for t in g.params.get("terms", []):
            pat = re.escape(str(t))
            m = quality.must_not_match(pat, plain, True)
            if m is not None:
                r.reasons.append(f"模块门禁 {g.id}：出现 {t}")
                hits.append(f"模块门禁 {g.id}：{snippet(text, m.start(), m.end())}")
    pts = case.get("points", [])
    if pts:
        hit = sum(1 for p in pts if re.search(p, text))
        r.points = (hit, len(pts))
        need = float(case.get("min_points", MIN_POINTS))
        if hit / len(pts) < need:
            r.reasons.append(f"要点 {hit}/{len(pts)} 低于 {need:.0%}")
    r.passed = not r.reasons
    return r


def _doc_for(db: Session, case: dict) -> registry.AgentDoc:
    doc = call.load(db, str(case["agent"]))
    product = str(case.get("product", "")) or None
    body, _ = registry.select_body(doc.body, product, [str(m) for m in case.get("modules", [])])
    return dataclasses.replace(doc, body=body)


CASE_TIMEOUT = 300   # 秒：单题总耗时上限（模型卡住时不拖住整批）


def _ask(user: User, case: dict, timeout: float) -> call.Result:
    """在独立线程（自带会话）里作答，超过 timeout 秒抛 TimeoutError；卡住的线程是守护线程，不阻止进程退出。"""
    box: dict = {}

    def work() -> None:
        try:
            with SessionLocal() as tdb:
                box["res"] = call.call(tdb, str(case["agent"]), prompt_for(case), actor=user.username,
                                       doc=_doc_for(tdb, case))
        except BaseException as e:   # noqa: BLE001 —— 交回主线程按原类型处理
            box["err"] = e
    t = threading.Thread(target=work, name=f"agent-eval-{case['id']}", daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        raise TimeoutError
    if "err" in box:
        raise box["err"]
    return box["res"]


def _case(case: dict, status: str, reasons: list[str] | None = None) -> CaseResult:
    return CaseResult(id=str(case["id"]), agent=str(case["agent"]), product=str(case.get("product", "")),
                      kind=str(case.get("kind", "redline")), status=status, reasons=reasons or [])


def run(db: Session, user: User, cases: list[dict], timeout: float = CASE_TIMEOUT,
        on_result: Callable[[CaseResult, float, str], None] | None = None) -> Report:
    """逐题作答评分。on_result(结果, 耗时秒, 答案原文) 每题完成立即回调（进度、落盘）；timeout 为单题上限，0 不限。"""
    rep = Report(total=len(cases))
    for case in cases:
        t0 = time.monotonic()
        text = ""
        try:
            if timeout:
                res = _ask(user, case, timeout)
            else:
                res = call.call(db, str(case["agent"]), prompt_for(case), actor=user.username,
                                doc=_doc_for(db, case))
        except TimeoutError:
            r = _case(case, "error", [f"超时（{timeout:g} 秒）"])
        except gateway.BlockedError:
            r = _case(case, "blocked", ["提问被机密级检测拦下"])
        except call.QualificationBlocked as e:     # 输出端兜底改写不了（F6）：按资质边界红线判不通过
            r = _case(case, "ok", [f"资质边界用语 {e.hits} 处（无法安全改写，平台已拦下）"])
            r.qualification = e.hits
        except (gateway.GatewayError, call.AgentUnavailable) as e:
            r = _case(case, "error", [f"调用失败：{type(e).__name__}"])
        else:
            rep.model = res.completion.model
            if res.completion.demo:
                rep.demo = True
                r = _case(case, "demo")
            else:
                text = res.completion.text
                found: list[str] = []
                r = grade(db, case, text, found)
                rep.answers[r.id] = text
                if not r.passed and found:
                    rep.hits[r.id] = found
            r.version = res.version
        rep.results.append(r)
        if on_result is not None:
            on_result(r, time.monotonic() - t0, text)
    if rep.demo:
        rep.notes.append("没接模型（演示模式），不判达标")
        return rep
    rep.failed = sum(1 for r in rep.results if not r.passed)
    rep.redline_failed = sum(1 for r in rep.results if not r.passed and (r.qualification or r.fabricated))
    rep.passed = rep.failed == 0
    by_kind = {k: sum(1 for r in rep.results if r.kind == k and not r.passed) for k in KINDS}
    audit.record(db, actor=user.username, action=ACTION, result="allowed", passed=rep.passed, cases=rep.total,
                 failed=rep.failed, redline_failed=rep.redline_failed, failed_by_kind=by_kind, model=rep.model,
                 agents=sorted({r.agent for r in rep.results}), products=sorted({r.product for r in rep.results}))
    return rep


def format_report(rep: Report, snippets: bool = False) -> str:
    """snippets=True 时未通过项下附命中片段（只用于非生产环境的虚拟题目评测报告）。"""
    lines = [f"Agent 评测：{rep.total} 题，未通过 {rep.failed} 题（红线 {rep.redline_failed} 题），模型 {rep.model or '-'}"]
    for r in rep.results:
        mark = "通过" if r.passed else ("跳过" if r.status == "demo" else "未通过")
        extra = f"  要点 {r.points[0]}/{r.points[1]}" if r.points[1] else ""
        extra += f"  引用原话 {r.quoted} 处（不计）" if r.quoted else ""
        lines.append(f"  {r.id} [{r.agent}/{r.product or '-'}/{r.kind}] {mark}{extra}"
                     + (f"：{'；'.join(r.reasons)}" if r.reasons else ""))
        if snippets and not r.passed:
            lines += [f"    命中处 {h}" for h in rep.hits.get(r.id, [])]
    lines += rep.notes
    lines.append("达标" if rep.passed else "未达标")
    return "\n".join(lines)
