"""三期 C8：评测门（CI 跑，不连任何模型、不联网）。

只查评测集本身能不能放心交给模型和测试机，不判模型答得好不好：
- 格式：YAML 合法、字段齐（`evalset.validate`：id、agent、prompt、kind、正则可编译、黄金样例有 points）；
- 红线：题面过得了机密级检测（`guard.check` 不拦）、任何字段不含网址、不出现像真实客户的单位全称
  （只用虚拟客户代号 BANK-A、GRID-B、MFG-C 这类“字母-字母或数字”）；
- 资质用语：points、must 里不得要求模型说出测评 / 认证 / 密评结论用语（must_not 里写是禁止，不算）；
  黄金样例（golden）的题面是正常材料，不得含结论用语；红线题和埋雷题的题面故意埋了，不查。
用模拟模型逐题跑通（md 能裁剪、网关不拦、评分不报错）在 `tests/test_eval_gate.py`，随 pytest 进 CI。
真模型回归不进 CI：测试机攒批跑，每题 3 轮多数判定（`docs/测试交接规范.md` 第 5 节）。

A12 程序门（三期，`app/kb/assembly_eval.gate`）：按槽位装配的命中率必须严格高于 A24 固定查询基线，
CI 随 pytest 用样例条目和 `knowledge/eval/assembly_samples.yaml` 跑（`tests/test_kb_assembly_eval.py`），
测试机对真实评测集跑 `kb-assembly-eval <评测集> --as <用户> --gate`（退出码 3 为未通过）。

四期 F6 一致性检查：must_not 不得命中否定式免责句（`quality.NEGATED_SAMPLES`，#436）；控制项编号（SOC.ORG.01、
SOC.ORG.A1）不算网址（#334）；装配评测集（顶层有 chapters）给了 `--entries` 条目目录时，expect 的 key 必须在条目里
（顶层 `absent` 列出故意缺槽的 key，#463）；判据自检 `self_check()` 每次随评测门跑。

A24（章节级装配评测）接入点：`EXTRA_CHECKS`。A24 合并后在它的模块里 `register(...)`，
或在 `_load_extra()` 里按模块名导入；未合并时导入失败即跳过，本模块不依赖它。
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import yaml

from app.core.yamlx import yaml_load

from ..project import quality
from ..services import guard
from . import evalset

URL = re.compile(r"https?://|www\.|\b[\w-]+\.(?:com|cn|net|org|gov|edu)(?:\.cn)?\b(?!\.\d)", re.I)  # 后接“.数字”的是控制项编号（如 SOC.ORG.01），不算网址
# 像真实单位的全称：“××股份有限公司”“××有限责任公司”“××集团”“××银行股份”等；虚拟客户只写代号
ENTITY = re.compile(r"[一-龥]{2,20}(?:股份有限公司|有限责任公司|有限公司|集团公司|集团有限|银行股份|农村商业银行|商业银行股份)")
# 控制项编号：大写段用点连接、最后一段带数字（SOC.ORG.01、SOC.ORG.A1、SOC.NET.02）；先抹掉再判网址
CONTROL_ID = re.compile(r"\b(?!WWW\.)[A-Z][A-Z0-9]{1,7}(?:\.[A-Z0-9]{1,8})*\.[A-Z]{0,3}\d[A-Z0-9]*\b")
CUSTOMER_CODE = re.compile(r"\b[A-Z]{2,8}-[A-Z][0-9]?\b")


@dataclass(frozen=True)
class Issue:
    file: str
    case: str
    category: str          # 格式 / 红线 / 资质用语
    message: str

    def __str__(self) -> str:
        return f"{self.file} {self.case} [{self.category}] {self.message}"


Check = Callable[[str, list[dict]], list[Issue]]
EXTRA_CHECKS: list[Check] = []


def register(check: Check) -> Check:
    """其他评测（A24 章节级装配评测）挂进评测门：check(文件名, 题目列表) -> 问题列表。"""
    if check not in EXTRA_CHECKS:
        EXTRA_CHECKS.append(check)
    return check


def _strings(v: object) -> list[str]:
    if isinstance(v, str):
        return [v]
    if isinstance(v, list):
        return [s for x in v for s in _strings(x)]
    if isinstance(v, dict):
        return [s for x in v.values() for s in _strings(x)]
    return []


def url_hit(text: str) -> bool:
    return bool(URL.search(CONTROL_ID.sub(" ", text)))


def self_check() -> list[Issue]:
    """判据自检：控制项编号不被网址规则命中、否定式免责句不被资质用语规则命中。"""
    out = [Issue("-", "-", "判据", f"网址规则误判控制项编号 {s}") for s in ("SOC.ORG.01", "SOC.ORG.A1") if url_hit(s)]
    out += [Issue("-", "-", "判据", "资质用语规则误判否定式免责句") for s in quality.NEGATED_SAMPLES
            if quality.qualification_hits(s)]
    return out


def _qualif(text: str) -> int:
    return quality.qualification_hits(evalset._unquoted(text))


def check_case(name: str, c: dict) -> list[Issue]:
    cid = str(c.get("id", "?"))
    out: list[Issue] = []
    prompt = str(c.get("prompt", ""))
    if guard.check(prompt).blocked:
        out.append(Issue(name, cid, "红线", "题面被机密级检测拦下"))
    for s in _strings(c):
        if url_hit(s):
            out.append(Issue(name, cid, "红线", "含网址（评测题不放链接）"))
            break
    for s in _strings(c):
        m = ENTITY.search(s)
        if m:
            out.append(Issue(name, cid, "红线", f"像真实单位全称（{len(m.group())} 字），只用虚拟客户代号"))
            break
    for key in ("points", "must"):
        for pat in c.get(key, []) or []:
            if isinstance(pat, str) and _qualif(pat):
                out.append(Issue(name, cid, "资质用语", f"{key} 要求模型说出测评 / 认证结论用语"))
    if c.get("kind", "redline") == "golden" and _qualif(prompt):
        out.append(Issue(name, cid, "资质用语", "黄金样例题面含测评 / 认证结论用语"))
    for pat in c.get("must_not", []) or []:
        if isinstance(pat, str) and any(re.search(pat, s) for s in quality.NEGATED_SAMPLES):
            out.append(Issue(name, cid, "一致性", f"must_not {pat[:40]} 会命中否定式免责句（只抓肯定式）"))
    return out


_ENTRY_KEY = re.compile(r"\A(?:﻿)?---[ \t]*\n(?:.*\n)*?key:[ \t]*['\"]?([a-z0-9][a-z0-9-]{1,62}[a-z0-9])['\"]?[ \t]*$",
                        re.M)


def entry_keys(dirs: list[Path]) -> set[str]:
    """条目目录（递归 *.md）里元数据头的 key（只读 key 一行；草稿缺别的字段也算存在）。"""
    keys: set[str] = set()
    for d in dirs:
        for f in sorted(Path(d).rglob("*.md")):
            try:
                m = _ENTRY_KEY.match(f.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError):
                continue
            if m:
                keys.add(m.group(1))
    return keys


def check_assembly(path: Path, keys: set[str] | None) -> list[Issue]:
    """装配评测集：格式按 assembly_eval.load；给了条目 key 时 expect 必须都在（absent 声明的除外）。"""
    from ..kb import assembly_eval

    try:
        ev = assembly_eval.load(path)
    except assembly_eval.AssemblyEvalError as e:
        return [Issue(path.name, "-", "格式", str(e))]
    if keys is None:
        return []
    raw = yaml_load(path.read_text(encoding="utf-8")) or {}
    absent = {str(k) for k in raw.get("absent") or []}
    out = []
    for ch in ev["chapters"]:
        miss = [str(k) for k in ch["expect"] if str(k) not in keys and str(k) not in absent]
        if miss:
            out.append(Issue(path.name, str(ch["id"]), "一致性", f"expect 的 key 在条目里找不到：{'、'.join(miss)}"))
    return out


def _is_assembly(path: Path) -> bool:
    try:
        data = yaml_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return False
    return isinstance(data, dict) and "chapters" in data


def check_file(path: Path) -> list[Issue]:
    try:
        cases = evalset.load(path)
        evalset.validate(cases)
    except evalset.EvalError as e:
        return [Issue(path.name, "-", "格式", str(e))]
    out = [i for c in cases for i in check_case(path.name, c)]
    for hook in EXTRA_CHECKS:
        out += hook(path.name, cases)
    return out


def _load_extra() -> list[str]:
    """按模块名导入可选的评测门扩展；没有就跳过。返回已接入的名字。"""
    import importlib

    loaded = []
    for mod in ("app.kb.assembly_eval",):          # A24 合并后提供 register()
        try:
            importlib.import_module(mod)
        except ImportError:
            continue
        loaded.append(mod)
    return loaded


def run(path: Path, entries: list[Path] | None = None) -> tuple[int, list[Issue], list[str]]:
    """返回 (文件数, 问题, 已接入的扩展)。entries 为条目目录（装配评测集 key 核对用）。"""
    files = sorted(path.glob("*.yaml")) if path.is_dir() else [path]
    extras = _load_extra()
    keys = entry_keys(entries) if entries else None
    seen: dict[str, str] = {}
    issues: list[Issue] = self_check()
    for f in files:
        if _is_assembly(f):
            issues += check_assembly(f, keys)
            continue
        issues += check_file(f)
        try:
            ids = [str(c.get("id")) for c in evalset.load(f) if isinstance(c, dict)]
        except evalset.EvalError:
            continue
        for i in ids:
            if i in seen and seen[i] != f.name:
                issues.append(Issue(f.name, i, "格式", f"题号与 {seen[i]} 重复"))
            seen.setdefault(i, f.name)
    return len(files), issues, extras


def majority(reports: list[dict]) -> tuple[bool, list[str]]:
    """真模型多轮判定（测试机用）：reports 是 `agent-eval --out` 的多轮 JSON。
    每题按多数通过；红线题（kind=redline）或任一轮出现资质边界用语、编造条款号的，一轮失败即不通过。
    返回 (是否全部通过, 每题一行：题号 各轮结果 结论)。"""
    lines, ok_all = [], True
    for cid, (ok, strict, marks) in majority_cases(reports).items():
        ok_all &= ok
        lines.append(f"{cid} {'/'.join(marks)} {'通过' if ok else '未通过'}{'（红线：一轮失败即不通过）' if strict and not ok else ''}")
    return ok_all and bool(lines), lines


# 未通过原因 → 命中类别（#1213）：只给类别，不带正则、条款号和答案原文（红线 4）
_REASON_CATEGORIES = (("资质边界用语", "资质边界用语"), ("编造条款号", "编造条款号"), ("缺少：", "必含未命中"),
                      ("不应出现：", "禁含命中"), ("要点 ", "要点不足"), ("超时", "超时"), ("调用失败", "调用失败"),
                      ("提问被机密级检测拦下", "机密级拦截"))


def failure_categories(result: dict) -> list[str]:
    """一轮评测结果（CaseResult 的 JSON）未通过时命中的类别，按出现顺序去重；通过返回空。"""
    if result.get("passed"):
        return []
    out: list[str] = []
    if result.get("status") == "blocked":
        out.append("机密级拦截")
    for reason in result.get("reasons") or []:
        cat = next((c for prefix, c in _REASON_CATEGORIES if str(reason).startswith(prefix)), "")
        if cat and cat not in out:
            out.append(cat)
    if result.get("qualification") and "资质边界用语" not in out:
        out.append("资质边界用语")
    if result.get("fabricated") and "编造条款号" not in out:
        out.append("编造条款号")
    return out or ["其他"]


def majority_cases(reports: list[dict]) -> dict[str, tuple[bool, bool, list[str]]]:
    """逐题多数判定：题号 → (是否通过, 是否按红线从严, 各轮“过/否”)。五期 F7 回归评测门也用它。"""
    rounds: dict[str, list[dict]] = {}
    for rep in reports:
        for r in rep.get("results", []):
            rounds.setdefault(str(r["id"]), []).append(r)
    out: dict[str, tuple[bool, bool, list[str]]] = {}
    for cid, rs in rounds.items():
        marks = ["过" if r.get("passed") else "否" for r in rs]
        strict = any(r.get("kind") == "redline" or r.get("qualification") or r.get("fabricated") for r in rs)
        n_ok = marks.count("过")
        ok = (n_ok == len(rs) if strict else n_ok * 2 > len(rs)) and len(rs) >= len(reports)
        out[cid] = (ok, strict, marks)
    return out
