"""对话里的 Agent 自主调用工具（二期 A7，function calling）：取代“提问前检索注入”（knowledge.py）。

- 只把 Agent 已授权的**读取类**工具交给模型（tools 表 access=read 且在 SPECS 里）；写入类（doc.generate、
  confirm.create、agent.handoff）只由平台运行时调用，对话里不出现（同调试接口的限制，渗透测试 P-02）。
- 模型发起的每次调用都经 tools.invoke：授权、硬规则、项目成员检查、审计照旧；没授权的照样拒绝并记审计。
- 参数不是 JSON 对象、函数名不认识、工具报错，都把错误说明作为工具结果交回模型，不中断对话。
- 工具结果过机密级检测、截断、假名化在网关里做（gateway.stream 的 run_tool）。
- 检索类工具（kb.search、basis.lookup）的命中记为回复的引用：只有 doc_id、标题、章节、层级、引用格式。
- 六期 B48②：项目里 kb.search、basis.lookup 检索落空或 help.gaps 命中 ⛔ 槽位，按槽记缺口进缺口池（app/kb/chat_gaps.py）。
- 开关 LLM_TOOL_CALLING（默认开）：公司模型工具调用效果不好时关掉，退回提问前检索注入。
"""
from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.db import SessionLocal
from ..kb import chat_gaps
from ..models import Project, Tool, User
from . import tools
from .registry import TOOL_NAMES

DISPLAY = {code: name for name, code in TOOL_NAMES.items()}
_LIMIT = {"type": "integer", "description": "最多返回几条", "minimum": 1, "maximum": 20}

# 工具代号 → （说明，参数 JSON Schema）。函数名把点换成下划线（function calling 的名字不允许点）。
SPECS: dict[str, tuple[str, dict[str, Any]]] = {
    "kb.search": ("检索公司知识库（方法、案例、模板、异议应答、依据解读等，已发布且你可见的条目），"
                  "在项目里默认按本项目产品排序。回答涉及公司做法、经验时先查；使用其中内容注明 [doc_id]。",
                  {"type": "object", "properties": {
                      "query": {"type": "string", "description": "检索词，写关键问题或术语"},
                      "layer": {"type": "string", "description": "可选：L1～L4"},
                      "doc_type": {"type": "string", "description": "可选：交付物类型代号，如 MTD、CAS、OBJ"},
                      "limit": _LIMIT}, "required": ["query"]}),
    "basis.lookup": ("查 L4 依据库（法律、法规、国家和行业标准的条款）。写标准号或“第 X 条”时精确匹配。"
                     "引用法规标准只能用这里返回的引用格式；查不到的标【依据待核实】，不凭记忆写条款号。",
                     {"type": "object", "properties": {
                         "query": {"type": "string", "description": "要求要点、标准号或条款号"},
                         "ref_document": {"type": "string", "description": "可选：限定文件，如 GB/T 22239"},
                         "limit": _LIMIT}, "required": ["query"]}),
    "kb.mapping": ("查控制映射矩阵：一个标准的条款对应另一个标准的哪些条款（等同 / 部分覆盖 / 相关）。",
                   {"type": "object", "properties": {
                       "source": {"type": "string", "description": "源标准号，如 ISO/IEC 27001"},
                       "target": {"type": "string", "description": "可选：目标标准号"},
                       "control": {"type": "string", "description": "可选：控制号或条款号"},
                       "query": {"type": "string", "description": "可选：按说明里的词过滤"},
                       "limit": _LIMIT}, "required": ["source"]}),
    "project.read": ("读当前项目的画像、交付件进度和待确认事项。", {"type": "object", "properties": {}}),
    "project.evidence": ("读当前项目的证据：不带 code 返回证据清单；带 code（如 I-01、D-03、O-02，严格保护为 S-01）"
                         "返回该证据正文，长的分段，用 offset 续读。引用事实时注明证据编号。",
                         {"type": "object", "properties": {
                             "code": {"type": "string", "description": "可选：证据编号"},
                             "offset": {"type": "integer", "description": "可选：从第几个字开始读"}}}),
    "help.why_blocked": ("查本人在当前项目里为什么被拦（签署、写签分离、质量门禁、关口条件、资料导入、删除申请）："
                         "返回平台判断给出的真实原因和解法、页面入口。用户问“为什么不能签 / 为什么卡住”时先查，"
                         "只按返回的原因回答，不推测；解法里的操作请用户到页面完成。",
                         {"type": "object", "properties": {
                             "deliverable": {"type": "string", "description": "可选：交付件代号，如 D3；不给则查全部未签交付件"}}}),
    "help.guide": ("查平台帮助：检索平台操作指导书、知识管理指导书、作业指导书等，回答平台怎么用、规则口径"
                   "（如健康度、红格、紧迫度、签署条件）。用户问“怎么做 / 是什么意思”时用；按摘录回答并注明出处。"
                   "模型地址、密钥、网关与服务器配置、账号口令一律不答，请用户找系统管理员。",
                   {"type": "object", "properties": {
                       "query": {"type": "string", "description": "用户的问题，原话即可"},
                       "limit": {"type": "integer", "description": "最多返回几段", "minimum": 1, "maximum": 5}},
                    "required": ["query"]}),
    "help.my_tasks": ("查本人的待办（与“我的任务”页同一清单、同一排序）：待签、待复核、确认卡、知识任务卡、例外卡及截止。"
                      "用户问“我该做什么 / 有什么待办”时用；只给入口，不代办。",
                      {"type": "object", "properties": {"limit": _LIMIT}}),
    "help.gaps": ("查当前项目按产品和章节的缺口与输入清单：客户提供（严格保护只列摘要卡评估项）、顾问或专家补"
                  "（只有你知道的项、等专家 / 等成稿 / 等项目沉淀的知识缺格）、Agent 自动补（只给条数，不列）；"
                  "另给公司经验访谈题。用户问“还缺什么 / 要客户给什么 / 我能补什么”时用。经验访谈时一次只问一题，"
                  "答完再问下一题，全部答完把要点整理成一段，请用户到投料箱提交；对话里不执行写入。",
                  {"type": "object", "properties": {
                      "chapter": {"type": "string", "description": "可选：章节编号或标题关键词"},
                      "deliverable": {"type": "string", "description": "可选：交付件代号，如 D3"}}}),
    "project.facts": ("读当前项目的项目全景（定下来的事：合同要点与项目画像，每项带状态与来源）。"
                      "引用项目事实先查这里；只读，要改请用户到页面上改。严格保护项目只返回说明。",
                      {"type": "object", "properties": {
                          "dimension": {"type": "string", "description": "可选：维度，如 范围、周期里程碑、干系人"}}}),
    "reflow.suggest": ("查会议条目的建议去向（主计划、通讯录、催收计划、问题清单、授权台账等），与会后确认刷新同一套规则；"
                       "会上记录等自由条目标 needs_judgement，按 targets 给出建议。只出建议，提交由项目经理在会议页确认。",
                       {"type": "object", "properties": {
                           "meeting": {"type": "integer", "description": "可选：会议号；不给则取本项目最近一次会议"}}}),
    "import.match": ("离线导入件编号丢失时给归类候选和把握度：问卷回填、访谈、观察归调研访谈判，签回件、会议记录归咨询协调判；"
                     "内容先过机密级检测，命中整段拦截。只出建议，不写回；把握度低的交顾问人工归类。",
                     {"type": "object", "properties": {
                         "kind": {"type": "string", "enum": ["问卷回填", "访谈", "观察", "签回件", "会议记录"]},
                         "text": {"type": "string", "description": "导入件内容摘录"},
                         "date": {"type": "string", "description": "可选：日期 YYYY-MM-DD"},
                         "department": {"type": "string", "description": "可选：部门或受访角色"}},
                      "required": ["kind", "text"]}),
    "quality.check": ("检查一段文字是否含机密级内容（口令、密钥、IP 规划、漏洞细节、个人信息样本）。",
                      {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}),
}
FUNC = {code: code.replace(".", "_") for code in SPECS}
BY_FUNC = {f: code for code, f in FUNC.items()}
REF_TOOLS = ("kb.search", "basis.lookup")
RETRY_HINT = "这是临时性失败，可以稍后用相同参数重试一次；仍失败就如实告诉用户，不要编造结果。"


