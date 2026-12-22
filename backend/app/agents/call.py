"""统一的 Agent 调用层（决策记录 2026-11-16）：平台里所有“让某个 Agent 回答一次”都经这里。

平台编排、Agent 只出文字：模型不自主调工具，读写数据由平台经 tools.invoke 代 Agent 完成。
这里只做一次调用的公共部分，业务规则（审计、结论重算、写入）仍在调用方：
- Agent 已登记、已启用、md 可读，否则 AgentUnavailable，不调模型；
- 模型档：md 写了 model_tier 以 md 为准，没写用调用方给的默认档；
- 系统提示默认 = 公共规范 + 角色 md + 调用方附加的规则（交付侧由调用方传入带项目卡的 system）；
- 只经网关 gateway.complete；每次调用记一条用量（不记内容），网关错误照原样抛出；
- role / exclude_families 原样交给网关（三期 G2）：评审、知识审核传 role="review" 和生成方的模型家族，
  仲裁传 role="arbitrate" 和两方家族；网关按模型目录选不同家族的模型，选不出时同家族降级并在 completion 上标记；
- 给了 parse 时校验结构化输出：解析不了就带 RETRY_NOTE 重试一次，仍不行抛 OutputInvalid。演示模式不解析。
以后公司模型支持工具调用（二期 A7），工具循环只加在这里，入口仍是 tools.invoke。
stream()（三期 A15 写稿助手）：同样的公共部分，经 gateway.stream 逐段返回；level_override 为顾问显式选的快慢档，
优先于 md 的 model_tier；拦截与开始前失败照原样抛出，调用方负责审计。
资质边界兜底（四期 F6）：生成类调用（role="generate"）的输出经 quality.rewrite_qualification，引号外、非否定的
“测评 / 认证 / 密评结论”改写为“符合性初判”；改写不了的（通过测评、测评合格、等保达标、合格预判 #1953）带 QUALIF_NOTE 重试一次，
仍有则抛 QualificationBlocked（GatewayError 子类，调用方按模型调用失败处理）。审计 agent.qualification_guard
只记 Agent 代号、改写处数、命中类别和输出长度，不记原文。评审、仲裁调用要点名问题原话，不改写。
受访人姓名兜底（#1945）：调研访谈 Agent 的生成输出里，出现提示词（任务、项目卡、场次）给出的受访人姓名（含“某某”化名）时
替换为该场次的“部门 · 角色”（没写角色的换成“受访人”）；审计 agent.name_guard 只记处数和输出长度，不记姓名和原文。
"""
from __future__ import annotations

import dataclasses
import json
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import SessionLocal
from ..models import Agent, Project
from ..services import gateway, usage
from . import registry

RETRY_NOTE = "（平台说明：上一次输出不符合要求的格式，无法解析。请严格按上面要求的格式重新输出全部内容，不要附加其他说明。）"


QUALIF_ACTION = "agent.qualification_guard"
QUALIF_NOTE = ("（平台说明：上一次输出含测评、认证或密评结论性用语（如“通过测评”“测评合格”“等保达标”“预计可通过测评”“判定为合格”），"
               "平台和 Agent 不出具这类结论。请改用“差距分析、符合性初判、整改建议”的说法重新输出全部内容。）")


NAME_ACTION = "agent.name_guard"
NAME_AGENTS = ("research-interview",)
_HAN = r"[一-鿿]"
_NAME = rf"{_HAN}{{2,4}}"
_ROLE_PART = r"[^\s：:（()）\[\]［］，,。；;|、]{1,20}"
# “信息中心 · 数据管理岗（受访人李某某）”“受访人：张某（信息中心 · 数据管理岗）”“受访人赵某”
_SESSION_NAMES = (
    re.compile(rf"(?P<role>{_ROLE_PART}\s*·\s*{_ROLE_PART})\s*[（(]\s*受访人[：:]?\s*(?P<name>{_NAME})\s*[）)]"),
    re.compile(rf"受访人[：:]?\s*(?P<name>{_NAME})\s*[（(]\s*(?P<role>{_ROLE_PART}\s*·\s*{_ROLE_PART})\s*[）)]"),
    re.compile(rf"受访人[：:]?\s*(?P<name>{_HAN}某{{1,2}})(?!{_HAN})"),   # 没写角色时只认化名
)


def interviewee_names(text: str) -> dict[str, str]:
    """提示词里给出的受访人姓名 → 替换用的“部门 · 角色”（没写角色的为“受访人”）。"""
    out: dict[str, str] = {}
    for pat in _SESSION_NAMES:
        for m in pat.finditer(text):
            name, role = m.group("name"), m.groupdict().get("role")
            if name not in out or (role and out[name] == "受访人"):
                out[name] = re.sub(r"\s*·\s*", " · ", role.strip()) if role else "受访人"
    return out


def mask_names(text: str, names: dict[str, str]) -> tuple[str, int]:
    """把输出里的受访人姓名换成角色；长名先换（“李某某”先于“李某”）。返回（新文本，处数）。"""
    n = 0
    for name in sorted(names, key=len, reverse=True):
        k = text.count(name)
        if k:
            text, n = text.replace(name, names[name]), n + k
    return text, n


class AgentUnavailable(Exception):
    pass


class OutputInvalid(Exception):
    def __init__(self, completion: gateway.Completion):
        self.completion = completion
        super().__init__("Agent 输出格式无法解析")


class QualificationBlocked(gateway.GatewayError):
    """输出含无法安全改写的资质结论用语，重试后仍有：不交给调用方。"""

    def __init__(self, hits: int, categories: list[str]):
        super().__init__("输出含资质结论用语，已拦下")
        self.hits, self.categories = hits, categories


