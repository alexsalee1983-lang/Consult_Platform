"""模拟的大模型服务（OpenAI 兼容），只用于 CI 和测试机，代替公司模型平台跑通网关的真实 HTTP 路径。

- GET  /v1/models                列出 MOCK_MODELS 里的模型
- POST /v1/chat/completions      普通和流式（stream=true，SSE）两种；流式最后一段带 usage
- 问题里含 [mock-503-once] 时，同一个问题第一次返回 503，用于验证网关重试
- 问题里含 [mock-break] 时，流式输出几段后断开，用于验证“输出中断”的处理
- 交付链各步（问题含“交付链第”）：返回带章节标题、占位符和来源标注的固定草稿，来源取问题里出现的证据编号
  （有平台数据块“<<<资料开始>>>…<<<资料结束>>>”时只取块内的，不照抄提示词示例编号）
  （严格档优先 S-xx），用于跑通严格档“起草 → 导出 → 回填”
- 质量评审（问题含“做质量评审”）：返回符合平台解析格式的固定评审意见（无阻断）
- 工具调用（二期 A7）：请求带 tools、tool_choice 不是 none、最后一条是用户提问时，先发起一次 kb_search
  （没有则 project_read）；收到工具结果后给固定回复，说明参考了几次工具结果

不记录、不回显请求内容；回复只说明收到了多少字。不要部署到生产环境。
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
REVIEW = "# 评审意见\n评审结论：通过\n统计：阻断 0 项，重要 0 项，建议 1 项\n\n| # | 位置 | 维度 | 严重度 | 问题 | 修改建议 |\n|---|---|---|---|---|---|\n| 1 | 第 1 章 | 表达 | 建议 | 模拟模型的固定意见 | 正式评审需接入白名单大模型 |\n\n| 挑战者角色 | 可能的问题 | 当前稿件能否应对 | 建议补充 |\n|---|---|---|---|\n| 项目经理 | 模拟问题 | 能 | 无 |\n"


def _reply(question: str) -> str:
    # 不写“公司”等机构后缀，免得严格档的占位符检查把模拟回复当成机构名称拦下
    return (f"【模拟模型】收到 {len(question)} 字的问题。这是模拟服务的固定回复，用于验证网关的路由、重试、"
            "流式输出和用量计量；正式答复需接入白名单大模型。")


_DATA = re.compile(r"<<<资料开始>>>(.*?)<<<资料结束>>>", re.S)


def _draft(question: str) -> str:
    # 有平台数据块时只取块内的证据编号，不照抄提示词里的示例编号（[I-01] [D-02] [O-01]，issue 1962）
    blocks = _DATA.findall(question)
    found = _CODE.findall("\n".join(blocks) if blocks else question)
    codes = sorted(dict.fromkeys(found), key=lambda c: (not c.startswith("S-"), c))
    a, b = (codes + ["推断", "推断"])[:2] if codes else ("推断", "推断")
    return (f"## 现状概述\n【客户】夜间值守安排不完整，告警处置依赖白天人工复核 [{a}]。\n\n"
            f"## 主要差距\n【系统A】特权账号未定期复核，由【人员1】跟踪整改 [{b}]。\n")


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
    # 脱敏审查 Agent 要求只输出 JSON：返回固定的审查结果（不识别任何名称），验证平台解析和报告流程
    if "residual_terms" in system:
        text = json.dumps({"conclusion": "有条件通过", "risk_level": "低", "residual_terms": [],
                           "combination_risks": [], "manual_items": ["模拟模型：没有做真实审查，需人工复核"]},
                          ensure_ascii=False)
    elif "做质量评审" in question:
        text = REVIEW
    elif "交付链第" in question:
        text = _draft(question)
    else:
        text = _reply(question)
        used = sum(1 for m in msgs if m.get("role") == "tool")
        if used:
            text += f"（模拟：参考了 {used} 次工具结果）"
    usage = {"prompt_tokens": sum(len(m.get("content") or "") for m in msgs),
             "completion_tokens": len(text)}
    usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]
    created = int(time.time())

    if not body.get("stream"):
        return {"id": "mock-" + key[:12], "object": "chat.completion", "created": created, "model": model,
                "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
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