def available(db: Session, agent_code: str) -> list[str]:
    """本 Agent 在对话里能用的工具代号：已授权、读取类、在 SPECS 里。"""
    granted = set(tools.granted_tools(db, agent_code))
    read = set(db.scalars(select(Tool.code).where(Tool.access == "read")))
    return [c for c in SPECS if c in granted and c in read]


def schemas(codes: list[str]) -> list[dict[str, Any]]:
    return [{"type": "function", "function": {"name": FUNC[c], "description": SPECS[c][0], "parameters": SPECS[c][1]}}
            for c in codes]


def _note_gap(db: Session, user: User, project_code: str, code: str, args: dict, result: dict) -> None:
    """六期 B48②：检索落空 / 命中 ⛔ 槽位记缺口进缺口池；出任何错都只回滚，不影响对话。"""
    try:
        p = db.scalar(select(Project).where(Project.code == project_code))
        chat_gaps.note(db, p, code, args, result, actor=user.username)
    except Exception:  # noqa: BLE001  记缺口是旁路，不能打断回答
        db.rollback()


def runner(user_id: int, agent_code: str, project_code: str, refs: list[dict],
           used: list[str], conversation_id: int | None = None) -> Callable[[str, str], dict]:
    """返回给网关的 run_tool(函数名, 参数 JSON) → 结果 dict。每次调用新开会话（流式输出时请求的会话可能已关）。
    检索命中追加到 refs（去重），调用过的工具代号追加到 used。"""
    seen = {r["doc_id"] for r in refs}

    def run(name: str, raw: str) -> dict:
        code = BY_FUNC.get(name)
        if code is None:
            return {"error": f"没有工具 {name}"}
        try:
            args = json.loads(raw or "{}")
        except ValueError:
            return {"error": "参数不是合法的 JSON"}
        if not isinstance(args, dict):
            return {"error": "参数应为 JSON 对象"}
        used.append(code)
        with SessionLocal() as db:
            user = db.get(User, user_id)
            try:
                result = tools.invoke(db, user, agent_code, code, args, project_code, conversation_id)
            except tools.ToolError as e:
                if e.retryable:
                    return {"error": e.detail, "retryable": True, "hint": RETRY_HINT}
                return {"error": e.detail}
            if project_code and code in chat_gaps.TOOLS:
                _note_gap(db, user, project_code, code, args, result)
        if code in REF_TOOLS:
            for h in result.get("items", []):
                if h.get("doc_id") and h["doc_id"] not in seen:
                    seen.add(h["doc_id"])
                    refs.append({"doc_id": h["doc_id"], "title": h.get("title", ""), "heading": h.get("heading", ""),
                                 "layer": h.get("layer", ""), "citation": h.get("citation", "")})
        return result
    return run
