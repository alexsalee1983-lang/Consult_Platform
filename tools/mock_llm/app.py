"""模拟的大模型服务（OpenAI 兼容），只用于 CI 和测试机，代替公司模型平台跑通网关的真实 HTTP 路径。

- GET  /v1/models                列出 MOCK_MODELS 里的模型
- POST /v1/chat/completions      普通和流式（stream=true，SSE）两种；流式最后一段带 usage
- 问题里含 [mock-503-once] 时，同一个问题第一次返回 503，用于验证网关重试
- 联网搜索桩（#2497）：web_search.enabled 时返回虚拟 search_results 和 search_queries；问题含 [mock-search-leak]
  时关着也返回搜索结果（模拟关了仍搜索），含 [mock-search-term-leak] 时搜索词带 BANK-A（模拟搜索词泄露）
- 问题里含 [mock-break] 时，流式输出几段后断开，用于验证“输出中断”的处理
- 工具调用（二期 A7）：请求带 tools、tool_choice 不是 none、最后一条是用户提问时，先发起一次 kb_search
  （没有则 project_read）；收到工具结果后给固定回复，说明参考了几次工具结果

输出契约（六期 N7，#2273）：answer() 是固定剧本，按平台提示词认出是哪一步，回平台能解析、能过门禁的输出。
backend/tests/test_mock_llm_contract_n7.py 逐条断言剧本过各 Agent 的输出解析，test_chain_contract_n7.py
用它从立项走到处置完成；改剧本或改平台解析任一侧，契约测试当场红。
- 合同要点卡（系统提示含“抽取合同要点卡”）：一个 JSON 对象，虚拟客户的固定要点
- 交付链各步（问题含“交付链第”）：D3 按能力域分章 + 待补证据；差距分析给差距分析表（含不符合、部分符合）
  和成熟度初判表；D4～D8 按 SOC 大纲逐章起草；来源取问题里的证据编号
  （有平台数据块“<<<资料开始>>>…<<<资料结束>>>”时只取块内的；严格档只用 S-xx），没有写 [推断]
- 多文件逐份起草（问题含“本次只起草”）：条款章 + 配套表单 + 对应差距
- 质量评审（问题含“做质量评审”）：问题表、统计行、评审结论三者一致；正文有资质边界用语时判阻断、不通过
- 脱敏审查（系统提示含 residual_terms）：固定 JSON 审查结果

不记录、不回显请求内容；剧本里只有虚拟内容。不要部署到生产环境。
"""
import hashlib
import json
import os
import re
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

MODELS = [m.strip() for m in os.environ.get("MOCK_MODELS", "deepseek-v4.1-flash").split(",") if m.strip()]
_failed_once: set[str] = set()

app = FastAPI(title="mock-llm")


@app.get("/v1/models")
def models():
    return {"object": "list", "data": [{"id": m, "object": "model", "owned_by": "mock"} for m in MODELS]}


_CODE = re.compile(r"(?<![A-Za-z0-9-])([SIDO]-\d{2,4})(?![0-9-])")
_DOMAINS = re.compile(r"[能力评估]+域（([^）]+)）")
_FILE = re.compile(r"本次只起草“本次文件清单”里的一份文件：《([^》]+)》")
_DATA = re.compile(r"<<<资料开始>>>(.*?)<<<资料结束>>>", re.S)
_SAMPLES = ("[I-01] [D-02] [O-01]", "[I-xx] [D-xx] [O-xx]", "来源标注写 [S-02]", "写成“现场 D-03”")
DEFAULT_DOMAINS =["组织与人员", "流程", "技术平台与数据源", "度量与改进"]
# 资质边界用语（与平台规则同口径的最小集合）：评审时正文出现、前面没有否定词（“不出具测评结论”）就判阻断
_QUALIFICATION = re.compile(r"测评结论|认证结论|密评结论|判定为合格|通过等保测评")

# 合同要点卡：虚拟客户的固定要点（字段键见 backend/app/project/intake.py FIELDS）
CONTRACT_CARD = {
    "goal": "建立安全运营体系，形成 12 个月整改路线图",
    "scope": "流程（告警分级与交接班）\n运营体系设计",
    "exclusions": "等保测评",
    "deliverables": "D1～D8",
    "acceptance": "每份交付件提交后 5 个工作日内书面确认；终验以 D8 签收为准",
    "period": "2027-01-05 至 2027-03-31",
    "milestones": "启动、调研、分析、设计、验收",
    "payments": "首付 30%；D4 签收后 40%；终验收后 30%",
    "tier": "标准档",
    "retention": "按告知模板默认保留期",
    "requirements": "",
    "confidentiality": "交付件不得出现客户系统名称",
    "roles": "客户方：信息科技部安全负责人\n客户方：运营值班长",
}

