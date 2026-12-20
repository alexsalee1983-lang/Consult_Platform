"""采集回传自动清单补文号 / 标准号（六期 #1749）：从页面标题、正文开头、文件名按程序规则抽取，不调模型、不加依赖。

- 标准号：国标（GB、GB/T、GB/Z）、行标（JR/T、GM/T、YD/T 等两字母 + /T）、地标（DB11/T 这类），须带“-年份”，
  标题里的优先（正文里引用的其他标准不取）。
- 发文字号：××发〔2023〕1号、××令〔2020〕第5号、××令第12号；方括号、圆括号写法统一成六角括号。
- 法律（《中华人民共和国××法》，#1288）：原件不载文号，取“××年×月×日……通过”和最后一次“……修正 / 修订”的日期作版本，文号可空。
- 抽不到的留空：核验“清单写了文号或标准号”不过，照旧转人工、由依据原文程序初审标出（prereview.src_run）。
"""
from __future__ import annotations

import re

HEAD_CHARS = 2000          # 正文只看开头，免得取到正文里引用的别的文件

_STD = re.compile(r"(?<![A-Za-z])(GB/[TZ]|GB|DB\s?\d{2}(?:/T)?|[A-Z]{2}/T)\s*(\d{1,6}(?:\.\d{1,3})*)\s*[-—–－]\s*((?:19|20)\d{2})(?!\d)")
_DOC_NO = re.compile(r"([一-龥]{1,12}?(?:发|函|令|字|办|规|通))\s*[〔\[［(（]\s*((?:19|20)\d{2})\s*[〕\]］)）]\s*(第?\s*\d{1,4})\s*号")
_ORDER_NO = re.compile(r"([一-龥]{2,24}令)\s*第\s*(\d{1,4})\s*号")
_DATE = r"((?:19|20)\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日"
_PASSED = re.compile(_DATE + r"[^）)。；年]{0,80}?通过")          # 不跨到下一个日期
_AMENDED = re.compile(_DATE + r"[^）)。；年]{0,120}?(修正|修订)")


def _std(text: str) -> str:
    m = _STD.search(text)
    if not m:
        return ""
    prefix = re.sub(r"\s+", "", m.group(1))
    return f"{prefix} {m.group(2)}-{m.group(3)}"


def _doc_no(text: str) -> str:
    m = _DOC_NO.search(text)
    if m:
        return f"{m.group(1)}〔{m.group(2)}〕{re.sub(r'\s+', '', m.group(3))}号"
    m = _ORDER_NO.search(text)
    return f"{m.group(1)}第{m.group(2)}号" if m else ""


def extract_code(title: str, head: str = "", filename: str = "") -> str:
    """文号或标准号；按标题、文件名、正文开头的顺序找，先找标准号再找发文字号；抽不到返回空串。"""
    for text in (title, filename.replace("_", " "), head[:HEAD_CHARS]):
        if text and (code := _std(text) or _doc_no(text)):
            return code
    return ""


def law_version(head: str) -> str:
    """法律的版本标识：通过日期 + 最后一次修正 / 修订日期；没有通过日期返回空串。"""
    text = head[:HEAD_CHARS]
    p = _PASSED.search(text)
    if not p:
        return ""
    out = f"{int(p.group(1)):04d}-{int(p.group(2)):02d}-{int(p.group(3)):02d}通过"
    amended = list(_AMENDED.finditer(text))
    if amended:
        a = amended[-1]
        out += f"，{int(a.group(1)):04d}-{int(a.group(2)):02d}-{int(a.group(3)):02d}{a.group(4)}"
    return out