@dataclass
class Result:
    completion: gateway.Completion
    data: Any
    version: str        # 提示词版本（公共规范 + 角色 md 的内容哈希）
    level: str


def load(db: Session, code: str) -> registry.AgentDoc:
    from . import roster

    code = roster.resolve(db, code)        # C6-P：旧代号已停用时转到新代号
    agent = db.get(Agent, code)
    if agent is None or not agent.enabled:
        raise AgentUnavailable(f"Agent {code} 未登记或已停用")
    from ..services import agent_md   # 四期 F3②e：有回滚指针时按指针取版本库里的 md

    doc = agent_md.effective(db, code)
    if doc is None:
        raise AgentUnavailable(f"Agent {code} 的 md 缺失或 name 不一致")
    return doc


def system_for(doc: registry.AgentDoc, extra: str = "") -> str:
    return f"{doc.common.strip()}\n\n---\n\n{doc.body.strip()}{extra}"


def json_object(text: str) -> dict:
    """取输出里的第一个 JSON 对象；没有或不是对象抛 ValueError。"""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("no json")
    data = json.loads(m.group(0))          # JSONDecodeError 是 ValueError 的子类
    if not isinstance(data, dict):
        raise ValueError("not object")
    return data


def call(db: Session, code: str, message: str, *, actor: str, doc: registry.AgentDoc | None = None,
         system: str | None = None, extra: str = "", project: Project | None = None, level: str = "standard",
         parse: Callable[[str], Any] | None = None, role: str = "generate",
         exclude_families: Iterable[str] = ()) -> Result:
    doc = doc or load(db, code)
    lv = doc.level if doc.level_set else level
    sys_prompt = system if system is not None else system_for(doc, extra)
    tier, pcode = (project.tier, project.code) if project is not None else ("standard", "")
    exclude = frozenset(exclude_families)
    from . import roster
    lane = "kb" if dict((c, z) for c, _, z in roster.NINE).get(roster.canonical(code)) in (roster.KNOWLEDGE, roster.COLLECTOR) else "delivery"

    def once(msg: str) -> gateway.Completion:
        try:
            with gateway.lane(lane):           # 四期 A31⑪：知识侧 Agent 排在对话、交付链之后
                c = gateway.complete(msg, tier=tier, project_code=pcode, level=lv, system=sys_prompt, role=role,
                                     exclude_families=exclude)
        except gateway.GatewayError as e:
            usage.record(db, username=actor, project_code=pcode, level=lv, model=gateway.model_for(lv),
                         status="error", stream=False, attempts=e.attempts, agent_code=code)
            raise
        usage.record(db, username=actor, project_code=pcode, level=lv, model=c.model, status="ok", stream=False,
                     completion=c, agent_code=code)
        return c

    names = interviewee_names(f"{message}\n{sys_prompt}") if roster.canonical(code) in NAME_AGENTS else {}

    def masked(c: gateway.Completion) -> gateway.Completion:
        text, n = mask_names(c.text, names) if names else (c.text, 0)
        if not n:
            return c
        audit.record(db, actor=actor, action=NAME_ACTION, result="rewritten", project_code=pcode, agent=code,
                     rewritten=n, length=len(c.text))
        return dataclasses.replace(c, text=text)

    def guarded(msg: str) -> gateway.Completion:
        c = once(msg)
        if role != "generate" or c.demo:
            return c
        c = masked(c)
        from ..project import quality      # 延迟导入：quality 依赖本模块

        for retry in (False, True):
            if retry:
                c = masked(once(f"{msg}\n\n{QUALIF_NOTE}"))
            text, n, left = quality.rewrite_qualification(c.text)
            if not left:
                if n:
                    audit.record(db, actor=actor, action=QUALIF_ACTION, result="rewritten", project_code=pcode,
                                 agent=code, rewritten=n, categories=["结论用语"], length=len(c.text))
                return dataclasses.replace(c, text=text)
        audit.record(db, actor=actor, action=QUALIF_ACTION, result="blocked", project_code=pcode, agent=code,
                     rewritten=n, categories=sorted(set(left)), hits=len(left), length=len(c.text))
        raise QualificationBlocked(len(left) + n, sorted(set(left)))

    c = guarded(message)
    if parse is None or c.demo:
        return Result(c, None, doc.version, lv)
    for retry in (False, True):
        if retry:
            c = guarded(f"{message}\n\n{RETRY_NOTE}")
        try:
            return Result(c, parse(c.text), doc.version, lv)
        except ValueError:
            continue
    raise OutputInvalid(c)


def stream(db: Session, code: str, message: str, *, actor: str, system: str, project: Project,
           doc: registry.AgentDoc | None = None, level: str = "standard",
           level_override: bool = False) -> Iterator[str | gateway.Completion]:
    """逐段产出回复文本，最后产出 Completion；结束（含中途失败）时记一条用量。调用方提前关闭（停止）不记用量。
    流式响应在请求的数据库会话关闭后才迭代，用量用新会话记。"""
    doc = doc or load(db, code)
    lv = level if level_override or not doc.level_set else doc.level
    gen = gateway.stream(message, tier=project.tier, project_code=project.code, level=lv, system=system)
    try:
        for item in gen:
            if isinstance(item, gateway.Completion):
                with SessionLocal() as s:
                    usage.record(s, username=actor, project_code=project.code, level=lv, model=item.model, status="ok",
                                 stream=True, completion=item, agent_code=code)
            yield item
    except gateway.GatewayError as e:
        with SessionLocal() as s:
            usage.record(s, username=actor, project_code=project.code, level=lv, model=gateway.model_for(lv),
                         status="error", stream=True, attempts=e.attempts, agent_code=code)
        raise
