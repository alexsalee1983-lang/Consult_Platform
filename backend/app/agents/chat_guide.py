"""顾问对话“平台帮助”只读工具 help.guide（六期 A86，负责人 2026-12-04“ok”）。

- 只检索面向使用者的指导书（docs/*指导书*.md：平台操作、知识管理、作业指导书、专家），回答用法与规则口径
  （健康度、红格、紧迫度等）；运维手册、部署手册、架构设计不在检索范围。
- 不答模型地址、密钥、网关与服务器配置、账号口令：这类问题直接拒答并指向系统管理员；指导书里带配置项、路径、网址、
  IP 的行在载入时就去掉，摘录里不会出现。
- 镜像里指导书复制到 /srv/help（backend/Dockerfile），开发与测试直接读仓库 docs/。按章节切分，按问题的二字片段
  命中数排序，不调模型、不联网。
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

_DIRS = (Path("/srv/help"), Path(__file__).resolve().parents[3] / "docs")
_GLOB = "*指导书*.md"
# 拒答：问到模型 / 网关 / 服务器配置、密钥、账号口令本身（问“怎么改口令”这类用法不拒）
_REFUSE = re.compile(r"模型地址|模型接口|接口地址|网关.{0,4}(配置|地址|密钥|参数)|密钥|秘钥|token|api[ _-]?key|服务器|"
                     r"\bip\b|端口|\.?env\b|环境变量|数据库(地址|账号|口令|密码)|口令是|密码是|初始口令|管理员.{0,4}(口令|密码)",
                     re.I)
# 载入时去掉的行：环境变量名、路径、网址、IP、端口
_CONFIG = re.compile(r"\.env\b|/srv/|https?://|\b\d{1,3}(\.\d{1,3}){3}\b|`[A-Z][A-Z0-9]*_[A-Z0-9_]+`|:\d{4,5}\b")
_STOP = set("的了吗呢啊吧么是在和与及或怎么什么如何哪里为何为什么请问一下")
REFUSAL = "平台帮助不答模型地址、密钥、网关与服务器配置、账号口令；这类问题请找系统管理员。"


def _clean(lines: list[str]) -> str:
    return "\n".join(x for x in lines if not _CONFIG.search(x)).strip()


@lru_cache(maxsize=1)
def _load() -> tuple[dict, ...]:
    for d in _DIRS:
        files = sorted(d.glob(_GLOB)) + sorted(d.glob("作业指导书/" + _GLOB)) if d.is_dir() else []  # 作业指导书在子目录
        if files:
            break
    out: list[dict] = []
    for f in files:
        title, buf = f.stem, []
        heads: list[str] = []
        for line in f.read_text(encoding="utf-8").splitlines() + ["# "]:
            m = re.match(r"(#{1,4})\s+(.*)", line)
            if not m:
                buf.append(line)
                continue
            text = _clean(buf)
            if text and heads:
                out.append({"doc": title, "section": " / ".join(heads[1:] or heads), "text": text})
            level, name = len(m.group(1)), m.group(2).strip()
            heads = heads[: level - 1] + [name]
            buf = []
    return tuple(out)


def sections() -> tuple[dict, ...]:
    return _load()


def _grams(q: str) -> set[str]:
    chars = [c for c in q.lower() if c.isalnum() and c not in _STOP]
    words = set(re.findall(r"[a-z0-9]{2,}", q.lower()))
    return {a + b for a, b in zip(chars, chars[1:])} | words


def guide(query: str, limit: int = 3) -> dict:
    q = query.strip()[:200]
    if not q:
        return {"hits": [], "refused": "", "note": "请说明想了解平台的哪项操作或规则"}
    if _REFUSE.search(q):
        return {"hits": [], "refused": REFUSAL}
    grams = _grams(q)
    scored = []
    for s in _load():
        head, body = (s["section"]).lower(), s["text"].lower()
        score = sum(2 * (g in head) + (g in body) for g in grams)
        if score:
            scored.append((score, s))
    scored.sort(key=lambda x: -x[0])
    hits = [{"doc": s["doc"], "section": s["section"], "text": s["text"][:800]} for _, s in scored[:limit]]
    return {"hits": hits, "refused": "",
            "note": "按摘录回答并注明出自哪本指导书哪一节；摘录没有的不要编" if hits else "指导书里没有找到相关内容"}