# 交付链各步的章节（SOC 大纲，products/soc.yaml；其他产品沿用同一套章名）
OUTLINES = {
    "D4": ["评估范围与方法", "现状概述", "主要差距与业务影响", "监管要求对照", "依据说明", "成熟度初判", "后续建议方向"],
    "D5": ["设计目标与原则", "目标运营模型", "方案取舍说明", "设计与主要差距的对应关系"],
    "D6": ["SOC 运营管理办法", "流程规范", "岗位职责", "记录表单", "考核要求", "落地风险提示"],
    "D7": ["路线图总览与分期原则", "分阶段目标、任务与里程碑", "资源需求与前置条件", "风险与待确认事项"],
    "D8": ["现状结论", "主要风险与业务影响", "目标运营模型概要", "路线图与资源需求", "需要管理层决策的事项"],
    "design": ["组织与人员设计", "流程设计", "告警分级", "平台与数据源", "度量指标", "实施路线图草案"],
}
REVIEW_ISSUES = [("第 1 章", "表达", "建议", "个别段落可再精简", "合并重复表述")]


def _reply(question: str) -> str:
    # 不写“公司”等机构后缀，免得严格档的占位符检查把模拟回复当成机构名称拦下
    return (f"【模拟模型】收到 {len(question)} 字的问题。这是模拟服务的固定回复，用于验证网关的路由、重试、"
            "流式输出和用量计量；正式答复需接入白名单大模型。")


def _codes(question: str) -> list[str]:
    """问题里出现的证据编号；严格档（出现 S-xx）只用摘要卡编号。"""
    blocks = _DATA.findall(question)                 # 有平台数据块时只取块内编号（issue 1962）
    if blocks:
        question = "\n".join(blocks)
    for sample in _SAMPLES:                          # 输出规则里举例的编号不是本项目证据，不引用
        question = question.replace(sample, "")
    codes = list(dict.fromkeys(_CODE.findall(question)))
    strict = [c for c in codes if c.startswith("S-")]
    return sorted(strict or codes)


def _cite(codes: list[str], i: int) -> str:
    return f"[{codes[i % len(codes)]}]" if codes else "[推断]"


def _domains(question: str) -> list[str]:
    m = _DOMAINS.search(question)
    if not m:
        return DEFAULT_DOMAINS
    out = [d.strip().removesuffix("等") for d in re.split(r"[、，,]", m.group(1)) if d.strip()]
    return out or DEFAULT_DOMAINS


def _chapters(titles: list[str], codes: list[str], what: str) -> str:
    return "\n\n".join(f"## {t}\n【客户】{t}方面{what}：夜间值守安排不完整，告警处置依赖白天人工复核 {_cite(codes, i)}；"
                       f"由【人员1】牵头跟进 {_cite(codes, i + 1)}。" for i, t in enumerate(titles))


def _facts(question: str) -> str:
    codes = _codes(question)
    body = _chapters(_domains(question), codes, "的已确认事实")
    return body + f"\n\n## 待补证据与矛盾点\n交接班记录的保存期限未见书面规定，待客户补充 {_cite(codes, 0)}。"


def _gap(question: str) -> str:
    codes = _codes(question)
    doms = _domains(question)
    head = ("| 编号 | 能力域 | 能力项要求 | 现状 | 证据 | 符合性初判 | 影响 | 可能性 | 依据 | 整改建议 | 优先级 |\n"
            "|---|---|---|---|---|---|---|---|---|---|---|")
    rows = []
    for i, d in enumerate(doms[:2]):
        ev = codes[i % len(codes)] if codes else "—"
        rows.append(f"| MOCK.{i + 1:02d} | {d} | {d}有书面规程并执行 | 尚无书面规程 | {ev} | 不符合 | 高 | 中 | "
                    f"【依据待核实】 | 制定{d}规程并明确责任岗位 | 高 |")
        rows.append(f"| MOCK.{i + 11:02d} | {d} | {d}有定期复核记录 | 复核不定期 | {ev} | 部分符合 | 中 | 中 | "
                    f"【依据待核实】 | 按季度复核并留记录 | 中 |")
    scores = "\n".join(f"| {d} | 2 | 3 | 差距分析表 {_cite(codes, i)} |" for i, d in enumerate(doms))
    return (f"## 差距分析表\n{head}\n" + "\n".join(rows) +
            "\n\n## 成熟度初判\n| 能力域 | 现状（1～5） | 目标（1～5） | 依据 |\n|---|---|---|---|\n" + scores +
            f"\n\n## 业务影响 TOP 5\n夜间告警延迟处置可能扩大事件影响 {_cite(codes, 0)}。"
            "\n\n## 依据库缺口\n知识库检索结果未覆盖的依据已标【依据待核实】。")


def _d4(question: str) -> str:
    codes = _codes(question)
    scores = "\n".join(f"| {d} | 2 | 3 | 差距分析 {_cite(codes, i)} |" for i, d in enumerate(_domains(question)))
    table = "## 成熟度初判\n| 能力域 | 现状（1～5） | 目标（1～5） | 依据 |\n|---|---|---|---|\n" + scores
    return "\n\n".join(table if t == "成熟度初判" else _chapters([t], codes[i:] + codes[:i], "的评估要点")
                       for i, t in enumerate(OUTLINES["D4"]))


def _file(question: str, title: str) -> str:
    """一份文件的条款。条款带本文件编号，各文件之间不逐字重复（平台跨文件核对按逐字重复出冲突卡）；
    正文不写文件名，免得文件名里的系统称呼与项目术语表比对出一致性卡。"""
    codes = _codes(question)
    h = "MF-" + hashlib.sha256(title.encode()).hexdigest()[:4].upper()
    return (f"## 总则\n本文件（编号 {h}）规定的事项由【人员1】牵头落实，每月汇总执行记录并留存 {_cite(codes, 0)}。\n\n"
            f"## 职责与流程\n值班长按本文件（编号 {h}）每班核对执行情况，并在记录表签字确认 {_cite(codes, 1)}。\n\n"
            f"## 配套表单\n执行记录表（{h}）\n\n## 对应差距\n交接班尚无书面规程")


def _chain(question: str) -> str:
    """交付链第几步：只看第一段（products/*.yaml 的 instruction）认步骤，输入材料里的字样不参与判断。"""
    head = question.split("\n\n", 1)[0]
    if "整理 D3 事实清单" in head:
        return _facts(question)
    if "做差距分析" in head:
        return _gap(question)
    if "起草 D4" in head:
        return _d4(question)
    for code in ("D8", "D7", "D6", "D5"):
        if f"起草 {code}" in head:
            return _chapters(OUTLINES[code], _codes(question), "的设计要点")
    if "设计目标运营模型" in head or "设计方案：" in head:
        return _chapters(OUTLINES["design"], _codes(question), "的设计要点")
    codes = _codes(question)
    return (f"## 现状概述\n【客户】夜间值守安排不完整，告警处置依赖白天人工复核 {_cite(codes, 0)}。\n\n"
            f"## 主要差距\n【系统A】特权账号未定期复核，由【人员1】跟踪整改 {_cite(codes, 1)}。\n")


def _review(question: str) -> str:
    """评审意见：问题表、统计行、评审结论一致（平台按问题表重算结论，见 quality.conclude）。"""
    issues = list(REVIEW_ISSUES)
    at = question.find("\n## 第 ")
    body = question[at:] if at >= 0 else ""          # 只看交付件正文，评审规则里列的禁用语不算
    if any(not re.search(r"不|避免|勿", body[max(0, m.start() - 12):m.start()]) for m in _QUALIFICATION.finditer(body)):
        issues.insert(0, ("正文", "范围与资质边界", "阻断", "出现资质边界用语", "改为差距分析、符合性初判的说法"))
    n = {s: sum(1 for i in issues if i[2] == s) for s in ("阻断", "重要", "建议")}
    verdict = "不通过" if n["阻断"] else "修改后通过" if n["重要"] >= 3 else "通过"
    rows = "\n".join(f"| {k} | {a} | {b} | {c} | {d} | {e} |" for k, (a, b, c, d, e) in enumerate(issues, 1))
    return (f"# 评审意见\n评审结论：{verdict}\n统计：阻断 {n['阻断']} 项，重要 {n['重要']} 项，建议 {n['建议']} 项\n\n"
            f"| # | 位置 | 维度 | 严重度 | 问题 | 修改建议 |\n|---|---|---|---|---|---|\n{rows}\n\n"
            "| 挑战者角色 | 可能的问题 | 当前稿件能否应对 | 建议补充 |\n|---|---|---|---|\n| 项目经理 | 模拟问题 | 能 | 无 |\n")


def answer(system: str, question: str, tool_results: int = 0) -> str:
    """固定剧本：按系统提示和问题认出是哪一类请求，回平台能解析的输出（输出契约见模块说明）。"""
    if "residual_terms" in system:
        return json.dumps({"conclusion": "有条件通过", "risk_level": "低", "residual_terms": [],
                           "combination_risks": [], "manual_items": ["模拟模型：没有做真实审查，需人工复核"]},
                          ensure_ascii=False)
    if "抽取合同要点卡" in system or "抽取合同要点卡" in question:
        return json.dumps(CONTRACT_CARD, ensure_ascii=False)
    if "做质量评审" in question:
        return _review(question)
    if m := _FILE.search(question):
        return _file(question, m.group(1))
    if "交付链第" in question:
        return _chain(question)
    text = _reply(question)
    return text + (f"（模拟：参考了 {tool_results} 次工具结果）" if tool_results else "")


def _tool_call(body: dict, model: str, key: str, name: str, args: dict):
    """模拟模型发起一次工具调用（OpenAI 格式；流式时参数拆成两段下发）。"""
    raw = json.dumps(args, ensure_ascii=False)
    cid, created = "call_" + key[:8], int(time.time())
    usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    if not body.get("stream"):
        msg = {"role": "assistant", "content": None, "tool_calls": [
            {"id": cid, "type": "function", "function": {"name": name, "arguments": raw}}]}
        return {"id": "mock-" + key[:12], "object": "chat.completion", "created": created, "model": model,
                "choices": [{"index": 0, "message": msg, "finish_reason": "tool_calls"}], "usage": usage}

    def events():
        head = {"index": 0, "id": cid, "type": "function", "function": {"name": name, "arguments": raw[:4]}}
        for delta in ({"tool_calls": [head]}, {"tool_calls": [{"index": 0, "function": {"arguments": raw[4:]}}]}):
            chunk = {"model": model, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]}
            yield f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"
        yield f"data: {json.dumps({'model': model, 'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'tool_calls'}]})}\n\n"
        if (body.get("stream_options") or {}).get("include_usage"):
            yield f"data: {json.dumps({'model': model, 'choices': [], 'usage': usage})}\n\n"
        yield "data: [DONE]\n\n"
    return StreamingResponse(events(), media_type="text/event-stream")


SEARCH_HITS = [{"url": "https://www.gov.cn/zhengce/mock-1.html", "title": "（模拟）公开法规"},
               {"url": "https://std.samr.gov.cn/mock-2", "title": "（模拟）国家标准"},
               {"url": "https://example.com/mock-3", "title": "（模拟）非官方页面"}]


@app.post("/v1/chat/completions")
async def completions(request: Request):
    body = await request.json()
    model = body.get("model", "")
    if model not in MODELS:
        return JSONResponse({"error": {"message": f"model {model} not found"}}, status_code=404)
    question = next((m.get("content", "") for m in reversed(body.get("messages", [])) if m.get("role") == "user"), "")
    key = hashlib.sha256(question.encode()).hexdigest()
    if "[mock-503-once]" in question and key not in _failed_once:
        _failed_once.add(key)
        return JSONResponse({"error": {"message": "temporarily unavailable"}}, status_code=503)

    system = next((m.get("content", "") for m in body.get("messages", []) if m.get("role") == "system"), "")
    msgs = body.get("messages", [])
    offered = {(t.get("function") or {}).get("name") for t in body.get("tools") or []}
    call = next((n for n in ("kb_search", "project_read") if n in offered), None)
    if call and body.get("tool_choice") != "none" and msgs and msgs[-1].get("role") == "user":
        return _tool_call(body, model, key, call, {"query": question[:40]} if call == "kb_search" else {})
    text = answer(system, question, sum(1 for m in msgs if m.get("role") == "tool"))
    usage = {"prompt_tokens": sum(len(m.get("content") or "") for m in msgs),
             "completion_tokens": len(text)}
    usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]
    created = int(time.time())

    if not body.get("stream"):
        message = {"role": "assistant", "content": text}
        ws = body.get("web_search") or {}
        if ws.get("enabled") or "[mock-search-leak]" in question:   # #2497 联网搜索桩：只返回虚拟的公开网址，
            allow = ws.get("domains") or []                               # 限定域名时只给域内的；leak 标记模拟关了仍搜索
            message["search_results"] = [h for h in SEARCH_HITS if not allow or any(
                h["url"].split("/")[2] == a or h["url"].split("/")[2].endswith("." + a) for a in allow)]
            message["search_queries"] = [question.replace("[mock-search-term-leak]", "").strip()[:40]]
            if "[mock-search-term-leak]" in question:   # 模拟模型拼出的搜索词带客户代号（虚拟）
                message["search_queries"].append("BANK-A 审计日志 留存")
        return {"id": "mock-" + key[:12], "object": "chat.completion", "created": created, "model": model,
                "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
                "usage": usage}

    def events():
        pieces = [text[i:i + 8] for i in range(0, len(text), 8)]
        for n, piece in enumerate(pieces):
            if "[mock-break]" in question and n == 3:
                raise RuntimeError("mock stream break")  # 连接被异常断开
            chunk = {"id": "mock-" + key[:12], "object": "chat.completion.chunk", "created": created, "model": model,
                     "choices": [{"index": 0, "delta": {"content": piece}, "finish_reason": None}]}
            yield f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"
        final = {"id": "mock-" + key[:12], "object": "chat.completion.chunk", "created": created, "model": model,
                 "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
        yield f"data: {json.dumps(final)}\n\n"
        if (body.get("stream_options") or {}).get("include_usage"):
            yield f"data: {json.dumps({'model': model, 'choices': [], 'usage': usage})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")
